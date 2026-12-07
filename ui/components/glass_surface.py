"""液态玻璃共享组件：半透明磨砂容器 / 悬浮操作条 / 高质感主按钮。

PyQt5 在 Windows 上无法做到真正的 GPU 高斯模糊；这里全部是半透明色叠加 +
QGraphicsDropShadowEffect 的自绘模拟，不是真实的毛玻璃模糊效果。
所有颜色从 ``ui.materials.palette()`` 读取当前主题，禁止硬编码脱离主题系统。

R10（DESIGN_EXTRACT.md）：
- ``glass=False`` → 所有玻璃面切到不透明兜底：填充 alpha=255，保留圆角 /
  1px 高光描边 / 柔和阴影，移除全部透明与模糊。开关由 ``appearance.blur``
  经 ``materials.set_glass_enabled()`` 驱动。
- ``reduced_motion()`` → 所有位移动画/属性动画 0ms 直接落到目标值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt, QEasingCurve, QPropertyAnimation, pyqtProperty, QPointF
from PyQt5.QtGui import QColor, QLinearGradient, QRadialGradient, QPainter, QPainterPath
from PyQt5.QtWidgets import QFrame, QGraphicsDropShadowEffect, QPushButton, QWidget

from .. import materials
from ..motion import reduced_motion
from ..tokens import MOTION, px


def _rgba(rgb_tuple, alpha_override=None):
    r, g, b = rgb_tuple[0], rgb_tuple[1], rgb_tuple[2]
    a = rgb_tuple[3] if (alpha_override is None and len(rgb_tuple) > 3) else (alpha_override or 255)
    return QColor(r, g, b, a)


def _tween(obj, animation, prop, value):
    """reduced_motion 下直接落到目标值（0ms）；否则走原有 QPropertyAnimation。"""
    animation.stop()
    if reduced_motion():
        setattr(obj, prop, value)
        return
    animation.setStartValue(getattr(obj, prop))
    animation.setEndValue(value)
    animation.start()


class GlassSurface(QFrame):
    """半透明磨砂玻璃容器：深色 rgba(17,26,49,0.72)，浅色 rgba(255,255,255,0.85)。

    顶部/左侧细高光线 + 柔和环境投影，hover 提亮、press 下沉
    （150-200ms，复用 ``QPropertyAnimation``，与 ``ui/motion.py`` 的节奏一致）。
    """

    def __init__(self, parent=None, radius=16, elevated=True, refraction=True):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._radius = px(radius)
        # W4/R02：内容卡片用 surface.card（16 圆角 + 1px 高光 + 无玻璃折射）；
        # 只有真正的浮动控件/导航玻璃才开启 refraction（HIG liquid-glass）。
        self._refraction = refraction
        self._hover_amount = 0.0
        self._press_amount = 0.0
        self._hovered = False
        self.setMouseTracking(True)
        self._anim = QPropertyAnimation(self, b'hoverAmount', self)
        self._anim.setDuration(MOTION['base'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b'pressAmount', self)
        self._press_anim.setDuration(150)
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)
        if elevated:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(px(28))
            shadow.setOffset(0, px(8))
            shadow.setColor(QColor(0, 0, 0, 90))
            self.setGraphicsEffect(shadow)

    @pyqtProperty(float)
    def hoverAmount(self):
        return self._hover_amount

    @hoverAmount.setter
    def hoverAmount(self, value):
        self._hover_amount = value
        self.update()

    @pyqtProperty(float)
    def pressAmount(self):
        return self._press_amount

    @pressAmount.setter
    def pressAmount(self, value):
        self._press_amount = value
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        _tween(self, self._anim, 'hoverAmount', 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        _tween(self, self._anim, 'hoverAmount', 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        _tween(self, self._press_anim, 'pressAmount', 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        _tween(self, self._press_anim, 'pressAmount', 0.0)
        super().mouseReleaseEvent(event)

    def _base_fill(self):
        """玻璃态取主题 surface 半透明；glass=False 走不透明兜底（alpha=255）。"""
        th = materials.palette()
        light = materials.is_light()
        rgb = tuple(th.get('surface', (17, 26, 49, 224))[:3])
        if not materials.glass_enabled():
            # R10 不透明兜底：颜色仍取当前主题 surface 的 RGB，仅把 alpha 提到 255。
            return QColor(rgb[0], rgb[1], rgb[2], 255)
        return QColor(255, 255, 255, 217) if light else QColor(17, 26, 49, 184)

    def _aura_refraction(self, painter, rect, path):
        """按玻璃矩形相对光斑坐标做采样偏移折射（R15）。

        光斑锚点是相对矩形的归一化坐标，每次 paintEvent 用当前 rect 实时重算，
        几何变化立即联动；采样偏移沿「锚点 → 矩形中心」方向微调光斑中心，
        模拟玻璃边缘把外部光斑折射进来的位移。禁用静态贴图。
        glass=False 时不叠加（R10 兜底 alpha=255）。
        """
        if not materials.glass_enabled():
            return
        points = materials.aura_points()
        if not points:
            return
        rw, rh = rect.width(), rect.height()
        if rw <= 0 or rh <= 0:
            return
        cx, cy = rect.x() + rw / 2.0, rect.y() + rh / 2.0
        span = max(1.0, float(max(rw, rh)))
        for nx, ny, rgb, alpha in points:
            ax = rect.x() + nx * rw
            ay = rect.y() + ny * rh
            # 采样偏移：把光斑朝矩形中心方向推入一小段（折射位移）。
            sx = ax + (cx - ax) * 0.30
            sy = ay + (cy - ay) * 0.30
            gradient = QRadialGradient(QPointF(sx, sy), span * 0.9)
            gradient.setColorAt(0, QColor(rgb[0], rgb[1], rgb[2], alpha))
            gradient.setColorAt(1, QColor(rgb[0], rgb[1], rgb[2], 0))
            painter.fillPath(path, gradient)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(float(rect.x()), float(rect.y()), float(rect.width()), float(rect.height()),
                             self._radius, self._radius)
        painter.save()
        painter.setClipPath(path)
        fill = self._base_fill()
        if materials.glass_enabled():
            # 仅玻璃态允许 hover/press 改变 alpha；不透明兜底恒定 alpha=255。
            hover_boost = round(18 * self._hover_amount) - round(10 * self._press_amount)
            fill.setAlpha(max(0, min(255, fill.alpha() + hover_boost)))
        painter.fillPath(path, fill)
        # R15：双光斑折射层，随矩形几何实时重算；glass=False 下不叠加，
        # 保证不透明兜底的填充 alpha 恒为 255。内容卡片（refraction=False）不画折射。
        if self._refraction:
            self._aura_refraction(painter, rect, path)
        th = materials.palette()
        border_rgb = th.get('border', (255, 255, 255, 40))
        painter.setPen(Qt.NoPen)
        # 顶部 / 左侧细高光线，模拟玻璃折光边缘（不透明兜底仍保留描边）。
        highlight = QColor(255, 255, 255, int(th.get('highlight', 30)))
        gradient = QLinearGradient(rect.topLeft(), rect.topRight())
        gradient.setColorAt(0, highlight)
        gradient.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillRect(rect.x(), rect.y(), rect.width(), 2, gradient)
        side_gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        side_gradient.setColorAt(0, highlight)
        side_gradient.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillRect(rect.x(), rect.y(), 2, rect.height(), side_gradient)
        painter.restore()
        painter.setPen(QColor(*border_rgb[:3], border_rgb[3] if len(border_rgb) > 3 else 60))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)


class GlassActionBar(GlassSurface):
    """工作台底部悬浮玻璃岛操作条：圆角 16-20px，承载参数条与操作行。"""

    def __init__(self, parent=None, radius=18):
        super().__init__(parent, radius=radius, elevated=True)
        self.setObjectName('glassActionBar')


class GlassPrimaryButton(QPushButton):
    """高质感主按钮：渐变背景，hover 变亮、press 下沉。"""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(px(36))
        self._hover = 0.0
        self._press = 0.0
        self._anim = QPropertyAnimation(self, b'hoverLevel', self)
        self._anim.setDuration(MOTION['fast'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b'pressLevel', self)
        self._press_anim.setDuration(130)
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._refresh_style()

    @pyqtProperty(float)
    def hoverLevel(self):
        return self._hover

    @hoverLevel.setter
    def hoverLevel(self, value):
        self._hover = value
        self._refresh_style()

    @pyqtProperty(float)
    def pressLevel(self):
        return self._press

    @pressLevel.setter
    def pressLevel(self, value):
        self._press = value
        self._refresh_style()

    def _refresh_style(self):
        th = materials.palette()
        accent, accent2 = th['accent'], th['accent2']
        lift = round(14 * self._hover) - round(10 * self._press)
        radius = px(10)
        self.setStyleSheet(
            "QPushButton{border:none;border-radius:%dpx;padding:0 %dpx;"
            "color:#FFFFFF;font-weight:600;"
            "background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 %s,stop:1 %s);}"
            % (radius, px(18), _lighten(accent, lift), _lighten(accent2, lift))
        )

    def enterEvent(self, event):
        _tween(self, self._anim, 'hoverLevel', 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        _tween(self, self._anim, 'hoverLevel', 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        _tween(self, self._press_anim, 'pressLevel', 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        _tween(self, self._press_anim, 'pressLevel', 0.0)
        super().mouseReleaseEvent(event)


class SlidingIndicator(QFrame):
    """侧栏选中胶囊滑块：跟随当前选中导航项做 220-260ms 平滑位移动画。

    不接收鼠标事件，只做纯视觉覆盖层；颜色取当前主题 accent。
    reduced_motion 下位移动画 0ms 直接到位。
    """

    def __init__(self, parent=None, duration=240):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._base_duration = max(220, min(260, duration))
        self._anim = QPropertyAnimation(self, b'geometry', self)
        self._anim.setDuration(self._base_duration)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.hide()

    def move_to(self, rect, animate=True):
        """把指示条移动到 ``rect``（父坐标系）。快速连续点击时先 stop() 旧动画。"""
        self._anim.stop()
        instant = not animate or reduced_motion() or not self.isVisible() or self.geometry().isNull() or self.geometry().width() == 0
        self._anim.setDuration(0 if reduced_motion() else self._base_duration)
        if instant:
            self.setGeometry(rect)
            self.show()
            self.raise_()
            return
        self._anim.setStartValue(self.geometry())
        self._anim.setEndValue(rect)
        self._anim.start()
        self.show()
        self.raise_()

    def paintEvent(self, event):
        if self.width() <= 0 or self.height() <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        th = materials.palette()
        ar, ag, ab = th['accent_rgb']
        alpha = 46 if th.get('light') else 60
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(ar, ag, ab, alpha))
        radius = self.height() / 2.0
        painter.drawRoundedRect(self.rect(), radius, radius)


def _lighten(hex_color, amount):
    color = QColor(hex_color)
    if amount == 0:
        return color.name()
    h, s, l, a = color.getHsl()
    l = max(0, min(255, l + amount * 4))
    color.setHsl(h, s, l, a)
    return color.name()
