"""Contrast regressions around accent overrides and colored fills.

Covers:
- on_accent follows an accent override (dark theme used to keep a fixed dark ink);
- GlassPrimaryButton hover/press gradient states keep readable text;
- image-generation accent fills use theme-aware text tokens;
- model chip / brand-blue fills keep white text readable.
"""
import os
import re
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication

from ui import materials
from ui.components.glass_surface import GlassPrimaryButton

ACCENTS = (None, '#2563EB', '#4F46E5', '#A855F7', '#0D9488')


def ratio(fg, bg):
    return materials.contrast_ratio(materials._parse_accent(fg), materials._parse_accent(bg))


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
