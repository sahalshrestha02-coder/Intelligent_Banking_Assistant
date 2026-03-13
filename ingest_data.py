import pandas as pd
import os
from neo4j import GraphDatabase
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

URI = os.getenv("NEO4J_URI")
USERNAME = os.getenv("NEO4J_USERNAME")
PASSWORD = os.getenv("NEO4J_PASSWORD")
AUTH = (USERNAME, PASSWORD)

DATA_DIR = "files"

def run_query(driver, query, parameters=None):
    with driver.session() as session:
        session.run(query, parameters)

def ingest_data():
    driver = GraphDatabase.driver(URI, auth=AUTH)
    
    try:
        # 1. Setup Constraints
        print("Setting up constraints...")
        constraints = [
            "CREATE CONSTRAINT customer_id FOR (c:Customer) REQUIRE c.id IS UNIQUE",
            "CREATE CONSTRAINT account_id FOR (a:Account) REQUIRE a.id IS UNIQUE",
            "CREATE CONSTRAINT product_id FOR (p:Product) REQUIRE p.id IS UNIQUE",
            "CREATE CONSTRAINT transaction_id FOR (t:Transaction) REQUIRE t.id IS UNIQUE",
            "CREATE CONSTRAINT loan_id FOR (l:Loan) REQUIRE l.id IS UNIQUE",
            "CREATE CONSTRAINT regulation_id FOR (r:Regulation) REQUIRE r.id IS UNIQUE",
            "CREATE CONSTRAINT risk_flag_id FOR (f:RiskFlag) REQUIRE f.id IS UNIQUE",
            "CREATE CONSTRAINT branch_id FOR (b:Branch) REQUIRE b.id IS UNIQUE"
        ]
        for c in constraints:
            try:
                run_query(driver, c)
            except Exception as e:
                print(f"Constraint might already exist: {e}")

        # 2. Ingest Products
        print("Ingesting Products...")
        products_df = pd.read_csv(f"{DATA_DIR}/products.csv")
        for _, row in products_df.iterrows():
            query = """
            MERGE (p:Product {id: $id})
            SET p.name = $name,
                p.category = $category,
                p.min_balance = toFloat($min_balance),
                p.interest_rate = toFloat($interest_rate),
                p.eligibility_criteria = $eligibility_criteria
            """
            run_query(driver, query, row.to_dict())

        # 3. Ingest Regulations
        print("Ingesting Regulations...")
        regs_df = pd.read_csv(f"{DATA_DIR}/regulation_rules.csv")
        for _, row in regs_df.iterrows():
            query = """
            MERGE (r:Regulation {id: $id})
            SET r.source = $source,
                r.title = $title,
                r.description = $description,
                r.effective_date = date($effective_date),
                r.applies_to = $applies_to
            """
            run_query(driver, query, row.to_dict())

        # 4. Ingest Customers and Branches
        print("Ingesting Customers and Branches...")
        customers_df = pd.read_csv(f"{DATA_DIR}/customers.csv")
        for _, row in customers_df.iterrows():
            params = row.to_dict()
            # Branch node
            run_query(driver, "MERGE (b:Branch {id: $branch_id}) SET b.city = $city", params)
            # Customer node
            query = """
            MERGE (c:Customer {id: $id})
            SET c.name = $name,
                c.pan = $pan,
                c.phone = $phone,
                c.email = $email,
                c.credit_score = toInteger($credit_score),
                c.kyc_status = $kyc_status,
                c.segment = $segment,
                c.annual_income = toFloat($annual_income),
                c.created_at = datetime($created_at)
            WITH c
            MATCH (b:Branch {id: $branch_id})
            MERGE (c)-[:BELONGS_TO_BRANCH]->(b)
            """
            run_query(driver, query, params)

        # 5. Ingest Accounts
        print("Ingesting Accounts...")
        accounts_df = pd.read_csv(f"{DATA_DIR}/accounts.csv")
        for _, row in accounts_df.iterrows():
            params = row.to_dict()
            query = """
            MERGE (a:Account {id: $id})
            SET a.type = $type,
                a.balance = toFloat($balance),
                a.status = $status,
                a.last_txn_date = datetime($last_txn_date),
                a.opened_date = datetime($opened_date),
                a.ifsc = $ifsc
            WITH a
            MATCH (c:Customer {id: $customer_id})
            MERGE (c)-[:HAS_ACCOUNT]->(a)
            WITH a
            MATCH (b:Branch {id: $branch_id})
            MERGE (a)-[:HELD_AT]->(b)
            """
            run_query(driver, query, params)

        # 6. Ingest Loans
        print("Ingesting Loans...")
        loans_df = pd.read_csv(f"{DATA_DIR}/loans.csv")
        for _, row in loans_df.iterrows():
            params = row.to_dict()
            # Clean regulation_ids (some have multiple)
            reg_ids = str(params['regulation_ids']).split('|')
            params['reg_ids'] = reg_ids
            
            query = """
            MERGE (l:Loan {id: $id})
            SET l.type = $type,
                l.amount = toFloat($amount),
                l.outstanding = toFloat($outstanding),
                l.emi = toFloat($emi),
                l.rate_pct = toFloat($rate_pct),
                l.tenure_months = toInteger($tenure_months),
                l.status = $status,
                l.disbursed_date = datetime($disbursed_date),
                l.next_emi_date = datetime($next_emi_date)
            WITH l
            MATCH (c:Customer {id: $customer_id})
            MERGE (c)-[:HAS_LOAN]->(l)
            WITH l
            UNWIND $reg_ids AS rid
            MATCH (r:Regulation {id: rid})
            MERGE (l)-[:GOVERNED_BY]->(r)
            """
            run_query(driver, query, params)

        # 7. Ingest Transactions
        print("Ingesting Transactions...")
        txns_df = pd.read_csv(f"{DATA_DIR}/transactions.csv")
        for _, row in txns_df.iterrows():
            params = row.to_dict()
            query = """
            MERGE (t:Transaction {id: $id})
            SET t.amount = toFloat($amount),
                t.type = $type,
                t.channel = $channel,
                t.timestamp = datetime($timestamp),
                t.risk_score = toFloat($risk_score),
                t.description = $description,
                t.status = $status
            WITH t
            MATCH (a:Account {id: $account_id})
            MERGE (a)-[:PERFORMED_TRANSACTION]->(t)
            WITH t
            MERGE (p:Payee {id: $payee_id})
            MERGE (t)-[:TO_PAYEE]->(p)
            """
            run_query(driver, query, params)

        # 8. Ingest Risk Flags
        print("Ingesting Risk Flags...")
        flags_df = pd.read_csv(f"{DATA_DIR}/risk_flags.csv")
        for _, row in flags_df.iterrows():
            params = row.to_dict()
            query = """
            MERGE (f:RiskFlag {id: $id})
            SET f.type = $type,
                f.severity = $severity,
                f.description = $description,
                f.flagged_date = datetime($flagged_date),
                f.resolved = toBoolean($resolved)
            WITH f
            MATCH (t:Transaction {id: $transaction_id})
            MERGE (t)-[:HAS_RISK_FLAG]->(f)
            """
            run_query(driver, query, params)

        # 9. Ingest Fraud Links
        print("Ingesting Fraud Links...")
        links_df = pd.read_csv(f"{DATA_DIR}/fraud_links.csv")
        for _, row in links_df.iterrows():
            query = """
            MATCH (c1:Customer {id: $from_customer})
            MATCH (c2:Customer {id: $to_customer})
            MERGE (c1)-[rel:SUSPICIOUS_LINK]->(c2)
            SET rel.reason = $reason,
                rel.confidence = toFloat($confidence)
            """
            run_query(driver, query, row.to_dict())

        # 10. Link Accounts to Products
        print("Linking Accounts to Products...")
        link_account_product_query = """
        MATCH (a:Account), (p:Product)
        WHERE (a.type = 'savings' AND p.name CONTAINS 'Savings')
           OR (a.type = 'current' AND p.name CONTAINS 'Current')
        MERGE (a)-[:HAS_PRODUCT]->(p)
        """
        run_query(driver, link_account_product_query)

        # 11. Link Products to Regulations
        print("Linking Products to Regulations...")
        link_product_reg_query = """
        MATCH (p:Product), (r:Regulation)
        WHERE p.category = r.applies_to OR r.applies_to = 'all'
        MERGE (p)-[:GOVERNED_BY]->(r)
        """
        run_query(driver, link_product_reg_query)

        print("Data Ingestion Complete!")

    finally:
        driver.close()

if __name__ == "__main__":
    ingest_data()
