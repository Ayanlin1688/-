"""W4.6 设置页窗格栈：QStackedWidget + 180ms OutCubic 淡变。

- ``SHELL_MOTION['page'] = 180``、``QEasingCurve.OutCubic``；
- ``motion.reduced_motion()`` 为真时零动画直接切页；
- 动画结束后立即 ``widget.setGraphicsEffect(None)`` 并 deleteLater，
  避免 opacity effect 残留影响后续主题一致性断言；
- 快速连点先 stop 上一段动画并清除上一个 widget 的 effect。

本文件不取色、不产生任何颜色字面量。
"""
from __future__ import annotations

from PyQt5.QtCore import QEasingCurve, QPropertyAnimation
from PyQt5.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget

from ..motion import reduced_motion
from .tokens import SHELL_MOTION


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
        """切到 index：越界/同页直接返回；reduced_motion 下无动画。"""
        if index < 0 or index >= self.count() or index == self.currentIndex():
            return
        self._clear_fade()
        if reduced_motion():
            super().setCurrentIndex(index)
            return

        widget = self.widget(index)
        if widget is None:
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)

        anim = QPropertyAnimation(effect, b'opacity', self)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setDuration(SHELL_MOTION['page'])
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(self._on_fade_finished)

        self._fade_anim = anim
        self._fade_effect = effect
        self._fade_widget = widget
        super().setCurrentIndex(index)
        anim.start()

    def setCurrentIndex(self, index: int):  # noqa: N802 - Qt slot 名保持原样
        """兼容既有调用：索引切换统一走淡变。"""
        self.fade_to(index)
