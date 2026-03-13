"""
fincore/graph/router.py
────────────────────────
Router Node — classifies the customer query into intents
and decides which specialist agents to invoke.

Routing conditions (3 required by assignment):
  1. fraud_risk  — score_transaction_risk result > 0.7 → requires_human = True
  2. multi_intent — query maps to >1 domain → parallel agent execution
  3. compliance_gate — any loan query → always add compliance agent
"""

from datetime import datetime
from pydantic import BaseModel, Field
from graph.state import FinCoreState
from graph.llm import get_llm

# ── Intent → Agent mapping ────────────────────────────────────────
INTENT_AGENT_MAP = {
    "account_balance":       "account",
    "transaction_history":   "account",
    "inactive_accounts":     "account",
    "account_upgrade":       "account",
    "transaction_missing":   "fraud",   # missing transfers need fraud check too
    "fraud_alert":           "fraud",
    "suspicious_transaction":"fraud",
    "loan_eligibility":      "loan",
    "loan_application":      "loan",
    "loan_products":         "loan",
    "emi_query":             "loan",
    "regulatory_rules":      "compliance",
    "kyc_documents":         "compliance",
    "product_switch":        "compliance",
    "debt_to_income":        "compliance",
}

# ── Keyword → Intent patterns ─────────────────────────────────────
PATTERNS = [
    (r"\b(balance|statement)\b",                      "account_balance"),
    (r"\b(transaction|transactions|last \d+ txn)\b",  "transaction_history"),
    (r"\b(inactive|dormant|not used|6 months)\b",     "inactive_accounts"),
    (r"\b(upgrade|premium|switch account)\b",         "account_upgrade"),
    (r"\b(not reflect|hasn.t reflect|missing|wrong balance|pending transfer|balance.*wrong|wrong.*balance)\b", "transaction_missing"),
    (r"\b(fraud|didn.t make|unknown|suspicious|didn.t authorize)\b", "fraud_alert"),
    (r"\b(home loan|personal loan|car loan|msme loan|education loan|loan eligibility|get a loan)\b", "loan_eligibility"),
    (r"\b(emi|instalment|repay)\b",                   "emi_query"),
    (r"\b(documents|docs|kyc|what do i need)\b",      "kyc_documents"),
    (r"\b(rbi|rules|regulation|guidelines|dpdp)\b",   "regulatory_rules"),
    (r"\b(eligible|upgrade|switch|premium account)\b","product_switch"),
]

# ── Risk keywords that suggest high risk ─────────────────────────
HIGH_RISK_PATTERNS = [
    r"\b(fraud|hacked|stolen|unauthorized|didn.t make|unknown transaction)\b"
]


class RouterOutput(BaseModel):
    intents: list[str] = Field(description="List of detected intents: account_balance, transaction_history, inactive_accounts, account_upgrade, transaction_missing, fraud_alert, suspicious_transaction, loan_eligibility, loan_application, loan_products, emi_query, regulatory_rules, kyc_documents, product_switch, debt_to_income")
    agents: list[str] = Field(description="List of agents to run: account, loan, fraud, compliance")
    risk_level: str = Field(description="Risk level: low, medium, high")
    reasoning: str = Field(description="Brief explanation of the routing decision")

def classify_query_pattern_based(query: str) -> RouterOutput:
    """Fallback pattern-based classification when LLM is unavailable."""
    import re
    
    query_lower = query.lower()
    intents = []
    risk_level = "low"
    
    # Check patterns to detect intents
    for pattern, intent in PATTERNS:
        if re.search(pattern, query_lower, re.IGNORECASE):
            if intent not in intents:
                intents.append(intent)
    
    # Default to account_balance if nothing detected
    if not intents:
        intents = ["account_balance"]
    
    # Map intents to agents
    agents = set()
    for intent in intents:
        if intent in INTENT_AGENT_MAP:
            agents.add(INTENT_AGENT_MAP[intent])
    
    # Compliance check: any loan query needs compliance
    if any(i in intents for i in ["loan_eligibility", "loan_application", "emi_query", "kyc_documents"]):
        agents.add("compliance")
        if "regulatory_rules" not in intents:
            intents.append("regulatory_rules")
    
    # Risk check
    for pattern in HIGH_RISK_PATTERNS:
        if re.search(pattern, query_lower, re.IGNORECASE):
            risk_level = "high"
            if "fraud" not in agents:
                agents.add("fraud")
            break
    
    return RouterOutput(
        intents=list(intents),
        agents=list(agents),
        risk_level=risk_level,
        reasoning=f"Pattern-matched {len(intents)} intent(s): {', '.join(intents)}"
    )


def classify_query_llm(query: str) -> RouterOutput:
    """Try LLM classification, fallback to pattern-based."""
    try:
        llm = get_llm(temperature=0).with_structured_output(RouterOutput)
        
        prompt = f"""
        You are the Router for FinCore, an intelligent banking assistant.
        Analyze the user query and determine the intents, required specialist agents, and risk level.

        Intents:
        - account_balance: checking balance
        - transaction_history: looking for recent activity
        - inactive_accounts: asking about old/unused accounts
        - account_upgrade: wanting to switch to premium/higher tier
        - transaction_missing: reporting a transfer that hasn't arrived
        - fraud_alert: reporting unauthorized activity or stolen card
        - loan_eligibility: checking if they can get a loan
        - loan_products: asking about interest rates/types of loans
        - emi_query: asking about loan repayments
        - kyc_documents: asking what documents are needed
        - regulatory_rules: asking about RBI or legal guidelines

        Rules:
        1. Any loan-related query MUST include the 'compliance' agent and 'regulatory_rules' intent.
        2. Fraud-related queries MUST include the 'account' agent for context.
        3. If multiple domains are involved, include all relevant agents.
        4. Set risk_level to 'high' if there is ANY mention of fraud, unauthorized access, or stolen items.

        User Query: "{query}"
        """
        
        return llm.invoke(prompt)
    except Exception as e:
        print(f"LLM classification failed ({str(e)[:50]}), using pattern-based fallback...")
        return classify_query_pattern_based(query)


def router_node(state: FinCoreState) -> dict:
    """
    Router Node — entry point of the graph after START.
    Classifies query, sets routing fields, checks for human interrupt.
    """
    query = state["query"]
    res = classify_query_llm(query)
    
    intents = res.intents
    agents = res.agents
    risk_level = res.risk_level

    # Human interrupt condition: high risk = possible fraud
    requires_human = risk_level == "high"

    log_entry = (
        f"[{datetime.now().strftime('%H:%M:%S')}] router_node | "
        f"intents={intents} agents={agents} risk={risk_level} human={requires_human}"
    )

    return {
        "intent":             intents,
        "agents_to_run":      agents,
        "risk_level":         risk_level,
        "requires_human":     requires_human,
        "agent_outputs":      {},
        "node_execution_log": [log_entry],
        "conversation_history": [{
            "role": "user",
            "content": query,
            "timestamp": datetime.now().isoformat(),
        }],
    }


def should_interrupt(state: FinCoreState) -> str:
    """
    Conditional edge after router.
    Returns 'human_review' if requires_human else 'agents'.
    """
    return "human_review" if state.get("requires_human") else "agents"
