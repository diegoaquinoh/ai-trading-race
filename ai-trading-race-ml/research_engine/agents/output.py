"""Structured answer contract (``agent-output-v2``).

Agents answer through native Pydantic AI *output tools*; the tool name is the
action and its arguments are validated against these models (unknown fields
are rejected, weights are decimal strings):

* ``final`` - research note, explicit decision (``propose``/``hold``/``abstain``)
  and optional proposal (:class:`FinalOut`); research notes use :class:`NoteOut`
  (no decision, no proposal, no order authority);
* ``delegate`` / ``decline_delegation`` - lead task assignment (llm_team);
* ``report`` - specialist findings (macro researcher, critical reviewer).

Platform data is gathered with native function tools (``fi-agent-tools-v1``);
there is no free-form ``call_tools`` answer any more. Answers contain findings,
claims, citations, calculations and concise explanations only: no
chain-of-thought is requested or stored. A reply that calls no answer tool, an
answer tool that is not offered in the turn or arguments that fail these models
is a malformed attempt that may be repaired within the decision budget.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

OUTPUT_CONTRACT_VERSION = "agent-output-v2"


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CitationOut(_Out):
    citation_id: str
    bundle_id: str
    chunk_id: str
    document_version_id: str
    quote: Optional[str] = None
    start_offset: Optional[int] = None
    end_offset: Optional[int] = None


class ClaimOut(_Out):
    claim_id: str
    text: str
    citation_ids: list[str]
    material: bool = True


class FindingOut(_Out):
    finding_id: str
    text: str
    calculation_ids: list[str]
    input_snapshot_ids: list[str] = Field(default_factory=list)


class HypothesisOut(_Out):
    hypothesis_id: str
    text: str
    assumptions: list[str]
    scenario_ids: list[str] = Field(default_factory=list)
    supporting_citation_ids: list[str] = Field(default_factory=list)


class WeightOut(_Out):
    security_id: str
    weight: str

    @field_validator("weight", mode="before")
    @classmethod
    def _weight_text(cls, value):
        if isinstance(value, bool):
            raise ValueError("weight must be a decimal string")
        if isinstance(value, float):
            return repr(value)
        if isinstance(value, int):
            return str(value)
        return value


class ProposalOut(_Out):
    action: Literal["HOLD", "REBALANCE"]
    target_weights: list[WeightOut] = Field(default_factory=list)
    supporting_claim_ids: list[str] = Field(default_factory=list)
    supporting_calculation_ids: list[str] = Field(default_factory=list)


class _NoteFields(_Out):
    status: Literal["supported", "insufficient_evidence", "contradictory_evidence"]
    claims: list[ClaimOut] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)
    numerical_findings: list[FindingOut] = Field(default_factory=list)
    hypotheses: list[HypothesisOut] = Field(default_factory=list)
    counterevidence: list[str] = Field(default_factory=list)
    coverage_gaps: list[str] = Field(default_factory=list)
    explanation: str


class FinalOut(_NoteFields):
    decision: Literal["propose", "hold", "abstain"]
    proposal: Optional[ProposalOut] = None


class NoteOut(_NoteFields):
    """Research-note synthesis: no decision, no proposal, no order authority."""


class TaskOut(_Out):
    role: str
    instruction: str


class DelegateOut(_Out):
    tasks: list[TaskOut] = Field(min_length=1, max_length=4)
    reason: str = ""


class DeclineOut(_Out):
    reason: str = ""


class ReportOut(_Out):
    findings: list[str]
    claims: list[ClaimOut] = Field(default_factory=list)
    citations: list[CitationOut] = Field(default_factory=list)
    counterevidence: list[str] = Field(default_factory=list)
    coverage_gaps: list[str] = Field(default_factory=list)
    objections: list[str] = Field(default_factory=list)
    alternative_scenarios: list[str] = Field(default_factory=list)
    unresolved_assumptions: list[str] = Field(default_factory=list)
    calculation_ids: list[str] = Field(default_factory=list)


AnswerT = TypeVar("AnswerT", bound=BaseModel)


@dataclass(frozen=True)
class AnswerTool(Generic[AnswerT]):
    """One output tool: its name (the action), argument model and description."""

    name: str
    model: type[AnswerT]
    description: str


FINAL_ANSWER = AnswerTool(
    "final",
    FinalOut,
    "Answer with the cited research note and the explicit decision (propose, hold or abstain) "
    "with its proposal.",
)
NOTE_ANSWER = AnswerTool(
    "final",
    NoteOut,
    "Answer with the cited research note. No decision and no proposal: no order authority.",
)
REPORT_ANSWER = AnswerTool(
    "report", ReportOut, "Report your findings on the assigned task to the team lead."
)
DELEGATE_ANSWER = AnswerTool(
    "delegate",
    DelegateOut,
    "Assign bounded tasks to the registered specialists (macro_researcher, critical_reviewer).",
)
DECLINE_ANSWER = AnswerTool(
    "decline_delegation", DeclineOut, "Decline delegation and synthesize without specialists."
)
ANSWER_TOOL_NAMES = frozenset({"final", "report", "delegate", "decline_delegation"})
