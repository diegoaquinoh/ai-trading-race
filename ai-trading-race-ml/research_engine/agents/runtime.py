"""Pydantic AI runtime of one decision.

Every agent conversation (single agent, team lead, specialists, research note)
is a Pydantic AI ``Agent`` run:

* the model is a :class:`BudgetedModel` (a ``WrapperModel``) around the
  configured model source. Every request is one generation attempt on the
  shared decision ledger: the output-token cap, the worst-case input estimate
  and the monetary estimate are reserved before the call, the reported usage
  is committed after it, transient provider errors are retried as separate
  attempts within ``max_provider_retries``, refusals are recorded with their
  usage, and malformed answers are recorded and repaired while the repair
  allowance lasts. The request metadata (decision, role, purpose, prompt
  version) is published to the inner layers (recording/replay, fault
  injection) through :func:`~.models.request_scope`;
* the platform tools are native function tools served by
  :class:`DecisionToolset`: only the tools the role may use
  (:meth:`~.tools.DecisionToolbox.allowed_tools`), only while the run's tool
  turns last. Every call goes through :class:`~.tools.DecisionToolbox`, which
  enforces the tool policy, binds the frozen snapshot, reserves the tool and
  evidence budget and records the trace; delivered passages follow the tool
  return as untrusted documents;
* answers are native output tools (:mod:`.output`). A blocking validation
  failure of a final answer becomes ``ModelRetry`` feedback from an output
  validator while repairs last.

All runs execute on one process-wide event loop (:data:`AGENT_LOOP`): async
provider clients are never shared across event loops, while the synchronous
workflow (and the thread pool of parallel specialists) blocks on its runs.
"""

from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from typing import Any, Coroutine, Optional, Sequence, TypeVar, cast

from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelConnectionError,
    ModelQuotaExceededError,
    ModelRateLimitError,
    ModelRequestTimeout,
    ModelServerError,
    ModelTimeoutError,
    ModelUnavailableError,
    UnexpectedModelBehavior,
)
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturn
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.output import ToolOutput
from pydantic_ai.settings import ModelSettings, merge_model_settings
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import AbstractToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai.usage import UsageLimits
from pydantic_core import SchemaValidator, core_schema

from research_engine.contracts.common import canonical_json
from research_engine.contracts.decisions import (
    DecisionAttempt,
    DecisionOutcome,
    RetrievalMode,
    SpecialistTask,
    ValidationResult,
)
from research_engine.risk.scenarios import SCENARIO_LIBRARY_V1
from research_engine.simulation.clock import make_id

from .budget import BudgetExceeded, BudgetLedger, TaskAllowance
from .models import (
    AgentModel,
    RequestMetadata,
    request_scope,
    request_text,
    response_latency_ms,
    response_text,
    tool_call_args,
    worst_case_tokens,
)
from .output import ANSWER_TOOL_NAMES, OUTPUT_CONTRACT_VERSION, AnswerT, AnswerTool
from .ports import EvidencePort, EvidenceUnavailable, GraphUnavailable
from .prompts import (
    PROMPT_VERSION,
    SYSTEM_PROMPTS,
    TURN_INSTRUCTIONS,
    platform_block,
    render_documents,
)
from .tool_schemas import TOOL_ARGS, TOOL_DESCRIPTIONS, TOOL_SCHEMA_VERSION
from .tools import ROLE_RANK, DecisionToolbox
from .validation import ValidationInputs, ValidationReport, validate_output

_T = TypeVar("_T")

# Pydantic AI's own retry ceilings stay above the platform's repair allowance and
# turn limits, so the decision ledger and ``max_repairs`` are what end a run.
RETRY_CEILING = 1000


# --------------------------------------------------------------------------- #
# Event loop
# --------------------------------------------------------------------------- #


class AgentLoop:
    """One background event loop that runs every agent conversation of the process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None

    def _ensure(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None or self._thread is None or not self._thread.is_alive():
                loop = asyncio.new_event_loop()
                thread = threading.Thread(
                    target=loop.run_forever, name="agent-event-loop", daemon=True
                )
                thread.start()
                self._loop, self._thread = loop, thread
            return self._loop

    def run(self, coro: Coroutine[Any, Any, _T]) -> _T:
        """Run ``coro`` on the agent loop and wait for it (exceptions propagate unchanged)."""
        loop = self._ensure()
        if threading.current_thread() is self._thread:
            coro.close()
            raise RuntimeError("an agent run cannot wait on the agent event loop itself")
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result()
        except BaseException:
            future.cancel()
            raise


AGENT_LOOP = AgentLoop()


# --------------------------------------------------------------------------- #
# Failures
# --------------------------------------------------------------------------- #


class DecisionFailure(Exception):
    def __init__(self, outcome: DecisionOutcome, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.outcome = outcome
        self.reasons = reasons


class TaskFailure(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status = status
        self.reason = reason


_TRANSIENT = (
    ModelRateLimitError,
    ModelUnavailableError,
    ModelServerError,
    ModelConnectionError,
    ModelRequestTimeout,
)


def is_transient(exc: ModelAPIError) -> bool:
    """Retryable provider failures: rate limits, overload/5xx, network errors, timeouts."""
    if isinstance(exc, ModelQuotaExceededError):
        return False
    if isinstance(exc, _TRANSIENT):
        return True
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and (status == 429 or status >= 500)


def provider_error_kind(exc: ModelAPIError) -> str:
    kind = getattr(exc, "error_kind", None)
    if isinstance(kind, str):
        return kind
    if isinstance(exc, (ModelTimeoutError, ModelRequestTimeout)):
        return "timeout"
    return "provider_error"


# --------------------------------------------------------------------------- #
# Conversation state
# --------------------------------------------------------------------------- #


@dataclass
class Conversation:
    """One agent's conversation: history, repair allowance and the current run's turn state."""

    role: str
    allowance: Optional[TaskAllowance] = None
    repairs_left: int = 0
    task: bool = False  # specialist task: exhausted repairs fail the task, not the decision
    history: list[ModelMessage] = field(default_factory=list)
    shown: set[str] = field(default_factory=set)  # chunk ids whose text this agent has seen
    scenarios: list[dict] = field(default_factory=list)  # ok run_scenario outputs
    # current run
    answers: dict[str, type[BaseModel]] = field(default_factory=dict)
    tool_turns: int = 0
    tool_turns_used: int = 0
    tools_closed: bool = False
    tool_turn_active: bool = False  # the latest reply was a tool turn: its calls may run
    base_purpose: Optional[str] = None
    pending_repair: bool = False
    last_attempt_id: Optional[str] = None
    report: Optional[ValidationReport] = None

    def start_run(self, answers: Sequence[AnswerTool], *, tool_turns: int, purpose=None) -> None:
        self.answers = {a.name: a.model for a in answers}
        self.tool_turns = tool_turns
        self.tool_turns_used = 0
        self.tools_closed = False
        self.tool_turn_active = False
        self.base_purpose = purpose
        self.pending_repair = False
        self.report = None

    @property
    def tools_open(self) -> bool:
        return not self.tools_closed and self.tool_turns_used < self.tool_turns

    def next_purpose(self, function_tools: bool) -> str:
        if self.pending_repair:
            return "repair"
        if self.base_purpose:
            return self.base_purpose
        return "tool_selection" if function_tools else "synthesis"

    def malformed(self, reason: str) -> Exception:
        if self.task:
            return TaskFailure("failed", reason)
        return DecisionFailure(DecisionOutcome.FAILED_INVALID_OUTPUT, [reason])


def _answer_problem(model: type[BaseModel], call: ToolCallPart) -> Optional[str]:
    try:
        if isinstance(call.args, str):
            model.model_validate_json(call.args or "{}")
        else:
            model.model_validate(call.args or {})
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()[:8]
        )
        return f"schema violation: {problems}"
    return None


@dataclass
class _Reply:
    status: str  # ok | malformed
    error: Optional[str] = None
    tool_turn: bool = False
    denied: list[ToolCallPart] = field(default_factory=list)  # calls to tools not offered


def classify_reply(
    response: ModelResponse, params: ModelRequestParameters, answers: dict[str, type[BaseModel]]
) -> _Reply:
    """An answer, a tool turn, or a malformed reply (what Pydantic AI will send back)."""
    offered_answers = sorted(t.name for t in params.output_tools)
    functions = {t.name for t in params.function_tools}
    calls = [p for p in response.parts if isinstance(p, ToolCallPart)]
    answer_calls = [c for c in calls if c.tool_name in offered_answers]
    if answer_calls:
        problems = [_answer_problem(answers[c.tool_name], c) for c in answer_calls]
        if any(p is None for p in problems):
            return _Reply("ok")
        return _Reply("malformed", problems[0])
    if not calls:
        return _Reply("malformed", f"the reply calls no tool; answer with one of {offered_answers}")
    actions = [c.tool_name for c in calls if c.tool_name in ANSWER_TOOL_NAMES]
    if functions and len(actions) < len(calls):
        return _Reply(
            "ok", tool_turn=True, denied=[c for c in calls if c.tool_name not in functions]
        )
    if actions:
        return _Reply(
            "malformed",
            f"action {actions[0]!r} is not allowed in this turn; allowed: {offered_answers}",
        )
    return _Reply(
        "malformed",
        f"tool calls are not available in this turn; answer with one of {offered_answers}",
    )


def _refusal_detail(response: ModelResponse) -> str:
    details = response.provider_details or {}
    text = " ".join(getattr(p, "content", "") for p in response.parts if hasattr(p, "content"))
    return str(details.get("refusal") or text or "the model declined to answer")


# --------------------------------------------------------------------------- #
# Budgeted model
# --------------------------------------------------------------------------- #


class BudgetedModel(WrapperModel):
    """Each request of one conversation is a generation attempt on the decision ledger."""

    def __init__(self, session: "DecisionSession", conv: Conversation):
        super().__init__(session.model.base)
        self.session = session
        self.conv = conv

    @asynccontextmanager
    async def request_stream(self, *args: Any, **kwargs: Any):
        raise NotImplementedError("budgeted agent runs do not stream")
        yield  # pragma: no cover

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: Optional[ModelSettings],
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        session, conv = self.session, self.conv
        settings, ledger, label = session.settings, session.ledger, session.model
        params = model_request_parameters
        role = conv.role
        purpose = conv.next_purpose(bool(params.function_tools))
        conv.pending_repair = False
        conv.tool_turn_active = False
        retries = 0
        while True:
            attempt_id, seq = session.attempt_id(role)
            started = session.started()
            out_tokens = session.output_cap(conv)
            if out_tokens < settings.min_output_tokens_per_call:
                session.denied(role, seq, attempt_id, purpose, started, "output_tokens")
                raise BudgetExceeded("output_tokens", f"{role}:{purpose}: output token budget left")
            estimate = worst_case_tokens(request_text(messages, params))
            cost = ledger.estimate_cost(label.provider, label.model, estimate, out_tokens)
            try:
                reservation = ledger.reserve(
                    f"{role}:{purpose}",
                    allowance=conv.allowance,
                    cost=cost or Decimal("0"),
                    generation_calls=1,
                    input_tokens=estimate,
                    output_tokens=out_tokens,
                )
            except BudgetExceeded as exc:
                session.denied(role, seq, attempt_id, purpose, started, exc.resource)
                raise
            meta = RequestMetadata(session.binding.decision_id, role, purpose, PROMPT_VERSION, seq)
            capped = merge_model_settings(model_settings, ModelSettings(max_tokens=out_tokens))
            # Every reservation is settled exactly once: committed with the reported usage,
            # with no usage for a provider error, or - for an unexpected exception - as one
            # attempted call in the ``finally`` below.
            try:
                with request_scope(meta):
                    response = await self.wrapped.request(messages, capped, params)
            except ModelAPIError as exc:
                ledger.commit(reservation, generation_calls=1, input_tokens=0, output_tokens=0)
                kind = provider_error_kind(exc)
                session.record_attempt(
                    role,
                    seq,
                    attempt_id,
                    purpose,
                    started,
                    status="timeout" if kind == "timeout" else "provider_error",
                    error=f"{kind}: {str(exc)[:300]}",
                )
                if ledger.exhausted:
                    raise BudgetExceeded(
                        ledger.exhausted, "provider usage exceeded a ceiling"
                    ) from exc
                if is_transient(exc) and retries < settings.max_provider_retries:
                    retries += 1
                    if settings.timing == "wall":
                        await asyncio.sleep(
                            min(
                                settings.retry_backoff_seconds * retries,
                                max(0.0, ledger.seconds_left()),
                            )
                        )
                    continue
                raise DecisionFailure(
                    DecisionOutcome.FAILED_DEPENDENCY,
                    [f"{kind}:{role}:{purpose}", str(exc)[:300]],
                ) from exc
            else:
                usage = response.usage
                model_name = response.model_name or label.model
                cost = ledger.estimate_cost(
                    label.provider, model_name, usage.input_tokens, usage.output_tokens
                )
                if cost is None and model_name != label.model:
                    cost = ledger.estimate_cost(
                        label.provider, label.model, usage.input_tokens, usage.output_tokens
                    )
                ledger.commit(
                    reservation,
                    cost=cost,
                    generation_calls=1,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                )
            finally:
                if not reservation.settled:  # unexpected exception from the model
                    ledger.commit(reservation, generation_calls=1)
            return self._settle(response, params, attempt_id, seq, purpose, started)

    def _settle(self, response, params, attempt_id, seq, purpose, started) -> ModelResponse:
        session, conv = self.session, self.conv
        ledger, role = session.ledger, conv.role
        common = dict(
            model=response.model_name or session.model.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            duration_ms=response_latency_ms(response),
            recorded_response_id=(response.metadata or {}).get("recordedResponseId"),
        )
        if response.finish_reason == "content_filter":
            detail = _refusal_detail(response)
            session.record_attempt(
                role,
                seq,
                attempt_id,
                purpose,
                started,
                status="provider_error",
                error=f"provider_refusal: {detail[:300]}",
                **common,
            )
            if ledger.exhausted:
                raise BudgetExceeded(ledger.exhausted, "provider usage exceeded a ceiling")
            raise DecisionFailure(
                DecisionOutcome.FAILED_DEPENDENCY,
                [f"provider_refusal:{role}:{purpose}", detail[:300]],
            )
        reply = classify_reply(response, params, conv.answers)
        session.record_attempt(
            role,
            seq,
            attempt_id,
            purpose,
            started,
            status=reply.status,
            error=reply.error[:500] if reply.error else None,
            raw=response_text(response),
            **common,
        )
        conv.last_attempt_id = attempt_id
        if ledger.exhausted:
            raise BudgetExceeded(ledger.exhausted, "provider usage exceeded a ceiling")
        if reply.status == "malformed":
            if conv.repairs_left <= 0:
                raise conv.malformed(f"malformed_output_after_repairs:{role}:{reply.error}")
            conv.repairs_left -= 1
            conv.pending_repair = True
        elif reply.tool_turn:
            conv.tool_turns_used += 1
            conv.tool_turn_active = True
            # Calls to tools the turn does not offer never reach the toolset (Pydantic AI
            # answers them with a retry); the toolbox records them as policy denials.
            for call in reply.denied:
                args = tool_call_args(call)
                session.toolbox.call(
                    role,
                    call.tool_name,
                    args if isinstance(args, dict) else {"arguments": args},
                    allowance=conv.allowance,
                )
        return response


# --------------------------------------------------------------------------- #
# Decision tools
# --------------------------------------------------------------------------- #

_ANY_ARGS = SchemaValidator(core_schema.dict_schema())


@lru_cache(maxsize=None)
def tool_definition(name: str) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        parameters_json_schema=TOOL_ARGS[name].model_json_schema(),
        description=TOOL_DESCRIPTIONS[name],
        sequential=True,
    )


class DecisionToolset(AbstractToolset[Any]):
    """The role's permitted platform tools as native function tools.

    Arguments are validated by the toolbox against the typed schemas (an invalid
    call is a recorded ``error`` result the model can correct), never by Pydantic
    AI, so every call - valid or not - leaves a trace.
    """

    def __init__(self, session: "DecisionSession", conv: Conversation):
        self.session = session
        self.conv = conv

    @property
    def id(self) -> str:
        return "decision-tools"

    async def get_tools(self, ctx) -> dict[str, ToolsetTool[Any]]:
        if not self.conv.tools_open:
            return {}
        return {
            name: ToolsetTool(
                toolset=self,
                tool_def=tool_definition(name),
                max_retries=RETRY_CEILING,
                args_validator=_ANY_ARGS,
            )
            for name in self.session.toolbox.allowed_tools(self.conv.role)
        }

    async def call_tool(self, name: str, tool_args: dict[str, Any], ctx, tool) -> Any:
        conv, session = self.conv, self.session
        if not conv.tool_turn_active:  # e.g. function calls next to a rejected answer
            return {
                "status": "not_executed",
                "output": {"error": "function tools run only in a tool turn"},
            }
        outcome = session.toolbox.call(conv.role, name, tool_args, allowance=conv.allowance)
        if name == "run_scenario" and outcome.status == "ok":
            conv.scenarios.append(outcome.payload)
        content = {"status": outcome.status, "output": outcome.payload}
        documents = session.new_documents(conv, outcome.documents)
        if documents:
            return ToolReturn(return_value=content, content=documents)
        return content


# --------------------------------------------------------------------------- #
# Decision session
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AgentSettings:
    strategy_id: str
    retrieval_mode: RetrievalMode
    strategy_tools: frozenset[str]
    team: bool = False
    mandatory_retrieval: bool = True
    initial_query: str = ""
    initial_max_chunks: int = 6
    initial_max_tokens: int = 4000
    max_tool_turns: int = 2
    specialist_tool_turns: int = 1
    max_repairs: int = 2
    max_provider_retries: int = 1
    max_output_tokens_per_call: int = 2048
    min_output_tokens_per_call: int = 256
    lead_synthesis_input_reserve: int = 2000
    on_insufficient_evidence: str = "abstain"  # abstain | review
    on_contradictory_evidence: str = "review"  # review | abstain
    support_threshold: Decimal = Decimal("0.5")
    require_quotes: bool = True
    timing: str = "logical"  # logical | wall
    reviewer_workflow: str = "parallel_v1"
    retry_backoff_seconds: float = 1.0


class DecisionSession:
    """Runtime state of one decision (thread-safe where specialists share it)."""

    ROLE_REQUIRED = {
        "macro_researcher": ("get_market_features",),
        "critical_reviewer": ("get_portfolio_risk",),
    }

    def __init__(
        self,
        settings: AgentSettings,
        model: AgentModel,
        toolbox: DecisionToolbox,
        ledger: BudgetLedger,
        *,
        evidence: Optional[EvidencePort] = None,
    ):
        self.settings = settings
        self.model = model
        self.toolbox = toolbox
        self.ledger = ledger
        self.evidence = evidence
        self.binding = toolbox.binding
        self._lock = threading.RLock()
        self._attempts: list[tuple[tuple, DecisionAttempt]] = []
        self._seq: dict[str, int] = {}
        self.validation: list[ValidationResult] = []
        self.specialist_tasks: list[SpecialistTask] = []
        self.raw_outputs: dict[str, str] = {}
        self.latency_ms = 0
        self.required: dict[str, dict] = {}
        self.last_report: Optional[ValidationReport] = None
        self.phase = 0
        self.parallel = False  # concurrent specialists: order by role, not by time
        self._clock = 0

    # ------------------------------------------------------------------ attempts

    def attempt_id(self, role: str) -> tuple[str, int]:
        with self._lock:
            seq = self._seq.get(role, 0) + 1
            self._seq[role] = seq
        return make_id("att", self.binding.decision_id, role, f"{seq:02d}"), seq

    def started(self) -> datetime:
        if self.settings.timing == "wall":
            return datetime.now(timezone.utc)
        return self.binding.decision_as_of

    def output_cap(self, conv: Conversation) -> int:
        remaining = self.ledger.remaining()["output_tokens"]
        if conv.allowance is not None:
            cap = conv.allowance.caps.get("output_tokens")
            if cap is not None:
                remaining = min(remaining, cap - conv.allowance.used["output_tokens"])
        return min(self.settings.max_output_tokens_per_call, remaining)

    def record_attempt(
        self,
        role: str,
        seq: int,
        attempt_id: str,
        purpose: str,
        started: datetime,
        *,
        status: str,
        error: Optional[str] = None,
        model: Optional[str] = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        duration_ms: int = 0,
        recorded_response_id: Optional[str] = None,
        raw: Optional[str] = None,
    ) -> None:
        attempt = DecisionAttempt(
            attempt_id=attempt_id,
            attempt_number=seq,
            agent_role=role,
            purpose=purpose,
            provider=self.model.provider,
            model=model or self.model.model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            started_at=started,
            duration_ms=duration_ms,
            status=status,
            recorded_response_id=recorded_response_id,
            error=error,
        )
        with self._lock:
            self._clock += 1
            if self.parallel:
                key = (self.phase, ROLE_RANK.get(role, 9), role, seq)
            else:
                key = (self.phase, 0, "", self._clock)
            self._attempts.append((key, attempt))
            if raw is not None:
                self.raw_outputs[attempt.attempt_id] = raw
            self.latency_ms += attempt.duration_ms

    def denied(self, role, seq, attempt_id, purpose, started, resource) -> None:
        self.record_attempt(
            role,
            seq,
            attempt_id,
            purpose,
            started,
            status="denied_budget",
            error=f"budget:{resource}",
        )

    def attempts(self) -> list[DecisionAttempt]:
        with self._lock:
            ordered = [a for _, a in sorted(self._attempts, key=lambda item: item[0])]
        return [a.model_copy(update={"attempt_number": n}) for n, a in enumerate(ordered, 1)]

    # ------------------------------------------------------------------ messages

    def context(self, role: str, **extra: Any) -> dict[str, Any]:
        b = self.binding
        keep = self.ROLE_REQUIRED.get(role)
        required = {k: v for k, v in self.required.items() if keep is None or k in keep}
        data = {
            "decisionId": b.decision_id,
            "strategyId": b.strategy_id,
            "role": role,
            "decisionAsOf": b.decision_as_of.isoformat(),
            "sessionDate": b.session_date.isoformat() if b.session_date else None,
            "retrievalMode": self.settings.retrieval_mode.value,
            "curveSnapshotId": b.curve_snapshot_id,
            "portfolioSnapshotId": b.portfolio_snapshot_id,
            "marketSnapshotId": b.market_snapshot_id,
            "outputContract": OUTPUT_CONTRACT_VERSION,
            "toolSchemaVersion": TOOL_SCHEMA_VERSION,
            "allowedScenarioIds": sorted(SCENARIO_LIBRARY_V1),
            "required": required,
        }
        data.update(extra)
        return data

    def turn(self, conv: Conversation, purpose: str, tool_turns: int) -> str:
        if conv.allowance is not None:
            caps, used = conv.allowance.caps, conv.allowance.used
            remaining = {k: caps[k] - used[k] for k in sorted(caps)}
        else:
            remaining = self.ledger.remaining()
        return platform_block(
            "turn",
            {
                "role": conv.role,
                "purpose": purpose,
                "instruction": TURN_INSTRUCTIONS.get(purpose, ""),
                "toolTurns": tool_turns,
                "remainingBudget": remaining,
            },
        )

    def new_documents(self, conv: Conversation, documents) -> list[str]:
        delivered = self.toolbox.delivered_chunks()
        items = []
        for chunk in documents:
            if chunk.chunk_id in conv.shown or chunk.chunk_id not in delivered:
                continue
            conv.shown.add(chunk.chunk_id)
            items.append((delivered[chunk.chunk_id][0], chunk))
        return render_documents(items)

    def all_unseen_documents(self, conv: Conversation) -> list[str]:
        delivered = self.toolbox.delivered_chunks()
        return self.new_documents(
            conv, [c for _, c in sorted(delivered.values(), key=lambda x: (x[0], x[1].chunk_id))]
        )

    # ------------------------------------------------------------------ platform steps

    def required_tools(self, role: str) -> None:
        for tool in ("get_portfolio_risk", "get_market_features"):
            if tool in self.toolbox.allowed_tools(role):
                outcome = self.toolbox.call(role, tool, {})
                if outcome.status == "ok":
                    self.required[tool] = outcome.payload

    def mandatory_retrieval(self, role: str, question: str):
        """Returns delivered documents; raises DecisionFailure for dependency failures."""
        s = self.settings
        try:
            outcome = self.toolbox.call(
                role,
                "retrieve_evidence",
                {"question": question},
                retrieval_limits=(s.initial_max_chunks, s.initial_max_tokens),
            )
        except GraphUnavailable as exc:
            raise DecisionFailure(
                DecisionOutcome.FAILED_DEPENDENCY,
                [
                    "graph_retrieval_unavailable",
                    f"retrieval_mode:{s.retrieval_mode.value}",
                    "no_fallback_to_hybrid_rag_v1",
                    str(exc)[:300],
                ],
            ) from exc
        except EvidenceUnavailable as exc:
            raise DecisionFailure(
                DecisionOutcome.FAILED_DEPENDENCY,
                [
                    "evidence_unavailable",
                    f"retrieval_mode:{s.retrieval_mode.value}",
                    str(exc)[:300],
                ],
            ) from exc
        if outcome.status != "ok":
            raise DecisionFailure(
                DecisionOutcome.FAILED_DEPENDENCY,
                [f"mandatory_retrieval_{outcome.status}", str(outcome.payload.get("error"))[:300]],
            )
        return outcome.documents

    def validate(self, out, attempt_label: str, *, research_note=False) -> ValidationReport:
        vin = ValidationInputs(
            toolbox=self.toolbox,
            retrieval_mode=self.settings.retrieval_mode,
            evidence=self.evidence,
            require_quotes=self.settings.require_quotes,
            support_threshold=self.settings.support_threshold,
            research_note=research_note,
        )
        report = validate_output(out, vin, attempt_label)
        with self._lock:
            proposal = getattr(out, "proposal", None)
            if proposal is not None:
                self.validation.append(
                    ValidationResult(
                        step="original_proposal",
                        passed=True,
                        severity="info",
                        details=[f"attempt:{attempt_label}", canonical_json(proposal.model_dump())],
                    )
                )
            self.validation.extend(report.results)
        self.last_report = report
        return report

    # ------------------------------------------------------------------ agent runs

    def run(
        self,
        conv: Conversation,
        prompt: list[str],
        answers: Sequence[AnswerTool[AnswerT]],
        *,
        tool_turns: int,
        purpose: Optional[str] = None,
        validate: bool = False,
        research_note: bool = False,
    ) -> AnswerT:
        """One Pydantic AI run of ``conv``: tool turns, an answer, repairs; returns the answer."""
        conv.start_run(answers, tool_turns=tool_turns, purpose=purpose)
        offered = tool_turns > 0 and bool(self.toolbox.allowed_tools(conv.role))
        first = purpose or ("tool_selection" if offered else "synthesis")
        text = "\n\n".join(prompt + [self.turn(conv, first, tool_turns if offered else 0)])
        agent = Agent(
            BudgetedModel(self, conv),
            output_type=[
                ToolOutput(
                    a.model, name=a.name, description=a.description, max_retries=RETRY_CEILING
                )
                for a in answers
            ],
            instructions=SYSTEM_PROMPTS[conv.role],
            toolsets=[DecisionToolset(self, conv)],
            retries={"tools": RETRY_CEILING, "output": RETRY_CEILING},
            end_strategy="early",
        )
        if validate:

            async def check(out):
                report = self.validate(out, conv.last_attempt_id or "", research_note=research_note)
                conv.report = report
                if report.blocking and conv.repairs_left > 0:
                    conv.repairs_left -= 1
                    conv.pending_repair = True
                    conv.tools_closed = True
                    raise ModelRetry(
                        platform_block(
                            "validation_feedback",
                            {
                                "errors": report.blocking,
                                "invalidIds": report.invalid_ids,
                                "policyRejected": report.policy_rejected,
                            },
                        )
                    )
                return out

            agent.output_validator(check)
        try:
            result = AGENT_LOOP.run(
                agent.run(
                    text,
                    message_history=conv.history or None,
                    usage_limits=UsageLimits(request_limit=None),
                )
            )
        except UnexpectedModelBehavior as exc:
            raise conv.malformed(f"unexpected_model_behavior:{conv.role}:{str(exc)[:300]}") from exc
        conv.history = list(result.all_messages())
        return cast(AnswerT, result.output)
