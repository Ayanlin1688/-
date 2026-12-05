"""采集整壳 UI 的真实 offscreen 截图：双档尺寸 × 明暗双主题 × 6 个页面。

独立于历史 capture_screenshots.py：按 (主题, 尺寸, 页面) 三重循环，
输出 screenshots/shell/shell_<page>_<W>x<H>_<theme>.png，并自校验 PNG IHDR
像素尺寸。使用隔离的合成 fixture，绝不触碰真实 config.json / history.sqlite3。

用法（必须用装有 PyQt5 的 Python 3.12.8）：
    QT_QPA_PLATFORM=offscreen "/c/Users/Administrator/AppData/Local/Programs/Python/Python312/python" \
        -X utf8 scripts/capture_shell_screens.py
可选 --pages workspace,replica,mediaReverse,videoCreation,imageGeneration,settings,history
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
from ui.theme import apply_ui_mode
from core.config_manager import ConfigManager
from scripts.screenshot_fixture import make_fixture

SIZES = [(1024, 700), (1680, 1050)]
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", default=",".join(DEFAULT_PAGES))
    parser.add_argument("--settings-pane", default="",
                        help="可选：将设置页切到指定分组（如 overview / appearance / api）后再截图")
    args = parser.parse_args()
    pages = [p.strip() for p in args.pages.split(",") if p.strip()]
    OUT.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication([])
    ensure_ui_font()

    temp = tempfile.TemporaryDirectory()
    config, tasks = make_fixture(temp.name)
    window = MainWindow(config, network_time=False)
    for timer_name in ("schedule_timer",):
        timer = getattr(window, timer_name, None)
        if timer is not None:
            timer.stop()
    settings_timer = getattr(getattr(window, "settings_page", None), "pool_timer", None)
    if settings_timer is not None:
        settings_timer.stop()
    window.setWindowTitle("LIN AIGC · 本地合成截图（非真实生成结果）")
    window.show()

    produced = []
    skipped = []
    try:
        for theme in THEMES:
            apply_ui_mode(theme)
            setTheme(Theme.LIGHT if theme == "light" else Theme.DARK, save=False)
            setThemeColor(QColor(materials_accent()), save=False)
            wait(160)
            for width, height in SIZES:
                window.resize(width, height)
                wait(220)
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
                    if page_key == "settings" and args.settings_pane:
                        try:
                            window.settings_page._switch_page(args.settings_pane)
                        except Exception as exc:
                            skipped.append(f"{args.settings_pane}: 设置分组切换失败 {exc}")
                    wait(90)
                    name = f"shell_{page_key}_{width}x{height}_{theme}.png"
                    path = OUT / name
                    window.grab().save(str(path), "PNG")
                    actual = png_size(path)
                    if actual != (width, height):
                        skipped.append(f"{name}: 实际像素 {actual}，请求 {width}x{height}")
                    produced.append((name, actual))
    finally:
        window.close()
        temp.cleanup()

    print(f"截图完成：{len(produced)} 张，跳过 {len(skipped)} 项")
    for name, actual in produced:
        print(f"  {name}: {actual[0]}x{actual[1]}" if actual else f"  {name}: 尺寸校验失败")
    for reason in skipped:
        print("  [跳过]", reason)
    return 0


def materials_accent() -> str:
    from ui import materials
    accent = materials.palette().get("accent")
    if isinstance(accent, str):
        return accent
    return "#409eff"


if __name__ == "__main__":
    raise SystemExit(main())
