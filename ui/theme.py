"""Shared dark Fluent palette, materials and non-invasive visual installation."""

import weakref
from PyQt5.QtCore import Qt, QEvent, QObject, QSize
from PyQt5.QtGui import QPalette, QColor, QPainter
from PyQt5.QtWidgets import (QWidget, QApplication, QToolButton,
                             QCheckBox, QRadioButton, QListWidget)
from qfluentwidgets import (
    setCustomStyleSheet, Theme, setTheme,
    setThemeColor,
)
from qfluentwidgets.components.widgets.combo_box import ComboBoxMenu
from qfluentwidgets.components.widgets.acrylic_label import isAcrylicAvailable
from . import materials
from .materials import ACCENT, SECONDARY, paint_surface
from .tokens import RADIUS
from .fonts import css_font_families


def _rgba_str(color, alpha):
    """把 #rrggbb 或 QColor 转成 rgba(...) 字符串供样式表使用。"""
    value = color if isinstance(color, QColor) else QColor(color)
    return 'rgba(%d,%d,%d,%s)' % (value.red(), value.green(), value.blue(), alpha)


def scroll_style():
    """滚动条样式：颜色跟随当前主题墨色（深色用白、浅色用墨），尺寸取控件 token。"""
    from .components.control_skin import metric

    ir, ig, ib = materials.palette()['ink']
    first, second = (0.28, 0.46) if materials.is_light() else (0.15, 0.3)
    thickness = metric('scrollbar_handle')
    minimum = metric('scrollbar_min')
    return f"""
QScrollBar:vertical {{background:transparent; width:{thickness}px; margin:0;}}
QScrollBar:horizontal {{background:transparent; height:{thickness}px; margin:0;}}
QScrollBar::handle {{background:rgba({ir},{ig},{ib},{first}); border-radius:{thickness // 2}px; min-height:{minimum}px; min-width:{minimum}px;}}
QScrollBar::handle:hover {{background:rgba({ir},{ig},{ib},{second});}}
QScrollBar::add-line, QScrollBar::sub-line {{width:0; height:0;}}
QScrollBar::add-page, QScrollBar::sub-page {{background:transparent;}}
"""


def studio_combo_menu(combo):
    # Acrylic is optional in Fluent's [full] installation. The gradient material
    # fallback avoids pulling scipy/numpy into a lightweight desktop app.
    if isAcrylicAvailable:
        from qfluentwidgets.components.material.acrylic_combo_box import AcrylicComboBoxMenu
        menu = AcrylicComboBoxMenu(combo)
        menu.view.acrylicBrush.setBlurPicSize(QSize(240, 240))
    else:
        menu = ComboBoxMenu(combo)
    th = materials.palette()
    top = _rgba_str('#FCFDFF' if th['light'] else th['bg2'], 0.97)
    bottom = _rgba_str(th['bg1'], 0.97)
    fg = th['text1'] if th['light'] else '#ffffff'
    border = _rgba_str(th['text1'], 0.12) if th['light'] else 'rgba(255,255,255,0.08)'
    ar, ag, ab = th['accent_rgb']
    rules = f"""
    QListWidget {{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {top},stop:1 {bottom});
                 color:{fg}; border:1px solid {border}; border-radius:12px;}}
    QListWidget::item {{border-radius:8px; padding:4px;}}
    QListWidget::item:hover, QListWidget::item:selected {{background:rgba({ar},{ag},{ab},0.2);}}
    """ + scroll_style()
    setCustomStyleSheet(menu.view, rules, rules)
    return menu


def apply_palette(app, light=None):
    th = materials.palette()
    if light is None:
        light = bool(th['light'])
    palette = app.palette()
    if light:
        colors = ((QPalette.Window, th['bg1']), (QPalette.Base, "#FFFFFF"),
                  (QPalette.AlternateBase, "#EEF1F8"), (QPalette.Text, th['text1']),
                  (QPalette.WindowText, th['text1']), (QPalette.ButtonText, th['text1']),
                  (QPalette.Highlight, th['accent']), (QPalette.HighlightedText, "#ffffff"))
    else:
        colors = ((QPalette.Window, th['bg1']), (QPalette.Base, "#141418"),
                  (QPalette.AlternateBase, "#19191e"), (QPalette.Text, th['text1']),
                  (QPalette.WindowText, th['text1']), (QPalette.ButtonText, th['text1']),
                  (QPalette.Highlight, th['accent']), (QPalette.HighlightedText, "#ffffff"))
    for role, color in colors:
        palette.setColor(role, QColor(color))
    app.setPalette(palette)


# ---------------------------------------------------------------------------
# 主题模式：控件样式注册表 + 整体应用/刷新
_MODE_STYLED = []


def _theme_rules(kind, th=None):
    """控件样式规则：颜色来自 materials 的控件皮肤 token，尺寸来自 control_skin 常量表。

    U9 起这里不再内联任何颜色/尺寸字面量：所有 rgba/#hex 与 radius/px 都由
    materials.CONTROL_SKIN 与 control_skin.metric() 提供，便于「控件尺寸由 token
    决定」被指认到单一来源。
    """
    th = th or materials.palette()
    light = bool(th['light'])
    accent = th['accent']
    accent_end = th.get('accent2', accent)

    def skin(key):
        return materials.control_skin_color(kind, key, th)

    from .components.control_skin import metric

    if kind == 'primary':
        return ('PrimaryPushButton {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 %s,stop:1 %s);'
                ' color:white; border:1px solid %s; border-radius:%dpx; font-weight:600;}'
                ' PrimaryPushButton:hover {border-color:%s; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 %s,stop:1 %s);}'
                ' PrimaryPushButton:disabled {background:%s; color:%s; border-color:%s;}'
                ' PrimaryPushButton:focus {border:1px solid %s;}') % (
            accent, accent_end, skin('border'), metric('button_radius'),
            skin('hover_border'), accent_end, accent,
            skin('disabled_fill'), skin('disabled_text'), skin('disabled_border'), accent)
    if kind == 'push':
        return ('PushButton {border-radius:%dpx; background:%s; border:1px solid %s; color:%s; font-weight:500;}'
                ' PushButton:hover {background:%s; border-color:%s;}'
                ' PushButton:disabled {color:%s; background:%s;}'
                ' PushButton:focus {border:1px solid %s;}') % (
            metric('button_radius'), skin('fill'), skin('border'), skin('text'),
            skin('hover_fill'), skin('hover_border'),
            skin('disabled_text'), skin('disabled_fill'), accent)
    if kind == 'input':
        disabled_fill = skin('disabled_fill')
        disabled_bg = (' background:%s;' % disabled_fill) if disabled_fill else ''
        return (('LineEdit, SpinBox, ComboBox {border-radius:%dpx; background:%s; color:%s; border:1px solid %s;}'
                 ' LineEdit:focus, SpinBox:focus {border:1.5px solid %s; background:%s;}'
                 ' LineEdit:disabled, SpinBox:disabled, ComboBox:disabled {color:%s;%s}'
                 ' SpinBox QToolButton:hover {background:%s; border-radius:%dpx;}'
                 ' ComboBox:focus {border:1px solid %s;}') % (
            metric('input_radius'), skin('fill'), skin('text'), skin('border'),
            skin('focus_border'), skin('focus_fill'),
            skin('disabled_text'), disabled_bg,
            skin('spin_hover'), metric('spin_radius'), accent))
    if kind == 'card':
        return 'SettingCard {background:transparent; border:0; border-radius:%dpx;}' % metric('card_radius')
    if kind == 'browser':
        return ('TextBrowser {background:%s; color:%s; border:1px solid %s; border-radius:%dpx;}'
                % (skin('fill'), skin('text'), skin('border'), metric('browser_radius')))
    return ''


def _set_control_rules(widget, kind):
    # Store both variants once; Fluent chooses the right variant in its one
    # theme pass. Reinstall only when the user's accent palette changes.
    active = materials.palette()
    signature = (kind, active['id'] if active['id'] not in ('light', 'dark') else 'standard')
    if getattr(widget, '_studio_rule_signature', None) == signature:
        return
    from .palettes import THEMES
    light, dark = dict(THEMES['light']), dict(THEMES['dark'])
    if active['id'] not in ('light', 'dark'):
        for variant in (light, dark):
            variant.update(accent=active['accent'], accent_rgb=active['accent_rgb'])
    rules = (_theme_rules(kind, light), _theme_rules(kind, dark))
    if any(rules):
        setCustomStyleSheet(widget, *rules)
        widget._studio_rule_signature = signature


def _register_mode_widget(widget, kind):
    registered = getattr(widget, '_studio_mode_kinds', set())
    if kind in registered:
        return
    widget._studio_mode_kinds = registered | {kind}
    _MODE_STYLED.append((weakref.ref(widget), kind))


def _style_settings_rail(widget):
    from .components.control_skin import metric

    th = materials.palette()
    widget.setStyleSheet(
        '#settingsRail {background:transparent; border-right:1px solid %s;}'
        '#settingsRail QPushButton {border:0; border-radius:%dpx; text-align:left; '
        'padding:%dpx %dpx; background:transparent; color:%s;}'
        '#settingsRail QPushButton:hover {background:%s;}'
        '#settingsRail QPushButton[railActive="true"] {background:%s; color:%s; font-weight:600;}'
        % (materials.ecommerce_color('single_card_border'), metric('rail_radius'),
           metric('rail_pad_v'), metric('rail_pad_h'), th['text2'],
           materials.ecommerce_color('navigation_hover'),
           materials.ecommerce_color('navigation_hover'), th['text1']))


def refresh_mode_styles():
    light = materials.is_light()
    th = materials.palette()
    live = []
    for ref, kind in list(_MODE_STYLED):
        widget = ref()
        if widget is None:
            continue
        try:
            if kind == 'group':
                from .components.control_skin import metric
                widget.titleLabel.setStyleSheet(
                    'color:%s; font-size:%dpx; font-weight:600;' % (th['text1'], metric('group_font')))
            elif kind == 'caption2':
                # Standard modes already have a Fluent light/dark pair.
                # Only custom palettes need a different secondary text pair.
                light_text = materials.THEMES['light']['text2']
                dark_text = materials.THEMES['dark']['text2']
                if th['id'] not in ('light', 'dark'):
                    if light:
                        light_text = th['text2']
                    else:
                        dark_text = th['text2']
                if (widget.lightColor != QColor(light_text) or
                        widget.darkColor != QColor(dark_text)):
                    widget.setTextColor(QColor(light_text), QColor(dark_text))
            elif kind == 'settingsrail':
                _style_settings_rail(widget)
            elif kind == 'progress':
                accent = QColor(th['accent'])
                widget.setCustomBarColor(accent, accent)
                track = QColor(255, 255, 255, 24) if not light else QColor(*th['ink'], 28)
                widget.setCustomBackgroundColor(track, track)
            elif kind == 'switch':
                accent = QColor(th['accent'])
                widget.setCheckedIndicatorColor(accent, accent)
            elif kind == 'titlebtn':
                color = QColor('#ffffff') if not light else QColor(*th['ink'], 210)
                widget.setNormalColor(color)
                widget.setHoverColor(color)
                widget.setPressedColor(color)
            elif kind == 'scrollbar':
                widget.handle.setDarkColor(QColor(*th['ink'], 64 if light else 38))
                widget.groove.darkBackgroundColor = QColor(0, 0, 0, 0)
            elif kind == 'native_scrollbar':
                widget.setStyleSheet(scroll_style())
            elif kind == 'page':
                opaque = bool(widget.property('studioOpaque'))
                rules = _page_stylesheet(widget, opaque)
                if widget.styleSheet() != rules:
                    widget.setStyleSheet(rules)
            else:
                _set_control_rules(widget, kind)
            live.append((ref, kind))
        except RuntimeError:
            continue
    _MODE_STYLED[:] = live


def _flatten_fluent_sources():
    """Fluent's lazy theme pass re-registers hidden widgets with their own
    StyleSheetCompose as the new source, nesting one level per switch.
    Unwrap back to a flat list so content() stays shallow."""
    try:
        from qfluentwidgets.common.style_sheet import styleSheetManager, StyleSheetCompose
    except Exception:
        return
    for widget, compose in list(styleSheetManager.widgets.items()):
        if not isinstance(compose, StyleSheetCompose):
            continue
        flat, stack = [], list(compose.sources)
        while stack:
            src = stack.pop(0)
            if isinstance(src, StyleSheetCompose):
                stack[:0] = list(src.sources)
            elif src not in flat:
                flat.append(src)
        if flat != compose.sources:
            styleSheetManager.widgets[widget] = StyleSheetCompose(flat)


def apply_ui_mode(theme_id='auto'):
    """切换主题：全局调色板、Fluent 主题、注册控件与窗口重绘一次做完。"""
    active = materials.apply_theme_tokens(theme_id)
    light = materials.is_light()
    try:
        # Set the accent before the one Fluent refresh; hidden controls are
        # polished on their next show by Fluent's built-in dirty-qss watcher.
        from qfluentwidgets import qconfig
        qconfig.set(qconfig.themeColor, QColor(materials.palette()['accent']), save=False)
        setTheme(Theme.LIGHT if light else Theme.DARK, save=False, lazy=True)
        _flatten_fluent_sources()
    except Exception:
        pass
    app = QApplication.instance()
    if app is not None:
        apply_palette(app, light)
    materials.apply_theme_to_labels()
    try:
        materials.restyle_theme_buttons()
    except Exception:
        pass
    refresh_mode_styles()
    materials.run_theme_callbacks()
    if app is not None:
        for widget in app.topLevelWidgets():
            try:
                widget.update()
            except Exception:
                pass
    return active


class SettingSurface:
    """Palette-only paint override; all interaction/layout comes from Fluent."""
    def paintEvent(self, event):
        painter = QPainter(self)
        paint_surface(self, painter, hover=getattr(getattr(self, '_studio_motion', None), 'amount', 0))
        # 浅色主题下补一层柔白：设置卡与色彩背景拉开层级（贴合设计稿的白卡质感）。
        try:
            from . import materials
            if materials.is_light():
                from PyQt5.QtCore import Qt as _Qt, QRectF as _QRectF
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(_Qt.NoPen)
                painter.setBrush(QColor(255, 255, 255, 110))
                painter.drawRoundedRect(_QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 16, 16)
        except Exception:
            pass


def _apply_extra_focus_rule(widget):
    """U8：三类主题 QSS 之外的可聚焦控件补焦点环（Tab 可见性）。

    追加而非替换已有 stylesheet；_studioFocusRule 标记保证幂等，
    style_button 等提前设置 studioStyled 的控件也走这条分支。
    """
    if not isinstance(widget, (QToolButton, QCheckBox, QRadioButton, QListWidget)):
        return
    if widget.property('_studioFocusRule'):
        return
    if isinstance(widget, QListWidget) and not widget.styleSheet():
        # 列表控件的外观由应用级样式表托管；这里追加焦点环会把那份整块顶掉
        # （列表退回调色板白底）。代价是列表自身不带焦点环——基线里这类列表
        # 的焦点环本来就会被 Fluent 抛光覆盖，渲染结果不变。
        return
    try:
        accent = materials.palette()['accent']
        rule = ' QWidget:focus {border:1px solid %s;}' % accent
        widget.setStyleSheet((widget.styleSheet() or '').rstrip() + '\n' + rule)
        widget.setProperty('_studioFocusRule', True)
    except RuntimeError:
        pass


def style_controls(root):
    """控件皮肤唯一入口（U9）：转发到 control_skin，保持对外签名不变。"""
    from .components.control_skin import control_skin
    control_skin(root)


def _page_stylesheet(page, opaque_window):
    background = 'transparent'
    if opaque_window:
        th = materials.palette()
        background = 'qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 %s,stop:1 %s)' % (th['bg1'], th['bg2'])
    return ("QWidget {font-family:%s;} #%s {background:%s;}"
            "QScrollArea, #settingsContent {background:transparent; border:0;}"
            "QSplitter::handle {background:transparent;}") % (css_font_families(), page.objectName(), background)


def style_page(page, opaque_window=None):
    """页面皮肤唯一入口（U9）：只做「页面背景 + 字体族」，转发到 control_skin。"""
    from .components.control_skin import skin_page
    skin_page(page, opaque_window)


class ScrollHover(QObject):
    def __init__(self, bar):
        super().__init__(bar)
        bar.installEventFilter(self)

    def eventFilter(self, bar, event):
        if event.type() in (QEvent.Enter, QEvent.Leave):
            light = materials.is_light()
            alpha = (110 if light else 77) if event.type() == QEvent.Enter else (64 if light else 38)
            bar.handle.setDarkColor(QColor(*materials.palette()['ink'], alpha))
        return False
