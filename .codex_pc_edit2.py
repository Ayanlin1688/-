import io

path = "ui/pages/replica_page.py"
with io.open(path, "r", encoding="utf-8", newline="") as f:
    content = f.read()

def count_of(s):
    return content.count(s)

idx = content.find("_STATUS_TEXT = {")
end = content.find("}", idx)
old_block = content[idx:end+1]
print("OLD_BLOCK_REPR", repr(old_block))

if "cancelled" in old_block:
    print("ALREADY_HAS_CANCELLED")
else:
    new_block = old_block[:-1].rstrip() + ", 'cancelled': '\u5df2\u53d6\u6d88',\n}"
    assert content.count(old_block) == 1, "block not unique"
    content = content.replace(old_block, new_block, 1)

    anchor_c = "        for key in ('draft', 'queued', 'processing', 'succeeded', 'failed', 'uncertain'):\n            self.status_filter.addItem(_status_text(key), userData=key)\n"
    if content.count(anchor_c) != 1:
        print("ABORT_C", content.count(anchor_c))
    else:
        new_c = "        for key in ('draft', 'queued', 'processing', 'succeeded', 'failed', 'uncertain', 'cancelled'):\n            self.status_filter.addItem(_status_text(key), userData=key)\n"
        content = content.replace(anchor_c, new_c, 1)

        anchor_d = "            'QFrame#replicaCard {background:%s; border:1px solid %s; border-radius:%dpx;}'\n"
        if content.count(anchor_d) != 1:
            print("ABORT_D", content.count(anchor_d))
        else:
            new_d = anchor_d + "            'QLabel#replicaProjectStatus {background:#EEF2FF; color:#3B82F6; border-radius:8px; padding:2px 8px; font-size:11px; font-weight:600;}'\n"
            content = content.replace(anchor_d, new_d, 1)

            anchor_a = "        self.status_label = QLabel(_status_text(project.get('status')), self)\n        self.status_label.setObjectName('replicaProjectStatus')\n        self.status_label.hide()\n        layout.addWidget(self.status_label)\n"
            if content.count(anchor_a) != 1:
                print("ABORT_A", content.count(anchor_a))
            else:
                new_a = "        self.status_label = QLabel(_status_text(project.get('status')), self)\n        self.status_label.setObjectName('replicaProjectStatus')\n        layout.addWidget(self.status_label)\n"
                content = content.replace(anchor_a, new_a, 1)

                with io.open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(content)
                print("OK")
