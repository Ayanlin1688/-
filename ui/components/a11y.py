"""U8：可访问名中央扫描。

遍历 root 子树内的 QAbstractButton 与 QComboBox，accessibleName 为空时按
text() -> toolTip() -> currentText()/objectName() 顺序取名。只补空缺，
不覆盖已显式命名的控件；自动取名的控件打上 _a11yAutoName 标记，再次调用时
刷新（语言切换后文案重翻，accName 跟随更新）。幂等，可重复调用。
"""
from PyQt5.QtCore import QEvent, QObject, Qt
from PyQt5.QtWidgets import QAbstractButton, QComboBox, QDialog, QMainWindow, QApplication, QWidget

from core.i18n import tr

AUTO_FLAG = '_a11yAutoName'

# SwitchButton 的 On/Off 文案不是控件语义，不能拿来当可访问名。
_SWITCH_UNITS = {'On', 'Off', '开', '关'}


def _derive_name(widget):
    """按 text -> toolTip -> currentText 顺序取可用名，最后兜底 objectName。"""
    for getter in ('text', 'toolTip', 'currentText'):
        try:
            method = getattr(widget, getter, None)
            if callable(method):
                value = (method() or '').strip()
                if value:
                    return value
        except RuntimeError:
            return ''
    try:
        return (widget.objectName() or '').strip()
    except RuntimeError:
        return ''


def _fallback_name(widget):
    """库控件的语义名：无 text/tooltip 的 Indicator 与滚动条 ArrowButton。

    Indicator 是 SwitchButton 的实际可点区域，按所属开关的标签/提示取名；
    ArrowButton 是滚动条两端翻页键，按滚动方向取名。
    """
    cls = widget.__class__.__name__
    if cls == 'Indicator':
        parent = widget.parentWidget()
        if parent is not None:
            label = getattr(parent, 'label', None)
            text = (label.text() if hasattr(label, 'text') else '').strip()
            if text and text not in _SWITCH_UNITS and text not in (tr('On'), tr('Off')):
                return text
            tip = (parent.toolTip() or '').strip()
            if tip:
                return tip.replace(';', '；').split('；')[0].strip()
        return tr('开关')
    if cls == 'ArrowButton':
        groove = widget.parentWidget()
        bar = groove.parentWidget() if groove is not None else None
        try:
            vertical = bar.orientation() == Qt.Vertical
        except Exception:
            vertical = True
        try:
            upward = groove.upButton is widget
        except Exception:
            upward = True
        if vertical:
            return tr('向上翻页') if upward else tr('向下翻页')
        return tr('向左翻页') if upward else tr('向右翻页')
    return ''


def fill_accessible_names(root):
    """补齐 root 子树内的可访问名；返回本次写入的数量（诊断用）。

    调用点：MainWindow.showEvent / 语言切换 retranslate 链尾、
    StudioDialogBase.showEvent（弹窗弹开即补名）。幂等。
    """
    if root is None:
        return 0
    count = 0
    for widget in root.findChildren(QWidget):
        if not isinstance(widget, (QAbstractButton, QComboBox)):
            continue
        try:
            current = (widget.accessibleName() or '').strip()
        except RuntimeError:
            continue
        auto = bool(widget.property(AUTO_FLAG))
        if current and not auto:
            continue  # 已显式命名的控件不覆盖
        name = _derive_name(widget) or _fallback_name(widget)
        if not name:
            continue  # 无 text/tooltip/objectName 来源的控件保持空缺，由逐条处理覆盖
        if name != current:
            widget.setAccessibleName(name)
            count += 1
        widget.setProperty(AUTO_FLAG, True)
    return count


class _A11yShowFilter(QObject):
    """U8：非 StudioDialog 弹窗（QDialog / FramelessDialog）弹开时补名。

    部分历史弹窗没有接入 StudioDialogBase.showEvent；应用级 Show 钩子兜底，
    只对顶层对话框/主窗口生效，不改任何弹窗自身的构造代码。
    """

    def eventFilter(self, obj, event):
        try:
            if (event.type() == QEvent.Show and isinstance(obj, (QDialog, QMainWindow))
                    and obj.isWindow()):
                fill_accessible_names(obj)
        except RuntimeError:
            pass
        return False


def install_a11y_filter():
    """安装一次应用级补名钩子；语言切换时刷新所有可见顶层窗口。幂等。"""
    app = QApplication.instance()
    if app is None or getattr(app, '_studioA11yFilter', None) is not None:
        return
    filter_object = _A11yShowFilter(app)
    app._studioA11yFilter = filter_object
    app.installEventFilter(filter_object)
    try:
        from core.i18n import language_bus

        def refresh_all(_code):
            for window in QApplication.topLevelWidgets():
                if isinstance(window, (QDialog, QMainWindow)) and window.isVisible():
                    fill_accessible_names(window)

        language_bus().language_changed.connect(refresh_all)
    except Exception:
        pass
    return filter_object
