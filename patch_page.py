# -*- coding: utf-8 -*-
path2 = "ui/pages/replica_page.py"
text = open(path2, encoding="utf-8").read()

old_import = "from core.replica_capabilities import capabilities_for, replica_model_records, replica_models, validate_project"
new_import = "from core.replica_capabilities import capabilities_for, replica_model_records, replica_models, validate_project\nfrom core.replica_errors import message_for, normalize"
c_imp = text.count(old_import)
print("c_imp=" + str(c_imp))
if c_imp == 1:
    text = text.replace(old_import, new_import)

old_fn = "def _safe_error(error):\n    message = str(error or '')\n    if re.search(r'https?://|sk-[A-Za-z0-9]|Bearer\\s', message, re.I):\n        return tr('操作失败，请检查素材与连接后重试')\n    if re.search(r'[\\u4e00-\\u9fff]', message):\n        return message[:240]\n    return tr('操作失败，请检查素材与连接后重试')"
new_fn = "def _safe_error(error):\n    code, message_text = normalize(error)\n    if code:\n        return message_for(code)\n    message = str(error or '')\n    if re.search(r'https?://|sk-[A-Za-z0-9]|Bearer\\s', message, re.I):\n        return tr('操作失败，请检查素材与连接后重试')\n    if re.search(r'[\\u4e00-\\u9fff]', message):\n        return message[:240]\n    return tr('操作失败，请检查素材与连接后重试')"
c_fn = text.count(old_fn)
print("c_fn=" + str(c_fn))
if c_fn == 1:
    text = text.replace(old_fn, new_fn)

if c_imp == 1 and c_fn == 1:
    open(path2, "w", encoding="utf-8", newline="\n").write(text)
    print("PATCHED_OK")
else:
    print("NOT_PATCHED")
