"""Model sources: hosted Pydantic AI models (mock transports), reference model, recordings."""

from __future__ import annotations

import asyncio
import json

import httpx2
import pytest
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import ModelRequest, ToolCallPart, UserPromptPart
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition

from research_engine.agents.models import (
    ModelConfigurationError,
    RequestMetadata,
    anthropic_model,
    build_model,
    openai_model,
    request_scope,
    response_payload,
    tool_call_args,
)
from research_engine.agents.output import FinalOut
from research_engine.agents.prompts import PROMPT_VERSION, platform_block
from research_engine.agents.recorded import (
    RECORDING_FORMAT,
    RecordingMissing,
    recording_model,
    recording_store,
    replay_model,
)
from research_engine.agents.reference import reference_model
from research_engine.agents.runtime import is_transient

ANSWER = {"status": "insufficient_evidence", "decision": "abstain", "explanation": "x"}


def _params() -> ModelRequestParameters:
    final = ToolDefinition(
        name="final",
        parameters_json_schema=FinalOut.model_json_schema(),
        description="final answer",
        kind="output",
    )
    return ModelRequestParameters(output_tools=[final], output_mode="tool", allow_text_output=False)


def _request(model, text="hello", purpose="synthesis"):
    """One request to ``model`` as the budget layer sends it (metadata published)."""

    async def send():
        meta = RequestMetadata("dec-1", "single", purpose, PROMPT_VERSION)
        messages = [ModelRequest(parts=[UserPromptPart(text)], instructions="system prompt")]
        with request_scope(meta):
            return await model.base.request(messages, ModelSettings(max_tokens=512), _params())

    return asyncio.run(send())


def _client(handler) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(transport=httpx2.MockTransport(handler))


def _anthropic_message(**extra):
    body = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5"}
    body.update(extra)
    return body


def test_anthropic_model_sends_one_messages_request_with_native_tools():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx2.Response(
            200,
            json=_anthropic_message(
                stop_reason="tool_use",
                content=[{"type": "tool_use", "id": "toolu_1", "name": "final", "input": ANSWER}],
                usage={"input_tokens": 100, "cache_read_input_tokens": 20, "output_tokens": 30},
            ),
        )

    model = anthropic_model("claude-sonnet-5-5", api_key="test-key", http_client=_client(handler))
    assert (model.provider, model.model, model.priced, model.deterministic) == (
        "anthropic",
        "claude-sonnet-5-5",
        True,
        False,
    )
    response = _request(model)
    assert seen["url"] == "https://api.anthropic.com/v1/messages"
    assert seen["headers"]["authorization"] == "Bearer test-key"
    body = seen["body"]
    assert body["model"] == "claude-sonnet-5-5" and body["max_tokens"] == 512
    assert body["system"][0]["text"] == "system prompt"
    assert [t["name"] for t in body["tools"]] == ["final"]  # answers are native tool calls
    assert "temperature" not in body and "thinking" not in body
    (call,) = response.parts
    assert isinstance(call, ToolCallPart) and call.tool_name == "final"
    assert tool_call_args(call) == ANSWER
    assert (response.usage.input_tokens, response.usage.output_tokens) == (120, 30)
    assert (response.model_name, response.finish_reason) == ("claude-sonnet-5-5", "tool_call")


@pytest.mark.parametrize(
    "status,transient", [(429, True), (529, True), (500, True), (400, False), (401, False)]
)
def test_hosted_errors_are_typed_and_never_retried_by_the_sdk(status, transient):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(
            status, json={"type": "error", "error": {"type": "x", "message": "m"}}
        )

    model = anthropic_model(api_key="k", http_client=_client(handler))
    with pytest.raises(ModelAPIError) as info:
        _request(model)
    assert len(calls) == 1  # one HTTP call is exactly one generation attempt on the ledger
    assert is_transient(info.value) is transient
    assert getattr(info.value, "status_code", None) == status


def test_refusals_are_responses_that_carry_the_reported_usage():
    anthropic = anthropic_model(
        api_key="k",
        http_client=_client(
            lambda r: httpx2.Response(
                200,
                json=_anthropic_message(
                    stop_reason="refusal",
                    content=[],
                    usage={
                        "input_tokens": 900,
                        "cache_read_input_tokens": 100,
                        "output_tokens": 12,
                    },
                ),
            )
        ),
    )
    refused = _request(anthropic)
    assert refused.finish_reason == "content_filter" and not refused.parts
    assert (refused.usage.input_tokens, refused.usage.output_tokens) == (1000, 12)

    openai = openai_model(
        "gpt-test",
        base_url="https://example.test/v1",
        api_key="k",
        http_client=_client(
            lambda r: httpx2.Response(
                200,
                json={
                    "id": "c",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "gpt-test",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": None, "refusal": "no"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 3, "total_tokens": 43},
                },
            )
        ),
    )
    refused = _request(openai)
    assert refused.finish_reason == "content_filter"
    assert (refused.usage.input_tokens, refused.usage.output_tokens) == (40, 3)


def _completion(model_id):
    def handler(request):
        handler.seen = {
            "url": str(request.url),
            "headers": dict(request.headers),
            "body": json.loads(request.content),
        }
        call = {
            "id": "call_1",
            "type": "function",
            "function": {"name": "final", "arguments": json.dumps(ANSWER)},
        }
        return httpx2.Response(
            200,
            json={
                "id": "cmpl-1",
                "object": "chat.completion",
                "created": 0,
                "model": model_id,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": None, "tool_calls": [call]},
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 77, "completion_tokens": 11, "total_tokens": 88},
            },
        )

    return handler


def test_openai_compatible_server_pins_seed_and_temperature():
    handler = _completion("llama-3.3-70b-versatile")
    model = openai_model(
        "llama-3.3-70b-versatile",
        base_url="https://api.groq.com/openai/v1",
        api_key="gk",
        provider_label="groq",
        seed=7,
        http_client=_client(handler),
    )
    response = _request(model)
    seen = handler.seen
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer gk"
    body = seen["body"]
    assert body["messages"][0] == {"role": "system", "content": "system prompt"}
    assert (body["seed"], body["temperature"]) == (7, 0.0)
    assert [t["function"]["name"] for t in body["tools"]] == ["final"]
    (call,) = response.parts
    assert call.tool_name == "final" and tool_call_args(call) == ANSWER
    assert (response.usage.input_tokens, response.usage.output_tokens) == (77, 11)
    assert (model.provider, model.model, model.priced) == ("groq", "llama-3.3-70b-versatile", True)


def test_openai_compatible_azure_deployment_and_local_server(monkeypatch):
    handler = _completion("gpt-x")
    azure = openai_model(
        "gpt-x",
        base_url="https://res.openai.azure.com",
        api_key="az",
        azure_deployment="fi-agents",
        azure_api_version="2025-01-01",
        http_client=_client(handler),
    )
    _request(azure)
    seen = handler.seen
    assert seen["url"].startswith("https://res.openai.azure.com/openai/deployments/fi-agents/")
    assert "api-version=2025-01-01" in seen["url"]
    assert seen["headers"]["api-key"] == "az" and "authorization" not in seen["headers"]
    assert azure.model == "gpt-x"  # the pinned model id is reported, not the deployment name
    with pytest.raises(ModelConfigurationError):
        openai_model("gpt-x", api_key="az", azure_deployment="fi-agents")

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    local = openai_model(
        "qwen-local",
        base_url="http://localhost:11434/v1",
        api_key_required=False,
        priced=False,
        http_client=_client(_completion("qwen-local")),
    )
    assert _request(local).parts and not local.priced
    with pytest.raises(ModelConfigurationError):
        openai_model("gpt-x", base_url="https://example.test/v1")  # a key is required


def test_reference_model_is_labelled_and_answers_with_a_valid_tool_call():
    model = build_model("reference")
    assert (model.provider, model.model, model.priced, model.deterministic) == (
        "reference",
        "reference-heuristic-v1",
        False,
        True,
    )
    response = _request(model, platform_block("context", {"retrievalMode": "none"}))
    (call,) = response.parts
    assert call.tool_name == "final"
    parsed = FinalOut.model_validate(tool_call_args(call))
    assert parsed.status == "insufficient_evidence" and parsed.decision == "abstain"
    assert response.usage.input_tokens > 0 and response.usage.output_tokens > 0


def test_recording_roundtrip_and_explicit_missing(tmp_path):
    recorder = recording_model(reference_model(), tmp_path / "rec")
    assert recorder.capturing and not recorder.replay
    text = platform_block("context", {"retrievalMode": "none"})
    live = _request(recorder, text)
    rid = live.metadata["recordedResponseId"]
    assert rid.startswith("rec-") and len(recording_store(recorder)) == 1
    replay = replay_model(tmp_path / "rec")
    assert (replay.provider, replay.model, replay.replay, replay.priced) == (
        "reference",
        "reference-heuristic-v1",
        True,
        False,
    )
    again = _request(replay, text)
    assert response_payload(again) == response_payload(live)
    assert (again.usage.input_tokens, again.usage.output_tokens) == (
        live.usage.input_tokens,
        live.usage.output_tokens,
    )
    assert again.metadata["recordedResponseId"] == rid
    with pytest.raises(RecordingMissing):
        _request(replay, text + " ")  # any change to the request misses
    with pytest.raises(RecordingMissing):
        _request(replay, text, purpose="repair")  # so does other request metadata
    with pytest.raises(RecordingMissing):
        _request(replay, text)  # a second identical request needs its own recording
    manifest = json.loads((tmp_path / "rec" / "manifest.json").read_text())
    assert manifest["format"] == RECORDING_FORMAT and manifest["requestTextsStored"] is False
    assert "not a hosted LLM" in manifest["disclosure"]


def test_recordings_of_another_format_must_be_re_recorded(tmp_path):
    (tmp_path / "rec").mkdir()
    (tmp_path / "rec" / "manifest.json").write_text(
        json.dumps({"format": "recorded-responses-v1", "provider": "reference", "model": "m"})
    )
    with pytest.raises(ModelConfigurationError, match="re-record"):
        replay_model(tmp_path / "rec")


def test_build_model_requires_explicit_configuration(monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    for name, kwargs in [
        ("recorded", {}),
        ("recorded", {"recordings": tmp_path / "empty"}),
        ("openai", {}),
        ("anthropic", {}),
        ("nonexistent", {}),
    ]:
        with pytest.raises(ModelConfigurationError):
            build_model(name, **kwargs)
