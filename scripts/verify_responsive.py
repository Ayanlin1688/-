"""Step D 响应式实测：四档尺寸 × 三档缩放，输出可贴的 PASS/FAIL 原文。

运行：
  QT_QPA_PLATFORM=offscreen "C:/Users/Administrator/AppData/Local/Programs/Python/Python312/python.exe" -X utf8 scripts/verify_responsive.py

只使用 scripts/screenshot_fixture.make_fixture 的合成数据；不读写真实配置/历史。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt5 import sip
from PyQt5.QtCore import QEventLoop, QPoint, QRect, QTimer
from PyQt5.QtGui import QColor, QPalette
from PyQt5.QtWidgets import (QAbstractButton, QAbstractScrollArea, QAbstractSlider,
                             QAbstractSpinBox, QApplication, QComboBox, QLabel,
                             QPushButton, QToolButton, QWidget)

from qfluentwidgets import Theme, setTheme

from scripts.screenshot_fixture import make_fixture
from ui import materials, tokens
from ui.components.glass_surface import GlassActionBar, GlassSurface
from ui.main_window import MainWindow
from ui.tokens import logical_width

SIZES = ((1000, 680), (1024, 700), (1280, 800), (1680, 1050))
SCALES = (("100%", "1.0"), ("125%", "1.25"), ("150%", "1.5"))
NARROW_LOGICAL_WIDTH = 1160
TOL = 2
REPORT = ROOT / "scripts" / "responsive_report.txt"

LINES: list[str] = []
FAILURES: list[str] = []
PASSED = 0
TOTAL = 0


def say(line: str = "") -> None:
    print(line)
    LINES.append(line)


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def record(tag: str, name: str, ok: bool, detail: str) -> None:
    global PASSED, TOTAL
    TOTAL += 1
    if ok:
        PASSED += 1
    say(f"[{'PASS' if ok else 'FAIL'}] {tag} {name} :: {detail}")
    if not ok:
        FAILURES.append(f"{tag} {name} :: {detail}")


def global_rect(widget: QWidget) -> QRect:
    return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())


def is_ancestor(a: QWidget, b: QWidget) -> bool:
    return a is b or a.isAncestorOf(b) or b.isAncestorOf(a)


def effective_visible(widget: QWidget, window: QWidget) -> bool:
    """可见且未被任一滚动视口完全滚出屏幕。"""
    if widget is None or not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
        return False
    rect = global_rect(widget)
    parent = widget.parentWidget()
    while isinstance(parent, QWidget) and parent is not None:
        if isinstance(parent, QAbstractScrollArea) and not rect.intersects(global_rect(parent.viewport())):
            return False
        if parent is window:
            break
        parent = parent.parentWidget()
    return True


def key_widgets(window: QWidget) -> list[tuple[str, QWidget]]:
    widgets: list[tuple[str, QWidget]] = []
    seen: set[int] = set()

    def add(label: str, widget: QWidget | None, require_effective: bool = True) -> None:
        if widget is None or id(widget) in seen:
            return
        if not effective_visible(widget, window) if require_effective else not widget.isVisible():
            return
        seen.add(id(widget))
        widgets.append((label, widget))

    add("sideBar", getattr(window, "_shell_sidebar", None))
    add("titleBar", getattr(window, "_shell_titlebar", None))
    add("contentHost", getattr(window, "_shell_host", None))
    stack = getattr(window, "stackedWidget", None)
    current = getattr(stack, "currentWidget", None)
    add("currentPage", current() if callable(current) else None)
    for widget in window.findChildren(QWidget):
        if not effective_visible(widget, window):
            continue
        if isinstance(widget, GlassActionBar):
            add(f"GlassActionBar#{widget.objectName() or id(widget)}", widget)
        elif isinstance(widget, GlassSurface):
            add(f"GlassSurface#{widget.objectName() or id(widget)}", widget)
    return widgets


def widget_path(widget: QWidget) -> str:
    parts: list[str] = []
    current: QWidget | None = widget
    for _ in range(5):
        if current is None:
            break
        name = type(current).__name__ + (f"#{current.objectName()}" if current.objectName() else "")
        parts.append(name)
        current = current.parentWidget()
    return " < ".join(parts)


def check_scrollbars(window: QWidget, tag: str) -> None:
    """只看根级横向溢出；内部表格滚动与隐藏栈页的最小宽度不计入。"""
    bad: list[str] = []
    if isinstance(window, QAbstractScrollArea):
        bar = window.horizontalScrollBar()
        if bar is not None and bar.isVisible() and bar.maximum() > 0:
            bad.append(f"window 横向滚动条 max={bar.maximum()}")

    layout = window.layout()
    root_minimum = layout.minimumSize().width() if layout is not None else window.minimumWidth()
    root_hint = layout.sizeHint().width() if layout is not None else window.sizeHint().width()

    stack = getattr(window, "stackedWidget", None)
    current = getattr(stack, "currentWidget", None)
    current = current() if callable(current) else None
    host = getattr(window, "_shell_host", None)
    host_layout = host.layout() if host is not None else None
    host_margins = host_layout.contentsMargins() if host_layout is not None else None
    card = getattr(host, "card", None)
    card_layout = getattr(host, "_card_layout", None)
    card_margins = card_layout.contentsMargins() if card_layout is not None else None
    content_available = content_required = None
    if isinstance(host, QWidget) and host.isVisible() and current is not None and host_margins is not None:
        content_available = host.width() - host_margins.left() - host_margins.right()
        if card is not None and card_margins is not None:
            content_available -= card_margins.left() + card_margins.right()
        content_required = current.minimumSizeHint().width()
        if content_required > content_available + TOL:
            bad.append(f"当前页 minimumSizeHint.width={content_required} > 内容可用宽度={content_available}")
    elif root_minimum > window.width() + TOL:
        bad.append(f"根 layout minimumSize.width={root_minimum} > 可用宽度={window.width()}")

    record(tag, "01_无横向滚动条", not bad,
           f"根级诊断 minimumSize={root_minimum} sizeHint={root_hint} 可用={window.width()}；"
           f"可见内容 required={content_required} available={content_available}；"
           f"已排除内部表格/隐藏栈页；横向溢出={bad or '无'}")


def check_overlap(window: QWidget, tag: str) -> None:
    widgets = key_widgets(window)
    bad: list[str] = []
    for i, (label_a, a) in enumerate(widgets):
        for label_b, b in widgets[i + 1:]:
            if is_ancestor(a, b):
                continue
            inter = global_rect(a).intersected(global_rect(b))
            if inter.width() > TOL and inter.height() > TOL:
                bad.append(f"{label_a}×{label_b}={inter.width()}x{inter.height()}")
    record(tag, "02_无重叠", not bad,
           f"关键控件 {len(widgets)} 个；兄弟层级交集={bad or '无'}")


def check_clipping(window: QWidget, tag: str) -> None:
    wr = global_rect(window)
    widgets = key_widgets(window)
    bad: list[str] = []
    for label, widget in widgets:
        r = global_rect(widget)
        if (r.left() < wr.left() - TOL or r.top() < wr.top() - TOL
                or r.right() > wr.right() + TOL or r.bottom() > wr.bottom() + TOL):
            bad.append(f"{label}{r.getRect()} 超出 window{wr.getRect()}")
    record(tag, "03_无裁切", not bad,
           f"关键控件 {len(widgets)} 个；越界={bad or '无'}")


def check_sidebar(window: QWidget, tag: str) -> None:
    sidebar = getattr(window, "_shell_sidebar", None)
    if sidebar is None:
        record(tag, "04_侧栏自动收起", False, "缺少 window._shell_sidebar")
        return
    narrow = logical_width(window.width()) < NARROW_LOGICAL_WIDTH
    # 先强制展开，再调用真实响应式函数，验证窄档确实会自动收起。
    sidebar.set_expanded(True)
    wait(120)
    window._apply_responsive_window()
    wait(320)
    measured = sidebar.width()
    expected_collapsed = tokens.px(64)
    expected_expanded = tokens.px(240)
    detail = (f"window.width={window.width()} logical={logical_width(window.width()):.1f} "
              f"判档=logical<{NARROW_LOGICAL_WIDTH} narrow={narrow} "
              f"expanded={sidebar.is_expanded()} width={measured} "
              f"期望收起={expected_collapsed} 展开={expected_expanded}")
    if narrow:
        ok = (not sidebar.is_expanded()) and abs(measured - expected_collapsed) <= TOL
        # 额外证明宽档容量存在：手动展开后量测，再恢复响应式收起。
        sidebar.set_expanded(True)
        wait(320)
        manual = sidebar.width()
        detail += f"; 手动展开 width={manual}"
        window._apply_responsive_window()
        wait(120)
        if abs(manual - expected_expanded) > TOL:
            ok = False
            detail += " (手动展开宽度不符)"
    else:
        ok = sidebar.is_expanded() and abs(measured - expected_expanded) <= TOL
    record(tag, "04_侧栏自动收起", ok, detail)


def check_settings_stack(window: QWidget, tag: str) -> None:
    settings = getattr(window, "settings_page", None)
    rail = getattr(settings, "rail_scroll", None)
    card = getattr(settings, "appearance_group", None)
    if settings is None or rail is None or card is None:
        record(tag, "05_设置页窄屏堆叠", False, "缺少 settings_page / rail_scroll / appearance_group")
        return
    window.switchTo(settings)
    settings._switch_page("appearance", highlight=True)
    wait(320)
    r_rail, r_card = global_rect(rail), global_rect(card)
    narrow = logical_width(window.width()) < NARROW_LOGICAL_WIDTH
    vertical = r_rail.bottom() + TOL <= r_card.top()
    horizontal = r_rail.right() + TOL <= r_card.left() and r_rail.top() < r_card.bottom()
    ok = vertical if narrow else horizontal
    relation = "上下堆叠" if vertical else ("左右并排" if horizontal else "未分离/重叠")
    record(tag, "05_设置页窄屏堆叠", ok,
           f"logical={logical_width(window.width()):.1f} narrow={narrow} 实测={relation} "
           f"rail{r_rail.getRect()} card{r_card.getRect()}")


def _is_internal_button_decoration(button: QWidget, window: QWidget) -> bool:
    """排除滚动条箭头、Switch 滑块等复合控件内部子按钮，保留顶层可交互按钮。"""
    if not isinstance(button, QAbstractButton):
        return True
    identity = f"{type(button).__name__} {button.objectName()}".lower()
    if any(token in identity for token in ("indicator", "arrowbutton", "scrollbar", "groove")):
        return True
    current = button.parentWidget()
    while isinstance(current, QWidget) and current is not window:
        if isinstance(current, (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QComboBox)):
            return True
        identity = f"{type(current).__name__} {current.objectName()}".lower()
        if any(token in identity for token in ("switchbutton", "scrollbar", "groove", "indicator")):
            return True
        current = current.parentWidget()
    return False


def check_hit_areas(window: QWidget, tag: str) -> None:
    bad: list[str] = []
    checked = 0
    excluded = 0
    for button in window.findChildren(QAbstractButton):
        if not effective_visible(button, window):
            continue
        if _is_internal_button_decoration(button, window):
            excluded += 1
            continue
        checked += 1
        if button.width() < 28 or button.height() < 28:
            bad.append(f"{widget_path(button)}={button.width()}x{button.height()}")
    record(tag, "06_热区≥28px", not bad,
           f"顶层可交互按钮 {checked} 个（排除内部装饰 {excluded} 个）；不足28px={bad or '无'}")


def _linear(channel: int) -> float:
    value = channel / 255.0
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _luminance(color: QColor) -> float:
    return 0.2126 * _linear(color.red()) + 0.7152 * _linear(color.green()) + 0.0722 * _linear(color.blue())


def check_contrast(window: QWidget, tag: str) -> None:
    settings = getattr(window, "settings_page", None)
    card = getattr(settings, "appearance_group", None)
    label = None
    if card is not None:
        for candidate in card.findChildren(QLabel):
            if candidate.isVisible() and candidate.text().strip():
                label = candidate
                break
    if label is None:
        label = settings if settings is not None else window
    theme = materials.palette()
    fg = QColor(theme.get("text1", "#0F172A"))
    bg = QColor(theme.get("bg1", "#F5F7FA"))
    l1, l2 = _luminance(fg), _luminance(bg)
    ratio = (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)
    ok = ratio >= 4.5
    qt_fg = label.palette().color(QPalette.WindowText).name()
    qt_bg = label.palette().color(QPalette.Window).name()
    record(tag, "07_正文对比度≥4.5", ok,
           f"主题palette 前景text1={fg.name()} 背景bg1={bg.name()} 对比度={ratio:.2f}:1 "
           f"主题={materials.THEME_ID}；Qt QPalette=({qt_fg}/{qt_bg})")


def stop_timers(window: MainWindow) -> None:
    for name in ("schedule_timer", "_auto_scale_resize", "_close_timer"):
        timer = getattr(window, name, None)
        if timer is not None:
            timer.stop()
    settings = getattr(window, "settings_page", None)
    for name in ("pool_timer", "_model_sync_timer"):
        timer = getattr(settings, name, None)
        if timer is not None:
            timer.stop()


def reset_scaler(app: QApplication) -> None:
    scaler = getattr(app, "_interface_scaler", None)
    if scaler is not None and not sip.isdeleted(scaler):
        scaler.dispose()
    tokens.set_interface_scale(1.0)


def run_scale(app: QApplication, label: str, value: str) -> None:
    say(f"===== 缩放 {label} (ui_scale={value}) =====")
    temp = tempfile.TemporaryDirectory(prefix="verify_responsive_")
    window: MainWindow | None = None
    try:
        config, _tasks = make_fixture(temp.name)
        config.config.setdefault("appearance", {})["ui_scale"] = "1.0"
        window = MainWindow(config, network_time=False, model_sync=False)
        stop_timers(window)
        window.show()
        wait(200)
        stop_timers(window)
        config.config["appearance"]["ui_scale"] = value
        window._apply_interface_scale()
        wait(400)
        stop_timers(window)
        factors = getattr(window, "_interface_factors", {})
        say(f"缩放实况: dpi={factors.get('dpi')} z={factors.get('z')} total={factors.get('total')} "
            f"tokens.px(64)={tokens.px(64)} tokens.px(240)={tokens.px(240)}")

        for width, height in SIZES:
            tag = f"{label} {width}x{height}"
            say(f"---- {tag} ----")
            window.resize(width, height)
            wait(420)
            stop_timers(window)
            stack = getattr(window, "stackedWidget", None)
            workspace = None
            if stack is not None:
                for index in range(stack.count()):
                    candidate = stack.widget(index)
                    if candidate is not None and candidate.objectName() == "workspacePage":
                        workspace = candidate
                        break
            if workspace is not None:
                window.switchTo(workspace)
            wait(180)
            stop_timers(window)
            say(f"实测窗口: {window.width()}x{window.height()}")
            check_scrollbars(window, tag)
            check_overlap(window, tag)
            check_clipping(window, tag)
            check_sidebar(window, tag)
            check_settings_stack(window, tag)
            check_hit_areas(window, tag)
            check_contrast(window, tag)
    finally:
        if window is not None:
            stop_timers(window)
            window.close()
            wait(80)
        reset_scaler(app)
        temp.cleanup()


def main() -> int:
    app = QApplication.instance() or QApplication([])
    setTheme(Theme.LIGHT, save=False)
    say("Step D 响应式实测：1000x680 / 1024x700 / 1280x800 / 1680x1050 × 100% / 125% / 150%")
    try:
        for label, value in SCALES:
            run_scale(app, label, value)
    finally:
        say(f"===== 汇总：{PASSED}/{TOTAL} 检查通过 =====")
        if FAILURES:
            say("FAIL 清单：")
            for failure in FAILURES:
                say(f"  - {failure}")
        REPORT.write_text("\n".join(LINES) + "\n", encoding="utf-8")
        say(f"报告文件：{REPORT}")
    return 0 if not FAILURES else 1


if __name__ == "__main__":
    raise SystemExit(main())
