import os
import sys

# Add the project root to the Python path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.brokers.toss_client import TossClient
import json

def test_toss_api():
    print("Testing Toss API Integration...\n")
    try:
        # Initialize the client (will use .env credentials automatically)
        client = TossClient()
        
        print("1. Fetching OAuth Token...")
        token = client._get_token()
        print(f"   Success! Token: {token[:10]}...{token[-5:]}\n")
        
        print("2. Fetching Account List...")
        accounts_data = client.get_accounts()
        print("   Accounts Data:")
        print(json.dumps(accounts_data, indent=2, ensure_ascii=False))
        print("\n")
        
        # Determine the first account sequence (accountSeq) to use for holdings
        if not accounts_data.get("result"):
            print("   No accounts found in Toss response.")
            return
            
        first_account_seq = accounts_data["result"][0]["accountSeq"]
        print(f"3. Using accountSeq '{first_account_seq}' to fetch holdings...")
        
        # Temporarily override account_seq
        client.account_seq = first_account_seq
        holdings_data = client.get_holdings()
        
        print("   Holdings Data:")
        print(json.dumps(holdings_data, indent=2, ensure_ascii=False))
        print("\n🎉 Test Complete! The API connection is fully working.")
        
    except Exception as e:
        print(f"\n❌ Error during Toss API test: {e}")

if __name__ == "__main__":
    test_toss_api()
