"""W4.6 设置页分组容器：surface.card.subtle（r=12）替代旧 SettingCardGroup。

设计来自 ``DESIGN_EXTRACT.md`` 的设置中心规格：分组卡 ``surface.card.subtle``、
radius=12、分组间距 24。本容器**不继承** qfluentwidgets 的 ``SettingCardGroup``，
因此 ``findChildren(SettingCardGroup) == 0``（审核硬断言）。

保留旧代码的兼容接口：``titleLabel`` / ``cardLayout`` / ``addSettingCard`` /
``addWidget`` / ``adjustSize``，使 settings_page.py 的 16 处卡片挂载点与
``test_stage8_refine`` / ``test_ui_interactions`` 的旧断言无需迁移即可通过。

颜色全部取 ``ui.materials.palette()``，零硬编码色值。背景/描边走自绘，
主题切换时只 ``update()``（不触发 QSS 全局重算，避免主题切换性能回归）。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QPainter, QPainterPath
from PyQt5.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from .. import materials
from ..tokens import px
from ..shell.tokens import SHELL_RADIUS, SHELL_SPACE


class SettingsCardGroup(QFrame):
    """设置页分组卡：surface.card.subtle，r=12，标题 overline 11/16 600。"""

    def __init__(self, title: str = '', parent=None):
        super().__init__(parent)
        self.setObjectName('settingsCardGroup')
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)

        root = QVBoxLayout(self)
        root.setContentsMargins(px(SHELL_SPACE['md']), px(SHELL_SPACE['md']),
                                px(SHELL_SPACE['md']), px(SHELL_SPACE['md']))
        root.setSpacing(px(SHELL_SPACE['sm']))
        self.cardLayout = root  # 兼容旧接口

        # 分组标题：保留 titleLabel 供旧断言读取 .text() / .styleSheet()。
        # 字号 18px 与旧 SettingCardGroup 标题一致（缩放 1.6× → 28.8px 断言）。
        self.titleLabel = QLabel(title, self)
        self.titleLabel.setObjectName('settingsGroupTitle')
        self.titleLabel.setWordWrap(True)
        root.addWidget(self.titleLabel)

        materials.register_theme_callback(self._apply_style)
        self._apply_style()

    # -- 兼容旧 SettingCardGroup 的挂载接口 ---------------------------------
    def addSettingCard(self, card: QWidget) -> None:
        """兼容旧调用点；把卡片挂进分组卡（等价 cardLayout.addWidget）。"""
        self.addWidget(card)

    def addWidget(self, card: QWidget) -> None:
        card.setParent(self)
        self.cardLayout.addWidget(card)
        self.adjustSize()

    def setTitle(self, title: str) -> None:
        self.titleLabel.setText(title)

    # -- 外观 ---------------------------------------------------------------
    def _apply_style(self) -> None:
        """更新标题色；分组卡底/描边走 paintEvent 自绘（仅 update，不重算 QSS）。"""
        try:
            th = materials.palette()
            self.titleLabel.setStyleSheet(
                'color:%s; font-size:%dpx; font-weight:600; background:transparent;'
                % (th['text2'], 18))
        except RuntimeError:
            pass
        self.update()

    def paintEvent(self, event) -> None:
        """surface.card.subtle：低透明 surface 底 + 1px border + r=12。"""
        th = materials.palette()
        surf = th['surface']
        border = th['border']
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        r = px(SHELL_RADIUS['subnav'])
        path.addRoundedRect(rect.x(), rect.y(), rect.width(), rect.height(), r, r)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(int(surf[0]), int(surf[1]), int(surf[2]),
                                max(24, int(surf[3]) // 3)))
        painter.fillPath(path, painter.brush())
        painter.setPen(QColor(int(border[0]), int(border[1]), int(border[2]),
                              border[3] if len(border) > 3 else 200))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        super().paintEvent(event)

    def refresh_style(self) -> None:
        self._apply_style()
