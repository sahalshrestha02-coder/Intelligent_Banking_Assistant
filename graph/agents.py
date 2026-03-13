"""
fincore/graph/agents.py
────────────────────────
Four specialist agent nodes:
  - account_agent    → core_banking_mcp
  - loan_agent       → credit_mcp + compliance_mcp
  - fraud_agent      → fraud_mcp + core_banking_mcp
  - compliance_agent → compliance_mcp
Each node:
  1. Calls relevant MCP tools
  2. Logs all calls to mcp_calls_log
  3. Optionally queries Neo4j KG (stubbed — wire your Neo4j connection)
  4. Writes structured output to agent_outputs[agent_name]
"""

from __future__ import annotations
import sys, os, json
from datetime import datetime
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from graph.state import FinCoreState
from mcp_servers.core_banking_mcp import call_tool as core_banking
from mcp_servers.credit_mcp       import call_tool as credit
from mcp_servers.fraud_mcp        import call_tool as fraud
from mcp_servers.compliance_mcp   import call_tool as compliance
from graph.llm import get_llm
from graph.neo4j_db import neo4j_db


# ── helpers ──────────────────────────────────────────────────────

def _log_mcp(server: str, tool: str, params: dict, result: dict) -> dict:
    return {
        "timestamp":  datetime.now().isoformat(),
        "server":     server,
        "tool":       tool,
        "params":     params,
        "status":     "error" if "error" in result else "ok",
        "result_keys": list(result.keys()),
    }

def _log_kg(query: str) -> str:
    return f"[{datetime.now().strftime('%H:%M:%S')}] KG: {query}"

def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


# ══════════════════════════════════════════════════════════════════
# AGENT 1 — ACCOUNT AGENT
# Handles: balance queries, transaction history, inactive accounts,
#          account upgrade eligibility (Scenarios 1, 5, 6, 8)
# ══════════════════════════════════════════════════════════════════

def account_agent(state: FinCoreState) -> dict:
    cid     = state["customer_id"]
    intents = state.get("intent", [])
    mcp_log = []
    kg_log  = []
    result  = {}

    # ── MCP: account summary ─────────────────────────
    p = {"customer_id": cid}
    r = core_banking("get_account_summary", **p)
    mcp_log.append(_log_mcp("core_banking_mcp", "get_account_summary", p, r))
    result["accounts"] = r

    # ── MCP: transactions (if needed) ────────────────
    if any(i in intents for i in ["transaction_history", "transaction_missing",
                                   "fraud_alert", "suspicious_transaction"]):
        accs = r.get("accounts", [])
        all_txns = []
        for acc in accs[:3]:   # fetch for up to 3 accounts
            p2 = {"account_id": acc["id"], "limit": 5}
            r2 = core_banking("get_transactions", **p2)
            mcp_log.append(_log_mcp("core_banking_mcp", "get_transactions", p2, r2))
            if "transactions" in r2:
                all_txns.extend(r2["transactions"])
        result["recent_transactions"] = all_txns

    # ── MCP: inactive accounts (Scenario 8) ──────────
    if "inactive_accounts" in intents:
        p3 = {"customer_id": cid, "inactive_days": 180}
        r3 = core_banking("get_inactive_accounts", **p3)
        mcp_log.append(_log_mcp("core_banking_mcp", "get_inactive_accounts", p3, r3))
        result["inactive_accounts"] = r3

    # ── KG: account → product relationship (Scenario 5) ──
    if "account_upgrade" in intents or "product_switch" in intents:
        kg_q = f"MATCH (c:Customer {{id:'{cid}'}})-[:HAS_ACCOUNT]->(a:Account)-[:HAS_PRODUCT]->(p:Product) RETURN p.name as product_name, p.category as category"
        kg_log.append(_log_kg(kg_q))
        res = neo4j_db.query(kg_q)
        result["kg_current_products"] = res

    node_log = f"[{_ts()}] account_agent | intents={intents} | mcp_calls={len(mcp_log)}"

    return {
        "agent_outputs":  {**state.get("agent_outputs", {}), "account": result},
        "mcp_calls_log":  mcp_log,
        "kg_queries_log": kg_log,
        "node_execution_log": [node_log],
    }


# ══════════════════════════════════════════════════════════════════
# AGENT 2 — LOAN AGENT
# Handles: loan eligibility, existing loans, EMI check
#          (Scenarios 2, 4, 7)
# ══════════════════════════════════════════════════════════════════

def loan_agent(state: FinCoreState) -> dict:
    cid     = state["customer_id"]
    query   = state["query"].lower()
    intents = state.get("intent", [])
    mcp_log = []
    kg_log  = []
    result  = {}

    # ── MCP: credit profile ───────────────────────────
    p = {"customer_id": cid}
    r = credit("get_credit_profile", **p)
    mcp_log.append(_log_mcp("credit_mcp", "get_credit_profile", p, r))
    result["credit_profile"] = r

    # ── MCP: loan eligibility (if requested) ─────────
    if "loan_eligibility" in intents or "loan_application" in intents:
        # Extract loan type and amount from query
        loan_type = _extract_loan_type(query)
        amount    = _extract_amount(query)
        p2 = {"customer_id": cid, "amount": amount, "loan_type": loan_type}
        r2 = credit("check_loan_eligibility", **p2)
        mcp_log.append(_log_mcp("credit_mcp", "check_loan_eligibility", p2, r2))
        result["eligibility"] = r2

        # ── MCP: loan products ────────────────────────
        p3 = {"loan_type": loan_type}
        r3 = credit("get_loan_products", **p3)
        mcp_log.append(_log_mcp("credit_mcp", "get_loan_products", p3, r3))
        result["loan_products"] = r3

    # ── KG: multi-hop — Customer → active Loans → sum EMI ────────
    kg_q = f"MATCH (c:Customer {{id:'{cid}'}})-[:HAS_LOAN]->(l:Loan {{status:'active'}}) RETURN l.id as id, l.type as type, l.emi as emi, l.outstanding as outstanding"
    kg_log.append(_log_kg(kg_q))
    res = neo4j_db.query(kg_q)
    result["kg_active_loans"] = res

    # ── KG: Loan → Regulation traversal ──────────────────────
    kg_q = f"MATCH (c:Customer {{id:'{cid}'}})-[:HAS_LOAN]->(l:Loan)-[:GOVERNED_BY]->(reg:Regulation) RETURN l.type as loan_type, reg.title as reg_title, reg.description as reg_desc"
    kg_log.append(_log_kg(kg_q))
    res = neo4j_db.query(kg_q)
    result["kg_loan_regulations"] = res

    node_log = f"[{_ts()}] loan_agent | intents={intents} | mcp_calls={len(mcp_log)}"

    return {
        "agent_outputs":  {**state.get("agent_outputs", {}), "loan": result},
        "mcp_calls_log":  mcp_log,
        "kg_queries_log": kg_log,
        "node_execution_log": [node_log],
    }


# ══════════════════════════════════════════════════════════════════
# AGENT 3 — FRAUD AGENT
# Handles: suspicious transaction, fraud alerts, payee checks
#          (Scenarios 3, 6) — triggers human interrupt if score > 0.7
# ══════════════════════════════════════════════════════════════════

def fraud_agent(state: FinCoreState) -> dict:
    cid     = state["customer_id"]
    intents = state.get("intent", [])
    mcp_log = []
    kg_log  = []
    result  = {}

    # ── MCP: fraud alerts for customer ───────────────
    p = {"customer_id": cid}
    r = fraud("get_fraud_alerts", **p)
    mcp_log.append(_log_mcp("fraud_mcp", "get_fraud_alerts", p, r))
    result["fraud_alerts"] = r

    # ── MCP: score recent suspicious transactions ─────
    accs_result = state.get("agent_outputs", {}).get("account", {})
    txns = accs_result.get("recent_transactions", [])
    high_risk_txns = []

    for t in txns:
        if t.get("risk_score", 0) > 0.4:
            p2 = {
                "transaction_id": t["id"],
                "amount":         t["amount"],
                "payee_id":       t["payee_id"],
            }
            r2 = fraud("score_transaction_risk", **p2)
            mcp_log.append(_log_mcp("fraud_mcp", "score_transaction_risk", p2, r2))
            if r2.get("risk_score", 0) > 0.7:
                high_risk_txns.append(r2)

                # ── MCP: check payee history ──────────
                p3 = {"payee_id": t["payee_id"]}
                r3 = fraud("check_payee_history", **p3)
                mcp_log.append(_log_mcp("fraud_mcp", "check_payee_history", p3, r3))
                result.setdefault("payee_checks", []).append(r3)

    result["high_risk_transactions"] = high_risk_txns

    # ── KG: fraud network - shared payees across flagged customers ─
    kg_q1 = f"MATCH (c:Customer {{id:'{cid}'}})-[:SUSPICIOUS_LINK]->(linked:Customer) RETURN linked.id as id, linked.name as name"
    kg_log.append(_log_kg(kg_q1))
    result["kg_fraud_network"] = neo4j_db.query(kg_q1)

    kg_q2 = f"MATCH (c:Customer {{id:'{cid}'}})-[:HAS_ACCOUNT]->(:Account)-[:PERFORMED_TRANSACTION]->(t:Transaction)-[:HAS_RISK_FLAG]->(f:RiskFlag) RETURN t.id as txn_id, f.type as flag_type, f.severity as severity ORDER BY f.severity DESC"
    kg_log.append(_log_kg(kg_q2))
    result["kg_flagged_transactions"] = neo4j_db.query(kg_q2)

    # ── ROUTING CONDITION 1: Human interrupt if high risk ─────────
    requires_human = (
        len(high_risk_txns) > 0 or
        r.get("highest_severity") == "high" or
        any(p.get("risk_level") == "critical"
            for p in result.get("payee_checks", []))
    )

    node_log = (
        f"[{_ts()}] fraud_agent | high_risk_txns={len(high_risk_txns)} "
        f"requires_human={requires_human}"
    )

    return {
        "agent_outputs":   {**state.get("agent_outputs", {}), "fraud": result},
        "requires_human":  requires_human,
        "risk_level":      "high" if requires_human else state.get("risk_level", "low"),
        "mcp_calls_log":   mcp_log,
        "kg_queries_log":  kg_log,
        "node_execution_log": [node_log],
    }


# ══════════════════════════════════════════════════════════════════
# AGENT 4 — COMPLIANCE AGENT
# Handles: RBI rules, KYC docs, DTI check, product regulations
#          (Scenarios 4, 5, 7)
# ══════════════════════════════════════════════════════════════════

def compliance_agent(state: FinCoreState) -> dict:
    cid     = state["customer_id"]
    query   = state["query"].lower()
    intents = state.get("intent", [])
    mcp_log = []
    kg_log  = []
    result  = {}

    # ── MCP: RBI rules for relevant product ──────────
    loan_type = _extract_loan_type(query)
    p = {"product_type": loan_type}
    r = compliance("get_rbi_rules", **p)
    mcp_log.append(_log_mcp("compliance_mcp", "get_rbi_rules", p, r))
    result["rbi_rules"] = r

    # ── MCP: KYC requirements ─────────────────────────
    if any(i in intents for i in ["kyc_documents", "loan_eligibility",
                                   "loan_application", "regulatory_rules"]):
        p2 = {"product_type": loan_type}
        r2 = compliance("get_kyc_requirements", **p2)
        mcp_log.append(_log_mcp("compliance_mcp", "get_kyc_requirements", p2, r2))
        result["kyc_requirements"] = r2

    # ── MCP: DTI check (if loan context available) ───
    loan_output = state.get("agent_outputs", {}).get("loan", {})
    if loan_output.get("eligibility"):
        elig = loan_output["eligibility"]
        # Estimate new EMI from requested amount
        amount    = _extract_amount(query)
        rate      = {"home":8.5,"personal":14.0,"car":9.5,"msme":12.0}.get(loan_type,12.0)
        tenure    = {"home":240,"personal":60,"car":84,"msme":120}.get(loan_type,60)
        new_emi   = round((amount * rate/1200) / (1-(1+rate/1200)**(-tenure)), 2)
        p3 = {"customer_id": cid, "new_emi": new_emi, "loan_type": loan_type}
        r3 = compliance("check_debt_to_income", **p3)
        mcp_log.append(_log_mcp("compliance_mcp", "check_debt_to_income", p3, r3))
        result["dti_check"] = r3

    # ── KG: Product → Regulation traversal ────────────────────
    kg_q = f"MATCH (p:Product)-[:GOVERNED_BY]->(r:Regulation) WHERE p.category = 'loan' AND p.name CONTAINS '{loan_type}' RETURN p.name as product, r.title as regulation"
    kg_log.append(_log_kg(kg_q))
    result["kg_product_regulations"] = neo4j_db.query(kg_q)

    node_log = (
        f"[{_ts()}] compliance_agent | loan_type={loan_type} "
        f"mcp_calls={len(mcp_log)}"
    )

    return {
        "agent_outputs":  {**state.get("agent_outputs", {}), "compliance": result},
        "mcp_calls_log":  mcp_log,
        "kg_queries_log": kg_log,
        "node_execution_log": [node_log],
    }


# ══════════════════════════════════════════════════════════════════
# HUMAN REVIEW NODE
# LangGraph interrupt — execution pauses here for fraud escalation
# ══════════════════════════════════════════════════════════════════

def human_review_node(state: FinCoreState) -> dict:
    """
    Human-in-the-loop interrupt node.
    LangGraph will pause HERE and wait for external resume signal.
    In production: POST /resume with { approved: bool, reviewer_id: str }
    """
    node_log = (
        f"[{_ts()}] human_review_node | PAUSED — awaiting human decision | "
        f"risk={state.get('risk_level')} customer={state.get('customer_id')}"
    )
    return {
        "node_execution_log": [node_log],
        "final_response": (
            "⚠️ This query has been flagged for urgent human review due to "
            "suspected fraudulent activity. A fraud specialist will contact "
            "you within 30 minutes. Your account has been temporarily secured."
        ),
    }


# ══════════════════════════════════════════════════════════════════
# AGGREGATOR NODE
# Synthesises all agent outputs into a single coherent response
# ══════════════════════════════════════════════════════════════════

def aggregator_node(state: FinCoreState) -> dict:
    """
    Aggregator — merges outputs from all agents into final_response using LLM.
    Strictly grounded in retrieved data.
    Falls back to template-based response if LLM unavailable.
    """
    outputs = state.get("agent_outputs", {})
    query = state.get("query", "")
    citations = state.get("citations", [])
    
    # Collect all data for the prompt
    data_context = json.dumps(outputs, indent=2)
    
    try:
        llm = get_llm(temperature=0)
        
        prompt = f"""
        You are the Aggregator for FinCore, an intelligent banking assistant.
        Your task is to synthesize information from various specialist agents and the Neo4j Knowledge Graph (KG) into a coherent, professional, and helpful response.

        STRICT RULES:
        1. Ground your response ONLY in the provided data (MCP and KG). Do not hallucinate.
        2. Be concise but thorough.
        3. Use professional banking terminology.
        4. If no data is found for a part of the query, politely explain that.
        5. Formatting: Use markdown (bolding, bullet points).
        6. Customer ID: {state.get("customer_id")}

        Specialist Agent Outputs (includes MCP and KG results):
        {data_context}

        User's Original Query: "{query}"

        Generate the final response to the user:
        """
        
        response = llm.invoke(prompt).content
    except Exception as e:
        # Fallback: template-based response
        print(f"LLM synthesis failed ({str(e)[:50]}), using template fallback...")
        response = _format_response_from_outputs(outputs, query)
    
    # Extract citations from outputs
    detected_citations = []
    for agent, agent_data in outputs.items():
        if agent == "account":
            if "accounts" in agent_data: detected_citations.append("core_banking_mcp.get_account_summary")
            if "recent_transactions" in agent_data: detected_citations.append("core_banking_mcp.get_transactions")
            if "inactive_accounts" in agent_data: detected_citations.append("core_banking_mcp.get_inactive_accounts")
        elif agent == "loan":
            if "eligibility" in agent_data: detected_citations.append("credit_mcp.check_loan_eligibility")
            if "credit_profile" in agent_data: detected_citations.append("credit_mcp.get_credit_profile")
        elif agent == "fraud":
            if "high_risk_transactions" in agent_data: detected_citations.append("fraud_mcp.score_transaction_risk")
            if "fraud_alerts" in agent_data: detected_citations.append("fraud_mcp.get_fraud_alerts")
        elif agent == "compliance":
            if "kyc_requirements" in agent_data: detected_citations.append("compliance_mcp.get_kyc_requirements")
            if "rbi_rules" in agent_data: detected_citations.append("compliance_mcp.get_rbi_rules")

    node_log = (
        f"[{_ts()}] aggregator_node | synthesis complete | "
        f"agents_ran={list(outputs.keys())}"
    )

    return {
        "final_response": response,
        "citations": list(set(detected_citations)),
        "node_execution_log": [node_log],
        "conversation_history": [{
            "role": "assistant",
            "content": response,
            "timestamp": datetime.now().isoformat(),
            "citations": list(set(detected_citations)),
        }],
    }


def _format_response_from_outputs(outputs: dict, query: str) -> str:
    """Template-based response formatter when LLM is unavailable."""
    response_parts = []
    
    if "account" in outputs:
        acc_data = outputs["account"]
        if "accounts" in acc_data:
            accs = acc_data["accounts"]
            response_parts.append("**Your Accounts:**")
            for acc in accs:
                status_icon = "✓" if acc.get("status") == "active" else "✗"
                balance = acc.get("balance", 0)
                response_parts.append(f"  {status_icon} {acc.get('type', 'Unknown')} ({acc.get('id')}): ₹{balance:,.2f}")
        
        if "inactive_accounts" in acc_data:
            inactive = acc_data["inactive_accounts"]
            if inactive and inactive.get("count", 0) > 0:
                response_parts.append(f"\n**Inactive Accounts ({inactive.get('days', 180)}+ days):**")
                for acc in inactive.get("accounts", []):
                    response_parts.append(f"  • {acc.get('id')}: ₹{acc.get('balance', 0):,.2f}")
    
    if "loan" in outputs:
        loan_data = outputs["loan"]
        if "eligibility" in loan_data:
            elig = loan_data["eligibility"]
            response_parts.append(f"\n**Loan Eligibility:**")
            response_parts.append(f"  • Status: {'✓ Eligible' if elig.get('eligible') else '✗ Not Eligible'}")
            response_parts.append(f"  • Amount: ₹{elig.get('max_amount', 0):,.0f}")
            response_parts.append(f"  • Interest Rate: {elig.get('interest_rate', 'N/A')}%")
    
    if "fraud" in outputs:
        fraud_data = outputs["fraud"]
        if "high_risk_transactions" in fraud_data:
            high_risk = fraud_data["high_risk_transactions"]
            if high_risk:
                response_parts.append(f"\n**⚠️ High-Risk Transactions Detected:**")
                for txn in high_risk[:3]:
                    response_parts.append(f"  • {txn.get('id')}: ₹{txn.get('amount', 0):,.2f} on {txn.get('date')}")
    
    if "compliance" in outputs:
        comp_data = outputs["compliance"]
        if "kyc_requirements" in comp_data:
            kyc = comp_data["kyc_requirements"]
            response_parts.append(f"\n**KYC Requirements:**")
            for req in kyc.get("requirements", [])[:3]:
                response_parts.append(f"  • {req}")
    
    if not response_parts:
        response_parts.append(f"I've processed your query about: {query}\n\nPlease ask me about your account balance, loans, transactions, or compliance requirements.")
    
    return "\n".join(response_parts)


# ── Query parsing helpers ─────────────────────────────────────────

def _extract_loan_type(query: str) -> str:
    q = query.lower()
    if "home"      in q: return "home"
    if "personal"  in q: return "personal"
    if "car"       in q: return "car"
    if "msme"      in q or "business" in q: return "msme"
    if "education" in q: return "education"
    return "personal"   # default

def _extract_amount(query: str) -> float:
    import re
    # Match patterns like ₹20L, 20 lakh, 20L, ₹5000000
    m = re.search(r'[₹rs\s]*(\d+(?:\.\d+)?)\s*(lakh|l|cr|crore)?', query, re.IGNORECASE)
    if not m:
        return 500000.0   # default 5L
    val  = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("lakh", "l"):  return val * 100000
    if unit in ("cr", "crore"):return val * 10000000
    return val if val > 1000 else val * 100000
