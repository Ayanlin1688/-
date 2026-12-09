"""Startup screen using the shared LIN raster icon and English product name."""
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QSplashScreen

from core.i18n import tr
from core.version import APP_NAME, APP_VERSION
from .components.brand_widgets import logo_pixmap
from .assets import asset_path

# 闪屏是一张固定尺寸位图：它在 MainWindow（界面缩放）创建之前绘制，
# 因此这里的坐标是位图像素，不走 px()——px() 读的是「当时尚未应用」的界面缩放，
# 放进模块常量还会被导入期数值冻死。缩放位图本身由 Windows 高 DPI 负责。
WIDTH, HEIGHT = 420, 236
RADIUS = 16
LOGO_SIZE = 48


def _background():
    """按当前主题材质绘制启动画面（bg1→bg2 渐变 + bg.aura 环境光 + frame 描边）。"""
    from . import materials

    pixmap = QPixmap(WIDTH, HEIGHT)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, WIDTH, HEIGHT)
        border = rect.adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(border, RADIUS, RADIUS)
        # 与主窗口同一套材质：纵向 bg1→bgm→bg2 基底 + 环境光斑（bg.aura 同色系），
        # 圆角描边取主题 frame，标题/版本行取 text1 / text2——不再有硬编码色值与
        # 旧的浅色线性渐变，切主题后闪屏自动跟随。
        painter.save()
        painter.setClipPath(path)
        materials.paint_background(painter, rect, opaque=True)
        painter.restore()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(materials.frame_line_color(), 1))
        painter.drawRoundedRect(border, RADIUS, RADIUS)

        logo = logo_pixmap(LOGO_SIZE)
        painter.drawPixmap(int((WIDTH - LOGO_SIZE) / 2), 46, logo)
        font = painter.font()
        font.setPixelSize(17)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(materials.text_color(1)))
        painter.drawText(QRectF(0, 136, WIDTH, 26), Qt.AlignCenter, APP_NAME)
        font.setPixelSize(11)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(materials.text_color(2)))
        painter.drawText(QRectF(0, 166, WIDTH, 20), Qt.AlignCenter, f'v{APP_VERSION} · ' + tr('正在启动…'))
    finally:
        painter.end()
    return pixmap


def show_splash():
    """显示启动画面；任何异常都静默降级，绝不阻塞启动。"""
    try:
        splash = QSplashScreen(_background())
        splash.setWindowTitle(APP_NAME)
        splash.setWindowIcon(QIcon(str(asset_path('app.ico'))))
        splash.show()
        return splash
    except Exception:
        return None
