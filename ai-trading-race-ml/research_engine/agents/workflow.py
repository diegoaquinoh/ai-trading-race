"""Agent workflows: single agent (spec 10.3), bounded team (10.4), research note.

Every agent conversation is a Pydantic AI run (``runtime.py``): native function
tools for the platform tools, native output tools for answers, a budgeted
``WrapperModel`` that turns every model request into a generation attempt on
the shared decision ledger.

Single agent:

1. required numerical tools on the frozen snapshot (own portfolio risk, market
   features) - recorded tool calls, no model call;
2. mandatory retrieval with the strategy's fixed query template when the
   strategy uses evidence (graph failure -> ``failed_dependency``, never a
   silent RAG fallback; an empty bundle -> configured abstention/review);
3. one run: up to ``max_tool_turns`` tool turns (scenarios, valuation, further
   evidence), then the ``final`` answer once the tools are withdrawn;
4. validation (``validation.py``) in the run's output validator; blocking
   failures and malformed replies may be repaired while the repair allowance
   and the decision budget last.

Team (``llm_team``): the lead runs steps 1-2, assigns at most
``max_specialist_invocations`` tasks to registered roles (``delegate`` /
``decline_delegation``; depth one, specialists cannot delegate), reserves its
synthesis capacity, splits the rest of the decision budget into per-task
allowances, runs the specialists (``parallel_v1``: concurrently;
``sequential_on_draft_v1``: macro researcher, lead draft, reviewer on the draft)
and synthesizes one note and decision in the same lead conversation.

Every model request - assignment, tool selection, specialist turns, synthesis,
malformed replies and repairs - is a generation attempt on the shared ledger.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from research_engine.contracts.decisions import (
    DecisionAttempt,
    DecisionOutcome,
    Proposal,
    ResearchNote,
    ResearchStatus,
    RetrievalMode,
    SpecialistTask,
    ValidationResult,
)
from research_engine.contracts.portfolio import DecisionAction, PolicyEvaluation
from research_engine.simulation.clock import make_id

from .budget import BudgetExceeded, TaskAllowance
from .models import request_text, worst_case_tokens
from .output import (
    DECLINE_ANSWER,
    DELEGATE_ANSWER,
    FINAL_ANSWER,
    NOTE_ANSWER,
    OUTPUT_CONTRACT_VERSION,
    REPORT_ANSWER,
    DelegateOut,
    FinalOut,
    ReportOut,
)
from .ports import EvidenceUnavailable, GraphUnavailable
from .prompts import evidence_index_entry, platform_block, render_documents
from .runtime import (
    AgentSettings,
    Conversation,
    DecisionFailure,
    DecisionSession,
    TaskFailure,
)
from .validation import ValidationReport

__all__ = [
    "AgentSettings",
    "DecisionFailure",
    "DecisionRun",
    "DecisionSession",
    "REVIEWER_WORKFLOWS",
    "SPECIALIST_ROLES",
    "TaskFailure",
    "map_outcome",
    "run_research_note",
    "run_single",
    "run_team",
]

SPECIALIST_ROLES = ("macro_researcher", "critical_reviewer")
REVIEWER_WORKFLOWS = ("parallel_v1", "sequential_on_draft_v1")


@dataclass
class DecisionRun:
    outcome: DecisionOutcome
    reasons: list[str]
    note: Optional[ResearchNote]
    proposal: Optional[Proposal]
    policy_evaluation: Optional[PolicyEvaluation]
    attempts: list[DecisionAttempt]
    validation: list[ValidationResult]
    specialist_tasks: list[SpecialistTask]
    latency_ms: int
    raw_outputs: dict[str, str] = field(default_factory=dict)


def _evidence_index(session: DecisionSession) -> list[dict]:
    return [
        evidence_index_entry(b, c)
        for b, c in sorted(
            session.toolbox.delivered_chunks().values(), key=lambda x: (x[0], x[1].chunk_id)
        )
    ]


# --------------------------------------------------------------------------- #
# Outcome mapping
# --------------------------------------------------------------------------- #


def _evidence_outcome(kind: str, settings: AgentSettings) -> DecisionOutcome:
    choice = (
        settings.on_contradictory_evidence
        if kind == "contradictory"
        else (settings.on_insufficient_evidence)
    )
    return (
        DecisionOutcome.REVIEW_REQUIRED
        if choice == "review"
        else DecisionOutcome.ABSTAINED_INSUFFICIENT_EVIDENCE
    )


def map_outcome(parsed: FinalOut, report: ValidationReport, session: DecisionSession):
    settings = session.settings
    if report.blocking:
        return DecisionOutcome.FAILED_INVALID_OUTPUT, list(report.blocking), None, None
    if parsed.status == "contradictory_evidence":
        return _evidence_outcome("contradictory", settings), ["contradictory_evidence"], None, None
    if parsed.status == "insufficient_evidence" or parsed.decision == "abstain":
        return (
            _evidence_outcome("insufficient", settings),
            [f"model_abstained:{parsed.status}"],
            None,
            None,
        )
    if parsed.decision == "hold":
        proposal = report.proposal or Proposal(action=DecisionAction.HOLD)
        evaluation = report.policy_evaluation or session.toolbox.policy_dry_run(
            DecisionAction.HOLD, []
        )
        return DecisionOutcome.COMPLETED_HOLD, ["explicit_hold"], proposal, evaluation
    if report.review_flags:
        return (
            DecisionOutcome.REVIEW_REQUIRED,
            list(report.review_flags),
            report.proposal,
            report.policy_evaluation,
        )
    return (
        DecisionOutcome.COMPLETED_PROPOSAL,
        ["validated_proposal"],
        report.proposal,
        report.policy_evaluation,
    )


def _empty_note(gap: str, run_ids: list[str]) -> ResearchNote:
    return ResearchNote(
        status=ResearchStatus.INSUFFICIENT_EVIDENCE,
        coverage_gaps=[gap],
        retrieval_run_ids=run_ids,
        explanation="Mandatory retrieval delivered no eligible passages; no model call was made.",
    )


# --------------------------------------------------------------------------- #
# Single agent
# --------------------------------------------------------------------------- #


def run_single(session: DecisionSession) -> DecisionRun:
    s = session.settings
    role = "single"
    conv = Conversation(role, repairs_left=s.max_repairs)

    def body():
        session.required_tools(role)
        prompt = [platform_block("context", session.context(role))]
        if s.retrieval_mode != RetrievalMode.NONE and s.mandatory_retrieval:
            documents = session.mandatory_retrieval(role, s.initial_query)
            if not documents:
                return (
                    _evidence_outcome("insufficient", s),
                    ["mandatory_retrieval_empty"],
                    _empty_note(
                        "mandatory retrieval returned no eligible passages",
                        list(session.toolbox.retrieval_run_ids),
                    ),
                    None,
                    None,
                )
            prompt += session.new_documents(conv, documents)
        parsed = session.run(
            conv, prompt, [FINAL_ANSWER], tool_turns=s.max_tool_turns, validate=True
        )
        report = conv.report
        outcome, reasons, proposal, evaluation = map_outcome(parsed, report, session)
        return outcome, reasons, report.note, proposal, evaluation

    return _guard(session, body)


def _guard(session: DecisionSession, body) -> DecisionRun:
    note = proposal = evaluation = None
    try:
        outcome, reasons, note, proposal, evaluation = body()
    except BudgetExceeded as exc:
        session.ledger.mark_exhausted(exc.resource)
        outcome, reasons = DecisionOutcome.FAILED_BUDGET, [
            f"budget_exhausted:{exc.resource}",
            str(exc),
        ]
    except DecisionFailure as failure:
        outcome, reasons = failure.outcome, failure.reasons
    except GraphUnavailable as exc:
        outcome = DecisionOutcome.FAILED_DEPENDENCY
        reasons = ["graph_retrieval_unavailable", "no_fallback_to_hybrid_rag_v1", str(exc)[:300]]
    except EvidenceUnavailable as exc:
        outcome, reasons = DecisionOutcome.FAILED_DEPENDENCY, [
            "evidence_unavailable",
            str(exc)[:300],
        ]
    if note is None and session.last_report is not None:
        note = session.last_report.note
    return DecisionRun(
        outcome=outcome,
        reasons=reasons,
        note=note,
        proposal=proposal,
        policy_evaluation=evaluation,
        attempts=session.attempts(),
        validation=list(session.validation),
        specialist_tasks=sorted(
            session.specialist_tasks, key=lambda t: SPECIALIST_ROLES.index(t.role)
        ),
        latency_ms=session.latency_ms,
        raw_outputs=dict(session.raw_outputs),
    )


TOKEN_SHARES = {"macro_researcher": Decimal("0.6"), "critical_reviewer": Decimal("0.4")}
SHARED_BY_WEIGHT = (
    "input_tokens",
    "output_tokens",
    "evidence_calls",
    "unique_evidence_chunks",
    "evidence_tokens",
)


def _split_allowances(session: DecisionSession, roles: list[str]) -> dict[str, TaskAllowance]:
    """Deterministic per-task blocks whose sum never exceeds the remaining budget.

    Call counts are split evenly; token and evidence resources by role weight
    (``TOKEN_SHARES``, renormalized over the accepted roles) because the macro
    researcher reads passages while the reviewer works from exposures.
    """
    remaining = session.ledger.remaining()
    n = max(1, len(roles))
    total = sum((TOKEN_SHARES[r] for r in roles), Decimal(0))
    ordered = sorted(roles, key=lambda r: (-TOKEN_SHARES[r], r))
    caps: dict[str, dict[str, int]] = {r: {} for r in roles}
    for name, value in remaining.items():
        if name in SHARED_BY_WEIGHT:
            parts = {r: int(Decimal(value) * TOKEN_SHARES[r] / total) for r in roles}
        else:
            parts = {r: value // n for r in roles}
        parts[ordered[0]] += value - sum(parts.values())  # remainder to the largest share
        for role in roles:
            caps[role][name] = parts[role]
    out = {role: TaskAllowance(label=f"task:{role}", caps=caps[role]) for role in roles}
    return out


def _report_payload(role: str, status: str, report: Optional[ReportOut], scenarios) -> dict:
    data = {"role": role, "status": status, "scenarios": scenarios}
    if report is not None:
        data.update(
            {
                "findings": report.findings,
                "claims": [c.model_dump() for c in report.claims],
                "citations": [c.model_dump() for c in report.citations],
                "counterevidence": report.counterevidence,
                "coverageGaps": report.coverage_gaps,
                "objections": report.objections,
                "alternativeScenarios": report.alternative_scenarios,
                "unresolvedAssumptions": report.unresolved_assumptions,
                "calculationIds": report.calculation_ids,
            }
        )
    return data


def _run_specialist(
    session: DecisionSession,
    role: str,
    instruction: str,
    allowance: TaskAllowance,
    draft: Optional[dict] = None,
) -> tuple[SpecialistTask, dict]:
    s = session.settings
    tb = session.toolbox
    conv = Conversation(role, allowance=allowance, repairs_left=1, task=True)
    task_id = make_id("task", session.binding.decision_id, role)
    handoff = sorted({b for b, _ in tb.delivered_chunks().values()})
    status, error = "completed", None
    report: Optional[ReportOut] = None
    try:
        prompt = [
            platform_block("context", session.context(role)),
            platform_block("task", {"role": role, "instruction": instruction[:800]}),
        ]
        if draft is not None:
            prompt.append(platform_block("draft", draft))
        if role == "macro_researcher":
            prompt += session.all_unseen_documents(conv)
        else:  # the reviewer works from exposures and the evidence index, not passage text
            index = _evidence_index(session)
            if index:
                prompt.append(platform_block("evidence_index", index))
        report = session.run(
            conv,
            prompt,
            [REPORT_ANSWER],
            tool_turns=s.specialist_tool_turns,
            purpose="specialist",
        )
    except BudgetExceeded as exc:
        status, error = "denied_budget", f"budget:{exc.resource}"
    except TaskFailure as exc:
        status, error = exc.status, exc.reason
    except DecisionFailure as exc:
        if exc.outcome == DecisionOutcome.FAILED_DEPENDENCY and any(
            "graph" in r for r in exc.reasons
        ):
            raise
        status, error = "failed", "; ".join(exc.reasons)[:300]
    findings = [f[:300] for f in (report.findings if report else [])][:6]
    if error:
        findings.append(f"task_error:{error[:200]}")
    task = SpecialistTask(
        task_id=task_id,
        role=role,
        instruction=instruction[:800],
        input_snapshot_ids=[
            x
            for x in [session.binding.portfolio_snapshot_id, session.binding.curve_snapshot_id]
            + handoff
            if x
        ],
        expected_output_schema=f"{OUTPUT_CONTRACT_VERSION}:report",
        budget_reserved=dict(allowance.caps),
        status=status,
        findings=findings,
        claim_ids=[c.claim_id for c in report.claims] if report else [],
        usage=allowance.usage(),
    )
    return task, _report_payload(role, status, report, list(conv.scenarios))


def run_team(session: DecisionSession, budget) -> DecisionRun:
    s = session.settings
    role = "lead"
    conv = Conversation(role, repairs_left=s.max_repairs)
    tb = session.toolbox

    def body():
        session.required_tools(role)
        prompt = [platform_block("context", session.context(role))]
        documents = session.mandatory_retrieval(role, s.initial_query)
        if not documents:
            return (
                _evidence_outcome("insufficient", s),
                ["mandatory_retrieval_empty"],
                _empty_note(
                    "mandatory retrieval returned no eligible passages", list(tb.retrieval_run_ids)
                ),
                None,
                None,
            )
        # The lead assigns tasks from the evidence index; passage text reaches the lead
        # once, at synthesis, together with anything the specialists retrieved.
        prompt.append(platform_block("evidence_index", _evidence_index(session)))
        assignment = session.run(
            conv,
            prompt,
            [DELEGATE_ANSWER, DECLINE_ANSWER],
            tool_turns=0,
            purpose="task_assignment",
        )
        accepted: list[tuple[str, str]] = []
        if isinstance(assignment, DelegateOut):
            for index, task in enumerate(assignment.tasks):
                reason = None
                if budget.max_delegation_depth < 1:
                    reason = "delegation_depth_limit"
                elif task.role not in SPECIALIST_ROLES:
                    reason = "unregistered_role"
                elif task.role in {r for r, _ in accepted}:
                    reason = "duplicate_role"
                elif len(accepted) >= budget.max_specialist_invocations:
                    reason = "invocation_limit"
                if reason is None:
                    accepted.append((task.role, task.instruction))
                    continue
                session.specialist_tasks.append(
                    SpecialistTask(
                        task_id=make_id("task", session.binding.decision_id, f"skipped{index}"),
                        role=task.role if task.role in SPECIALIST_ROLES else "macro_researcher",
                        instruction=f"[{task.role}] {task.instruction}"[:800],
                        input_snapshot_ids=[],
                        expected_output_schema=f"{OUTPUT_CONTRACT_VERSION}:report",
                        budget_reserved={},
                        status="skipped",
                        findings=[f"skipped:{reason}"],
                    )
                )
        reports: list[dict] = []
        if accepted:
            reports = _delegate(session, conv, accepted)
        tb.phase = session.phase = 2
        pending = [platform_block("specialist_reports", {"reports": reports})]
        pending += session.all_unseen_documents(conv)
        parsed = session.run(conv, pending, [FINAL_ANSWER], tool_turns=0, validate=True)
        report = conv.report
        outcome, reasons, proposal, evaluation = map_outcome(parsed, report, session)
        return outcome, reasons, report.note, proposal, evaluation

    return _guard(session, body)


def _delegate(session: DecisionSession, conv: Conversation, accepted) -> list[dict]:
    s = session.settings
    tb = session.toolbox
    # Reserve the lead's final synthesis capacity before any specialist work.
    unseen = render_documents(
        sorted(tb.delivered_chunks().values(), key=lambda x: (x[0], x[1].chunk_id))
    )
    estimate = (
        worst_case_tokens("\n".join([request_text(conv.history)] + unseen))
        + s.lead_synthesis_input_reserve
    )
    hold = session.ledger.reserve(
        "lead:synthesis_reserve",
        generation_calls=1,
        input_tokens=estimate,
        output_tokens=s.max_output_tokens_per_call,
    )
    roles = [r for r, _ in accepted]
    instructions = dict(accepted)
    tb.phase = session.phase = 1
    results: dict[str, tuple[SpecialistTask, dict]] = {}
    try:
        if s.reviewer_workflow == "parallel_v1":
            allowances = _split_allowances(session, roles)
            tb.parallel = session.parallel = True
            try:
                with ThreadPoolExecutor(max_workers=len(roles)) as pool:
                    futures = {
                        role: pool.submit(
                            _run_specialist, session, role, instructions[role], allowances[role]
                        )
                        for role in roles
                    }
                    for role in roles:
                        results[role] = futures[role].result()
            finally:
                tb.parallel = session.parallel = False
        else:  # sequential_on_draft_v1: allowances are computed just before each task
            if "macro_researcher" in instructions:
                allowance = _split_allowances(session, roles)["macro_researcher"]
                results["macro_researcher"] = _run_specialist(
                    session, "macro_researcher", instructions["macro_researcher"], allowance
                )
            if "critical_reviewer" in instructions:
                draft = _lead_draft(session, conv, results)
                allowance = _split_allowances(session, ["critical_reviewer"])["critical_reviewer"]
                results["critical_reviewer"] = _run_specialist(
                    session,
                    "critical_reviewer",
                    instructions["critical_reviewer"],
                    allowance,
                    draft=draft,
                )
    finally:
        session.ledger.release(hold)
    reports = []
    for role in SPECIALIST_ROLES:
        if role in results:
            task, payload = results[role]
            session.specialist_tasks.append(task)
            reports.append(payload)
    return reports


def _lead_draft(session: DecisionSession, conv: Conversation, results) -> dict:
    """Sequential variant: the lead drafts a candidate the reviewer challenges."""
    reports = [results[r][1] for r in SPECIALIST_ROLES if r in results]
    pending = [platform_block("specialist_reports", {"reports": reports})]
    pending += session.all_unseen_documents(conv)
    draft = session.run(conv, pending, [FINAL_ANSWER], tool_turns=0)
    return {"draft": draft.model_dump(), "note": "candidate for review; not final"}


# --------------------------------------------------------------------------- #
# Research note (no order authority)
# --------------------------------------------------------------------------- #


def run_research_note(session: DecisionSession, question: str) -> DecisionRun:
    s = session.settings
    role = "research_note"
    conv = Conversation(role, repairs_left=s.max_repairs)

    def body():
        session.required_tools(role)
        prompt = [platform_block("context", session.context(role, question=question))]
        documents = session.mandatory_retrieval(role, question)
        if not documents:
            return (
                DecisionOutcome.ABSTAINED_INSUFFICIENT_EVIDENCE,
                ["mandatory_retrieval_empty"],
                _empty_note(
                    "retrieval returned no eligible passages",
                    list(session.toolbox.retrieval_run_ids),
                ),
                None,
                None,
            )
        prompt += session.new_documents(conv, documents)
        parsed = session.run(
            conv,
            prompt,
            [NOTE_ANSWER],
            tool_turns=min(1, s.max_tool_turns),
            validate=True,
            research_note=True,
        )
        report = conv.report
        if report.blocking:
            return (
                DecisionOutcome.FAILED_INVALID_OUTPUT,
                list(report.blocking),
                report.note,
                None,
                None,
            )
        outcome = {
            "supported": DecisionOutcome.COMPLETED_HOLD,
            "insufficient_evidence": DecisionOutcome.ABSTAINED_INSUFFICIENT_EVIDENCE,
            "contradictory_evidence": DecisionOutcome.REVIEW_REQUIRED,
        }[parsed.status]
        return outcome, [f"research_note:{parsed.status}"], report.note, None, None

    return _guard(session, body)
