# -*- coding: utf-8 -*-
"""v3.8.3 主题契约：dark/light 两档 + 强调色覆盖 + 旧主题迁移 + UI 文案清零。

T1 把 10 套旧主题收敛为 dark/light 两档，强调色从主题里剥离为
``appearance.accent`` 覆盖色；旧主题 id 的语义由 ``core/config_manager.py``
的 r13 一次性迁移承担。本文件锁死四件事：
1. 主题注册表与下拉选项只剩 dark/light/auto；
2. 8 条旧主题 id 逐条迁移成 (明暗档, 强调色)，且不覆盖用户已有 accent；
3. 强调色覆盖对 token 生效，且切主题不丢；
4. UI 文案不再出现旧中文主题名。
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from core.config_manager import ConfigManager, LEGACY_THEME_PAIR  # noqa: E402
from ui import materials, palettes  # noqa: E402

OLD_THEME_NAMES = ('深空', '午夜', '石墨', '星云', '深海', '暮色',
                   '白玉', '晨雾', '暖沙', '霞光')
# 设置页深色卡副标题「深海军蓝底」含「深海」子串，属合法文案而非旧主题名。
BENIGN_NAVY_COPY = '深海军蓝底'


class ThemeContractTests(unittest.TestCase):
    def setUp(self):
        self._theme_id = materials.THEME_ID
        self.addCleanup(materials.set_accent_override, None)
        self.addCleanup(materials.apply_theme_tokens, self._theme_id)

    def test_themes_are_two_tiers(self):
        self.assertEqual(set(materials.THEMES), {'dark', 'light'})
        self.assertEqual(palettes.THEME_ORDER, ['dark', 'light'])

    def test_combo_choices_has_three_items(self):
        values, texts = palettes.combo_choices()
        self.assertEqual(values, ['dark', 'light', 'auto'])
        self.assertEqual(texts, ['深色', '浅色', '跟随系统'])
        self.assertEqual(len(values), 3)
        self.assertEqual(len(texts), 3)

    def test_legacy_theme_pair_migrates_each_entry(self):
        self.assertEqual(len(LEGACY_THEME_PAIR), 8)
        for legacy, (mode, accent) in LEGACY_THEME_PAIR.items():
            with self.subTest(legacy=legacy), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'config.json'
                path.write_text(json.dumps({'appearance': {'theme': legacy}}),
                                encoding='utf-8')
                loaded = ConfigManager(path).load_config()
                self.assertEqual(loaded['appearance']['theme'], mode,
                                 '%s 应迁移为 %s' % (legacy, mode))
                self.assertEqual(str(loaded['appearance']['accent']).upper(),
                                 accent.upper(),
                                 '%s 应迁移为强调色 %s' % (legacy, accent))
                self.assertTrue(loaded['migrations']['r13_theme_pair'],
                                '%s 必须写 r13 迁移标志' % legacy)

        # 用户已显式带 accent 时，旧主题配色不得覆盖用户选择。
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text(json.dumps({'appearance': {
                'theme': 'midnight', 'accent': '#111111'}}), encoding='utf-8')
            loaded = ConfigManager(path).load_config()
            self.assertEqual(loaded['appearance']['theme'], 'dark')
            self.assertEqual(loaded['appearance']['accent'].upper(), '#111111')
            self.assertTrue(loaded['migrations']['r13_theme_pair'])

    def test_accent_override_applies_to_tokens(self):
        materials.set_accent_override('#A855F7')
        self.assertEqual(materials.palette()['accent'], '#A855F7')
        self.assertEqual(materials.accent_color(), '#A855F7')
        # 切主题不丢覆盖色。
        materials.apply_theme_tokens('light')
        self.assertEqual(materials.palette()['accent'], '#A855F7')
        self.assertEqual(materials.accent_color(), '#A855F7')
        # 清除覆盖后回到当前主题原生 accent。
        materials.set_accent_override(None)
        self.assertEqual(materials.palette()['accent'].upper(), '#2563EB')

    def test_old_theme_names_absent_from_ui_copy(self):
        root = Path(__file__).resolve().parents[1]
        paths = (
            root / 'ui' / 'pages' / 'settings_page.py',
            root / 'core' / 'i18n_catalog.py',
            root / 'ui' / 'i18n_extra.py',
            root / 'ui' / 'components' / 'settings_overview.py',
        )
        for path in paths:
            self.assertTrue(path.is_file(), '缺少待检查文件：%s' % path)
            text = path.read_text(encoding='utf-8').replace(BENIGN_NAVY_COPY, '')
            for name in OLD_THEME_NAMES:
                self.assertNotIn(name, text,
                                 '%s 仍含旧主题名「%s」' % (path.relative_to(root), name))
        settings_copy = paths[0].read_text(encoding='utf-8')
        self.assertIn('3 档：深色 / 浅色 / 跟随系统，切换立即生效', settings_copy,
                      '设置页必须保留三档主题说明文案')


if __name__ == '__main__':
    unittest.main()
