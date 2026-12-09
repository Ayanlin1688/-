"""统一弹窗外壳：surface.floating 材质（20 圆角）+ 自绘标题头（标题 + 关闭），全应用共用。

QFramelessWidgets 自带的对话框标题栏没有标题文字且在 Windows 10 上是直角，
这里统一接管：隐藏系统标题栏、绘制圆角窗口、提供可拖拽的标题行。

U7-a：外壳与悬浮岛（surface.floating）统一——圆角取 token 20、窗口外留白 16px
承载 32px 模糊环带、内容区为 16 圆角 GlassSurface 内容卡、标题 18px、按钮高 32。
"""

from PyQt5 import sip
from PyQt5.QtCore import (
    QPauseAnimation, QPoint, QParallelAnimationGroup, QPropertyAnimation, QRectF,
    QSequentialAnimationGroup, Qt, QObject,
)
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QGraphicsOpacityEffect, QHBoxLayout, QPushButton, QVBoxLayout, QWidget,
)
from qfluentwidgets import (
    CaptionLabel, FluentIcon as FIF, StrongBodyLabel, TransparentToolButton,
)
from core.i18n import register_retranslate, translate_text, tr
from .a11y import fill_accessible_names
from ..i18n_helpers import retranslate_tree
from ..tokens import px

WINDOW_RADIUS = 20  # surface.floating radius
WINDOW_MARGIN = 16  # 承载 paint_floating_blur 的 32px 环带（外圈被窗边裁切属预期）
BODY_RADIUS = 16  # surface.card 内容卡圆角
HEADER_HEIGHT = 48
CONTROL_MIN_HEIGHT = 32
CONTROL_MIN_WIDTH = 72


def is_dialog_alive(dialog):
    return dialog is not None and (not isinstance(dialog, QObject) or not sip.isdeleted(dialog))


def safe_delete_dialog(dialog):
    """由所有者安排一次销毁，兼容已失效或已安排销毁的弹窗。"""
    try:
        if not is_dialog_alive(dialog) or getattr(dialog, '_studio_delete_pending', False) is True:
            return False
        dialog.deleteLater()
        dialog._studio_delete_pending = True
        return True
    except RuntimeError:
        return False


def dialog_label(text='', size=13, color='#F4F5F7', bold=False):
    """轻量标签（弹窗内使用，避免与 workspace_surface 形成循环依赖）。"""
    from ..materials import map_text_color, register_label
    widget = StrongBodyLabel(text) if bold else CaptionLabel(text)
    font = widget.font()
    font.setPixelSize(size)
    font.setBold(bold)
    widget.setFont(font)
    display = map_text_color(color)
    name = display.name() if isinstance(display, QColor) else str(display)
    widget.setTextColor(QColor(name), QColor(name))
    widget.setStyleSheet(f'background:transparent; color:{name};')
    register_label(widget, color)
    return widget


class DialogHeader(QWidget):
    """弹窗标题行：标题 + 关闭按钮，整行可拖拽窗口。"""

    def __init__(self, dialog, title='', parent=None):
        super().__init__(dialog if parent is None else parent)
        self.dialog = dialog
        self._title_source = title
        self._drag_offset = None
        self.setFixedHeight(px(HEADER_HEIGHT))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(16), 0, px(10), 0)
        layout.setSpacing(10)
        self.title_label = dialog_label(title, 18, '#F4F5F7', True)
        layout.addWidget(self.title_label)
        layout.addStretch(1)
        self.close_button = TransparentToolButton(FIF.CLOSE)
        self.close_button.setFixedSize(px(32), px(32))
        self.close_button.setToolTip(tr('关闭（Esc）'))
        self.close_button.setAccessibleName(tr('关闭'))
        self.close_button.clicked.connect(self.dialog.reject)
        layout.addWidget(self.close_button)

    def retranslate_ui(self):
        translated = translate_text(self._title_source)
        if translated:
            self.title_label.setText(translated)
        self.close_button.setToolTip(tr('关闭（Esc）'))
        self.close_button.setAccessibleName(tr('关闭'))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self.dialog.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.dialog.move(event.globalPos() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class StudioDialogBase:
    """Mixin：给 qframelesswindow.FramelessDialog 注入统一的圆角外壳与标题头。

    使用方式：
        from qframelesswindow import FramelessDialog
        class MyDialog(StudioDialogBase, FramelessDialog): ...
    构造完成后调用 self._build_studio_shell(title)。
    """

    def _build_studio_shell(self, title=''):
        from PyQt5.QtWidgets import QDialog
        if not isinstance(self, QDialog):
            return
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self._window_margin = WINDOW_MARGIN
        self._window_radius = WINDOW_RADIUS
        stock = getattr(self, 'titleBar', None)
        if stock is not None:
            stock.hide()
            stock.setFixedHeight(0)
        shell = QVBoxLayout(self)
        margin = px(WINDOW_MARGIN)
        shell.setContentsMargins(margin, margin, margin, margin)
        shell.setSpacing(0)
        self.header = DialogHeader(self, title)
        shell.addWidget(self.header)
        # U7-a：内容区改用 GlassSurface 内容卡（16 圆角 + 1px 高光，无折射/无外阴影），
        # 与 surface.card 同语言；局部导入避免包初始化环。
        from .glass_surface import GlassSurface
        self.body = GlassSurface(radius=BODY_RADIUS, elevated=False, refraction=False)
        self.body.setObjectName('studioDialogBody')
        shell.addWidget(self.body, 1)
        # M1 进场动效的作用面：内容层。玻璃卡（body）自身的填充/圆角/描边、
        # 以及窗口 paintEvent 画的 32px 模糊环带都留在内容层之外，
        # 动画期间它们从第一帧起就是实心的（玻璃质感不会跟着半透明）。
        self.body_content = QWidget(self.body)
        self.body_content.setObjectName('studioDialogContent')
        body_host = QVBoxLayout(self.body)
        body_host.setContentsMargins(0, 0, 0, 0)
        body_host.setSpacing(0)
        body_host.addWidget(self.body_content)
        self.body_layout = QVBoxLayout(self.body_content)
        self.body_layout.setContentsMargins(16, 2, 16, 14)
        self.body_layout.setSpacing(14)

    def _normalize_dialog_controls(self):
        """U7-a：把弹窗内按钮归一到 32px 高（纯文字按钮补 72px 宽）。

        幂等：只在首次显示时执行一次。不重排布局、不改文案、不动已有更大规格
        （例如恢复弹窗的 34/36px 按钮）。
        """
        if getattr(self, '_studio_controls_normalized', False):
            return
        self._studio_controls_normalized = True
        min_height, min_width = px(CONTROL_MIN_HEIGHT), px(CONTROL_MIN_WIDTH)
        for button in self.findChildren(QPushButton):
            try:
                if button.minimumHeight() < min_height:
                    button.setMinimumHeight(min_height)
                plain_text = bool(button.text().strip()) and button.icon().isNull()
                if plain_text and button.minimumWidth() < min_width:
                    button.setMinimumWidth(min_width)
            except RuntimeError:
                continue

    def showEvent(self, event):
        super().showEvent(event)
        self._normalize_dialog_controls()
        # U8：所有 StudioDialog 子类弹开即补可访问名（幂等，不重排 U7-a 外壳）。
        fill_accessible_names(self)
        # M1：弹窗进场（淡入 + 上移 m1_offset）。只做进场，关闭不做退场——
        # ``safe_delete_dialog`` 走 deleteLater，退场动画会挡住销毁，风险大于收益。
        self._play_enter_motion()

    # -- M1 进场动效 ---------------------------------------------------------
    def _play_enter_motion(self):
        """M1 弹窗进场：内容层淡入 + 上移 ``m1_offset``，标题行错开 ``m1_stagger`` 淡入。

        作用面选择的理由（三条都是硬约束）：
        * 不对整窗加 ``QGraphicsOpacityEffect``——``WA_TranslucentBackground`` +
          ``paint_floating_blur`` 的环带会一起变半透明，玻璃质感在动画期间崩掉；
        * 也不对 ``self.body`` 本身加 effect——``tests/test_u7a_dialogs.py`` 在显示
          后 220ms 断言 ``body.graphicsEffect() is None``，而淡入要 240ms；
        * 位移同样只给内容层：滑玻璃卡会让卡在静止的环带里错位 16px。

        内容层的淡入与位移在 **并行动画组** 里（串行的总时长会变成 48+240+240）；
        位移归零时（减弱动效）整段不建。减弱动效下 ``stagger`` 也归零，
        只留 ``fade()`` 给出的 ≤120ms 淡入。
        """
        from .. import motion_presets
        if getattr(self, '_studio_enter_played', False):
            return
        self._studio_enter_played = True
        layer = getattr(self, 'body_content', None)
        header = getattr(self, 'header', None)
        if layer is None or header is None:
            return
        self._clear_enter_motion()

        curve = motion_presets.easing('m1_easing')
        fade_ms = motion_presets.fade('m1_duration')
        slide_ms = motion_presets.duration('m1_duration')
        stagger_ms = motion_presets.duration('m1_stagger')
        # showEvent 里布局请求可能还没处理完；先激活，再取布局原值并起位移，
        # 否则 LayoutRequest 会在动画中途把 pos 抢回原点。
        self.body.layout().activate()
        self._enter_home = QPoint(layer.pos())

        # 第一项（主项）：内容层淡入 + 上移，二者并行，总时长 = m1_duration。
        self._enter_body_effect = QGraphicsOpacityEffect(layer)
        self._enter_body_effect.setOpacity(0.0)
        layer.setGraphicsEffect(self._enter_body_effect)
        fade = QPropertyAnimation(self._enter_body_effect, b'opacity', self)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setDuration(fade_ms)
        fade.setEasingCurve(curve)

        content = QParallelAnimationGroup(self)
        content.addAnimation(fade)
        if slide_ms > 0:
            offset = px(int(motion_presets.token('m1_offset')))
            start_pos = self._enter_home + QPoint(0, offset)
            layer.move(start_pos)
            slide = QPropertyAnimation(layer, b'pos', self)
            slide.setStartValue(start_pos)
            slide.setEndValue(self._enter_home)
            slide.setDuration(slide_ms)
            slide.setEasingCurve(curve)
            content.addAnimation(slide)
        content.finished.connect(self._on_enter_finished)
        self._enter_group = content
        content.start()

        # 第二项：标题行晚 ``m1_stagger`` 淡入（不位移，免得标题和环带错位）。
        # 暂停单独放在串行的标题组里，内容组不会因此被拖长。
        self._enter_head_effect = QGraphicsOpacityEffect(header)
        self._enter_head_effect.setOpacity(0.0)
        header.setGraphicsEffect(self._enter_head_effect)
        head = QPropertyAnimation(self._enter_head_effect, b'opacity', self)
        head.setStartValue(0.0)
        head.setEndValue(1.0)
        head.setDuration(fade_ms)
        head.setEasingCurve(curve)
        head_group = QSequentialAnimationGroup(self)
        head_group.addAnimation(QPauseAnimation(stagger_ms, head_group))
        head_group.addAnimation(head)
        head_group.finished.connect(self._on_enter_head_finished)
        self._enter_head_group = head_group
        head_group.start()

    def _on_enter_head_finished(self):
        anim = self.sender()
        if anim is not getattr(self, '_enter_head_group', None):
            return
        self._enter_head_group = None
        effect = getattr(self, '_enter_head_effect', None)
        self._enter_head_effect = None
        header = getattr(self, 'header', None)
        if header is not None:
            try:
                header.setGraphicsEffect(None)
            except RuntimeError:
                pass
        if effect is not None:
            try:
                effect.deleteLater()
            except RuntimeError:
                pass
        if anim is not None:
            anim.deleteLater()

    def _on_enter_finished(self):
        anim = self.sender()
        if anim is not getattr(self, '_enter_group', None):
            return
        self._enter_group = None
        effect = getattr(self, '_enter_body_effect', None)
        self._enter_body_effect = None
        layer = getattr(self, 'body_content', None)
        if layer is not None:
            try:
                layer.setGraphicsEffect(None)
                # 位移必须复位到布局原值，否则后续 resize 会带着偏移重排。
                layer.move(getattr(self, '_enter_home', QPoint(0, 0)))
            except RuntimeError:
                pass
        if effect is not None:
            try:
                effect.deleteLater()
            except RuntimeError:
                pass
        if anim is not None:
            anim.deleteLater()

    def _clear_enter_motion(self):
        """停掉进场动画、摘掉 opacity effect、把内容层挪回布局原点（幂等）。"""
        for name in ('_enter_group', '_enter_head_group'):
            anim = getattr(self, name, None)
            if anim is not None:
                try:
                    anim.stop()
                    anim.deleteLater()
                except RuntimeError:
                    pass
                setattr(self, name, None)
        for effect_name in ('_enter_head_effect', '_enter_body_effect'):
            effect = getattr(self, effect_name, None)
            setattr(self, effect_name, None)
            if effect is not None:
                try:
                    effect.deleteLater()
                except RuntimeError:
                    pass
        for widget in (getattr(self, 'header', None), getattr(self, 'body_content', None)):
            if widget is not None:
                try:
                    widget.setGraphicsEffect(None)
                except RuntimeError:
                    pass
        layer = getattr(self, 'body_content', None)
        if layer is not None:
            try:
                layer.move(getattr(self, '_enter_home', QPoint(0, 0)))
            except RuntimeError:
                pass

    def set_title(self, text):
        self.header.title_label.setText(text)

    def retranslate_ui(self):
        """语言总线回调：重翻弹窗内所有静态文案与标题头（子类可覆写追加动态文案）。"""
        retranslate_tree(self)
        header = getattr(self, 'header', None)
        handler = getattr(header, 'retranslate_ui', None)
        if callable(handler):
            try:
                handler()
            except Exception:
                pass
        # U8：语言切换时刷新弹窗内自动命名的 accName。
        fill_accessible_names(self)

    def paintEvent(self, event):
        """surface.floating 绘制链（顺序与 glass_surface 的 floating 分支一致）。"""
        from ..materials import (
            floating_fill, paint_floating_blur, paint_floating_inner_reflect,
            paint_floating_thickness, surface_border,
        )
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        margin, radius = px(WINDOW_MARGIN), px(WINDOW_RADIUS)
        rect = QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        # 先画外圈模糊环带（落在 margin 内；超出窗口的部分被窗边裁掉属预期）。
        paint_floating_blur(painter, rect, path)
        painter.save()
        painter.setClipPath(path)
        painter.fillPath(path, floating_fill())
        paint_floating_inner_reflect(painter, rect, path)
        paint_floating_thickness(painter, rect)
        painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(surface_border(0, elevated=True), 1))
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), radius, radius)


def make_studio_dialog_class():
    """返回可实例化的统一弹窗基类（组合 qframelesswindow.FramelessDialog）。"""
    from qframelesswindow import FramelessDialog

    class StudioDialog(StudioDialogBase, FramelessDialog):
        def __init__(self, parent=None, title=''):
            super().__init__(parent)
            self._build_studio_shell(title)
            # 弹窗通常在使用中途打开：登记语言总线，切换语言时同步重翻。
            register_retranslate(self)

    return StudioDialog


StudioDialog = make_studio_dialog_class()
