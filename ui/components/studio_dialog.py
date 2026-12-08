"""统一弹窗外壳：surface.floating 材质（20 圆角）+ 自绘标题头（标题 + 关闭），全应用共用。

QFramelessWidgets 自带的对话框标题栏没有标题文字且在 Windows 10 上是直角，
这里统一接管：隐藏系统标题栏、绘制圆角窗口、提供可拖拽的标题行。

U7-a：外壳与悬浮岛（surface.floating）统一——圆角取 token 20、窗口外留白 16px
承载 32px 模糊环带、内容区为 16 圆角 GlassSurface 内容卡、标题 18px、按钮高 32。
"""

from PyQt5 import sip
from PyQt5.QtCore import Qt, QRectF, QObject
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget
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
        self.body_layout = QVBoxLayout(self.body)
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
