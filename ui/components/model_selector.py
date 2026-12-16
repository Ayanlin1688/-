"""Fluent model selectors keep API identifiers separate from display metadata."""
import re

from PyQt5.QtCore import Qt, QSignalBlocker, QSize
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import QAction, QSizePolicy
from qfluentwidgets import ComboBox, EditableComboBox
from qfluentwidgets.components.widgets.combo_box import ComboBoxMenu
from core.model_catalog import builtin_models, classify_model, normalize_model_id, resolve_model_id
from core.i18n import translate_text, tr

from .. import materials
from ..tokens import px
from .control_skin import metric


def _selected_weight_font(font):
    """下拉项选中态字重 600（DemiBold），其余属性保持原样。"""
    updated = QFont(font)
    if updated.weight() < QFont.DemiBold:
        updated.setWeight(QFont.DemiBold)
    return updated


def _style_combo_menu(combo):
    """弹层走 surface.card.subtle：低 alpha 卡片底 + input_radius 圆角。

    颜色全部取 materials；在下拉打开时与主题切换后各刷新一次，兼容
    control_skin 运行期替换的 studio_combo_menu。
    """
    menu = getattr(combo, 'dropMenu', None)
    view = getattr(menu, 'view', None)
    if view is None:
        return
    fill = materials.card_fill()
    subtle = QColor(fill)
    subtle.setAlpha(max(24, fill.alpha() // 3))
    border = materials.surface_border()
    ar, ag, ab = materials.accent_rgb()
    rules = (
        'QListWidget {background:%s; border:1px solid %s; border-radius:%dpx;}'
        'QListWidget::item {border-radius:%dpx;}'
        'QListWidget::item:selected, QListWidget::item:hover {background:rgba(%d,%d,%d,0.2);}'
        % (materials.rgba(subtle.getRgb()), materials.rgba(border.getRgb()),
           px(metric('input_radius')), px(metric('menu_item_radius')), ar, ag, ab))
    view.setStyleSheet(rules)
    for index in range(view.count()):
        item = view.item(index)
        font = _selected_weight_font(item.font())
        if font != item.font():
            item.setFont(font)


def catalog_snapshot(config_manager, capability=None):
    controller = getattr(config_manager, 'model_catalog_controller', None)
    if controller is None:
        return builtin_models()
    if capability is not None:
        return controller.snapshot_for(capability)
    return controller.snapshot()


def usable(record):
    return bool(record.get('available', True) and record.get('kind') == 'video'
                and record.get('protocol_known', False))


def model_label(record):
    """Show the wire model ID only; capabilities live in their own selectors."""
    return str(record.get('id') or '')


def compact_model_label(record):
    """The compact form is also the wire model ID only."""
    return str(record.get('id') or '')


class _ModelMenu(ComboBoxMenu):
    def addAction(self, action):
        owner = self.parent()
        description = owner.descriptions.get(action.text(), '')
        action.setToolTip(description)
        action.setFont(_selected_weight_font(action.font()))
        super().addAction(action)
        item = self.view.item(self.view.count() - 1)
        item.setToolTip(description)
        if owner._plain:
            margins = self.layout().contentsMargins()
            available = max(80, owner.window().width() - margins.left() - margins.right())
            size = item.sizeHint()
            size.setWidth(min(size.width(), available))
            item.setSizeHint(size)
            self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.view.setTextElideMode(Qt.ElideRight)
            self.view.adjustSize()
            self.adjustSize()


class ModelComboBox(ComboBox):
    def __init__(self, parent=None):
        self.descriptions = {}
        self._display_text = ''
        self._compact = {}
        self._plain = False
        super().__init__(parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMaxVisibleItems(12)
        self.currentIndexChanged.connect(self._update_tooltip)
        materials.register_theme_callback(self._refresh_menu_style)

    def _refresh_menu_style(self):
        try:
            _style_combo_menu(self)
        except RuntimeError:
            pass

    def sizeHint(self):
        return QSize(220, px(28))

    def minimumSizeHint(self):
        return QSize(80, px(28))

    def currentText(self):
        return self.currentData() or ''

    def setCurrentText(self, text):
        index = self.findData(text)
        if index < 0:
            index = self.findText(text)
        if index >= 0:
            self.setCurrentIndex(index)

    def setText(self, text):
        self._display_text = text
        compact = self._compact.get(text, text)
        super().setText(self.fontMetrics().elidedText(compact, Qt.ElideRight, max(30, self.width()-42)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self._display_text)

    def _createComboMenu(self):
        return _ModelMenu(self)

    def _showComboMenu(self):
        super()._showComboMenu()
        _style_combo_menu(self)
        menu = getattr(self, 'dropMenu', None)
        if menu is None:
            return
        window = self.window()
        left = window.mapToGlobal(window.rect().topLeft()).x() + 2
        right = left + window.width() - 4
        geo = menu.geometry()
        if geo.width() > right - left:
            menu.setFixedWidth(max(80, right - left))
            geo = menu.geometry()
        dx = 0
        if geo.left() < left:
            dx = left - geo.left()
        elif geo.right() > right:
            dx = right - geo.right()
        if not dx:
            return
        ani = getattr(getattr(menu, 'aniManager', None), 'ani', None)
        if ani is not None:
            for getter, setter in ((ani.startValue, ani.setStartValue), (ani.endValue, ani.setEndValue)):
                value = getter()
                if hasattr(value, 'x'):
                    setter(type(value)(value.x() + dx, value.y()))
        menu.move(menu.x() + dx, menu.y())

    def _update_tooltip(self, *_):
        text = self.itemText(self.currentIndex())
        self.setToolTip(text if self._plain else text + '\n' + self.descriptions.get(text, ''))

    def set_models(self, records, selected=None, automatic=False, keep_missing=False, plain=False,
                   placeholder=''):
        records = records if isinstance(records, dict) else {}
        # Video selectors (workspace, video creation, replica, video pool) must
        # never expose chat/image models, even if the catalog is mixed.
        records = {key: value for key, value in records.items()
                   if isinstance(value, dict) and value.get('kind') == 'video'}
        self._last_models = (records, selected, automatic, keep_missing, plain, placeholder)
        self._plain = plain
        selected = self.currentText() if selected is None else selected
        selected = resolve_model_id(selected, records)
        blocker = QSignalBlocker(self)
        self._closeComboMenu()
        self.clear()
        self.descriptions = {}
        self._compact = {}
        placeholder_index = -1
        if placeholder:
            label = tr(placeholder)
            self.addItem(label, userData='')
            # 占位项与模型项一样要有描述，否则下拉菜单里的 tooltip 与文本不一致。
            self.descriptions[label] = label
            self._compact[label] = label
            placeholder_index = 0
        if automatic:
            self.addItem(tr('自动识别 / 工作台默认'), userData='')
        for model, record in records.items():
            label = model if plain else model_label(record)
            self._compact[label] = model if plain else compact_model_label(record)
            self.addItem(label, userData=model)
            self.setItemEnabled(self.count()-1, usable(record))
            self.descriptions[label] = model if plain else translate_text(
                record.get('description') or record.get('display_name') or model)
        if selected and selected not in records and keep_missing:
            self.addItem(selected if plain else selected + ' · ' + tr('已下架'), userData=selected)
            self.setItemEnabled(self.count()-1, False)
            if plain:
                self.descriptions[selected] = selected
        index = self.findData(selected) if selected else -1
        if index < 0 or (not keep_missing and not self.items[index].isEnabled):
            if placeholder_index >= 0:
                index = placeholder_index
            else:
                index = next((i for i, item in enumerate(self.items) if item.isEnabled), -1)
        self.setCurrentIndex(index)
        if index < 0:
            self.setText(tr('暂无可提交模型'))
        del blocker
        self._update_tooltip()

    def retranslate_ui(self):
        """语言变化时按当前语言重建模型标签（计费/协议/下架等后缀会翻译）。"""
        cached = getattr(self, '_last_models', None)
        if not cached:
            return
        records, selected, automatic, keep_missing, plain, placeholder = cached
        try:
            self.set_models(dict(records), selected, automatic=automatic, keep_missing=keep_missing,
                            plain=plain, placeholder=placeholder)
        except Exception:
            pass


_PROVIDER_PATTERNS = (
    ('GPT', re.compile(r'^gpt(?:[-_]|$)', re.I)),
    ('CLAUDE', re.compile(r'^claude(?:[-_]|$)', re.I)),
    ('GEMINI', re.compile(r'^gemini(?:[-_]|$)', re.I)),
    ('DEEPSEEK', re.compile(r'^deepseek(?:[-_]|$)', re.I)),
    ('GROK', re.compile(r'^grok(?:[-_]|$)', re.I)),
    ('QWEN', re.compile(r'^qwen(?:[-_]|$)', re.I)),
)
_PROVIDER_ORDER = ('GPT', 'CLAUDE', 'GEMINI', 'DEEPSEEK', 'GROK', 'QWEN', 'OTHER')


class _ModelPickMenu(ComboBoxMenu):
    def __init__(self, parent):
        super().__init__(parent)
        self.tooltips = parent._item_tooltips

    def addAction(self, action):
        if isinstance(action, QAction):
            tooltip = self.tooltips.get(action.text())
            if tooltip:
                action.setToolTip(tooltip)
            action.setFont(_selected_weight_font(action.font()))
        return super().addAction(action)


def _provider_group(model_id):
    """Group model IDs using the same family tokens recognized by the catalog."""
    value = re.sub(r'-pack$', '', str(model_id or '').strip(), flags=re.I)
    if classify_model(value) not in {'chat', 'image'}:
        return 'OTHER'
    for provider, pattern in _PROVIDER_PATTERNS:
        if pattern.search(value):
            return provider
    if re.match(r'^nano[\s_-]+banana(?:[\s_-]|$)', value, re.I):
        return 'GEMINI'
    return 'OTHER'


class ModelPickComboBox(EditableComboBox):
    """Editable model picker for chat and image models, including custom IDs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMaxVisibleItems(16)
        self._kind = 'chat'
        self._item_tooltips = {}
        self._full_value = ''
        self._rendered_value = ''
        self._rendering_value = False
        self.textChanged.connect(self._edited_value_changed)
        materials.register_theme_callback(self._refresh_menu_style)

    def _refresh_menu_style(self):
        try:
            _style_combo_menu(self)
        except RuntimeError:
            pass

    def sizeHint(self):
        return QSize(260, px(28))

    def minimumSizeHint(self):
        return QSize(140, px(28))

    def _createComboMenu(self):
        return _ModelPickMenu(self)

    def _showComboMenu(self):
        super()._showComboMenu()
        _style_combo_menu(self)

    @staticmethod
    def _model_id(value):
        value = normalize_model_id(value)
        return '' if value.startswith('__separator__:') else value

    def value(self):
        text = self.text().strip()
        if self._rendered_value and text == self._rendered_value:
            return self._model_id(self._full_value)
        index = self.findText(text)
        if index >= 0:
            data = self.itemData(index)
            if data is not None and str(data).startswith('__separator__:'):
                return self._model_id(self._full_value)
            if data is not None:
                return self._model_id(data)
        return self._model_id(text)

    def _onComboTextChanged(self, text):
        """Keep EditableComboBox's signal contract in terms of wire IDs."""
        text = str(text or '')
        if self._rendering_value:
            self.currentTextChanged.emit(self._full_value.strip())
            return
        index = self.findText(text)
        if index >= 0:
            data = self.itemData(index)
            if data is not None and str(data).startswith('__separator__:'):
                self._currentIndex = -1
                self.currentTextChanged.emit(self._full_value.strip())
                return
            if data is not None and not str(data).startswith('__separator__:'):
                value = self._model_id(data)
                self._full_value = value
                self._rendered_value = ''
                self._currentIndex = index
                self.setToolTip(value)
                self.currentTextChanged.emit(value)
                self.currentIndexChanged.emit(index)
                return
        value = self._model_id(text)
        self._full_value = value
        self._rendered_value = ''
        self._currentIndex = -1
        self.setToolTip(value)
        self.currentTextChanged.emit(value)

    def _onItemClicked(self, index):
        """Emit activation with the wire ID instead of the rendered label."""
        data = self.itemData(index)
        if data is not None and str(data).startswith('__separator__:'):
            return
        if index != self.currentIndex():
            self.setCurrentIndex(index)
        value = self._model_id(data if data is not None else self.itemText(index))
        self.set_value(value)
        self.activated.emit(index)
        self.textActivated.emit(value)

    def set_value(self, text):
        value = self._model_id(text)
        index = self.findData(value)
        if index >= 0 and str(self.itemData(index) or '').startswith('__separator__:'):
            index = -1
        self._full_value = value
        self._rendering_value = True
        self.setCurrentIndex(index)
        self.setText(value)
        self._rendering_value = False
        self._render_value()

    def _edited_value_changed(self, text):
        # A persistence callback may already have rendered the canonical ID
        # while the earlier label's textChanged signal is still being delivered.
        if self._rendering_value or str(text or '') != self.text():
            return
        index = self.findText(str(text or ''))
        data = self.itemData(index) if index >= 0 else None
        if data is not None and str(data).startswith('__separator__:'):
            return
        if data is not None and not str(data).startswith('__separator__:'):
            self._full_value = self._model_id(data)
        else:
            self._full_value = self._model_id(text)
        self._rendered_value = ''
        self.setToolTip(self._full_value)

    def _render_value(self):
        value = self._full_value
        if not value:
            self._rendered_value = ''
            self.setToolTip('')
            return
        if self.hasFocus():
            self.setToolTip(value)
            return
        display = self.fontMetrics().elidedText(value, Qt.ElideRight, max(30, self.width() - 42))
        self._rendered_value = display
        self._rendering_value = True
        self.setText(display)
        self._rendering_value = False
        self.setToolTip(value)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_value()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._rendered_value = ''
        self._rendering_value = True
        self.setText(self._full_value)
        self._rendering_value = False

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._render_value()

    def set_models(self, records, selected=None, kind='chat'):
        self._kind = kind
        records = records if isinstance(records, dict) else {}
        self._last_models = (records, selected, kind)
        selected = normalize_model_id(
            self.value() if selected is None else selected,
            records.keys())
        grouped = {provider: [] for provider in _PROVIDER_ORDER}
        for model_id, record in records.items():
            if not isinstance(record, dict):
                continue
            if record.get('kind') != kind or not record.get('available', True):
                continue
            provider = _provider_group(model_id)
            grouped[provider].append((model_id, record))

        blocker = QSignalBlocker(self)
        self.clear()
        self._item_tooltips = {}
        for provider in _PROVIDER_ORDER:
            rows = grouped[provider]
            if not rows:
                continue
            label_text = tr('其他') if provider == 'OTHER' else provider
            self.addItem(f'── {label_text} ──', userData=f'__separator__:{provider}')
            separator = self.count() - 1
            self.setItemEnabled(separator, False)
            for model_id, record in rows:
                display = str(record.get('display_name') or record.get('name') or model_id)
                display = translate_text(display)
                # Keep only the wire ID in the visible item; metadata stays in
                # the tooltip so chat/image pickers match the video selectors.
                label_text = model_id
                self.addItem(label_text, userData=model_id)
                description = str(record.get('description') or display)
                self._item_tooltips[label_text] = translate_text(description)

        # A stored/custom ID remains editable even when it is not in the catalog.
        self.set_value(selected)
        del blocker

    def retranslate_ui(self):
        """语言变化时重建分组标题与模型标签（其他 / 其余后缀按当前语言）。"""
        cached = getattr(self, '_last_models', None)
        if not cached:
            return
        records, selected, kind = cached
        try:
            self.set_models(dict(records), selected, kind=kind)
        except Exception:
            pass
