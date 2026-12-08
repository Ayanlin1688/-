"""U7-b：上传格 / 灯箱 / 预览选图面板 / 平台预览 统一到新材质语言的回归。

覆盖点（与 docs/review/audit-hidden-ui-20261208.md 第四节 U7-b 对应）：
- 上传格：虚线描边退役，改 surface.card.subtle 实底 + 1px 描边 + 圆角 12，hover 提亮可测；
- 灯箱：补上从未实现的遮罩（#000000d9），左右箭头 44 热区 + accessibleName，
  工具条改 surface.floating 自绘；
- 平台预览：外框改 surface.floating（保留选择器与 setStyleSheet）；
- 选图面板：内容层 surface.card、取消全选按钮圆角 12 / 内距 8（高度仍 28）。
"""
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QColor, QImage, QPainter
from PyQt5.QtWidgets import QApplication, QWidget

from core.ecommerce.platforms import get_platform
from core.i18n import set_language
from tests.qt_scale_support import flush_layout, reset_interface_scaling
from ui import materials
from ui.components import image_upload_grid as upload_grid_module
from ui.components.image_lightbox import ImageLightbox
from ui.components.image_upload_grid import ImageUploadGrid
from ui.components.platform_preview_dialog import PlatformPreviewDialog
from ui.components.preview_selection_panel import PreviewSelectionPanel
from ui.theme import apply_ui_mode
from ui.tokens import px


def solid_png(width, height, rgb=(42, 157, 102)):
    def chunk(name, payload):
        return (struct.pack('!I', len(payload)) + name + payload +
                struct.pack('!I', zlib.crc32(name + payload) & 0xFFFFFFFF))

    scanline = b'\x00' + bytes(rgb) * width
    raw = scanline * height
    header = struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) +
            chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def render_on(widget, background):
    """把控件画到指定底色上，得到「用户实际看到的合成像素」。"""
    image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(background)
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    return image


def pixel(widget_image, x, y):
    # premultiplied 图像必须走 pixelColor()，QColor(pixel()) 的 alpha 会被预乘骗过。
    return widget_image.pixelColor(int(x), int(y))


class _SurfaceCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        reset_interface_scaling(self.app)
        apply_ui_mode('dark')
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()

    def tearDown(self):
        apply_ui_mode('dark')
        reset_interface_scaling(self.app)
        self.temp.cleanup()

    def image(self, name='a.png', size=(80, 60)):
        path = self.root / name
        path.write_bytes(solid_png(size[0], size[1]))
        return str(path)


class UploadAddTileSurfaceTests(_SurfaceCase):
    """上传添加格：surface.card.subtle 实底（虚线退役）。"""

    def grid(self):
        grid = ImageUploadGrid('product', 6, uniform=True)
        grid.set_paths([], emit=False)
        grid.resize(px(420), px(140))
        grid.show()
        flush_layout(self.app, grid)
        self.addCleanup(grid.deleteLater)
        return grid

    def test_style_sheet_has_no_dashed_border(self):
        grid = self.grid()
        self.assertNotIn('dashed', grid.styleSheet())
        self.assertNotIn('DashLine', grid.styleSheet())
        # 源码里也不允许再出现虚线语言。
        source = Path(upload_grid_module.__file__).read_text(encoding='utf-8')
        self.assertNotIn('DashLine', source)
        self.assertNotIn('1.5px dashed', source)

    def test_add_tile_radius_is_container_token(self):
        self.assertEqual(px(upload_grid_module.ADD_TILE_RADIUS), px(12))

    def test_hover_lifts_tile_fill_by_at_least_8(self):
        grid = self.grid()
        tile = grid.add_tile()
        self.assertIsNotNone(tile)
        background = QColor(materials.palette()['bg2'])
        # 采样点取格内左侧空白区：避开「+」与「点击上传」文字与 1px 描边。
        point = (px(10), tile.height() // 2)
        normal = pixel(render_on(tile, background), *point)

        tile._hover = True
        tile.update()
        hovered = pixel(render_on(tile, background), *point)

        delta = max(abs(a - b) for a, b in zip(normal.getRgb(), hovered.getRgb()))
        self.assertGreaterEqual(delta, 8, (normal.getRgb(), hovered.getRgb()))
        # hover 底色必须比常态更亮（暗色主题下是主色微光叠加）。
        self.assertGreater(sum(hovered.getRgb()[:3]), sum(normal.getRgb()[:3]))

    def test_hover_border_switches_to_accent(self):
        """描边取自主色 token：既验证 hover 换色，也防住 QPen 拿到字符串的静默异常。"""
        grid = self.grid()
        tile = grid.add_tile()
        background = QColor(materials.palette()['bg2'])
        point = (tile.width() // 2, 0)
        normal = pixel(render_on(tile, background), *point)
        tile._hover = True
        tile.update()
        hovered = pixel(render_on(tile, background), *point)
        delta = max(abs(a - b) for a, b in zip(normal.getRgb()[:3], hovered.getRgb()[:3]))
        self.assertGreaterEqual(delta, 20, (normal.getRgb(), hovered.getRgb()))
        accent = QColor(materials.accent_color())
        self.assertGreaterEqual(hovered.blue(), accent.blue() - 12)


class LightboxSurfaceTests(_SurfaceCase):
    """灯箱：遮罩 / 44 热区 / accName / floating 工具条。"""

    def dialog(self):
        parent = QWidget()
        parent.setGeometry(40, 30, px(1200), px(820))
        parent.show()
        flush_layout(self.app, parent)
        self.addCleanup(parent.deleteLater)
        dialog = ImageLightbox.show_images(
            parent, [self.image('one.png', (240, 120)), self.image('two.png', (90, 160))])
        flush_layout(self.app, dialog)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_overlay_mask_reaches_alpha_200_outside_panel(self):
        dialog = self.dialog()
        pixmap = dialog.grab()
        self.assertFalse(pixmap.isNull())
        image = pixmap.toImage()
        width, height = image.width(), image.height()
        corners = [(1, 1), (width - 2, 1), (1, height - 2), (width - 2, height - 2)]
        for x, y in corners:
            alpha = pixel(image, x, y).alpha()
            self.assertGreaterEqual(alpha, 200, (x, y, alpha))
        # 逐点复核遮罩取值来自 ECOMMERCE['mask']（#000000d9 = alpha 217）。
        self.assertEqual(pixel(image, 1, 1).alpha(), materials.ECOMMERCE['mask'][3])
        # 遮罩是半透明的：叠到白底上应明显压暗（217/255 ≈ 0.85）。
        white = QImage(1, 1, QImage.Format_ARGB32)
        white.fill(QColor(255, 255, 255))
        painter = QPainter(white)
        painter.drawImage(0, 0, image, 1, 1, 1, 1)
        painter.end()
        self.assertLess(white.pixelColor(0, 0).red(), 60)

    def test_nav_buttons_are_44_with_accessible_names(self):
        dialog = self.dialog()
        self.assertEqual(dialog.prev_button.width(), px(44))
        self.assertEqual(dialog.prev_button.height(), px(44))
        self.assertEqual(dialog.next_button.width(), px(44))
        self.assertEqual(dialog.prev_button.accessibleName(), '上一张')
        self.assertEqual(dialog.next_button.accessibleName(), '下一张')
        # 右侧边距仍 24（_place_navs 未改边距，只把居中用的高度换成 44）。
        self.assertEqual(dialog.prev_button.x(), px(24))
        self.assertEqual(dialog.body.width() - dialog.next_button.geometry().right() - 1,
                         px(24))
        for button in (dialog.prev_button, dialog.next_button):
            self.assertLessEqual(
                abs(button.geometry().center().y() - dialog.body.rect().center().y()), 1)

    def test_header_paints_floating_fill(self):
        dialog = self.dialog()
        header = dialog.header
        self.assertEqual(header.objectName(), 'lightboxHeader')
        image = render_on(header, QColor(materials.palette()['bg1']))
        # 工具条左侧内距之外、上缘 24px 反光带以下的干净填充像素。
        sampled = pixel(image, px(8), px(40))
        expected = QColor(materials.floating_fill())
        # 渲染目标是不透明底（窗口调色板），floating_fill 的 88% alpha 会与底色
        # 合成，因此按通道给 4 的余量；旧工具条色 #1E1E2E 与本值差 5~14 会被判失败。
        for actual_channel, expected_channel in zip(sampled.getRgb()[:3], expected.getRgb()[:3]):
            self.assertLessEqual(abs(actual_channel - expected_channel), 4,
                                 (sampled.getRgb(), expected.getRgb()))
        # 上缘内侧反光带必须比中段更亮（证明走的是 floating 绘制链而非纯色块）。
        top = pixel(image, px(8), 2)
        self.assertGreater(sum(top.getRgb()[:3]), sum(sampled.getRgb()[:3]))


class PreviewSelectionPanelSurfaceTests(_SurfaceCase):
    """选图面板：内容层 surface.card，取消全选按钮圆角 12。"""

    def panel(self):
        panel = PreviewSelectionPanel(
            ['missing-carousel-1.png', 'missing-carousel-2.png'],
            ['missing-detail-1.png'])
        panel.resize(px(260), px(700))
        panel.show()
        flush_layout(self.app, panel)
        self.addCleanup(panel.deleteLater)
        return panel

    def test_clear_button_radius_and_height(self):
        panel = self.panel()
        button = panel.clear_buttons['carousel']
        self.assertEqual(button.height(), px(28))
        self.assertIn('border-radius:%dpx' % px(12), button.styleSheet())
        self.assertIn('padding:0 %dpx' % px(8), button.styleSheet())

    def test_content_uses_surface_card(self):
        panel = self.panel()
        card = materials.rgba(materials.palette()['surface'])
        self.assertIn(card, panel._content.styleSheet())
        # 既有主题断言依赖的面板基底 token 仍在。
        self.assertIn(materials.ecommerce_color('preview_sidebar_bg'), panel.styleSheet())
        self.assertIn(materials.rgba(materials.surface_border().getRgb()), panel.styleSheet())


class PlatformPreviewSurfaceTests(_SurfaceCase):
    """平台预览：整窗外框 surface.floating（保留选择器与 setStyleSheet）。"""

    def dialog(self):
        parent = QWidget()
        parent.setGeometry(30, 20, px(1400), px(860))
        parent.show()
        flush_layout(self.app, parent)
        self.addCleanup(parent.deleteLater)
        group = dict(group_id='u7b', product_name='陶瓷杯',
                     platforms=[get_platform('taobao')],
                     config=dict(carousel_count=1, detail_count=1),
                     manifest={'items': [
                         dict(kind='carousel', seq=1, status='succeeded',
                              file=self.image('c1.png')),
                         dict(kind='detail', seq=1, status='succeeded',
                              file=self.image('d1.png')),
                     ]}, thumbs=[])
        dialog = PlatformPreviewDialog(parent, group)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_overlay_frame_uses_floating_material(self):
        dialog = self.dialog()
        sheet = dialog.styleSheet()
        self.assertIn('QWidget#platformPreviewOverlay', sheet)
        self.assertIn('border-radius:%dpx' % px(materials.SURFACE_FLOATING['radius']), sheet)
        self.assertIn(materials.rgba(materials.floating_fill().getRgb()), sheet)
        self.assertIn(materials.rgba(materials.surface_border(0, elevated=True).getRgb()), sheet)
        self.assertIn('border:1px solid', sheet)

    def test_refresh_colors_keeps_floating_frame(self):
        dialog = self.dialog()
        dialog.refresh_colors()
        sheet = dialog.styleSheet()
        self.assertIn(materials.rgba(materials.floating_fill().getRgb()), sheet)
        self.assertIn('border-radius', sheet)


if __name__ == '__main__':
    unittest.main()
