"""Startup screen using the shared LIN raster icon and English product name."""
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PyQt5.QtWidgets import QSplashScreen

from core.i18n import tr
from core.version import APP_NAME, APP_VERSION
from .components.brand_widgets import logo_pixmap
from .assets import asset_path

WIDTH, HEIGHT = 420, 236


def _background():
    pixmap = QPixmap(WIDTH, HEIGHT)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    rect = QRectF(0, 0, WIDTH, HEIGHT)
    gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
    gradient.setColorAt(0, QColor('#F5F6FA'))
    gradient.setColorAt(1, QColor('#EDEFF5'))
    painter.setPen(QColor('#E4E7EE'))
    painter.setBrush(gradient)
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
    logo = logo_pixmap(72)
    painter.drawPixmap(int((WIDTH - 72) / 2), 46, logo)
    painter.setPen(QColor('#181C26'))
    font = painter.font()
    font.setPixelSize(17)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(QRectF(0, 136, WIDTH, 26), Qt.AlignCenter, APP_NAME)
    font.setPixelSize(11)
    font.setBold(False)
    painter.setFont(font)
    painter.setPen(QColor('#5A6076'))
    painter.drawText(QRectF(0, 166, WIDTH, 20), Qt.AlignCenter, f'v{APP_VERSION} · ' + tr('正在启动…'))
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
