"""多主题调色板注册表。

每个主题是一份完整的视觉 token：窗口渐变、环境光晕、玻璃表面、
描边、文字层级与强调色。界面代码只允许从这里取色，禁止再散落硬编码颜色。
"""
from __future__ import annotations


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip('#')
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def _hex(value: str) -> str:
    return '#' + value.lstrip('#').upper()


# ---------------------------------------------------------------------------
# 主题 token 说明：
#   bg1/bg2          窗口纵向渐变（上 → 下）
#   bgm              可选：渐变中段色（三段渐变，缺省忽略）
#   glow1/glow2      左上 / 右下环境径向光晕 (r, g, b, a)
#   glow3/glow4      可选：右上 / 左下环境径向光晕（缺省不绘制）
#   surface(_add)    玻璃表面填充 rgba 基值 / 悬停增量
#   border(_add)     发丝描边 rgba 基值 / 悬停增量
#   border_elev      悬浮卡片的提亮描边
#   line             控件发丝线（浅色主题与主色同族；缺省回退 ink）
#   ink              叠加墨色（深色主题用白、浅色主题用深蓝）
#   highlight        玻璃上缘高光透明度
#   text1/2/3        主 / 次 / 弱文字色
#   accent/accent2   强调色渐变（主按钮 / 指示条 / 进度条）
#   acrylic          高斯模糊模式的窗口着色（RRGGBBAA）
#   nav              左侧导航栏底色的 rgba 字符串
#   frame            窗口圆角描边
#   surface_selected 选中态浅底（v3.8.11，rgba 元组）
#   focus_keyboard / focus_neutral
#                    键盘焦点环 / 鼠标中性边框（v3.8.11）
#   overlay_button_* 缩略图右上角悬浮按钮的底/前景（v3.8.11）
#   badge_*_bg/fg    类型/状态徽章底/前景（v3.8.11）
# ---------------------------------------------------------------------------


BASE_SEMANTIC = {
    'success': '#22C55E',
    'warning': '#F59E0B',
    'error': '#F56C6C',
}


THEMES: dict[str, dict] = {
    'dark': {
        'id': 'dark', 'name': '深色', 'name_en': 'Dark', 'light': False,
        'bg1': '#090D1A', 'bg2': '#101729',
        'glow1': (63, 93, 143, 8), 'glow2': (120, 147, 196, 6),
        'surface': (17, 26, 49, 224), 'surface_add': 10,
        'border': (37, 48, 82, 200), 'border_add': 35,
        'border_elev': (120, 147, 196, 110),
        'ink': (255, 255, 255), 'highlight': 16,
        'text1': '#EEF1F8', 'text2': '#B8C0D4', 'text3': '#8C95AE',
        'accent': '#7893C4', 'accent2': '#6A85B7',
        # 主按钮/胶囊等强调色填充上的文字色：深色主题强调色偏亮，用深墨色才过 4.5。
        'on_accent': '#0F172A',
        'acrylic': '090D1ACC', 'nav': 'rgba(17,26,49,0.72)',
        'frame': (37, 48, 82, 180),
        # v3.8.11：选中 / 焦点 / overlay / 徽章（spec-v3811-visual §2.2）
        'surface_selected': (120, 147, 196, 32),
        'focus_keyboard': '#7893C4',
        'focus_neutral': (37, 48, 82, 200),
        'overlay_button_bg': (17, 26, 49, 140),
        'overlay_button_bg_hover': (17, 26, 49, 242),
        'overlay_button_fg': '#B8C0D4',
        'overlay_button_fg_hover': '#EEF1F8',
        'badge_success_bg': (74, 222, 128, 36),
        'badge_success_fg': '#4ADE80',
        'badge_warning_bg': (251, 191, 36, 36),
        'badge_warning_fg': '#FBBF24',
        'badge_error_bg': (248, 113, 113, 36),
        'badge_error_fg': '#F87171',
    },
    'light': {
        'id': 'light', 'name': '浅色', 'name_en': 'Light', 'light': True,
        'bg1': '#F5F7FA', 'bg2': '#EDF1F7',
        'glow1': (59, 130, 246, 10), 'glow2': (99, 102, 241, 8),
        'surface': (255, 255, 255, 252), 'surface_add': 3,
        'border': (226, 232, 240, 255), 'border_add': 0,
        'border_elev': (59, 130, 246, 86),
        'line': (100, 116, 139),
        'ink': (15, 23, 42), 'highlight': 220,
        'text1': '#0F172A', 'text2': '#475569', 'text3': '#526075',
        'accent': '#2563EB', 'accent2': '#4F46E5',
        'on_accent': '#FFFFFF',
        'acrylic': 'F5F7FAD8', 'nav': 'rgba(255,255,255,0.92)',
        'frame': (226, 232, 240, 235),
        # v3.8.11：选中 / 焦点 / overlay / 徽章（spec-v3811-visual §2.2）
        'surface_selected': (37, 99, 235, 20),
        'focus_keyboard': '#2563EB',
        'focus_neutral': (226, 232, 240, 255),
        'overlay_button_bg': (255, 255, 255, 140),
        'overlay_button_bg_hover': (255, 255, 255, 252),
        'overlay_button_fg': '#475569',
        'overlay_button_fg_hover': '#0F172A',
        'badge_success_bg': (34, 197, 94, 26),
        'badge_success_fg': '#15803D',
        'badge_warning_bg': (245, 158, 11, 26),
        'badge_warning_fg': '#B45309',
        'badge_error_bg': (245, 108, 108, 26),
        'badge_error_fg': '#B91C1C',
    },
}

# 主题选择下拉的顺序：深色 → 浅色 → 跟随系统
THEME_ORDER = ['dark', 'light']
SYSTEM_OPTION = ('auto', '跟随系统')

for _theme in THEMES.values():
    _theme['accent_rgb'] = _rgb(_theme['accent'])
    _theme['accent2_rgb'] = _rgb(_theme['accent2'])
    _theme['text1'] = _hex(_theme['text1'])
    _theme['text2'] = _hex(_theme['text2'])
    _theme['text3'] = _hex(_theme['text3'])
    _theme['success'] = BASE_SEMANTIC['success']
    _theme['warning'] = BASE_SEMANTIC['warning']
    _theme['error'] = BASE_SEMANTIC['error']


def system_prefers_light() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            value, _ = winreg.QueryValueEx(key, 'AppsUseLightTheme')
        return bool(value)
    except Exception:
        # Windows 注册表不可用（Linux/offscreen/精简系统）时使用浅色，
        # 让“跟随系统”保持可读且与首次启动默认值一致。
        return True


def resolve(theme_id):
    """把配置值解析成有效的主题 id；兼容历史值 dark / light / system。"""
    tid = str(theme_id or 'auto').strip()
    if tid in {'system', 'auto'}:
        tid = 'light' if system_prefers_light() else 'dark'
    if tid not in THEMES:
        tid = 'light'
    return tid


def theme_palette(theme_id):
    return THEMES[resolve(theme_id)]


def combo_choices():
    """主题下拉的 (值, 显示名) 列表。"""
    items = [(tid, THEMES[tid]['name']) for tid in THEME_ORDER]
    items.append(SYSTEM_OPTION)
    return [value for value, _ in items], [text for _, text in items]
