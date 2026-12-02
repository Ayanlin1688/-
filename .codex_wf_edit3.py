import io

path = "ui/pages/replica_page.py"
with io.open(path, "r", encoding="utf-8", newline="") as f:
    content = f.read()

def count_of(s):
    return content.count(s)

anchor_badge_method = "    def _update_workflow_model_badge(self):\n        text = self.model_combo.currentText().strip()\n        self.workflow_model_badge.setText(text or tr('\u672a\u9009\u62e9\u6a21\u578b'))\n"
anchor_editable_tail = "        self.generate_hint.setText(reason)\n        self.generate_hint.setVisible(bool(reason))\n"
anchor_render_tail = "        self.result_progress_group.setVisible(bool(\n            project.get('result_path') or project.get('error') or project.get('task_id')\n            or project.get('status') in {'queued', 'processing', 'succeeded', 'failed', 'uncertain'}))\n"
anchor_refresh_tail = "                colors.get('warning', '#E8AB61'), px(8), surface, materials.text_color(1), border, px(7), px(8)))\n        self._layout_call.schedule()\n"

checks = {
    "badge_method": count_of(anchor_badge_method),
    "editable_tail": count_of(anchor_editable_tail),
    "render_tail": count_of(anchor_render_tail),
    "refresh_tail": count_of(anchor_refresh_tail),
}
print("counts", checks)

ok = all(v == 1 for v in checks.values())
if not ok:
    print("ABORT_COUNTS")
else:
    new_method = (
        "\n"
        "    def _update_workflow_highlight(self):\n"
        "        steps = getattr(self, 'workflow_steps', None)\n"
        "        if not steps:\n"
        "            return\n"
        "        project = self.repository.get(self.current_project_id) if self.current_project_id else None\n"
        "        has_video = bool(getattr(self, 'reference_video_path', ''))\n"
        "        has_images = bool(getattr(self, 'product_images', None))\n"
        "        prompt = self.prompt_edit.toPlainText().strip() if hasattr(self, 'prompt_edit') else ''\n"
        "        model = self.model_combo.currentText().strip() if hasattr(self, 'model_combo') else ''\n"
        "        submitted = bool(project and (project.get('task_id') or project.get('result_path')))\n"
        "        if not has_video or not has_images:\n"
        "            active_index = 0\n"
        "        elif not prompt or not model:\n"
        "            active_index = 1\n"
        "        elif submitted:\n"
        "            active_index = 2\n"
        "        else:\n"
        "            active_index = 0\n"
        "        for index, step in enumerate(steps):\n"
        "            step.setObjectName('replicaWorkflowStepActive' if index == active_index else 'replicaWorkflowStep')\n"
        "            step.style().unpolish(step)\n"
        "            step.style().polish(step)\n"
    )
    content = content.replace(anchor_badge_method, anchor_badge_method + new_method, 1)

    content = content.replace(
        anchor_editable_tail,
        anchor_editable_tail + "        self._update_workflow_highlight()\n",
        1,
    )

    content = content.replace(
        anchor_render_tail,
        anchor_render_tail + "        self._update_workflow_highlight()\n",
        1,
    )

    active_qss = (
        "        self.workflow_card.setStyleSheet(\n"
        "            'QFrame#replicaWorkflowStepActive {background:%s; border:1px solid %s; border-radius:%dpx;}'\n"
        "            % (materials.rgba(colors.get('accent_soft', '#E3F0FF')), colors['accent'], px(8))\n"
        "        )\n"
    )
    content = content.replace(anchor_refresh_tail, anchor_refresh_tail + active_qss, 1)
    content = content.replace(anchor_refresh_tail + active_qss, anchor_refresh_tail + active_qss + "        self._update_workflow_highlight()\n", 1)

    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    print("OK")
