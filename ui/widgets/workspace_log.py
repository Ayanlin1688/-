"""Resizable persistent log with a lightweight new-entry highlight."""
from html import escape
from PyQt5.QtCore import Qt, QPropertyAnimation, QEasingCurve, pyqtProperty, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QTextCursor
from PyQt5.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout
from qfluentwidgets import ComboBox, PushButton, TransparentToolButton, TextBrowser, FluentIcon as FIF
from core.i18n import tr
from ..tokens import MOTION
from .log_drawer import LogDrawer
from .workspace_surface import label, style_button
from ..responsive import WrapLayout
from ..tokens import px
from ..motion import reduced_motion


class LogHighlight(QWidget):
    def __init__(self, parent):
        super().__init__(parent); self._amount = 0.
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.animation = QPropertyAnimation(self, b'amount', self)
        self.animation.setDuration(MOTION['slow']); self.animation.setStartValue(1.); self.animation.setEndValue(0.)

    @pyqtProperty(float)
    def amount(self):
        return self._amount

    @amount.setter
    def amount(self, value):
        self._amount = value; self.update()

    def flash(self, rect):
        self.setGeometry(rect); self.show(); self.raise_()
        self.animation.stop(); self.animation.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        # 新日志行从左滑入的高亮淡出。
        painter.fillRect(round(-14*self.amount), 0, self.width(), self.height(), QColor(91, 141, 239, round(28*self.amount)))


class FilterTabs(QWidget):
    """圆角标签筛选栏：全部/INFO/SUCCESS/WARNING/ERROR（激活态蓝紫渐变）。"""
    currentTextChanged = pyqtSignal(str)
    LEVELS = ['全部', 'INFO', 'SUCCESS', 'WARNING', 'ERROR', 'DEBUG']

    def __init__(self, parent=None):
        super().__init__(parent)
        row = WrapLayout(self, spacing=6)
        self._buttons = {}
        for name in self.LEVELS:
            chip = PushButton(tr(name))
            chip.setProperty('studioStyled', True)
            # U8：热区 ≥28px（原固定 26px 过窄；WrapLayout 头行按高度自适应）。
            chip.setMinimumHeight(px(28))
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda checked=False, n=name: self.setCurrentText(n))
            self._buttons[name] = chip
            row.addWidget(chip)
        self._current = '全部'
        self._apply()
        self._buttons['DEBUG'].hide()

    def retranslate_ui(self):
        try:
            for name, chip in self._buttons.items():
                chip.setText(tr(name))
        except RuntimeError:
            pass

    def currentText(self):
        return self._current

    def setCurrentText(self, text):
        if text not in self._buttons or text == self._current:
            return
        self._current = text
        self._apply()
        self.currentTextChanged.emit(self._current)

    def set_debug_visible(self, visible):
        self._buttons['DEBUG'].setVisible(bool(visible))
        if not visible and self._current == 'DEBUG':
            self.setCurrentText('全部')

    def _apply(self):
        from ..materials import is_light, palette, rgba
        from ..tokens import RADIUS
        light = is_light()
        th = palette()
        r_ctrl = RADIUS['control']
        for name, chip in self._buttons.items():
            if name == self._current:
                chip.setStyleSheet(
                    ('QPushButton {background:%s;'
                     ' color:#FFFFFF; border:0; border-radius:%dpx; padding:0 10px; font-size:12px; font-weight:500;}'
                     ' QPushButton:hover {padding:0 10px;}') % (th['accent'], r_ctrl))
            elif light:
                chip.setStyleSheet(
                    f'QPushButton {{background:rgba(15,26,52,0.05); color:{th["text2"]}; border:1px solid {rgba(th["border"])};'
                    f' border-radius:{r_ctrl}px; padding:0 10px; font-size:12px;}}'
                    f' QPushButton:hover {{color:{th["text1"]}; background:rgba(15,26,52,0.09);}}')
            else:
                chip.setStyleSheet(
                    f'QPushButton {{background:rgba(255,255,255,0.06); color:{th["text2"]}; border:1px solid {rgba(th["border"])};'
                    f' border-radius:{r_ctrl}px; padding:0 10px; font-size:12px;}}'
                    f' QPushButton:hover {{color:{th["text1"]}; background:rgba(255,255,255,0.10);}}')


class WorkspaceLog(LogDrawer):
    view_changed = pyqtSignal()
    COLORS = {'debug': '#B3A1E3', 'info': '#7FB2F7', 'success': '#5DC98B', 'warning': '#E5B94E', 'error': '#F07C7C'}
    COLORS_LIGHT = {'debug': '#6E5BB5', 'info': '#2E62C9', 'success': '#1E8A4F', 'warning': '#9C6B0A', 'error': '#C5392F'}
    DISPLAY_LIMIT = 200

    def _build_ui(self):
        self.setObjectName('workspaceLog')
        self.setAttribute(Qt.WA_StyledBackground)
        root = QVBoxLayout(self); root.setContentsMargins(18, 10, 18, 10); root.setSpacing(8)
        header = WrapLayout(spacing=8); self.header = header
        self.heading = label(tr('执行日志'), 13, '#F4F5F7', True)
        header.addWidget(self.heading)
        self.count_label = label(f'{tr("本次运行")} 0 {tr("条")}', 11, '#7A8294', mono=True)
        self._focus_name = ''
        self._focus_found = True
        header.addWidget(self.count_label)
        header.addStretch(1)
        self.search_label = label(''); header.addWidget(self.search_label)
        self.filter_box = FilterTabs()
        self.filter_box.currentTextChanged.connect(self._render)
        header.addWidget(self.filter_box)
        header.addSpacing(12)
        self.export_button = style_button(TransparentToolButton(FIF.SAVE)); self.export_button.setFixedSize(px(28), px(28))
        self.export_button.setToolTip(tr('导出')); self.export_button.clicked.connect(self.export)
        self.clear_button = style_button(TransparentToolButton(FIF.DELETE)); self.clear_button.setFixedSize(px(28), px(28))
        self.clear_button.setToolTip(tr('清空')); self.clear_button.clicked.connect(self.clear)
        self.toggle_button = style_button(TransparentToolButton(FIF.UP)); self.toggle_button.setFixedSize(px(28), px(28))
        self.toggle_button.setToolTip(tr('折叠 / 展开日志')); self.toggle_button.clicked.connect(self.toggle)
        for button in (self.clear_button, self.export_button):
            header.addWidget(button)
        header.addSpacing(10)
        header.addWidget(self.toggle_button); root.addLayout(header)
        self.browser = TextBrowser(); self.browser.setProperty('studioStyled', True)
        self.browser.setOpenExternalLinks(False); self.browser.setMinimumHeight(0)
        self.browser.document().setDefaultStyleSheet('div.logline {font-family:"Cascadia Mono","Consolas"; font-size:13px; line-height:180%; margin:1px 0;}')
        self.browser.setStyleSheet('TextBrowser {background:transparent; border:0; color:#E5E7EB; font-family:"Cascadia Mono","Consolas"; font-size:13px;}')
        root.addWidget(self.browser, 1)
        self.highlight = LogHighlight(self.browser.viewport())
        self._animation = QPropertyAnimation(self, b'maximumHeight', self); self._animation.setDuration(MOTION['base'])
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.finished.connect(self._toggle_finished)
        self._saved_height = 158
        from ..materials import register_theme_callback
        register_theme_callback(self._apply_mode_style)
        self._apply_mode_style()

    def _apply_mode_style(self):
        try:
            from ..materials import is_light, palette, rgba
            from ..tokens import RADIUS
            th = palette()
            r_box = RADIUS['container']
            border = rgba(th['border'])
            if is_light():
                surface = th['surface']
                alpha = (surface[3] / 255.0) if isinstance(surface, (tuple, list)) and len(surface) == 4 else 0.66
                self.setStyleSheet(
                    f'#workspaceLog {{background:rgba(255,255,255,{alpha:.2f}); border:1px solid {border}; '
                    f'border-top-left-radius:{r_box}px; border-top-right-radius:{r_box}px;}}'
                )
                self.browser.setStyleSheet(f'TextBrowser {{background:transparent; border:0; color:{th["text1"]}; font-family:"Cascadia Mono","Consolas"; font-size:13px;}}')
            else:
                c = QColor(th['bg2'])
                self.setStyleSheet(
                    f'#workspaceLog {{background:rgba({c.red()},{c.green()},{c.blue()},0.55); border:1px solid {border}; '
                    f'border-top-left-radius:{r_box}px; border-top-right-radius:{r_box}px;}}'
                )
                self.browser.setStyleSheet(f'TextBrowser {{background:transparent; border:0; color:{th["text1"]}; font-family:"Cascadia Mono","Consolas"; font-size:13px;}}')
            try:
                self.filter_box._apply()
            except Exception:
                pass
            # 已渲染的日志需要按当前主题重排颜色。
            self._render()
        except RuntimeError:
            pass

    def _update_count(self):
        self.count_label.setText(f'{tr("本次运行")} {len(self.entries)} {tr("条")}')

    def append_log(self, message, level='info'):
        super().append_log(message, level)
        self._update_count()

    def clear(self):
        super().clear()
        self._update_count()

    def _selected_level(self):
        value = self.filter_box.currentText()
        return None if value == '全部' else value.lower()

    def set_debug_mode(self, enabled):
        self.debug_mode = bool(enabled)
        self.filter_box.set_debug_visible(self.debug_mode)
        if not enabled and self.filter_box.currentText() == 'DEBUG':
            self.filter_box.setCurrentText('全部')
        self._render()

    def _append_entry(self, timestamp, message, level):
        from ..materials import map_text_color, is_light
        palette = self.COLORS_LIGHT if is_light() else self.COLORS
        color = palette.get(level, palette['info'])
        ts_color = map_text_color('#6B7280')
        body_color = map_text_color('#E5E7EB')
        ts_name = ts_color.name() if isinstance(ts_color, QColor) else str(ts_color)
        body_name = body_color.name() if isinstance(body_color, QColor) else str(body_color)
        text = str(message)
        # 超长行（如长路径）仅截断展示，完整内容仍保留在导出中，避免撑乱面板行距。
        if len(text) > self.DISPLAY_LIMIT:
            text = text[:self.DISPLAY_LIMIT - 1] + '…'
        self.browser.append(
            f'<div class="logline"><span style="color:{ts_name}">{escape(timestamp)}</span>'
            f' &nbsp;<span style="color:{color}">[{escape(level.upper())}]</span>'
            f' &nbsp;<span style="color:{body_name}">{escape(text)}</span></div>')
        self.browser.moveCursor(QTextCursor.End)
        if self.isVisible() and self._expanded:
            rect = self.browser.cursorRect(); rect.setLeft(0); rect.setWidth(self.browser.viewport().width()); rect.setHeight(18)
            self.highlight.flash(rect)

    def focus_task(self, name):
        self.filter_box.setCurrentText('全部')
        self._focus_name = str(name)
        self.browser.moveCursor(QTextCursor.Start)
        self._focus_found = bool(self.browser.find(name))
        self._render_search_label()
        if not self._expanded:
            self.toggle()

    def _render_search_label(self):
        if not self._focus_name:
            self.search_label.setText('')
            return
        key = '查找' if self._focus_found else '暂无该任务日志'
        self.search_label.setText(f'{tr(key)}：{self._focus_name}')

    def retranslate_ui(self):
        """语言切换后重建日志面板文案；已有日志条目与筛选状态保持不变。"""
        try:
            self.heading.setText(tr('执行日志'))
            self._update_count()
            self.filter_box.retranslate_ui()
            self._render_search_label()
            self.export_button.setToolTip(tr('导出'))
            self.clear_button.setToolTip(tr('清空'))
            self.toggle_button.setToolTip(tr('折叠 / 展开日志'))
            self._render()
        except RuntimeError:
            pass

    def toggle(self):
        self._animation.stop()
        self._expanded = not self._expanded
        if not self._expanded:
            self._saved_height = max(120, self.height())
        self.browser.show()
        header_height = self._header_height()
        self.setMinimumHeight(header_height)
        self._animation.setDuration(0 if reduced_motion() else MOTION['base'])
        self._animation.setStartValue(self.height()); self._animation.setEndValue(max(header_height, self._saved_height) if self._expanded else header_height)
        self._animation.start(); self.toggle_button.setIcon(FIF.UP if self._expanded else FIF.DOWN)

    def _toggle_finished(self):
        self.browser.setVisible(self._expanded)
        self.setMaximumHeight(16777215 if self._expanded else self._header_height())
        self.view_changed.emit()

    def _header_height(self):
        margins = self.layout().contentsMargins()
        return max(px(44), self.header.heightForWidth(max(1, self.width() - margins.left() - margins.right()))
                   + margins.top() + margins.bottom())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'header'):
            height = self._header_height()
            self.setMinimumHeight(height)
            if not self._expanded and self._animation.state() != self._animation.Running:
                self.setMaximumHeight(height)
