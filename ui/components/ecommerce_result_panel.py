"""Incremental, width-aware presentation of the current ecommerce image group."""
from pathlib import Path
from collections import OrderedDict
import json
import re

from PyQt5.QtCore import QEvent, Qt, QRect, QRectF, QSize, QSignalBlocker, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget
from qfluentwidgets import CaptionLabel, CardWidget, CheckBox, FluentIcon as FIF, PushButton, StrongBodyLabel, SwitchButton

from core.api_errors import classify_connection_error, classify_http_error
from core.i18n import tr
from .. import materials
from .. import tokens as _tokens
from ..file_actions import open_local
from ..responsive import WrapLayout
from ..tokens import px

try:
    # v3.8.11 E1：优先复用 Phase3 共用件；未落地时用下方等价契约实现。
    from .ui_visual_common import OverlayActionButton as _OverlayActionBase
except Exception:
    _OverlayActionBase = None

# v3.8.11 度量：tokens.METRICS / SPACE / FONT 已随 set_interface_scale 原地缩放，
# 这里取运行期值，禁止再套 px()。MOTION 是毫秒，不参与缩放。
_V3811_FALLBACKS = {
    'OVERLAY_BTN': 24, 'OVERLAY_INSET': 4, 'OVERLAY_STRIP_H': 32,
}


def _metric(name):
    metrics = getattr(_tokens, 'METRICS', None)
    value = metrics.get(name) if metrics is not None else None
    if value is None:
        value = getattr(_tokens, name, _V3811_FALLBACKS[name])
    return value


def _space(name):
    return _tokens.SPACE[name]


_THUMBNAIL_CACHE = OrderedDict()
_THUMBNAIL_CACHE_LIMIT = 24


def _load_thumbnail_image(value):
    """Cache bounded display images, invalidating regenerated files by mtime."""
    if not value:
        return QImage()
    try:
        path = Path(value).resolve()
        key = (str(path), path.stat().st_mtime_ns)
        image = _THUMBNAIL_CACHE.get(key)
        if image is not None:
            _THUMBNAIL_CACHE.move_to_end(key)
            return image
        image = QImage.fromData(path.read_bytes())
        if image.isNull():
            return image
        if max(image.width(), image.height()) > 1600:
            image = image.scaled(1600, 1600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        # A same-name regeneration should replace its old resident image too.
        for previous in tuple(_THUMBNAIL_CACHE):
            if previous[0] == key[0]:
                del _THUMBNAIL_CACHE[previous]
        _THUMBNAIL_CACHE[key] = image
        while len(_THUMBNAIL_CACHE) > _THUMBNAIL_CACHE_LIMIT:
            _THUMBNAIL_CACHE.popitem(last=False)
        return image
    except (OSError, ValueError, TypeError):
        return QImage()


def _status_text(status):
    return {
        'pending': '', 'running': '', 'succeeded': tr('成功'),
        'failed': tr('失败'), 'skipped': tr('取消'), 'cancelled': tr('取消'),
    }.get(status, '')


def _color_of(value, fallback_alpha=255):
    if isinstance(value, QColor):
        return QColor(value)
    if isinstance(value, (tuple, list)):
        if len(value) >= 4:
            return QColor(*value)
        return QColor(value[0], value[1], value[2], fallback_alpha)
    return QColor(value)


def _lerp_color(start, end, ratio):
    ratio = max(0.0, min(1.0, float(ratio)))
    return QColor(*tuple(round(a + (b - a) * ratio) for a, b in zip(
        (start.red(), start.green(), start.blue(), start.alpha()),
        (end.red(), end.green(), end.blue(), end.alpha()))))


def _overlay_palette():
    """E1：overlay 背景/前景取自 palettes；未落地时用 spec 等值兜底。"""
    colors = materials.palette()
    light = materials.is_light()
    bg = colors.get('overlay_button_bg') or (
        (255, 255, 255, 140) if light else (17, 26, 49, 140))
    bg_hover = colors.get('overlay_button_bg_hover') or (
        (255, 255, 255, 252) if light else (17, 26, 49, 242))
    fg = colors.get('overlay_button_fg') or colors['text2']
    fg_hover = colors.get('overlay_button_fg_hover') or colors['text1']
    return (_color_of(bg), _color_of(bg_hover),
            _color_of(fg), _color_of(fg_hover))


if _OverlayActionBase is not None:
    # fe-foundation 的共用件已落地：直接复用，断言契约由它提供
    # （property('overlayAlpha') / property('focusSource') / property('transitionMs')）。
    _OverlayActionButton = _OverlayActionBase
else:
    # 共用件未落地时的最小等价兜底（同构造签名、同 property 契约）。
    class _OverlayActionButton(QToolButton):
        def __init__(self, icon=None, parent=None, accessibleName=''):
            super().__init__(parent)
            size = _metric('OVERLAY_BTN')
            self.setObjectName('v3811OverlayButton')
            self.setFixedSize(size, size)
            self.setToolButtonStyle(Qt.ToolButtonIconOnly)
            self.setIcon(icon if isinstance(icon, QIcon) else icon.icon())
            self.setIconSize(QSize(max(1, size - 8), max(1, size - 8)))
            if accessibleName:
                self.setAccessibleName(accessibleName)
            self._alpha = 0.55
            self._hovered = False
            self.setProperty('overlayAlpha', self._alpha)
            self.setProperty('focusSource', 'mouse')
            self.setProperty('transitionMs', _tokens.MOTION['fast'])
            self.setMouseTracking(True)
            self.installEventFilter(self)
            self.refresh_colors()

        def overlayAlpha(self):
            return self._alpha

        def focusSource(self):
            return str(self.property('focusSource') or 'mouse')

        def refresh_colors(self):
            bg, bg_hover, fg, fg_hover = _overlay_palette()
            mix = max(0.0, min(1.0, (self._alpha - 0.55) / 0.45))
            fill = _lerp_color(bg, bg_hover, mix)
            self.setStyleSheet(
                '#v3811OverlayButton {background:%s; color:%s; border:0; border-radius:%dpx;}'
                % (fill.name(), _lerp_color(fg, fg_hover, mix).name(), _space('xs')))

        def eventFilter(self, obj, event):
            if obj is self and event.type() in (QEvent.Enter, QEvent.Leave,
                                                 QEvent.FocusIn, QEvent.FocusOut):
                self._hovered = event.type() in (QEvent.Enter, QEvent.FocusIn)
                keyboard = self.property('focusSource') == 'keyboard'
                self._alpha = 1.0 if (self._hovered or keyboard) else 0.55
                self.setProperty('overlayAlpha', self._alpha)
                self.refresh_colors()
            return super().eventFilter(obj, event)


class _Thumbnail(QLabel):
    clicked = pyqtSignal()
    render_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._adaptive = True
        self.aspect_ratio = 1.0
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(100)
        self._resize_timer.timeout.connect(self.render_requested)
        self.apply_adaptive(True)

    def apply_adaptive(self, adaptive):
        self._adaptive = bool(adaptive)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(1, round(width / self.aspect_ratio)) if self._adaptive else max(1, width)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._resize_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._resize_timer.stop()
        self.render_requested.emit()

    def closeEvent(self, event):
        self._resize_timer.stop()
        super().closeEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _ActionStrip(QWidget):
    """E1 动作条：只覆盖右上角按钮区，透传鼠标，不参与命中测试。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('ecommerceOverlayActionStrip')
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.hide()

    def refresh_colors(self):
        fill = materials.surface_fill()
        self.setStyleSheet(
            '#ecommerceOverlayActionStrip {background:%s; border:0;'
            ' border-top-left-radius:%dpx; border-top-right-radius:%dpx;}'
            % (fill.name(), px(8), px(8)))


class EcommerceResultCard(CardWidget):
    regenerate_requested = pyqtSignal(object)
    selection_changed = pyqtSignal()
    log_message = pyqtSignal(str, str)
    preview_requested = pyqtSignal(str)

    def __init__(self, record, parent=None, *, adaptive=True):
        super().__init__(parent)
        self.record = {}
        self._busy = False
        self._has_image = False
        self._feedback_positive = False
        self._adaptive = bool(adaptive)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumHeight(1 if self._adaptive else px(90))
        self.setMinimumWidth(0)
        self._hover = False
        self.badge_label = StrongBodyLabel()
        self.status_label = self._label()
        self.select_checkbox = CheckBox()
        self.select_checkbox.setAccessibleName(tr('选择'))
        self.select_checkbox.setToolTip(tr('选择此失败图进行重生'))
        self.select_checkbox.toggled.connect(self.selection_changed)
        self.badge_label.setParent(self)
        self.select_checkbox.setParent(self)
        self.status_label.setParent(self)
        self.status_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.thumbnail = _Thumbnail()
        self.thumbnail.setAlignment(Qt.AlignCenter)
        self.thumbnail.setTextFormat(Qt.PlainText)
        self.thumbnail.apply_adaptive(self._adaptive)
        self.thumbnail.clicked.connect(self._request_preview)
        self.thumbnail.render_requested.connect(self._render_thumbnail)
        self.thumbnail.setParent(self)
        # E1：视觉动作条（透传鼠标），使按钮不直接压在图像像素上。
        self.action_strip = _ActionStrip(self)
        self.action_strip.refresh_colors()
        self.size_label = self._label()
        self.error_label = self._label()
        self.warning_label = self._label()
        self.size_label.setParent(self)
        self.error_label.setParent(self)
        self.warning_label.setParent(self)
        # v3.8.11 E1：动作按钮移入缩略图右上角 32px 动作条，默认 55% alpha。
        self.regenerate_button = _OverlayActionButton(
            FIF.SYNC, parent=self, accessibleName=tr('重新生成此图'))
        self.regenerate_button.setObjectName('ecommerceOverlayRegenerate')
        self.regenerate_button.setToolTip(tr('重生成此图'))
        self.regenerate_button.clicked.connect(
            lambda: self.regenerate_requested.emit(self.record['item_id']))
        self.folder_button = _OverlayActionButton(
            FIF.FOLDER, parent=self, accessibleName=tr('打开所在文件夹'))
        self.folder_button.setObjectName('ecommerceOverlayFolder')
        self.folder_button.setToolTip(tr('打开所在文件夹'))
        self.folder_button.clicked.connect(self._open_folder)
        self.update_record(record)

    @staticmethod
    def _label():
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText)
        label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        return label

    def update_record(self, record):
        self.record = dict(record)
        self.record['warnings'] = list(record.get('warnings') or [])
        kind = tr('轮') if record['kind'] == 'carousel' else tr('详')
        self.badge_label.setText(f'{kind}{record["seq"]}')
        self.status_label.setText(_status_text(record.get('status', 'pending')))
        self.status_label.setToolTip(tr('模型：{model}').format(model=record.get('model') or ''))
        failed = record.get('status') == 'failed'
        self.select_checkbox.setVisible(failed)
        if not failed:
            self.select_checkbox.setChecked(False)
        self.size_label.setText(str(record.get('size') or ''))
        error_text, error_tooltip = self._display_error(record.get('error') or '', record)
        self.error_label.setText(error_text)
        self.error_label.setToolTip(error_tooltip)
        self.error_label.hide()
        references = list(record.get('reference_paths') or [])
        warnings = [warning for warning in self.record['warnings']
                    if references or '参考图可能未被模型采用' not in str(warning)]
        image_tokens = record.get('image_tokens')
        self._feedback_positive = False
        if references and isinstance(image_tokens, int) and image_tokens > 0:
            warnings.append(tr('已参考 {count} 张图（image_tokens={tokens}）').format(
                count=len(references), tokens=image_tokens))
            self._feedback_positive = True
        elif references and image_tokens == 0:
            note = tr('参考图可能未被模型采用，请核对')
            if note not in warnings:
                warnings.append(note)
        elif image_tokens is None:
            warnings = [warning for warning in warnings
                        if '参考图可能未被模型采用' not in str(warning)]
        self.warning_label.setText('\n'.join(str(warning) for warning in warnings))
        self.warning_label.hide()
        self._render_thumbnail()
        self.set_busy(self._busy)
        self.refresh_colors()
        self.setToolTip('\n'.join(filter(None, (
            self.badge_label.text(), self.size_label.text(), self.status_label.toolTip(),
            self.error_label.text(), self.warning_label.text()))))
        self._place_content()
        self.updateGeometry()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        image = _load_thumbnail_image(self.record.get('file_path')) if self._adaptive else QImage()
        if not image.isNull():
            return max(1, round((width - 4) * image.height() / image.width()) + 4)
        return max(px(90), width)

    def sizeHint(self):
        return QSize(px(110), px(110))

    def image_content_rect(self):
        """v3.8.11 E1：图像内容矩形（动作条以下），供相交/命中断言。

        thumbnail widget 的几何与像素渲染沿用既有比例/裁切语义（缩放测试依赖
        它）；动作条在 widget 坐标的 y∈[0, OVERLAY_STRIP_H)，因此有效图像内容
        从 frame.top()+OVERLAY_STRIP_H 起。按钮 rect 只落在动作条内，与本矩形
        不相交；命中区仍只是按钮自身，点图像中心命中 thumbnail。
        """
        geometry = self.thumbnail.geometry()
        top = min(geometry.bottom(), _metric('OVERLAY_STRIP_H'))
        return QRect(geometry.left(), top, geometry.width(),
                     max(0, geometry.bottom() - top + 1))

    def _place_content(self):
        width, height = self.width(), self.height()
        bar = px(22)
        strip = _metric('OVERLAY_STRIP_H')
        inset = _metric('OVERLAY_INSET')
        button_size = _metric('OVERLAY_BTN')
        gap = _space('xs')
        self.thumbnail.setGeometry(2, 2, max(1, width - 4), max(1, height - 4))
        self.badge_label.hide()
        # U7-c 徽章统一 20 高：宽度按文字自适应，最小 20（改前为 34×22 定尺）
        self.badge_label.setFixedHeight(px(20))
        self.badge_label.setMinimumWidth(px(20))
        self.badge_label.setGeometry(
            px(4), px(3), max(px(20), self.badge_label.sizeHint().width()), px(20))
        self.status_label.setGeometry(1, max(0, height - bar - 1), max(1, width - 2), bar)
        self.status_label.setAlignment(Qt.AlignCenter)
        self.size_label.setGeometry(px(4), max(0, height - bar * 2), max(1, width - px(8)), bar)
        self.size_label.hide()
        # 失败复选框留在动作条左端，与右侧两个动作按钮互斥不相交。
        self.select_checkbox.setGeometry(inset, inset, px(28), px(28))
        # E1：动作按钮固定在右上角 32px 动作条内，距框右/上 OVERLAY_INSET。
        # 默认 55% alpha 常驻可见（hover/键盘焦点升到 1.0），命中区仅按钮自身。
        for button in (self.regenerate_button, self.folder_button):
            button.setFixedSize(button_size, button_size)
        self.folder_button.move(max(0, width - inset - button_size), inset)
        self.regenerate_button.move(max(0, width - inset - 2 * button_size - gap), inset)
        strip_left = max(self.select_checkbox.geometry().right() + 1,
                         self.regenerate_button.x() - inset)
        self.action_strip.setGeometry(strip_left, 0, max(0, width - strip_left), strip)
        self.action_strip.setVisible(True)
        for button in (self.regenerate_button, self.folder_button):
            button.setVisible(True)
            button.raise_()
        for index, label in enumerate((self.error_label, self.warning_label)):
            label.setGeometry(px(4), px(30 + index * 25), max(1, width - px(8)), px(24))
            label.hide()
        self.thumbnail.lower()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_content()

    def enterEvent(self, event):
        self._hover = True
        self._place_content()
        self._render_thumbnail()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self._place_content()
        self._render_thumbnail()
        super().leaveEvent(event)

    # U7-c 数据面板底统一 surface.card：数据卡（缩略图格）跟随主题 token，
    # 不再沿用库内 white@13/21/8 的固定微染（多主题下与页面底不同族）。
    def _normalBackgroundColor(self):
        return materials.surface_fill()

    def _hoverBackgroundColor(self):
        return materials.surface_fill(1)

    def _pressedBackgroundColor(self):
        return materials.surface_fill(2)

    def paintEvent(self, event):
        super().paintEvent(event)
        colors = materials.palette()
        status = self.record.get('status')
        color = colors['success'] if status == 'succeeded' else (
            colors['error'] if status == 'failed' else colors['accent'])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(color), 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), px(8), px(8))

    def _render_thumbnail(self):
        self.thumbnail._resize_timer.stop()
        self._has_image = False
        self.thumbnail.clear()
        status = self.record.get('status', 'pending')
        if status == 'succeeded':
            path = self.record.get('file_path')
            image = _load_thumbnail_image(path)
            if not image.isNull():
                ratio = self.devicePixelRatioF()
                width, height = max(1, self.thumbnail.width()), max(1, self.thumbnail.height())
                canvas = QPixmap(round(width * ratio), round(height * ratio))
                canvas.setDevicePixelRatio(ratio)
                canvas.fill(Qt.transparent)
                painter = QPainter(canvas)
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(0, 0, width, height), px(8), px(8))
                painter.setClipPath(clip)
                painter.fillRect(QRectF(0, 0, width, height), QColor(materials.palette()['bg2']))
                physical_width, physical_height = round(width * ratio), round(height * ratio)
                zoom = 1.04 if self._hover and not self._adaptive else 1.0
                scaled = image.scaled(round(physical_width * zoom), round(physical_height * zoom),
                                      Qt.KeepAspectRatio if self._adaptive else Qt.KeepAspectRatioByExpanding,
                                      Qt.SmoothTransformation)
                self.thumbnail.aspect_ratio = image.width() / image.height()
                if not self._adaptive:
                    source = QRectF((scaled.width() - physical_width) / 2,
                                    (scaled.height() - physical_height) / 2,
                                    physical_width, physical_height)
                    painter.drawImage(QRectF(0, 0, width, height), scaled, source)
                else:
                    rendered_width, rendered_height = scaled.width() / ratio, scaled.height() / ratio
                    target = QRectF((width - rendered_width) / 2, (height - rendered_height) / 2,
                                    rendered_width, rendered_height)
                    painter.drawImage(target, scaled, QRectF(scaled.rect()))
                painter.end()
                self.thumbnail.setPixmap(canvas)
                self._has_image = True
            else:
                self.thumbnail.setText('')
                self.thumbnail.setToolTip(tr('文件缺失'))
        else:
            self.thumbnail.setText('')
        self.thumbnail.setCursor(Qt.PointingHandCursor if self._has_image else Qt.ArrowCursor)
        self.setCursor(self.thumbnail.cursor())

    @staticmethod
    def _display_error(value, record):
        raw = str(value or '')
        safe = re.sub(r'(?i)\b(?:sk-[\w-]+|vup_[\w-]+)', '[REDACTED]', raw)
        safe = re.sub(r'(?i)(bearer\s+)\S+', r'\1[REDACTED]', safe)
        safe = re.sub(r'(?i)((?:api[_ -]?key|token|authorization)\s*[=:]\s*)\S+',
                      r'\1[REDACTED]', safe)
        lowered = raw.casefold()
        if not raw:
            return '', ''
        if any(marker in lowered for marker in (
                'httpsconnectionpool', 'connectionpool', 'proxyerror', 'connectionerror',
                'sslerror', 'unexpected_eof', 'ssl_c_syscall', 'handshake', 'max retries',
                'readtimeout', 'connecttimeout', 'timed out', 'timeout')):
            return tr(classify_connection_error(raw)['message']), safe

        status = record.get('status_code') if isinstance(record, dict) else None
        if isinstance(status, str) and status.isdecimal():
            status = int(status)
        if not isinstance(status, int) or isinstance(status, bool):
            status = None
        if status is None:
            match = re.search(r'\bHTTP\s*(\d{3})\b', raw, flags=re.IGNORECASE)
            status = int(match.group(1)) if match else None
        embedded_error = re.search(r'\{\s*"error"\s*:', raw)
        payload_text = raw[embedded_error.start():] if embedded_error else raw.lstrip()
        if status is None and payload_text.startswith(('{', '[')):
            try:
                payload, _end = json.JSONDecoder().raw_decode(payload_text)
                error = payload.get('error', payload) if isinstance(payload, dict) else {}
                candidate = error.get('code') if isinstance(error, dict) else None
                if isinstance(candidate, str) and candidate.isdecimal():
                    candidate = int(candidate)
                status = candidate if isinstance(candidate, int) and not isinstance(candidate, bool) else None
            except (TypeError, ValueError):
                status = None
            if status is None:
                status = 400
        if status is not None:
            classified = classify_http_error(status, raw, kind='image')
            if classified['category'] == 'http':
                message = tr('HTTP {code}：{message}').format(
                    code=status, message=tr('请求失败，请检查线路与参数'))
            else:
                message = tr(classified['message'])
            return message, safe
        return safe, safe

    def apply_adaptive(self, adaptive, *, update_geometry=True):
        self._adaptive = bool(adaptive)
        self.setMinimumHeight(1 if self._adaptive else px(90))
        self.thumbnail.apply_adaptive(self._adaptive)
        self._render_thumbnail()
        if update_geometry:
            self.updateGeometry()

    def refresh_interface_scale(self):
        self.setMinimumHeight(1 if self._adaptive else px(90))
        self.thumbnail.apply_adaptive(self._adaptive)
        self._place_content()
        self.thumbnail._resize_timer.start()
        self.updateGeometry()

    def closeEvent(self, event):
        self.thumbnail._resize_timer.stop()
        super().closeEvent(event)

    def _request_preview(self):
        """结果图点击进灯箱预览（需求：生成结果图也要能点开看大图）。"""
        if self._has_image:
            self.preview_requested.emit(self.record.get('item_id', ''))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self._request_preview()
        super().mouseReleaseEvent(event)

    def _open_image(self):
        if self._has_image:
            open_local(self.record['file_path'], self.log_message.emit, folder=False)

    def _open_folder(self):
        path = self._folder_path()
        if path:
            open_local(path, self.log_message.emit, folder=True)

    def _folder_path(self):
        path = self.record.get('file_path')
        return str(Path(path).parent) if path else self.record.get('output_dir', '')

    def set_busy(self, busy):
        self._busy = bool(busy)
        if self._busy:
            self.select_checkbox.setChecked(False)
        self.select_checkbox.setEnabled(not self._busy and self.record.get('status') == 'failed')
        self.regenerate_button.setEnabled(not self._busy)
        try:
            path = self._folder_path()
            folder_exists = bool(path and Path(path).is_dir())
        except (OSError, ValueError):
            folder_exists = False
        self.folder_button.setEnabled(folder_exists)

    def refresh_colors(self):
        colors = materials.palette()
        self.action_strip.refresh_colors()
        self.regenerate_button.refresh_colors()
        self.folder_button.refresh_colors()
        status = self.record.get('status')
        status_color = colors['success'] if status == 'succeeded' else (
            colors['error'] if status == 'failed' else colors['accent'])
        self.badge_label.setStyleSheet('color: %s;' % colors['text1'])
        # U7-c 面板底色统一：状态胶囊底改走 surface.card token（原 ecommerce 'single_card'）
        self.status_label.setStyleSheet('color:%s;background:%s;border-radius:%dpx;' % (
            status_color, materials.rgba(tuple(materials.surface_fill().getRgb())), px(4)))
        self.setStyleSheet('EcommerceResultCard {border:2px solid %s;border-radius:%dpx;}' % (status_color, px(8)))
        self.size_label.setStyleSheet('color: %s;' % colors['text2'])
        self.error_label.setStyleSheet('color: %s;' % colors['error'])
        self.warning_label.setStyleSheet('color: %s;' % (
            colors['success'] if self._feedback_positive else colors['warning']))
        background = QColor(colors['bg2']).name()
        self.thumbnail.setStyleSheet(
            'color: %s; background: %s; border-radius: %dpx;' %
            (colors['text2'], background, px(8)))


class _ResultGrid(WrapLayout):
    def _arrange(self, rect, apply):
        spacing = max(0, self.spacing())
        width = max(1, rect.width())
        items = self._visible_items()
        columns = min(self.max_columns, max(1, (width + spacing) // (px(90) + spacing)))
        self.columns = columns
        cell, remainder = divmod(max(1, width - spacing * (columns - 1)), columns)
        top = rect.y()
        for offset in range(0, len(items), columns):
            row = items[offset:offset + columns]
            left, height = rect.x(), 0
            for index, item in enumerate(row):
                w = cell + int(index < remainder)
                h = item.widget().heightForWidth(w)
                if apply:
                    item.setGeometry(QRect(left, top, w, h))
                height = max(height, h)
                left += w + spacing
            top += height + spacing
        return top - rect.y() - (spacing if items else 0)


class EcommerceResultPanel(QWidget):
    regenerate_requested = pyqtSignal(object)
    regenerate_failed_requested = pyqtSignal()
    regenerate_selected_requested = pyqtSignal(list)
    log_message = pyqtSignal(str, str)
    preview_requested = pyqtSignal(object, int)

    def __init__(self, parent=None, *, config_manager=None):
        super().__init__(parent)
        self.config_manager = config_manager
        config = getattr(config_manager, 'config', {})
        self._adaptive = bool(config.get('ecommerce', {}).get('thumbnail_adaptive', True))
        self.cards = {}
        self._busy = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(12))
        self.title_label = StrongBodyLabel(tr('结果'))
        # v3.8.11 E3：状态标题 FONT.subtitle + elide + tooltip 全文。
        self._apply_status_title_font()
        self.title_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.title_label)
        self.regenerate_failed_button = PushButton(tr('重生成失败项'))
        self.regenerate_failed_button.setEnabled(False)
        self.regenerate_failed_button.clicked.connect(self.regenerate_failed_requested)
        self.regenerate_selected_button = PushButton()
        self.regenerate_selected_button.clicked.connect(
            lambda: self.regenerate_selected_requested.emit(self.selected_keys()))
        self.select_all_checkbox = CheckBox(tr('全选失败'))
        self.select_all_checkbox.toggled.connect(self._select_all_failed)
        self.adaptive_label = CaptionLabel(tr('图片自适应'))
        self.adaptive_switch = SwitchButton()
        self.adaptive_switch.setOnText('')
        self.adaptive_switch.setOffText('')
        self.adaptive_switch.setChecked(self._adaptive)
        self.adaptive_switch.checkedChanged.connect(self.set_adaptive)
        # v3.8.11 E2：语义分组拆两行——选择/重生一行、显示偏好一行，
        # 行间 SPACE.lg=16，两控件矩形不相交且都不删除。
        selection_row = WrapLayout(spacing=_space('md'))
        selection_row.addWidget(self.select_all_checkbox)
        selection_row.addWidget(self.regenerate_selected_button)
        selection_row.addWidget(self.regenerate_failed_button)
        preference_row = WrapLayout(spacing=_space('md'))
        preference_row.addWidget(self.adaptive_label)
        preference_row.addWidget(self.adaptive_switch)
        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(_space('lg'))
        rows.addLayout(selection_row)
        rows.addLayout(preference_row)
        layout.addLayout(rows)
        self.grid = _ResultGrid(spacing=px(12), card_width=90, max_columns=12)
        layout.addLayout(self.grid)
        self._refresh_selection()
        self.refresh_colors()

    def _on_card_preview(self, item_id):
        records = [card.record for card in self.ordered_cards()
                   if card.record.get('status') == 'succeeded'
                   and card.record.get('file_path')]
        paths = [str(record['file_path']) for record in records]
        if not paths:
            return
        index = next((position for position, record in enumerate(records)
                      if record.get('item_id') == item_id), 0)
        self.preview_requested.emit(paths, min(index, len(paths) - 1))

    def ordered_cards(self):
        return sorted(self.cards.values(), key=lambda card: (card.record['kind'], card.record['seq']))

    def update_item(self, record):
        item_id = record['item_id']
        if item_id in self.cards:
            self.cards[item_id].update_record(record)
        else:
            card = EcommerceResultCard(record, self, adaptive=self._adaptive)
            card.regenerate_requested.connect(self.regenerate_requested)
            card.selection_changed.connect(self._refresh_selection)
            card.log_message.connect(self.log_message)
            card.preview_requested.connect(self._on_card_preview)
            self.cards[item_id] = card
            # Only the layout order changes when an item is first seen. Existing
            # cards retain their identity, pixmap and signal connections.
            while self.grid.count():
                self.grid.takeAt(0)
            for current in self.ordered_cards():
                self.grid.addWidget(current)
        self.set_busy(self._busy)
        self.grid.invalidate()
        self.updateGeometry()

    def clear(self):
        for card in self.cards.values():
            card.thumbnail._resize_timer.stop()
            card.select_checkbox.setChecked(False)
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self.cards.clear()
        self._refresh_selection()
        self.grid.invalidate()
        self.updateGeometry()

    def set_adaptive(self, adaptive):
        adaptive = bool(adaptive)
        changed = adaptive != self._adaptive
        self._adaptive = adaptive
        blocker = QSignalBlocker(self.adaptive_switch)
        self.adaptive_switch.setChecked(adaptive)
        del blocker
        if changed and self.config_manager is not None:
            self.config_manager.update(('ecommerce', 'thumbnail_adaptive'), adaptive)
        self.grid.setEnabled(False)
        try:
            for card in self.cards.values():
                card.apply_adaptive(adaptive, update_geometry=False)
        finally:
            self.grid.setEnabled(True)
        self.grid.invalidate()
        self.updateGeometry()

    def set_busy(self, busy):
        self._busy = bool(busy)
        for card in self.cards.values():
            card.set_busy(self._busy)
        self._refresh_selection()

    def selected_keys(self):
        return [card.record['item_id'] for card in self.ordered_cards()
                if card.record.get('status') == 'failed' and card.select_checkbox.isChecked()]

    def _select_all_failed(self, checked):
        for card in self.cards.values():
            card.select_checkbox.setChecked(
                checked and not self._busy and card.record.get('status') == 'failed')
        self._refresh_selection()

    def _refresh_selection(self):
        failed = [card for card in self.cards.values() if card.record.get('status') == 'failed']
        count = len(self.selected_keys())
        blocker = QSignalBlocker(self.select_all_checkbox)
        self.select_all_checkbox.setChecked(bool(failed) and count == len(failed))
        del blocker
        self.select_all_checkbox.setEnabled(not self._busy and bool(failed))
        self.regenerate_selected_button.setText(tr('重生成选中（{count}）').format(count=count))
        self.regenerate_selected_button.setEnabled(not self._busy and count > 0)
        self.regenerate_failed_button.setEnabled(
            not self._busy and bool(failed))

    def _apply_status_title_font(self):
        """每次按运行期 FONT.subtitle 重贴字体；全局字体状态可能被其它页面改写。"""
        font = self.title_label.font()
        font.setPixelSize(_tokens.FONT['subtitle'])
        self.title_label.setFont(font)

    def set_status_title(self, text):
        """v3.8.11 E3 可复用接口：状态标题 FONT.subtitle + elide + tooltip 全文。

        真实「部分完成（成功 10 / 共 11 张）」标题与「重新生成 / 打开文件夹」
        按钮由 ui/pages/ecommerce_page.py 的 completion_bar 持有；本方法供页面
        接线时直接调用，不改动本文件所有权之外的控件。
        """
        text = str(text or '')
        self._status_title = text
        self._apply_status_title_font()
        self.title_label.setToolTip(text)
        self.title_label.setText(text)
        QTimer.singleShot(0, self._elide_status_title)

    def _elide_status_title(self):
        text = getattr(self, '_status_title', '')
        if not text or not self.title_label.isVisible():
            return
        width = max(1, self.title_label.width())
        elided = self.title_label.fontMetrics().elidedText(text, Qt.ElideRight, width)
        if self.title_label.text() != elided:
            self.title_label.setText(elided)

    def refresh_colors(self):
        self.title_label.setStyleSheet('color: %s;' % materials.palette()['text1'])
        for card in self.cards.values():
            card.refresh_colors()

    def retranslate_ui(self):
        """语言切换：重翻标题/工具栏并按当前语言重绘卡片文案（幂等）。"""
        self._apply_status_title_font()
        self.title_label.setText(getattr(self, '_status_title', '') or tr('结果'))
        self.title_label.setToolTip(getattr(self, '_status_title', ''))
        self.regenerate_failed_button.setText(tr('重生成失败项'))
        self.select_all_checkbox.setText(tr('全选失败'))
        self.adaptive_label.setText(tr('图片自适应'))
        for card in self.cards.values():
            try:
                card.update_record(card.record)
            except Exception:
                continue
        try:
            from ..i18n_helpers import retranslate_tree
            retranslate_tree(self)
        except Exception:
            pass
        self._refresh_selection()
