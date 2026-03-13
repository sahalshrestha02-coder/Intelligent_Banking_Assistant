"""
fincore/graph/state.py
───────────────────────
Shared TypedDict state for the FinCore LangGraph.
Every node reads from and writes to this single object.
"""

from __future__ import annotations
from typing import TypedDict, Annotated, Literal, Optional, Any
import operator
from datetime import datetime


class FinCoreState(TypedDict):

    # ── Input ──────────────────────────────────────────
    query:              str                          # raw customer query
    customer_id:        str                          # resolved customer ID
    session_id:         str                          # conversation thread ID

    # ── Routing ────────────────────────────────────────
    intent:             list[str]                    # ["loan_eligibility", "fraud_alert"]
    agents_to_run:      list[str]                    # ["loan", "fraud"]
    risk_level:         Literal["low","medium","high"]
    requires_human:     bool                         # triggers interrupt if True

    # ── Agent outputs (Annotated = merges across parallel agents) ──
    agent_outputs:      Annotated[dict[str, Any], lambda a, b: {**a, **b}]  # keyed by agent name, merges dicts

    # ── Audit trail (Annotated = accumulates across turns) ──
    mcp_calls_log:      Annotated[list[dict], operator.add]
    kg_queries_log:     Annotated[list[str],  operator.add]
    node_execution_log: Annotated[list[str],  operator.add]

    # ── Conversation memory ────────────────────────────
    conversation_history: Annotated[list[dict], operator.add]

    # ── Output ─────────────────────────────────────────
    final_response:     str
    citations:          list[str]                    # sources grounding the response
