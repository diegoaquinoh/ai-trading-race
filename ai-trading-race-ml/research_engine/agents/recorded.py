"""Recorded responses as a Pydantic AI ``WrapperModel``: capture and replay.

:class:`RecordedModel` sits between the budget wrapper and the model that
answers requests:

* **capture** (:func:`recording_model`) - every request goes to the wrapped
  model and its response is persisted before it is returned;
* **replay** (:func:`replay_model`) - the recorded response for the exact
  request fingerprint is returned; the wrapped model is an :class:`OfflineModel`
  that refuses every request, so a replay never contacts a provider.

Storage (``recorded-responses-v2``), one directory per experiment:

* ``manifest.json`` - format, provider label, model id, disclosure;
* ``responses.jsonl`` - one record per response, sorted by key, holding the
  request fingerprint, occurrence index, decision id, role, purpose, prompt
  version, messages hash, the response parts (text, native tool calls with
  their ids and arguments), token counts, finish reason and latency.

The key is ``<fingerprint>#<occurrence>``. The fingerprint covers decision id,
agent role, attempt purpose, prompt version and the hash of the exact request
(instructions, every message part, function and output tool definitions) with
volatile fields (timestamps, run ids, provider metadata) left out. Any change to
prompts, tools, tool outputs or evidence therefore produces a different key and
replay fails explicitly with :class:`RecordingMissing` instead of serving a
response that was produced for different inputs. Request texts are not stored
(they are reproducible from the frozen inputs); only their hashes are.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional, Sequence

from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import (
    BaseToolReturnPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from research_engine.contracts.common import HASH_PREFIX, content_hash

from .models import (
    AgentModel,
    ModelConfigurationError,
    RequestMetadata,
    current_request,
    part_text,
    request_instructions,
    response_latency_ms,
    response_payload,
)
from .tools import float_free

RECORDING_FORMAT = "recorded-responses-v2"
MANIFEST = "manifest.json"
RESPONSES = "responses.jsonl"


class RecordingMissing(ModelAPIError):
    """Recorded replay has no response for this exact request fingerprint."""

    error_kind = "recording_missing"

    def __init__(self, fingerprint: str, metadata: RequestMetadata, model_name: str):
        super().__init__(
            model_name,
            f"no recorded response for fingerprint {fingerprint} "
            f"(decision={metadata.decision_id}, role={metadata.role}, "
            f"purpose={metadata.purpose}, prompt={metadata.prompt_version})",
        )
        self.fingerprint = fingerprint
        self.metadata = metadata


def recorded_response_id(fingerprint: str, occurrence: int) -> str:
    digest = fingerprint[len(HASH_PREFIX) :][:24]
    return f"rec-{digest}" if occurrence == 0 else f"rec-{digest}-{occurrence}"


# --------------------------------------------------------------------------- #
# Request fingerprints
# --------------------------------------------------------------------------- #


def _request_part(part: Any) -> dict[str, Any]:
    if isinstance(part, UserPromptPart):
        content = part.content
        return {
            "type": "user",
            "content": content if isinstance(content, str) else [part_text(part)],
        }
    if isinstance(part, SystemPromptPart):
        return {"type": "system", "content": part.content}
    if isinstance(part, BaseToolReturnPart):
        return {
            "type": "tool_return",
            "toolName": part.tool_name,
            "toolCallId": part.tool_call_id,
            "outcome": getattr(part, "outcome", None),
            "content": float_free(part.content),
        }
    if isinstance(part, RetryFeedbackPart):
        return {"type": "retry", "text": part.model_response()}
    return {"type": getattr(part, "part_kind", type(part).__name__), "text": part_text(part)}


def normalize_messages(messages: Sequence[ModelMessage]) -> list[dict[str, Any]]:
    """Messages without volatile fields (timestamps, run ids, provider metadata)."""
    out: list[dict[str, Any]] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            out.append(
                {
                    "kind": "request",
                    "instructions": message.instructions,
                    "parts": [_request_part(p) for p in message.parts],
                }
            )
        elif isinstance(message, ModelResponse):
            out.append({"kind": "response", "parts": response_payload(message)})
    return out


def _tool_definitions(tools) -> list[dict[str, Any]]:
    return [
        {"name": t.name, "description": t.description, "parameters": t.parameters_json_schema}
        for t in tools
    ]


def messages_hash(
    messages: Sequence[ModelMessage], params: Optional[ModelRequestParameters]
) -> str:
    return content_hash(
        {
            "instructions": request_instructions(messages, params),
            "messages": normalize_messages(messages),
            "functionTools": _tool_definitions(params.function_tools) if params else [],
            "outputTools": _tool_definitions(params.output_tools) if params else [],
        },
        allow_floats=True,
    )


def request_fingerprint(metadata: RequestMetadata, request_hash: str) -> str:
    return content_hash(
        {
            "decisionId": metadata.decision_id,
            "role": metadata.role,
            "purpose": metadata.purpose,
            "promptVersion": metadata.prompt_version,
            "messagesHash": request_hash,
        }
    )


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #


class RecordingStore:
    """Thread-safe, deterministic on-disk store of recorded responses."""

    def __init__(self, directory: Path | str):
        self.directory = Path(directory)
        self._lock = threading.Lock()
        self._records: dict[str, dict[str, Any]] = {}
        self.manifest: dict[str, Any] = {}
        manifest_path = self.directory / MANIFEST
        if manifest_path.exists():
            self.manifest = json.loads(manifest_path.read_text())
            if self.manifest.get("format") != RECORDING_FORMAT:
                raise ModelConfigurationError(
                    f"unsupported recording format {self.manifest.get('format')!r} "
                    f"(expected {RECORDING_FORMAT}); re-record the responses"
                )
        responses = self.directory / RESPONSES
        if responses.exists():
            for line in responses.read_text().splitlines():
                if line.strip():
                    record = json.loads(line)
                    self._records[record["key"]] = record

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    def get(self, key: str) -> Optional[dict[str, Any]]:
        with self._lock:
            return self._records.get(key)

    def keys(self) -> list[str]:
        with self._lock:
            return sorted(self._records)

    def init_manifest(self, provider: str, model: str, disclosure: str) -> None:
        with self._lock:
            if self.manifest:
                if (self.manifest["provider"], self.manifest["model"]) != (provider, model):
                    raise ModelConfigurationError(
                        f"recording directory holds {self.manifest['provider']}/"
                        f"{self.manifest['model']}, not {provider}/{model}"
                    )
                return
            self.manifest = {
                "format": RECORDING_FORMAT,
                "provider": provider,
                "model": model,
                "disclosure": disclosure,
                "requestTextsStored": False,
            }
            self.directory.mkdir(parents=True, exist_ok=True)
            _atomic_write(
                self.directory / MANIFEST, json.dumps(self.manifest, indent=2, sort_keys=True)
            )

    def put(self, record: dict[str, Any]) -> None:
        with self._lock:
            existing = self._records.get(record["key"])
            if existing is not None and existing["parts"] != record["parts"]:
                raise ModelConfigurationError(
                    f"recording {record['key']} already holds a different response"
                )
            self._records[record["key"]] = record
            lines = [
                json.dumps(self._records[k], sort_keys=True, separators=(",", ":"))
                for k in sorted(self._records)
            ]
            self.directory.mkdir(parents=True, exist_ok=True)
            _atomic_write(self.directory / RESPONSES, "\n".join(lines) + "\n")


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class _OccurrenceCounter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: dict[str, int] = {}

    def next(self, fingerprint: str) -> int:
        with self._lock:
            index = self._seen.get(fingerprint, 0)
            self._seen[fingerprint] = index + 1
            return index


def _part_from_record(item: dict[str, Any]):
    kind = item.get("type")
    if kind == "text":
        return TextPart(content=item["content"])
    if kind == "tool_call":
        return ToolCallPart(
            tool_name=item["toolName"], args=item.get("args"), tool_call_id=item["toolCallId"]
        )
    if kind == "thinking":
        return ThinkingPart(content=item["content"])
    raise ModelConfigurationError(f"unsupported recorded response part {kind!r}")


def response_from_record(record: dict[str, Any]) -> ModelResponse:
    return ModelResponse(
        parts=[_part_from_record(p) for p in record["parts"]],
        usage=RequestUsage(
            input_tokens=int(record["inputTokens"]), output_tokens=int(record["outputTokens"])
        ),
        model_name=record["model"],
        finish_reason=record.get("finishReason"),
        duration=timedelta(milliseconds=int(record["latencyMs"])),
        metadata={"recordedResponseId": record["recordedResponseId"]},
    )


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


class OfflineModel(Model):
    """Stands in for the recorded provider during replay: refuses every request."""

    def __init__(self, model_name: str, system: str):
        super().__init__()
        self._model_name = model_name
        self._system = system

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def system(self) -> str:
        return self._system

    async def request(self, messages, model_settings, model_request_parameters):
        raise ModelAPIError(self._model_name, "provider access is disabled in recorded replay")


class RecordedModel(WrapperModel):
    """Captures responses of the wrapped model, or replays them without calling it."""

    def __init__(self, wrapped: Model, store: RecordingStore, *, replay: bool):
        super().__init__(wrapped)
        self.store = store
        self.replay = replay
        self._counter = _OccurrenceCounter()

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: Optional[ModelSettings],
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        meta = current_request() or RequestMetadata("", "", "", "")
        request_hash = messages_hash(messages, model_request_parameters)
        fingerprint = request_fingerprint(meta, request_hash)
        occurrence = self._counter.next(fingerprint)
        key = f"{fingerprint}#{occurrence}"
        if self.replay:
            record = self.store.get(key)
            if record is None:
                raise RecordingMissing(fingerprint, meta, self.model_name)
            return response_from_record(record)
        response = await self.wrapped.request(messages, model_settings, model_request_parameters)
        rid = recorded_response_id(fingerprint, occurrence)
        self.store.put(
            {
                "key": key,
                "fingerprint": fingerprint,
                "occurrence": occurrence,
                "decisionId": meta.decision_id,
                "role": meta.role,
                "purpose": meta.purpose,
                "promptVersion": meta.prompt_version,
                "messagesHash": request_hash,
                "model": response.model_name or self.model_name,
                "parts": response_payload(response),
                "inputTokens": response.usage.input_tokens,
                "outputTokens": response.usage.output_tokens,
                "finishReason": response.finish_reason,
                "latencyMs": response_latency_ms(response),
                "recordedResponseId": rid,
            }
        )
        response.metadata = {**(response.metadata or {}), "recordedResponseId": rid}
        return response


def recording_model(
    source: AgentModel, directory: Path | str, *, disclosure: str = ""
) -> AgentModel:
    """Fresh inference of ``source`` whose responses are recorded for later replay."""
    store = RecordingStore(directory)
    store.init_manifest(source.provider, source.model, disclosure or source.disclosure)
    return source.wrapped(
        lambda base: RecordedModel(base, store, replay=False), replay=False, capturing=True
    )


def replay_model(directory: Path | str) -> AgentModel:
    """Recorded-response replay: no provider access, deterministic, free."""
    store = RecordingStore(directory)
    if not store.manifest:
        raise ModelConfigurationError(f"no recordings found in {directory}")
    provider, model = store.manifest["provider"], store.manifest["model"]
    base = RecordedModel(OfflineModel(model, provider), store, replay=True)
    return AgentModel(
        base,
        provider,
        model,
        deterministic=True,
        priced=False,
        replay=True,
        disclosure=store.manifest.get("disclosure", ""),
    )


def recording_store(model: AgentModel) -> Optional[RecordingStore]:
    """The store behind a recording or replay model (``None`` for live models)."""
    base: Any = model.base
    while base is not None:
        if isinstance(base, RecordedModel):
            return base.store
        base = getattr(base, "wrapped", None)
    return None
