"""Collapsible rich-text execution log."""

from __future__ import annotations

from datetime import datetime
from html import escape
from pathlib import Path

from PyQt5.QtCore import Qt, QPropertyAnimation
from PyQt5.QtGui import QFont, QFontDatabase, QTextCursor
from PyQt5.QtWidgets import QVBoxLayout, QWidget, QHBoxLayout, QFileDialog

from .. import materials
from ..components.custom_widgets import ComboBox, PushButton, TextBrowser, TransparentToolButton, CaptionLabel
from core.background import BackgroundJobs
from core.i18n import tr
from ..tokens import MOTION, px, RADIUS

# 日志正文等宽字体候选（按平台优先级）；选择逻辑集中于此，便于测试断言。
_MONO_CANDIDATES = ('Consolas', 'Menlo', 'DejaVu Sans Mono')


def log_monospace_font():
    """返回日志正文统一等宽字体：优先候选字形，缺失时回退 Qt Monospace。"""
    font = QFont()
    font.setStyleHint(QFont.Monospace)
    ui_family = materials.ui_font_family()
    try:
        available = {str(family).casefold() for family in QFontDatabase().families()}
    except (RuntimeError, OSError):
        available = set()
    family = ui_family if str(ui_family).casefold() in {name.casefold() for name in _MONO_CANDIDATES} else ''
    if not family:
        family = next((name for name in _MONO_CANDIDATES if name.casefold() in available), '')
    font.setFamily(family or 'Monospace')
    return font


class LogDrawer(QWidget):
    COLORS = {"debug": "#8db9dc", "info": "#9999a0", "success": "#8ab978", "warning": "#ccb080", "error": "#d79292"}
    MAX_ENTRIES = 5000  # 日志上限：24h 无人值守防止内存与重放成本随时间无限增长
    # 筛选项固定顺序：retranslate 时按索引保序，避免重建下拉后选中项漂移。
    LEVEL_KEYS = ['全部', '调试', '成功', '警告', '错误']
    LEVEL_VALUES = [None, 'debug', 'success', 'warning', 'error']

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._expanded = True
        self.entries = []
        self.debug_mode = False
        self.jobs = BackgroundJobs(self)
        self._export_busy = False
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        header = QWidget()
        header.setObjectName('logDrawerHeader')
        header.setAttribute(Qt.WA_StyledBackground, True)
        self.header = header
        self._apply_header_style()
        materials.register_theme_callback(self._apply_header_style)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(8, 4, 8, 4)
        self.heading = CaptionLabel(tr('执行日志'))
        heading_font = self.heading.font()
        heading_font.setPixelSize(px(12))
        self.heading.setFont(heading_font)
        self.heading.setFixedHeight(px(18))
        self.heading.setAlignment(Qt.AlignVCenter)
        header_layout.addWidget(self.heading)
        self.toggle_button = TransparentToolButton(self._icon("UP"))
        self.toggle_button.setIcon(self._icon("UP"))
        self.toggle_button.clicked.connect(self.toggle)
        header_layout.addWidget(self.toggle_button)
        header_layout.addStretch(1)
        self.filter_box = ComboBox()
        self.filter_box.addItems([tr(key) for key in self.LEVEL_KEYS])
        self.filter_box.currentTextChanged.connect(self._render)
        header_layout.addWidget(self.filter_box)
        export_button = PushButton(tr('导出'))
        clear_button = PushButton(tr('清空'))
        self.export_button = export_button
        self.clear_button = clear_button
        export_button.clicked.connect(self.export)
        clear_button.clicked.connect(self.clear)
        header_layout.addWidget(export_button)
        header_layout.addWidget(clear_button)
        root.addWidget(header)
        self.browser = TextBrowser()
        self.browser.setOpenExternalLinks(False)
        # 日志正文等宽：字体族由 log_monospace_font() 单点决策。
        mono = log_monospace_font()
        self.browser.setFont(mono)
        self.browser.document().setDefaultFont(mono)
        self.browser.setMinimumHeight(0)
        self.browser.setMaximumHeight(120)
        self.browser.document().setMaximumBlockCount(self.MAX_ENTRIES + 100)
        from .workspace_task_table import _thin_scrollbar_style
        self.browser.verticalScrollBar().setStyleSheet(_thin_scrollbar_style())
        root.addWidget(self.browser)
        self._animation = QPropertyAnimation(self.browser, b"maximumHeight", self)
        self._animation.setDuration(MOTION['base'])
        self._animation.finished.connect(lambda: self.browser.setVisible(self._expanded))

    def _apply_header_style(self):
        """抽屉头走 surface.card：填充/描边/圆角只从 materials 与 token 取。"""
        try:
            fill = materials.rgba(materials.card_fill().getRgb())
            border = materials.rgba(materials.surface_border().getRgb())
            self.header.setStyleSheet(
                'QWidget#logDrawerHeader {background:%s; border:1px solid %s; border-radius:%dpx;}'
                % (fill, border, px(RADIUS['container'])))
        except RuntimeError:
            pass

    def append_log(self, message: str, level: str = "info") -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        level = level.lower()
        if level == 'debug' and not self.debug_mode:
            return
        self.entries.append((timestamp, str(message), level))
        if len(self.entries) > self.MAX_ENTRIES:
            del self.entries[:len(self.entries) - self.MAX_ENTRIES]
        if self._selected_level() in (None, level):
            self._append_entry(timestamp, message, level)

    def _selected_level(self):
        index = self.filter_box.currentIndex()
        if 0 <= index < len(self.LEVEL_VALUES):
            return self.LEVEL_VALUES[index]
        return None

    def set_debug_mode(self, enabled):
        self.debug_mode = bool(enabled)
        if not enabled and self.filter_box.currentIndex() == self.LEVEL_KEYS.index('调试'):
            self.filter_box.setCurrentIndex(0)
        self._render()
        if self._expanded:
            self.browser.setMaximumHeight(260 if enabled else 120)

    def _append_entry(self, timestamp, message, level):
        color = self.COLORS.get(level, self.COLORS['info'])
        self.browser.append(f'<span style="color:{color}">[{timestamp}] [{level.upper()}] {escape(str(message))}</span>')
        self.browser.moveCursor(QTextCursor.End)

    def _render(self, *_):
        selected = self._selected_level()
        self.browser.clear()
        for timestamp, message, level in self.entries:
            if level == 'debug' and not self.debug_mode:
                continue
            if selected is None or selected == level:
                self._append_entry(timestamp, message, level)

    def clear(self) -> None:
        self.entries.clear()
        self.browser.clear()

    def export(self):
        if self._export_busy:
            self.append_log(tr('日志正在导出，请稍候'), 'info')
            return
        path, _ = QFileDialog.getSaveFileName(self, tr("导出日志"), "execution.log", tr("日志 (*.log *.txt)"))
        if not path:
            return
        snapshot = list(self.entries)
        include_debug = self.debug_mode
        self._export_busy = True
        self.export_button.setEnabled(False)
        self.export_button.setToolTip(tr('正在导出日志，完成后恢复'))

        def write_log():
            content = "\n".join(
                f"[{timestamp}] [{level.upper()}] {message}"
                for timestamp, message, level in snapshot
                if include_debug or level != 'debug')
            Path(path).write_text(content, encoding="utf-8")
            return path

        def restore():
            self._export_busy = False
            self.export_button.setEnabled(True)
            self.export_button.setToolTip(tr('导出'))

        def done(exported_path):
            restore()
            self.append_log(f"日志已导出：{exported_path}", "success")

        def failed(message):
            restore()
            self.append_log(f"日志导出失败：{message}", "error")

        try:
            self.jobs.start(write_log, done, failed)
        except Exception as error:
            restore()
            self.append_log(f"日志导出失败：{error}", "error")

    def toggle(self) -> None:
        self._animation.stop()
        self._expanded = not self._expanded
        target = (260 if self.debug_mode else 120) if self._expanded else 0
        self._animation.setStartValue(0 if self._expanded else self.browser.height())
        self._animation.setEndValue(target)
        if self._expanded:
            self.browser.setVisible(True)
        self._animation.start()
        self.toggle_button.setIcon(self._icon("UP" if self._expanded else "DOWN"))

    def retranslate_ui(self):
        """语言切换后重建日志面板文案；已有日志内容与筛选位置保持不变。"""
        try:
            index = self.filter_box.currentIndex()
            self.heading.setText(tr('执行日志'))
            self.filter_box.blockSignals(True)
            self.filter_box.clear()
            self.filter_box.addItems([tr(key) for key in self.LEVEL_KEYS])
            self.filter_box.setCurrentIndex(max(0, index))
            self.filter_box.blockSignals(False)
            self.export_button.setToolTip(tr('导出'))
            self.clear_button.setToolTip(tr('清空'))
            self._render()
        except RuntimeError:
            pass

    @staticmethod
    def _icon(name):
        from qfluentwidgets import FluentIcon
        return getattr(FluentIcon, name)
