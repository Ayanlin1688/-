"""液态玻璃共享基础组件：GlassSurface / GlassActionBar / GlassPrimaryButton / SlidingIndicator。

说明（如实告知，不夸大）：PyQt5 在 Windows 上无法做到真正的 GPU 高斯模糊
（无 QGraphicsBlurEffect 实时合成能力，逐帧模糊帧缓冲开销过大）。本模块采用
“半透明色层 + 微高光描边 + QGraphicsDropShadowEffect 软阴影”的自绘方式模拟
玻璃质感，不是真实的毛玻璃模糊。

颜色统一从 ui.materials / ui.theme 读取当前主题，不在此处新增与主题系统割裂
的硬编码色值枚举；双主题切换时通过 materials.register_theme_callback 注册
重绘回调，保持与现有页面一致的主题响应方式。
"""
from __future__ import annotations

from PyQt5.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt
from PyQt5.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QFrame, QGraphicsDropShadowEffect, QVBoxLayout

from qfluentwidgets import PrimaryPushButton

from .. import materials
from ..tokens import px

__all__ = ['GlassSurface', 'GlassActionBar', 'GlassPrimaryButton', 'SlidingIndicator']


class GlassSurface(QFrame):
    """半透明磨砂容器：双主题自适应背景 + 微高光边框 + 柔和环境阴影。

    深色主题背景 rgba(17, 26, 49, 0.72)，浅色主题背景 rgba(255, 255, 255, 0.85)；
    圆角 16px；0.5px 微高光边框（深色 rgba(255,255,255,0.08)，浅色 rgba(255,255,255,0.6)）。
    """

    RADIUS = 16
    DARK_BG = (17, 26, 49, round(0.72 * 255))
    LIGHT_BG = (255, 255, 255, round(0.85 * 255))
    DARK_BORDER = (255, 255, 255, round(0.08 * 255))
    LIGHT_BORDER = (255, 255, 255, round(0.6 * 255))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(px(28))
        self._shadow.setOffset(0, px(6))
        self._apply_shadow_color()
        self.setGraphicsEffect(self._shadow)
        materials.register_theme_callback(self._on_theme_changed)

    def _apply_shadow_color(self):
        if materials.is_light():
            self._shadow.setColor(QColor(20, 24, 38, 60))
        else:
            self._shadow.setColor(QColor(0, 0, 0, 110))

    def _on_theme_changed(self):
        self._apply_shadow_color()
        self.update()

    def _radius(self):
        return px(self.RADIUS)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(0, 0, -1, -1)
        radius = self._radius()
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        light = materials.is_light()
        bg = self.LIGHT_BG if light else self.DARK_BG
        border = self.LIGHT_BORDER if light else self.DARK_BORDER

        painter.fillPath(path, QColor(*bg))

        painter.setPen(QPen(QColor(*border), 0.5))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(
            rect.adjusted(0, 0, -0 if radius else 0, -0), radius, radius)

        # 顶部细高光：给半透明面一条被照亮的上边缘。
        highlight = QLinearGradient(rect.topLeft(), rect.topRight())
        highlight.setColorAt(0, QColor(255, 255, 255, 0))
        highlight.setColorAt(0.5, QColor(255, 255, 255, 46 if light else 30))
        highlight.setColorAt(1, QColor(255, 255, 255, 0))
        painter.setPen(QPen(highlight, 1))
        painter.drawLine(rect.topLeft().x() + radius, rect.top() + 1,
                          rect.topRight().x() - radius, rect.top() + 1)
        painter.end()
        super().paintEvent(event)


class GlassActionBar(GlassSurface):
    """悬浮玻璃岛操作条：圆角 18px 胶囊，带内衬高光，用于页面底部操作栏。"""

    RADIUS = 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self._inner = QFrame(self)
        self._inner.setAttribute(Qt.WA_TranslucentBackground, True)
        self._inner.setStyleSheet('background: transparent;')
        self._inner.lower()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(16), px(10), px(16), px(10))
        self._content_layout = layout

    def contentLayout(self):
        """供调用方往操作条里塞按钮/控件的容器布局。"""
        return self._content_layout

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        inset = max(1, round(px(1)))
        self._inner.setGeometry(self.rect().adjusted(inset, inset, -inset, -inset))

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        # 内衬高光：在圆角内侧再描一圈更亮的细边，模拟胶囊内壁反光。
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        inset = 1
        rect = self.rect().adjusted(inset, inset, -inset - 1, -inset - 1)
        radius = max(0, self._radius() - inset)
        light = materials.is_light()
        alpha = 70 if light else 36
        painter.setPen(QPen(QColor(255, 255, 255, alpha), 0.8))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class GlassPrimaryButton(PrimaryPushButton):
    """带微光感的高质感主按钮：渐变主色背景 + hover/press 光效。

    继承 qfluentwidgets.PrimaryPushButton，不脱离既有按钮体系；主题色从
    materials 读取，双主题切换时随 register_theme_callback 回调刷新。
    """

    def __init__(self, text='', parent=None, icon=None):
        # 注意：qfluentwidgets 的 PrimaryPushButton.__init__ 用单分派 overload
        # 装饰器区分 (parent)/(icon,text,parent)/(text,parent) 等签名；从子类
        # 调用 super().__init__(text, parent) 会在该分派缓存里递归回自身的
        # __init__，导致 RecursionError。改为只传 parent 调基类再手动设文字/
        # 图标，绕开这条递归路径。
        super().__init__(parent)
        if icon is not None:
            self.setIcon(icon)
        if text:
            self.setText(text)
        self._hover = False
        self._pressed_glow = False
        self.setCursor(Qt.PointingHandCursor)
        materials.register_theme_callback(self._on_theme_changed)
        self._refresh_style()

    def _on_theme_changed(self):
        self._refresh_style()

    def _refresh_style(self):
        th = materials.palette()
        accent = QColor(th['accent'])
        accent2 = QColor(th.get('accent2', th['accent']))
        hover_top = accent.lighter(112).name()
        hover_bottom = accent2.lighter(112).name()
        press_top = accent.darker(108).name()
        press_bottom = accent2.darker(108).name()
        radius = px(8)
        self.setStyleSheet(
            'GlassPrimaryButton {{'
            ' border-radius: {radius}px; border: none; color: white;'
            ' background: qlineargradient(x1:0, y1:0, x2:1, y2:0,'
            ' stop:0 {top}, stop:1 {bottom}); }}'
            'GlassPrimaryButton:hover {{'
            ' background: qlineargradient(x1:0, y1:0, x2:1, y2:0,'
            ' stop:0 {hover_top}, stop:1 {hover_bottom}); }}'
            'GlassPrimaryButton:pressed {{'
            ' background: qlineargradient(x1:0, y1:0, x2:1, y2:0,'
            ' stop:0 {press_top}, stop:1 {press_bottom}); }}'
            .format(radius=radius, top=accent.name(), bottom=accent2.name(),
                    hover_top=hover_top, hover_bottom=hover_bottom,
                    press_top=press_top, press_bottom=press_bottom))

    def enterEvent(self, event):  # noqa: N802
        self._hover = True
        if self.graphicsEffect() is None:
            glow = QGraphicsDropShadowEffect(self)
            glow.setBlurRadius(px(18))
            glow.setOffset(0, px(2))
            glow.setColor(QColor(*materials.THEME.get('accent_rgb', (91, 141, 239)), 130))
            self.setGraphicsEffect(glow)
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802
        self._hover = False
        self.setGraphicsEffect(None)
        super().leaveEvent(event)


class SlidingIndicator(QFrame):
    """跟随选中菜单项连续滑动的胶囊指示器。

    使用 QPropertyAnimation 对几何（geometry）做 220-260ms 的 OutCubic 缓动动画。
    每次 move_to() 调用都先停止上一个正在跑的动画再启动新的，因此可以安全地
    被快速连续点击打断/重定向，不会残留旧动画或叠加跳变。
    """

    DURATION_MS = 240

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._anim = QPropertyAnimation(self, b'geometry', self)
        self._anim.setDuration(self.DURATION_MS)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        materials.register_theme_callback(lambda: self.update())
        self.hide()

    def move_to(self, rect: QRect, animate: bool = True) -> None:
        """把指示器移动/动画到给定几何位置。rect 坐标系须与父控件一致。"""
        if not rect.isValid() or rect.width() <= 0 or rect.height() <= 0:
            return
        was_hidden = self.isHidden()
        self._anim.stop()
        if not animate or was_hidden or self.geometry().isEmpty():
            self.setGeometry(rect)
            if was_hidden:
                self.show()
            self.raise_()
            return
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(rect)
        self._anim.start()
        self.show()
        self.raise_()

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        accent = QColor(materials.palette()['accent'])
        rect = self.rect()
        radius = max(1, rect.width() / 2)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(path, accent)
        painter.end()
