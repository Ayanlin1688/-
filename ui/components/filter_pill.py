"""筛选胶囊（U4-2）：从旧的高保真零件模块迁出的 ``pill`` / ``repaint_pill``。

视觉保持不变（定高 30px、字号 13px、radius 15px、左右 padding 12px），
颜色全部来自 ``materials.palette()``，不再有硬编码十六进制色值。
``colors()`` 保留旧实现的键名，供既有断言直接取 ``text2`` 等值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QPushButton

from .. import materials
from ..tokens import px


def colors() -> dict:
    """当前主题下的胶囊配色；键名与旧实现 ``colors()`` 保持一致。"""
    theme = materials.palette()
    return {
        'bg': theme['bg1'],
        'surface': materials.rgba(theme['surface']),
        'surface_alt': materials.rgba(theme['surface'][:3], 120),
        'border': materials.rgba(theme['border']),
        'text1': theme['text1'],
        'text2': theme['text2'],
        'text3': theme['text3'],
        'accent': theme['accent'],
        'on_accent': theme.get('on_accent', materials.ECOMMERCE['white']),
        'accent2': theme['accent2'],
        'accent_rgba': materials.rgba(theme['accent_rgb'], 0.16),
        'light': bool(theme['light']),
    }


def pill(text: str, parent=None, active: bool = False) -> QPushButton:
    button = QPushButton(text, parent)
    button.setCursor(Qt.PointingHandCursor)
    # V6：胶囊定高 30px（radius 15 = 全圆角），字号 13px，文字在 30px 内垂直居中。
    button.setFixedHeight(px(30))
    font = button.font()
    font.setPixelSize(px(13))
    button.setFont(font)
    button.setObjectName('hiPill')
    button.setProperty('pillActive', bool(active))
    button.setStyleSheet(_pill_qss(active))
    return button


def _pill_qss(active: bool) -> str:
    c = colors()
    # 高度由 pill() 的 setFixedHeight(px(30)) 决定；QSS 里不能再写 min-height，
    # 否则 Qt 会用 QSS 的最小高度顶掉定高（实测会被压到 22px 并裁切文字）。
    if active:
        return ('#hiPill {background:%s; color:%s; border:1px solid %s; '
                'border-radius:%dpx; padding:0 %dpx; font-size:%dpx; font-weight:600;}'
                % (c['accent'], c['on_accent'], c['accent'],
                   px(15), px(12), px(13)))
    return ('#hiPill {background:transparent; color:%s; border:1px solid %s; '
            'border-radius:%dpx; padding:0 %dpx; font-size:%dpx;}'
            ' #hiPill:hover {background:%s; color:%s;}'
            % (c['text2'], c['border'], px(15), px(12), px(13),
               c['accent_rgba'], c['text1']))


def repaint_pill(button: QPushButton, active: bool) -> None:
    button.setProperty('pillActive', bool(active))
    button.setStyleSheet(_pill_qss(active))
