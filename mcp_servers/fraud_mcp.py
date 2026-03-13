"""
fincore/mcp_servers/fraud_mcp.py
──────────────────────────────────
MCP Server 3 — Fraud Detection Engine
Tools:
  - score_transaction_risk
  - get_fraud_alerts
  - check_payee_history
"""

from __future__ import annotations
import json, os
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
def _load(f): return json.load(open(os.path.join(DATA_DIR, f)))

_customers  = {c["id"]: c for c in _load("customers.json")}
_txns_raw   = _load("transactions.json")
_txns       = {t["id"]: t for t in _txns_raw}
_flags_raw  = _load("risk_flags.json")
_flags_by_txn: dict[str, list] = {}
for f in _flags_raw:
    _flags_by_txn.setdefault(f["transaction_id"], []).append(f)

_accounts_raw = _load("accounts.json")
_accs_by_cust: dict[str, list] = {}
for a in _accounts_raw:
    _accs_by_cust.setdefault(a["customer_id"], []).append(a)

_fraud_links = _load("fraud_links.json")

# Build payee → flagged transaction lookup
_payee_flags: dict[str, list] = {}
for t in _txns_raw:
    if t["risk_score"] > 0.6:
        _payee_flags.setdefault(t["payee_id"], []).append(t)

SUSPICIOUS_PAYEES = {"PAY_SUSPICIOUS_01", "PAY_SUSPICIOUS_02", "PAY_SUSPICIOUS_03"}


# ════════════════════════════════════════════
# TOOL 1 — score_transaction_risk
# ════════════════════════════════════════════

def score_transaction_risk(transaction_id: str, amount: float,
                            payee_id: str) -> dict[str, Any]:
    """
    Score a transaction for fraud risk (0.0 = safe, 1.0 = certain fraud).

    Input:  transaction_id (str), amount (float), payee_id (str)
    Output: { risk_score: float, risk_level: str, flags: List[str],
              requires_human_review: bool }
    Errors: payee_unknown, model_error
    """
    flags = []
    score_components = []

    # ── Retrieve stored score if transaction exists ──
    base_score = 0.05
    if transaction_id in _txns:
        base_score = _txns[transaction_id]["risk_score"]
        existing_flags = _flags_by_txn.get(transaction_id, [])
        flags += [f["type"] for f in existing_flags]

    # ── Rule-based augmentation ──
    if payee_id in SUSPICIOUS_PAYEES:
        flags.append("known_suspicious_payee")
        score_components.append(0.40)

    if amount > 500000:
        flags.append("high_value_transaction")
        score_components.append(0.20)
    elif amount > 200000:
        flags.append("elevated_amount")
        score_components.append(0.10)

    if payee_id in _payee_flags and len(_payee_flags[payee_id]) > 1:
        flags.append("payee_linked_to_multiple_flags")
        score_components.append(0.15)

    # Combine base + augmentation (cap at 0.99)
    final_score = min(0.99, base_score + sum(score_components))
    final_score = round(final_score, 3)

    risk_level = (
        "critical" if final_score >= 0.85 else
        "high"     if final_score >= 0.70 else
        "medium"   if final_score >= 0.40 else
        "low"
    )

    return {
        "transaction_id":       transaction_id,
        "amount":               amount,
        "payee_id":             payee_id,
        "risk_score":           final_score,
        "risk_level":           risk_level,
        "flags":                list(set(flags)),
        "requires_human_review": final_score >= 0.70,
        "recommendation":       (
            "Block and escalate to fraud team immediately" if final_score >= 0.85 else
            "Flag for human review"                        if final_score >= 0.70 else
            "Monitor — no immediate action"                if final_score >= 0.40 else
            "No action required"
        ),
    }


# ════════════════════════════════════════════
# TOOL 2 — get_fraud_alerts
# ════════════════════════════════════════════

def get_fraud_alerts(customer_id: str) -> dict[str, Any]:
    """
    Return all active fraud alerts for a customer across all their accounts.

    Input:  customer_id (str)
    Output: { customer_id, alerts: List[FraudAlert], total_risk_exposure_inr }
    Errors: customer_not_found
    """
    if customer_id not in _customers:
        return {"error": "customer_not_found", "customer_id": customer_id}

    cust_acc_ids = {a["id"] for a in _accs_by_cust.get(customer_id, [])}
    alerts = []
    total_exposure = 0.0

    for t in _txns_raw:
        if t["account_id"] not in cust_acc_ids:
            continue
        txn_flags = _flags_by_txn.get(t["id"], [])
        if not txn_flags and t["risk_score"] < 0.6:
            continue
        for f in txn_flags:
            alerts.append({
                "flag_id":        f["id"],
                "transaction_id": t["id"],
                "amount":         t["amount"],
                "payee_id":       t["payee_id"],
                "risk_score":     t["risk_score"],
                "flag_type":      f["type"],
                "severity":       f["severity"],
                "description":    f["description"],
                "flagged_date":   f["flagged_date"],
                "resolved":       f["resolved"],
            })
            if not f["resolved"]:
                total_exposure += t["amount"]

    # Check fraud network links
    network_links = [
        lnk for lnk in _fraud_links
        if lnk["from_customer"] == customer_id or lnk["to_customer"] == customer_id
    ]

    return {
        "customer_id":           customer_id,
        "alerts":                alerts,
        "alert_count":           len(alerts),
        "total_risk_exposure_inr": round(total_exposure, 2),
        "fraud_network_links":   network_links,
        "highest_severity":      (
            "high"   if any(a["severity"] == "high"   for a in alerts) else
            "medium" if any(a["severity"] == "medium" for a in alerts) else
            "none"
        ),
    }


# ════════════════════════════════════════════
# TOOL 3 — check_payee_history
# ════════════════════════════════════════════

def check_payee_history(payee_id: str) -> dict[str, Any]:
    """
    Check if a payee is linked to known fraud cases across all customers.

    Input:  payee_id (str)
    Output: { payee_id, flagged: bool, linked_flagged_txns: int,
              total_amount_flagged: float, risk_level: str }
    Errors: (none — unknown payee returns flagged: false)
    """
    flagged_txns = _payee_flags.get(payee_id, [])
    is_known_suspicious = payee_id in SUSPICIOUS_PAYEES

    total_flagged_amount = sum(t["amount"] for t in flagged_txns)
    unique_customers = len({
        a["customer_id"]
        for t in flagged_txns
        for a in _accounts_raw
        if a["id"] == t["account_id"]
    })

    return {
        "payee_id":                payee_id,
        "flagged":                 is_known_suspicious or len(flagged_txns) > 0,
        "known_suspicious":        is_known_suspicious,
        "linked_flagged_txns":     len(flagged_txns),
        "total_amount_flagged_inr": round(total_flagged_amount, 2),
        "unique_customers_affected": unique_customers,
        "risk_level":              (
            "critical" if is_known_suspicious else
            "high"     if len(flagged_txns) >= 3 else
            "medium"   if len(flagged_txns) >= 1 else
            "none"
        ),
        "recommendation": (
            "Block all transactions to this payee immediately"
            if is_known_suspicious else
            "Flag for review" if len(flagged_txns) > 0 else
            "No history of fraud"
        ),
    }


# ── Tool registry ──
TOOLS = {
    "score_transaction_risk": score_transaction_risk,
    "get_fraud_alerts":       get_fraud_alerts,
    "check_payee_history":    check_payee_history,
}

def call_tool(name: str, **kwargs) -> dict:
    if name not in TOOLS:
        return {"error": "tool_not_found", "tool": name}
    try:
        return TOOLS[name](**kwargs)
    except TypeError as e:
        return {"error": "invalid_params", "detail": str(e)}
