import pandas as pd
import json
import re
import os

def process_cas_csv(file_path, output_path):
    print(f"Processing {file_path}...")
    try:
        # Load CSV, using quotechar to handle comma in titles if any
        df = pd.read_csv(file_path)
        
        # We need 'Journal' and '大类分区'
        # The '大类分区' looks like '3 [168/495]', we just need the '3'
        journal_map = {}
        
        for index, row in df.iterrows():
            journal_name = str(row['Journal']).strip().upper()
            rank_str = str(row['大类分区']).strip()
            
            # Extract the first digit (the rank)
            match = re.search(r'(\d)', rank_str)
            if match:
                rank = f"Q{match.group(1)}"
                journal_map[journal_name] = rank
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(journal_map, f, ensure_ascii=False, indent=2)
            
        print(f"Successfully processed {len(journal_map)} journals into {output_path}")
        
    except Exception as e:
        print(f"Error processing CSV: {e}")

if __name__ == "__main__":
    os.makedirs('app/data', exist_ok=True)
    process_cas_csv('app/data/cas_2025.csv', 'app/data/journal_db.json')
