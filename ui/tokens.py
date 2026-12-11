"""设计 token：间距 / 圆角 / 字号 / 动效。

颜色一律从 ui.palettes 的主题 token 获取；本模块只承载与语言无关的
度量常量，供界面代码统一引用（禁止再散落魔法数字）。
"""
from __future__ import annotations

import re

# 间距体系（8pt 制：4 / 8 / 12 / 16 / 24）
SPACE = {
    'xs': 4,    # 元素内微距
    'sm': 8,    # 控件间距
    'md': 12,   # 卡片内距
    'lg': 16,   # 组间距 / 页边距
    'xl': 24,   # 分区留白
}

# 圆角体系（两档：控件 / 容器）
RADIUS = {
    'control': 8,     # 按钮 / 输入 / 小控件
    'container': 12,  # 卡片 / 弹窗 / 容器
    'badge': 4,       # v3.8.11 徽章专用
}

# 字号梯度（像素）
FONT = {
    'micro': 11,    # 徽标 / 极小注记
    'caption': 12,  # 辅助文字
    'body': 13,     # 正文
    'subtitle': 15, # 小标题
    'title': 20,    # 页面标题
    'hero': 28,     # 主标题 / 统计大数
}

# 图标尺寸三档（冻结：16 / 20 / 24）
ICON = {
    'sm': 16,  # 行内小图标
    'md': 20,  # 工具栏 / 列表
    'lg': 24,  # 大按钮 / 空态
}

# 动效时长（毫秒）
MOTION = {
    'fast': 120,   # 即时反馈（hover / 按压）
    'base': 180,   # 状态切换
    'slow': 300,   # 展开 / 层级过渡
}

# 导航两态宽度
NAV_COLLAPSED_WIDTH = 64
NAV_EXPAND_WIDTH = 240

# 主窗口最小尺寸（单一来源）。ui/main_window.py 的 setMinimumSize 与
# tests/test_window_geometry.py / test_window_resize.py / test_responsive_layout.py
# 的断言都引用它，避免规格调整后测试与实际漂移。
WINDOW_MIN_SIZE = (1000, 680)

# ---------------------------------------------------------------------------
# v3.8.11 视觉返工度量（spec-v3811-visual §2.1，全部为逻辑 px）。
#
# 每个名字既作为模块级常量暴露，也登记进 METRICS；METRICS 加入 _BASE_METRICS
# 后，set_interface_scale() 的既有循环即可通过 _GlobalMetrics.update() 把缩放
# 结果同步回模块级名字（无需改动 px/logical_width/interface_scale 的逻辑）。
# 运行期取当前缩放后的值请用 ``tokens.METRICS['NAME']``；静态导入的名字只在
# 导入时刻的缩放下有效，与既有 SPACE/RADIUS/FONT 的用法保持一致。
# ---------------------------------------------------------------------------
CONTENT_INSET = 16
TITLE_ROW_H = 24
DROPZONE_HEADER_H = 24
DROPZONE_H = 200
CONTROL_H = 32
TOOLBAR_H = 40
ROW_H = 56
TABLE_ROW_H = 40
TABLE_CELL_LINE_H = 20
URL_BTN_W = 72
COMBO_MIN_W = 140
COMBO_MIN_W_MODEL = 160
COL_TYPE_MIN = 96
COL_PRODUCT_MIN = 120
SELECT_BAR_W = 2
FOCUS_RING_W = 2
FOCUS_MOUSE_BORDER_W = 1
OVERLAY_BTN = 24
OVERLAY_INSET = 4
OVERLAY_STRIP_H = 32
BADGE_H = 20
BADGE_PAD_X = 8
BADGE_PAD_Y = 2
BADGE_GAP = 8
BASELINE_TOL = 1
INSET_TOL = 2
ROW_CENTER_TOL = 1
EMPTY_GAP = 12


class _GlobalMetrics(dict):
    """set_interface_scale() 缩放新度量时，同步刷新同名模块级常量。"""

    def update(self, values=None, **kwargs):  # noqa: D102 - 见类说明
        merged = dict(values or {}, **kwargs)
        super().update(merged)
        globals().update(merged)


METRICS = _GlobalMetrics({
    'CONTENT_INSET': CONTENT_INSET,
    'TITLE_ROW_H': TITLE_ROW_H,
    'DROPZONE_HEADER_H': DROPZONE_HEADER_H,
    'DROPZONE_H': DROPZONE_H,
    'CONTROL_H': CONTROL_H,
    'TOOLBAR_H': TOOLBAR_H,
    'ROW_H': ROW_H,
    'TABLE_ROW_H': TABLE_ROW_H,
    'TABLE_CELL_LINE_H': TABLE_CELL_LINE_H,
    'URL_BTN_W': URL_BTN_W,
    'COMBO_MIN_W': COMBO_MIN_W,
    'COMBO_MIN_W_MODEL': COMBO_MIN_W_MODEL,
    'COL_TYPE_MIN': COL_TYPE_MIN,
    'COL_PRODUCT_MIN': COL_PRODUCT_MIN,
    'SELECT_BAR_W': SELECT_BAR_W,
    'FOCUS_RING_W': FOCUS_RING_W,
    'FOCUS_MOUSE_BORDER_W': FOCUS_MOUSE_BORDER_W,
    'OVERLAY_BTN': OVERLAY_BTN,
    'OVERLAY_INSET': OVERLAY_INSET,
    'OVERLAY_STRIP_H': OVERLAY_STRIP_H,
    'BADGE_H': BADGE_H,
    'BADGE_PAD_X': BADGE_PAD_X,
    'BADGE_PAD_Y': BADGE_PAD_Y,
    'BADGE_GAP': BADGE_GAP,
    'BASELINE_TOL': BASELINE_TOL,
    'INSET_TOL': INSET_TOL,
    'ROW_CENTER_TOL': ROW_CENTER_TOL,
    'EMPTY_GAP': EMPTY_GAP,
})

_BASE_METRICS = {name: dict(values) for name, values in (
    ('SPACE', SPACE), ('RADIUS', RADIUS), ('FONT', FONT), ('ICON', ICON),
    ('METRICS', METRICS),
)}
_SCALE = 1.0
MIN_INTERFACE_SCALE = 0.25
REFERENCE_WINDOW_WIDTH = 1920.0


def interface_scale():
    return _SCALE


def px(value):
    return round(value * _SCALE)


def logical_width(value):
    """Return a width in the unscaled layout coordinate system.

    Geometry is painted at ``interface_scale()``. Breakpoints use this
    coordinate system for both automatic and manually capped window scaling.
    """
    try:
        width = float(value)
    except (TypeError, ValueError):
        return 0.0
    scale = max(float(_SCALE), 0.01)
    return width / scale


def set_interface_scale(scale):
    global _SCALE, NAV_COLLAPSED_WIDTH, NAV_EXPAND_WIDTH
    _SCALE = max(MIN_INTERFACE_SCALE, min(2.0, float(scale)))
    for name, values in _BASE_METRICS.items():
        globals()[name].update({key: px(value) for key, value in values.items()})
    NAV_COLLAPSED_WIDTH = px(64)
    NAV_EXPAND_WIDTH = px(240)


def scale_stylesheet(source, scale=None):
    factor = _SCALE if scale is None else scale
    return re.sub(r'(-?\d+(?:\.\d+)?)px\b',
                  lambda match: f'{float(match.group(1)) * factor:g}px', source)
