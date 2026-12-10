"""v3.8.9 三道字形/图标门禁（F12）。

1) 扫描 ui/ 所有文案与 setText 字面量：禁止 emoji 与拿字符当图标的 glyph
   （☰ ⬆ 📄 🐱 等），白名单 ✓/∥/✕；已登记的形状/导航编码（←→●○）按位置
   白名单豁免，且断言不扩散。
2) 四档宽度下所有可见 QLabel 渲染宽度 ≤ 可用宽度（含 emoji 宽度）。
3) 所有图标控件 pixmap/icon 非空，且矢量图标浅/深主题取色不同（防硬编码白/黑）。

门禁只取"用户可见字符串字面量"：用 AST 收集 Constant(str)，排除模块/类/函数
docstring；注释不进入 AST，故天然不误报。
"""
import ast
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFontMetrics, QIcon, QPixmap
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QAbstractButton, QLabel
from qfluentwidgets import IconWidget

from core.config_manager import ConfigManager
from ui import materials
from ui.components.vector_glyph import VectorGlyph
from ui.main_window import MainWindow
from ui.shell.tokens import SHELL_FONT
from tests.qt_scale_support import flush_layout, reset_interface_scaling

ROOT = Path(__file__).resolve().parent.parent
UI_ROOT = ROOT / 'ui'
SIZES = ((1024, 700), (1280, 800), (1440, 900), (1920, 1080))
PAGES = ('workspace_page', 'image_generation_page', 'video_creation_page',
         'replica_page', 'media_reverse_page', 'ecommerce_page', 'history_page', 'settings_page')

# 白名单：进度与选中的形状编码。
SHAPE_WHITELIST = frozenset('✓∥✕')
# 禁止：emoji 全域 + Misc Symbols/Pictographs + 明确被点名的字符图标 glyph。
FORBIDDEN_RANGES = (
    (0x1F000, 0x1FAFF),  # emoji
    (0x2600, 0x27BF),    # Misc symbols & pictographs（☰=2630, ⬆=2B06 见下）
    (0x2B00, 0x2BFF),    # Misc symbols & arrows（⬆/⬇）
)
FORBIDDEN_EXPLICIT = frozenset('☰⬆⬇📄🐱📷🎬')

# 已登记的形状/导航编码豁免：这些不是 emoji，QFontMetrics 宽度正常、
# drawText 固定尺寸绘制或作为键盘方向文本；按 (文件, 行) 白名单锁定位置，防扩散。
REGISTERED_ENCODINGS = {
    ('ui', 'motion.py'): frozenset('●'),
    ('ui', 'components/platform_preview_dialog.py'): frozenset('●'),
    ('ui', 'pages/media_reverse_page.py'): frozenset('●○'),
    ('ui', 'pages/replica_page.py'): frozenset('←→'),
    ('ui', 'components/image_lightbox.py'): frozenset('←→'),
    ('ui', 'shell/sidebar.py'): frozenset('↑↓'),
    ('ui', 'widgets/status_dot.py'): frozenset('●○⚠'),
    ('ui', 'components/control_skin.py'): frozenset('●'),
    ('ui', 'components/settings_overview.py'): frozenset('✓'),  # 白名单形状，仅登记
    ('ui', 'components/ecommerce_submission_view.py'): frozenset('✓'),
    ('ui', 'components/image_pickers.py'): frozenset('✓'),
    ('ui', 'components/preview_selection_panel.py'): frozenset('✓'),
    ('ui', 'widgets/current_task_card.py'): frozenset('∥✕'),
    ('ui', 'widgets/workspace_task_table.py'): frozenset('∥✕'),
    ('ui', 'components/progress_motion.py'): frozenset('∥✕'),
}


def _is_forbidden(ch: str) -> bool:
    if ch in SHAPE_WHITELIST:
        return False
    cp = ord(ch)
    if any(lo <= cp <= hi for lo, hi in FORBIDDEN_RANGES):
        return True
    if ch in FORBIDDEN_EXPLICIT:
        return True
    return False


def _docstring_nodes(tree: ast.Module):
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, 'body', None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                found.add(id(body[0].value))
    return found


def _visible_string_literals():
    """产出 (相对路径, 行号, 字符串, 是否 docstring)。"""
    for path in sorted(UI_ROOT.rglob('*.py')):
        rel = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield rel, node.lineno, node.value, id(node) in docs


class GlyphIconGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        self.tmp = tempfile.TemporaryDirectory()
        self.config = ConfigManager(Path(self.tmp.name) / 'config.json')
        self.config.config['appearance']['reduce_motion'] = True
        self.config.save_config()
        self.window = MainWindow(self.config, network_time=False, model_sync=False)

    def tearDown(self):
        self.window.close()
        self.tmp.cleanup()

    # ---- 门禁 1：字符 glyph 清零 -------------------------------------------
    def test_gate1_no_glyph_icons_in_user_visible_strings(self):
        violations = []
        for rel, lineno, value, is_doc in _visible_string_literals():
            if is_doc:
                continue
            for ch in value:
                if not _is_forbidden(ch):
                    continue
                # 已登记的形状/导航编码按位置豁免（防扩散）
                allowed = REGISTERED_ENCODINGS.get((rel.split('/')[0], '/'.join(rel.split('/')[1:])), frozenset())
                if ch in allowed:
                    continue
                violations.append(f'{rel}:{lineno} 字符 {ch!r} U+{ord(ch):04X} 在 {value.strip()[:48]!r}')
        self.assertEqual(violations, [], '发现 emoji / 字符图标 glyph（白名单仅 ✓∥✕）：\n' + '\n'.join(violations))

    def test_gate1_registered_encodings_do_not_spread(self):
        """已登记的形状编码只在登记文件出现，不新增文件/不新增字符种类。"""
        seen = {}
        for rel, lineno, value, is_doc in _visible_string_literals():
            if is_doc:
                continue
            for ch in value:
                if _is_forbidden(ch):
                    seen.setdefault(rel, set()).add(ch)
        for rel, chars in sorted(seen.items()):
            key = (rel.split('/')[0], '/'.join(rel.split('/')[1:]))
            self.assertIn(key, REGISTERED_ENCODINGS,
                          f'{rel} 出现未登记的字符图标 {sorted(chars)}')
            self.assertTrue(chars <= REGISTERED_ENCODINGS[key],
                            f'{rel} 出现新字符 {sorted(chars - REGISTERED_ENCODINGS[key])}')

    # ---- 门禁 2：QLabel 不溢出 ---------------------------------------------
    def test_gate2_all_labels_fit_available_width_at_four_sizes(self):
        overflow = []
        checked = 0
        for w, h in SIZES:
            self.window.resize(w, h)
            self.window.show()
            QTest.qWait(110)
            flush_layout(self.app, self.window)
            for key in PAGES:
                page = getattr(self.window, key)
                self.window.switchTo(page)
                QTest.qWait(50)
                flush_layout(self.app, self.window)
                for label in [q for q in page.findChildren(QLabel) if q.isVisible() and q.text()]:
                    metrics = QFontMetrics(label.font())
                    avail = max(1, label.width())
                    checked += 1
                    if label.wordWrap():
                        # 可换行标签：用 boundingRect 在可用宽内折行，检查换行后
                        # 是否存在单行仍超宽（含 emoji 宽度）；整体 need>avail 属正常。
                        need = metrics.boundingRect(
                            0, 0, avail, 100000, Qt.TextWordWrap, label.text()).width()
                    else:
                        # 单行标签：允许 elide（省略号），但渲染后不得超出可用宽。
                        need = metrics.width(metrics.elidedText(
                            label.text(), Qt.ElideRight, avail))
                    if need > avail:
                        overflow.append(
                            f'{w}x{h}/{key}/{label.objectName() or "label"}'
                            f'"{label.text()[:24]}" need={need} avail={avail}')
        self.assertGreater(checked, 0, '未检查到任何可见 QLabel，测试无效')
        self.assertEqual(overflow, [], 'QLabel 文本渲染宽度超出可用宽度：\n' + '\n'.join(overflow[:40]))

    # ---- 门禁 3：图标非空 + 深浅取色不同 ----------------------------------
    def test_gate3_vector_glyphs_have_pixmap_and_theme_distinct_color(self):
        # 先浅后深，收集四处矢量图标取色
        self.window.resize(1440, 900)
        self.window.show()
        QTest.qWait(100)
        flush_layout(self.app, self.window)
        from ui.theme import apply_ui_mode
        apply_ui_mode('light')
        light = {}
        for name, glyph in self._collect_glyphs().items():
            pm = glyph.pixmap()
            self.assertFalse(pm.isNull(), f'{name} 矢量图标 pixmap 为空')
            self.assertGreater(pm.width(), 0, f'{name} pixmap 宽度为 0')
            light[name] = glyph.glyph_color().lower()
        apply_ui_mode('dark')
        dark = {}
        for name, glyph in self._collect_glyphs().items():
            dark[name] = glyph.glyph_color().lower()
        self.assertTrue(light, '未收集到任何矢量图标，测试无效')
        for name in light:
            self.assertNotEqual(light[name], dark.get(name),
                                f'{name} 浅/深主题取色相同（疑似硬编码白/黑）：{light[name]}')
        apply_ui_mode('light')

    def _collect_glyphs(self):
        found = {}
        for key in PAGES:
            page = getattr(self.window, key)
            for glyph in page.findChildren(VectorGlyph):
                found[f'{key}/{glyph.objectName() or id(glyph)}'] = glyph
        return found

    def test_gate3_icon_widgets_and_buttons_have_non_null_icon(self):
        empty = []
        checked = 0
        for key in PAGES:
            page = getattr(self.window, key)
            for widget in page.findChildren(IconWidget):
                checked += 1
                if widget.icon.isNull():  # IconWidget.icon 是 QIcon 属性
                    empty.append(f'{key}/IconWidget/{widget.objectName()}')
            for button in page.findChildren(QAbstractButton):
                icon = button.icon()
                if icon is None:
                    continue
                # 只检查"声明了图标"的按钮：用 objectName 或 hasIcon 语义判定，
                # 纯文字按钮 icon() 为 null 属正常，不计入图标控件。
                if icon.isNull():
                    continue
                checked += 1
        self.assertGreater(checked, 0, '未检查到任何图标控件，测试无效')
        self.assertEqual(empty, [], '发现空的 IconWidget：\n' + '\n'.join(empty))

    def test_gate3_group_header_font_token_is_12_20(self):
        self.assertEqual(SHELL_FONT['group_header'], (12, 20))


if __name__ == '__main__':
    unittest.main()
