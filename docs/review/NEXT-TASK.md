# NEXT TASK（给自动化执行方读取）

当前待执行：**v3.8.11 视觉返工**，工单见 `docs/review/order-v3811-visual-20261211.md`（21 项 A1–I5）。
基线测量与验收口径见 `docs/review/baseline-v3811-20261211.md`。

执行约束（摘要）：
1. 每项给「修复前/修复后」截图（1449×876），关键页明暗各一张；
2. 新增 `scripts/ui_symmetry_check.py`，输出五类清单（留白差>2px、徽章与文字相交、下拉<160 且为模型 id、
   文本硬截断、选中前后按钮数量变化）；
3. 给这些控件补稳定 objectName 以便自动核验：`replicaCardActions`、`replicaVideoDrop`、`replicaImageDrop`、
   `ecomTaskRow`、`ecomThumb`、`ecomSelectFailed`、`ecomFitToggle`、`settingsPolicyModelCombo`；
4. 任务历史列宽：类型 ≥96、产品 ≥120、任务名 Stretch ≥240（3.8.10 实测 76/72/80）；
5. 全量 pytest 失败 ⊆ 14 条白名单 + 已记录 flaky；click_sweep PASS；
6. 版本 3.8.11 → 重编 Inno（四页不变）+ 便携 zip → `gh release create v3.8.11` 双资产 + 双 SHA256。

红线：不改断点数值、不改 auto 缩放公式与 `test_interface_scaling.py`；不删控件消除重叠；不缩字号掩盖截断。
