"""Raster LIN brand chrome and the navigation rail's user avatar."""
from PyQt5.QtCore import Qt, QRectF, QVariantAnimation
from PyQt5.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPen, QPixmap
from qfluentwidgets import NavigationWidget
from core.version import APP_NAME
from ..assets import asset_path
from ..motion import reduced_motion
from ..tokens import MOTION, RADIUS, px

# 品牌 logo 的 UI 双档逻辑尺寸：导航折叠 24、常规 32（均落在 4px 栅格上）。
LOGO_SIZES = (24, 32)
# hover 提亮过渡时长与「即时反馈」动效 token 一致。
HOVER_MS = MOTION['fast']
# hover 提亮叠层最大 alpha：只做轻微提亮，不改变品牌色相。
HOVER_TINT_ALPHA = 30


def logo_pixmap(size=64, compact=False):
    """Load the transparent LIN tile at four device pixels per logical pixel."""
    name = 'app-small.png' if compact else ('app.png' if size <= 64 else 'app-512.png')
    path = asset_path(name)
    pixmap = QPixmap(str(path)) if path.is_file() else QPixmap()
    if pixmap.isNull():
        fallback = asset_path('app.png')
        pixmap = QPixmap(str(fallback)) if fallback.is_file() else QPixmap()
    if not pixmap.isNull():
        pixmap = pixmap.scaled(size * 4, size * 4, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        pixmap.setDevicePixelRatio(4)
    return pixmap


class _RailWidget(NavigationWidget):
    """Static rail widget: fixed compact footprint, clickable like nav items."""

    def __init__(self, width=64, height=64, parent=None):
        super().__init__(isSelectable=False, parent=parent)
        self._rail_size = (width, height)
        self._hover_amount = 0.0
        self._hover_animation = QVariantAnimation(self)
        self._hover_animation.setDuration(HOVER_MS)
        self._hover_animation.valueChanged.connect(self._set_hover_amount)
        self.setFixedSize(width, height)
        self.setCursor(Qt.PointingHandCursor)

    def _set_hover_amount(self, value):
        self._hover_amount = float(value)
        self.update()

    def _animate_hover(self, target):
        if reduced_motion():
            self._hover_animation.stop()
            self._set_hover_amount(target)
            return
        self._hover_animation.stop()
        self._hover_animation.setStartValue(self._hover_amount)
        self._hover_animation.setEndValue(float(target))
        self._hover_animation.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._animate_hover(1.0)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._animate_hover(0.0)

    def setCompacted(self, isCompacted: bool):
        self.setFixedSize(*[px(value) for value in self._rail_size])

    def _paint_hover_tint(self, painter, rect, radius=None):
        """hover 提亮：叠一层低 alpha 白，透明度随 120ms 过渡线性上升。

        ``radius`` 为 ``None`` 时按椭圆（头像）绘制，否则按圆角矩形（logo 磁贴）。
        """
        if self._hover_amount <= 0.0:
            return
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, int(round(HOVER_TINT_ALPHA * self._hover_amount))))
        if radius is None:
            painter.drawEllipse(rect)
        else:
            painter.drawRoundedRect(rect, radius, radius)


class BrandLogo(_RailWidget):
    """Green LIN tile with the full single-line English title when expanded."""

    def __init__(self, parent=None):
        super().__init__(64, 68, parent)
        self._expanded = False
        self.title_text = APP_NAME
        self.setAccessibleName(APP_NAME)
        self.setToolTip(APP_NAME)

    def set_expanded(self, expanded):
        """Show the single English brand title beside the tile."""
        self._expanded = bool(expanded)
        self._apply_size()
        self.update()

    def setCompacted(self, isCompacted: bool):
        self._apply_size()

    def _title_font(self):
        font = self.font()
        font.setPixelSize(px(14))
        font.setBold(False)
        return font

    def expanded_width(self):
        text_width = QFontMetrics(self._title_font()).horizontalAdvance(self.title_text)
        return max(px(224), px(15) + px(LOGO_SIZES[1]) + px(10) + text_width + px(10))

    def _apply_size(self):
        self.setFixedSize(self.expanded_width() if self._expanded else px(64), px(68))

    def _logo_size(self):
        """展开态用常规档 32，折叠态用紧凑档 24。"""
        return px(LOGO_SIZES[1] if self._expanded else LOGO_SIZES[0])

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        size = self._logo_size()
        left = px(15)
        # 双档 logo 都按控件高度垂直居中，避免 24/32 切换时基线跳动。
        rect = QRectF(left, (self.height() - size) / 2, size, size)
        painter.drawPixmap(rect.toRect(), logo_pixmap(size, compact=not self._expanded))
        self._paint_hover_tint(painter, rect, px(RADIUS['control']))
        if self._expanded and self.width() > px(140):
            from ..materials import map_text_color
            text_left = left + size + px(10)
            text_width = max(px(20), self.width() - text_left - px(10))
            title_color = map_text_color('#f5f5f5')
            painter.setPen(title_color if isinstance(title_color, QColor) else QColor(str(title_color)))
            font = self._title_font()
            painter.setFont(font)
            painter.drawText(QRectF(text_left, rect.top(), text_width, size), Qt.AlignLeft | Qt.AlignVCenter, self.title_text)


class UserAvatar(_RailWidget):
    """Bottom user avatar rendered as a subtle gradient circle."""

    def __init__(self, parent=None):
        super().__init__(64, 56, parent)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        size = px(28)
        rect = QRectF((self.width()-size)/2, (self.height()-size)/2, size, size)
        from ..materials import palette
        th = palette()
        a1 = th['accent_rgb']; a2 = th['accent2_rgb']
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        c1 = QColor(a1[0], a1[1], a1[2]); c2 = QColor(a2[0], a2[1], a2[2])
        if not th['light']:
            c1 = c1.darker(175); c2 = c2.darker(200)
        gradient.setColorAt(0, c1)
        gradient.setColorAt(1, c2)
        painter.setPen(QPen(QColor(255, 255, 255, 38), 1))
        painter.setBrush(gradient)
        painter.drawEllipse(rect)
        self._paint_hover_tint(painter, rect)
        painter.setPen(QColor('#FFFFFF') if not th['light'] else QColor(a1[0], a1[1], a1[2]).darker(180))
        font = self.font(); font.setPixelSize(px(13)); font.setBold(True)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignCenter, 'Y')
