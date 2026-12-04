"""Model sources for the Pydantic AI agent runtime.

Every agent conversation runs on a Pydantic AI :class:`~pydantic_ai.models.Model`.
An :class:`AgentModel` pairs the model that answers requests (``base``) with the
labels the platform records and the response-source flags the replay runner
checks:

* ``provider`` / ``model`` - provider label and pinned model id reported in
  attempts, versions and manifests (``reference``/``reference-heuristic-v1``,
  ``anthropic``/``claude-...``, ``openai_compatible``/...);
* ``deterministic`` - recorded and fresh responses are identical;
* ``priced`` - fresh calls incur provider charges (a price schedule and a
  monetary ceiling are then required);
* ``replay`` / ``capturing`` - recorded-response replay without provider access,
  or fresh inference whose responses are being recorded.

:func:`build_model` constructs one by name:

* ``reference`` - :func:`~.reference.reference_model`, a deterministic offline
  rule-based ``FunctionModel`` (reported as provider ``reference``, never as an LLM);
* ``recorded`` - :func:`~.recorded.replay_model` over a recordings directory;
* ``anthropic`` - Pydantic AI ``AnthropicModel`` (key from ``ANTHROPIC_API_KEY``);
* ``openai`` / ``openai_compatible`` - Pydantic AI ``OpenAIChatModel`` (OpenAI,
  Azure OpenAI deployments, Groq-hosted Llama, local servers via ``base_url``).

Hosted SDK clients are built with ``max_retries=0``: one HTTP call is exactly one
generation attempt on the decision ledger, and retries after transient failures
are separate attempts decided by :class:`~.runtime.BudgetedModel`.

This module also holds what every model layer shares: the deterministic token
estimators, :func:`request_text` (everything a request makes the model read) and
the :class:`RequestMetadata` of the request in flight (decision, role, purpose),
which the budget wrapper publishes for the recording and fault-injection wrappers.
"""

from __future__ import annotations

import json
import math
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Callable, Iterator, Optional, Sequence

from pydantic_ai.messages import (
    BaseToolReturnPart,
    InstructionPart,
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
from pydantic_ai.settings import ModelSettings

from research_engine.contracts.common import canonical_json

from .tools import float_free

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
ANTHROPIC_KEY_ENV = "ANTHROPIC_API_KEY"
OPENAI_KEY_ENV = "OPENAI_API_KEY"
DEFAULT_TIMEOUT_SECONDS = 60.0
MODEL_SOURCES = ("reference", "recorded", "anthropic", "openai", "openai_compatible")

TOKEN_ESTIMATOR_VERSION = "char4-estimate-v1"
WORST_CASE_ESTIMATOR_VERSION = "char3.5-upper-v1"


class ModelConfigurationError(ValueError):
    """A model source cannot be built from the given configuration."""


@dataclass(frozen=True)
class AgentModel:
    """A Pydantic AI model plus the labels and flags the platform records."""

    base: Model
    provider: str
    model: str
    deterministic: bool = False
    priced: bool = True
    replay: bool = False
    capturing: bool = False
    disclosure: str = ""

    def wrapped(self, wrapper: Callable[[Model], Model], **flags: Any) -> "AgentModel":
        """The same source behind another model layer (recording, fault injection)."""
        return replace(self, base=wrapper(self.base), **flags)


# --------------------------------------------------------------------------- #
# Construction
# --------------------------------------------------------------------------- #


def build_model(
    name: str = "reference",
    *,
    model: Optional[str] = None,
    recordings: Optional[Any] = None,
    base_url: Optional[str] = None,
    **options: Any,
) -> AgentModel:
    """Build a model source by name (configuration only; never chosen by a request)."""
    name = (name or "reference").lower()
    if name == "reference":
        from .reference import reference_model

        return reference_model()
    if name == "recorded":
        if recordings is None:
            raise ModelConfigurationError("recorded replay needs a recordings directory")
        from .recorded import replay_model

        return replay_model(recordings)
    if name == "anthropic":
        return anthropic_model(model or DEFAULT_ANTHROPIC_MODEL, base_url=base_url, **options)
    if name in ("openai", "openai_compatible"):
        if not model:
            raise ModelConfigurationError("openai-compatible models need a pinned model id")
        return openai_model(model, base_url=base_url, **options)
    raise ModelConfigurationError(f"unknown model source {name!r}")


def anthropic_model(
    model_id: str = DEFAULT_ANTHROPIC_MODEL,
    *,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    http_client: Any = None,
) -> AgentModel:
    """Anthropic Messages API through Pydantic AI (native tools, pinned model id)."""
    from anthropic import AsyncAnthropic
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    if not model_id:
        raise ModelConfigurationError("a pinned Anthropic model id is required")
    key = api_key or os.environ.get(ANTHROPIC_KEY_ENV, "")
    if not key:
        raise ModelConfigurationError(f"{ANTHROPIC_KEY_ENV} is not set")
    kwargs: dict[str, Any] = {"api_key": key, "max_retries": 0, "timeout": timeout_seconds}
    if base_url:
        kwargs["base_url"] = base_url
    if http_client is not None:
        kwargs["http_client"] = http_client
    client = AsyncAnthropic(**kwargs)
    base = AnthropicModel(model_id, provider=AnthropicProvider(anthropic_client=client))
    return AgentModel(base, "anthropic", model_id, deterministic=False, priced=True)


def openai_model(
    model_id: str,
    *,
    base_url: Optional[str] = None,
    api_key: Optional[str] = None,
    api_key_env: str = OPENAI_KEY_ENV,
    api_key_required: bool = True,
    azure_deployment: Optional[str] = None,
    azure_api_version: Optional[str] = None,
    provider_label: str = "openai_compatible",
    priced: bool = True,
    temperature: Optional[str] = "0",
    seed: Optional[int] = None,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    http_client: Any = None,
) -> AgentModel:
    """OpenAI-compatible Chat Completions through Pydantic AI.

    Covers OpenAI, Azure OpenAI deployments (``azure_api_version`` with the
    resource endpoint as ``base_url``), Groq-hosted Llama and local servers
    (``api_key_required=False``). Temperature and an optional seed are pinned when
    the server supports them; a seed is not a guarantee of identical responses.
    """
    from openai import AsyncAzureOpenAI, AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIChatModel

    if not model_id:
        raise ModelConfigurationError("a pinned model id is required")
    if azure_deployment and not azure_api_version:
        raise ModelConfigurationError("Azure deployments require azure_api_version")
    key = api_key or os.environ.get(api_key_env, "")
    if not key:
        if api_key_required:
            raise ModelConfigurationError(f"{api_key_env} is not set")
        key = "no-key-required"  # local OpenAI-compatible servers without auth
    common: dict[str, Any] = {"api_key": key, "max_retries": 0, "timeout": timeout_seconds}
    if http_client is not None:
        common["http_client"] = http_client
    if azure_api_version:
        from pydantic_ai.providers.azure import AzureProvider

        if not base_url:
            raise ModelConfigurationError(
                "Azure deployments need the resource endpoint as base_url"
            )
        client = AsyncAzureOpenAI(azure_endpoint=base_url, api_version=azure_api_version, **common)
        provider: Any = AzureProvider(openai_client=client)
    else:
        from pydantic_ai.providers.openai import OpenAIProvider

        if base_url:
            common["base_url"] = base_url
        provider = OpenAIProvider(openai_client=AsyncOpenAI(**common))
    settings = ModelSettings()
    if temperature is not None:
        settings["temperature"] = float(Decimal(str(temperature)))
    if seed is not None:
        settings["seed"] = int(seed)
    base = OpenAIChatModel(
        azure_deployment or model_id, provider=provider, settings=settings or None
    )
    return AgentModel(base, provider_label, model_id, deterministic=False, priced=priced)


# --------------------------------------------------------------------------- #
# Request metadata (published by the budget wrapper for the inner layers)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RequestMetadata:
    decision_id: str
    role: str
    purpose: str
    prompt_version: str
    attempt_number: int = 0  # informational only; not part of any fingerprint


_CURRENT_REQUEST: ContextVar[Optional[RequestMetadata]] = ContextVar(
    "research_engine_agent_request", default=None
)


def current_request() -> Optional[RequestMetadata]:
    """Metadata of the model request in flight, if a budget wrapper published one."""
    return _CURRENT_REQUEST.get()


@contextmanager
def request_scope(metadata: RequestMetadata) -> Iterator[None]:
    token = _CURRENT_REQUEST.set(metadata)
    try:
        yield
    finally:
        _CURRENT_REQUEST.reset(token)


# --------------------------------------------------------------------------- #
# Token estimates and request/response text
# --------------------------------------------------------------------------- #


def estimate_tokens(text: str) -> int:
    """Deterministic token estimate (``char4-estimate-v1``): ceil(chars / 4)."""
    return max(1, math.ceil(len(text) / 4))


def worst_case_tokens(text: str) -> int:
    """Upper estimate for budget reservations (``char3.5-upper-v1``): ceil(chars/3.5) + 64.

    If a model reports more than was reserved, the actual count is still recorded
    and a crossed ceiling ends the decision ``failed_budget``.
    """
    return max(1, math.ceil(len(text) * 2 / 7) + 64)


def _json(value: Any) -> str:
    return json.dumps(
        float_free(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    )


def tool_call_args(part: ToolCallPart) -> Any:
    """Tool call arguments as JSON data (a provider's raw string is parsed when possible)."""
    if isinstance(part.args, str):
        try:
            return json.loads(part.args) if part.args.strip() else {}
        except json.JSONDecodeError:
            return part.args
    return part.args if part.args is not None else {}


def _content_texts(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, (list, tuple)):
        return [item if isinstance(item, str) else repr(item) for item in content]
    return [repr(content)]


def part_text(part: Any) -> str:
    """The text a model reads for one message part."""
    if isinstance(part, (UserPromptPart, SystemPromptPart)):
        return "\n".join(_content_texts(part.content))
    if isinstance(part, BaseToolReturnPart):
        content = part.content if isinstance(part.content, str) else _json(part.content)
        return f"{part.tool_name}: {content}"
    if isinstance(part, RetryFeedbackPart):
        return part.model_response()
    if isinstance(part, (TextPart, ThinkingPart)):
        return part.content
    if isinstance(part, ToolCallPart):
        return f"{part.tool_name} {_json(tool_call_args(part))}"
    model_response = getattr(part, "model_response", None)
    return model_response() if callable(model_response) else ""


def request_instructions(
    messages: Sequence[ModelMessage], params: Optional[ModelRequestParameters]
) -> Optional[str]:
    if params is not None and params.instruction_parts:
        return InstructionPart.join(params.instruction_parts)
    for message in reversed(messages):
        if isinstance(message, ModelRequest) and message.instructions:
            return message.instructions
    return None


def request_text(
    messages: Sequence[ModelMessage], params: Optional[ModelRequestParameters] = None
) -> str:
    """Everything a request makes the model read: instructions, messages and tools."""
    out: list[str] = []
    instructions = request_instructions(messages, params)
    if instructions:
        out.append(instructions)
    for message in messages:
        out.extend(part_text(part) for part in message.parts)
    if params is not None:
        for tool in [*params.function_tools, *params.output_tools]:
            out.append(
                canonical_json(
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters_json_schema,
                    },
                    allow_floats=True,
                )
            )
    return "\n".join(text for text in out if text)


def response_payload(response: ModelResponse) -> list[dict[str, Any]]:
    """Canonical JSON form of a response's parts (audit raw outputs, recordings)."""
    parts: list[dict[str, Any]] = []
    for part in response.parts:
        if isinstance(part, TextPart):
            parts.append({"type": "text", "content": part.content})
        elif isinstance(part, ToolCallPart):
            parts.append(
                {
                    "type": "tool_call",
                    "toolName": part.tool_name,
                    "args": float_free(tool_call_args(part)),
                    "toolCallId": part.tool_call_id,
                }
            )
        elif isinstance(part, ThinkingPart):
            parts.append({"type": "thinking", "content": part.content})
        else:
            parts.append({"type": getattr(part, "part_kind", type(part).__name__)})
    return parts


def response_text(response: ModelResponse) -> str:
    return canonical_json(response_payload(response))


def response_latency_ms(response: ModelResponse) -> int:
    """Latency reported by the model that answered (0 for offline and unmeasured responses)."""
    return int(response.duration.total_seconds() * 1000) if response.duration else 0
