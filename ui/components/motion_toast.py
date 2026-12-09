"""M4 通知动效：给 qfluentwidgets 的 ``InfoBar`` 换上项目自己的节奏。

为什么是子类而不是自绘新控件：``InfoBar`` 有 100+ 处调用点、33 处测试按模块 patch
``InfoBar.success`` 这类接缝，整体替换会连锁破测；而它的动画参数全部硬编码在库里
（进场 pos 200ms / 退场 opacity 200ms Linear / 堆叠重排 200ms，见
``qfluentwidgets/components/widgets/info_bar.py:194,357,402``）。

可改性的实测依据（``temp/probe_infobar_radius.py``）：

* ``InfoBar.styleSheet()`` 在运行时能读出完整 qss 文本，``border-radius: 6px`` 明文可改；
* 把它设成透明后，四角像素完全变成背景色 —— 说明背景**完全**由样式表控制，
  圆角可以安全地由我们重写。

于是四项参数各有落点：

===========  =====================================================
位移 24px     自己的 ``pos`` 动画（先停掉库的 dropAni，避免双动画打架）
圆角 12→20    分 5 档重写样式表（每档 1 次，不是逐帧 repaint）
停留 2.5s     构造参数 ``duration``（``m4_dwell``）
退出 ease-in  替换实例上的 ``_InfoBar__fadeOut``（名字改写后按实例挂，不污染全局）
===========  =====================================================

减弱动效：位移取 ``duration('m4_enter')``=0，圆角直接落 20，只留 ``fade()`` 的
≤120ms 淡入 —— 通知必须有「出现」的可感知性，否则用户会漏掉保存成功这类确认。
"""
from __future__ import annotations

import re

from PyQt5.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer, QVariantAnimation
from PyQt5.QtWidgets import QGraphicsOpacityEffect
from qfluentwidgets import InfoBar, InfoBarPosition

from ..motion import reduced_motion
from ..motion_presets import duration, easing, fade, token

# 圆角过渡的档数：5 档在 240ms 内肉眼连续，且只重写 5 次样式表。
_RADIUS_STEPS = 5
_RADIUS_PATTERN = re.compile(r'border-radius:\s*\d+px;')


def _apply_radius(bar, radius):
    """把 InfoBar 自身样式表里的圆角改掉，其余规则（配色、边框、子标签）原样保留。"""
    sheet = bar.styleSheet()
    if not sheet:
        return False
    replaced, count = _RADIUS_PATTERN.subn('border-radius: %dpx;' % radius, sheet, count=1)
    if not count:
        return False
    if replaced != sheet:
        bar.setStyleSheet(replaced)
    return True


def _start_radius_morph(bar):
    """12 → 20 分档过渡。减弱动效时直接落终态。"""
    start, end = token('m4_radius')
    if reduced_motion():
        _apply_radius(bar, end)
        return
    span = end - start
    steps = max(1, _RADIUS_STEPS - 1)
    driver = QVariantAnimation(bar)
    driver.setDuration(duration('m4_enter'))
    driver.setStartValue(0.0)
    driver.setEndValue(1.0)
    applied = {'step': -1}

    def _tick(value):
        step = min(steps, int(round(float(value) * steps)))
        if step == applied['step']:
            return
        applied['step'] = step
        _apply_radius(bar, start + int(round(span * step / steps)))

    driver.valueChanged.connect(_tick)
    # 持有引用，否则动画对象被 GC 后圆角会停在中间档。
    bar._m4_radius_driver = driver
    driver.start()


class MotionInfoBar(InfoBar):
    """带项目动效节奏的 InfoBar。用法与 ``InfoBar.success`` 完全一致。"""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('duration', token('m4_dwell'))
        super().__init__(*args, **kwargs)
        # 库的退场是 200ms Linear 且不可配；名字改写后按实例替换，不影响其它 InfoBar。
        self._InfoBar__fadeOut = self._motion_fade_out
        self._m4_exit_anim = None
        # 圆角要等样式表落地才能改（InfoBar.__init__ 里 styleSheet() 还是空的），
        # 统一放到 showEvent 里做，见 _apply_start_radius。

    # -- 进场 ---------------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        self._neutralise_library_slide()
        self._apply_start_radius()
        _start_radius_morph(self)
        self._start_enter_motion()

    def _apply_start_radius(self):
        start, end = token('m4_radius')
        radius = end if reduced_motion() else start
        if not _apply_radius(self, radius):
            # 样式表尚未生效（库在 showEvent 之后才 apply）：下一轮事件循环补一次。
            QTimer.singleShot(0, lambda: _apply_radius(self, radius))

    def _neutralise_library_slide(self):
        """停掉库的 dropAni：它只会上移 16px 且固定 200ms，和我们的 24px 重复。"""
        ani = self.property('dropAni')
        if ani is None:
            return
        try:
            ani.stop()
            ani.setDuration(0)
        except RuntimeError:
            pass

    def _start_enter_motion(self):
        if getattr(self, '_m4_entering', False):
            return
        self._m4_entering = True
        offset = token('m4_offset')
        target = self.pos()
        rise = duration('m4_enter')
        if rise > 0 and offset:
            self.move(target.x(), target.y() - offset)
            move = QPropertyAnimation(self, b'pos', self)
            move.setDuration(rise)
            move.setEasingCurve(easing('m4_easing_in'))
            move.setStartValue(QPoint(target.x(), target.y() - offset))
            move.setEndValue(target)
            self._m4_move_anim = move
            move.start()
        else:
            self.move(target)

        effect = self.graphicsEffect()
        if isinstance(effect, QGraphicsOpacityEffect):
            effect.setOpacity(0.0)
            appear = QPropertyAnimation(effect, b'opacity', self)
            appear.setDuration(fade('m4_enter'))
            appear.setEasingCurve(easing('m4_easing_in'))
            appear.setStartValue(0.0)
            appear.setEndValue(1.0)
            self._m4_fade_anim = appear
            appear.start()

    # -- 退场 ---------------------------------------------------------------
    def _motion_fade_out(self):
        """替换库的 ``__fadeOut``：ease-in 退场，时长取 ``m4_exit``。"""
        effect = self.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect) or reduced_motion():
            self.close()
            return
        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setDuration(duration('m4_exit'))
        anim.setEasingCurve(easing('m4_easing_out'))
        anim.setStartValue(effect.opacity())
        anim.setEndValue(0.0)
        anim.finished.connect(self.close)
        self._m4_exit_anim = anim
        anim.start()


def install(bar, dwell=None):
    """把一个**已经构造好的** InfoBar 实例接上 M4 动效。

    给不便改构造路径的调用点用（例如 ``settings_page._ResultInfoBar`` 这类既有子类）：
    不换类型，只补圆角与退场曲线。``dwell`` 不传就保留调用方自己的停留时长——
    通知文案长短不一，停留时间由调用点决定比全局统一更合理。

    只对真正的 ``InfoBar`` 生效：测试会用 Mock 替换 ``InfoBar.success`` 这类接缝，
    往 Mock 上挂 ``_InfoBar__fadeOut`` 会污染断言，这里直接放行。
    """
    if not isinstance(bar, InfoBar):
        return bar
    if dwell is not None:
        bar.duration = dwell
    try:
        bar._InfoBar__fadeOut = lambda: MotionInfoBar._motion_fade_out(bar)
        start, end = token('m4_radius')
        radius = end if reduced_motion() else start
        if not _apply_radius(bar, radius):
            QTimer.singleShot(0, lambda: _apply_radius(bar, radius))
    except (AttributeError, TypeError, RuntimeError):
        # 库版本变化导致私有名不存在时静默降级为原样，不影响通知本身。
        return bar
    return bar


def toast(kind, title, content, parent=None, duration_ms=None, position=None):
    """等价于 ``InfoBar.<kind>(...)``，但走 M4 节奏。

    保留 ``getattr(InfoBar, kind)`` 这一层，是为了让既有测试里的
    ``patch('ui.pages.settings_page.InfoBar.success')`` 仍然生效。
    """
    factory = getattr(InfoBar, kind)
    kwargs = {'title': title, 'content': content, 'parent': parent}
    if duration_ms is not None:
        kwargs['duration'] = duration_ms
    if position is not None:
        kwargs['position'] = position
    bar = factory(**kwargs)
    return install(bar)
