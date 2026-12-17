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

from PyQt5.QtCore import Qt, QAbstractAnimation, QEasingCurve, QPropertyAnimation, pyqtProperty, QPointF, QRectF
from PyQt5.QtGui import QColor, QLinearGradient, QRadialGradient, QPainter, QPainterPath, QPen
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


def _release_press(obj, press_anim, rebound_anim, prop):
    """释放按压：属性回 0，另起一条克制的 overshoot 回弹（reduced 时 0ms）。"""
    _tween(obj, press_anim, prop, 0.0)
    rebound_anim.stop()
    if reduced_motion():
        obj.pressRebound = 0.0
        return
    rebound_anim.setStartValue(0.0)
    rebound_anim.setKeyValueAt(0.45, 1.0)
    rebound_anim.setEndValue(0.0)
    rebound_anim.start()


class GlassSurface(QFrame):
    """半透明磨砂玻璃容器：深色 rgba(17,26,49,0.72)，浅色 rgba(255,255,255,0.85)。

    顶部/左侧细高光线 + 柔和环境投影，hover 提亮、press 下沉
    （150-200ms，复用 ``QPropertyAnimation``，与 ``ui/motion.py`` 的节奏一致）。
    """

    def __init__(self, parent=None, radius=16, elevated=True, refraction=True, floating=False):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self._radius = px(radius)
        # surface.floating（R12/EP12-03）：独立悬浮岛单独走材质分支，
        # 不改变既有 GlassSurface / 卡片 / 普通 GlassActionBar 的绘制契约。
        self._floating = bool(floating)
        # W4/R02：内容卡片用 surface.card（16 圆角 + 1px 高光 + 无玻璃折射）；
        # 只有真正的浮动控件/导航玻璃才开启 refraction（HIG liquid-glass）。
        self._refraction = refraction
        self._hover_amount = 0.0
        self._press_amount = 0.0
        self._hovered = False
        self.setMouseTracking(True)
        from ..shell.tokens import SHELL_MOTION  # 局部导入避免包初始化环
        self._anim = QPropertyAnimation(self, b'hoverAmount', self)
        self._anim.setDuration(SHELL_MOTION['hover'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b'pressAmount', self)
        self._press_anim.setDuration(SHELL_MOTION['press'])
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._rebound = 0.0
        self._rebound_anim = QPropertyAnimation(self, b'pressRebound', self)
        self._rebound_anim.setDuration(SHELL_MOTION['press'] * 2)
        self._rebound_anim.setEasingCurve(QEasingCurve.OutQuad)
        self._rebound_anim.setKeyValueAt(0.0, 0.0)
        self._rebound_anim.setKeyValueAt(0.45, 1.0)
        self._rebound_anim.setKeyValueAt(1.0, 0.0)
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
        self._sync_shadow()
        self.update()

    @pyqtProperty(float)
    def pressRebound(self):
        """释放回弹强度（0→克制峰值→0），与 pressAmount 共同驱动材质。"""
        return self._rebound

    @pressRebound.setter
    def pressRebound(self, value):
        self._rebound = max(0.0, min(1.0, float(value)))
        self._sync_shadow()
        self.update()

    def _press_strength(self):
        """按压 + 回弹叠加后的材质强度，限定在 0..1，避免 overshoot 越界。"""
        return max(0.0, min(1.0, self._press_amount + 0.18 * self._rebound))

    def _sync_shadow(self):
        """按压时阴影收紧、回弹时逐步恢复，不新建阴影对象。"""
        effect = self.graphicsEffect()
        if not isinstance(effect, QGraphicsDropShadowEffect):
            return
        strength = self._press_strength()
        effect.setOffset(0, px(8) - round(px(4) * strength))
        effect.setBlurRadius(px(28) - round(px(8) * strength))

    def set_dragging(self, dragging):
        """拖动状态与 pressAmount 同源；岛当前不原生拖动时供外壳显式同步。"""
        if dragging:
            self._rebound_anim.stop()
            self.pressRebound = 0.0
            _tween(self, self._press_anim, 'pressAmount', 1.0)
        else:
            _release_press(self, self._press_anim, self._rebound_anim, 'pressAmount')

    def enterEvent(self, event):
        self._hovered = True
        _tween(self, self._anim, 'hoverAmount', 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        _tween(self, self._anim, 'hoverAmount', 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._rebound_anim.stop()
        self.pressRebound = 0.0
        _tween(self, self._press_anim, 'pressAmount', 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        _release_press(self, self._press_anim, self._rebound_anim, 'pressAmount')
        super().mouseReleaseEvent(event)

    def _base_fill(self):
        """玻璃态取主题 surface 半透明；glass=False 走不透明兜底（alpha=255）。"""
        if self._floating:
            return materials.floating_fill()
        light = materials.is_light()
        if not materials.glass_enabled():
            # R10 不透明兜底：alpha 提到 255，但 RGB 必须取「实底」而不是 tint。
            # 5 套玻璃皮肤的 surface 是白色 @8–13%，直接用会让整片内容区发白。
            rgb = materials.opaque_surface_rgb()
            return QColor(rgb[0], rgb[1], rgb[2], 255)
        return QColor(255, 255, 255, 217) if light else QColor(17, 26, 49, 184)

    def _effective_fill(self):
        """paintEvent 真正使用的填充；glass=False 时 alpha 恒为 255。"""
        fill = self._base_fill()
        if materials.glass_enabled():
            # 仅玻璃态允许 hover/press 改变 alpha；不透明兜底恒定 alpha=255。
            hover_boost = round(18 * self._hover_amount) - round(10 * self._press_strength())
            fill.setAlpha(max(0, min(255, fill.alpha() + hover_boost)))
        return fill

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
        if self._floating:
            # surface.floating：32px 模糊近似画在裁剪区外，glass=False 自动跳过。
            materials.paint_floating_blur(painter, QRectF(rect), path)
        painter.save()
        painter.setClipPath(path)
        painter.fillPath(path, self._effective_fill())
        # R15：双光斑折射层，随矩形几何实时重算；glass=False 下不叠加，
        # 保证不透明兜底的填充 alpha 恒为 255。内容卡片（refraction=False）不画折射。
        if self._refraction:
            self._aura_refraction(painter, rect, path)
        # EP11③：上缘 24px 内侧反光 + 底缘 1px 厚度线索，强度随 pressLevel 同步；
        # 叠加层不改变 _effective_fill()，glass=False 填充 alpha 仍恒 255。
        if self._floating:
            strength = self._press_strength()
            materials.paint_floating_inner_reflect(painter, QRectF(rect), path, strength)
            materials.paint_floating_thickness(painter, QRectF(rect), strength)
        th = materials.palette()
        border_rgb = th.get('border', (255, 255, 255, 40))
        painter.setPen(Qt.NoPen)
        # 顶部 / 左侧细高光线，复用同一材质契约；悬浮岛按 token 收窄为 1px。
        highlight = QColor(255, 255, 255, int(th.get('highlight', 30)))
        gradient = QLinearGradient(rect.topLeft(), rect.topRight())
        gradient.setColorAt(0, highlight)
        gradient.setColorAt(1, QColor(255, 255, 255, 0))
        top_line = px(materials.SURFACE_FLOATING['highlight']) if self._floating else 2
        painter.fillRect(rect.x(), rect.y(), rect.width(), top_line, gradient)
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
        # 半径落在 shell 的 floating token（20）时自动启用 surface.floating，
        # 既有 GlassActionBar(radius=18) 调用方（如爆款复刻页）零改动。
        from ..shell.tokens import SHELL_RADIUS  # 局部导入避免包初始化环
        floating = radius == SHELL_RADIUS['floating']
        super().__init__(parent, radius=radius, elevated=True, floating=floating)
        self.setObjectName('glassActionBar')


class GlassPrimaryButton(QPushButton):
    """高质感主按钮：渐变背景，hover 变亮、press 下沉。"""

    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(px(36))
        self._hover = 0.0
        self._press = 0.0
        self._rebound = 0.0
        from ..shell.tokens import SHELL_MOTION  # 局部导入避免包初始化环
        self._anim = QPropertyAnimation(self, b'hoverLevel', self)
        self._anim.setDuration(MOTION['fast'])
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b'pressLevel', self)
        self._press_anim.setDuration(SHELL_MOTION['press'])
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._rebound_anim = QPropertyAnimation(self, b'pressRebound', self)
        self._rebound_anim.setDuration(SHELL_MOTION['press'] * 2)
        self._rebound_anim.setEasingCurve(QEasingCurve.OutQuad)
        self._rebound_anim.setKeyValueAt(0.0, 0.0)
        self._rebound_anim.setKeyValueAt(0.45, 1.0)
        self._rebound_anim.setKeyValueAt(1.0, 0.0)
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

    @pyqtProperty(float)
    def pressRebound(self):
        """释放后的轻微 overshoot，与 pressLevel 一起驱动按钮材质。"""
        return self._rebound

    @pressRebound.setter
    def pressRebound(self, value):
        self._rebound = max(0.0, min(1.0, float(value)))
        self._refresh_style()

    def _press_strength(self):
        return max(0.0, min(1.0, self._press + 0.18 * self._rebound))

    def set_dragging(self, dragging):
        """拖动状态复用 pressLevel 通道，材质反馈与按压一致。"""
        if dragging:
            self._rebound_anim.stop()
            self.pressRebound = 0.0
            _tween(self, self._press_anim, 'pressLevel', 1.0)
        else:
            _release_press(self, self._press_anim, self._rebound_anim, 'pressLevel')

    def _refresh_style(self):
        th = materials.palette()
        accent, accent2 = th['accent'], th['accent2']
        foreground = materials.preferred_text_color(accent, accent2)
        # 先把悬浮位移夹到文字仍可读的范围内，再以夹取后的实际位移为基准
        # 叠加按压位移：若先合成再夹取，浅色默认主题下 hover 与 hover+press
        # 会被夹到同一个上限，按下完全没有视觉反馈。
        hover_lift = _clamp_lift(accent, accent2, round(14 * self._hover), foreground)
        press_lift = round(10 * self._press_strength())
        lift = hover_lift - press_lift
        radius = px(10)
        # 文字色锁定基准态那一档，全程不变；最终位移仍做对比度夹取（≥4.5:1）。
        start, end, text_color = _safe_state_colors(
            accent, accent2, lift, foreground=foreground)
        self.setStyleSheet(
            "QPushButton{border:none;border-radius:%dpx;padding:0 %dpx;"
            "color:%s;font-weight:600;"
            "background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 %s,stop:1 %s);}"
            % (radius, px(18), text_color, start, end)
        )

    def enterEvent(self, event):
        _tween(self, self._anim, 'hoverLevel', 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        _tween(self, self._anim, 'hoverLevel', 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._rebound_anim.stop()
        self.pressRebound = 0.0
        _tween(self, self._press_anim, 'pressLevel', 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        _release_press(self, self._press_anim, self._rebound_anim, 'pressLevel')
        super().mouseReleaseEvent(event)


class ShellFloatingMainButton(GlassPrimaryButton):
    """悬浮岛中央主操作：加号连续旋转 45° 变成关闭符号（可中断）。"""

    def __init__(self, parent=None):
        super().__init__('', parent)
        self.setObjectName('shellFloatingMain')
        self.setAccessibleName('快捷操作')
        self.setToolTip('快捷操作')
        self.setFixedSize(px(40), px(40))
        self._rotation = 0.0
        self._rotation_anim = QPropertyAnimation(self, b'quickRotation', self)
        self._rotation_anim.setDuration(MOTION['fast'])
        self._rotation_anim.setEasingCurve(QEasingCurve.OutCubic)

    @pyqtProperty(float)
    def quickRotation(self):
        return self._rotation

    @quickRotation.setter
    def quickRotation(self, value):
        self._rotation = float(value)
        self.update()

    @property
    def expanded(self):
        return self._rotation > 22.0

    def set_expanded(self, expanded: bool, animate: bool = True):
        target = 45.0 if expanded else 0.0
        self._rotation_anim.stop()
        if reduced_motion() or not animate:
            self.quickRotation = target
            return
        self._rotation_anim.setStartValue(self._rotation)
        self._rotation_anim.setEndValue(target)
        self._rotation_anim.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(self.width() / 2.0, self.height() / 2.0)
        painter.rotate(self._rotation)
        painter.setPen(QPen(materials.ink(230), max(1, px(2))))
        arm = px(8)
        painter.drawLine(-arm, 0, arm, 0)
        painter.drawLine(0, -arm, 0, arm)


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

    def stop(self):
        """停止位移动画并落到终点：隐藏/关闭/销毁前调用，避免悬停在半途。"""
        try:
            if self._anim.state() != QAbstractAnimation.Stopped:
                end = self._anim.endValue()
                self._anim.stop()
                if end is not None:
                    self.setGeometry(end)
            else:
                self._anim.stop()
        except RuntimeError:
            pass

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)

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


def _clamp_lift(accent, accent2, lift, foreground, target=4.5):
    """把渐变明度位移夹到 foreground 对两端底色都 ≥target 的范围（朝 0 收缩）。"""
    fg = materials._parse_accent(foreground)
    # 归一成整数，避免非整数 lift（如 2.5）让 current -= step 永远到不了 0。
    current = int(round(lift))
    step = 1 if current > 0 else -1
    while current != 0:
        start, end = _lighten(accent, current), _lighten(accent2, current)
        contrast = min(materials.contrast_ratio(fg, materials._parse_accent(start)),
                       materials.contrast_ratio(fg, materials._parse_accent(end)))
        if contrast >= target:
            break
        current -= step
    return current


def _safe_state_colors(accent, accent2, lift, target=4.5, foreground=None):
    """主按钮 hover/press 状态的实际底色与文字色；对比不足时把 lift 向 0 收缩。

    文字色锁定在基准态那一档（``#FFFFFF`` / ``#0F172A`` 中对 accent 渐变更优的
    一个），不随 lift 逐帧重选：两种前景之间的中灰过渡色在 accent 底色上不可能
    达到 4.5:1，动画中切换会造成字色（以及被收缩的 lift）肉眼突变。锁定后只把
    位移向 0 收缩，所有状态都保持 ≥4.5:1 且字色全程一致。
    """
    text_color = foreground or materials.preferred_text_color(accent, accent2)
    value = _clamp_lift(accent, accent2, lift, text_color, target)
    return _lighten(accent, value), _lighten(accent2, value), text_color
