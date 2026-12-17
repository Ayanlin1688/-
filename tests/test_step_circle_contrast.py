"""电商步骤条圆内勾/叹号对比度：前景按圆底色动态选，双主题均 ≥4.5:1。"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QApplication

from ui import materials
from ui.components.ecommerce_step_bar import _StepCircle


def ratio(fg, bg):
    return materials.contrast_ratio(
        (fg.red(), fg.green(), fg.blue()), (bg.red(), bg.green(), bg.blue()))


class StepCircleContrastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(materials.apply_theme_tokens, 'dark')

    def test_done_and_failed_foreground_meet_contrast_in_both_themes(self):
        expected = {
            ('light', 'done'): '#0F172A', ('dark', 'done'): '#FFFFFF',
            ('light', 'failed'): '#FFFFFF', ('dark', 'failed'): '#0F172A',
        }
        for theme in ('light', 'dark'):
            materials.apply_theme_tokens(theme)
            for state, key in (('done', 'step_done'), ('failed', 'completion_error')):
                with self.subTest(theme=theme, state=state):
                    background = QColor(materials.ecommerce_color(key))
                    foreground = _StepCircle.foreground_color(background, state)
                    self.assertEqual(foreground.name().upper(), expected[(theme, state)])
                    self.assertGreaterEqual(ratio(foreground, background), 4.5)
                    # 旧实现固定用白色，两个低对比分支应确实换成深墨。
                    if expected[(theme, state)] == '#0F172A':
                        self.assertLess(ratio(QColor('#FFFFFF'), background), 4.5)

    def test_done_checkmark_paints_with_selected_foreground(self):
        # 离屏环境无字体，文字（叹号）不渲染；勾是线段，可直接取样验证绘制路径。
        for theme in ('light', 'dark'):
            materials.apply_theme_tokens(theme)
            with self.subTest(theme=theme):
                circle = _StepCircle(1)
                circle.setFixedSize(24, 24)
                circle.setProperty('stepState', 'done')
                background = QColor(materials.ecommerce_color('step_done'))
                foreground = _StepCircle.foreground_color(background, 'done')
                image = QImage(24, 24, QImage.Format_ARGB32)
                image.fill(Qt.transparent)
                circle.render(image)
                pixels = [image.pixelColor(x, y)
                          for y in range(image.height())
                          for x in range(image.width())]
                self.assertTrue(any(p.name().upper() == background.name().upper()
                                    for p in pixels if p.alpha() > 200))
                self.assertTrue(any(p.name().upper() == foreground.name().upper()
                                    for p in pixels if p.alpha() > 200))


if __name__ == '__main__':
    unittest.main()
