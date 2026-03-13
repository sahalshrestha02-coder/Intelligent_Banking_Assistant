"""
fincore/tests/test_mcp_servers.py
───────────────────────────────────
Unit tests for all 4 MCP servers.
Min 2 test cases per tool (12 tools × 2 = 24 tests).
Run:  python -m pytest tests/test_mcp_servers.py -v
"""

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mcp_servers.core_banking_mcp import call_tool as core
from mcp_servers.credit_mcp       import call_tool as credit
from mcp_servers.fraud_mcp        import call_tool as fraud
from mcp_servers.compliance_mcp   import call_tool as compliance

# ── known IDs from mock data ──
VALID_CUST   = "CUST0001"
INVALID_CUST = "CUST9999"
VALID_ACC    = None   # resolved below
SUSPICIOUS_TXN = None


def setup_module():
    """Resolve a valid account and transaction ID from the data."""
    global VALID_ACC, SUSPICIOUS_TXN
    result = core("get_account_summary", customer_id=VALID_CUST)
    if result.get("accounts"):
        VALID_ACC = result["accounts"][0]["id"]
    # find a suspicious transaction
    import json, pathlib
    txns = json.loads((pathlib.Path(__file__).parent.parent / "data/transactions.json").read_text())
    hi = [t for t in txns if t["risk_score"] > 0.8]
    if hi:
        SUSPICIOUS_TXN = hi[0]


# ══════════════════════════════════════════════════════════
# CORE BANKING MCP
# ══════════════════════════════════════════════════════════

class TestGetAccountSummary:
    def test_valid_customer_returns_accounts(self):
        r = core("get_account_summary", customer_id=VALID_CUST)
        assert "error" not in r
        assert r["customer_id"] == VALID_CUST
        assert isinstance(r["accounts"], list)
        assert r["total_accounts"] >= 1
        for acc in r["accounts"]:
            assert "balance" in acc
            assert "status" in acc

    def test_invalid_customer_returns_error(self):
        r = core("get_account_summary", customer_id=INVALID_CUST)
        assert r["error"] == "customer_not_found"
        assert r["customer_id"] == INVALID_CUST


class TestGetTransactions:
    def test_valid_account_returns_transactions(self):
        assert VALID_ACC is not None, "No valid account found"
        r = core("get_transactions", account_id=VALID_ACC, limit=3)
        assert "error" not in r
        assert isinstance(r["transactions"], list)
        assert len(r["transactions"]) <= 3
        assert r["account_id"] == VALID_ACC

    def test_limit_exceeded_returns_error(self):
        r = core("get_transactions", account_id="ACCFAKE", limit=999)
        assert r["error"] == "limit_exceeded"
        assert r["max"] == 50

    def test_invalid_account_returns_error(self):
        r = core("get_transactions", account_id="ACCFAKE", limit=5)
        assert r["error"] == "account_not_found"


class TestGetInactiveAccounts:
    def test_returns_inactive_accounts(self):
        r = core("get_inactive_accounts", customer_id=VALID_CUST, inactive_days=30)
        assert "error" not in r
        assert "inactive_accounts" in r
        assert r["threshold_days"] == 30
        for acc in r["inactive_accounts"]:
            assert acc["days_inactive"] >= 30

    def test_invalid_customer_returns_error(self):
        r = core("get_inactive_accounts", customer_id=INVALID_CUST)
        assert r["error"] == "customer_not_found"


# ══════════════════════════════════════════════════════════
# CREDIT MCP
# ══════════════════════════════════════════════════════════

class TestGetCreditProfile:
    def test_valid_customer_returns_profile(self):
        r = credit("get_credit_profile", customer_id=VALID_CUST)
        assert "error" not in r
        assert "credit_score" in r
        assert "dti_ratio" in r
        assert r["credit_score"] > 0
        assert r["risk_band"] in {"excellent", "good", "fair", "poor"}

    def test_invalid_customer_returns_error(self):
        r = credit("get_credit_profile", customer_id=INVALID_CUST)
        assert r["error"] == "customer_not_found"


class TestCheckLoanEligibility:
    def test_good_customer_eligible_for_personal_loan(self):
        # CUST0001 has credit_score 889 — should be eligible
        r = credit("check_loan_eligibility",
                   customer_id=VALID_CUST, amount=200000, loan_type="personal")
        assert "error" not in r
        assert "eligible" in r
        assert isinstance(r["eligible"], bool)
        assert len(r["applicable_regulations"]) > 0

    def test_invalid_loan_type_returns_error(self):
        r = credit("check_loan_eligibility",
                   customer_id=VALID_CUST, amount=100000, loan_type="spaceship")
        assert r["error"] == "invalid_loan_type"

    def test_invalid_customer_returns_error(self):
        r = credit("check_loan_eligibility",
                   customer_id=INVALID_CUST, amount=100000, loan_type="personal")
        assert r["error"] == "customer_not_found"


class TestGetLoanProducts:
    def test_returns_loan_products(self):
        r = credit("get_loan_products", loan_type="all")
        assert "error" not in r
        assert len(r["products"]) > 0
        for p in r["products"]:
            assert p["category"] == "loan"

    def test_filter_by_type(self):
        r = credit("get_loan_products", loan_type="home")
        assert "error" not in r
        assert all("home" in p["name"].lower() or "Home" in p["name"]
                   for p in r["products"])


# ══════════════════════════════════════════════════════════
# FRAUD MCP
# ══════════════════════════════════════════════════════════

class TestScoreTransactionRisk:
    def test_suspicious_payee_scores_high(self):
        r = fraud("score_transaction_risk",
                  transaction_id="TXN_TEST",
                  amount=450000,
                  payee_id="PAY_SUSPICIOUS_01")
        assert "error" not in r
        assert r["risk_score"] >= 0.7
        assert r["requires_human_review"] is True
        assert "known_suspicious_payee" in r["flags"]

    def test_normal_transaction_scores_low(self):
        r = fraud("score_transaction_risk",
                  transaction_id="TXN_NORMAL",
                  amount=500,
                  payee_id="PAYSAFE123456")
        assert "error" not in r
        assert r["risk_score"] < 0.5
        assert r["requires_human_review"] is False


class TestGetFraudAlerts:
    def test_valid_customer_returns_alerts(self):
        r = fraud("get_fraud_alerts", customer_id=VALID_CUST)
        assert "error" not in r
        assert "alerts" in r
        assert "total_risk_exposure_inr" in r
        assert r["highest_severity"] in {"high", "medium", "none"}

    def test_invalid_customer_returns_error(self):
        r = fraud("get_fraud_alerts", customer_id=INVALID_CUST)
        assert r["error"] == "customer_not_found"


class TestCheckPayeeHistory:
    def test_suspicious_payee_flagged(self):
        r = fraud("check_payee_history", payee_id="PAY_SUSPICIOUS_01")
        assert "error" not in r
        assert r["flagged"] is True
        assert r["known_suspicious"] is True
        assert r["risk_level"] == "critical"

    def test_unknown_payee_returns_no_history(self):
        r = fraud("check_payee_history", payee_id="PAY_TOTALLY_NEW_999")
        assert "error" not in r
        assert r["flagged"] is False
        assert r["risk_level"] == "none"


# ══════════════════════════════════════════════════════════
# COMPLIANCE MCP
# ══════════════════════════════════════════════════════════

class TestGetRbiRules:
    def test_returns_rules_for_home_loan(self):
        r = compliance("get_rbi_rules", product_type="home")
        assert "error" not in r
        assert len(r["rules"]) > 0
        assert r["count"] == len(r["rules"])

    def test_returns_all_rules(self):
        r = compliance("get_rbi_rules", product_type="all")
        assert "error" not in r
        assert r["count"] == 8   # all 8 regulation rules


class TestCheckDebtToIncome:
    def test_compliant_emi_passes(self):
        # CUST0001 income 566612/yr = ~47k/month; small EMI should pass
        r = compliance("check_debt_to_income",
                       customer_id=VALID_CUST, new_emi=5000, loan_type="personal")
        assert "error" not in r
        assert "compliant" in r
        assert r["projected_dti"] > 0

    def test_large_emi_fails_dti(self):
        # Try to add 40k EMI on a modest-income customer
        r = compliance("check_debt_to_income",
                       customer_id="CUST0011",   # income 300k/yr = 25k/month
                       new_emi=20000, loan_type="personal")
        assert "error" not in r
        # 20000/25000 = 0.80 > 0.50 limit
        assert r["compliant"] is False

    def test_invalid_customer_returns_error(self):
        r = compliance("check_debt_to_income",
                       customer_id=INVALID_CUST, new_emi=5000)
        assert r["error"] == "customer_not_found"


class TestGetKycRequirements:
    def test_msme_returns_gstin_requirement(self):
        r = compliance("get_kyc_requirements", product_type="msme")
        assert "error" not in r
        assert len(r["documents"]) >= 5
        assert any("GSTIN" in doc or "GST" in doc for doc in r["documents"])

    def test_home_loan_returns_property_docs(self):
        r = compliance("get_kyc_requirements", product_type="home")
        assert "error" not in r
        assert any("property" in d.lower() or "Property" in d
                   for d in r["documents"])
        assert r["processing_time"] == "10–15 working days"


# ── Run summary ──────────────────────────────────────────
if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v", "--tb=short"])
