import pandas as pd
import json
import os

FILES_DIR = "files"
DATA_DIR = "data"

def convert():
    csv_to_json_map = {
        "customers.csv": "customers.json",
        "accounts.csv": "accounts.json",
        "transactions.csv": "transactions.json",
        "loans.csv": "loans.json",
        "products.csv": "products.json",
        "regulation_rules.csv": "regulation_rules.json",
        "risk_flags.csv": "risk_flags.json",
        "fraud_links.csv": "fraud_links.json"
    }

    for csv_file, json_file in csv_to_json_map.items():
        csv_path = os.path.join(FILES_DIR, csv_file)
        json_path = os.path.join(DATA_DIR, json_file)
        
        if not os.path.exists(csv_path):
            print(f"Skipping {csv_file}, not found.")
            continue
            
        print(f"Converting {csv_file} to {json_file}...")
        df = pd.read_csv(csv_path)
        
        # Special handling for regulation_rules (applies_to is pipe-separated string, should be list if possible)
        # But let's check what the code expects.
        # compliance_mcp.py: "product_type in r.get('applies_to', [])" -> expects a list or string?
        # Let's look at compliance_mcp.py line 108: "product_type in r.get('applies_to', [])"
        # If product_type is 'msme' and applies_to is 'msme', 'msme' in 'msme' is True.
        # But if it's 'savings|current', 'savings' in 'savings|current' is True. 
        # Actually, it's safer to convert to list.
        
        if csv_file == "regulation_rules.csv":
            df['applies_to'] = df['applies_to'].apply(lambda x: x.split('|') if isinstance(x, str) else x)
            
        # Convert to list of dicts and save
        data = df.to_dict(orient='records')
        with open(json_path, 'w') as f:
            json.dump(data, f, indent=2)

    print("Conversion complete!")

if __name__ == "__main__":
    convert()
