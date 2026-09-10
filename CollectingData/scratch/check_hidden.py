import os
for f in os.listdir("."):
    if f.startswith("."):
        print("Hidden file:", f)
