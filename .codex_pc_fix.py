import io

path = "ui/pages/replica_page.py"
with io.open(path, "r", encoding="utf-8", newline="") as f:
    content = f.read()

bad = "    'succeeded': '\u5df2\u5b8c\u6210', 'failed': '\u5931\u8d25', 'uncertain': '\u7b49\u5f85\u786e\u8ba4',, 'cancelled': '\u5df2\u53d6\u6d88',\n"
good = "    'succeeded': '\u5df2\u5b8c\u6210', 'failed': '\u5931\u8d25', 'uncertain': '\u7b49\u5f85\u786e\u8ba4', 'cancelled': '\u5df2\u53d6\u6d88',\n"

count = content.count(bad)
print("bad_count", count)
if count != 1:
    print("ABORT")
else:
    content = content.replace(bad, good, 1)
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    print("OK")
