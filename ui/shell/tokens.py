"""整壳骨架专用度量 token。

设计数值全部来自 ``DESIGN_EXTRACT.md`` 的 R01-R18 与层级 token 表。
本模块只承载度量，**不承载颜色**——颜色一律由 ``ui.materials.palette()``
按当前主题实时取得，避免硬编码色值突破 test_design_tokens 的 160 预算。

既有 ``ui/tokens.py`` 的 SPACE/RADIUS/ICON/FONT/NAV_* 被测试精确冻结，
不得修改；本模块是新骨架的独立补充，与旧常量并存。
"""
from __future__ import annotations

from ..tokens import px

# 8px 基准间距栅格（R03）。
SHELL_SPACE = {
    'xxs': 4,
    'xs': 8,
    'sm': 12,
    'md': 16,
    'lg': 20,
    'xl': 24,
    'xxl': 32,
    'xxxl': 40,
}

# 层级圆角（R02）：卡片 16、悬浮岛 20、控件 10、胶囊 10、子导航 12。
SHELL_RADIUS = {
    'control': 10,
    'capsule': 10,
    'subnav': 12,
    'card': 16,
    'glass': 16,
    'floating': 20,
}

# 字号阶梯（R06）：display/title/subtitle/body/caption/overline，含行高倍率。
SHELL_FONT = {
    'display': (24, 32),
    'title': (18, 26),
    'subtitle': (15, 22),
    'body': (13, 20),
    'caption': (12, 18),
    'overline': (11, 16),
}

# 动效（R10/R14/R16-R18）：毫秒 + QEasingCurve 名称。
SHELL_MOTION = {
    'indicator': 240,     # 侧栏滑动胶囊（OutCubic）
    'sidebar': 260,       # 侧栏宽度与主内容重排（OutCubic）
    'hover': 120,         # 悬停提亮（OutCubic）
    'press': 100,         # 按压反馈（OutCubic）
    'page': 180,          # 页面淡变（OutCubic）
    'reduced': 0,         # 减弱动效：位移归零
    'easing': 'OutCubic',
}

# 侧栏双态宽度与热区（R01/R07），复用 ui.tokens 冻结常量以免两处漂移。
from ..tokens import NAV_COLLAPSED_WIDTH, NAV_EXPAND_WIDTH  # noqa: E402

SHELL_WIDTH = {
    'collapsed': NAV_COLLAPSED_WIDTH,   # 64
    'expanded': NAV_EXPAND_WIDTH,       # 240
    'titlebar': 48,                     # 原生 Fluent 标题栏高度（由框架固定，不缩放）
    'header': 40,                       # 内容区头部行（页面标题 + 全局状态）
    'nav_row': 40,                      # 导航项高 40px（热区 ≥ 28）
    'group_header': 28,
    'brand_row': 56,                    # 侧栏顶部品牌行（DESIGN_EXTRACT 3.1）
    'floating_gap': 24,                 # 悬浮岛距内容底边
    'action_bar': 56,                   # 悬浮岛高度（有动作时才占位）
}

# 响应式断点（R04 / D5）：按可用宽度分三段，中间段保持用户偏好。
BREAK_COLLAPSE = 1200   # < 1200：强制收起 64
BREAK_EXPAND = 1400     # ≥ 1400：展开 240

HIT_MIN = 28  # 所有可点击控件热区下限（R07，100% 基准，随 px() 缩放）


def shell_px(value: int) -> int:
    """骨架度量的缩放入口，语义上等价于 ui.tokens.px。"""
    return px(value)
