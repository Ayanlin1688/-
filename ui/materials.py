"""Cached Fluent materials with one in-memory glass transition per native drag."""
from functools import lru_cache
import math
import weakref

from PyQt5.QtCore import Qt, QRectF, QPointF, QPoint, QSize, QObject, QEvent
from PyQt5.QtGui import QColor, QFont, QFontDatabase, QPainter, QPainterPath, QPixmap, QLinearGradient, QRadialGradient, QPen
from PyQt5.QtWidgets import QApplication, QGraphicsEffect

from .palettes import THEMES, resolve as resolve_theme
from .tokens import RADIUS, px
from .fonts import resolve_font_families

ACCENT = '#3F5D8F'
BRAND_START = '#3F5D8F'
BRAND_END = '#5C77AA'
SUCCESS = '#22c55e'
WARNING = '#f59e0b'
ERROR = '#f56c6c'
SECONDARY = QColor('#5A6076')
TERTIARY = QColor('#8E94AE')
TEXT_PRIMARY = '#EEF1F8'
BG_BASE = '#090D1A'

# ---------------------------------------------------------------------------
# 多主题：所有面板 / 文字 / 描边 / 光晕颜色都从当前主题调色板取，
# 切换时调用 apply_theme_tokens()，再整体刷新注册过的控件。
LIGHT_MODE = False
THEME_ID = 'dark'
THEME = THEMES['dark']
_LABEL_REGISTRY = []
_BUTTON_REGISTRY = []
_THEME_CALLBACKS = []
_UI_FONT_FAMILY = None
_UI_FONT_DB_TOKEN = None
_UI_FONT_APP_FAMILY = None

# 强调色覆盖（设置中心四球 / 旧主题迁移）：覆盖值写回 THEMES 的四个 accent
# 字段，使 palette()['accent']、THEME['accent_rgb'] 等所有直读路径拿到同一色。
_ACCENT_OVERRIDE = None  # None = 主题默认；否则为 (r, g, b)
_BASE_ACCENT = {
    theme_id: (th['accent'], th['accent2'],
               tuple(th['accent_rgb']), tuple(th['accent2_rgb']),
               th.get('on_accent', '#FFFFFF'))
    for theme_id, th in THEMES.items()
}


def _parse_accent(rgb):
    """归一化覆盖色：(r,g,b) / '#RRGGBB' / QColor / None；非法输入按恢复默认处理。"""
    if rgb is None:
        return None
    if isinstance(rgb, QColor):
        return (rgb.red(), rgb.green(), rgb.blue())
    if isinstance(rgb, str):
        text = rgb.strip().lstrip('#')
        if len(text) == 3:
            text = ''.join(ch * 2 for ch in text)
        if len(text) != 6:
            return None
        try:
            return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            return None
    if isinstance(rgb, (tuple, list)) and len(rgb) >= 3:
        try:
            return tuple(max(0, min(255, int(v))) for v in rgb[:3])
        except (TypeError, ValueError):
            return None
    return None


def _apply_accent_override():
    """把覆盖色同步进每套主题；None 时从 _BASE_ACCENT 还原原生 accent。"""
    for theme_id, th in THEMES.items():
        base = _BASE_ACCENT[theme_id]
        if _ACCENT_OVERRIDE is None:
            accent, accent2, accent_rgb, accent2_rgb, on_accent = base
        else:
            r, g, b = _ACCENT_OVERRIDE
            accent = '#%02X%02X%02X' % (r, g, b)
            accent_rgb = (r, g, b)
            # 覆盖色下单色渐变：accent2 由主色直接派生，避免任意用户色产生
            # 与主题基调矛盾的二次配色；无覆盖时仍用各主题原生 accent2。
            accent2, accent2_rgb = accent, accent_rgb
            # 强调色上的文字色必须跟着覆盖色重算：深色主题原本固定深墨字，
            # 用户把 accent 覆盖成深蓝（#2563EB）后深墨字只有 3.45:1。
            on_accent = preferred_text_color(accent, accent2)
        th['accent'] = accent
        th['accent2'] = accent2
        th['accent_rgb'] = accent_rgb
        th['accent2_rgb'] = accent2_rgb
        th['on_accent'] = on_accent


def preferred_text_color(*backgrounds):
    """在 #FFFFFF 与 #0F172A 之间选对全部给定底色最差对比度更高的前景。"""
    rgb = []
    for value in backgrounds:
        parsed = _parse_accent(value)
        if parsed is not None:
            rgb.append(parsed)
    if not rgb:
        return '#FFFFFF'

    def worst(fg):
        return min(contrast_ratio(fg, bg) for bg in rgb)

    best = max(((255, 255, 255), (15, 23, 42)), key=worst)
    return '#%02X%02X%02X' % best


def set_accent_override(rgb):
    """设置 / 清除强调色覆盖（None）；切主题后覆盖继续生效。"""
    global _ACCENT_OVERRIDE
    _ACCENT_OVERRIDE = _parse_accent(rgb)
    _apply_accent_override()


def ui_font_family():
    """缓存界面字体族；缺少中文字体时回退到系统默认字体。"""
    global _UI_FONT_FAMILY, _UI_FONT_DB_TOKEN, _UI_FONT_APP_FAMILY
    app = QApplication.instance()
    # QFontDatabase 必须在 QApplication 创建后访问；早期导入不缓存结果。
    if app is None:
        return QFont().family() or 'Sans Serif'
    # 测试及启动阶段可能替换字体数据库对象；避免沿用另一数据库的旧结果。
    db_token = QFontDatabase
    app_family = app.font().family()
    if (_UI_FONT_FAMILY is not None and _UI_FONT_DB_TOKEN is db_token
            and _UI_FONT_APP_FAMILY == app_family):
        return _UI_FONT_FAMILY
    try:
        _UI_FONT_FAMILY = resolve_font_families(QFontDatabase().families())[0]
    except (RuntimeError, OSError):
        _UI_FONT_FAMILY = app.font().family() or QFont().family() or 'Sans Serif'
    _UI_FONT_DB_TOKEN = db_token
    _UI_FONT_APP_FAMILY = app_family
    return _UI_FONT_FAMILY


def apply_theme_tokens(theme_id):
    """激活主题调色板；返回实际生效的主题 id。"""
    global THEME_ID, THEME, LIGHT_MODE
    THEME_ID = resolve_theme(theme_id)
    THEME = THEMES[THEME_ID]
    LIGHT_MODE = bool(THEME.get('light'))
    _apply_accent_override()  # 切主题不丢覆盖色
    return THEME_ID


def palette():
    return THEME


# ---------------------------------------------------------------------------
# Reduce Transparency（DESIGN_EXTRACT R10）：glass=False 时所有玻璃面切到
# 不透明兜底（保留圆角 / 1px 高光描边 / 阴影，移除透明与模糊）。
# 与 motion.reduced_motion() 同构的全局读写开关，由 appearance.blur 驱动。
GLASS_ENABLED = True


def set_glass_enabled(enabled: bool) -> None:
    global GLASS_ENABLED
    GLASS_ENABLED = bool(enabled)


def glass_enabled() -> bool:
    return GLASS_ENABLED


def aura_points():
    """液态玻璃环境双光斑（DESIGN_EXTRACT R15）：主色，左上 + 右下。

    - 强度：dark 10% / light 7%（相对不透明度的叠加 alpha）；
    - 返回 ``(nx, ny, rgb, alpha255)``，nx/ny 为相对玻璃矩形的归一化锚点；
    - ``GlassSurface`` 每次 paintEvent 用当前 rect 即时换算锚点并做采样偏移
      折射，窗口/卡片几何变化实时联动，不使用任何静态贴图。

    颜色取当前主题强调色，零硬编码色值。
    """
    strength = 0.07 if LIGHT_MODE else 0.10
    alpha = round(255 * strength)
    ar, ag, ab = (int(v) for v in THEME['accent_rgb'])
    return (
        (0.18, 0.12, (ar, ag, ab), alpha),
        (0.82, 0.88, (ar, ag, ab), alpha),
    )


def _card_bg_rgb():
    """当前主题统计卡的实际底色：窗口底色 bg2 叠加半透明 surface 叠层。

    ``THEME['surface']`` 只是玻璃叠层 tint（部分 dark 主题 RGB 近白但 alpha 仅 12），
    直接拿它的 RGB 当底色会严重误判对比度。真实底色须与 bg2 按 alpha 混合。
    """
    def _hx(s):
        return tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))
    base = _hx(THEME['bg2'])
    surf = THEME['surface']
    a = surf[3] / 255.0
    return tuple(round(surf[i] * a + base[i] * (1 - a)) for i in range(3))


def _ensure_contrast(rgb, bg, target=4.7):
    """沿明度轴微调 ``rgb``，使其对 ``bg`` 的对比度 ≥ ``target``（保留色相）。

    暗底提亮、亮底压暗；已达标则原样返回，因此默认 dark 主题视觉零变化。
    这样四语义色在全部 10 套主题下都满足「正文 ≥4.5:1」（留 0.2 余量）。
    """
    def _lum(c):
        ch = []
        for v in c[:3]:
            x = v / 255.0
            ch.append(x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4)
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    bg_l = _lum(bg)
    brighten = bg_l < 0.5
    cand = rgb
    for step in range(101):
        t = step / 100.0 * 0.9
        if brighten:
            cand = tuple(round(c + (255 - c) * t) for c in rgb)
        else:
            cand = tuple(round(c * (1 - t)) for c in rgb)
        l = _lum(cand)
        hi, lo = max(l, bg_l), min(l, bg_l)
        if (hi + 0.05) / (lo + 0.05) >= target:
            return cand
    return cand


def semantic_colors():
    """统计卡四色语义 token（W4/R06）：accent / success / warning / secondary。

    返回 ``(名称, RGB三元组)`` 四元组，按当前主题挑选：
    - accent    主色（任务进度），取主题强调色；
    - success   成功绿（今日完成）；
    - warning   警示橙（待处理）；
    - secondary 次要灰蓝（成功率）。

    深色主题用较亮的一档，浅色主题用较暗的一档；再经 ``_ensure_contrast`` 相对
    当前主题卡片底色（``_card_bg_rgb``）校正，保证作为「文字/进度条前景」时
    正文对比度 ≥ 4.5:1（逐主题实测数字见 tests 的 contrast 审计）。
    """
    light = LIGHT_MODE
    bg = _card_bg_rgb()
    accent = tuple(int(v) for v in THEME['accent_rgb'])
    if light:
        success, warning, secondary = (22, 163, 74), (194, 120, 3), (71, 85, 105)
    else:
        success, warning, secondary = (126, 220, 159), (245, 195, 107), (169, 177, 193)
    return (
        ('accent', _ensure_contrast(accent, bg)),
        ('success', _ensure_contrast(success, bg)),
        ('warning', _ensure_contrast(warning, bg)),
        ('secondary', _ensure_contrast(secondary, bg)),
    )


def contrast_ratio(fg, bg):
    """WCAG 相对亮度对比度（fg/bg 为 RGB 三元组），供统计卡语义色审计。"""
    def luminance(rgb):
        channels = []
        for value in rgb[:3]:
            c = value / 255.0
            channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def accent_color():
    """当前主色（覆盖已同步进 THEME，palette() 直读同样拿到覆盖色）。"""
    return THEME['accent']


def accent2_color():
    """当前渐变末端色（覆盖时由主色派生）。"""
    return THEME['accent2']


def accent_rgb():
    """当前主色 RGB 三元组（覆盖已同步进 THEME）。"""
    return THEME['accent_rgb']


def text_color(level=1):
    return THEME.get(f'text{max(1, min(3, int(level)))}', THEME['text1'])


def frame_line_color():
    """窗口圆角描边（1px 高光/墨线）。"""
    return QColor(*THEME['frame'])


def acrylic_tint():
    """高斯模糊模式的窗口着色（RRGGBBAA，供系统亚克力 API 使用）。"""
    return THEME['acrylic']


def nav_background():
    """左侧导航栏底色（rgba 字符串）。"""
    return THEME['nav']

TEXT_COLOR_MAP = {
    '#f5f5f5': '#1A1D24', '#F5F5F7': '#1A1D24', '#F4F5F7': '#1A1D24', '#EDEDF0': '#1A1D24',
    '#ffffff': '#111420', '#FFFFFF': '#111420', '#E5E7EB': '#2A2F3A', '#C7CCD6': '#3A4150',
    '#f0f0f5': '#1A1D24', '#9AA6B8': '#4A5468',
    '#9ca3af': '#4F586A', '#9CA3AF': '#4F586A', '#8B93A3': '#4A5468', '#8b93a3': '#4A5468',
    '#6B7280': '#515B6C', '#7A8294': '#515B6C', '#92929b': '#5E6878',
    '#454B5A': '#9AA3B2', '#4B5563': '#8A93A2', '#D6DBFF': '#3A416E',
}

# 深色主题下把偏灰的辅助文字整体提亮（2026-09 P1 对比度审计：再抬一档，低亮度环境可读）。
DARK_TEXT_MAP = {
    '#9ca3af': '#B0B8C8', '#9CA3AF': '#B0B8C8',
    '#8B93A3': '#A8B0C0', '#8b93a3': '#A8B0C0',
    '#6B7280': '#8F98AB', '#7A8294': '#99A2B4',
    '#92929b': '#A6ABB6', '#9AA6B8': '#AEB8C8',
}


def set_light_mode(enabled):
    global LIGHT_MODE
    LIGHT_MODE = bool(enabled)


def is_light():
    return LIGHT_MODE


def map_text_color(color):
    """把基础文字色映射到当前主题：浅色主题映射为深色文字，深色主题按需提亮。"""
    mapping = TEXT_COLOR_MAP if LIGHT_MODE else DARK_TEXT_MAP
    if isinstance(color, QColor):
        return QColor(mapping.get(color.name(), color.name()))
    return mapping.get(str(color), str(color))


def register_label(widget, color):
    # Fluent reinstalls its custom QSS when a hidden label is shown. Keep both
    # colors there too, so that deferred polishing cannot restore the old mode.
    base = color.name() if isinstance(color, QColor) else str(color)
    widget.setTextColor(QColor(TEXT_COLOR_MAP.get(base, base)),
                        QColor(DARK_TEXT_MAP.get(base, base)))
    _LABEL_REGISTRY.append((weakref.ref(widget), color))


def register_button(button, primary=False):
    _BUTTON_REGISTRY.append((weakref.ref(button), primary))


def register_theme_callback(callback):
    target = getattr(callback, '__self__', None)
    func = getattr(callback, '__func__', callback)
    if target is not None:
        _THEME_CALLBACKS.append((weakref.ref(target), func))
    else:
        _THEME_CALLBACKS.append((None, callback))


def run_theme_callbacks():
    alive = []
    for target_ref, func in list(_THEME_CALLBACKS):
        try:
            if target_ref is None:
                func()
            else:
                target = target_ref()
                if target is not None:
                    func(target)
                else:
                    continue  # 宿主已销毁：剔除死引用（注册表只增不删会让主题切换线性变慢）
        except RuntimeError:
            continue  # 宿主已析构：剔除
        except Exception:
            pass
        alive.append((target_ref, func))
    _THEME_CALLBACKS[:] = alive


def ink(alpha):
    """描边 / 悬停等叠加色：深色主题用白、浅色主题用墨色。"""
    return QColor(*THEME['ink'], alpha)


# ---------------------------------------------------------------------------
# surface.card：内容卡实心填充（U4-4）。
# 统计卡原来在深色下只有 ink(14) 微染，与页面底色几乎同色；这里给一档
# 明确比底色亮一级的实心填充，浅色保持纯白，深色用 #171C25 @92%。
SURFACE_CARD = {
    'light': (255, 255, 255, 235),
    'dark': (23, 28, 37, 235),
}


def card_fill():
    """surface.card：内容卡实心填充（深色 #171C25@92%，浅色纯白@92%）。"""
    return QColor(*SURFACE_CARD['light' if LIGHT_MODE else 'dark'])


# ---------------------------------------------------------------------------
# surface.floating（R12 / EP12-03）：独立悬浮玻璃岛。
# 这是 Qt 二维近似——用渐变叠加模拟 32px 背景模糊，不做真高斯；
# 圆角 / 距底 / 填充透明度全部集中在此，界面层只取 token，不散落魔数。
SURFACE_FLOATING = {
    'blur': 32,
    'radius': 20,
    'bottom_gap': 24,
    'highlight': 1,
    'fill_light_alpha': round(255 * 0.92),
    'fill_dark_alpha': round(255 * 0.88),
    'blur_alpha': 26,
    # EP11③④：上缘内侧反光高度 / 底缘厚度线索线宽（均为设计 token，随 px 缩放）。
    'inner_reflect': 24,
    'thickness': 1,
}


def _clamp01(value):
    return max(0.0, min(1.0, float(value)))


def floating_inner_reflect(press=0.0):
    """上缘内侧反光色：取当前主题高光/墨色，按压时克制减弱（EP11③）。

    alpha 由主题 ``highlight`` 推导，不散落硬编码色值；glass=False 时本函数
    只提供叠加高光，绝不改写 ``floating_fill()`` 的 alpha=255 兜底。
    """
    th = palette()
    strength = _clamp01(press)
    base = max(8, min(56, round(th.get('highlight', 30) * 1.3)))
    alpha = round(base * (1.0 - 0.72 * strength))
    rgb = tuple(th['ink'][:3])
    return QColor(rgb[0], rgb[1], rgb[2], alpha)


def floating_thickness(press=0.0):
    """底缘 1px 厚度线索色：暗侧取主题 frame/ink，按压时加深（EP11③）。"""
    th = palette()
    strength = _clamp01(press)
    rgb = tuple(th['ink'][:3]) if LIGHT_MODE else tuple(th['frame'][:3])
    base = max(10, min(64, round(th.get('highlight', 30) * 1.1)))
    alpha = min(255, round(base * (1.0 + 0.85 * strength)))
    return QColor(rgb[0], rgb[1], rgb[2], alpha)


def paint_floating_inner_reflect(painter, rect, path, press=0.0):
    """沿浮层上缘向内 24px 的线性渐变，只落在裁剪形状内，不做整圈描边。"""
    height = px(SURFACE_FLOATING['inner_reflect'])
    color = floating_inner_reflect(press)
    gradient = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + height))
    gradient.setColorAt(0, color)
    faded = QColor(color)
    faded.setAlpha(0)
    gradient.setColorAt(1, faded)
    painter.fillPath(path, gradient)


def paint_floating_thickness(painter, rect, press=0.0):
    """浮层底缘单条 1px 暗线，与上缘高光对应形成厚度感。"""
    line = max(1, px(SURFACE_FLOATING['thickness']))
    painter.save()
    painter.setPen(QPen(floating_thickness(press), line))
    painter.drawLine(QPointF(rect.left() + line, rect.bottom() - line / 2.0),
                     QPointF(rect.right() - line, rect.bottom() - line / 2.0))
    painter.restore()


def floating_fill(hover=0):
    """悬浮岛填充：light 92% / dark 88%；glass=False 恒为 alpha=255。"""
    if LIGHT_MODE:
        rgb = tuple(int(v) for v in THEME['surface'][:3])
        alpha = SURFACE_FLOATING['fill_light_alpha']
    else:
        rgb = tuple(int(v) for v in QColor(THEME['bg2']).getRgb()[:3])
        alpha = SURFACE_FLOATING['fill_dark_alpha']
    if not GLASS_ENABLED:
        return QColor(rgb[0], rgb[1], rgb[2], 255)
    return QColor(rgb[0], rgb[1], rgb[2], min(255, alpha + round(THEME['surface_add'] * hover)))


def paint_floating_blur(painter, rect, path):
    """多层半透明环带近似 32px 背景模糊；glass=False 时完全跳过。"""
    if not GLASS_ENABLED:
        return
    blur = px(SURFACE_FLOATING['blur'])
    radius = px(SURFACE_FLOATING['radius'])
    steps = 4
    for step in range(steps, 0, -1):
        grow = max(1, round(blur * step / steps))
        alpha = round(SURFACE_FLOATING['blur_alpha'] * (steps - step + 1) / steps)
        outer = QPainterPath()
        outer.addRoundedRect(QRectF(rect.adjusted(-grow, -grow, grow, grow)),
                             radius + grow, radius + grow)
        painter.fillPath(outer.subtracted(path), ink(alpha))


def surface_fill(hover=0):
    r, g, b, base = THEME['surface']
    return QColor(r, g, b, min(255, base + round(THEME['surface_add'] * hover)))


def opaque_surface_rgb():
    """不透明兜底（glass=False）可用的「surface 实底」RGB。

    ``THEME['surface']`` 在玻璃皮肤里可能只是白色叠层 tint（alpha 很低）：
    直接把它当不透明填充色，深色皮肤的整片内容区会变成近白，而 text1 仍是浅色，
    正文直接看不见。alpha ≥ 200 的实底皮肤语义正确，原样返回；低 alpha 的
    tint 皮肤改走与 ``_card_bg_rgb()`` 同一口径的合成色（bg2 上叠 surface），
    得回真正的深色底色。
    """
    surf = THEME['surface']
    if surf[3] >= 200:
        return tuple(int(v) for v in surf[:3])
    return _card_bg_rgb()


def surface_border(hover=0, elevated=False):
    if elevated and not LIGHT_MODE:
        return QColor(*THEME['border_elev'])
    r, g, b, base = THEME['border']
    return QColor(r, g, b, min(255, base + round(THEME['border_add'] * hover)))


# ---------------------------------------------------------------------------
# U9：控件皮肤 token（按钮 / 输入框 / 文本浏览器三类的填充、描边与悬停层级）
#
# 结构按 主题模式 × 控件种类 × 状态 组织，是这三类控件配色的唯一来源：
# theme._theme_rules 不再内联任何 rgba/hex 字面量，全部经 control_skin_color()
# 取值。主按钮禁用档为提升可读性已做过对比度收紧（浅色 ink 0.06/0.65、
# 深色 accent 0.18/white 0.52），与早期散点字面量不再逐项相同；这里没有直接
# 复用 surface_fill()/surface_border()——那两档是「玻璃表面 / 发丝描边」的
# 不透明材质，与控件的白色叠加层（深色 7%/11%、浅色纯白）不是同一档语义。
#
# 取值语法：
#   '#RRGGBB'            → 原样返回
#   (r, g, b, a)         → rgba(r,g,b,a)
#   (通道名, alpha)       → 由当前主题解出 rgb 后拼 rgba，通道见 _CONTROL_CHANNELS
_CONTROL_CHANNELS = ('ink', 'line', 'accent', 'white', 'black')

CONTROL_SKIN = {
    'light': {
        'primary': {
            'border': ('accent', 0.65),
            'hover_border': ('accent', 0.95),
            'disabled_fill': ('ink', 0.06),
            'disabled_text': ('ink', 0.65),
            'disabled_border': ('accent', 0.32),
        },
        'push': {
            'fill': '#FFFFFF',
            'border': ('line', 0.24),
            'hover_fill': ('accent', 0.06),
            'hover_border': ('accent', 0.35),
            'text': '@text1',
            'disabled_text': ('ink', 0.38),
            'disabled_fill': ('ink', 0.04),
        },
        'input': {
            'fill': (255, 255, 255, 0.92),
            'border': ('line', 0.24),
            'focus_border': ('accent', 0.88),
            'focus_fill': '#FFFFFF',
            'text': '@text1',
            'disabled_text': ('ink', 0.42),
            'disabled_fill': (241, 245, 249, 0.8),
            'spin_hover': ('accent', 0.14),
        },
        'browser': {
            'fill': (255, 255, 255, 0.88),
            'border': ('line', 0.2),
            'text': '@text2',
        },
    },
    'dark': {
        'primary': {
            'border': ('accent', 0.55),
            'hover_border': ('accent', 0.88),
            'disabled_fill': ('accent', 0.18),
            'disabled_text': ('white', 0.52),
            'disabled_border': ('white', 0.08),
        },
        'push': {
            'fill': ('white', 0.07),
            'border': ('white', 0.13),
            'hover_fill': ('white', 0.11),
            'hover_border': ('white', 0.22),
            'text': 'white',
            'disabled_text': ('white', 0.4),
            'disabled_fill': ('white', 0.02),
        },
        'input': {
            'fill': ('white', 0.07),
            'border': ('white', 0.13),
            'focus_border': ('accent', 0.88),
            'focus_fill': ('white', 0.1),
            'text': 'white',
            'disabled_text': ('white', 0.4),
            'disabled_fill': '',
            'spin_hover': ('accent', 0.18),
        },
        'browser': {
            'fill': ('black', 0.38),
            'border': ('white', 0.1),
            'text': ('white', 0.78),
        },
    },
}


def control_skin_color(kind, key, th=None):
    """取控件皮肤 token 并格式化成 QSS 颜色字符串。

    th 为 palette() 结构；缺省取当前主题。取值语法：
      ''                    → 空串（该状态在本模式无此规则）
      '#RRGGBB'             → 原样
      '@text1' / '@text2'   → 直接引用 palette 的文字色字符串
      (r, g, b, a)          → rgba(r,g,b,a)
      (通道名, alpha)        → 由当前主题解出 rgb 后拼 rgba
    同一 (kind, key) 在明暗两套里必须都存在，缺省直接 KeyError
    （宁可在开发期炸，也不要静默回退到旧字面量）。
    """
    th = th or palette()
    mode = 'light' if th.get('light') else 'dark'
    value = CONTROL_SKIN[mode][kind][key]
    if isinstance(value, str):
        return th[value[1:]] if value.startswith('@') else value
    if len(value) == 4:
        return 'rgba(%d,%d,%d,%s)' % value
    channel, alpha = value
    if channel == 'white':
        rgb = (255, 255, 255)
    elif channel == 'black':
        rgb = (0, 0, 0)
    elif channel == 'ink':
        rgb = th['ink']
    elif channel == 'line':
        rgb = th.get('line', th['ink'])
    elif channel == 'accent':
        rgb = th['accent_rgb']
    else:
        raise KeyError('unknown control skin channel: %s' % channel)
    return 'rgba(%d,%d,%d,%s)' % (rgb[0], rgb[1], rgb[2], alpha)


def apply_theme_to_labels():
    # Fluent selects the registered light/dark pair in its theme pass. Avoid
    # repolishing every label a second time, including labels on hidden pages.
    alive = []
    for ref, color in list(_LABEL_REGISTRY):
        widget = ref()
        if widget is None:
            continue  # 已销毁的弱引用：剔除
        try:
            widget.objectName()  # Validate the C++ object before retaining it.
        except (RuntimeError, AttributeError):
            continue  # 控件已析构或类型不符：剔除
        alive.append((ref, color))
    _LABEL_REGISTRY[:] = alive


def _parse_css_color(value):
    """把 QSS 颜色（#hex / rgb() / rgba()）解析成 QColor；失败返回 None。"""
    text = str(value or '').strip()
    if not text:
        return None
    color = QColor(text)
    if color.isValid():
        return color
    lowered = text.lower()
    if lowered.startswith(('rgb(', 'rgba(')) and text.endswith(')'):
        parts = [part.strip() for part in text[text.find('(') + 1:-1].split(',')]
        if len(parts) >= 3:
            try:
                red, green, blue = (max(0, min(255, int(float(part)))) for part in parts[:3])
                alpha = 1.0
                if len(parts) >= 4:
                    raw = parts[3]
                    alpha = float(raw[:-1]) / 100.0 if raw.endswith('%') else float(raw)
                return QColor(red, green, blue, max(0, min(255, round(alpha * 255))))
            except ValueError:
                return None
    return None


def disabled_icon_tint(bg, text_token, icon_opacity):
    """按图标库禁用态透明度预补偿图标 RGB，使其最终合成色等于禁用文字合成色。

    ``bg`` 是禁用填充叠在底色上的合成色；``text_token`` 是带 alpha 的禁用
    文字色；``icon_opacity`` 是 qfluentwidgets 实际绘制禁用图标时叠加的
    透明度（浅色 0.9 / 深色 0.786）。返回不透明 hex：图标再叠 ``icon_opacity``
    后与文字按自身 alpha 合成到同一底色上的结果一致。
    """
    base = QColor(bg) if not isinstance(bg, QColor) else QColor(bg)
    if not base.isValid():
        base = QColor('#FFFFFF')
    text = text_token if isinstance(text_token, QColor) else _parse_css_color(text_token)
    if text is None:
        text = QColor('#FFFFFF')
    opacity = float(icon_opacity) or 1.0
    ratio = text.alphaF() / opacity
    channels = []
    for source, target in ((text.red(), base.red()), (text.green(), base.green()),
                           (text.blue(), base.blue())):
        channels.append(max(0, min(255, round(target + (source - target) * ratio))))
    return '#%02X%02X%02X' % tuple(channels)


def _disabled_primary_icon_color():
    """PrimaryPushButton 禁用态的图标色（已按图标透明度预补偿）。

    QSS 的 ``PrimaryPushButton:disabled`` 文字色来自 control_skin 的
    ``disabled_text``（带 alpha）；qfluentwidgets PrimaryPushButton._drawIcon
    在禁用态绘制图标时会按主题 setOpacity(0.786 深色 / 0.9 浅色)。若图标直接
    取不透明文字 RGB，图标会明显重于文字，所以这里把禁用填充叠到 bg1 上作为
    合成底，再按 ``disabled_icon_tint`` 预补偿，让图标与文字最终同档；
    强调色覆盖时 disabled_fill 的 accent 通道变化也会自动重算。
    """
    theme = THEME
    base = QColor(theme['bg1'])
    fill = _parse_css_color(control_skin_color('primary', 'disabled_fill', theme))
    if fill is not None:
        alpha = fill.alphaF()
        base = QColor(round(fill.red() * alpha + base.red() * (1 - alpha)),
                      round(fill.green() * alpha + base.green() * (1 - alpha)),
                      round(fill.blue() * alpha + base.blue() * (1 - alpha)))
    token = control_skin_color('primary', 'disabled_text', theme)
    return disabled_icon_tint(base, token, 0.9 if is_light() else 0.786)


class _PrimaryIconTintFilter(QObject):
    """按钮启用态变化时重染图标：禁用态不能沿用启用态的 on_accent。"""

    def eventFilter(self, obj, event):
        try:
            if event.type() == QEvent.EnabledChange:
                _tint_primary_button(obj)
        except (RuntimeError, AttributeError):
            pass
        return False


def _tint_primary_button(button, icon_base_type=None, color=None):
    """把单个 PrimaryPushButton 的 Fluent 图标染成 ``color``（幂等）。

    ``color`` 缺省按按钮当前状态与显式覆盖取：启用态优先
    ``button._icon_tint_color``，否则取主题 ``on_accent``；禁用态优先
    ``button._icon_disabled_tint_color``，否则取禁用文字色。
    同时在按钮上安装 EnabledChange 过滤器，setEnabled 后自动重染。
    """
    if icon_base_type is None:
        try:
            from qfluentwidgets.common.icon import FluentIconBase
        except Exception:
            return
        icon_base_type = FluentIconBase
    base = getattr(button, '_base_icon', None)
    current = getattr(button, '_icon', None)
    if isinstance(current, icon_base_type):
        # 首次着色：保存原始枚举，setIcon 之后 _icon 会变成 QIcon 无法再取回。
        base = current
        button._base_icon = base
        button._tinted_icon = None
    elif current is not None:
        tinted = getattr(button, '_tinted_icon', None)
        if tinted is not None and current is not tinted:
            # 调用方已换成自定义 QIcon：不要用旧 base 覆盖回去。
            return
    if not isinstance(base, icon_base_type):
        return
    if color is None:
        try:
            enabled = button.isEnabled()
        except (RuntimeError, AttributeError):
            return
        if enabled:
            color = getattr(button, '_icon_tint_color', None) or THEME.get('on_accent', '#FFFFFF')
        else:
            color = (getattr(button, '_icon_disabled_tint_color', None)
                     or _disabled_primary_icon_color())
    if (getattr(button, '_icon_color', None) == color
            and not isinstance(current, icon_base_type)):
        return
    try:
        tinted = base.icon(color=QColor(color))
    except (TypeError, AttributeError):
        return
    button.setIcon(tinted)
    button._tinted_icon = tinted
    button._icon_color = color
    if getattr(button, '_icon_tint_filter', None) is None:
        try:
            tint_filter = _PrimaryIconTintFilter(button)
            button.installEventFilter(tint_filter)
            button._icon_tint_filter = tint_filter
        except (RuntimeError, TypeError):
            pass


def tint_primary_icons(root=None):
    """让 PrimaryPushButton 的图标跟随当前主题 on_accent / 禁用前景色。

    qfluentwidgets 的 PrimaryPushButton 会按 Fluent 主题自行反色绘制
    FluentIconBase，不读取 QSS 的 ``color``，所以深色主题下文字已是深墨
    （on_accent）而图标仍是白色。这里把 Fluent 图标烘焙成 on_accent 的 QIcon，
    并在 ``_base_icon`` 保留原始枚举，切主题时据此重新着色；禁用态改用禁用
    前景色（与禁用文字同源的 RGB），按钮启用态变化由过滤器自动重染。按钮可用
    ``_icon_tint_color`` / ``_icon_disabled_tint_color`` 指定与自身文字同源的
    前景色（如图片生成页的固定配色）。只改图标色，不动按钮 QSS / 文字 / 背景。
    """
    try:
        from qfluentwidgets import PrimaryPushButton
        from qfluentwidgets.common.icon import FluentIconBase
    except Exception:
        return
    if root is None:
        app = QApplication.instance()
        roots = list(app.topLevelWidgets()) if app is not None else []
    else:
        roots = [root]
    seen = set()
    for widget in roots:
        candidates = []
        try:
            if isinstance(widget, PrimaryPushButton):
                candidates.append(widget)
            if hasattr(widget, 'findChildren'):
                candidates.extend(widget.findChildren(PrimaryPushButton))
        except (RuntimeError, TypeError):
            continue
        for button in candidates:
            try:
                if id(button) in seen:
                    continue
                seen.add(id(button))
                _tint_primary_button(button, FluentIconBase)
            except (RuntimeError, AttributeError):
                continue


def restyle_theme_buttons():
    from .widgets.workspace_surface import restyle_buttons
    from qfluentwidgets import setCustomStyleSheet
    restyle_buttons()
    for ref, _primary in _BUTTON_REGISTRY:
        button = ref()
        if button is not None:
            rules = button.styleSheet()
            setCustomStyleSheet(button, rules, rules)
    tint_primary_icons()


def background_brush(rect):
    gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    gradient.setColorAt(0, QColor(THEME['bg1']))
    if THEME.get('bgm'):
        gradient.setColorAt(0.5, QColor(THEME['bgm']))
    gradient.setColorAt(1, QColor(THEME['bg2']))
    return gradient


def paint_background(painter, rect, opaque=True):
    """主题基底（纵向渐变）叠加环境径向光（glow1/2 必需，glow3/4 可选）。"""
    if LIGHT_MODE or opaque:
        painter.fillRect(rect, background_brush(rect))
    else:
        tint = QColor(THEME['bg1']); tint.setAlpha(200)
        painter.fillRect(rect, tint)
    span = max(rect.width(), rect.height())
    scale = float(THEME.get('glow_scale', 1.3))
    anchors = (('glow1', rect.topLeft()), ('glow3', rect.topRight()),
               ('glow2', rect.bottomRight()), ('glow4', rect.bottomLeft()))
    for key, anchor in anchors:
        glow = THEME.get(key)
        if not glow:
            continue
        radial = QRadialGradient(anchor, span * scale)
        radial.setColorAt(0, QColor(glow[0], glow[1], glow[2], glow[3]))
        radial.setColorAt(1, QColor(glow[0], glow[1], glow[2], 0))
        painter.fillRect(rect, radial)


def paint_window_tint(painter, rect):
    """Constant-cost glass fallback during native interactive move/resize."""
    tint = acrylic_tint()
    color = QColor(*[int(tint[index:index + 2], 16) for index in (0, 2, 4, 6)])
    painter.save()
    painter.setCompositionMode(QPainter.CompositionMode_Source)
    painter.fillRect(rect, color)
    painter.restore()


def legacy_background_snapshot(window):
    """Keep a coarse, unreadable color field of the composited glass only in RAM."""
    screen = window.screen()
    if screen is None or not window.isVisible():
        return None
    margin = window._window_margins_px()
    size = window.size() - QSize(margin * 2, margin * 2)
    origin = window.mapToGlobal(QPoint(margin, margin)) - screen.geometry().topLeft()
    try:
        captured = screen.grabWindow(0, origin.x(), origin.y(), size.width(), size.height())
        if captured.isNull():
            return None
        coarse = captured.toImage().scaled(16, 10, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        captured = QPixmap.fromImage(coarse)
        return captured
    except (RuntimeError, OSError):
        return None


def window_background_snapshot(size, ratio):
    """Freeze only the decorative background, never text or interactive controls."""
    pixmap = QPixmap(max(1, math.ceil(size.width() * ratio)), max(1, math.ceil(size.height() * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        paint_background(painter, QRectF(0, 0, size.width(), size.height()), opaque=True)
    finally:
        painter.end()
    return pixmap


@lru_cache(maxsize=1)
def frost_texture():
    """Pre-softened illumination: cheap Acrylic fallback on all Windows versions."""
    pixmap = QPixmap(256, 256); pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    light = QRadialGradient(QPointF(30, 0), 270)
    light.setColorAt(0, QColor(129, 181, 240, 9))
    light.setColorAt(1, QColor(129, 181, 240, 0))
    painter.fillRect(pixmap.rect(), light)
    painter.setPen(QColor(255, 255, 255, 2))
    for y in range(0, 256, 3):
        for x in range(y % 7, 256, 7):
            painter.drawPoint(x, y)
    painter.end()
    return pixmap


def subtle_card_fill():
    """surface.card.subtle：card_fill 的轻档（alpha // 3，下限 24）。

    与 model_selector 的下拉弹层同一口径：需要「比 surface 玻璃层更明确一级、
    但不抢内容」的块面时使用（数据源卡等表单卡）。颜色仍随当前主题解析，
    切主题后自动跟随，不需要额外注册回调。
    """
    fill = card_fill()
    fill.setAlpha(max(24, fill.alpha() // 3))
    return fill


def paint_surface(widget, painter, elevated=False, hover=0):
    painter.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(widget.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
    radius = px(16)
    path = QPainterPath(); path.addRoundedRect(rect, radius, radius)
    painter.save(); painter.setClipPath(path)
    painter.fillPath(path, surface_fill(hover))
    # 调用方置 surface_subtle=True 时叠加 surface.card.subtle 块面（在描边/高光
    # 之前绘制，避免半透明填充盖掉 1px 边界）。
    if getattr(widget, 'surface_subtle', False):
        painter.fillPath(path, subtle_card_fill())
    if not LIGHT_MODE:
        painter.drawPixmap(rect, frost_texture(), QRectF(0, 0, 256, 256))
    if elevated:
        # Qt QSS has no inset box-shadow. Paint a soft 20px inset explicitly.
        _ar = THEME['accent_rgb']
        for inset in range(px(20), 0, -1):
            alpha = round(22 * math.exp(-inset/max(1, px(5))))
            color = (QColor(*THEME['ink'], round(alpha * 1.1)) if LIGHT_MODE
                     else QColor(_ar[0], _ar[1], _ar[2], alpha))
            painter.setPen(QPen(color, 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), radius, radius)
    painter.restore()
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(surface_border(hover, elevated), 0.8 if LIGHT_MODE else 1.0))
    painter.drawRoundedRect(rect, radius, radius)
    # A fine upper highlight gives the translucent surface a lit edge.
    highlight = QLinearGradient(rect.topLeft(), rect.topRight())
    highlight.setColorAt(0, QColor(255, 255, 255, 0))
    highlight.setColorAt(.45, QColor(255, 255, 255, THEME['highlight']))
    highlight.setColorAt(1, QColor(255, 255, 255, 0))
    painter.setPen(QPen(highlight, 1))
    painter.drawLine(QPointF(px(16), 1), QPointF(widget.width()-px(16), 1))


@lru_cache(maxsize=24)
def shadow_tile(hover=False, primary=False, accent=(91, 141, 239)):
    """Gaussian falloff, prepainted once and stretched with nine-slice rendering.

    v3.8.4 M5：悬停阴影按 ``m5_shadow`` 的 8→16 做**半径**渐变（2× 扩散），
    不再只靠 alpha×1.7 变浓。局部导入避免与 shell.tokens 的模块级环引用
    （shell.tokens 从本模块取 ``SURFACE_FLOATING``）。
    """
    from .shell.tokens import SHELL_MOTION
    blur_rest, blur_hover = SHELL_MOTION['m5_shadow']
    spread_scale = blur_hover / blur_rest if blur_rest > 0 else 1.0
    pixmap = QPixmap(96, 96); pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap); painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    # Two independent lobes: 0/4/12/.3 and 0/1/2/.2. Only the small cached
    # tile is rasterized; no blur ever runs on text or entire widget trees.
    for offset, radius, alpha in ((4, 12, 77), (1, 2, 51)):
        # v3.8.4 M5：hover 时按 m5_shadow 的 8→16 做半径扩散（2×）。
        # reach 必须取整——range() 不接受 float，否则在 Qt paintEvent 中抛
        # TypeError 并触发 Fatal Python error: Aborted（卡片 hover 实测）。
        reach = int(round(radius * spread_scale)) if hover else radius
        for spread in range(reach, -1, -1):
            weight = math.exp(-.5 * (spread / max(1, reach/2))**2)
            color = QColor(0, 0, 0, round(alpha * weight / max(1, reach/2)))
            if primary:
                color = QColor(accent[0], accent[1], accent[2], round(18*weight / max(1, reach/3)))
            if hover:
                color.setAlpha(min(255, round(color.alpha()*1.7)))
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(24-spread, 24+offset-spread, 48+spread*2, 48+spread*2), 12+spread, 12+spread)
    painter.end()
    return pixmap


def draw_shadow(painter, rect, hover=0, primary=False):
    extent = px(24)
    radius = RADIUS['container']
    target = rect.adjusted(-extent, -extent, extent, extent)
    # Translucent cards cannot hide the opaque centre of a shadow as an opaque
    # surface would. Cut out the whole rounded surface, not the nine-slice
    # centre alone, or the remaining 12px strips appear as a hard inner frame.
    outside = QPainterPath(); outside.addRect(target)
    surface = QPainterPath(); surface.addRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
    painter.save(); painter.setClipPath(outside.subtracted(surface))
    xs = [target.left(), rect.left()+radius, rect.right()-radius, target.right()]
    ys = [target.top(), rect.top()+radius, rect.bottom()-radius, target.bottom()]
    source = [0, 36, 60, 96]
    for active, opacity in ((False, 1-hover), (True, hover)):
        if opacity <= 0:
            continue
        painter.save(); painter.setOpacity(opacity)
        tile = shadow_tile(active, primary, tuple(THEME['accent_rgb']))
        for y in range(3):
            for x in range(3):
                if x == y == 1:
                    continue
                painter.drawPixmap(QRectF(xs[x], ys[y], xs[x+1]-xs[x], ys[y+1]-ys[y]), tile,
                    QRectF(source[x], source[y], source[x+1]-source[x], source[y+1]-source[y]))
        painter.restore()
    painter.restore()


class SurfaceShadow(QGraphicsEffect):
    """One cached, two-layer effect per card; no nested button/page effects."""
    def __init__(self, parent, primary=False):
        super().__init__(parent)
        self.hover = 0
        self.primary = primary

    def boundingRectFor(self, rect):
        return rect.adjusted(-px(16), -px(14), px(16), px(20))

    def draw(self, painter):
        pixmap, offset = self.sourcePixmap(Qt.LogicalCoordinates, QGraphicsEffect.NoPad)
        if pixmap.isNull():
            return
        dpr = pixmap.devicePixelRatioF() or 1.0  # 防御 DPR=0（回归日志多次实抓），避免除零中断绘制
        rect = QRectF(offset.x(), offset.y(), pixmap.width()/dpr, pixmap.height()/dpr)
        draw_shadow(painter, rect, self.hover, self.primary)
        painter.drawPixmap(offset, pixmap)


# 电商图上传区 / 灯箱 / 任务列表的固定配色。参考软件为浅色设计，这里做
# 主题无关的语义色集中登记；主题相关的底色/文字仍从 palette() 取。
# 测试护栏：ui/ 其余文件不得再散落十六进制颜色字面量。
ECOMMERCE = {
    'white': '#FFFFFF',
    'danger': '#EF4444',            # 删除按钮 / 错误红
    'danger_hover': '#DC2626',
    'badge_bg': (0, 0, 0, 191),     # 图片序号底 #000000bf
    'badge_text': '#FFFFFF',
    'mask': (0, 0, 0, 217),         # 灯箱遮罩 #000000d9
    'nav_bg': (15, 23, 42, 184),    # 灯箱左右箭头底 #0f172ab8
    'nav_hover': (59, 130, 246, 230),
    'close_bg': (239, 68, 68, 179),
    'close_hover': '#DC2626',
    'lightbox_light_header': '#F5F5F7',
    'lightbox_light_body': '#F9FAFB',
    'lightbox_dark_header': '#1E1E2E',
    'lightbox_dark_body': '#14141A',
    'upload_tint': (0, 122, 255, 10),   # hover 背景 #007aff0a
    'upload_border_hover': (0, 122, 255, 255),
    'brand_blue': '#007AFF',            # 参考软件的强调蓝（平台预览/灯箱 tab）
    # 白字蓝底填充专用：深色卡上 #007AFF 作前景仅 4.30:1，所以填充与前景分两个
    # token——填充用更深的 #0066CC（白字 5.57:1），描边/文字/链接仍用 brand_blue。
    'brand_blue_fill': '#0066CC',
    'brand_blue_soft': (0, 122, 255, 26),
    'chip_bg': (255, 255, 255, 20),
    'success': '#22C55E',
    'warning': '#F59E0B',
}


def rgba(rgb, alpha=None):
    """(r, g, b[, a]) → Qt 样式表可用的 rgba 字符串。"""
    red, green, blue = rgb[:3]
    if alpha is None:
        alpha = rgb[3] if len(rgb) > 3 else 255
    return 'rgba(%d,%d,%d,%s)' % (red, green, blue, alpha)


# 任务监看带 / 状态胶囊配色（浅色, 深色）双色对：颜色单一来源集中于此，
# 组件只引用键名（测试护栏：ui/ 其余文件的颜色字面量需保持收敛）。
MONITOR = {
    'live': ('#3E63C8', '#9CC2F5'),
    'title': ('#17191C', '#F4F5F7'),
    'title_error': ('#B3261E', '#F56C6C'),
    'dim': ('#5D6570', '#A9B1C1'),
    'state_failed': ('#B3261E', '#F1A0A0'),
    'state_completed': ('#2E8B57', '#7EDC9F'),
    'state_active': ('#3E63C8', '#9CC2F5'),
    'state_wait': ('#B7791F', '#EFC078'),
    'state_idle': ('#5D6570', '#A9B1C1'),
}

# 电商图制作列表 / 平台预览专用色（浅色, 深色）双色对。
# 任务列表与平台预览统一使用双色语义 token，组件经 ecommerce_color() 取用。
ECOMMERCE_UI = {
    # 单个制作页：浅色参考布局与深色主题共用语义键。
    'single_card': ('#FFFFFF', '#111A31'),
    'single_card_border': ('#E2E8F0', '#253052'),
    'selector_shadow': ('#40000000', '#80000000'),
    'single_button_border': ('#E2E8F0', '#253052'),
    'single_button_text': ('#2563EB', '#7893C4'),
    'single_button_hover': ('#EFF6FF', '#1B2440'),
    'single_empty_icon': ('#8E94AE', '#8E94AE'),
    'single_empty_text': ('#5A6076', '#B8C0D4'),
    'single_empty_secondary': ('#9C9CB8', '#8E94AE'),
    'step_active': ('#3F5D8F', '#7893C4'),
    'step_done': ('#22A65B', '#238447'),
    'step_pending': ('#5A6076', '#8E94AE'),
    'step_line': ('#E4E7EE', '#253052'),
    'step_text_on_color': ('#FFFFFF', '#FFFFFF'),
    # 单页 AI 分析状态卡：主动、完成、失败和空闲四种语义。
    'analysis_active': ('#3F5D8F', '#7893C4'),
    'analysis_active_bg': ('#E9EDF5', '#1B2440'),
    'analysis_active_border': ('#9FB3D6', '#3A4F7A'),
    'analysis_finished': ('#22A65B', '#7EDC9F'),
    'analysis_finished_bg': ('#ECF9F1', '#1D3B2A'),
    'analysis_finished_border': ('#8FD3A7', '#3E8C5D'),
    'analysis_failed': ('#CB3C45', '#FF9EA6'),
    'analysis_failed_bg': ('#FFF0F0', '#42242C'),
    'analysis_failed_border': ('#E8A1A6', '#8D4B55'),
    'analysis_idle': ('#5A6076', '#8E94AE'),
    'analysis_idle_bg': ('#F5F6FA', '#16203B'),
    'analysis_idle_border': ('#E4E7EE', '#253052'),
    'analysis_retry_bg': ('#3F5D8F', '#5C77AA'),
    'submit_pending_bg': ('#F6F8FB', '#202431'),
    'submit_running_bg': ('#EDF5FF', '#20324D'),
    'submit_failed_bg': ('#FFF0F0', '#3F242C'),
    'submit_border': ('#E5E8EF', '#41485B'),
    'submit_carousel_bg': ('#EAF2FF', '#213B65'),
    'submit_carousel_text': ('#3071CF', '#A9CBFF'),
    'submit_detail_bg': ('#F2EBFF', '#3A2B56'),
    'submit_detail_text': ('#8553C6', '#D0B4F4'),
    'submit_success': ('#22A65B', '#238447'),
    'submit_success_text': ('#FFFFFF', '#FFFFFF'),
    'submit_failure': ('#CB3C45', '#FF9EA6'),
    'completion_error': ('#CB3C45', '#FF9EA6'),
    'thumb_bg': ('#EEF1F7', '#1B1E2B'),
    'chip_bg': ('#F1F3F8', '#202330'),
    'index_bg': ('#F1F3F8', '#202330'),
    'tag_bg': ('#EAF2FF', '#17233D'),
    'preview_page': ('#F5F5F7', '#141823'),
    'preview_card': ('#FFFFFF', '#181C28'),
    'preview_text': ('#1F2329', '#E8ECF4'),
    'preview_muted': ('#8A8F99', '#A9B1C1'),
    'preview_line': ('#E8EAF0', '#41485B'),
    'preview_input': ('#F2F3F5', '#202431'),
    'preview_white': '#FFFFFF',
    # 平台预览外框与商品内容跟随应用主题。
    'preview_overlay_header': ('#FFFFFF', '#181C28'),
    'preview_overlay_border': ('#E5E8EF', '#41485B'),
    'preview_overlay_disclaimer': ('#F7F8FA', '#202431'),
    'preview_overlay_text': ('#1F2329', '#E8ECF4'),
    'preview_disclaimer_text': ('#64748B', '#A9B1C1'),
    'preview_close_bg': ('#E5484D', '#E5484D'),
    'preview_close_hover': ('#F25B60', '#F25B60'),
    'preview_sale': ('#FF2D60', '#FF2D60'),
    'preview_canvas': ('#EEF1F7', '#11151F'),
    'preview_pill_bg': ('#F2F3F5', '#202431'),
    'preview_sidebar_bg': ('#FFFFFF', '#181C28'),
    'preview_sidebar_text': ('#111827', '#E8ECF4'),
    'preview_sidebar_border': ('#E5E8EF', '#41485B'),
    'preview_sidebar_button_text': ('#4B5563', '#BBC4D4'),
    'preview_check_bg': ('#2F7CF6', '#2F7CF6'),
    'preview_badge_bg': ('rgba(0,0,0,0.55)', 'rgba(0,0,0,0.55)'),
    'preview_unchecked_bg': ('rgba(0,0,0,0.28)', 'rgba(0,0,0,0.28)'),
    'preview_hint': ('#9CA3AF', '#9CA3AF'),
    # 独立图片生成页
    'image_generation_surface': ('#FFFFFF', '#111A31'),
    'image_generation_input': ('#F8FAFC', '#16203B'),
    'image_generation_border': ('#E2E8F0', '#253052'),
    'image_generation_primary': ('#2563EB', '#7893C4'),
    'image_generation_primary_soft': ('#EFF6FF', '#1B2440'),
    'image_generation_submit': ('#2563EB', '#7893C4'),
    'image_generation_submit_hover': ('#1D4ED8', '#8EA5CE'),
    'image_generation_submit_pressed': ('#1D4ED8', '#6A85B7'),
    'image_generation_submit_disabled': ('#E2E8F0', '#253052'),
    'image_generation_cta_start': ('#2563EB', '#7893C4'),
    'image_generation_cta_end': ('#4F46E5', '#6A85B7'),
    # 强调色填充上的文字：浅色白字 / 深色深墨字（深色 #7893C4 上白字不达标）。
    'image_generation_on_color': ('#FFFFFF', '#0F172A'),
    'image_generation_hint': ('#64748B', '#8E94AE'),
    'image_generation_error': ('#DC2626', '#FF9EA6'),
    # 独立视频制作页
    'video_creation_surface': ('#FFFFFF', '#111A31'),
    'video_creation_input': ('#F8FAFC', '#16203B'),
    'video_creation_border': ('#E2E8F0', '#253052'),
    'video_creation_primary': ('#2563EB', '#7893C4'),
    'video_creation_primary_soft': ('#EFF6FF', '#1B2440'),
    'video_creation_info_bg': ('#EFF6FF', '#1B2440'),
    'video_creation_preview_bg': ('#0F172A', '#0B1020'),
    'video_creation_preview_text': ('#F8FAFC', '#F8FAFC'),
    'video_creation_success': ('#16A34A', '#7FD69C'),
    'video_creation_error': ('#DC2626', '#FF9EA6'),
    'video_creation_muted': ('#5F6B82', '#8E94AE'),
    'history_type_bg': ('rgba(37,99,235,0.10)', '#1B2440'),
    'history_type_fg': ('#2563EB', '#7893C4'),
    'history_replica_type_bg': ('rgba(79,70,229,0.10)', '#1B2440'),
    'history_replica_type_fg': ('#4F46E5', '#9DB4DE'),
    'navigation_selected': ('#EFF6FF', '#1B2440'),
    'navigation_selected_text': ('#2563EB', '#EEF1F8'),
    'navigation_hover': ('#F1F5F9', '#16203B'),
    # 电商任务列表
    'task_border': ('#E9EDF5', '#303545'),
    'task_done': ('#16A34A', '#7EDC9F'),
    'task_issue': ('#F59E0B', '#F5C36B'),
    'task_done_bg': ('#E8F7EE', '#1F3A2A'),
    'task_active_bg': ('#EAF2FF', '#213B65'),
    'task_issue_bg': ('#FFF4E5', '#4A351B'),
    'task_failed_bg': ('#FEECEC', '#4A2428'),
    'task_cancelled_bg': ('#F1F3F5', '#303545'),
}


def ecommerce_color(key):
    """取电商图组件专用色；双色对按当前主题（浅/深）选择。"""
    value = ECOMMERCE_UI[key]
    if isinstance(value, tuple):
        return value[0] if LIGHT_MODE else value[1]
    return value
