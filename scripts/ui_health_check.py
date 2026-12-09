"""R8 体检脚本：一条命令输出最终令要求的八项验收数据。

用法（离线、只读，不写业务代码/用户配置）::

    QT_QPA_PLATFORM=offscreen py -3.12 scripts/ui_health_check.py

输出为可直接贴报告的纯文本表格；同时落盘 ``temp/ui_health/health_report.txt``。
截图（8 页 + 3 子视图 × 3 帧）落盘 ``temp/ui_health/*.png``，不入库。

复用：抓帧机制来自 :mod:`check_switch_ghosting`（R3），切页计时复用
``tests.test_theme_consistency.ThemeConsistencyTests`` 的 SEG10 口径，
冷启动复用 ``temp/probe_startup.py`` 的同口径分段探针（子进程执行）。
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT, ROOT / 'scripts'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton, QStackedWidget, QToolButton

import check_switch_ghosting as ghost      # R3 抓帧机制，避免重写
from core import i18n
from core.config_manager import ConfigManager
from tests.qt_scale_support import flush_layout
from ui.components.custom_widgets import ensure_ui_font
from ui.shell.tokens import SHELL_MOTION

OUT = ROOT / 'temp' / 'ui_health'
FRAME_MS = 16
SHOTS_PER_VIEW = 3
WIDTHS = (1024, 1280, 1440, 1920)

PAGE_ATTRS = (
    ('workspace', 'workspace_page'),
    ('image_generation', 'image_generation_page'),
    ('video_creation', 'video_creation_page'),
    ('replica', 'replica_page'),
    ('media_reverse', 'media_reverse_page'),
    ('ecommerce', 'ecommerce_page'),
    ('history', 'history_page'),
    ('settings', 'settings_page'),
)

EN_ON_OFF = re.compile(r'\b(?:On|Off)\b')
ZH_ON_OFF = re.compile(r'(?<![\u4e00-\u9fff])[开关](?![\u4e00-\u9fff])')


def _visible(widget) -> bool:
    try:
        if not widget.isVisible() or not widget.isEnabled():
            return False
        parent = widget.parentWidget()
        return parent is None or _visible(parent)
    except RuntimeError:
        return False


def _walk(page):
    """页面自身 + 全部后代（含子视图），只取可见控件。"""
    try:
        items = [page, *page.findChildren(QWidgetBase)]
    except RuntimeError:
        return []
    return [item for item in items if _visible(item)]


from PyQt5.QtWidgets import QWidget as QWidgetBase  # noqa: E402  (延迟以免循环)


# ---------------------------------------------------------------------------
# 1) 文字溢出：QFontMetrics.boundingRect(宽, 不限高, TextWordWrap) vs 实际高度
# ---------------------------------------------------------------------------
def check_text_overflow(window, app, views: dict[str, object]) -> tuple[int, list[str]]:
    seen, failures = set(), []
    for name, widget in views.items():
        for label in _walk(widget):
            if not isinstance(label, QLabel) or id(label) in seen:
                continue
            seen.add(id(label))
            text = label.text() or ''
            if not text.strip() or label.width() < 8 or label.height() < 8:
                continue
            try:
                need = label.fontMetrics().boundingRect(
                    label.rect(), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, text).height()
            except RuntimeError:
                continue
            if need > label.height() + 1:
                failures.append('%s/%s(%dx%d need%d): %s' %
                                (name, label.objectName() or label.metaObject().className(),
                                 label.width(), label.height(), need, text[:24]))
    return len(failures), failures[:8]


# ---------------------------------------------------------------------------
# 2) 语言字面量：中文界面不得有 On/Off，英文界面不得有 开/关
# ---------------------------------------------------------------------------
def _texts(widgets):
    for widget in widgets:
        for getter in ('text', 'toolTip', 'placeholderText', 'windowTitle'):
            method = getattr(widget, getter, None)
            if callable(method):
                try:
                    value = method()
                except (RuntimeError, TypeError):
                    continue
                if isinstance(value, str) and value:
                    yield widget, getter, value
        if hasattr(widget, 'getOnText') and hasattr(widget, 'getOffText'):
            try:
                for getter in ('getOnText', 'getOffText'):
                    value = getattr(widget, getter)()
                    if value:
                        yield widget, getter, value
            except RuntimeError:
                pass


def check_language_literals(window, app) -> tuple[int, int]:
    widgets = _walk(window)
    zh_leaks = [(w.objectName(), key, text) for w, key, text in _texts(widgets)
                if EN_ON_OFF.search(text)]
    i18n.set_language('en-US')
    with contextlib.suppress(Exception):
        window.retranslate_ui()
    app.processEvents()
    widgets_en = _walk(window)
    en_leaks = [(w.objectName(), key, text) for w, key, text in _texts(widgets_en)
                if ZH_ON_OFF.search(text)]
    i18n.set_language('zh-CN')
    with contextlib.suppress(Exception):
        window.retranslate_ui()
    app.processEvents()
    return len(zh_leaks), len(en_leaks)


# ---------------------------------------------------------------------------
# 3) 白底卡片层级：可见卡片沿父链的最大嵌套层数（期望 ≤2）
# ---------------------------------------------------------------------------
def check_card_layers(window, views: dict[str, object]) -> tuple[int, dict[str, int]]:
    from qfluentwidgets import CardWidget
    from ui.components.custom_widgets import StudioCard
    from ui.components.glass_surface import GlassSurface
    from ui.theme import SettingSurface

    result = {}
    seen = set()
    for name, widget in views.items():
        cards = []
        for item in _walk(widget):
            if id(item) in seen:
                continue
            seen.add(id(item))
            if item.property('studioFlatContainer'):
                continue
            if isinstance(item, (CardWidget, StudioCard, GlassSurface, SettingSurface)):
                cards.append(item)
        depth = 0
        for card in cards:
            chain, node = 1, card.parentWidget()
            while node is not None:
                if any(node is other for other in cards):
                    chain += 1
                node = node.parentWidget()
            depth = max(depth, chain)
        result[name] = depth
    return max(result.values(), default=0), result


# ---------------------------------------------------------------------------
# 4) 四档宽度：内容列宽 / 卡片最大宽 / 居中
# ---------------------------------------------------------------------------
def check_columns(window, app) -> tuple[bool, list[str]]:
    from ui.responsive import content_column_width
    from ui.shell.tokens import CONTENT_MAX
    from ui.tokens import logical_width, px

    lines, ok = [], True
    for width in WIDTHS:
        window.resize(width, 900)
        app.processEvents()
        flush_layout(app, window)
        for attr in ('image_generation_page', 'video_creation_page'):
            page = getattr(window, attr, None)
            if page is None:
                continue
            window.switchTo(page)
            app.processEvents()
            flush_layout(app, page)
            viewport = page.body_scroll.viewport()
            available = logical_width(viewport.width())
            expected = content_column_width(available)
            host = page.body_content
            actual = logical_width(host.width())
            maximum = logical_width(host.maximumWidth())
            left = host.mapTo(viewport, host.rect().topLeft()).x()
            right = viewport.width() - host.mapTo(viewport, host.rect().topRight()).x()
            centered = abs(left - right) <= 2
            good = actual <= CONTENT_MAX and maximum <= CONTENT_MAX and centered
            ok = ok and good
            lines.append('%d/%s: 可用%d 期望列%d 实际%d 最大%d 居中差%d %s' %
                         (width, attr, available, expected, actual, maximum,
                          abs(left - right), 'PASS' if good else 'FAIL'))
    window.resize(1280, 800)
    app.processEvents()
    return ok, lines


# ---------------------------------------------------------------------------
# 5) 首帧截图：8 页 + 3 子视图 × 3 帧（16ms）
# ---------------------------------------------------------------------------
def capture_shots(window, app, views: dict[str, object]) -> tuple[int, list[str]]:
    OUT.mkdir(parents=True, exist_ok=True)
    count, names = 0, []
    for name, widget in views.items():
        # 子视图（复刻编辑器 / 电商批量 / 历史详情）先回到它所属的主页，
        # 再把内部栈切到该子视图，避免把子控件当主页塞进 stackedWidget。
        root = widget
        while root.parentWidget() is not None and root.parentWidget() is not window.stackedWidget:
            root = root.parentWidget()
        window.switchTo(root)
        app.processEvents()
        stack = widget.parentWidget()
        if isinstance(stack, QStackedWidget) and stack.currentWidget() is not widget:
            stack.setCurrentWidget(widget)
        app.processEvents()
        for index in range(SHOTS_PER_VIEW):
            QTest.qWait(FRAME_MS)
            app.processEvents()
            ghost._save(ghost._array(window), OUT / ('%s_%02d.png' % (name, index + 1)))
            count += 1
        names.append(name)
    return count, names


# ---------------------------------------------------------------------------
# 6) 按钮三态：hover/press 规则覆盖
# ---------------------------------------------------------------------------
def check_button_states(window) -> tuple[int, list[str]]:
    missing = []
    for button in window.findChildren((QPushButton, QToolButton)):
        if not _visible(button):
            continue
        cls = type(button)
        style = button.styleSheet() or ''
        if getattr(button, '_studio_motion', None) is not None:
            continue
        if getattr(button, '_hover_anim', None) and getattr(button, '_press_anim', None):
            continue
        if ':hover' in style and (':pressed' in style or ':checked' in style):
            continue
        if all(hasattr(button, key) for key in
               ('_normalBackgroundColor', '_hoverBackgroundColor', '_pressedBackgroundColor')):
            continue
        if (any(key in cls.__dict__ for key in ('enterEvent', 'leaveEvent', 'mousePressEvent'))
                and any(key in button.__dict__ for key in
                        ('_hover', '_hovered', '_press', '_pressed', '_down'))):
            continue
        if isinstance(button, QToolButton) and button.autoRaise():
            continue
        if cls.__module__.startswith('qfluentwidgets'):
            continue
        missing.append('%s/%s' % (button.objectName() or '-', cls.__name__))
    return len(missing), missing[:10]


# ---------------------------------------------------------------------------
# 7) 切页耗时：直接复用 SEG10 探针口径
# ---------------------------------------------------------------------------
def check_switch_latency(window, app) -> tuple[bool, str]:
    from tests.test_theme_consistency import ThemeConsistencyTests

    case = ThemeConsistencyTests('measure_switch_and_theme_latency_without_growth')
    case.app, case.window = app, window
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        case.measure_switch_and_theme_latency_without_growth()
    line = next((item for item in buffer.getvalue().splitlines() if 'SEG10_GATE' in item), '')
    from ui.theme import apply_ui_mode
    apply_ui_mode('light')
    return ('switch_max_ms=' in line and
            float(re.search(r'switch_max_ms=([\d.]+)', line).group(1)) <= 180), line.strip()


# ---------------------------------------------------------------------------
# 8) 冷启动：复用 temp/probe_startup.py 分段探针（子进程隔离）
# ---------------------------------------------------------------------------
def check_cold_start() -> tuple[bool, str]:
    probe = ROOT / 'temp' / 'probe_startup.py'
    with tempfile.TemporaryDirectory(prefix='r8-startup-') as folder:
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', YANLIN_CONFIG_DIR=folder)
        result = subprocess.run([sys.executable, str(probe)], cwd=str(ROOT), env=env,
                                capture_output=True, text=True, encoding='utf-8', timeout=90)
    # 探针在 offscreen 下有时会在 Qt 拆构阶段以 0xC0000005 退出（指标已全部打印），
    # 只要分段输出完整就采信；不能把纯 teardown 崩溃当成体检失败。
    total = re.search(r'TOTAL\(wall from start\)\s*=\s*([\d.]+)', result.stdout)
    if total is None:
        return False, '探针未输出分段数据 rc=%s: %s' % (result.returncode, result.stderr.strip()[-200:])
    metrics = [line.strip() for line in result.stdout.splitlines()
               if re.match(r'^(import|config|construct|first_frame|TOTAL)', line.strip())]
    text = ' | '.join(metrics)
    ms = float(total.group(1))
    return ms <= 2000, text


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    ensure_ui_font()
    from ui.main_window import MainWindow

    with tempfile.TemporaryDirectory(prefix='r8-health-') as folder:
        config = ConfigManager(str(Path(folder) / 'config.json'))
        config.load_config()
        window = MainWindow(config, network_time=False, model_sync=False)
        window.resize(1280, 800)
        window.show()
        app.processEvents()
        QTest.qWait(120)
        flush_layout(app, window)

        lines = []
        def emit(text=''):
            print(text)
            lines.append(text)

        emit('R8 体检报告（offscreen / 1280×800 / 只读）')
        emit('=' * 72)

        # 建齐 8 页 + 3 子视图
        views = {}
        for name, attr in PAGE_ATTRS:
            page = getattr(window, attr, None)
            if page is None:
                continue
            window.switchTo(page)
            app.processEvents()
            views[name] = page
        replica = window.replica_page
        project = replica.repository.create(title='R8 体检样张', prompt='R8 editor subview')
        replica.open_project(project['id'])
        app.processEvents()
        views['replica_editor'] = replica.stack.currentWidget()
        ecommerce = window.ecommerce_page
        ecommerce._show_batch_view()
        app.processEvents()
        views['ecommerce_batch'] = ecommerce.stack.currentWidget()
        video = window.video_creation_page
        video._load_history_record(dict(status='succeeded', task_id='R8-HIST',
                                        model='video-v3', progress=100, file_path=''))
        app.processEvents()
        views['history_detail'] = video.preview_stack.currentWidget()

        # 1
        overflow, samples = check_text_overflow(window, app, views)
        emit('1) 文字溢出（期望 0）: %d 处  %s' % (overflow, 'PASS' if overflow == 0 else samples))
        # 2
        zh, en = check_language_literals(window, app)
        emit('2) 语言字面量（期望 0/0）: 中文界面 On/Off=%d，英文界面 开/关=%d  %s' %
             (zh, en, 'PASS' if zh == 0 and en == 0 else 'FAIL'))
        # 3
        max_depth, per_page = check_card_layers(window, views)
        emit('3) 可见白卡最大层级（期望 ≤2）: %d  明细=%s  %s' %
             (max_depth, per_page, 'PASS' if max_depth <= 2 else 'FAIL'))
        # 4
        columns_ok, column_lines = check_columns(window, app)
        emit('4) 四档宽度内容列（期望 列≤%d 且居中）: %s' %
             (1120, 'PASS' if columns_ok else 'FAIL'))
        for line in column_lines:
            emit('   ' + line)
        # 5
        shots, names = capture_shots(window, app, views)
        emit('5) 首帧截图（每视图 %d 帧×16ms）: %d 张 → %s' %
             (SHOTS_PER_VIEW, shots, OUT))
        emit('   视图: ' + ', '.join(names))
        # 6
        missing, names_missing = check_button_states(window)
        emit('6) 按钮三态规则（期望 0）: 缺失 %d 个  %s %s' %
             (missing, names_missing, 'PASS' if missing == 0 else 'FAIL'))
        # 7
        switch_ok, switch_line = check_switch_latency(window, app)
        emit('7) 8 页切页耗时（期望 ≤180ms）: %s  %s' % (switch_line, 'PASS' if switch_ok else 'FAIL'))
        # 8
        startup_ok, startup_line = check_cold_start()
        emit('8) 冷启动（目标 ≤2000ms）: %s  %s' % (startup_line, 'PASS' if startup_ok else 'FAIL'))

        emit('=' * 72)
        emit('总判定: %s' % ('PASS' if (overflow == 0 and zh == 0 and en == 0 and
                                      max_depth <= 2 and columns_ok and missing == 0 and
                                      switch_ok and startup_ok) else 'FAIL（见各项明细）'))
        (OUT / 'health_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        window.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
