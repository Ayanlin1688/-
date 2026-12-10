# v3.8.11 视觉规范裁决（spec-v3811-visual）· Phase 1 · 米拉

> 来源：工单 order-v3811 21 项 + 基线文档 + 两张 1449×876 实机截图 + ui/tokens.py + ui/palettes.py。
> 全部数值为**逻辑 px**，Phase3 必须经 tokens.px() 参与 interface_scale；颜色一律进 ui/palettes.py。

## 一、设计原则（5 条）

1. **单一基线，硬阈值裁决**：所有对齐来自 SPACE 8pt 栅格 + 统一 CONTENT_INSET=16 + TITLE_ROW_H=24；验收只用 ≤1px（基线/垂直居中）、≤2px（留白/左右边缘）判定，不用"看着齐"。
2. **选中是"加一层"，不是"换一块"**：选中态 = 8–12% alpha 浅底 + 2px 指示条或 1px 描边；任何状态下操作按钮的集合、几何、opacity、enabled 恒定。
3. **文字优先于装饰**：截断只能靠 minWidth + Qt.ElideRight + tooltip 解决；禁止下调 FONT；徽章统一 FONT.micro=11 + 8px 间距；文字对比 ≥4.5:1、非文字指示 ≥3:1。
4. **焦点语义分离 + 覆盖层不占内容像素**：键盘焦点 = 2px 主色环；鼠标焦点 = 1px 中性边框、0ms 清除主色环；overlay 按钮默认 55% alpha、hover 100%，命中区仅按钮自身 24×24。
5. **主题同源**：新增色全部写入明暗双主题，alpha 派生于既有 accent/semantic；禁止 widget 内硬编码 HEX 或魔法数字。

## 二、新增/复用 token 清单

### 2.1 度量 token（写入 ui/tokens.py，并加入 _BASE_METRICS 以随缩放更新）

| token | 值 | 派生/用途 |
|---|---|---|
| CONTENT_INSET | 16 | = SPACE.lg，卡片/页面统一内距，左右差 ≤2px |
| TITLE_ROW_H | 24 | = ICON.lg，标题行统一行盒 |
| DROPZONE_HEADER_H | 24 | 两列 dropzone 预留同高表头，防右侧多一行顶偏 |
| DROPZONE_H | 200 | 工单给定，两列等高 |
| CONTROL_H | 32 | 按钮/输入/下拉统一高 |
| TOOLBAR_H | 40 | = 32+8，顶部工具行 |
| ROW_H | 56 | H2 策略行高 |
| TABLE_ROW_H | 40 | F2 历史表行高 |
| TABLE_CELL_LINE_H | 20 | 徽章/时间统一行盒，保证同基线 |
| URL_BTN_W | 72 | = SPACE.xl×3，A3 固定按钮宽 |
| COMBO_MIN_W | 140 | I3 全局下拉下限 |
| COMBO_MIN_W_MODEL | 160 | A4 模型下拉下限（版本用 140） |
| COL_TYPE_MIN / COL_PRODUCT_MIN | 96 / 120 | F1 表格列下限 |
| SELECT_BAR_W | 2 | D2 左侧选中条 |
| FOCUS_RING_W / FOCUS_MOUSE_BORDER_W | 2 / 1 | H1 |
| OVERLAY_BTN / OVERLAY_INSET / OVERLAY_STRIP_H | 24 / 4 / 32 | E1，= ICON.lg / SPACE.xs / 4×8 |
| BADGE_H / BADGE_PAD_X / BADGE_PAD_Y / BADGE_GAP | 20 / 8 / 2 / 8 | = ICON.sm / SPACE.sm / SPACE.xs÷2 / SPACE.sm |
| RADIUS.badge | 4 | 新增一档，徽章专用 |
| BASELINE_TOL / INSET_TOL / ROW_CENTER_TOL | 1 / 2 / 1 | 断言阈值 |
| EMPTY_GAP | 12 | = SPACE.md，空态图标-文字间距 |

### 2.2 颜色 token（写入 THEMES['dark'] / THEMES['light']，沿用 tuple/HEX 命名风格）

| token | dark | light | 基准 |
|---|---|---|---|
| surface_selected | (120,147,196,32) ≈ #202B46 | (37,99,235,20) ≈ #EEF3FD | accent @12.5% / @8% |
| focus_keyboard | #7893C4 | #2563EB | = accent 别名 |
| focus_neutral | (37,48,82,200) | (226,232,240,255) | = border 别名 |
| overlay_button_bg | (17,26,49,140) | (255,255,255,140) | 55% 不透明 |
| overlay_button_bg_hover | (17,26,49,242) | (255,255,255,252) | 95%/99% |
| overlay_button_fg → _hover | #B8C0D4 → #EEF1F8 | #475569 → #0F172A | = text2 → text1 |
| badge_success_bg / fg | (74,222,128,36) / #4ADE80 | (34,197,94,26) / #15803D | 语义色 14%/10% tint |
| badge_warning_bg / fg | (251,191,36,36) / #FBBF24 | (245,158,11,26) / #B45309 | 同上 |
| badge_error_bg / fg | (248,113,113,36) / #F87171 | (245,108,108,26) / #B91C1C | 同上 |

对比度校验（WCAG，合成后）：徽章 success 7.4:1(d)/4.6:1(l)；warning 7.8:1(d)/4.7:1(l)；error 5.2:1(d)/5.9:1(l)；text1 on surface_selected 12.4:1(d)/16:1(l)；焦点环对邻面 5.7:1(d)/5.2:1(l)；text3 on surface 5.9:1(d)/6.4:1(l)。全部达标。

## 三、统一对齐基线（所有项共用）

- 卡片内距：padding_left = padding_right = padding_top = CONTENT_INSET(16)，左右差 ≤2px。
- 标题行：高 TITLE_ROW_H=24，说明与标题 Qt.AlignBaseline，文字底部像素差 ≤1px。
- 控件：高 CONTROL_H=32；下拉 minWidth ≥ COMBO_MIN_W(140)；elide = Qt.ElideRight + tooltip 全文。
- 徽章：高 20、padding-x 8、FONT.micro 11、RADIUS.badge 4；徽章↔文字↔按钮间距 ≥ BADGE_GAP(8)。
- 垂直居中：所有行内控件 Qt.AlignVCenter，中心 y 与行中心差 ≤1px。

## 四、视觉规范裁决表（A–H 18 项 + I 全局 5 条）

| 项号 | 现象 | 规范裁决（具体数值/token） | token | 明暗取值 | 验证要点 |
|---|---|---|---|---|---|
| A1 | 两 dropzone 顶部不齐；说明压头部 | 两列共用 DROPZONE_HEADER_H=24 表头，容器顶边 y 差 ≤1px，高均 DROPZONE_H=200，列间距 SPACE.md=12；"商品图(0/6)…"注记放入右侧表头行（FONT.caption 12/text2）；"本地立即可用，远端自动同步"移入卡片 footer 右对齐、右内距 16、FONT.caption 12/text3，与标题矩形不相交、水平间隙 ≥16 | DROPZONE_HEADER_H=24, DROPZONE_H=200, CONTENT_INSET=16 | text2 #B8C0D4/#475569；text3 #8C95AE/#526075 | 两盒顶边 y 差 ≤1px；说明矩形与头部不相交；盒高 200 |
| A2 | 按钮重复 | 每个 dropzone 内只留 1 个入口，删除下方同文案通栏按钮；"手动上传"×2→1、"添加图片"×2→1；唯一例外：两 URL 行各自的"导入"按列计（视频列/图片列各 1）；保留按钮距盒底 16px、高 32 | CONTROL_H=32, CONTENT_INSET=16 | — | 同名按钮计数=1（"导入"按行计=2）；按钮矩形不相交 |
| A3 | URL 行挤压裁切 | URL 行独立一行，左右边与 dropzone 对齐（差 ≤2px），高 CONTROL_H=32；输入框 Stretch，按钮固定 URL_BTN_W=72，gap SPACE.sm=8；两列 URL 行底边 y 差 ≤1px；长文本 FONT.caption 12 + ElideRight + tooltip | URL_BTN_W=72, CONTROL_H=32 | — | 按钮宽实测 72；行底边差 ≤1px；按钮右缘距卡片右边 16px |
| A4 | 模型下拉仅 40px | 模型 minWidth=160、版本 minWidth=140；不足时换行新增一行，禁止压缩；选中文本 FONT.body 13 + ElideRight + tooltip 完整 id | COMBO_MIN_W_MODEL=160, COMBO_MIN_W=140 | — | 探针宽 ≥160/140；id 全显；FONT 未下调 |
| A5 | 说明与标题不对齐 | 标题 FONT.subtitle 15 与说明 FONT.caption 12 同一 QHBoxLayout、Qt.AlignBaseline；说明右对齐到卡右内距 16px；基线像素差 ≤1px | TITLE_ROW_H=24, BASELINE_TOL=1 | — | 文字底部 y 差 ≤1px；说明右缘距卡右 16px |
| B1 | 选中后按钮消失 | 选中态 = 1px accent 描边 + surface_selected 浅底；"下载/复制/删除"行 opacity=1.0、enabled、rect 不变；断言前后集合一致 | surface_selected, accent | (120,147,196,32)/(37,99,235,20) | 前后按钮数一致、rect 差 ≤1px、无 visibility 变化 |
| C1 | 历史无清空入口 | 标题行右侧"清空记录"文字按钮：FONT.caption 12/text2、右内距 16、与标题基线差 ≤1px、命中高 ≥CONTROL_H=32、hover→text1；二次确认；空态 = ICON.lg 24 + FONT.caption/text3，间距 12 | CONTENT_INSET, CONTROL_H, ICON.lg | text2 #B8C0D4/#475569；text3 #8C95AE/#526075 | 按钮在卡内可点；确认弹窗出现；空态文案出现 |
| D1 | 全选/删除只在底部 | 顶部工具行右侧加"全选本页/清空选择/删除(n)"，右内距 16、控件高 32、间距 8、行高 TOOLBAR_H=40；与底部同 stylesheet/size | TOOLBAR_H=40, CONTROL_H=32 | — | 不滚动即可见三按钮；顶/底文案与 enable 同步 |
| D2 | 选中整行亮蓝 | 选中行 = surface_selected 浅底 + 左侧 SELECT_BAR_W=2 主色条；复选框保持 accent；禁止整行高饱和蓝/亮度反转 | surface_selected, SELECT_BAR_W=2 | dark ≈#202B46 / light ≈#EEF3FD | 选中行像素 S≤20%；左条 2px；复选框色不变 |
| E1 | 叉号盖住缩略图 | 按钮 24×24 置于缩略图框右上角保留动作条：距框右/上 OVERLAY_INSET=4，动作条高 32，图像内容区从 frame.top+32 起；默认 bg 55% alpha、hover 100%（MOTION.fast=120ms），图标 text2→text1；命中区仅按钮本身 | OVERLAY_BTN=24, OVERLAY_INSET=4, OVERLAY_STRIP_H=32 | bg (17,26,49,140)→(17,26,49,242) / (255,255,255,140)→(255,255,255,252) | 按钮 rect ∩ 图像 rect = ∅；alpha≈0.55→1.0；点图像仍触发选择 |
| E2 | 复选框与开关重叠 | 同行时两控件各占独立 cell，矩空间隙 ≥SPACE.lg=16；宽不足换行（第二行 top=第一行底+8） | SPACE.lg=16, SPACE.sm=8 | — | 两 rect 不相交；未删控件 |
| E3 | 状态与按钮挤一起 | 同一 QHBoxLayout：标题左 FONT.subtitle 15 + ElideRight+tooltip，按钮组右对齐右内距 16；标题右缘↔按钮左缘 ≥SPACE.md=12；标题最多换 2 行 | SPACE.md=12, FONT.subtitle | — | 间隙 ≥12px；elide 生效 tooltip 全文；按钮 rect 完整 |
| F1 | 徽章重叠、任务名截断 | 列宽 min：类型 96 / 产品 120 / 任务名 Stretch；徽章高 20、padding-x 8、min-width 24；间距 ≥BADGE_GAP=8；任务名 ElideRight+tooltip | COL_TYPE_MIN=96, COL_PRODUCT_MIN=120, BADGE_GAP=8 | 徽章 fg/bg 见 2.2 | 徽章 rect 两两不相交；tooltip=全名 |
| F2 | 状态徽章与时间基线不齐 | 行高 TABLE_ROW_H=40；所有单元格 Qt.AlignVCenter；徽章与时间统一 TABLE_CELL_LINE_H=20 行盒；基线差 ≤1px；时间列右内距 16 | TABLE_ROW_H=40, TABLE_CELL_LINE_H=20 | — | 徽章文字底边与时间文字底边 y 差 ≤1px |
| G1 | 应用名出现两次 | 删除内容区"LIN AIGC 自动化客户端"，仅保留左栏品牌；如需页标题用"设置" FONT.title 20/text1 | FONT.title=20 | text1 #EEF1F8/#0F172A | 内容区无应用名；文本计数=1 |
| G2 | 设置对齐/顶部留白不对称 | 内容卡 padding 左=右=上=16（差 ≤2px）；左栏首项与内容区标题文字基线差 ≤2px；顶部起点同一 y（差 ≤2px） | CONTENT_INSET=16, TITLE_ROW_H=24, INSET_TOL=2 | — | padding 左右差 ≤2；标题基线−首项基线 ≤2 |
| H1 | 下拉残留蓝焦点边 | 键盘焦点=2px 主色环；鼠标 press=0ms 清除主色环，仅留 1px 中性边框；禁用 widget 默认 focus 样式 | focus_keyboard/focus_neutral, FOCUS_RING_W=2, FOCUS_MOUSE_BORDER_W=1 | ring #7893C4/#2563EB；neutral (37,48,82,200)/(226,232,240,255) | Tab 后环 2px 主色；点击后 1px 中性无蓝像素 |
| H2 | 行内控件基线不齐 | 策略行高统一 ROW_H=56；标题/开关/下拉 Qt.AlignVCenter，中心 y 与行中心差 ≤1px | ROW_H=56, ROW_CENTER_TOL=1 | — | rect.center().y() 差 ≤1px；行高实测 56 |
| I1 | 全局栅格 | x/y 落在 8 或 16 栅格；微距仅允许 4/8/12/16/24；同级控件左右留白差 ≤2px | SPACE 全量, INSET_TOL=2 | — | ui_symmetry_check.py 留白清单为空 |
| I2 | 徽章压字/压按钮 | 徽章↔文字↔按钮最小间距 8；高 20、padding-x 8、FONT.micro 11、RADIUS.badge=4；相交即失败 | RADIUS.badge=4 | 六枚 badge fg/bg 见 2.2 | 相交清单为空；对比度 ≥4.5:1 |
| I3 | 下拉只显示一个字母 | 所有下拉 minWidth ≥140（模型 160）；FONT.body 13 + ElideRight + tooltip；弹出项高 ≥32 | COMBO_MIN_W=140/160 | — | 下拉宽 <140 清单为空 |
| I4 | 选中态误伤操作 | 仅 surface_selected + 1px accent 描边或 2px 左条；按钮 opacity=1、enabled、rect 不变 | surface_selected, SELECT_BAR_W=2 | 同上 | 按钮数量变化清单为空；S≤20% |
| I5 | overlay 遮挡/拦点击 | 默认 alpha≈0.55、hover=1.0（120ms）；按钮 rect 与内容 rect 不相交；命中区仅 24×24 | overlay_button_bg/hover, MOTION.fast | 同 E1 | alpha 校验；hit-test 图像点击仍生效 |

## 五、避免什么（返工红线）

1. 禁止下调 FONT 掩盖截断——只能靠 minWidth + elide + tooltip。
2. 禁止删控件消除重叠：A2 只删"重复入口"保留唯一入口，E2 拆分而非删开关。
3. 禁止整行高饱和蓝/亮度反转；选中只用 8–12% alpha 浅底 + 2px 条。
4. 禁止鼠标点击后残留主色焦点环；焦点环只认键盘来源。
5. 禁止 overlay 用透明大面板或覆盖图像像素；命中区 = 24×24 按钮自身。
6. 禁止硬编码 HEX/魔法数字；颜色进 palettes.py、尺寸进 tokens.py 且走 px()。
7. 禁止改断点、auto 缩放公式、test_interface_scaling.py、安装器 AppId 与四页。
8. 禁止以"看起来好了/美观/协调"作为验收结论；每条必须给 rect 数值/断言。

## 六、给 Phase3 的落地提示

- 新增度量 token 必须加入 tokens.py::_BASE_METRICS，否则 set_interface_scale() 不缩放。
- 新增颜色写入 THEMES['dark']/['light']；alpha 用 tuple、实色用 HEX。
- 建议抽三个共用件：make_badge(kind, text)、apply_selected(widget, on)、焦点来源事件过滤器；避免 21 处手写样式。
- scripts/ui_symmetry_check.py 断言与本表"验证要点"一一对应；截图口径 1449×876、明暗各一张关键页。
