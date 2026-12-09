"""设置中心总览页的自绘组件（U4-1）。

旧实现走已删除的高保真零件模块 ``theme_tile`` / ``accent_orb``（QSS 背景 + 固定
色值），深色主题下标题与说明几乎不可读。这里改成全部由 ``ui.materials`` 的
主题 token 自绘：

* ``OverviewCard``      总览页容器卡（**透明容器**：只做分组与内边距，不再画白卡，
                        避免「外层卡片 > 分组卡 > 行卡」三层白卡叠罗汉）
* ``ThemeChoiceCard``   主题三选一卡（预览色块 + 选中 2px 主色描边 + 右上 ✓ 角标）
* ``AccentOrb``         强调色球（⌀32 实心圆 + 外环 + 选中 ✓ + 12px 标签）
* ``OverviewSwitchRow`` 开关行（固定 56 高 + hover 提亮 + 右侧 SwitchButton）

开关文案统一走 ``ui.theme.apply_switch_text``（中文「开 / 关」、英文 On / Off），
本模块不再自行 ``setOnText(tr('开'))``，避免出现 On 与 关 并存的混排。

文本一律经 ``_ThemedLabel`` 走 ``palette()['text1'/'text2'/'text3']`` 双色对，
因此浅色 / 深色主题都保持可读；本模块不出现任何十六进制色值。
"""
from __future__ import annotations

from PyQt5.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import SwitchButton

from .. import materials
from ..motion import reduced_motion
from ..shell.tokens import SHELL_MOTION
from ..theme import apply_switch_text
from ..tokens import px


class _ThemedLabel(QLabel):
    """走 ``materials.palette()`` 双色对的文本标签；主题切换后重设前景色。

    不使用固定 QSS 色值：深色主题下 ``text1/text2/text3`` 会切到浅色一档，
    因此总览页标题与说明在两套主题下都可读（V11 的核心判据）。
    """

    def __init__(self, text='', role='text1', size=13, weight=400, parent=None):
        super().__init__(text, parent)
        self._role = role
        self._size = size
        self._weight = weight
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.refresh_theme()
        materials.register_theme_callback(self.refresh_theme)

    def refresh_theme(self):
        palette = materials.palette()
        color = palette.get(self._role) or palette['text1']
        self.setStyleSheet('color:%s;background:transparent;font-size:%dpx;font-weight:%d;'
                           % (color, px(self._size), self._weight))


def section_heading(title, caption=None, parent=None):
    """区块小标题（15/20 粗 + 11/16 弱化说明），替代旧 ``_overview_heading``。"""
    host = QWidget(parent)
    column = QVBoxLayout(host)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(px(2))
    column.addWidget(_ThemedLabel(title, 'text1', 15, 700, host))
    if caption:
        column.addWidget(_ThemedLabel(caption, 'text3', 11, 400, host))
    return host


def _draw_check(painter, center, radius, color):
    """在 ``center`` 处画一个对勾（不依赖字体，避免缺字形时空白）。"""
    pen = QPen(color, max(1.5, float(px(2))))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawPolyline(QPolygonF([
        QPointF(center.x() - radius * 0.42, center.y() + radius * 0.02),
        QPointF(center.x() - radius * 0.10, center.y() + radius * 0.32),
        QPointF(center.x() + radius * 0.44, center.y() - radius * 0.34),
    ]))


class OverviewCard(QFrame):
    """总览页分组容器：**透明**（只保留分组与内边距），内容放进 ``body``。

    P4 容器层级：外层内容大卡片（surface.card）之下只允许一层行卡。旧实现让
    本容器再画一张 16 圆角白卡，于是「外层卡 > 分组卡 > 主题选卡」三层白卡
    叠在一起，出现半径断层。现在容器不画底，分组卡层级消失，主题选卡就是
    唯一一层行卡。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('overviewCard')
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(px(16), px(16), px(16), px(16))
        self.body.setSpacing(px(12))
        materials.register_theme_callback(self.update)

    def paintEvent(self, event):
        """透明容器：不画任何底/描边（层级收敛，P4）。"""
        return


class ThemeChoiceCard(QWidget):
    """主题三选一卡：预览色块 + 标题/说明 + 选中 2px 主色描边 + 右上 ✓。"""

    clicked = pyqtSignal(str)

    def __init__(self, theme_id, title, caption, preview, parent=None):
        super().__init__(parent)
        self.theme_id = theme_id
        self._preview = tuple(preview or ('dark',))
        self._selected = False
        self._hover = False
        self.setObjectName('themeChoiceCard')
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.setMinimumHeight(px(150))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(12), px(12), px(12), px(12))
        layout.setSpacing(0)
        # 预览色块由 paintEvent 绘制，这里用等高间距给它让位。
        layout.addSpacing(px(48) + px(10))
        self.title_label = _ThemedLabel(title, 'text1', 13, 600, self)
        self.title_label.setFixedHeight(px(18))
        self.caption_label = _ThemedLabel(caption, 'text2', 11, 400, self)
        self.caption_label.setWordWrap(True)
        self.caption_label.setMinimumHeight(px(16))
        layout.addWidget(self.title_label)
        layout.addSpacing(px(2))
        layout.addWidget(self.caption_label)
        layout.addStretch(1)
        materials.register_theme_callback(self.update)

    # -- 状态 ---------------------------------------------------------
    def set_selected(self, selected):
        selected = bool(selected)
        if selected != self._selected:
            self._selected = selected
            self.update()

    def is_selected(self):
        return self._selected

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.theme_id)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit(self.theme_id)
            event.accept()
            return
        super().keyPressEvent(event)

    # -- 绘制 ---------------------------------------------------------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = float(px(16))
        painter.setPen(Qt.NoPen)
        painter.setBrush(materials.surface_fill(1 if self._hover else 0))
        painter.drawRoundedRect(rect, radius, radius)
        self._paint_preview(painter)
        painter.setBrush(Qt.NoBrush)
        if self._selected:
            painter.setPen(QPen(QColor(materials.accent_color()), px(2)))
            inner = rect.adjusted(px(1), px(1), -px(1), -px(1))
            painter.drawRoundedRect(inner, radius - px(1), radius - px(1))
            self._paint_check_badge(painter)
        else:
            painter.setPen(QPen(materials.surface_border(), 1))
            painter.drawRoundedRect(rect, radius, radius)

    def _paint_preview(self, painter):
        pad = px(12)
        rect = QRectF(pad, pad, self.width() - 2 * pad, px(48))
        radius = float(px(10))
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.save()
        painter.setClipPath(path)
        painter.setPen(Qt.NoPen)
        themes = [materials.THEMES.get(name) or materials.palette() for name in self._preview]
        if len(themes) <= 1:
            painter.fillRect(rect, QColor(themes[0]['bg1']))
        else:
            # 「跟随系统」：左右各半，左浅右深。
            half = rect.width() / 2.0
            for index, theme in enumerate(themes[:2]):
                painter.fillRect(QRectF(rect.left() + index * half, rect.top(),
                                        half, rect.height()), QColor(theme['bg1']))
        painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(materials.surface_border(), 1))
        painter.drawRoundedRect(rect, radius, radius)

    def _paint_check_badge(self, painter):
        radius = float(px(10))
        center = QPointF(self.width() - px(8) - radius, px(8) + radius)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(materials.accent_color()))
        painter.drawEllipse(center, radius, radius)
        _draw_check(painter, center, radius, QColor(materials.ECOMMERCE['white']))


class AccentOrb(QWidget):
    """强调色球：⌀32 实心圆 + 外环 + 选中 ✓ + 下方 12px 标签。"""

    clicked = pyqtSignal(str)

    def __init__(self, theme_id, color, label, parent=None):
        super().__init__(parent)
        self.theme_id = theme_id
        self.color = color  # '#RRGGBB'：球心与选中外环共用，不跟随 theme_id 变化
        self._label = label or ''
        self._selected = False
        self._hover = False
        self.setObjectName('accentOrb')
        self.setFixedSize(px(52), px(74))
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(self._label)
        self.setToolTip(self._label)
        self.name_label = _ThemedLabel(self._label, 'text2', 12, 400, self)
        self.name_label.setAlignment(Qt.AlignCenter)
        materials.register_theme_callback(self.update)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.name_label.setGeometry(0, px(46), self.width(), px(20))

    def _color(self):
        return QColor(self.color)

    def set_selected(self, selected):
        selected = bool(selected)
        if selected != self._selected:
            self._selected = selected
            self.update()

    def is_selected(self):
        return self._selected

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.color)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.clicked.emit(self.color)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        radius = px(16)
        center = QPointF(self.width() / 2.0, px(6) + radius)
        # 外环：选中 2px 主色并外扩 3px；未选中 1px 发丝边。
        painter.setBrush(Qt.NoBrush)
        if self._selected:
            painter.setPen(QPen(self._color(), px(2)))
            ring = radius + px(3)
        else:
            painter.setPen(QPen(materials.surface_border(1 if self._hover else 0), 1))
            ring = radius + 0.5
        painter.drawEllipse(center, ring, ring)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self._color())
        painter.drawEllipse(center, radius, radius)
        if self._selected:
            _draw_check(painter, center, radius * 0.62, QColor(materials.ECOMMERCE['white']))


class OverviewSwitchRow(QWidget):
    """任务偏好开关行：固定 56 高，hover 提亮，右侧 SwitchButton。

    hover 提亮与详情页 ``SettingCard`` 的 Fluent hover 同档过渡
    （``SHELL_MOTION['hover']``）：``_hover`` 是 0..1 的浮点，参与
    ``surface_fill(1)`` 的 alpha 插值，不再布尔跳变。减弱动效时长取 0，直接跳变。
    """

    def __init__(self, title, caption='', parent=None):
        super().__init__(parent)
        self.setObjectName('overviewSwitchRow')
        self.setFixedHeight(px(56))
        self._hover = 0.0
        self._hover_animation = QVariantAnimation(self)
        self._hover_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._hover_animation.valueChanged.connect(self._set_hover)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(12), 0, px(12), 0)
        layout.setSpacing(px(12))
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(px(2))
        self.title_label = _ThemedLabel(title, 'text1', 13, 600, self)
        self.title_label.setFixedHeight(px(20))
        self.caption_label = _ThemedLabel(caption, 'text3', 11, 400, self)
        self.caption_label.setFixedHeight(px(16))
        column.addWidget(self.title_label)
        column.addWidget(self.caption_label)
        layout.addLayout(column, 1)
        self.switch = SwitchButton(self)
        # P3：文案走唯一 helper（中文「开 / 关」、英文 On / Off），不再各处 tr。
        apply_switch_text(self.switch)
        layout.addWidget(self.switch, 0, Qt.AlignVCenter)
        materials.register_theme_callback(self.update)

    def retranslate_ui(self):
        """语言切换钩子：开关文案随当前语言刷新（幂等）。"""
        apply_switch_text(self.switch)

    def _animate_hover(self, target):
        """hover 提亮过渡；减弱动效下（时长 0）直接跳变，不跑 0ms 动画。"""
        duration = 0 if reduced_motion() else SHELL_MOTION['hover']
        self._hover_animation.stop()
        if duration <= 0:
            self._set_hover(float(target))
            return
        self._hover_animation.setDuration(int(duration))
        self._hover_animation.setStartValue(float(self._hover))
        self._hover_animation.setEndValue(float(target))
        self._hover_animation.start()

    def _set_hover(self, value):
        self._hover = float(value)
        self.update()

    def enterEvent(self, event):
        self._animate_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._animate_hover(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event):
        if self._hover <= 0.0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = float(px(12))
        painter.setPen(Qt.NoPen)
        fill = materials.surface_fill(1)
        fill.setAlpha(round(fill.alpha() * self._hover))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, radius, radius)
