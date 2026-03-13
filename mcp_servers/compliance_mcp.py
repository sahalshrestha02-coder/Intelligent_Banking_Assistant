"""
fincore/mcp_servers/compliance_mcp.py
───────────────────────────────────────
MCP Server 4 — Regulatory Compliance
Tools:
  - get_rbi_rules
  - check_debt_to_income
  - get_kyc_requirements
"""

from __future__ import annotations
import json, os
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
def _load(f): return json.load(open(os.path.join(DATA_DIR, f)))

_customers = {c["id"]: c for c in _load("customers.json")}
_regs      = _load("regulation_rules.json")
_loans_raw = _load("loans.json")

_loans_by_cust: dict[str, list] = {}
for l in _loans_raw:
    _loans_by_cust.setdefault(l["customer_id"], []).append(l)

# Document requirements by product type
_KYC_DOCS = {
    "home": [
        "PAN Card", "Aadhaar Card", "Last 6 months bank statements",
        "Salary slips (last 3 months) or ITR (last 2 years for self-employed)",
        "Property documents", "Valuation report from approved valuer",
        "NOC from society/builder", "Form 16",
    ],
    "personal": [
        "PAN Card", "Aadhaar Card",
        "Last 3 months bank statements",
        "Salary slips (last 3 months)",
        "Employment certificate",
    ],
    "car": [
        "PAN Card", "Aadhaar Card",
        "Last 3 months bank statements",
        "Salary slips (last 2 months)",
        "Vehicle proforma invoice",
        "Driving license",
    ],
    "msme": [
        "PAN Card (business + promoter)", "Aadhaar Card",
        "GSTIN registration certificate",
        "Last 2 years ITR with balance sheet",
        "Last 12 months bank statements",
        "Business vintage proof (minimum 2 years)",
        "Udyam Registration Certificate",
        "Last 2 years audited financials",
    ],
    "education": [
        "PAN Card", "Aadhaar Card",
        "Admission letter from institution",
        "Fee structure document",
        "Last 2 years mark sheets",
        "Co-applicant income proof",
    ],
    "savings": [
        "PAN Card", "Aadhaar Card",
        "Passport size photograph",
        "Address proof (utility bill / rent agreement)",
    ],
    "current": [
        "PAN Card", "Aadhaar Card",
        "Business registration certificate",
        "GST registration (if applicable)",
        "Address proof of business premises",
    ],
    "premium_savings": [
        "PAN Card", "Aadhaar Card",
        "Last 3 months salary slips or ITR",
        "Address proof",
        "Passport size photograph",
    ],
}

DTI_LIMITS = {
    "personal":  0.50,
    "home":      0.55,
    "car":       0.50,
    "msme":      0.65,
    "education": 0.60,
    "default":   0.50,
}


# ════════════════════════════════════════════
# TOOL 1 — get_rbi_rules
# ════════════════════════════════════════════

def get_rbi_rules(product_type: str = "all") -> dict[str, Any]:
    """
    Return applicable RBI / DPDP regulation rules for a product type.

    Input:  product_type (str) — e.g. 'home', 'msme', 'fraud', 'all'
    Output: { rules: List[RegulationRule], count, sources }
    """
    if product_type == "all":
        matched = _regs
    else:
        matched = [
            r for r in _regs
            if product_type in r.get("applies_to", [])
            or "all" in r.get("applies_to", [])
        ]

    sources = list({r["source"] for r in matched})

    return {
        "product_type": product_type,
        "rules":        matched,
        "count":        len(matched),
        "sources":      sources,
        "summary":      f"{len(matched)} regulation(s) applicable to '{product_type}' "
                        f"from: {', '.join(sources)}",
    }


# ════════════════════════════════════════════
# TOOL 2 — check_debt_to_income
# ════════════════════════════════════════════

def check_debt_to_income(customer_id: str, new_emi: float,
                          loan_type: str = "personal") -> dict[str, Any]:
    """
    Check if adding a new EMI keeps customer within DTI compliance limits.

    Input:  customer_id (str), new_emi (float), loan_type (str)
    Output: { compliant: bool, current_ratio, projected_ratio,
              limit, monthly_income, headroom_inr }
    Errors: customer_not_found
    """
    if customer_id not in _customers:
        return {"error": "customer_not_found", "customer_id": customer_id}

    cust = _customers[customer_id]
    monthly_income = cust["annual_income"] / 12

    active_loans = [l for l in _loans_by_cust.get(customer_id, [])
                    if l["status"] == "active"]
    current_emi  = sum(l["emi"] for l in active_loans)
    current_dti  = round(current_emi / monthly_income, 3) if monthly_income else 1.0

    projected_emi = current_emi + new_emi
    projected_dti = round(projected_emi / monthly_income, 3) if monthly_income else 1.0

    limit = DTI_LIMITS.get(loan_type, DTI_LIMITS["default"])
    compliant = projected_dti <= limit

    headroom = max(0, (limit * monthly_income) - projected_emi)

    # Applicable regulation
    reg_ref = None
    if loan_type == "personal":
        reg_ref = next((r for r in _regs if r["id"] == "REG002"), None)
    elif loan_type == "home":
        reg_ref = next((r for r in _regs if r["id"] == "REG001"), None)

    return {
        "customer_id":      customer_id,
        "loan_type":        loan_type,
        "monthly_income":   round(monthly_income, 2),
        "current_emi":      round(current_emi, 2),
        "new_emi":          round(new_emi, 2),
        "projected_emi":    round(projected_emi, 2),
        "current_dti":      current_dti,
        "projected_dti":    projected_dti,
        "dti_limit":        limit,
        "compliant":        compliant,
        "headroom_inr":     round(headroom, 2),
        "regulation":       reg_ref,
        "verdict":          (
            f"COMPLIANT — projected DTI {projected_dti:.1%} within {limit:.0%} limit"
            if compliant else
            f"NON-COMPLIANT — projected DTI {projected_dti:.1%} exceeds {limit:.0%} limit"
        ),
    }


# ════════════════════════════════════════════
# TOOL 3 — get_kyc_requirements
# ════════════════════════════════════════════

def get_kyc_requirements(product_type: str) -> dict[str, Any]:
    """
    Return KYC document checklist for a product type.

    Input:  product_type (str) — e.g. 'home', 'msme', 'savings'
    Output: { product_type, documents: List[str], count,
              regulatory_basis, special_notes }
    """
    docs = _KYC_DOCS.get(product_type, _KYC_DOCS["savings"])

    notes = {
        "msme": "GSTIN mandatory for loans above ₹25L per REG003. "
                "Video KYC not available for MSME loans.",
        "home": "Physical verification of property documents required. "
                "Valuation must be from RBI-approved valuer.",
        "personal": "Video KYC acceptable for amounts below ₹2L per REG004.",
        "education": "Co-applicant (parent/guardian) KYC also required.",
    }.get(product_type, "Standard KYC norms apply per REG004.")

    # Reg basis
    reg_ids = {
        "home": ["REG001","REG004"],
        "msme": ["REG003","REG004"],
        "personal": ["REG002","REG004"],
        "car": ["REG008","REG004"],
    }.get(product_type, ["REG004"])

    reg_rules = [r for r in _regs if r["id"] in reg_ids]

    return {
        "product_type":      product_type,
        "documents":         docs,
        "document_count":    len(docs),
        "regulatory_basis":  reg_rules,
        "special_notes":     notes,
        "processing_time":   {
            "home": "10–15 working days",
            "msme": "7–10 working days",
            "personal": "1–3 working days",
            "car": "2–4 working days",
            "education": "5–7 working days",
            "savings": "Same day",
        }.get(product_type, "3–5 working days"),
    }


# ── Tool registry ──
TOOLS = {
    "get_rbi_rules":         get_rbi_rules,
    "check_debt_to_income":  check_debt_to_income,
    "get_kyc_requirements":  get_kyc_requirements,
}

def call_tool(name: str, **kwargs) -> dict:
    if name not in TOOLS:
        return {"error": "tool_not_found", "tool": name}
    try:
        return TOOLS[name](**kwargs)
    except TypeError as e:
        return {"error": "invalid_params", "detail": str(e)}
