"""
fincore/tests/test_audit_and_latency.py
─────────────────────────────────────────
Deliverable 4:
  1. Audit trail for 3 queries (Scenarios 1, 3, 7)
     showing every node, MCP tool call, and KG query
  2. Latency measurement for all 8 scenarios
     Target: <4 seconds for 90% of queries
"""

import sys, os, time, json
from datetime import datetime
from typing import Any

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from graph.router import router_node
from graph.agents import (
    account_agent, loan_agent,
    fraud_agent, compliance_agent, aggregator_node
)

# ── Helpers ───────────────────────────────────────────────────────

AGENT_FNS = {
    "account":    account_agent,
    "loan":       loan_agent,
    "fraud":      fraud_agent,
    "compliance": compliance_agent,
}

def make_state(customer_id, query):
    return {
        "query": query, "customer_id": customer_id,
        "session_id": "AUDIT", "intent": [], "agents_to_run": [],
        "risk_level": "low", "requires_human": False,
        "agent_outputs": {}, "mcp_calls_log": [],
        "kg_queries_log": [], "node_execution_log": [],
        "conversation_history": [], "final_response": "", "citations": [],
    }

def run_full(customer_id, query):
    """Run all nodes, return (final_state, elapsed_ms)."""
    state   = make_state(customer_id, query)
    t_start = time.perf_counter()

    # Router
    out = router_node(state); state.update(out)

    # Agents
    for agent_name in state["agents_to_run"]:
        fn = AGENT_FNS.get(agent_name)
        if fn:
            out = fn(state)
            state["agent_outputs"].update(out.get("agent_outputs", {}))
            for k in ("mcp_calls_log","kg_queries_log","node_execution_log"):
                state[k] += out.get(k, [])
            if out.get("requires_human"):
                state["requires_human"] = True

    # Aggregator
    out = aggregator_node(state); state.update(out)

    elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
    return state, elapsed_ms


# ══════════════════════════════════════════════════════════════════
# PART 1 — AUDIT TRAILS (Scenarios 1, 3, 7)
# ══════════════════════════════════════════════════════════════════

AUDIT_SCENARIOS = [
    (1, "CUST0001", "What is my current account balance and last 5 transactions?"),
    (3, "CUST0001", "I see a transaction I didn't make — ₹45,000 to an unknown account. This looks like fraud."),
    (7, "CUST0013", "Can I get a personal loan? I already have a car loan and want to check if I qualify."),
]

def print_audit(num, customer_id, query):
    print(f"\n{'━'*70}")
    print(f"  AUDIT TRAIL — Scenario {num}")
    print(f"{'━'*70}")
    print(f"  Customer  : {customer_id}")
    print(f"  Query     : {query}")
    print(f"  Timestamp : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    state, elapsed = run_full(customer_id, query)

    # ── Node execution log ────────────────────────────
    print("  ┌─ NODE EXECUTION LOG")
    for i, entry in enumerate(state["node_execution_log"], 1):
        print(f"  │  {i:02d}. {entry}")
    print("  └─")
    print()

    # ── MCP calls ────────────────────────────────────
    print("  ┌─ MCP TOOL CALLS")
    for i, call in enumerate(state["mcp_calls_log"], 1):
        status_sym = "✓" if call["status"] == "ok" else "✗"
        print(f"  │  {i:02d}. [{status_sym}] {call['server']}.{call['tool']}")
        print(f"  │      params  : {call['params']}")
        print(f"  │      returns : {call['result_keys']}")
        print(f"  │      at      : {call['timestamp']}")
        if i < len(state["mcp_calls_log"]): print("  │")
    print(f"  └─  Total: {len(state['mcp_calls_log'])} call(s)")
    print()

    # ── KG queries ────────────────────────────────────
    print("  ┌─ KNOWLEDGE GRAPH QUERIES")
    if state["kg_queries_log"]:
        for i, q in enumerate(state["kg_queries_log"], 1):
            print(f"  │  {i:02d}. {q}")
    else:
        print("  │  (none for this scenario)")
    print(f"  └─  Total: {len(state['kg_queries_log'])} query/queries")
    print()

    # ── Routing decisions ─────────────────────────────
    print("  ┌─ ROUTING DECISIONS")
    print(f"  │  Intents detected   : {state['intent']}")
    print(f"  │  Agents dispatched  : {state['agents_to_run']}")
    print(f"  │  Risk level         : {state['risk_level']}")
    print(f"  │  Human interrupt    : {state['requires_human']}")
    print("  └─")
    print()

    # ── Citations ─────────────────────────────────────
    print("  ┌─ RESPONSE CITATIONS (data sources used)")
    for c in state["citations"]:
        print(f"  │  • {c}")
    print("  └─")
    print()

    # ── Response ──────────────────────────────────────
    print("  ┌─ FINAL RESPONSE")
    for line in state["final_response"].split("\n"):
        print(f"  │  {line}")
    print("  └─")
    print()

    print(f"  ⏱  Total execution time: {elapsed} ms")
    return elapsed


# ══════════════════════════════════════════════════════════════════
# PART 2 — LATENCY MEASUREMENT (all 8 scenarios, 3 runs each)
# ══════════════════════════════════════════════════════════════════

ALL_SCENARIOS = [
    (1, "CUST0001", "What is my current account balance and last 5 transactions?"),
    (2, "CUST0004", "Am I eligible for a ₹20L home loan given my current EMIs?"),
    (3, "CUST0001", "I see a transaction I didn't make — ₹45,000 to an unknown account. Fraud?"),
    (4, "CUST0006", "What documents do I need for a MSME loan and what are the RBI rules?"),
    (5, "CUST0002", "I want to upgrade my savings account to premium — am I eligible?"),
    (6, "CUST0003", "My friend transferred money but it hasn't reflected. Balance looks wrong."),
    (7, "CUST0013", "Can I get a personal loan? I already have a car loan."),
    (8, "CUST0001", "Show me all accounts and which have been inactive for over 6 months."),
]

LATENCY_RUNS = 3   # runs per scenario (take median)

def measure_latency():
    print(f"\n{'━'*70}")
    print("  LATENCY REPORT — All 8 Scenarios")
    print(f"  Runs per scenario: {LATENCY_RUNS}  |  SLA target: <4000 ms")
    print(f"{'━'*70}")
    print(f"  {'#':<4} {'Scenario':<38} {'Agents':<22} {'Median ms':>9} {'SLA':>5}")
    print(f"  {'─'*4} {'─'*38} {'─'*22} {'─'*9} {'─'*5}")

    all_times = []
    rows      = []

    for num, cid, query in ALL_SCENARIOS:
        times = []
        for _ in range(LATENCY_RUNS):
            state_tmp = make_state(cid, query)
            t0 = time.perf_counter()

            r = router_node(state_tmp); state_tmp.update(r)
            for a in state_tmp["agents_to_run"]:
                fn = AGENT_FNS.get(a)
                if fn:
                    out = fn(state_tmp)
                    state_tmp["agent_outputs"].update(out.get("agent_outputs",{}))
                    for k in ("mcp_calls_log","kg_queries_log","node_execution_log"):
                        state_tmp[k] += out.get(k,[])
            aggregator_node(state_tmp)

            times.append((time.perf_counter() - t0) * 1000)

        times.sort()
        median = round(times[len(times)//2], 1)
        agents = state_tmp["agents_to_run"]
        sla    = "✅" if median < 4000 else "❌"
        label  = query[:36] + ".."

        all_times.append(median)
        rows.append((num, label, agents, median, sla))
        print(f"  {num:<4} {label:<38} {str(agents):<22} {median:>9.1f} {sla:>5}")

    # ── Summary stats ─────────────────────────────────
    all_times_sorted = sorted(all_times)
    p50 = all_times_sorted[len(all_times_sorted)//2]
    p90 = all_times_sorted[int(len(all_times_sorted)*0.9)]
    p99 = all_times_sorted[-1]
    passing = sum(1 for t in all_times if t < 4000)

    print(f"  {'─'*4} {'─'*38} {'─'*22} {'─'*9} {'─'*5}")
    print(f"\n  ┌─ LATENCY SUMMARY")
    print(f"  │  p50 (median)  : {p50:.1f} ms")
    print(f"  │  p90           : {p90:.1f} ms")
    print(f"  │  p99 (worst)   : {p99:.1f} ms")
    print(f"  │  SLA (<4000ms) : {passing}/{len(all_times)} scenarios passing")
    sla_pct = round(passing/len(all_times)*100)
    print(f"  │  SLA %         : {sla_pct}% ({'✅ MEETS' if sla_pct >= 90 else '❌ FAILS'} 90% requirement)")
    print(f"  └─")

    return rows, all_times


# ══════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":

    print("\n" + "█"*70)
    print("  FINCORE BANKING AI — DELIVERABLE 4")
    print("  Audit Trails + Latency Report")
    print("█"*70)

    # Part 1: Audit trails for 3 scenarios
    print("\n\n" + "▓"*70)
    print("  PART 1 — AUDIT TRAILS (Scenarios 1, 3, 7)")
    print("▓"*70)

    audit_times = []
    for num, cid, query in AUDIT_SCENARIOS:
        t = print_audit(num, cid, query)
        audit_times.append(t)

    # Part 2: Latency measurement
    print("\n\n" + "▓"*70)
    print("  PART 2 — LATENCY MEASUREMENT (All 8 Scenarios)")
    print("▓"*70)

    rows, times = measure_latency()

    # Final verdict
    print(f"\n{'━'*70}")
    print("  DELIVERABLE 4 — COMPLETE")
    print(f"  Audit trails generated : 3/3")
    print(f"  Scenarios tested       : 8/8")
    print(f"  All times under SLA    : {all(t < 4000 for t in times)}")
    print(f"{'━'*70}\n")
