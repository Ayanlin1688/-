"""采集整壳 UI 的真实 offscreen 截图：四档尺寸 × 明暗双主题 × 缩放 × 侧栏双态 × 6 个页面。

独立于历史 capture_screenshots.py：按 (主题, 尺寸, 页面) 三重循环，
输出 screenshots/shell/shell_<page>_<W>x<H>_<theme>.png，并自校验 PNG IHDR
像素尺寸。使用隔离的合成 fixture，绝不触碰真实 config.json / history.sqlite3。

用法（必须用装有 PyQt5 的 Python 3.12.8）：
    QT_QPA_PLATFORM=offscreen "/c/Users/Administrator/AppData/Local/Programs/Python/Python312/python" \
        -X utf8 scripts/capture_shell_screens.py
可选 --pages workspace,replica,mediaReverse,videoCreation,imageGeneration,settings,history
可选 --scale 1.25/1.5：在创建 MainWindow 前设置界面缩放（写入合成 fixture 的 appearance.ui_scale）
可选 --sidebar collapsed/expanded：只拍侧栏双态对比图（自动禁用响应式自动收起并固定宽度）
可选 --sizes 1000x680,1024x700,1280x800,1680x1050 / --themes light,dark：筛选输出档位

F1 完整矩阵 = 4 档尺寸 × 2 主题 × 2 侧栏态 × 3 缩放（100%/125%/150%）。
低缩放（100%）不产生后缀，125%/150% 追加 _s125/_s150，侧栏态追加 _sidebar_collapsed/expanded。
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "screenshots" / "shell"
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QEventLoop, QTimer
from PyQt5.QtWidgets import QApplication, QStackedWidget
from qfluentwidgets import Theme, setTheme, setThemeColor
from PyQt5.QtGui import QColor

from ui.components.custom_widgets import ensure_ui_font
from ui.main_window import MainWindow
from ui.scaling import SCALE_CHOICES, apply_interface_scale
from ui.theme import apply_ui_mode
from ui.tokens import interface_scale
from core.config_manager import ConfigManager
from scripts.screenshot_fixture import make_fixture

SIZES = [(1000, 680), (1024, 700), (1280, 800), (1680, 1050)]
THEMES = ("light", "dark")
PAGE_NAMES = {
    "workspace": "workspacePage",
    "replica": "replicaPage",
    "mediaReverse": "mediaReversePage",
    "videoCreation": "videoCreationPage",
    "imageGeneration": "imageGenerationPage",
    "settings": "settingsPage",
    "history": "historyPage",
    "ecommerce": "ecommercePage",
}
DEFAULT_PAGES = ("workspace", "replica", "mediaReverse", "videoCreation", "imageGeneration", "settings")


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


def png_size(path: Path):
    with open(path, "rb") as handle:
        head = handle.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", head[16:24])


def ensure_current(window, widget, timeout_ms: int = 800) -> bool:
    """等待栈页真正切到位（防动画/时序导致的错页截图）。"""
    stack = getattr(window, "stackedWidget", None)
    if not isinstance(stack, QStackedWidget):
        return True
    elapsed = 0
    step = 40
    while elapsed <= timeout_ms:
        if stack.currentWidget() is widget:
            return True
        wait(step)
        elapsed += step
    return stack.currentWidget() is widget


def grab_retry(window, path: Path, width: int, height: int, attempts: int = 3):
    """截图并校验 IHDR；失败时加长等待重试，返回 (实际尺寸, 尝试次数)。"""
    actual = None
    for attempt in range(1, attempts + 1):
        window.grab().save(str(path), "PNG")
        actual = png_size(path)
        if actual == (width, height):
            return actual, attempt
        wait(120 + 100 * attempt)
    return actual, attempts


def switch_page(window, widget):
    """优先 MainWindow.switchTo，降级到 stackedWidget.setCurrentWidget。"""
    try:
        window.switchTo(widget)
        return
    except Exception:
        pass
    stack = getattr(window, "stackedWidget", None)
    if isinstance(stack, QStackedWidget):
        stack.setCurrentWidget(widget)


def parse_sizes(text: str):
    sizes = []
    for item in text.split(","):
        item = item.strip().lower()
        if not item:
            continue
        width, height = item.split("x", 1)
        sizes.append((int(width), int(height)))
    return sizes or list(SIZES)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", default=",".join(DEFAULT_PAGES))
    parser.add_argument("--settings-pane", default="",
                        help="可选：将设置页切到指定分组（如 overview / appearance / api）后再截图")
    parser.add_argument("--scale", default="",
                        help=f"可选界面缩放：{','.join(SCALE_CHOICES)}；空字符串为默认")
    parser.add_argument("--sidebar", default="", choices=("", "collapsed", "expanded"),
                        help="可选：collapsed/expanded 侧栏双态对比图")
    parser.add_argument("--sizes", default=",".join(f"{w}x{h}" for w, h in SIZES))
    parser.add_argument("--themes", default=",".join(THEMES))
    args = parser.parse_args()
    scale = args.scale.strip()
    if scale and scale not in SCALE_CHOICES:
        parser.error(f"--scale 必须是 {SCALE_CHOICES} 之一或空字符串")
    if scale == "auto" or scale == "1.0":
        scale = ""  # 与默认 100% 行为等价，不产生额外后缀
    sizes = parse_sizes(args.sizes)
    themes = tuple(t.strip() for t in args.themes.split(",") if t.strip()) or THEMES
    pages = [p.strip() for p in args.pages.split(",") if p.strip()]
    suffix = ""
    if scale:
        suffix += "_s%03d" % int(round(float(scale) * 100))
    if args.sidebar:
        suffix += f"_sidebar_{args.sidebar}"
    OUT.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication([])
    ensure_ui_font()

    temp = tempfile.TemporaryDirectory()
    config, tasks = make_fixture(temp.name)
    if scale:
        config.config.setdefault("appearance", {})["ui_scale"] = scale
        factors = apply_interface_scale(app, app.primaryScreen(), scale)
        print(f"缩放设置：ui_scale={scale}，scaler={getattr(app, '_interface_scaler', None).scale}，"
              f"z={factors['z']}，dpi={factors['dpi']}")
    window = MainWindow(config, network_time=False)
    responsive_callback = None
    if args.sidebar:
        responsive = getattr(window, "_responsive_resize", None)
        if responsive is not None:
            responsive_callback = responsive.callback
            responsive.callback = lambda: None
            responsive.timer.stop()
            responsive._guard_timer.stop()
    for timer_name in ("schedule_timer",):
        timer = getattr(window, timer_name, None)
        if timer is not None:
            timer.stop()
    settings_timer = getattr(getattr(window, "settings_page", None), "pool_timer", None)
    if settings_timer is not None:
        settings_timer.stop()
    window.setWindowTitle("LIN AIGC · 本地合成截图（非真实生成结果）")
    window.show()
    if scale:
        # MainWindow 构造期会把 appearance.ui_scale 重置为 auto；show 后重新写入并生效。
        config.config.setdefault("appearance", {})["ui_scale"] = scale
        window._apply_interface_scale()
        wait(260)
        factors = getattr(window, "_interface_factors", {})
        print(f"缩放已生效：ui_scale={config.config['appearance']['ui_scale']}，"
              f"scaler={getattr(app, '_interface_scaler', None).scale}，z={factors.get('z')}，"
              f"tokens={interface_scale()}")

    produced = []
    skipped = []
    retried = []
    try:
        for theme in themes:
            apply_ui_mode(theme)
            setTheme(Theme.LIGHT if theme == "light" else Theme.DARK, save=False)
            setThemeColor(QColor(materials_accent()), save=False)
            wait(160)
            for width, height in sizes:
                window.resize(width, height)
                wait(220)
                if args.sidebar:
                    sidebar = window._shell_sidebar
                    sidebar.set_expanded(args.sidebar == "expanded")
                    sidebar.setFixedWidth(sidebar.width_hint())
                    sidebar.update()
                    window.layout().activate()
                    window.update()
                    wait(140)
                    print(f"侧栏状态：{args.sidebar} → expanded={sidebar.is_expanded()}，"
                          f"width={sidebar.width()}，width_hint={sidebar.width_hint()}")
                for page_key in pages:
                    object_name = PAGE_NAMES.get(page_key)
                    widget = None
                    stack = getattr(window, "stackedWidget", None)
                    if object_name and stack is not None:
                        for index in range(stack.count()):
                            candidate = stack.widget(index)
                            if candidate is not None and candidate.objectName() == object_name:
                                widget = candidate
                                break
                    if widget is None:
                        skipped.append(f"{theme}/{width}x{height}/{page_key}: 未找到页面 {object_name}")
                        continue
                    switch_page(window, widget)
                    if not ensure_current(window, widget):
                        skipped.append(f"{theme}/{width}x{height}/{page_key}: 切换未到位")
                        continue
                    if page_key == "settings" and args.settings_pane:
                        try:
                            window.settings_page._switch_page(args.settings_pane)
                        except Exception as exc:
                            skipped.append(f"{args.settings_pane}: 设置分组切换失败 {exc}")
                    wait(110)
                    name = f"shell_{page_key}_{width}x{height}_{theme}{suffix}.png"
                    path = OUT / name
                    actual, attempts = grab_retry(window, path, width, height)
                    if attempts > 1:
                        retried.append(f"{name}: 第 {attempts} 次重试后到位")
                    if actual != (width, height):
                        skipped.append(f"{name}: 实际像素 {actual}，请求 {width}x{height}")
                    produced.append((name, actual, path.stat().st_size))
    finally:
        if responsive_callback is not None:
            window._responsive_resize.callback = responsive_callback
        window.close()
        temp.cleanup()

    print(f"截图完成：{len(produced)} 张，跳过 {len(skipped)} 项，重试后到位 {len(retried)} 项")
    for name, actual, size_bytes in produced:
        dims = f"{actual[0]}x{actual[1]}" if actual else "尺寸校验失败"
        print(f"  {name}: {dims}，{size_bytes} 字节")
    for note in retried:
        print("  [重试]", note)
    for reason in skipped:
        print("  [跳过]", reason)
    return 0 if not skipped else 1


def materials_accent() -> str:
    from ui import materials
    accent = materials.palette().get("accent")
    if isinstance(accent, str):
        return accent
    return "#409eff"


if __name__ == "__main__":
    raise SystemExit(main())
