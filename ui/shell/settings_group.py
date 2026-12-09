"""W4.6 设置页分组容器：只做分组与间距（P4 起容器透明）。

历史：本容器原按 ``DESIGN_EXTRACT.md`` 的「分组卡 surface.card.subtle / r=12」
自绘白卡；但外层内容大卡片（r=16）之下再套 r=12 分组卡、卡内又是 r=16 行卡，
形成三层白卡且内层圆角大于外层（半径断层）。P4 收敛为两级后，分组只保留标题
与间距，不再绘制任何底/描边。

本容器**不继承** qfluentwidgets 的 ``SettingCardGroup``，因此
``findChildren(SettingCardGroup) == 0``（审核硬断言）保持不变。

保留旧代码的兼容接口：``titleLabel`` / ``cardLayout`` / ``addSettingCard`` /
``addWidget`` / ``adjustSize``，使 settings_page.py 的 16 处卡片挂载点与
``test_stage8_refine`` / ``test_ui_interactions`` 的旧断言无需迁移即可通过。

颜色全部取 ``ui.materials.palette()``，零硬编码色值。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from .. import materials
from ..tokens import px
from ..shell.tokens import SHELL_SPACE


class SettingsCardGroup(QFrame):
    """设置页分组容器：透明（P4），标题 18px/600 + 分组间距。"""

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
        """P4：分组容器透明——不再画 surface 底与 1px 描边。

        旧实现让本容器再画一张 r=12 白卡，与外层内容大卡片（r=16）以及其内
        行卡（r=16）叠成三层，内层圆角大于外层造成半径断层。现在分组只保留
        标题与间距（``titleLabel`` / ``cardLayout`` 接口不变、字号不缩），
        层级收敛为「外层容器 + 行卡」两级。
        """
        return

    def refresh_style(self) -> None:
        self._apply_style()
