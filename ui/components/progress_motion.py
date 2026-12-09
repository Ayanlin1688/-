"""M6 进度反馈：不确定态扫光 + 暂停/错误的形状编码。

为什么另起模块而不是改 ``control_skin.py``：qfluentwidgets 的 ``ProgressBar``
没有 ``setIndeterminate``，库里的 ``IndeterminateProgressBar`` 是 ``QProgressBar``
的兄弟类（不是 ``ProgressBar`` 子类）——直接换类会丢掉项目皮肤、Shimmer 与
``_register_mode_widget``，而且它在 ``__init__`` 就启动 833/1167ms 的无限循环，
隐藏时也不停。这里改为**包装现有控件的 paintEvent**，皮肤、配色、主题回调全部保留。

参考组实测（21-diffuse-sync）：原片是 2400ms **单次扫过**，没有循环呼吸；
``m6_period``=1600ms 的呼吸是本项目给「不确定态」加的等待提示，不是参考组的手法。
减弱动效时两项都停，改为静态扫光位置 + 百分比/状态文案作为状态线索。

形状编码（体验规范）：暂停画 ∥、错误画 ✕，零动画，reduced_motion 下同样可见。
"""
from __future__ import annotations

import math
import weakref
from types import MethodType

from PyQt5 import sip
from PyQt5.QtCore import QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QPainter

from ..materials import accent_rgb
from ..motion import reduced_motion
from ..motion_presets import sync_curve, token

# 原片光环三层 alpha（0.09 / 0.2 / 0.95）里取中档作扫光强度。
_GLOW_ALPHA_INDEX = 1
_TICK_MS = 16

# 全局单例动画时钟：一个 QTimer 驱动所有不确定态进度条。
# 为什么不用 per-widget timer/动画：控件 deleteLater() 析构时，作为其子对象的
# timer/动画会在信号投递栈中被连带析构，回调执行途中 C++ 对象损坏 → access
# violation（全量测试与压力脚本均复现过 segfault，各层 Python 保护均拦不住）。
# 全局时钟生命周期与模块一致、永不析构；注册项用 weakref 持有，控件析构后
# 自动失效，回调里 sip.isdeleted 双重判定，彻底避开生命周期竞态。
class _Clock:
    def __init__(self):
        self.timer = QTimer()
        self.timer.setInterval(_TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.items = []          # [(weakref(bar), phase, pulse, elapsed, curve)]
        self.running = False

    def register(self, bar, curve):
        # 顺手清理死引用：timer 可能已停（无活跃控件），没机会在 _tick 里清。
        self.items = [(ref, ph, pu, el, cv) for ref, ph, pu, el, cv in self.items
                      if ref() is not None and not sip.isdeleted(ref())]
        self.items.append((weakref.ref(bar), {'v': 0.35}, {'v': 0.0}, {'v': 0.0}, curve))

    def _tick(self):
        alive_items = []
        active_count = 0
        for ref, phase, pulse, elapsed, curve in self.items:
            bar = ref()
            if bar is None or sip.isdeleted(bar):
                continue
            alive_items.append((ref, phase, pulse, elapsed, curve))
            if not getattr(bar, 'indeterminate', False) or reduced_motion() or not bar.isVisible():
                continue
            active_count += 1
            travel = float(token('m6_travel'))
            period = float(token('m6_period'))
            elapsed['v'] = (elapsed['v'] + _TICK_MS) % travel
            t = elapsed['v'] / travel if travel > 0 else 0.0
            phase['v'] = 1.0 - float(curve.valueForProgress(t))
            pulse['v'] = (pulse['v'] + _TICK_MS / period) % 1.0
            try:
                bar.update()
            except RuntimeError:
                pass
        self.items = alive_items
        # 没有正在动画的控件就停表，避免空转；控件再次进入不确定态/可见时，
        # 其 paintEvent 会调用 start() 重启（弱引用项仍在 items 里可复用）。
        if active_count == 0:
            self.timer.stop()
            self.running = False

    def start(self):
        if not self.running:
            self.timer.start()
            self.running = True


_CLOCK = _Clock()


def _band_width(bar):
    """扫光宽度随控件高度变化，最小 8px。"""
    return max(8.0, float(bar.height()))


def install_indeterminate(bar):
    """给一个 ``ProgressBar`` 装上 ``indeterminate`` 属性与扫光绘制。

    用法::

        install_indeterminate(bar)
        bar.indeterminate = True   # 开始等待
        bar.indeterminate = False  # 回到确定态

    动画只在该控件可见且处于不确定态时推进；``reduced_motion`` 时完全静止，
    但仍画一条静态扫光，避免「在跑」和「卡住」看起来一样。
    """
    if getattr(bar, '_m6_installed', False):
        return bar
    bar._m6_installed = True
    bar.indeterminate = False
    bar._m6_phase = 0.35          # 静态位置：不居中，避免被误读成 50% 进度
    original = bar.paintEvent
    _CLOCK.register(bar, sync_curve())
    # 每个 bar 找到自己在全局时钟里的状态槽，供 paintEvent 读取。
    slot = _CLOCK.items[-1]
    phase, pulse = slot[1], slot[2]

    def _paint(self, event):
        original(event)
        if not getattr(self, 'indeterminate', False):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        width = max(1, self.width())
        band = _band_width(self)
        phase_value = phase['v']
        x = phase_value * (width + band) - band
        rgb = accent_rgb()
        alphas = token('m6_ring_alpha')
        alpha = int(round(alphas[_GLOW_ALPHA_INDEX] * 255))
        # 呼吸只改亮度不改位置：reduced_motion 下 pulse 固定，扫光静止但可见。
        breath = 1.0 - 0.3 * (0.5 + 0.5 * math.cos(pulse['v'] * 2 * math.pi))
        glow = QColor(rgb[0], rgb[1], rgb[2], max(24, int(alpha * breath)))
        painter.setBrush(glow)
        painter.drawRoundedRect(QRectF(x, 1, band, max(1, self.height() - 2)),
                                min(6.0, band / 2), min(6.0, band / 2))
        radius = max(2.0, min(self.height() / 2.0,
                              self.height() / 2.0 * token('m6_ring_radius') / 86.0))
        painter.setBrush(QColor(rgb[0], rgb[1], rgb[2],
                                int(alphas[2] * 255 * breath)))
        painter.drawEllipse(QRectF(x + band / 2 - radius, self.height() / 2 - radius,
                                   radius * 2, radius * 2))
        painter.end()
        # 懒启动：第一次绘制不确定态时才开全局时钟，避免隐藏控件空转。
        if not reduced_motion() and self.isVisible():
            _CLOCK.start()

    bar.paintEvent = MethodType(_paint, bar)
    return bar


def install_state_glyph(bar):
    """暂停画 ∥、错误画 ✕（与填充同色），零动画、色弱可辨。"""
    if getattr(bar, '_m6_glyph', False):
        return bar
    bar._m6_glyph = True
    original = bar.paintEvent

    def _paint(self, event):
        original(event)
        if not (self.isPaused() or self.isError()):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rgb = accent_rgb()
        color = QColor(rgb[0], rgb[1], rgb[2], 230)
        h = max(4, self.height() - 8)
        y = (self.height() - h) / 2.0
        x = max(2.0, self.width() * self.value() / max(1, self.maximum()) - 12)
        if self.isError():
            pen = painter.pen()
            pen.setColor(color)
            pen.setWidth(2)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            r = min(4.0, h / 3.0)
            painter.drawLine(int(x + 2), int(y + 2), int(x + 2 + 2 * r), int(y + 2 + 2 * r))
            painter.drawLine(int(x + 2 + 2 * r), int(y + 2), int(x + 2), int(y + 2 + 2 * r))
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRect(QRectF(x, y, 2, h))
            painter.drawRect(QRectF(x + 5, y, 2, h))
        painter.end()

    bar.paintEvent = MethodType(_paint, bar)
    return bar
