import json
text = open("ui/pages/media_reverse_page.py", encoding="utf-8").read()
idx = text.find("def _add_file")
print(json.dumps(text[idx:idx+420]))
