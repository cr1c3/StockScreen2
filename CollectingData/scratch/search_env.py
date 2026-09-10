import os
from dotenv import load_dotenv

load_dotenv()
for k in os.environ.keys():
    if "API" in k or "KEY" in k or "GEMINI" in k or "GOOGLE" in k or "SECRET" in k:
        print(f"Key found: {k}")
