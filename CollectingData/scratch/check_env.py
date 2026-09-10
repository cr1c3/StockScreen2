import os
from dotenv import load_dotenv

load_dotenv()
print("GEMINI_API_KEY exists:", "GEMINI_API_KEY" in os.environ)
print("GOOGLE_API_KEY exists:", "GOOGLE_API_KEY" in os.environ)
