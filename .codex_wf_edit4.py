import io

path = "ui/pages/replica_page.py"
with io.open(path, "r", encoding="utf-8", newline="") as f:
    content = f.read()

def count_of(s):
    return content.count(s)

anchor_qss_rule = "            'QFrame#replicaWorkflowStep {background:%s; border:1px solid %s; border-radius:%dpx;}'\n"
anchor_schedule_tail = "        self._layout_call.schedule()\n\n    def retranslate_ui(self):\n"

checks = {
    "qss_rule": count_of(anchor_qss_rule),
    "schedule_tail": count_of(anchor_schedule_tail),
}
print("counts", checks)

ok = all(v == 1 for v in checks.values())
if not ok:
    print("ABORT_COUNTS")
else:
    new_qss_rule = "            'QFrame#replicaWorkflowStepActive {background:#E3F0FF; border:1px solid #3B82F6; border-radius:12px;}'\n"
    content = content.replace(anchor_qss_rule, anchor_qss_rule + new_qss_rule, 1)

    new_schedule_tail = "        self._layout_call.schedule()\n        self._update_workflow_highlight()\n\n    def retranslate_ui(self):\n"
    content = content.replace(anchor_schedule_tail, new_schedule_tail, 1)

    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    print("OK")
