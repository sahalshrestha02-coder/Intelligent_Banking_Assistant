import os
from neo4j import GraphDatabase
from dotenv import load_dotenv

load_dotenv()

URI = os.getenv("NEO4J_URI")
USERNAME = os.getenv("NEO4J_USERNAME")
PASSWORD = os.getenv("NEO4J_PASSWORD")
AUTH = (USERNAME, PASSWORD)

def verify_graph():
    driver = GraphDatabase.driver(URI, auth=AUTH)
    with driver.session() as session:
        # Check node counts
        result = session.run("MATCH (n) RETURN labels(n)[0] as Label, count(*) as Count ORDER BY Label")
        print("Node Counts:")
        for record in result:
            print(f"{record['Label']}: {record['Count']}")
        
        # Check relationship counts
        result = session.run("MATCH ()-[r]->() RETURN type(r) as Type, count(*) as Count ORDER BY Type")
        print("\nRelationship Counts:")
        for record in result:
            print(f"{record['Type']}: {record['Count']}")

    driver.close()

if __name__ == "__main__":
    verify_graph()
