"""AI strategies, bounded specialist team, typed tools, budgets and validation (M3, M6).

Importing this package registers ``llm_market``, ``llm_rag``, ``llm_graph`` and
``llm_team`` with the experiment strategy registry. Public entry points:

* :func:`create_llm_strategy` / :func:`build_llm_strategies` - strategies with an
  injected model source (``build_model("reference" | "recorded" | "anthropic" |
  "openai", ...)``, a Pydantic AI model plus provider/model labels) and evidence port;
* :func:`research_note` - cited research note, no order authority;
* :mod:`research_engine.agents.recording` - capture and replay recorded responses.

Every agent conversation is a Pydantic AI run (:mod:`research_engine.agents.runtime`):
native function tools for the platform tools, native output tools with output
validators for answers, and a budgeted ``WrapperModel`` per conversation.
"""

from __future__ import annotations

from .budget import BudgetExceeded, BudgetLedger, PriceSchedule, TaskAllowance
from .models import AgentModel, build_model
from .ports import EvidencePort, RetrievalEvidencePort, open_default_evidence_port
from .research_note import ResearchNoteResult, research_note
from .result import seal_result, verify_result
from .strategies import (
    LLM_STRATEGY_IDS,
    LlmStrategy,
    build_llm_strategies,
    create_llm_strategy,
)

__all__ = [
    "AgentModel",
    "BudgetExceeded",
    "BudgetLedger",
    "EvidencePort",
    "LLM_STRATEGY_IDS",
    "LlmStrategy",
    "PriceSchedule",
    "RetrievalEvidencePort",
    "TaskAllowance",
    "build_llm_strategies",
    "build_model",
    "create_llm_strategy",
    "open_default_evidence_port",
    "ResearchNoteResult",
    "research_note",
    "seal_result",
    "verify_result",
]
