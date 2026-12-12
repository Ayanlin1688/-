"""Bounded visual animation; task execution and configuration never enter here."""
import math
import time
import weakref
from types import MethodType

from PyQt5 import sip
from PyQt5.QtCore import Qt, QObject, QEvent, QRect, QRectF, QPoint, QTimer, QPropertyAnimation, QEasingCurve, pyqtProperty
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QLinearGradient, QPixmap
from PyQt5.QtWidgets import QWidget, QApplication, QGraphicsOpacityEffect
from qfluentwidgets import BodyLabel

from . import materials
from .materials import SurfaceShadow, background_brush, paint_background
from .tokens import MOTION

# 非 M3 按钮（普通 PushButton / ToolButton）沿用改造前的手感：下沉 1px。
# 这个 1px **不是**动效 token——``m3_sink`` 只服务主按钮蓄力，两者不要混用。
LEGACY_SINK = 1

# M3 / M5 的「该组无此维度」参数（``ui/shell/tokens.py:107-108``、``:129`` 显式写 0）：
# 单个主按钮不存在交错；按下当帧即下沉；三卡同帧联动也没有交错。
# 这里读出来做一致性校验——数值一旦被改成非 0，说明有人想加交错/命中延迟，
# 组件必须同步落地，否则就成了「写了参数没人用」（tests/test_motion_tokens.py）。
NO_DIMENSION = {'m3': ('m3_stagger', 'm3_hit'), 'm5': ('m5_stagger',)}

# M5 阴影：``m5_shadow=(8,16)`` 是「模糊半径 8→16」的设计值，但既有落点并没有改半径：
# ``materials.shadow_tile()``（ui/materials.py:798）两张缓存贴图的高斯瓣半径**固定**
# 为 (4,12,77)/(1,2,51)，``hover`` 只把 alpha ×1.7（ui/materials.py:805），
# 交叉淡入发生在 ``materials.draw_shadow()``（ui/materials.py:825）。
# 也就是说当前是「同一半径、透明度增强」，不是 8→16 的半径变化；真做半径需要动
# materials.py（不在本次改动范围），先把这个键登记在此，避免它成为无主参数。
M5_SHADOW_TOKEN = 'm5_shadow'

_PRESETS = None     # motion_presets 的懒加载缓存，见 _presets()


def _presets():
    """延迟导入：``motion_presets`` 反向依赖本模块的 ``reduced_motion``，模块级互相
    import 会在 ``motion`` 还没定义完 ``reduced_motion`` 时就成环。

    首次取用后缓存模块对象：``_apply()`` 每帧都要读 token，别在动画热路径上
    反复走 import 机制。
    """
    global _PRESETS
    if _PRESETS is None:
        from . import motion_presets as module
        _PRESETS = module
    return _PRESETS


def _require_no_dimension(group):
    for key in NO_DIMENSION[group]:
        if _presets().token(key):
            raise ValueError('%s 已改为非 0，但组件没有落地该维度' % key)

# 无障碍「减弱动效」：由配置 appearance.reduce_motion 驱动的全局开关。
_reduced_motion = False
_clocks = weakref.WeakSet()


def set_reduced_motion(enabled: bool) -> None:
    """切换减弱动效：停止呼吸点 / 流光等循环动画，过渡即时完成；
    开启 / 关闭后唤醒所有视觉时钟，让可见动画立即进入正确状态。"""
    global _reduced_motion
    _reduced_motion = bool(enabled)
    for clock in list(_clocks):
        try:
            clock.wake()
        except (RuntimeError, ReferenceError):
            _clocks.discard(clock)


def reduced_motion() -> bool:
    app = QApplication.instance()
    return _reduced_motion or bool(app is not None and app.property('interactiveWindowResize'))


def _qt_alive(widget) -> bool:
    if widget is None:
        return False
    try:
        return not sip.isdeleted(widget)
    except (RuntimeError, ReferenceError):
        return False


def _stop_animation(animation):
    if not _qt_alive(animation):
        return
    try:
        animation.stop()
    except RuntimeError:
        return


class HoverWash(QWidget):
    """悬停高光层：按钮画整体提亮，卡片只画 M5 的单向扫描带。

    纯装饰层，必须 ``WA_TransparentForMouseEvents``——它盖在卡片内容（含可点控件）
    之上，一旦吃鼠标事件，卡片的点击就全废了。卡片的悬停提亮由
    ``paint_surface(amount)`` 自绘，所以这里只负责扫描带，避免提亮被叠两次。
    """

    def __init__(self, parent, wash=True):
        super().__init__(parent)
        self.amount = 0
        self.wash = wash
        self.scan = -1.      # <0 表示不在扫描中：扫描是一次性的，不循环
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.show()

    def paintEvent(self, event):
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
        if self.wash and self.amount > 0:
            painter.setPen(Qt.NoPen); painter.setBrush(QColor(255, 255, 255, round(18*self.amount)))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        if self.scan >= 0:
            self._paint_scan(painter)

    def _paint_scan(self, painter):
        """M5 高光：一道亮带自左向右单向扫过（时长 m5_scan，走完即停）。"""
        width = self.width()
        if width <= 0:
            return
        band = max(24., width*.22)
        # scan=0 时亮带整个在卡片左侧外，scan=1 时整个移出右侧，保证「进得来、出得去」。
        center = -band + (width + 2*band)*self.scan
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)
        r, g, b = materials.accent_rgb()
        peak = 30 if materials.LIGHT_MODE else 44
        brush = QLinearGradient(center-band, 0, center+band, 0)
        brush.setColorAt(0., QColor(r, g, b, 0))
        brush.setColorAt(.5, QColor(r, g, b, peak))
        brush.setColorAt(1., QColor(r, g, b, 0))
        painter.save(); painter.setClipPath(path); painter.setPen(Qt.NoPen)
        painter.fillRect(self.rect(), brush); painter.restore()


class WidgetMotion(QObject):
    """Animate from the layout's last geometry, never from last frame's geometry."""
    def __init__(self, widget, card=False, primary=False):
        super().__init__(widget)
        self.widget = widget; self.card = card; self.primary = primary
        self._detached = False
        self._value = 0.; self._press = 0.; self._scan = -1.; self._internal = False
        self._base = QRect(widget.geometry())
        self.hovered = False
        self.animation = QPropertyAnimation(self, b'amount', self)
        self.press_animation = QPropertyAnimation(self, b'press', self)
        for animation in (self.animation, self.press_animation):
            animation.setDuration(MOTION['fast']); animation.setEasingCurve(QEasingCurve.OutCubic)
        # 扫描进度动画：真实时长在 _start_scan() 里按 m5_scan 现取（主题/减弱动效会变）。
        self.scan_animation = QPropertyAnimation(self, b'scan', self)
        self.scan_animation.setDuration(MOTION['fast'])
        self.scan_animation.setEasingCurve(QEasingCurve.Linear)
        self.scan_animation.finished.connect(self._end_scan)
        if primary:
            _require_no_dimension('m3')
        if card:
            _require_no_dimension('m5')
            # M5「见色」延迟：参考组阈值 0.12 → 12ms 后亮带才出现（m5_hit）。
            self._scan_delay = QTimer(self)
            self._scan_delay.setSingleShot(True)
            self._scan_delay.timeout.connect(self._start_scan)
        self.wash = HoverWash(widget, wash=not card)
        if card:
            # 卡片扫描层平时隐藏，只在一次 320ms 扫描期间显示：常驻会让每张卡片
            # 每次重绘多一层合成，而扫描一天也触发不了几次。
            self.wash.hide()
        if not card:
            original_hit = widget.hitButton
            def stable_hit(button, point):
                # Qt retains its normal mouse grab and click emission. Keep the
                # resting hit area alive while the painted button shrinks so a
                # stationary press near an edge still releases as one click.
                return original_hit(point) or self._base.contains(button.mapToParent(point))
            widget.hitButton = MethodType(stable_hit, widget)
        # Nested effects trigger Qt backing-store recursion; cards only have
        # an effect when no parent already supplies a card shadow.
        ancestor = widget.parentWidget()
        while ancestor and ancestor.graphicsEffect() is None:
            ancestor = ancestor.parentWidget()
        self.shadow = SurfaceShadow(widget, primary) if (card or primary) and ancestor is None else None
        if self.shadow:
            widget.setGraphicsEffect(self.shadow)
        widget.installEventFilter(self)
        widget.destroyed.connect(self._on_widget_destroyed)

    def _on_widget_destroyed(self):
        self._detached = True
        _stop_animation(self.animation)
        _stop_animation(self.press_animation)
        _stop_animation(self.scan_animation)
        self._stop_scan_delay()
        self.wash = None
        self.shadow = None

    @pyqtProperty(float)
    def amount(self):
        return self._value

    @amount.setter
    def amount(self, value):
        self._value = value
        if self._detached or not _qt_alive(self.widget):
            return
        if self.shadow:
            try:
                self.shadow.hover = value; self.shadow.update()
            except RuntimeError:
                self.shadow = None  # 宿主已析构：丢弃悬空 effect 引用
        if self.wash:
            if not _qt_alive(self.wash):
                self.wash = None
            else:
                try:
                    self.wash.amount = value; self.wash.update()
                except RuntimeError:
                    self.wash = None
        self._apply()
        if self.card and _qt_alive(self.widget):
            try:
                self.widget.update()
            except RuntimeError:
                pass

    @pyqtProperty(float)
    def press(self):
        return self._press

    @press.setter
    def press(self, value):
        self._press = value
        if not self._detached:
            self._apply()

    @pyqtProperty(float)
    def scan(self):
        return self._scan

    @scan.setter
    def scan(self, value):
        self._scan = value
        if self._detached or not _qt_alive(self.wash):
            return
        try:
            self.wash.scan = value; self.wash.update()
        except RuntimeError:
            self.wash = None

    def _animate(self, animation, value, span=None):
        """``span`` 为本次过渡时长（ms）：每次显式传入，避免上一次的时长残留到下一次。"""
        if self._detached or not _qt_alive(self.widget) or not _qt_alive(animation):
            return
        _stop_animation(animation)
        if span is not None:
            try:
                animation.setDuration(int(span))
            except RuntimeError:
                self._detached = True
                return
        if reduced_motion():
            # 减弱动效：不播过渡，直接落到目标状态。
            if animation is self.animation:
                self.amount = value
            elif animation is self.press_animation:
                self.press = value
            else:
                self.scan = value
            return
        try:
            animation.setStartValue(self.amount if animation is self.animation else self.press)
            animation.setEndValue(value); animation.start()
        except RuntimeError:
            self._detached = True

    def _hover_to(self, value):
        """悬停提亮：卡片读 M5（m5_duration / m5_easing），按钮沿用 MOTION['fast']。"""
        if self.card:
            presets = _presets()
            self.animation.setEasingCurve(presets.easing('m5_easing'))
            self._animate(self.animation, value, presets.duration('m5_duration'))
        else:
            self.animation.setEasingCurve(QEasingCurve.OutCubic)
            self._animate(self.animation, value, MOTION['fast'])

    def _press_to(self, value):
        """按下 / 松手。

        M3 主按钮蓄力：按下 m3_charge(120ms)、松手 m3_release(180ms)——两边**不等长**
        才有「蓄力后回弹」的手感，同长就只是原地缩放。普通按钮与卡片沿用
        MOTION['fast'] 往返，保持改造前的手感不变。
        """
        if self.primary:
            presets = _presets()
            self.press_animation.setEasingCurve(presets.easing('m3_easing'))
            key = 'm3_charge' if value else 'm3_release'
            self._animate(self.press_animation, value, presets.duration(key))
        else:
            self.press_animation.setEasingCurve(QEasingCurve.OutCubic)
            self._animate(self.press_animation, value, MOTION['fast'])

    def _collapse(self):
        """M3 进度态衔接：按钮转 disabled / 忙碌时几何**平滑收束**到基线，不瞬跳。"""
        if self._detached or not _qt_alive(self.widget):
            return
        presets = _presets()
        self.hovered = False
        span = presets.duration('m3_release')
        self.animation.setEasingCurve(presets.easing('m3_easing'))
        self.press_animation.setEasingCurve(presets.easing('m3_easing'))
        self._animate(self.animation, 0., span)
        self._animate(self.press_animation, 0., span)

    def _schedule_scan(self):
        """M5：悬停进入后延迟 m5_hit(12ms) 见色，再起一次单向扫描。"""
        if not self.card or self._detached:
            return
        presets = _presets()
        if not presets.duration('m5_scan'):
            return      # 减弱动效：完全不做扫描（不是「瞬间扫完」）
        if self._scan >= 0 or self._scan_delay.isActive():
            return      # 同一段悬停不重启：扫描是一次性的
        self._scan_delay.start(max(0, int(presets.token('m5_hit'))))

    def _start_scan(self):
        """扫描进度 0 → 1 走完 m5_scan 即停（不循环），结束时由 finished → _end_scan。"""
        if self._detached or not _qt_alive(self.widget) or not _qt_alive(self.wash):
            return
        span = _presets().duration('m5_scan')
        if not span:
            return
        _stop_animation(self.scan_animation)
        self._scan = 0.
        try:
            self.wash.scan = 0.; self.wash.setGeometry(self.widget.rect())
            self.wash.show(); self.wash.raise_(); self.wash.update()
            self.scan_animation.setDuration(span)
            self.scan_animation.setStartValue(0.); self.scan_animation.setEndValue(1.)
            self.scan_animation.start()
        except RuntimeError:
            self.wash = None

    def _end_scan(self):
        self._scan = -1.
        if not _qt_alive(self.wash):
            self.wash = None
            return
        try:
            self.wash.scan = -1.; self.wash.update()
            if self.card:
                self.wash.hide()    # 卡片扫描层只在扫描期间可见
        except RuntimeError:
            self.wash = None

    def _stop_scan_delay(self):
        delay = getattr(self, '_scan_delay', None)
        if delay is None:
            return
        try:
            delay.stop()
        except RuntimeError:
            pass

    def _cancel_scan(self):
        _stop_animation(self.scan_animation)
        self._stop_scan_delay()
        self._end_scan()

    def _apply(self):
        if self._detached or not _qt_alive(self.widget):
            return
        self._internal = True
        try:
            rect = QRect(self._base)
            if self.card:
                # M5：悬停上浮 m5_lift(2px)；按下回落其一半并各边内收同样像素
                # （参考组没有专门按压参数，用抬升量的一半当收缩量，方向才读得对）。
                lift = _presets().token('m5_lift')
                inset = round(lift/2*self.press)
                rect.translate(0, -round(lift*self.amount) + inset)
                rect.adjust(inset, inset, -inset, -inset)
            else:
                # M3：主按钮按下下沉 m3_sink(2px)，普通按钮沿用 1px。
                sink = _presets().token('m3_sink') if self.primary else LEGACY_SINK
                scale = 1 + .02*self.amount - (.02 + .02*self.amount)*self.press
                width, height = round(rect.width()*scale), round(rect.height()*scale)
                rect.setSize(rect.size().__class__(width, height))
                rect.moveCenter(self._base.center()+QPoint(0, round(sink*self.press)))
            self.widget.setGeometry(rect)
            if self.wash:
                if not _qt_alive(self.wash):
                    self.wash = None
                else:
                    self.wash.setGeometry(self.widget.rect()); self.wash.raise_()
        except RuntimeError:
            self.wash = None
            self.shadow = None
        finally:
            self._internal = False

    def reset(self):
        if self._detached:
            return
        _stop_animation(self.animation); _stop_animation(self.press_animation)
        self._cancel_scan()
        self.hovered = False; self._value = 0; self._press = 0
        if self.wash:
            if not _qt_alive(self.wash):
                self.wash = None
            else:
                try:
                    self.wash.amount = 0; self.wash.update()
                except RuntimeError:
                    self.wash = None
        if self.shadow:
            try:
                self.shadow.hover = 0; self.shadow.update()
            except RuntimeError:
                self.shadow = None  # 宿主已析构：丢弃悬空 effect 引用
        self._apply()

    def detach(self):
        """显式解绑：停止动画并移除事件过滤器（重复样式化时替换旧实例）。"""
        self._detached = True
        _stop_animation(self.animation); _stop_animation(self.press_animation)
        _stop_animation(self.scan_animation)
        self._stop_scan_delay()
        try:
            self.widget.removeEventFilter(self)
        except (RuntimeError, TypeError):
            pass

    def eventFilter(self, obj, event):
        if self._detached or not _qt_alive(obj) or not _qt_alive(self.widget):
            return False
        try:
            kind = event.type()
            if kind in (QEvent.Move, QEvent.Resize) and not self._internal:
                self._base = QRect(obj.geometry())
                if self.wash and _qt_alive(self.wash):
                    self.wash.setGeometry(obj.rect())
            elif kind == QEvent.Enter and obj.isEnabled():
                self.hovered = True; self._hover_to(1.)
                if self.card:
                    self._schedule_scan()
            elif kind == QEvent.Leave:
                self.hovered = False; self._hover_to(0.)
                if self.card:
                    self._cancel_scan()
            elif kind == QEvent.MouseButtonPress and obj.isEnabled():
                self._press_to(1.)
            elif kind == QEvent.MouseButtonRelease:
                self._press_to(0.)
            elif kind in (QEvent.Hide, QEvent.EnabledChange):
                # M3：主按钮转 disabled / 忙碌时几何平滑收束（m3_release）而不是瞬跳；
                # 隐藏与重新启用仍是状态边界，直接落基线，避免在不可见时跑动画。
                if kind == QEvent.EnabledChange and not obj.isEnabled() and self.primary:
                    self._collapse()
                else:
                    self.reset()
        except RuntimeError:
            try:
                self.animation.stop(); self.press_animation.stop(); self.scan_animation.stop()
            except RuntimeError:
                pass
        return False


class VisualClock(QObject):
    """One timer shared by visible progress/dots, asleep when nothing can animate."""
    def __init__(self, parent):
        super().__init__(parent)
        self.items = weakref.WeakSet()
        _clocks.add(self)
        self.timer = QTimer(self); self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)
        parent.installEventFilter(self)

    def add(self, item):
        self.items.add(item); self.wake()

    def wake(self):
        try:
            if not self.timer.isActive():
                self.timer.start()
        except RuntimeError:
            pass

    def tick(self):
        active = False
        for item in list(self.items):
            if not _qt_alive(item):
                self.items.discard(item); continue
            try:
                window = item.window()
                visible = item.isVisible() and not window.isMinimized() and not item.visibleRegion().isEmpty()
                moving = visible and item.can_animate()
                item.set_running(moving)
                if moving:
                    item.update(); active = True
            except (RuntimeError, ReferenceError):
                self.items.discard(item)
        if not active:
            self.timer.stop()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Show, QEvent.WindowStateChange, QEvent.Wheel):
            self.wake()
        return False


def clock_for(widget):
    window = widget.window()
    if not hasattr(window, '_visual_clock'):
        window._visual_clock = VisualClock(window)
    return window._visual_clock


class Shimmer(QWidget):
    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar; self._clock = None
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(bar.rect()); bar.installEventFilter(self)
        bar.valueChanged.connect(self.wake)
        self.show()

    def wake(self, *_):
        if self.isVisible():
            self._clock = clock_for(self); self._clock.add(self)

    def can_animate(self):
        return (_qt_alive(self.bar) and not reduced_motion()
                and self.bar.minimum() < self.bar.value() < self.bar.maximum()
                and not self.bar.isError() and not self.bar.isPaused())

    def set_running(self, running):
        self.bar.setProperty('shimmerRunning', running)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
        elif event.type() in (QEvent.Show, QEvent.Paint):
            # Paint is a wakeup only on state changes (e.g. error -> resume).
            if self.can_animate() and not self.bar.property('shimmerRunning'):
                self.wake()
        elif event.type() == QEvent.Hide:
            self.set_running(False)
        return False

    def paintEvent(self, event):
        if not self.can_animate():
            return
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
        span = self.bar.maximum()-self.bar.minimum()
        filled = max(0, (self.bar.val-self.bar.minimum())/max(1, span))*self.width()
        path = QPainterPath(); path.addRoundedRect(QRectF(0, 0, filled, self.height()), 3, 3)
        painter.setClipPath(path)
        band = min(130, self.width()*.25)
        # 3 秒循环的流光从左到右扫过填充段（深色主题）。
        x = (time.monotonic() % 3.0)/3.0*(self.width()+2*band)-band
        brush = QLinearGradient(x-band, 0, x+band, self.height())
        brush.setColorAt(0, QColor(255, 255, 255, 0)); brush.setColorAt(.5, QColor(255, 255, 255, 125)); brush.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillRect(self.rect(), brush)


class StatusDot(BodyLabel):
    def __init__(self, color, active=False, parent=None):
        # Fluent's text overload calls self.__init__(parent); use its QWidget
        # overload directly so a subclass constructor is not recursively called.
        super().__init__(parent)
        self.setText('●')
        self.color = QColor(color); self.active = active
        self.setFixedSize(14, 18)
        self.setTextColor(color, color)

    def setTextColor(self, light=QColor(0,0,0), dark=QColor(255,255,255)):
        self.color = QColor(dark)
        super().setTextColor(light, dark)

    def can_animate(self):
        return self.active and not reduced_motion()

    def set_running(self, running):
        self.setProperty('pulseRunning', running)

    def showEvent(self, event):
        super().showEvent(event)
        clock_for(self).add(self)

    def hideEvent(self, event):
        self.set_running(False); super().hideEvent(event)

    def paintEvent(self, event):
        # Scrolling a list viewport does not send Show to its row widgets.
        # Repaint after scrolling back into view must wake the sleeping clock.
        if self.active and not self.property('pulseRunning') and not self.window().isMinimized() and not self.visibleRegion().isEmpty():
            clock_for(self).add(self)
        painter = QPainter(self); painter.setRenderHint(QPainter.Antialiasing)
        alpha = .75 + .25*math.cos(time.monotonic()*2*math.pi/1.5) if self.active else 1
        painter.setOpacity(alpha); painter.setPen(Qt.NoPen)
        if self.active:
            painter.setBrush(QColor(64, 158, 255, 25)); painter.drawEllipse(QRectF(1, 3, 12, 12))
        painter.setBrush(self.color); painter.drawEllipse(QRectF(4, 6, 6, 6))


class PageTransition(QWidget):
    """切页过渡宿主：正常导航走**单页淡入**；旧双快照交叉淡化只留作显式 opt-in。

    R3 首帧叠影根因：旧 ``set_current_widget`` 同时抓退出页与进入页两张全页快照，
    再按 blend 叠画。两帧内容在同一合成帧共存，1280×800 抓帧能看到文字二重残影；
    快照还会把 ClearType 文字重新栅格化成灰边（用户报的「乱码」）。

    * 正常切页入口 :meth:`fade_in_to`：flush_layout → setCurrentIndex → 只对进入页
      做 opacity 0→1（≤120ms，``SHELL_MOTION['page']``），退出页由 QStackedWidget
      立即隐藏；动画结束立刻摘除 QGraphicsOpacityEffect，不留合成层。
    * 旧 ``set_current_widget`` / ``blend`` / ``old`` / ``new`` 保留给既有测试与
      显式调用方，**不在导航路径上**；它的 animation 也收敛到同一个 ≤120ms token。
    """
    def __init__(self, stack):
        super().__init__(stack)
        self.stack = stack; self.old = QPixmap(); self.new = QPixmap(); self._blend = 1.
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.animation = QPropertyAnimation(self, b'blend', self)
        # 时长与曲线同源：R3 后页面过渡统一取 SHELL_MOTION['page'](≤120ms)，
        # 不再走 m1_duration(240ms)。正常导航不调用本动画（见 fade_in_to）。
        presets = _presets()
        self.animation.setDuration(presets.token('page'))
        self.animation.setEasingCurve(presets.easing('m1_easing'))
        self.animation.finished.connect(self.finish)
        self._fade_anim = None
        self._fade_effect = None
        self._fade_widget = None
        stack.installEventFilter(self); self.hide()
        self._set_current = stack.setCurrentWidget
        # Both Fluent navigation and its back router call this stack method.
        # Decorating it also covers setCurrentIndex without altering routing.
        stack.setCurrentWidget = self.set_current_widget

    def set_current_widget(self, page, popOut=True):
        current = self.stack.currentWidget()
        if current is page or current is None or not self.stack.isVisible() or reduced_motion():
            return self._set_current(page, popOut)
        # Heavy editor pages opt out of full-page snapshots; grabbing both
        # pages synchronously is the main source of navigation stalls.
        if getattr(page, 'instant_transition', False):
            self.finish()
            return self._set_current(page, popOut)
        old = self.grab() if self.isVisible() else current.grab()
        result = self._set_current(page, popOut)
        self.begin(old)
        return result

    # —— R3 正常导航：单页淡入（不做任何双页快照 / 交叉淡变） ——
    def fade_in_to(self, widget, popOut=True):
        """进入页 opacity 0→1，退出页已被 QStackedWidget 立即隐藏。

        调用方必须已按 flush_layout → setCurrentIndex 的顺序切好页；这里只负责最后
        一段淡入。减弱动效 / 重页（``instant_transition``）直接返回，保持硬切。
        """
        self.finish()
        self._clear_page_fade()
        if widget is None or reduced_motion() or getattr(widget, 'instant_transition', False):
            return
        # 再结算一次进入页的布局并重绘，保证淡入第一帧就是新页内容而非旧帧缓存。
        layout = widget.layout()
        if layout is not None:
            layout.activate()
        try:
            widget.update()
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(0.0)
            widget.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b'opacity', self)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            # 唯一时长来源：SHELL_MOTION['page']（R3 收敛为 120ms）。
            anim.setDuration(_presets().token('page'))
            anim.setEasingCurve(_presets().easing('m1_easing'))
            anim.finished.connect(self._on_page_fade_finished)
        except RuntimeError:
            return
        self._fade_anim = anim
        self._fade_effect = effect
        self._fade_widget = widget
        anim.start()

    def _clear_page_fade(self):
        """终止上一段单页淡入并摘除 effect——合成层残留就是叠影/文字发灰的来源。"""
        anim = self._fade_anim
        if anim is not None:
            try:
                anim.stop()
                anim.finished.disconnect()
            except (RuntimeError, TypeError):
                pass
            anim.deleteLater()
        widget = self._fade_widget
        if widget is not None:
            try:
                if widget.graphicsEffect() is self._fade_effect:
                    widget.setGraphicsEffect(None)
            except RuntimeError:
                pass
        effect = self._fade_effect
        if effect is not None:
            try:
                effect.deleteLater()
            except RuntimeError:
                pass
        self._fade_anim = None
        self._fade_effect = None
        self._fade_widget = None

    def _on_page_fade_finished(self):
        if self.sender() is not self._fade_anim:
            return
        self._clear_page_fade()
        if self.stack.isVisible():
            clock_for(self.stack).wake()

    @pyqtProperty(float)
    def blend(self):
        return self._blend

    @blend.setter
    def blend(self, value):
        self._blend = value; self.update()

    def begin(self, old):
        self.animation.stop()
        self.hide()
        self.stack.layout().activate()
        page = self.stack.currentWidget()
        self.setGeometry(QRect(page.mapTo(self.stack, QPoint()), page.size()))
        # Transparent grabs would keep the old text at full opacity and reveal
        # live new-page content below. Flatten both against the window gradient
        # before crossfading, so old and new content really fade out and in.
        self.old = self._opaque_snapshot(old)
        self.new = self._opaque_snapshot(page.grab())
        self.blend = 0.; self.show(); self.raise_()
        self.animation.setStartValue(0.); self.animation.setEndValue(1.); self.animation.start()

    def _opaque_snapshot(self, page):
        snapshot = QPixmap(page.size())
        snapshot.setDevicePixelRatio(page.devicePixelRatioF())
        snapshot.fill(Qt.transparent)
        painter = QPainter(snapshot)
        origin = self.mapTo(self.window(), QPoint())
        painter.save(); painter.translate(-origin)
        paint_background(painter, QRectF(self.window().rect()))
        painter.restore(); painter.drawPixmap(0, 0, page); painter.end()
        return snapshot

    def finish(self):
        self.animation.stop(); self.hide(); self.old = QPixmap(); self.new = QPixmap()
        self._clear_page_fade()
        # The overlay occluded progress/dots, so their shared timer may have
        # gone idle. Reveal is a wakeup even though the page was already shown.
        if self.stack.isVisible():
            clock_for(self.stack).wake()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Hide, QEvent.Resize):
            self.finish()
        return False

    def paintEvent(self, event):
        painter = QPainter(self)
        # old 是切页前抓的快照，尺寸可能小于切换后的 rect（stack 宽度在 show()
        # 后还会分步收敛一到两步，实测 1170→1127）。用 drawPixmap(self.rect(), ...)
        # 会把旧页横向压扁，用户会看到 120ms 的形变；这里按快照原始尺寸绘制，
        # 让未覆盖的右缘直接露出正在淡入的新页。
        painter.drawPixmap(0, 0, self.old)
        painter.setOpacity(self.blend); painter.drawPixmap(self.rect(), self.new)
