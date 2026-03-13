"""
fincore/graph/graph.py
───────────────────────
Assembles the full FinCore LangGraph StateGraph.

Flow:
  START
    → router_node                        (intent classification)
        ├── [requires_human=True]  → human_review_node → END
        └── [requires_human=False] → agent dispatcher
              ├── account_agent   ─┐
              ├── loan_agent      ─┤  (parallel fan-out via Send)
              ├── fraud_agent     ─┤
              └── compliance_agent┘
                  → aggregator_node → END

Human-in-the-loop:
  graph.compile(interrupt_before=["human_review"])
  After human decision: graph.invoke(None, config, resume=True)
"""

from __future__ import annotations
import sys, os, uuid
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from langgraph.graph import StateGraph, START, END
# from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Send

from graph.state  import FinCoreState
from graph.router import router_node, should_interrupt
from graph.agents import (
    account_agent, loan_agent,
    fraud_agent, compliance_agent,
    human_review_node, aggregator_node,
)


# ── Fan-out: dispatch to agent nodes in parallel ──────────────────

def dispatch_agents(state: FinCoreState) -> list[Send]:
    """
    Returns a list of Send() objects — LangGraph executes them
    concurrently (parallel fan-out).
    Each Send targets a node name with the current state.
    """
    agents = state.get("agents_to_run", ["account"])
    node_map = {
        "account":    "account_agent",
        "loan":       "loan_agent",
        "fraud":      "fraud_agent",
        "compliance": "compliance_agent",
    }
    return [Send(node_map[a], state) for a in agents if a in node_map]


# ── Build graph ───────────────────────────────────────────────────

def build_graph() -> StateGraph:
    g = StateGraph(FinCoreState)

    # Register nodes
    g.add_node("router",           router_node)
    g.add_node("account_agent",    account_agent)
    g.add_node("loan_agent",       loan_agent)
    g.add_node("fraud_agent",      fraud_agent)
    g.add_node("compliance_agent", compliance_agent)
    g.add_node("human_review",     human_review_node)
    g.add_node("aggregator",       aggregator_node)

    # START → router
    g.add_edge(START, "router")

    # router → human_review OR agent dispatcher (Routing Condition 1)
    g.add_conditional_edges(
        "router",
        should_interrupt,
        {
            "human_review": "human_review",
            "agents":       "account_agent",   # fallback single; Send() handles multi
        }
    )

    # router → parallel agents via Send (Routing Condition 2: multi-intent)
    g.add_conditional_edges("router", dispatch_agents)

    # All agents converge at aggregator
    for agent in ["account_agent", "loan_agent",
                  "fraud_agent", "compliance_agent"]:
        g.add_edge(agent, "aggregator")

    # human_review → END (response already set in node)
    g.add_edge("human_review", END)

    # aggregator → END
    g.add_edge("aggregator", END)

    return g


# ── Compile ───────────────────────────────────────────────────────

def compile_graph(interrupt_for_human: bool = True):
    """
    Compile with optional checkpointer for persistent state.
    """
    g = build_graph()
    
    # Persistent SQLite checkpointer (disabled for now)
    # DB_PATH = os.path.join(os.path.dirname(__file__), "..", "fincore_state.db")
    # memory  = SqliteSaver.from_conn_string(DB_PATH)

    kwargs = {}  # = {"checkpointer": memory}
    if interrupt_for_human:
        kwargs["interrupt_before"] = ["human_review"]

    return g.compile(**kwargs)


# ── Entry points ──────────────────────────────────────────────────

def run(customer_id: str, query: str,
        session_id: str | None = None) -> dict:
    """
    Single-turn query entry point.

    Returns the final state dict including:
      - final_response   (str)
      - agent_outputs    (dict)
      - mcp_calls_log    (list)
      - kg_queries_log   (list)
      - node_execution_log (list)
    """
    graph      = compile_graph()
    session_id = session_id or str(uuid.uuid4())[:8]

    initial: FinCoreState = {
        "query":               query,
        "customer_id":         customer_id,
        "session_id":          session_id,
        "intent":              [],
        "agents_to_run":       [],
        "risk_level":          "low",
        "requires_human":      False,
        "agent_outputs":       {},
        "mcp_calls_log":       [],
        "kg_queries_log":      [],
        "node_execution_log":  [],
        "conversation_history":[],
        "final_response":      "",
        "citations":           [],
    }

    config = {"configurable": {"thread_id": session_id}}
    return graph.invoke(initial, config=config)


def stream(customer_id: str, query: str,
           session_id: str | None = None):
    """
    Streaming entry point — yields node-by-node updates.
    Useful for real-time UI.

    Usage:
        for event in stream("CUST0001", "What is my balance?"):
            print(event)
    """
    graph      = compile_graph()
    session_id = session_id or str(uuid.uuid4())[:8]

    initial: FinCoreState = {
        "query":               query,
        "customer_id":         customer_id,
        "session_id":          session_id,
        "intent":              [],
        "agents_to_run":       [],
        "risk_level":          "low",
        "requires_human":      False,
        "agent_outputs":       {},
        "mcp_calls_log":       [],
        "kg_queries_log":      [],
        "node_execution_log":  [],
        "conversation_history":[],
        "final_response":      "",
        "citations":           [],
    }

    config = {"configurable": {"thread_id": session_id}}
    for event in graph.stream(initial, config=config, stream_mode="updates"):
        yield event


def resume_after_human(session_id: str,
                        approved: bool,
                        reviewer_id: str = "ops_team") -> dict:
    """
    Resume graph execution after human review decision.
    Call this after fraud team has reviewed the case.

    Args:
        session_id:  the thread_id of the paused graph
        approved:    True = proceed, False = block permanently
        reviewer_id: ID of the human reviewer
    """
    graph  = compile_graph()
    config = {"configurable": {"thread_id": session_id}}

    # Inject human decision into state then resume
    update = {
        "node_execution_log": [
            f"[{datetime.now().strftime('%H:%M:%S')}] human_review RESUMED | "
            f"approved={approved} reviewer={reviewer_id}"
        ],
        "final_response": (
            "Your case has been reviewed by our fraud team. "
            "The transaction has been blocked and a chargeback initiated. "
            "You will receive a confirmation within 24 hours."
            if approved else
            "Your case has been reviewed. No fraudulent activity was confirmed. "
            "Your account access has been restored."
        ),
    }
    return graph.invoke(update, config=config)
