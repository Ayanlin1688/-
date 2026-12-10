"""v3.8.11 视觉对称清单（工单「交付与验收」第 1 条）。

一条命令在 offscreen 下把 8 个页面铺到 1449×876，输出五类清单：

1. 同级控件左右留白差 > INSET_TOL(2px)
2. 徽章与文字/按钮矩形相交
3. 下拉宽 < COMBO_MIN_W(140)（模型 160）
4. 文本宽 > 控件可用宽（elide / tooltip 兜底除外）
5. 选中前后按钮数量变化

用法::

    QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 scripts/ui_symmetry_check.py
    QT_QPA_PLATFORM=offscreen py -3.12 -X utf8 scripts/ui_symmetry_check.py --json

说明：本脚本是**静态辅助**，抓不到自绘卡片/表格的像素缺陷（如整行高饱和
蓝、自绘徽章覆盖），不为了凑清单而误报；最终验收以人工截图与页面单测为准。
测试可复用稳定入口 :func:`run_checks(app, window) -> dict`。
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT, ROOT / 'scripts'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from PyQt5.QtCore import QPoint, QRect  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (QAbstractButton, QApplication, QComboBox,  # noqa: E402
                             QLabel, QWidget)

from tests.qt_scale_support import flush_layout  # noqa: E402
from ui import tokens  # noqa: E402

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

CHECKS = (
    ('inset_mismatch', '同级控件左右留白差 >2px'),
    ('badge_text_overlap', '徽章与文字/按钮矩形相交'),
    ('narrow_combo', '下拉宽 <140（模型 160）'),
    ('text_overflow', '文本宽 > 控件可用宽（elide 除外）'),
    ('selection_button_count', '选中前后按钮数量变化'),
)


# ---------------------------------------------------------------------------
# 通用工具
# ---------------------------------------------------------------------------
def _visible(widget) -> bool:
    try:
        if not widget.isVisible() or not widget.isEnabled():
            return False
        parent = widget.parentWidget()
        return parent is None or _visible(parent)
    except RuntimeError:
        return False


def _walk(page) -> list:
    """页面自身 + 后代，只取可见控件；已析构控件跳过。"""
    try:
        widgets = [page, *page.findChildren(QWidget)]
    except RuntimeError:
        return []
    return [widget for widget in widgets if _visible(widget)]


def _name(widget) -> str:
    try:
        return widget.objectName() or type(widget).__name__
    except RuntimeError:
        return '<deleted>'


def _id(page_name: str, widget) -> str:
    return '%s/%s' % (page_name, _name(widget))


def _global_rect(widget) -> QRect:
    top_left = widget.mapToGlobal(QPoint(0, 0))
    return QRect(top_left, widget.size())


# ---------------------------------------------------------------------------
# 1) 同级控件左右留白
# ---------------------------------------------------------------------------
def _check_insets(pages) -> list:
    rows, tol = [], tokens.METRICS['INSET_TOL']
    for page_name, page in pages:
        seen = set()
        for parent in _walk(page):
            layout = parent.layout()
            if layout is None or id(parent) in seen:
                continue
            margins = layout.contentsMargins()
            left, right = margins.left(), margins.right()
            # 只对「卡片/容器的对称内距」做判定；拉伸型布局（0 留白或超大
            # 留白）不是本项语义，跳过以免误报。
            if 0 <= left <= 64 and 0 <= right <= 64 and abs(left - right) > tol:
                seen.add(id(parent))
                rows.append('%s: 布局留白 左%d / 右%d（差 %d > %d）'
                            % (_id(page_name, parent), left, right,
                               abs(left - right), tol))
                continue
            # 同级（同一布局、同一行）控件的左右留白差；只取布局直接管理的
            # 控件，避免把视口/装饰性等非布局子控件误算成同级。
            children = [layout.itemAt(index).widget()
                        for index in range(layout.count())]
            children = [child for child in children
                        if child is not None and _visible(child)]
            if len(children) < 2:
                continue
            contents = parent.contentsRect()
            center_y = sum(child.geometry().center().y() for child in children) / len(children)
            row = [child for child in children
                   if abs(child.geometry().center().y() - center_y) <= 4]
            if len(row) < 2:
                continue
            left = min(child.geometry().left() for child in row) - contents.left()
            right = contents.right() - max(child.geometry().right() for child in row)
            if 0 <= left <= 64 and 0 <= right <= 64 and abs(left - right) > tol:
                seen.add(id(parent))
                rows.append('%s: 同级控件留白 左%d / 右%d（差 %d > %d）'
                            % (_id(page_name, parent), left, right,
                               abs(left - right), tol))
    return rows


# ---------------------------------------------------------------------------
# 2) 徽章与文字/按钮相交
# ---------------------------------------------------------------------------
def _is_badge(widget) -> bool:
    try:
        if widget.property('badgeKind'):
            return True
        name = _name(widget).lower()
        return 'badge' in name or '徽章' in name
    except RuntimeError:
        return False


def _check_badge_overlap(pages) -> list:
    rows = []
    for page_name, page in pages:
        widgets = _walk(page)
        badges = [widget for widget in widgets if _is_badge(widget)]
        others = [widget for widget in widgets
                  if isinstance(widget, (QLabel, QAbstractButton))
                  and not _is_badge(widget)
                  and (widget.text() or '').strip()]
        for badge in badges:
            badge_rect = _global_rect(badge)
            for other in others + [w for w in badges if w is not badge]:
                if other is badge or badge.isAncestorOf(other) or other.isAncestorOf(badge):
                    continue
                if badge_rect.intersects(_global_rect(other)):
                    rows.append('%s ∩ %s: 徽章「%s」与「%s」矩形相交'
                                % (_id(page_name, badge), _id(page_name, other),
                                   (badge.text() or '').strip()[:12],
                                   (other.text() or '').strip()[:12]))
    return rows


# ---------------------------------------------------------------------------
# 3) 下拉最小宽
# ---------------------------------------------------------------------------
def _check_narrow_combo(pages) -> list:
    rows = []
    for page_name, page in pages:
        for combo in _walk(page):
            if not isinstance(combo, QComboBox):
                continue
            parts = [combo.objectName(), combo.toolTip()]
            if hasattr(combo, 'placeholderText'):
                parts.append(combo.placeholderText())
            parts.extend(str(combo.itemText(i)) for i in range(min(combo.count(), 4)))
            hint = ' '.join(parts).lower()
            need = (tokens.METRICS['COMBO_MIN_W_MODEL']
                    if 'model' in hint or '模型' in hint
                    else tokens.METRICS['COMBO_MIN_W'])
            minimum = combo.minimumWidth()
            probe = min(combo.width(), minimum or combo.width())
            if probe < need:
                rows.append('%s: 宽 %d < %d（minWidth=%d）'
                            % (_id(page_name, combo), probe, need, minimum))
    return rows


# ---------------------------------------------------------------------------
# 4) 文字溢出（elide / tooltip 兜底除外）
# ---------------------------------------------------------------------------
def _check_text_overflow(pages) -> list:
    rows = []
    for page_name, page in pages:
        for label in _walk(page):
            if not isinstance(label, QLabel):
                continue
            text = (label.text() or '').strip()
            if not text or label.wordWrap() or '…' in text or '...' in text:
                continue
            tooltip = label.toolTip() or ''
            if tooltip and len(tooltip) >= len(text) and text in tooltip:
                continue  # 已有 elide + tooltip 全文兜底
            margins = label.contentsMargins()
            available = label.width() - margins.left() - margins.right()
            if available < 16:
                continue
            metrics = label.fontMetrics()
            needed = (metrics.horizontalAdvance(text) if hasattr(metrics, 'horizontalAdvance')
                      else metrics.width(text))
            if needed > available + 1:
                rows.append('%s: 文本宽 %d > 可用宽 %d：「%s」'
                            % (_id(page_name, label), needed, available, text[:24]))
    return rows


# ---------------------------------------------------------------------------
# 5) 选中前后按钮数量
# ---------------------------------------------------------------------------
def _buttons(widget) -> list:
    return widget.findChildren(QAbstractButton)


def _button_signature(widget) -> list:
    return [(type(button).__name__, button.objectName(), button.text(),
             bool(button.isVisible()), bool(button.isEnabled()))
            for button in _buttons(widget)]


def _check_selection_buttons(pages) -> list:
    rows = []
    for page_name, page in pages:
        for widget in _walk(page):
            setter = getattr(widget, 'setChecked', None)
            getter = getattr(widget, 'isChecked', None)
            if not callable(setter) or not callable(getter):
                continue
            name = _name(widget).lower()
            if not any(hint in name for hint in ('card', 'row', 'item', 'task', '卡', '行')):
                continue
            if not _buttons(widget):
                continue
            before = _button_signature(widget)
            original = bool(getter())
            # 屏蔽信号，避免静态扫描触发业务删除/网络副作用。
            widget.blockSignals(True)
            try:
                setter(True)
                after = _button_signature(widget)
            finally:
                setter(original)
                widget.blockSignals(False)
            if before != after:
                rows.append('%s: 选中前 %d 个按钮，选中后 %d 个（集合变化）'
                            % (_id(page_name, widget), len(before), len(after)))
    return rows


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def run_checks(app, window, page_attrs=PAGE_ATTRS) -> dict:
    """扫描窗口内 8 个页面，返回五类清单（值为字符串列表）。

    返回结构::

        {
          'inset_mismatch': [...], 'badge_text_overlap': [...],
          'narrow_combo': [...], 'text_overflow': [...],
          'selection_button_count': [...],
          'pages': ['workspace', ...],
          'totals': {key: count, ..., 'all': sum},
        }
    """
    pages = []
    for page_name, attr in page_attrs:
        page = getattr(window, attr, None)
        if page is None:
            # 懒页未构建时属性可能尚未挂到窗口上，退回稳定占位容器，
            # 保证 8 个页面都进入清单（构建失败也不影响其它页扫描）。
            resolve = getattr(window, '_page_for_key', None)
            if callable(resolve):
                try:
                    page = resolve(page_name)
                except Exception:
                    page = None
        if page is None:
            continue
        try:
            window.switchTo(page)
        except Exception:
            pass
        app.processEvents()
        try:
            flush_layout(app, page)
        except AssertionError:
            app.processEvents()  # 个别页面有常驻动画时保留当前几何，继续扫描
        pages.append((page_name, page))

    result = {
        'inset_mismatch': _check_insets(pages),
        'badge_text_overlap': _check_badge_overlap(pages),
        'narrow_combo': _check_narrow_combo(pages),
        'text_overflow': _check_text_overflow(pages),
        'selection_button_count': _check_selection_buttons(pages),
        'pages': [name for name, _ in pages],
    }
    result['totals'] = {key: len(result[key]) for key, _ in CHECKS}
    result['totals']['all'] = sum(result['totals'].values())
    return result


def format_report(result: dict) -> str:
    """把 run_checks() 的结果转成人类可读清单 + 每行计数 + 总计。"""
    lines = [
        'v3.8.11 视觉对称清单（offscreen / 1449×876 / %d 页）' % len(result.get('pages', [])),
        '=' * 72,
    ]
    for index, (key, title) in enumerate(CHECKS, 1):
        items = result.get(key, [])
        lines.append('%d) %s: %d 条' % (index, title, len(items)))
        lines.extend('   - %s' % item for item in items)
        if not items:
            lines.append('   - （无）')
    total = result.get('totals', {}).get('all', 0)
    parts = ['%s=%d' % (title, len(result.get(key, []))) for key, title in CHECKS]
    lines.append('-' * 72)
    lines.append('总计: %d 条（%s）' % (total, ' / '.join(parts)))
    return '\n'.join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='v3.8.11 五类视觉对称清单')
    parser.add_argument('--json', action='store_true', help='输出结构化 JSON')
    args = parser.parse_args(argv)

    app = QApplication.instance() or QApplication([])
    # qfluentwidgets 导入时会向 stdout 打推广横幅；--json 模式下改道到 stderr，
    # 保证 stdout 是可直接 json.load 的纯结构化结果。
    with contextlib.redirect_stdout(sys.stderr) if args.json else contextlib.nullcontext():
        from core.config_manager import ConfigManager
        from ui.components.custom_widgets import ensure_ui_font
        from ui.main_window import MainWindow

        ensure_ui_font()
        with tempfile.TemporaryDirectory(prefix='v3811-symmetry-') as folder:
            config = ConfigManager(str(Path(folder) / 'config.json'))
            config.load_config()
            window = MainWindow(config, network_time=False, model_sync=False)
            window.resize(1449, 876)
            window.show()
            app.processEvents()
            QTest.qWait(150)
            flush_layout(app, window)
            result = run_checks(app, window)
            window.close()
            app.processEvents()

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_report(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
