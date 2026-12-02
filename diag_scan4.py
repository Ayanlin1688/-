path2 = "ui/pages/replica_page.py"
text2 = open(path2, encoding="utf-8").read()
lines2 = text2.split("\n")

def dump(lines, start, end, label):
    print("=== " + label + " (" + str(start+1) + "-" + str(end) + ") ===")
    for i in range(start, min(end, len(lines))):
        print(str(i+1) + ": " + lines[i])
    print()

for i, l in enumerate(lines2):
    if l.strip().startswith("def _safe_error"):
        dump(lines2, max(0,i-3), i+30, "def _safe_error")

for i, l in enumerate(lines2[:60]):
    print(str(i+1) + ": " + l)
