"""高保真界面零件：圆角卡片、胶囊、主题磁贴与圆形强调色选择器。

仅承载视觉构建，不触碰任何后端业务；所有颜色取自当前主题调色板。
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import materials
from .motion import WidgetMotion
from .tokens import px


def colors() -> dict:
    th = materials.palette()
    return {
        'bg': '#0B0F1D' if not th['light'] else '#F5F7FA',
        'surface': '#151C31' if not th['light'] else '#FFFFFF',
        'surface_alt': '#111827' if not th['light'] else '#F8FAFD',
        'border': materials.rgba(th['border']),
        'text1': th['text1'],
        'text2': th['text2'],
        'text3': th['text3'],
        'accent': th['accent'],
        'accent2': th['accent2'],
        'accent_rgba': materials.rgba(th['accent_rgb'], 0.16),
        'light': bool(th['light']),
    }


# Local import kept late to avoid a circular import at module load.
from PyQt5.QtGui import QColor  # noqa: E402


def card(widget: QWidget, *, radius: int = 16, padding: int = 16, elevated: bool = False) -> None:
    c = colors()
    # 玻璃容器由 GlassSurface.paintEvent 自绘填充/高光/阴影；这里只设内边距，
    # 不再叠加 QSS 背景，避免双填充破坏半透明层级（DESIGN_EXTRACT R02/R13）。
    is_glass = getattr(widget, '_shell_glass', False)
    if not is_glass:
        widget.setAttribute(Qt.WA_StyledBackground, True)
        shadow = '' if not elevated else 'border-color:%s;' % materials.rgba(
            QColor(c['accent']).getRgb()[:3], 0.35)
        selector = '#%s' % widget.objectName() if widget.objectName() else 'QFrame'
        widget.setStyleSheet(
            '%s {background:%s; border:1px solid %s; %s border-radius:%dpx;}'
            % (selector, c['surface'], c['border'], shadow, px(radius)))
    layout = getattr(widget, '_hi_layout', None)
    if layout is not None:
        layout.setContentsMargins(px(padding), px(padding), px(padding), px(padding))


def card_frame(parent=None, *, radius: int = 16, padding: int = 16, elevated: bool = False) -> QFrame:
    # 整壳重建（DESIGN_EXTRACT R02）：外观首页大卡片升级为液态玻璃容器，
    # 16px 圆角 + 1px 高光描边 + 柔和环境阴影 + 半透明填充。
    # 保留 QFrame 返回类型语义（GlassSurface 继承 QFrame）与 _hi_layout 契约。
    from .components.glass_surface import GlassSurface
    # W4/R02：内容卡片用 surface.card 规范——16px 圆角 + 1px 高光 + 环境阴影，
    # 但关闭玻璃光斑折射（refraction=False），避免内容容器出现液态玻璃 defect。
    frame = GlassSurface(parent, radius=radius, elevated=True, refraction=False)
    frame._shell_glass = True
    frame.setObjectName('hiCard%d' % id(frame))
    layout = QVBoxLayout(frame)
    frame._hi_layout = layout
    card(frame, radius=radius, padding=padding, elevated=elevated)
    frame.setAttribute(Qt.WA_TranslucentBackground)
    frame._hi_motion = WidgetMotion(frame, card=True)
    return frame


def pill(text: str, parent=None, active: bool = False) -> QPushButton:
    c = colors()
    button = QPushButton(text, parent)
    button.setCursor(Qt.PointingHandCursor)
    # V6：胶囊定高 30px（radius 15 = 全圆角），字号 13px / 行高 20px，
    # 文字在 30px 内垂直居中，不再被纵向裁切。
    button.setFixedHeight(px(30))
    font = button.font()
    font.setPixelSize(px(13))
    button.setFont(font)
    button.setObjectName('hiPill')
    button.setProperty('pillActive', bool(active))
    button.setStyleSheet(_pill_qss(active))
    return button


def _pill_qss(active: bool) -> str:
    c = colors()
    # 高度由 pill() 的 setFixedHeight(px(30)) 决定；QSS 里不能再写 min-height，
    # 否则 Qt 会用 QSS 的最小高度顶掉定高（实测会被压到 22px 并裁切文字）。
    if active:
        return ('#hiPill {background:%s; color:#FFFFFF; border:1px solid %s; '
                'border-radius:%dpx; padding:0 %dpx; font-size:%dpx; font-weight:600;}'
                % (c['accent'], c['accent'], px(15), px(12), px(13)))
    return ('#hiPill {background:transparent; color:%s; border:1px solid %s; '
            'border-radius:%dpx; padding:0 %dpx; font-size:%dpx;}'
            ' #hiPill:hover {background:%s; color:%s;}'
            % (c['text2'], c['border'], px(15), px(12), px(13),
               c['accent_rgba'], c['text1']))


def repaint_pill(button: QPushButton, active: bool) -> None:
    button.setProperty('pillActive', bool(active))
    button.setStyleSheet(_pill_qss(active))


def theme_tile(parent, theme_id: str, title: str, subtitle: str, preview: str,
               selected: bool = False) -> QFrame:
    """主题模式大卡片：色块预览 + 标题 + 说明 + 选中勾。"""
    c = colors()
    tile = QFrame(parent)
    tile.setObjectName('themeTile' + theme_id)
    tile.setAttribute(Qt.WA_StyledBackground, True)
    tile.setCursor(Qt.PointingHandCursor)
    tile.setMinimumHeight(px(146))
    layout = QVBoxLayout(tile)
    layout.setContentsMargins(px(14), px(14), px(14), px(14))
    layout.setSpacing(px(8))
    preview_widget = QFrame(tile)
    preview_widget.setFixedHeight(px(58))
    preview_widget.setAttribute(Qt.WA_StyledBackground, True)
    preview_widget.setStyleSheet(
        'QFrame {background:%s; border:1px solid %s; border-radius:%dpx;}'
        % (preview, c['border'], px(10)))
    title_label = QLabel(title, tile)
    title_label.setStyleSheet('color:%s; font-size:%dpx; font-weight:600; background:transparent;'
                              % (c['text1'], px(13)))
    subtitle_label = QLabel(subtitle, tile)
    subtitle_label.setStyleSheet('color:%s; font-size:%dpx; background:transparent;'
                                 % (c['text3'], px(11)))
    subtitle_label.setWordWrap(True)
    layout.addWidget(preview_widget)
    layout.addWidget(title_label)
    layout.addWidget(subtitle_label)
    layout.addStretch(1)
    # W4.6：选中态右上 ✓ 角标（选中时显示）。
    check = QLabel('✓', tile)
    check.setObjectName('themeTileCheck')
    check.setFixedSize(px(24), px(24))
    check.setAlignment(Qt.AlignCenter)
    check.setStyleSheet('color:%s; font-size:%dpx; font-weight:700; background:transparent;'
                        % (c['accent'], 16))
    check.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    tile._theme_check = check
    select_theme_tile(tile, selected)
    tile.mousePressEvent = lambda event, t=tile: t.clicked.emit()
    # QFrame has no clicked signal; install a small dynamic signal holder instead.
    from PyQt5.QtCore import pyqtSignal, QObject

    if not hasattr(tile, '_clicked_holder'):
        class _Holder(QObject):
            clicked = pyqtSignal()

        tile._clicked_holder = _Holder(tile)
        tile.clicked = tile._clicked_holder.clicked
    tile.mousePressEvent = lambda event, t=tile: t.clicked.emit()
    # W4.6：卡片尺寸变化时把 ✓ 角标重新定位到右上角。
    _orig_resize = tile.resizeEvent

    def _theme_tile_resize(event, t=tile):
        check = getattr(t, '_theme_check', None)
        if check is not None:
            check.move(t.width() - check.width() - px(8), px(6))
        try:
            _orig_resize(event)
        except TypeError:
            pass

    tile.resizeEvent = _theme_tile_resize
    # 现代卡片质感：hover 轻微抬升 + 投影加深，强化可点击反馈。
    tile._hi_motion = WidgetMotion(tile, card=True)
    return tile


def select_theme_tile(tile: QFrame, selected: bool) -> None:
    c = colors()
    name = tile.objectName() or 'themeTile'
    border = c['accent'] if selected else c['border']
    # 未选中时 hover 用强调色的弱化描边提示可点击；已选中保持强调色描边常驻。
    hover_border = c['accent'] if selected else materials.rgba(QColor(c['accent']).getRgb()[:3], 0.55)
    hover_bg = c['surface'] if selected else materials.rgba(QColor(c['accent']).getRgb()[:3], 0.08)
    tile.setProperty('tileSelected', bool(selected))
    tile.setStyleSheet(
        '#%s {background:%s; border:2px solid %s; border-radius:%dpx;}'
        '#%s:hover {border:2px solid %s; background:%s;}'
        % (name, c['surface'], border, px(16),
           name, hover_border, hover_bg))
    # W4.6：✓ 角标随选中态显示、定位在卡片右上角。
    check = getattr(tile, '_theme_check', None)
    if check is not None:
        check.setVisible(bool(selected))
        check.move(tile.width() - check.width() - px(8), px(6))


def accent_orb(parent, color: str, tooltip: str, selected: bool = False) -> QPushButton:
    c = colors()
    orb = QPushButton('', parent)
    orb.setObjectName('accentOrb')
    orb.setCursor(Qt.PointingHandCursor)
    orb.setToolTip(tooltip)
    orb.setFixedSize(px(32), px(32))
    orb.setProperty('orbColor', color)
    orb.setAttribute(Qt.WA_StyledBackground, True)
    repaint_orb(orb, selected)
    return orb


def repaint_orb(orb: QPushButton, selected: bool) -> None:
    color = orb.property('orbColor') or colors()['accent']
    ring = '#FFFFFF' if colors()['light'] else colors()['text1']
    width = 2 if selected else 1
    # Hover 常驻一圈弱化描边（未选中时半透明），press 瞬间收紧为实色描边，给出清晰点击反馈。
    hover_ring = ring if selected else materials.rgba(QColor(ring).getRgb()[:3], 0.45)
    orb.setProperty('orbSelected', bool(selected))
    orb.setStyleSheet(
        '#accentOrb {background:%s; border:%dpx solid %s; border-radius:%dpx;}'
        '#accentOrb:hover {border:%dpx solid %s;}'
        '#accentOrb:pressed {border:%dpx solid %s;}'
        % (color, px(width), ring if selected else 'transparent', px(16),
           px(2), hover_ring, px(2), ring))


def section_title(parent, title: str, subtitle: str | None = None) -> QWidget:
    host = QWidget(parent)
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(px(4))
    title_label = QLabel(title, host)
    title_label.setMinimumWidth(0)
    title_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    title_label.setStyleSheet('color:%s; font-size:%dpx; font-weight:700; background:transparent;'
                              % (colors()['text1'], px(20)))
    layout.addWidget(title_label)
    if subtitle:
        sub = QLabel(subtitle, host)
        sub.setMinimumWidth(0)
        sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        sub.setStyleSheet('color:%s; font-size:%dpx; background:transparent;'
                          % (colors()['text3'], px(12)))
        sub.setWordWrap(True)
        layout.addWidget(sub)
    return host
