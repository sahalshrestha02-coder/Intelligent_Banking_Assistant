# FinCore System Prompts Directory

This directory contains comprehensive system prompts for the FinCore Intelligent Banking Assistant, a multi-agent AI system designed to handle complex banking queries with oversight and compliance.

## 📋 Prompt Files

### Core Orchestration Prompts

#### 1. **router_system_prompt.md**
**Role**: Intent Classification & Agent Routing
**Responsibilities**:
- Analyze customer queries to extract intents
- Determine which specialist agents should handle the query
- Assess risk level (low/medium/high)
- Decide if human review is required

**Key Outputs**:
- Intent taxonomy (12+ intents)
- Agent mapping rules
- Risk classification framework
- Routing examples

**Use Case**: First node in the execution graph - determines all downstream processing

---

#### 2. **aggregator_system_prompt.md**
**Role**: Response Synthesis & Output Generation
**Responsibilities**:
- Combine outputs from multiple specialist agents
- Ground responses in retrieved data (no hallucinations)
- Format responses in professional banking tone
- Provide actionable guidance to customers

**Key Features**:
- Response structure templates
- Citation format standards
- Error handling approaches
- Output examples for different scenarios

**Use Case**: Final node before response - shapes customer-facing output

---

### Specialist Agent Prompts

#### 3. **account_agent_prompt.md**
**Domain**: Account Management & Transactions
**Responsibilities**:
- Retrieve account summaries and balances
- Provide transaction history and analysis
- Identify inactive/dormant accounts
- Assess account upgrade eligibility

**Key Tools**:
- `get_account_summary()` - Account list with balances
- `get_transactions()` - Recent transaction history
- `get_inactive_accounts()` - Dormant account detection

**Regulatory Compliance**:
- RBI REG007 (Dormant Account Guidelines)
- Account statement transparency
- Transaction dispute timelines

---

#### 4. **loan_agent_prompt.md**
**Domain**: Loan Eligibility & EMI Calculations
**Responsibilities**:
- Assess loan eligibility based on credit profile
- Calculate EMI and loan terms
- Review existing loan portfolio
- Recommend appropriate loan products

**Loan Types Supported**:
- Personal Loans
- Home Loans
- Car Loans (max 7-year tenure per REG008)
- MSME Business Loans
- Education Loans

**Risk Assessment**:
- Credit score thresholds
- Debt-to-Income (DTI) ratio limits
- Eligibility criteria per product
- EMI affordability checks

---

#### 5. **fraud_agent_prompt.md**
**Domain**: Fraud Detection & Security
**Responsibilities**:
- Score transaction risk using ML framework
- Generate fraud alerts for high-risk activities
- Assess account compromise probability
- Provide security recommendations

**Risk Scoring Framework**:
- Amount anomalies (30% weight)
- Geolocation anomalies (25% weight)
- Velocity anomalies (20% weight)
- Behavioral anomalies (15% weight)
- Network anomalies (10% weight)

**Escalation Triggers**:
- Risk score >0.8: Critical (auto-block)
- Risk score 0.6-0.8: High (verify & hold)
- Risk score 0.3-0.6: Medium (manual review)
- Risk score <0.3: Low (auto-approve)

---

#### 6. **compliance_agent_prompt.md**
**Domain**: Regulatory Compliance & KYC
**Responsibilities**:
- Verify KYC requirements and documentation
- Communicate RBI regulations and guidelines
- Check product eligibility per compliance rules
- Manage regulatory reporting obligations

**Compliance Areas**:
- Know-Your-Customer (KYC) verification
- Anti-Money Laundering (AML) compliance
- Sanctions/PEP screening
- Transaction monitoring and reporting
- Data privacy (DPDP) compliance

**KYC by Segment**:
- Retail Customers (basic + enhanced)
- MSME Business Customers
- NRI Customers
- High-Risk Individuals

---

## 🔄 Graph Execution Flow

```
┌─────────────┐
│  Customer   │
│    Query    │
└──────┬──────┘
       │
       ▼
┌─────────────────────┐
│  ROUTER AGENT       │
│  (extract intents & │
│   determine agents) │
└────────────┬────────┘
             │
      ┌──────▼──────┐
      │ Risk High?  │
      └──┬───────┬──┘
    YES ▼       ▼ NO
        │   ┌──────────────────────┐
        │   │  DISPATCH AGENTS     │
        │   │  (parallel execution)│
        │   ├─ Account Agent       │
        │   ├─ Loan Agent          │
        │   ├─ Fraud Agent         │
        │   └─ Compliance Agent    │
        │   └──────────────────────┘
        │             │
        │      ┌──────▼──────┐
        │      │ Merge       │
        │      │ Outputs     │
        │      └──────┬──────┘
        │             │
        ▼             ▼
    ┌───────────────────────┐
    │ HUMAN REVIEW NODE     │
    │ (if required)         │
    └───────────┬───────────┘
                │
                ▼
    ┌────────────────────┐
    │ AGGREGATOR AGENT   │
    │ (synthesize output)│
    └───────────┬────────┘
                │
                ▼
         ┌──────────────┐
         │   Response   │
         │ to Customer  │
         └──────────────┘
```

## 🎯 Key Design Principles

### 1. **Multi-Intent Support**
- Queries can trigger multiple intents
- Multiple agents can run in parallel
- Results are merged systematically

### 2. **Risk-Based Routing**
- Low-risk queries → Immediate agent dispatch
- High-risk queries → Human review required
- Risk assessment at multiple stages

### 3. **Data Grounding**
- All responses backed by retrieved data
- No hallucinations or assumptions
- Clear source attribution

### 4. **Regulatory Compliance**
- All outputs follow RBI guidelines
- Compliance checks before dispatch
- Audit trail for all decisions

### 5. **Fallback Patterns**
- Pattern-based classification if LLM unavailable
- Template formatting if LLM synthesis fails
- Graceful degradation throughout

---

## 📊 Intent Taxonomy

### Account Intents (4)
- account_balance
- transaction_history
- inactive_accounts
- account_upgrade

### Fraud Intents (3)
- transaction_missing
- fraud_alert
- suspicious_transaction

### Loan Intents (4)
- loan_eligibility
- loan_application
- loan_products
- emi_query

### Compliance Intents (4)
- kyc_documents
- regulatory_rules
- product_switch
- debt_to_income

---

## 🔐 Agent Mapping Rules

| Intent | Primary Agent | Supporting Agents |
|--------|--------------|-------------------|
| account_balance | account | - |
| transaction_history | account | fraud (if suspicious) |
| inactive_accounts | account | compliance |
| account_upgrade | account | compliance |
| transaction_missing | account | fraud |
| fraud_alert | fraud | account |
| suspicious_transaction | fraud | account |
| loan_eligibility | loan | compliance |
| loan_application | loan | compliance |
| loan_products | loan | - |
| emi_query | loan | compliance |
| kyc_documents | compliance | - |
| regulatory_rules | compliance | - |
| product_switch | compliance | account, loan |
| debt_to_income | compliance | loan |

---

## 💡 Usage Examples

### Example 1: Balance Query
```
Query: "What is my account balance?"
→ Router: intent=[account_balance], agents=[account], risk=low
→ Account Agent: retrieve balance
→ Aggregator: format response
→ Output: Balance and account status
```

### Example 2: Fraud Report
```
Query: "I didn't make a ₹50,000 transaction"
→ Router: intent=[fraud_alert, transaction_missing], agents=[account, fraud], risk=high
→ Requires Human Review: Yes
→ Account Agent: fetch transactions
→ Fraud Agent: score transaction risk
→ Human Reviewer: Approve escalation
→ Aggregator: Create fraud report
→ Output: Fraud confirmed, chargeback initiated
```

### Example 3: Loan Application
```
Query: "Can I get a 20 lakh home loan?"
→ Router: intent=[loan_eligibility, regulatory_rules], agents=[loan, compliance], risk=low
→ Loan Agent: check eligibility, calculate EMI
→ Compliance Agent: verify KYC, check RBI rules
→ Aggregator: present eligibility & terms
→ Output: Eligible, EMI ₹16,500/month, apply today
```

---

## 📝 Updating Prompts

### When to Update
1. **New Intent**: Add to taxonomy in router_system_prompt.md
2. **New Agent**: Create agent_specific_system_prompt.md
3. **Regulation Change**: Update relevant agent prompt with new RBI rule
4. **Process Improvement**: Refine agent logic or examples

### Update Process
1. Edit the relevant `.md` file
2. Test new prompts in development environment
3. Validate with sample queries
4. Update this README with changes
5. Deploy with version control

---

## 🧪 Testing Prompts

### Validation Checklist
- [ ] Intent correctly classified
- [ ] Right agents dispatched
- [ ] Risk level accurate
- [ ] Compliance rules applied
- [ ] Response grounded in data
- [ ] No hallucinations
- [ ] Professional tone maintained
- [ ] Regulatory compliance met

### Test Cases by Type
- **Happy Path**: Standard queries that should work smoothly
- **Edge Cases**: Boundary conditions and unusual inputs
- **Error Cases**: Missing data, API failures, exceptions
- **Compliance Cases**: Regulatory triggers, high-risk scenarios

---

## 📚 Related Documentation

- **Architecture**: See `../graph/` for implementation details
- **MCP Servers**: See `../mcp_servers/` for data sources
- **API Docs**: See FastAPI docs at `/docs`
- **LangGraph Docs**: https://langchain-ai.github.io/langgraph/

---

## 🚀 Future Enhancements

1. **Multi-Language Support**: Prompts in Hindi, Tamil, Telugu, etc.
2. **Personalization**: Adapt tone based on customer segment
3. **Context Awareness**: Remember previous interactions
4. **Sentiment Analysis**: Detect customer frustration
5. **A/B Testing**: Test prompt variations for effectiveness

---

## 📞 Support

For questions about prompts:
- Check the specific agent prompt file
- Review example scenarios
- Test with sample queries
- Contact development team: dev@fincore.in

---

**Last Updated**: March 13, 2026
**Version**: 1.0
**Status**: Production Ready
