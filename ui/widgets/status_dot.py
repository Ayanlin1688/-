"""规范状态点：以绘制的圆点 / 圆环替代 ✓ ⚠ ● ○ 等文字符号。

交互语义上「点」只承担状态与选中提示，不参与布局拉伸；
按钮 / 菜单需要图示时用 dot_icon() 返回的 QIcon（双倍分辨率保持锐利）。
"""
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QWidget

from .. import materials
from ..tokens import px

SEMANTIC_KEYS = ('success', 'warning', 'error', 'neutral')


def semantic_dot_color(name):
    """语义状态点颜色。

    success / warning 取 materials.semantic_colors()；error 取主题 palette 的
    error（semantic_colors() 未提供 error）；neutral 取 text3 作为中性灰。
    """
    key = str(name or '').casefold()
    if key == 'neutral':
        return QColor(materials.palette()['text3'])
    for color_name, rgb in materials.semantic_colors():
        if color_name == key:
            return QColor(*rgb)
    if key == 'error':
        return QColor(materials.palette()['error'])
    return QColor(materials.palette()['text2'])


class Dot(QWidget):
    """Static 状态点：⌀px(8) 实心/圆环 + 2px 外环，语义色走 materials。"""

    def __init__(self, size=8, color=None, filled=True, semantic=None, parent=None):
        super().__init__(parent)
        self._size = max(px(4), px(size))
        self._ring = px(2)
        self._filled = bool(filled)
        self._semantic = semantic
        self._color = semantic_dot_color(semantic) if semantic else QColor(
            color if color is not None else semantic_dot_color('success'))
        self.setFixedSize(self._size + self._ring * 2, self._size + self._ring * 2)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        if semantic:
            materials.register_theme_callback(self._refresh_semantic_color)

    def _refresh_semantic_color(self):
        try:
            self._color = semantic_dot_color(self._semantic)
            self.update()
        except RuntimeError:
            pass

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def set_filled(self, filled):
        self._filled = bool(filled)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = self._size
        offset = (self.width() - side) / 2
        rect = QRectF(offset, offset, side, side)
        # 2px 外环：沿核心圆外缘绘制，形成统一的状态点光晕。
        ring = QColor(self._color)
        ring.setAlpha(96)
        painter.setPen(QPen(ring, self._ring))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(rect.adjusted(-self._ring / 2, -self._ring / 2,
                                          self._ring / 2, self._ring / 2))
        if self._filled:
            painter.setPen(Qt.NoPen)
            painter.setBrush(self._color)
            painter.drawEllipse(rect)
        else:
            painter.setPen(QPen(self._color, max(1.5, side / 6)))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(rect.adjusted(1, 1, -1, -1))


def dot_icon(color=None, size=10, filled=True, semantic=None):
    """按钮 / 菜单用圆点图标（2x 绘制，逻辑尺寸保持 size）。"""
    pixmap = QPixmap(px(size) * 2, px(size) * 2)
    pixmap.setDevicePixelRatio(2.0)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    color = semantic_dot_color(semantic) if semantic else QColor(
        color if color is not None else semantic_dot_color('success'))
    side = px(size)
    rect = QRectF(side * 0.15, side * 0.15, side * 0.7, side * 0.7)
    if filled:
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(rect)
    else:
        painter.setPen(QPen(color, max(1.1, side / 9)))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(rect.adjusted(0.6, 0.6, -0.6, -0.6))
    painter.end()
    return QIcon(pixmap)
