"""Contrast regressions around accent overrides and colored fills.

Covers:
- on_accent follows an accent override (dark theme used to keep a fixed dark ink);
- GlassPrimaryButton hover/press gradient states keep readable text;
- image-generation accent fills use theme-aware text tokens;
- model chip / brand-blue fills keep white text readable.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from ui import materials
from ui.components.glass_surface import GlassPrimaryButton
from ui.pages.image_generation_page import ImageGenerationPage

ACCENTS = (None, '#2563EB', '#4F46E5', '#A855F7', '#0D9488')
# qfluentwidgets PrimaryPushButton._drawIcon 禁用态给图标叠加的透明度
# （会覆盖 PushButton.paintEvent 的 0.3628；按 Fluent 主题区分）。
DISABLED_ICON_OPACITY = {'dark': 0.786, 'light': 0.9}


def ratio(fg, bg):
    return materials.contrast_ratio(materials._parse_accent(fg), materials._parse_accent(bg))


def blend(fg, bg):
    alpha = fg.alphaF()
    return QColor(round(fg.red() * alpha + bg.red() * (1 - alpha)),
                  round(fg.green() * alpha + bg.green() * (1 - alpha)),
                  round(fg.blue() * alpha + bg.blue() * (1 - alpha)))


def dominant_icon_color(button):
    image = button.icon().pixmap(16, 16).toImage()
    counts = {}
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() > 200:
                key = color.name().upper()
                counts[key] = counts.get(key, 0) + 1
    return max(counts, key=counts.get) if counts else None


def disabled_button_background(theme, background='bg1'):
    fill = materials._parse_css_color(
        materials.control_skin_color('primary', 'disabled_fill', materials.THEMES[theme]))
    return blend(fill, QColor(materials.THEMES[theme][background]))


def disabled_rendered_icon(icon_color, background, theme):
    tint = QColor(icon_color)
    faded = QColor(tint.red(), tint.green(), tint.blue(),
                   round(255 * DISABLED_ICON_OPACITY[theme]))
    return blend(faded, background)


def workspace_disabled_background(theme, background='bg1'):
    from ui.widgets.workspace_surface import DISABLED_BG
    fill = materials._parse_css_color(DISABLED_BG[theme])
    return blend(fill, QColor(materials.THEMES[theme][background]))


def luminance(color):
    def channel(value):
        value = value / 255.0
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    return (0.2126 * channel(color.red()) + 0.7152 * channel(color.green())
            + 0.0722 * channel(color.blue()))


def rgb(color):
    return (color.red(), color.green(), color.blue())


class ThemeContrastFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(materials.set_accent_override, None)
        self.addCleanup(materials.apply_theme_tokens, 'dark')

    def test_accent_override_recomputes_on_accent_for_every_preset(self):
        for theme in ('dark', 'light'):
            for preset in ACCENTS:
                with self.subTest(theme=theme, preset=preset):
                    materials.apply_theme_tokens(theme)
                    materials.set_accent_override(preset)
                    th = materials.palette()
                    self.assertGreaterEqual(ratio(th['on_accent'], th['accent']), 4.5)
                    self.assertGreaterEqual(ratio(th['on_accent'], th['accent2']), 4.5)
                    materials.set_accent_override(None)
                    restored = materials.palette()
                    self.assertGreaterEqual(ratio(restored['on_accent'], restored['accent']), 4.5)
                    self.assertGreaterEqual(ratio(restored['on_accent'], restored['accent2']), 4.5)

    def test_glass_primary_button_states_keep_text_readable(self):
        pattern = re.compile(
            r'color:\s*(#[0-9A-Fa-f]{6})\s*;.*?stop:0\s*(#[0-9A-Fa-f]{6})\s*,\s*stop:1\s*(#[0-9A-Fa-f]{6})',
            re.S)
        for theme in ('dark', 'light'):
            materials.apply_theme_tokens(theme)
            materials.set_accent_override(None)
            button = GlassPrimaryButton('开始复刻')
            self.addCleanup(button.deleteLater)
            for hover in (0.0, 0.25, 0.5, 0.75, 1.0):
                for press in (0.0, 0.5, 1.0):
                    with self.subTest(theme=theme, hover=hover, press=press):
                        button.hoverLevel = hover
                        button.pressLevel = press
                        match = pattern.search(button.styleSheet())
                        self.assertIsNotNone(match, button.styleSheet())
                        text, start, end = match.groups()
                        self.assertGreaterEqual(ratio(text, start), 4.5)
                        self.assertGreaterEqual(ratio(text, end), 4.5)

    def test_glass_primary_button_text_color_is_stable_across_states(self):
        pattern = re.compile(
            r'color:\s*(#[0-9A-Fa-f]{6})\s*;.*?stop:0\s*(#[0-9A-Fa-f]{6})\s*,\s*stop:1\s*(#[0-9A-Fa-f]{6})',
            re.S)
        for theme in ('dark', 'light'):
            for preset in ACCENTS:
                with self.subTest(theme=theme, preset=preset):
                    materials.apply_theme_tokens(theme)
                    materials.set_accent_override(preset)
                    button = GlassPrimaryButton('开始复刻')
                    self.addCleanup(button.deleteLater)
                    text_colors = set()
                    for hover in (0.0, 0.25, 0.5, 0.75, 1.0):
                        for press in (0.0, 0.5, 1.0):
                            button.hoverLevel = hover
                            button.pressLevel = press
                            match = pattern.search(button.styleSheet())
                            self.assertIsNotNone(match, button.styleSheet())
                            text, start, end = match.groups()
                            text_colors.add(text.upper())
                            self.assertGreaterEqual(ratio(text, start), 4.5)
                            self.assertGreaterEqual(ratio(text, end), 4.5)
                    self.assertEqual(len(text_colors), 1, text_colors)

    def test_primary_button_icon_tint_follows_on_accent(self):
        from qfluentwidgets import FluentIcon as FIF, PrimaryPushButton
        from qfluentwidgets.common.icon import FluentIconBase
        from ui.theme import apply_ui_mode

        def icon_pixels(button):
            image = button.icon().pixmap(16, 16).toImage()
            found = set()
            for y in range(image.height()):
                for x in range(image.width()):
                    color = image.pixelColor(x, y)
                    if color.alpha() > 128:
                        found.add(color.name().upper())
            return found

        button = PrimaryPushButton(FIF.UP, '开始生成')
        self.addCleanup(button.deleteLater)
        self.addCleanup(button.hide)
        button.show()
        self.addCleanup(apply_ui_mode, 'dark')
        for theme, expected in (('dark', '#0F172A'), ('light', '#FFFFFF')):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                self.assertEqual(getattr(button, '_icon_color', None), expected)
                self.assertIsNotNone(getattr(button, '_base_icon', None))
                self.assertNotIsInstance(button._icon, FluentIconBase)
                self.assertIn(expected, icon_pixels(button))
                # setIcon 后 _icon 已是 QIcon，再次重染仍应从 _base_icon 恢复。
                materials.tint_primary_icons(button)
                self.assertEqual(button._icon_color, expected)
                self.assertIn(expected, icon_pixels(button))

    def test_primary_button_disabled_icon_uses_disabled_foreground(self):
        from qfluentwidgets import FluentIcon as FIF, PrimaryPushButton
        from ui.theme import apply_ui_mode

        button = PrimaryPushButton(FIF.UP, '开始生成')
        self.addCleanup(button.deleteLater)
        self.addCleanup(button.hide)
        button.show()
        self.addCleanup(apply_ui_mode, 'dark')
        # 禁用态图标按 qfluentwidgets 实际透明度预补偿，与禁用文字最终合成色一致。
        for theme, enabled_color in (('dark', '#0F172A'), ('light', '#FFFFFF')):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                disabled_color = materials._disabled_primary_icon_color()
                text = materials._parse_css_color(materials.control_skin_color(
                    'primary', 'disabled_text', materials.THEMES[theme]))
                self.assertTrue(button.isEnabled())
                self.assertEqual(button._icon_color, enabled_color)
                self.assertEqual(dominant_icon_color(button), enabled_color)

                button.setEnabled(False)
                self.app.processEvents()
                self.assertEqual(button._icon_color, disabled_color)
                self.assertEqual(dominant_icon_color(button), disabled_color)
                for background_name in ('bg1', 'bg2'):
                    background = disabled_button_background(theme, background_name)
                    rendered = disabled_rendered_icon(button._icon_color, background, theme)
                    rendered_text = blend(text, background)
                    self.assertLessEqual(
                        abs(luminance(rendered) - luminance(rendered_text)), 0.03,
                        (theme, background_name, rendered.name(), rendered_text.name()))
                    self.assertGreaterEqual(
                        materials.contrast_ratio(rgb(rendered), rgb(background)), 4.5,
                        (theme, background_name))

                button.setEnabled(True)
                self.app.processEvents()
                self.assertEqual(button._icon_color, enabled_color)
                self.assertEqual(dominant_icon_color(button), enabled_color)

    def test_primary_button_disabled_text_and_icon_meet_contrast(self):
        for theme in ('dark', 'light'):
            materials.apply_theme_tokens(theme)
            token = materials.control_skin_color(
                'primary', 'disabled_text', materials.THEMES[theme])
            text = materials._parse_css_color(token)
            icon_color = materials._disabled_primary_icon_color()
            for background_name in ('bg1', 'bg2'):
                with self.subTest(theme=theme, background=background_name):
                    background = disabled_button_background(theme, background_name)
                    rendered_text = blend(text, background)
                    rendered_icon = disabled_rendered_icon(icon_color, background, theme)
                    self.assertLessEqual(
                        abs(luminance(rendered_icon) - luminance(rendered_text)), 0.03,
                        (theme, background_name, rendered_icon.name(), rendered_text.name()))
                    self.assertGreaterEqual(
                        materials.contrast_ratio(rgb(rendered_text), rgb(background)), 4.5)
                    self.assertGreaterEqual(
                        materials.contrast_ratio(rgb(rendered_icon), rgb(background)), 4.5)

    def test_workspace_style_button_disabled_icon_matches_disabled_text(self):
        from qfluentwidgets import FluentIcon as FIF, PrimaryPushButton
        from ui.theme import apply_ui_mode
        from ui.widgets.workspace_surface import style_button

        button = style_button(PrimaryPushButton(FIF.PLAY, '开始生成'), primary=True)
        self.addCleanup(button.deleteLater)
        self.addCleanup(button.hide)
        button.show()
        self.addCleanup(apply_ui_mode, 'dark')
        enabled_colors = {'light': '#FFFFFF', 'dark': '#0F172A'}
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                button.setEnabled(True)
                apply_ui_mode(theme)
                enabled_color = enabled_colors[theme]
                self.assertTrue(button.isEnabled())
                self.assertEqual(button._icon_color, enabled_color)
                self.assertEqual(dominant_icon_color(button), enabled_color)

                button.setEnabled(False)
                self.app.processEvents()
                token = materials.control_skin_color(
                    'primary', 'disabled_text', materials.THEMES[theme])
                parsed_text = materials._parse_css_color(token)
                for background_name in ('bg1', 'bg2'):
                    background = workspace_disabled_background(theme, background_name)
                    rendered_text = blend(parsed_text, background)
                    rendered_icon = disabled_rendered_icon(
                        button._icon_color, background, theme)
                    self.assertLessEqual(
                        abs(luminance(rendered_icon) - luminance(rendered_text)), 0.03,
                        (theme, background_name, rendered_icon.name(),
                         rendered_text.name()))
                    self.assertGreaterEqual(
                        materials.contrast_ratio(rgb(rendered_icon), rgb(background)), 4.5)
                    self.assertGreaterEqual(
                        materials.contrast_ratio(rgb(rendered_text), rgb(background)), 4.5)

                button.setEnabled(True)
                self.app.processEvents()
                self.assertEqual(button._icon_color, enabled_color)
                self.assertEqual(dominant_icon_color(button), enabled_color)
                button.setEnabled(False)
                self.app.processEvents()
                self.assertNotEqual(button._icon_color, enabled_color)

    def test_clamp_lift_handles_fractional_lift_without_hanging(self):
        root = Path(__file__).resolve().parent.parent
        code = (
            "import json, os\n"
            "os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')\n"
            "from ui import materials\n"
            "from ui.components.glass_surface import _clamp_lift\n"
            "materials.apply_theme_tokens('light')\n"
            "th = materials.palette()\n"
            "fg = materials.preferred_text_color(th['accent'], th['accent2'])\n"
            "out = {}\n"
            "for v in (2.5, -2.5, 2, -2, 0.4, -0.4, 14.0, 14):\n"
            "    out[str(v)] = _clamp_lift(th['accent'], th['accent2'], v, fg)\n"
            "print(json.dumps(out))\n"
        )
        proc = subprocess.run(
            [sys.executable, '-X', 'utf8', '-c', code],
            capture_output=True, text=True, timeout=30, cwd=str(root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIsInstance(data['2.5'], int)
        self.assertIsInstance(data['-2.5'], int)
        self.assertEqual(data['2.5'], data['2'])
        self.assertEqual(data['-2.5'], data['-2'])
        self.assertEqual(data['0.4'], 0)
        self.assertEqual(data['-0.4'], 0)
        self.assertEqual(data['14.0'], data['14'])

    def test_glass_primary_button_hover_and_pressed_gradients_differ(self):
        pattern = re.compile(
            r'color:\s*(#[0-9A-Fa-f]{6})\s*;.*?stop:0\s*(#[0-9A-Fa-f]{6})\s*,\s*stop:1\s*(#[0-9A-Fa-f]{6})',
            re.S)
        for theme in ('dark', 'light'):
            for preset in ACCENTS:
                with self.subTest(theme=theme, preset=preset):
                    materials.apply_theme_tokens(theme)
                    materials.set_accent_override(preset)
                    button = GlassPrimaryButton('开始复刻')
                    self.addCleanup(button.deleteLater)
                    button.hoverLevel = 1.0
                    button.pressLevel = 0.0
                    hover = pattern.search(button.styleSheet())
                    self.assertIsNotNone(hover, button.styleSheet())
                    hover_text, hover_start, hover_end = hover.groups()
                    button.hoverLevel = 1.0
                    button.pressLevel = 1.0
                    pressed = pattern.search(button.styleSheet())
                    self.assertIsNotNone(pressed, button.styleSheet())
                    pressed_text, pressed_start, pressed_end = pressed.groups()
                    # 先夹取悬浮位移再叠加按压位移：两者必须视觉可区分。
                    self.assertNotEqual((hover_start, hover_end),
                                        (pressed_start, pressed_end))
                    self.assertEqual(hover_text.upper(), pressed_text.upper())
                    for text, start, end in ((hover_text, hover_start, hover_end),
                                             (pressed_text, pressed_start, pressed_end)):
                        self.assertGreaterEqual(ratio(text, start), 4.5)
                        self.assertGreaterEqual(ratio(text, end), 4.5)

    def test_image_generation_primary_icons_match_text_under_accent_override(self):
        from ui.theme import apply_ui_mode

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = ConfigManager(Path(temp.name) / 'config.json')
        config.model_catalog_controller = Mock()
        config.model_catalog_controller.snapshot_for.return_value = {
            'image-model': {
                'id': 'image-model', 'display_name': 'Image Model', 'kind': 'image',
                'available': True, 'versions': ['image-model-v1'],
            },
        }
        page = ImageGenerationPage(config)
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        self.addCleanup(materials.set_accent_override, None)
        self.addCleanup(apply_ui_mode, 'dark')
        page.resize(1200, 800)
        page.show()
        self.app.processEvents()
        defaults = {'light': ('#2563EB', '#FFFFFF'), 'dark': ('#7893C4', '#0F172A')}
        for theme in ('light', 'dark'):
            for preset in ACCENTS:
                with self.subTest(theme=theme, preset=preset):
                    materials.set_accent_override(preset)
                    apply_ui_mode(theme)
                    page.refresh_colors()
                    text_color = materials.ecommerce_color('image_generation_on_color')
                    for button in (page.submit_button, page.cta_button):
                        button.setEnabled(True)
                        self.app.processEvents()
                        self.assertEqual(button._icon_color, text_color)
                        self.assertEqual(dominant_icon_color(button), text_color)
                    if preset is None:
                        # 默认主题下沿用原有固定配色，外观不变。
                        submit_fill, on_color = defaults[theme]
                        self.assertEqual(
                            materials.ecommerce_color('image_generation_submit'), submit_fill)
                        self.assertEqual(text_color, on_color)
                        self.assertEqual(text_color, materials.palette()['on_accent'])
        # 深色禁用态（空提示词）同样不能退回深墨图标。
        apply_ui_mode('dark')
        page.refresh_colors()
        page.submit_button.setEnabled(False)
        self.app.processEvents()
        self.assertNotEqual(page.submit_button._icon_color, '#0F172A')
        disabled_bg = blend(QColor(materials.ecommerce_color('image_generation_submit_disabled')),
                            QColor(materials.THEMES['dark']['bg1']))
        rendered = disabled_rendered_icon(page.submit_button._icon_color, disabled_bg, 'dark')
        self.assertGreaterEqual(materials.contrast_ratio(rgb(rendered), rgb(disabled_bg)), 4.5)

    def test_image_generation_disabled_text_and_icon_meet_contrast(self):
        from ui.theme import apply_ui_mode

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        config = ConfigManager(Path(temp.name) / 'config.json')
        config.model_catalog_controller = Mock()
        config.model_catalog_controller.snapshot_for.return_value = {}
        page = ImageGenerationPage(config)
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        self.addCleanup(apply_ui_mode, 'dark')
        expected_tint = {'light': '#0F172A', 'dark': '#FFFFFF'}
        expected_text = {'light': 'rgba(15,23,42,0.9)', 'dark': 'rgba(255,255,255,0.786)'}
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                apply_ui_mode(theme)
                page.refresh_colors()
                bg_token = materials.ecommerce_color('image_generation_submit_disabled')
                background = blend(QColor(bg_token), QColor(materials.THEMES[theme]['bg1']))
                parsed_text = materials._parse_css_color(expected_text[theme])
                self.assertIsNotNone(parsed_text, expected_text[theme])
                rendered_text = blend(parsed_text, background)
                self.assertGreaterEqual(
                    materials.contrast_ratio(rgb(rendered_text), rgb(background)), 4.5)
                for button in (page.submit_button, page.cta_button):
                    self.assertEqual(button._icon_disabled_tint_color, expected_tint[theme])
                    self.assertIn('color:%s' % expected_text[theme], button.styleSheet())
                    button.setEnabled(False)
                    self.app.processEvents()
                    self.assertEqual(button._icon_color, expected_tint[theme])
                    rendered_icon = disabled_rendered_icon(
                        button._icon_color, background, theme)
                    self.assertLessEqual(
                        abs(luminance(rendered_icon) - luminance(rendered_text)), 0.03,
                        (theme, rendered_icon.name(), rendered_text.name()))
                    self.assertGreaterEqual(
                        materials.contrast_ratio(rgb(rendered_icon), rgb(background)), 4.5)
                    button.setEnabled(True)
                    self.app.processEvents()

    def test_image_generation_fills_use_theme_aware_text_token(self):
        for theme in ('light', 'dark'):
            with self.subTest(theme=theme):
                materials.apply_theme_tokens(theme)
                materials.set_accent_override(None)
                on_color = materials.ecommerce_color('image_generation_on_color')
                for key in ('image_generation_cta_start', 'image_generation_cta_end',
                            'image_generation_submit', 'image_generation_submit_hover',
                            'image_generation_submit_pressed'):
                    self.assertGreaterEqual(ratio(on_color, materials.ecommerce_color(key)), 4.5, key)

    def test_colored_fill_tokens_keep_white_text_readable(self):
        for color in ('#2563EB', '#7C3AED', '#047857'):
            self.assertGreaterEqual(ratio('#FFFFFF', color), 4.5, color)
        self.assertGreaterEqual(ratio('#FFFFFF', materials.ECOMMERCE['brand_blue_fill']), 4.5)


if __name__ == '__main__':
    unittest.main()
