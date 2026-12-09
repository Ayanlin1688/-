"""D6 护栏：glass=False 不透明兜底必须用「实底」而不是 surface tint。

背景：`8f97932` 的 R10 Reduce Transparency 兜底把 ``THEME['surface']`` 的 RGB
直接当不透明填充（alpha 抬到 255）。v3.8.3 起主题收敛为 dark / light 两档，
两档 surface alpha 均 ≥ 200，已不存在旧版低 alpha 玻璃皮肤；但
``opaque_surface_rgb()`` 的 tint 分支仍必须保留，
否则未来新增皮肤或 Reduce Transparency 路径会再次把内容区刷白。因此本文件
用一个**合成探针皮肤**（dark 基底 + 白色 surface tint alpha=12）覆盖该分支，
保证 glass=False 兜底逻辑不失去测试。

修复口径：``materials.opaque_surface_rgb()``——alpha ≥ 200 的实底皮肤原样返回
RGB（dark / light 像素零变化），tint 皮肤改走与 ``_card_bg_rgb()`` 同源的合成色
（bg2 上叠 surface）。本文件锁死三件事：
1. 实底皮肤回退路径与旧行为逐位一致（零视觉回归）；
2. dark / light 两档的兜底底色都够暗/够亮，与正文色的对比度 ≥ 4.5:1（正文不会消失）；
3. GlassSurface 与设置侧栏两条绘制路径都改用了这个 token。
"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtWidgets import QApplication  # noqa: E402

from ui import materials  # noqa: E402
from ui.palettes import THEME_ORDER, THEMES  # noqa: E402

TINT_THRESHOLD = 200  # 与 opaque_surface_rgb() 的分档阈值保持一致


def _rgb_luminance(rgb):
    def channel(value):
        value = value / 255.0
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(rgb[0]) + 0.7152 * channel(rgb[1]) + 0.0722 * channel(rgb[2])


class SurfaceFallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._restore = (materials.THEME_ID, materials.THEME, materials.LIGHT_MODE,
                        materials.glass_enabled())

    def tearDown(self):
        theme_id, theme, light, glass = self._restore
        materials.THEME_ID, materials.THEME = theme_id, theme
        materials.LIGHT_MODE = light
        materials.set_glass_enabled(glass)

    # --- 1 实底皮肤零回归 ----------------------------------------------
    def test_solid_skins_keep_raw_surface_rgb(self):
        for theme_id in THEME_ORDER:
            theme = THEMES[theme_id]
            if theme['surface'][3] < TINT_THRESHOLD:
                continue
            materials.apply_theme_tokens(theme_id)
            self.assertEqual(materials.opaque_surface_rgb(),
                             tuple(int(v) for v in theme['surface'][:3]),
                             '%s 的实底回退不能改色' % theme_id)

    # --- 2 兜底必须保住明暗极性（含合成 tint 探针） --------------------
    def test_fallback_keeps_theme_polarity(self):
        for theme_id in THEME_ORDER:
            materials.apply_theme_tokens(theme_id)
            rgb = materials.opaque_surface_rgb()
            level = _rgb_luminance(rgb)
            if THEMES[theme_id]['light']:
                # 浅色实底皮肤：兜底应保持浅色，不能发黑。
                self.assertGreater(level, 0.55, '%s 兜底应保持浅色，实测 %s' % (theme_id, rgb))
            else:
                self.assertLess(level, 0.15, '%s 兜底应为深色，实测 %s' % (theme_id, rgb))

        # v3.8.3 已无低 alpha 皮肤，用合成探针覆盖 tint 分支：dark 基底 +
        # 白色 surface tint(alpha=12)。opaque_surface_rgb() 必须把白色 tint
        # 合成成深色实底，而不是直接把 (255,255,255) 抬到 alpha=255。
        #
        # 路径说明：把 probe 注册进 palettes.THEMES 后 resolve() 认可，但
        # apply_theme_tokens() 会在 _apply_accent_override() 访问
        # materials._BASE_ACCENT 时 KeyError（该表导入时只覆盖原生主题）。
        # 因此按任务书允许的兜底路径：临时覆写 materials.THEME 直接调用
        # opaque_surface_rgb()；tearDown 已恢复 THEME / THEME_ID / LIGHT_MODE。
        probe = dict(THEMES['dark'])
        probe['surface'] = (255, 255, 255, 12)
        probe['id'] = '__tint_probe__'
        original_theme = materials.THEME
        materials.THEME = probe
        self.addCleanup(setattr, materials, 'THEME', original_theme)
        rgb = materials.opaque_surface_rgb()
        self.assertNotEqual(rgb, (255, 255, 255),
                            '白色 tint 不能直接当不透明填充：%s' % (rgb,))
        self.assertLess(_rgb_luminance(rgb), 0.15,
                        '白色 tint 必须合成成深色实底，实测 %s' % (rgb,))

    # --- 3 正文对比度：dark / light 两档均 ≥ 4.5:1 ---------------------
    def test_body_text_stays_readable_on_fallback(self):
        def hex_rgb(value):
            return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))

        for theme_id in THEME_ORDER:
            materials.apply_theme_tokens(theme_id)
            bg = materials.opaque_surface_rgb()
            for level in (1, 2):
                fg = hex_rgb(materials.text_color(level))
                ratio = materials.contrast_ratio(fg, bg)
                self.assertGreaterEqual(
                    ratio, 4.5,
                    '%s text%d 在兜底底色 %s 上对比度 %.2f 不足' % (theme_id, level, bg, ratio))

    # --- 4 GlassSurface 走同一 token ----------------------------------
    def test_glass_surface_fallback_uses_token(self):
        from ui.components.glass_surface import GlassSurface

        surface = GlassSurface()
        self.addCleanup(surface.deleteLater)
        for theme_id in THEME_ORDER:
            materials.apply_theme_tokens(theme_id)
            materials.set_glass_enabled(False)
            fill = surface._base_fill()
            self.assertEqual(fill.alpha(), 255, '%s 兜底必须不透明' % theme_id)
            self.assertEqual((fill.red(), fill.green(), fill.blue()),
                             materials.opaque_surface_rgb(), theme_id)
            # 打开玻璃后仍走原有半透明材质，不受本修复影响
            materials.set_glass_enabled(True)
            self.assertLess(surface._base_fill().alpha(), 255, theme_id)

    # --- 5 设置侧栏同样不能发白 ---------------------------------------
    def test_settings_subnav_source_uses_token(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            'ui', 'shell', 'settings_subnav.py')
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('materials.opaque_surface_rgb()', text,
                      'glass=False 的 255 分支必须改用实底 token')


if __name__ == '__main__':
    unittest.main()
