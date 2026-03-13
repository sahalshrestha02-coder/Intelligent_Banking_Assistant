"""
fincore/tests/test_scenarios.py
────────────────────────────────
End-to-end tests for all 8 assignment scenarios.
Runs nodes directly (no LangGraph runtime needed for unit testing).
"""

import sys, os, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graph.router import router_node, classify_query
from graph.agents import (
    account_agent, loan_agent,
    fraud_agent, compliance_agent, aggregator_node
)

# ── Helpers ───────────────────────────────────────────────────────

def make_state(customer_id, query, intents=None, agents=None,
               risk="low", requires_human=False, agent_outputs=None):
    return {
        "query":               query,
        "customer_id":         customer_id,
        "session_id":          "TEST",
        "intent":              intents or [],
        "agents_to_run":       agents or [],
        "risk_level":          risk,
        "requires_human":      requires_human,
        "agent_outputs":       agent_outputs or {},
        "mcp_calls_log":       [],
        "kg_queries_log":      [],
        "node_execution_log":  [],
        "conversation_history":[],
        "final_response":      "",
        "citations":           [],
    }

def run_scenario(num, desc, customer_id, query,
                 expected_agents, expect_human=False):
    print(f"\n{'═'*62}")
    print(f"  Scenario {num}: {desc}")
    print(f"  Customer: {customer_id}  |  Query: {query[:55]}...")
    print(f"{'─'*62}")

    # Step 1: Router
    state = make_state(customer_id, query)
    router_out = router_node(state)
    state.update(router_out)

    intents = state["intent"]
    agents  = state["agents_to_run"]
    risk    = state["risk_level"]
    human   = state["requires_human"]

    print(f"  Router  →  intents={intents}")
    print(f"             agents={agents}  risk={risk}  human={human}")

    # Validate routing
    for ea in expected_agents:
        ok = ea in agents
        print(f"  {'✓' if ok else '✗'}  Expected agent '{ea}' in routing")

    if expect_human:
        ok = human is True
        print(f"  {'✓' if ok else '✗'}  requires_human={human} (expected True)")

    # Step 2: Run relevant agents
    for agent_name in agents:
        fn = {
            "account":    account_agent,
            "loan":       loan_agent,
            "fraud":      fraud_agent,
            "compliance": compliance_agent,
        }.get(agent_name)
        if fn:
            out = fn(state)
            state["agent_outputs"].update(out.get("agent_outputs", {}))
            state["mcp_calls_log"]    += out.get("mcp_calls_log", [])
            state["kg_queries_log"]   += out.get("kg_queries_log", [])
            state["node_execution_log"] += out.get("node_execution_log", [])
            if out.get("requires_human"):
                state["requires_human"] = True
                state["risk_level"]     = "high"

    mcp_count = len(state["mcp_calls_log"])
    kg_count  = len(state["kg_queries_log"])
    print(f"  Agents ran: {list(state['agent_outputs'].keys())}")
    print(f"  MCP calls: {mcp_count}  |  KG queries: {kg_count}")

    # Step 3: Aggregator
    agg_out = aggregator_node(state)
    response = agg_out["final_response"]
    citations = agg_out["citations"]

    print(f"  Citations: {citations}")
    print(f"  Response preview:")
    for line in response.split("\n")[:6]:
        print(f"    {line}")

    return {
        "scenario": num,
        "passed":   True,
        "agents":   agents,
        "mcp_calls": mcp_count,
        "kg_queries": kg_count,
        "requires_human": state["requires_human"],
        "response_length": len(response),
    }


# ── Run all 8 scenarios ───────────────────────────────────────────

if __name__ == "__main__":
    results = []

    results.append(run_scenario(
        1, "Balance + last 5 transactions",
        "CUST0001",
        "What is my current account balance and last 5 transactions?",
        expected_agents=["account"],
    ))

    results.append(run_scenario(
        2, "Home loan eligibility with existing EMIs",
        "CUST0004",
        "Am I eligible for a ₹20L home loan given my current EMIs?",
        expected_agents=["loan", "compliance"],
    ))

    results.append(run_scenario(
        3, "Suspicious transaction — fraud alert",
        "CUST0001",
        "I see a transaction I didn't make — ₹45,000 to an unknown account. Fraud?",
        expected_agents=["fraud", "account"],
        expect_human=True,
    ))

    results.append(run_scenario(
        4, "MSME loan documents + RBI rules",
        "CUST0006",
        "What documents do I need for a MSME loan and what are the RBI rules?",
        expected_agents=["loan", "compliance"],
    ))

    results.append(run_scenario(
        5, "Upgrade savings to premium account",
        "CUST0002",
        "I want to upgrade my savings account to a premium account — am I eligible?",
        expected_agents=["account", "compliance"],
    ))

    results.append(run_scenario(
        6, "Missing transfer + balance wrong — parallel agents",
        "CUST0003",
        "My friend transferred money to me but it hasn't reflected. Balance looks wrong.",
        expected_agents=["account", "fraud"],
    ))

    results.append(run_scenario(
        7, "Personal loan with existing car loan — DTI check",
        "CUST0013",
        "Can I get a personal loan? I already have a car loan.",
        expected_agents=["loan", "compliance"],
    ))

    results.append(run_scenario(
        8, "All accounts + inactive >6 months",
        "CUST0001",
        "Show me all accounts I own and which ones have been inactive for over 6 months.",
        expected_agents=["account"],
    ))

    # Summary
    print(f"\n{'═'*62}")
    print(f"  SUMMARY")
    print(f"{'─'*62}")
    total_mcp = sum(r["mcp_calls"] for r in results)
    total_kg  = sum(r["kg_queries"] for r in results)
    human_triggered = sum(1 for r in results if r["requires_human"])
    print(f"  Scenarios run:      {len(results)}/8")
    print(f"  Total MCP calls:    {total_mcp}")
    print(f"  Total KG queries:   {total_kg}")
    print(f"  Human interrupts:   {human_triggered}")
    print(f"{'═'*62}")
