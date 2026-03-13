"""
fincore/mcp_servers/core_banking_mcp.py
────────────────────────────────────────
MCP Server 1 — Core Banking
Tools:
  - get_account_summary
  - get_transactions
  - get_inactive_accounts
"""

from __future__ import annotations
import json, os
from datetime import datetime
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

def _load(f): return json.load(open(os.path.join(DATA_DIR, f)))

# ── in-memory store ──
_customers    = {c["id"]: c for c in _load("customers.json")}
_accounts_raw = _load("accounts.json")
_accounts     = {a["id"]: a for a in _accounts_raw}
_by_customer  = {}
for a in _accounts_raw:
    _by_customer.setdefault(a["customer_id"], []).append(a)

_txns_raw = _load("transactions.json")
_txns_by_acc: dict[str, list] = {}
for t in _txns_raw:
    _txns_by_acc.setdefault(t["account_id"], []).append(t)


# ════════════════════════════════════════════
# TOOL 1 — get_account_summary
# ════════════════════════════════════════════

def get_account_summary(customer_id: str) -> dict[str, Any]:
    """
    Return all accounts owned by a customer with balance, type, status.

    Input:  customer_id (str)
    Output: { customer_id, name, accounts: List[Account] }
    Errors: customer_not_found
    """
    if customer_id not in _customers:
        return {"error": "customer_not_found", "customer_id": customer_id}

    cust = _customers[customer_id]
    accs = _by_customer.get(customer_id, [])

    return {
        "customer_id": customer_id,
        "name":        cust["name"],
        "accounts": [
            {
                "id":            a["id"],
                "type":          a["type"],
                "balance":       a["balance"],
                "status":        a["status"],
                "last_txn_date": a["last_txn_date"],
                "ifsc":          a["ifsc"],
                "branch_id":     a["branch_id"],
            }
            for a in accs
        ],
        "total_accounts": len(accs),
    }


# ════════════════════════════════════════════
# TOOL 2 — get_transactions
# ════════════════════════════════════════════

def get_transactions(account_id: str, limit: int = 5) -> dict[str, Any]:
    """
    Return recent transactions for an account, sorted by date descending.

    Input:  account_id (str), limit (int, default 5, max 50)
    Output: { account_id, transactions: List[Transaction], count }
    Errors: account_not_found, limit_exceeded
    """
    if account_id not in _accounts:
        return {"error": "account_not_found", "account_id": account_id}
    if limit > 50:
        return {"error": "limit_exceeded", "max": 50}

    txns = sorted(
        _txns_by_acc.get(account_id, []),
        key=lambda t: t["timestamp"],
        reverse=True
    )[:limit]

    return {
        "account_id":   account_id,
        "account_type": _accounts[account_id]["type"],
        "balance":      _accounts[account_id]["balance"],
        "transactions": [
            {
                "id":          t["id"],
                "amount":      t["amount"],
                "type":        t["type"],
                "channel":     t["channel"],
                "description": t["description"],
                "payee_id":    t["payee_id"],
                "timestamp":   t["timestamp"],
                "risk_score":  t["risk_score"],
                "status":      t["status"],
            }
            for t in txns
        ],
        "count": len(txns),
    }


# ════════════════════════════════════════════
# TOOL 3 — get_inactive_accounts
# ════════════════════════════════════════════

def get_inactive_accounts(customer_id: str, inactive_days: int = 180) -> dict[str, Any]:
    """
    Return accounts inactive for more than inactive_days.

    Input:  customer_id (str), inactive_days (int, default 180)
    Output: { customer_id, inactive_accounts: List[Account], threshold_days }
    Errors: customer_not_found
    """
    if customer_id not in _customers:
        return {"error": "customer_not_found", "customer_id": customer_id}

    now = datetime.now()
    result = []
    for a in _by_customer.get(customer_id, []):
        try:
            last = datetime.fromisoformat(a["last_txn_date"])
            days_inactive = (now - last).days
            if days_inactive >= inactive_days:
                result.append({
                    "id":            a["id"],
                    "type":          a["type"],
                    "balance":       a["balance"],
                    "status":        a["status"],
                    "last_txn_date": a["last_txn_date"],
                    "days_inactive": days_inactive,
                })
        except Exception:
            continue

    return {
        "customer_id":        customer_id,
        "inactive_accounts":  result,
        "threshold_days":     inactive_days,
        "count":              len(result),
    }


# ── Tool registry ──
TOOLS = {
    "get_account_summary":   get_account_summary,
    "get_transactions":      get_transactions,
    "get_inactive_accounts": get_inactive_accounts,
}

def call_tool(name: str, **kwargs) -> dict:
    if name not in TOOLS:
        return {"error": "tool_not_found", "tool": name}
    try:
        return TOOLS[name](**kwargs)
    except TypeError as e:
        return {"error": "invalid_params", "detail": str(e)}
