import glob

for fp in glob.glob("/Users/yidonghyun/CodingFolder/Gemini_Projects/StockScreen2/CollectingData/src/templates/*.html"):
    with open(fp, "r", encoding="utf-8") as f:
        content = f.read()

    # Increase max-height for expanded accordions
    content = content.replace("max-height: 700px;", "max-height: 1500px;")
    content = content.replace("max-height: 800px;", "max-height: 1500px;")
    content = content.replace("max-height: 1100px;", "max-height: 2500px;")

    with open(fp, "w", encoding="utf-8") as f:
        f.write(content)
        
    print(f"Updated max-height in {fp}")
