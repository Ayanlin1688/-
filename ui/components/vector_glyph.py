"""矢量字形图标：以 qfluentwidgets 的 FluentIcon 渲染，替代拿 emoji / Unicode
字符当图标用的旧写法（⬆ / 🐱 / 📄 / ☰）。

设计约束（v3.8.9 F10 / F12）：
* 图标永远来自矢量路径（FluentIconBase.icon），不使用任何字符 glyph；
* 取色走 ``materials.palette()`` 的语义色（默认 ``text2``），随主题刷新，
  浅色/深色取色不同，杜绝硬编码白/黑；
* 固定尺寸绘制（默认 18px 逻辑像素），供 F12 门禁断言 pixmap 非空；
* 只暴露 ``pixmap()`` / ``glyph_color()`` 两个只读接口供门禁取证。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QPixmap
from PyQt5.QtWidgets import QLabel

from qfluentwidgets import FluentIcon as FIF

from .. import materials
from ..tokens import px


class VectorGlyph(QLabel):
    """主题感知的矢量图标标签。

    Args:
        glyph: ``FluentIcon`` 成员，例如 ``FIF.UP``。
        size: 逻辑像素边长（经 :func:`ui.tokens.px` 缩放）。
        color_role: ``materials.palette()`` 中的语义色键，默认 ``text2``。
    """

    def __init__(self, glyph=FIF.UP, size=18, color_role='text2', parent=None):
        super().__init__(parent)
        self._glyph = glyph
        self._size = int(size)
        self._color_role = color_role
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setObjectName('vectorGlyph')
        self._pixmap = QPixmap()
        self.refresh_glyph()
        materials.register_theme_callback(self.refresh_glyph)

    def glyph_color(self) -> str:
        """当前图标取色（十六进制），供门禁断言深浅主题差异。"""
        return str(materials.palette()[self._color_role])

    def refresh_glyph(self):
        """按当前主题重绘矢量图标；尺寸与取色均从语义 token 派生。"""
        color = QColor(self.glyph_color())
        side = px(self._size)
        self._pixmap = self._glyph.icon(color=color).pixmap(side, side)
        self.setPixmap(self._pixmap)
        self.setFixedSize(side, side)

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def refresh_interface_scale(self):
        """ui_scale 变化时重算固定尺寸（与主题刷新同源）。"""
        self.refresh_glyph()


__all__ = ['VectorGlyph']
