"""U9：控件皮肤单一入口（token 驱动、可随主题重刷、运行期兜底）。

历史管线把 5 类主题 QSS 与 9 类副作用混在 ``theme.style_controls`` 的同一次
遍历里，并由 27 处页面 / 组件各自调用。本模块把这批逻辑收拢成唯一实现：

* :func:`skin_control`  —— 单控件套皮（幂等，靠 ``studioStyled`` 标记短路）
* :func:`control_skin`  —— 遍历 root 及其后代（``theme.style_controls`` 转发到此）
* :func:`skin_page`     —— 页面级只做「背景 + 字体族」两件事
                           （``theme.style_page`` 转发到此）
* :func:`install_skin_filter` —— 应用级 ``QEvent.Show`` 钩子，兜住运行期新建控件

控件级尺寸一律从 :data:`SKIN` 常量表取（"控件尺寸由 token 决定"的单一来源），
颜色一律从 :mod:`ui.materials` 的皮肤 token / 调色板取。
"""

from __future__ import annotations

import math
from types import MethodType

from PyQt5.QtCore import QEasingCurve, QEvent, QObject, QPoint, Qt, QVariantAnimation
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QAbstractScrollArea, QApplication, QCheckBox, QDialog,
                             QListWidget, QRadioButton, QScrollBar, QToolButton, QWidget)
from qframelesswindow.titlebar.title_bar_buttons import TitleBarButton
from qfluentwidgets import (CaptionLabel, CardWidget, ComboBox, LineEdit,
                            PrimaryPushButton, ProgressBar, PushButton, SettingCard,
                            SettingCardGroup, SpinBox, StrongBodyLabel, SwitchButton,
                            TextBrowser, TitleLabel, ToolButton)
from core.i18n import tr

from .. import materials, motion_presets
from ..materials import ERROR, WARNING
from ..motion import Shimmer, WidgetMotion

# ---------------------------------------------------------------------------
# 控件尺寸 token（U9）：控件级尺寸的唯一来源。
# QSS 圆角与 setFixed* 一律从这里取，禁止在控件代码里再写 px 字面量。
SKIN = {
    'control_height': 32,     # 按钮 / 输入框基准高（U7-a 定档）
    'button_radius': 10,      # 按钮圆角
    'input_radius': 10,       # 输入框圆角
    'spin_radius': 6,         # SpinBox 上下按钮圆角
    'card_radius': 16,        # 设置卡圆角
    'browser_radius': 14,     # TextBrowser 圆角
    'menu_radius': 12,        # 下拉菜单圆角
    'menu_item_radius': 8,    # 下拉项圆角
    'scrollbar_handle': 6,    # 滚动条手柄粗细（px）
    'scrollbar_min': 28,      # 滚动条手柄最小长（px）
    'group_font': 18,         # SettingCardGroup 标题字号
    'caption_font': 12,       # CaptionLabel 字号
    'strong_font': 14,        # 行内 StrongBodyLabel 字号
    'strong_font_large': 18,  # 常规 StrongBodyLabel 字号
    'title_font': 28,         # TitleLabel 字号
    'rail_radius': 8,         # 设置页侧轨按钮圆角
    'rail_pad_v': 10,
    'rail_pad_h': 14,
}

# 状态文案豁免表：这些文案保留语义色，不参与 Caption 次级灰化（按当前语言匹配）。
_STATUS_TEXTS = {'生成中', '失败', '已完成', '重试中', '等待冷却', '等待中', '已跳过'}

# StrongBodyLabel 在这些宿主里用 14px（行内紧凑档），其余用 18px。
_COMPACT_STRONG_PARENTS = ('TaskQueueRow', 'TaskGroupHeader', 'RecentCompletedRow')


def metric(name):
    """按名取控件尺寸 token。"""
    return SKIN[name]


# 自己接管外观的控件用 `studioSkinSkip` 显式声明（与 `studioStyled` 相对）：
# 皮肤仍会打幂等标记，但不写入任何规则、不改字号/配色。
SKIP_FLAG = 'studioSkinSkip'

def _skipped(widget):
    return bool(widget.property(SKIP_FLAG))


def skin_control(widget):
    """给单个控件套皮。返回 True 表示本次真的套了皮肤。

    幂等：``studioStyled`` 已置位的控件直接短路（Show 钩子会高频调用，
    early-return 必须是常数级开销）。

    U9 复核：曾用「styleSheet 含 Q 打头选择器」判定业务接管外观并跳过规则。
    实测 25+ 命中里混入 Fluent 库自身默认样式表（TransparentToolButton /
    Indicator 的 `PushButton, ToolButton, ToggleButton, ToggleToolButton {...}`），
    而真正的业务自绘按钮（危险按钮、行内定制按钮）其 QSS 本就在随后的
    refresh / retranslate 回调里重设，稳态外观由它决定、皮肤覆盖不到。
    该分支既误判又无收益，故取消，回到与改造前一致的无条件套规则。
    """
    from ..theme import _apply_extra_focus_rule

    if widget.property('studioStyled'):
        _apply_extra_focus_rule(widget)
        return False
    if _skipped(widget):
        widget.setProperty('studioStyled', True)
        return False
    widget.setProperty('studioStyled', True)
    _apply_extra_focus_rule(widget)
    _skin(widget)
    return True


def control_skin(root):
    """遍历 root 及其全部后代逐控件套皮（旧 style_controls 的语义）。"""
    skin_control(root)
    for widget in root.findChildren(QWidget):
        skin_control(widget)


def skin_page(page, opaque_window=None):
    """页面级皮肤（U9）：只做「页面透明/渐变背景 + 字体族」两件事。

    控件级皮肤全部归 :func:`skin_control`，这里不再碰任何控件选择器。
    """
    from ..theme import _page_stylesheet, _register_mode_widget

    page.setAttribute(Qt.WA_StyledBackground, True)
    # 子页面继承主窗口材质；独立无边框弹窗保持透明，露出自己的圆角底。
    if opaque_window is None:
        opaque_window = page.isWindow()
    page.setProperty('studioOpaque', bool(opaque_window))
    rules = _page_stylesheet(page, opaque_window)
    if page.styleSheet() != rules:
        page.setStyleSheet(rules)
    _register_mode_widget(page, 'page')
    page.setProperty('isStackedTransparent', True)
    # 行为性副作用（非 QSS，属于「页面透明背景」的实现细节）：
    # QScrollArea.setWidget 会把内容控件打开 autoFillBackground，
    # 不清掉就会用不透明底色盖住窗口渐变。
    for area in page.findChildren(QAbstractScrollArea):
        area.viewport().setAutoFillBackground(False)
        if hasattr(area, 'widget') and area.widget() is not None:
            area.widget().setAutoFillBackground(False)


# ---------------------------------------------------------------------------
# M2 开关按下蓄力：库内 SwitchButton / Indicator 都没有 press 态，这里用事件过滤补。
class _SwitchPress(QObject):
    """按下时把指示器下移 ``m2_press_offset``（1px），松手按 ``m2_hit`` 回弹。

    约束（见 ``ui/shell/tokens.py`` 的 M2 注释）：

    * 库内滑块位置由 ``Indicator.sliderX``（5↔25）插值驱动、指示器几何由 ``hBox``
      布局决定，所以这里的偏移必须是**叠加量**：只改 ``indicator.move()`` 的 y，
      动画结束归零，既不动 ``sliderX`` 也不加 QGraphicsEffect（会和 indicator 自绘打架）。
    * 按下时长取 ``m2_stagger``（该组无交错，值为 0 → 按下当帧即下沉）；松手回弹取
      ``m2_hit``（原片「按下→吸合」109-134ms）。减弱动效时 ``duration()`` 返回 0，
      偏移直接落终态——1px 位移是状态变化，不是装饰动画。
    """

    def __init__(self, switch):
        super().__init__(switch)
        self.switch = switch
        self.indicator = switch.indicator
        self._offset = motion_presets.token('m2_press_offset')
        self._base = None
        self._amount = 0.0
        self._pressed = False
        self.animation = QVariantAnimation(self)
        self.animation.valueChanged.connect(self._apply)
        # 点在开关空白处走 switch，点在指示器上走 indicator，两处都要接。
        switch.installEventFilter(self)
        self.indicator.installEventFilter(self)

    def eventFilter(self, obj, event):
        try:
            kind = event.type()
            if kind == QEvent.MouseButtonPress:
                if event.button() == Qt.LeftButton:
                    self._press()
            elif kind in (QEvent.MouseButtonRelease, QEvent.Leave, QEvent.Hide):
                self._release()
        except (RuntimeError, AttributeError):
            pass  # C++ 侧已析构 / 非鼠标事件：跳过
        return False

    def _press(self):
        if self._pressed or not self.switch.isEnabled():
            return
        self._pressed = True
        self._base = QPoint(self.indicator.pos())
        self._animate(1.0, int(motion_presets.token('m2_stagger')))

    def _release(self):
        if not self._pressed:
            return
        self._pressed = False
        self._animate(0.0, motion_presets.duration('m2_hit'))

    def _animate(self, target, duration):
        self.animation.stop()
        if duration <= 0:
            # 0ms：直接落终态，不依赖 Qt 对 0 时长动画的处理（各版本不一致）。
            self._apply(target)
            return
        self.animation.setDuration(int(duration))
        self.animation.setStartValue(self._amount)
        self.animation.setEndValue(float(target))
        self.animation.start()

    def _apply(self, value):
        self._amount = float(value)
        if self._base is None:
            return
        self.indicator.move(self._base.x(),
                            self._base.y() + int(round(self._offset * self._amount)))


# ---------------------------------------------------------------------------
# M2 开关滑块曲线：为什么不用 ``motion_presets.switch_curve()``
#
# 该函数按 token 换算出 ``QEasingCurve.OutElastic(amplitude=0.0724, period=0.42)``，
# 但 Qt 的 ``easeOutElastic`` 在 ``amplitude < 1`` 时会把 amplitude **强制改成 1**
# 并把 s 取成 period/4（qeasingcurve.cpp），于是实测超调不是 7.2% 而是 ~25%：
#   * 5→25：t=0.2 时 sliderX = 29.9，滑块冲出 42px 轨道右端再弹回；
#   * 25→5：t=0.53 就回到 5，之后被 ``Indicator.setSliderX`` 的 ``max(x, 5)`` 夹死，
#     后半程是硬切而不是回弹（tests/test_visual_motion.py 的「中途 5<x<25」会红）。
# 这里改用同一组 (k, c, m) 的解析阶跃响应，超调/衰减严格等于 token，并按
# ``m2_duration`` 归一化（参考组弹簧周期 322ms → 收敛到 180ms，终态严格为 1）。
_SPRING_CURVES = {}


def _switch_easing(duration):
    """按 ``m2_spring`` + ``m2_duration`` 生成阻尼振子曲线。"""
    if duration <= 0:
        return QEasingCurve(QEasingCurve.Linear)
    curve = _SPRING_CURVES.get(duration)
    if curve is not None:
        return curve
    overshoot, period = motion_presets.spring_curve(*motion_presets.token('m2_spring'))
    if overshoot <= 0.001:  # 过阻尼：没有超调，退回 OutCubic
        curve = QEasingCurve(QEasingCurve.OutCubic)
    else:
        damping = -math.log(overshoot) / math.sqrt(math.pi ** 2 + math.log(overshoot) ** 2)
        omega = 2.0 * math.pi / period
        decay = damping * omega / math.sqrt(1.0 - damping * damping)
        seconds = duration / 1000.0

        def response(t, decay=decay, omega=omega):
            return 1.0 - math.exp(-decay * t) * (
                math.cos(omega * t) + (decay / omega) * math.sin(omega * t))

        end = response(seconds)
        curve = QEasingCurve(QEasingCurve.Linear)
        curve.setCustomType(lambda progress, end=end, seconds=seconds:
                            response(progress * seconds) / end)
    _SPRING_CURVES[duration] = curve
    return curve


# ---------------------------------------------------------------------------
# 单控件分发：5 类 QSS + 9 类副作用，与原 style_controls 逐条对齐
def _skin(widget):
    from ..theme import (_register_mode_widget, _set_control_rules,
                         _style_settings_rail, scroll_style, studio_combo_menu)

    th = materials.palette()
    light = bool(th['light'])

    if widget.objectName() == 'settingsRail':
        _style_settings_rail(widget)
        _register_mode_widget(widget, 'settingsrail')

    kind = None
    if isinstance(widget, PrimaryPushButton):
        kind = 'primary'
    elif isinstance(widget, PushButton):
        kind = 'push'
    elif isinstance(widget, (LineEdit, SpinBox, ComboBox)):
        kind = 'input'
    elif isinstance(widget, SettingCard):
        kind = 'card'
    elif isinstance(widget, TextBrowser):
        kind = 'browser'
    if kind:
        _set_control_rules(widget, kind)
        _register_mode_widget(widget, kind)
        if kind == 'primary':
            # PrimaryPushButton 的 Fluent 图标不吃 QSS color，单独染成 on_accent。
            materials.tint_primary_icons(widget)

    if isinstance(widget, TitleBarButton):
        color = QColor(255, 255, 255) if not light else QColor(*th['ink'], 210)
        widget.setNormalColor(color)
        widget.setHoverColor(color)
        widget.setPressedColor(color)
        _register_mode_widget(widget, 'titlebtn')

    if isinstance(widget, SettingCardGroup):
        widget.titleLabel.setStyleSheet('color:%s; font-size:%dpx; font-weight:600;'
                                        % (th['text1'], metric('group_font')))
        _register_mode_widget(widget, 'group')

    if isinstance(widget, ComboBox):
        widget._createComboMenu = MethodType(studio_combo_menu, widget)

    if isinstance(widget, (PushButton, ToolButton, ComboBox)) and widget.__class__.__name__ != 'Indicator':
        if getattr(widget, '_studio_motion', None) is None:
            primary = isinstance(widget, PrimaryPushButton)
            motion = WidgetMotion(widget, primary=primary)
            if primary and motion.shadow is None:
                # 套皮时机从「页面构造期」挪到「首次显示期」后，祖先玻璃卡片
                # 已带投影，WidgetMotion 的「祖先有投影就不再加」判定会失配，
                # 主按钮的柔光投影会丢。这里按改造前的观感补回（主按钮投影是
                # 设计语言的一部分，与卡片投影叠加在改造前就存在）。
                from ..motion import SurfaceShadow
                motion.shadow = SurfaceShadow(widget, True)
                widget.setGraphicsEffect(motion.shadow)
            widget._studio_motion = motion

    if isinstance(widget, CardWidget) and not isinstance(widget, SettingCard):
        if getattr(widget, '_studio_motion', None) is None:
            widget._studio_motion = WidgetMotion(widget, card=True)

    if isinstance(widget, ProgressBar):
        accent = QColor(th['accent'])
        widget.setCustomBarColor(accent, accent)
        track = QColor(255, 255, 255, 24) if not light else QColor(*th['ink'], 28)
        widget.setCustomBackgroundColor(track, track)
        original_bar_color = widget.barColor

        def bar_color(bar, original=original_bar_color):
            return QColor(ERROR) if bar.isError() else QColor(WARNING) if bar.isPaused() else original()

        widget.barColor = MethodType(bar_color, widget)
        widget._studio_shimmer = Shimmer(widget)
        _register_mode_widget(widget, 'progress')

    if isinstance(widget, SwitchButton):
        accent = QColor(th['accent'])
        widget.setCheckedIndicatorColor(accent, accent)
        # T2：On/Off 文案都为空时，库内 label 仍可见但宽度 0，运行期几何探针
        # 会报 zero-size-visible-widget。空文案没有可读内容，直接隐藏标签；
        # 有文案时恢复，避免被其它地方的空态处理连坐。
        label = getattr(widget, 'label', None)
        if label is not None:
            label.setVisible(bool((label.text() or '').strip()))
        indicator = widget.indicator
        # M2：滑块时长 / 曲线走 token。减弱动效时 duration() 返回 0，滑块直接到位；
        # on/off 文案与滑块位置是唯一的状态线索，不依赖颜色渐变，因此仍然可读。
        slide_duration = motion_presets.duration('m2_duration')
        indicator.slideAni.setDuration(slide_duration)
        indicator.slideAni.setEasingCurve(_switch_easing(slide_duration))
        original_background = indicator._backgroundColor

        def sliding_color(control, original=original_background):
            color = original()
            if not control.isEnabled():
                return color
            fraction = max(0, min(1, (control.sliderX - 5) / 20))
            ar, ag, ab = materials.accent_rgb()
            return QColor(ar, ag, ab, round(255 * fraction)) if fraction > 0 else color

        indicator._backgroundColor = MethodType(sliding_color, indicator)

        def track_background(control, painter, ratio=motion_presets.token('m2_radius_ratio')):
            """轨道圆角 = 高 × ``m2_radius_ratio``（参考组 r/h=0.5），配色逻辑原样沿用。"""
            painter.setPen(control._borderColor())
            painter.setBrush(control._backgroundColor())
            radius = control.height() * ratio
            painter.drawRoundedRect(control.rect().adjusted(1, 1, -1, -1), radius, radius)

        indicator._drawBackground = MethodType(track_background, indicator)

        if getattr(widget, '_studio_switch_press', None) is None:
            widget._studio_switch_press = _SwitchPress(widget)
        _register_mode_widget(widget, 'switch')

    if isinstance(widget, CaptionLabel):
        font = widget.font()
        font.setPixelSize(metric('caption_font'))
        widget.setFont(font)
        if (not widget.text().startswith('●') and not widget.property('statusTone')
                and widget.text() not in {tr(text) for text in _STATUS_TEXTS}):
            widget.setTextColor(QColor(materials.THEMES['light']['text2']),
                                QColor(materials.THEMES['dark']['text2']))
            _register_mode_widget(widget, 'caption2')
    elif isinstance(widget, StrongBodyLabel):
        parent = widget.parentWidget()
        compact = parent is not None and parent.__class__.__name__ in _COMPACT_STRONG_PARENTS
        font = widget.font()
        font.setPixelSize(metric('strong_font') if compact else metric('strong_font_large'))
        font.setBold(True)
        widget.setFont(font)
    elif isinstance(widget, TitleLabel):
        font = widget.font()
        font.setPixelSize(widget.property('studioTitleSize') or metric('title_font'))
        font.setBold(True)
        widget.setFont(font)

    if widget.__class__.__name__ in ('ScrollBar', 'SmoothScrollBar') and hasattr(widget, 'handle'):
        widget.handle.setDarkColor(QColor(*th['ink'], 64 if light else 38))
        widget.groove.darkBackgroundColor = QColor(0, 0, 0, 0)
        handle_size = metric('scrollbar_handle')
        if widget.orientation() == Qt.Vertical:
            widget.handle.setFixedWidth(handle_size)
        else:
            widget.handle.setFixedHeight(handle_size)
        from ..theme import ScrollHover
        widget._studio_scroll_hover = ScrollHover(widget)
        # T1：Fluent 箭头固定 10px、槽 12px，命中区不足；统一放大到 16px。
        from .scroll_hit import ensure_scroll_hit
        ensure_scroll_hit(widget)
        _register_mode_widget(widget, 'scrollbar')

    # 原生滚动区（QScrollArea / QTableWidget 等）：滚动条皮肤 + 透明底，
    # 原属 style_page 的 QAbstractScrollArea 遍历，U9 归到控件皮肤这一层。
    # 注意：滚动条 QSS 与区域的自有 QSS 是两回事，业务给区域加了背景规则
    # 不代表滚动条要退回 Fluent 默认。
    if isinstance(widget, QAbstractScrollArea):
        for bar in (widget.verticalScrollBar(), widget.horizontalScrollBar()):
            if bar is None:
                continue
            bar.setStyleSheet(scroll_style())
            _register_mode_widget(bar, 'native_scrollbar')
        widget.viewport().setAutoFillBackground(False)
        # QScrollArea.setWidget 会把内容控件打开 autoFillBackground，
        # 这里一并关掉，让窗口渐变透到卡片之间。
        if hasattr(widget, 'widget') and widget.widget() is not None:
            widget.widget().setAutoFillBackground(False)
    elif isinstance(widget, QScrollBar) and not hasattr(widget, 'handle'):  # 裸原生滚动条
        widget.setStyleSheet(scroll_style())
        _register_mode_widget(widget, 'native_scrollbar')


# ---------------------------------------------------------------------------
# 运行期兜底：应用级 Show 钩子
def _skin_window_page(window):
    """透明圆角弹窗弹开时补页面级皮肤（字体族 + 透明背景）。"""
    if window.property('studioPageSkinned'):
        return
    window.setProperty('studioPageSkinned', True)
    skin_page(window, opaque_window=False)


class _SkinShowFilter(QObject):
    """U9：应用级 Show 钩子。

    散点 ``style_controls`` 退役后，运行期新建的控件（弹窗、列表动态行）
    不再由页面主动套皮，改由本钩子在控件「第一次可见」时补一次
    :func:`skin_control`。只处理被 show 的 widget 自身——每个子控件各自
    都有 Show 事件，因此不需要递归遍历，单次开销是常数级。
    """

    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.Show and isinstance(obj, QWidget):
                if (isinstance(obj, QDialog) and obj.isWindow()
                        and obj.testAttribute(Qt.WA_TranslucentBackground)):
                    _skin_window_page(obj)
                skin_control(obj)
        except (RuntimeError, AttributeError):
            pass  # C++ 侧已析构：跳过
        return False


def install_skin_filter():
    """安装一次应用级 Show 套皮钩子；幂等，重复调用不会叠加过滤器。"""
    app = QApplication.instance()
    if app is None or getattr(app, '_studioSkinFilter', None) is not None:
        return getattr(app, '_studioSkinFilter', None) if app is not None else None
    filter_object = _SkinShowFilter(app)
    app._studioSkinFilter = filter_object
    app.installEventFilter(filter_object)
    return filter_object
