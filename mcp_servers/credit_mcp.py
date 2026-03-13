"""
fincore/mcp_servers/credit_mcp.py
───────────────────────────────────
MCP Server 2 — Credit Bureau & Loan Products
Tools:
  - get_credit_profile
  - check_loan_eligibility
  - get_loan_products
"""

from __future__ import annotations
import json, os
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
def _load(f): return json.load(open(os.path.join(DATA_DIR, f)))

_customers = {c["id"]: c for c in _load("customers.json")}
_loans_raw = _load("loans.json")
_products  = _load("products.json")
_regs      = {r["id"]: r for r in _load("regulation_rules.json")}

_loans_by_cust: dict[str, list] = {}
for l in _loans_raw:
    _loans_by_cust.setdefault(l["customer_id"], []).append(l)


# ════════════════════════════════════════════
# TOOL 1 — get_credit_profile
# ════════════════════════════════════════════

def get_credit_profile(customer_id: str) -> dict[str, Any]:
    """
    Return full credit profile: score, active loans, total EMI, DTI ratio.

    Input:  customer_id (str)
    Output: { credit_score, active_loans, total_emi, dti_ratio, risk_band }
    Errors: customer_not_found
    """
    if customer_id not in _customers:
        return {"error": "customer_not_found", "customer_id": customer_id}

    cust = _customers[customer_id]
    active = [l for l in _loans_by_cust.get(customer_id, []) if l["status"] == "active"]
    total_emi = sum(l["emi"] for l in active)
    monthly_income = cust["annual_income"] / 12
    dti = round(total_emi / monthly_income, 3) if monthly_income else 1.0

    score = cust["credit_score"]
    risk_band = (
        "excellent" if score >= 800 else
        "good"      if score >= 720 else
        "fair"      if score >= 650 else
        "poor"
    )

    return {
        "customer_id":    customer_id,
        "name":           cust["name"],
        "credit_score":   score,
        "risk_band":      risk_band,
        "kyc_status":     cust["kyc_status"],
        "annual_income":  cust["annual_income"],
        "monthly_income": round(monthly_income, 2),
        "active_loans":   [
            {"id": l["id"], "type": l["type"], "emi": l["emi"],
             "outstanding": l["outstanding"], "status": l["status"]}
            for l in active
        ],
        "total_active_loans": len(active),
        "total_emi":          round(total_emi, 2),
        "dti_ratio":          dti,
        "dti_compliant":      dti < 0.50,
    }


# ════════════════════════════════════════════
# TOOL 2 — check_loan_eligibility
# ════════════════════════════════════════════

def check_loan_eligibility(customer_id: str, amount: float,
                            loan_type: str) -> dict[str, Any]:
    """
    Check if a customer is eligible for a loan of given amount and type.

    Input:  customer_id (str), amount (float), loan_type (str)
            loan_type one of: home | personal | car | msme | education
    Output: { eligible: bool, reason: str, max_amount: float,
              conditions: List[str], applicable_regulations: List }
    Errors: customer_not_found, insufficient_data, invalid_loan_type
    """
    VALID_TYPES = {"home", "personal", "car", "msme", "education"}
    if loan_type not in VALID_TYPES:
        return {"error": "invalid_loan_type", "valid_types": list(VALID_TYPES)}

    if customer_id not in _customers:
        return {"error": "customer_not_found", "customer_id": customer_id}

    cust    = _customers[customer_id]
    profile = get_credit_profile(customer_id)
    score   = cust["credit_score"]
    income  = cust["annual_income"]
    monthly = income / 12
    dti     = profile["dti_ratio"]
    kyc     = cust["kyc_status"]
    segment = cust["segment"]

    reasons  = []
    blocks   = []
    conditions = []

    # ── KYC check (REG004) ──
    if kyc != "verified":
        blocks.append("KYC not verified — required per REG004 before any loan disbursement")

    # ── Type-specific rules ──
    if loan_type == "home":
        min_score, min_income = 700, 400000
        max_multiplier = 60   # 60x monthly income approx
        reg_ids = ["REG001", "REG004"]
        if score < min_score:
            blocks.append(f"Credit score {score} below minimum {min_score} for home loan")
        if income < min_income:
            blocks.append(f"Annual income ₹{income:,.0f} below ₹{min_income:,.0f} required")
        ltv_max = 0.75 if amount > 7500000 else 0.80
        conditions.append(f"LTV must not exceed {int(ltv_max*100)}% per REG001")

    elif loan_type == "personal":
        min_score, min_income = 680, 0
        max_multiplier = 20
        reg_ids = ["REG002"]
        if score < min_score:
            blocks.append(f"Credit score {score} below minimum {min_score} for personal loan")
        new_emi = round((amount * 14/1200) / (1-(1+14/1200)**(-60)), 2)
        new_dti = (profile["total_emi"] + new_emi) / monthly if monthly else 1
        if new_dti > 0.50:
            blocks.append(f"New DTI {new_dti:.2f} would exceed 50% limit per REG002")
        conditions.append("Total EMI cannot exceed 50% monthly income (REG002)")

    elif loan_type == "car":
        min_score, min_income = 680, 300000
        max_multiplier = 25
        reg_ids = ["REG008"]
        if score < min_score:
            blocks.append(f"Credit score {score} below minimum {min_score} for car loan")
        if income < min_income:
            blocks.append(f"Annual income ₹{income:,.0f} below ₹{min_income:,.0f} required")
        conditions.append("Max tenure 84 months for new vehicles (REG008)")

    elif loan_type == "msme":
        min_score, min_income = 600, 0
        max_multiplier = 100
        reg_ids = ["REG003", "REG004"]
        if segment != "msme":
            blocks.append("MSME loans restricted to customers with MSME segment classification")
        if amount > 2500000:
            conditions.append("GST registration mandatory for MSME loans above ₹25L (REG003)")

    elif loan_type == "education":
        min_score, min_income = 0, 0
        max_multiplier = 30
        reg_ids = ["REG004"]

    max_amount = round(monthly * max_multiplier, 2)
    if amount > max_amount:
        reasons.append(f"Requested ₹{amount:,.0f} exceeds estimated max ₹{max_amount:,.0f}")

    applicable_regs = [_regs[r] for r in reg_ids if r in _regs]
    eligible = len(blocks) == 0

    return {
        "customer_id":             customer_id,
        "loan_type":               loan_type,
        "requested_amount":        amount,
        "eligible":                eligible,
        "reason":                  "; ".join(blocks) if blocks else "All eligibility criteria met",
        "blocking_issues":         blocks,
        "conditions":              conditions,
        "max_estimated_amount":    max_amount,
        "applicable_regulations":  applicable_regs,
        "credit_score":            score,
        "current_dti":             dti,
    }


# ════════════════════════════════════════════
# TOOL 3 — get_loan_products
# ════════════════════════════════════════════

def get_loan_products(loan_type: str = "all") -> dict[str, Any]:
    """
    Return available loan products with rates and eligibility criteria.

    Input:  loan_type (str) — filter by type, or 'all'
    Output: { products: List[Product], count }
    """
    loan_prods = [p for p in _products if p["category"] == "loan"]
    if loan_type != "all":
        loan_prods = [p for p in loan_prods
                      if loan_type.lower() in p["name"].lower()]
    return {
        "loan_type": loan_type,
        "products":  loan_prods,
        "count":     len(loan_prods),
    }


# ── Tool registry ──
TOOLS = {
    "get_credit_profile":     get_credit_profile,
    "check_loan_eligibility": check_loan_eligibility,
    "get_loan_products":      get_loan_products,
}

def call_tool(name: str, **kwargs) -> dict:
    if name not in TOOLS:
        return {"error": "tool_not_found", "tool": name}
    try:
        return TOOLS[name](**kwargs)
    except TypeError as e:
        return {"error": "invalid_params", "detail": str(e)}
