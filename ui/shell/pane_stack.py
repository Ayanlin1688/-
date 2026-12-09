"""W4.6 设置页窗格栈：QStackedWidget + M1 淡变（``m1_duration`` / ``m1_easing``）。

- 时长与曲线一律经 :mod:`ui.motion_presets` 取 ``m1_*``（组件内无魔法数字）；
- **减弱动效不硬切**：仍走同一条 fade 路径，只把时长降到 ``fade()`` 的 120ms。
  原先直接 ``setCurrentIndex`` 会让人以为点击没反应——纯透明度过渡没有位移，
  对前庭敏感用户是安全的，保留它才符合「有变化」的可感知性要求；
- 点击当帧起动画，命中延迟由 ``m1_hit`` 给出（当前 0ms，即无延迟）；
- 动画结束后立即 ``widget.setGraphicsEffect(None)`` 并 deleteLater，
  避免 opacity effect 残留影响后续主题一致性断言；
- 快速连点先 stop 上一段动画并清除上一个 widget 的 effect。

本文件不取色、不产生任何颜色字面量。
"""
from __future__ import annotations

from PyQt5.QtCore import QPropertyAnimation, QTimer
from PyQt5.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget

from .. import motion_presets


class PaneStack(QStackedWidget):
    """设置页右侧窗格栈；对外 setCurrentIndex 与 fade_to 同为淡变入口。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('settingsPaneStack')
        self._fade_anim = None
        self._fade_effect = None
        self._fade_widget = None

    def _clear_fade(self):
        """终止上一段淡变并清除 effect（不触发旧 finished 回调）。"""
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
                widget.setGraphicsEffect(None)
            except RuntimeError:
                pass
        self._fade_anim = None
        self._fade_effect = None
        self._fade_widget = None

    def _on_fade_finished(self):
        anim = self.sender()
        if anim is not None and anim is not self._fade_anim:
            return
        widget = self._fade_widget
        effect = self._fade_effect
        self._fade_anim = None
        self._fade_effect = None
        self._fade_widget = None
        if widget is not None:
            try:
                widget.setGraphicsEffect(None)
            except RuntimeError:
                pass
        if effect is not None:
            try:
                effect.deleteLater()
            except RuntimeError:
                pass
        if anim is not None:
            anim.deleteLater()

    def fade_to(self, index: int):
        """切到 index：越界/同页直接返回；减弱动效下仍淡入，只是更短。"""
        if index < 0 or index >= self.count() or index == self.currentIndex():
            return
        self._clear_fade()

        widget = self.widget(index)
        if widget is None:
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)

        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        # M1：切页是纯透明度过渡，所以取 fade() 而不是 duration()——
        # 常规 240ms；减弱动效 120ms（duration() 会给 0，等于硬切）。
        anim.setDuration(motion_presets.fade('m1_duration'))
        anim.setEasingCurve(motion_presets.easing('m1_easing'))
        anim.finished.connect(self._on_fade_finished)

        self._fade_anim = anim
        self._fade_effect = effect
        self._fade_widget = widget
        super().setCurrentIndex(index)
        # 命中反馈延迟（M1 的 ``hit`` 维度）：0 = 点击当帧起，>0 才排一次单发定时。
        hit = int(motion_presets.token('m1_hit'))
        if hit > 0:
            QTimer.singleShot(hit, anim.start)
        else:
            anim.start()

    def setCurrentIndex(self, index: int):  # noqa: N802 - Qt slot 名保持原样
        """兼容既有调用：索引切换统一走淡变。"""
        self.fade_to(index)
