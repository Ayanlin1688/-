"""Standalone video creation page.

The page is deliberately independent from the existing video automation page.
It owns the form, preview state and task history presentation; the protocol and
task persistence are provided by :mod:`core.manual_video`.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QCoreApplication, QEvent, QRect, QSize, Qt, QSignalBlocker, QThread, QTimer, pyqtSignal, QPointF
from PyQt5.QtGui import QColor, QDesktopServices, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QBoxLayout, QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit,
    QProgressBar, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget, QApplication,
)
from PyQt5.QtCore import QUrl


def _prefer_windows_media_backend():
    # WMF is available on Windows 10/11 and decodes MP4 without requiring
    # third-party DirectShow codecs. Preserve an explicit user preference;
    # Qt can still fall back to DirectShow when WMF is unavailable.
    if os.name == 'nt':
        os.environ.setdefault('QT_MULTIMEDIA_PREFERRED_PLUGINS', 'windowsmediafoundation,directshow')


_prefer_windows_media_backend()
try:
    from PyQt5.QtMultimedia import (QAbstractVideoBuffer, QAbstractVideoSurface, QMediaContent,
                                    QMediaPlayer, QVideoFrame, QVideoSurfaceFormat)
except ImportError:  # pragma: no cover - optional multimedia backend
    QMediaContent = QMediaPlayer = QAbstractVideoSurface = None
from qfluentwidgets import ComboBox, IconWidget, InfoBar, InfoBarPosition, LineEdit, PrimaryPushButton, PushButton, StrongBodyLabel, TitleLabel, ToolButton, setCustomStyleSheet, FluentIcon as FIF

from core.i18n import register_retranslate, tr
from core.line_routing import resolve_line
from core.video_capabilities import capabilities, validate_media_file
from core.image_uploader import ImageUploader
from core.http_client import Cancelled
from core.media_transcode import (MAX_REFERENCE_BYTES, TranscodeCancelled,
                                  cleanup_transcoded_video, compress_reference_video,
                                  ffmpeg_binary)
from core.model_catalog import builtin_models, classify_model, normalize_model_id, family_for
from core.model_parameters import model_options
from core.video_prompt_limits import prompt_limit_for
from .. import materials
from ..components.image_lightbox import ImageLightbox
from ..components.empty_state import EmptyStateWidget
from ..components.vector_glyph import VectorGlyph
from ..components.model_selector import catalog_snapshot
from ..responsive import (
    CoalescedCall, apply_form_content_grid, content_mode, limit_body_text, scrollable_body,
)
from ..shell.tokens import BREAK_CONTENT_STACK, GUTTER
from ..tokens import logical_width, px


_ORPHAN_WORKERS = set()
_ORPHAN_WORKERS_LOCK = threading.Lock()
_SHUTDOWN_HOOK_CONNECTED = False


def _color(key):
    try:
        return materials.ecommerce_color(key)
    except (KeyError, AttributeError):
        return materials.text_color(1)


if QAbstractVideoSurface is not None:
    class _VideoFrameSurface(QAbstractVideoSurface):
        frame_ready = pyqtSignal(QImage)

        def supportedPixelFormats(self, handleType=QAbstractVideoBuffer.NoHandle):
            if handleType != QAbstractVideoBuffer.NoHandle:
                return []
            return [QVideoFrame.Format_RGB32, QVideoFrame.Format_ARGB32,
                    QVideoFrame.Format_RGB24, QVideoFrame.Format_RGB565, QVideoFrame.Format_RGB555]

        def present(self, frame):
            mapped = QVideoFrame(frame)
            if not mapped.map(QAbstractVideoBuffer.ReadOnly):
                return False
            try:
                image_format = QVideoFrame.imageFormatFromPixelFormat(mapped.pixelFormat())
                if image_format == QImage.Format_Invalid:
                    return False
                bits = mapped.bits()
                bits.setsize(mapped.mappedBytes())
                image = QImage(bits, mapped.width(), mapped.height(), mapped.bytesPerLine(), image_format)
                # Some Windows decoders leave RGB32's unused alpha byte at zero.
                # Normalize it before painting into the translucent main window.
                image = (image.convertToFormat(QImage.Format_RGB888)
                         if image_format == QImage.Format_RGB32 else image.copy())
                if self.surfaceFormat().scanLineDirection() == QVideoSurfaceFormat.BottomToTop:
                    image = image.mirrored(False, True)
            finally:
                mapped.unmap()
            self.frame_ready.emit(image)
            return True


class _VideoPreviewWidget(QWidget):
    """Paint decoded Qt frames inside the translucent window without a native overlay."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._image = QImage()
        self._aspect_mode = Qt.KeepAspectRatio
        self.surface = _VideoFrameSurface(self)
        self.surface.frame_ready.connect(self._set_frame, Qt.QueuedConnection)

    def _set_frame(self, image):
        changed = self._image.size() != image.size()
        self._image = image
        if changed:
            page = self.parentWidget()
            while page is not None and not isinstance(page, VideoCreationPage):
                page = page.parentWidget()
            if page is not None:
                QTimer.singleShot(0, page._update_preview_geometry)
        self.update()

    def aspectRatioMode(self):
        return self._aspect_mode

    def setAspectRatioMode(self, mode):
        self._aspect_mode = mode
        self.update()

    def frameRect(self):
        size = self._image.size().scaled(self.size(), self._aspect_mode)
        return QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                     size.width(), size.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(_color('video_creation_preview_bg')))
        if not self._image.isNull():
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(self.frameRect(), self._image)

    def showFullScreen(self):
        self._embedded_flags = self.windowFlags()
        self.setWindowFlag(Qt.Window, True)
        super().showFullScreen()

    def showNormal(self):
        self.setWindowFlags(getattr(self, '_embedded_flags', Qt.Widget))
        super().showNormal()
        if self.parentWidget() is not None and self.parentWidget().layout() is not None:
            self.parentWidget().layout().invalidate()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.isFullScreen():
            self.showNormal()
            event.accept()
            return
        super().keyPressEvent(event)


class _ElidedMediaName(QLabel):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self._full_text = str(text or '')
        self.setToolTip(self._full_text)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._update_text()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_text()

    def _update_text(self):
        self.setText(self.fontMetrics().elidedText(self._full_text, Qt.ElideMiddle,
                                                   max(0, self.width())))


class _ReferenceVideoDialog(QDialog):
    """Use the same Qt frame surface as the result preview for local references."""
    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(tr('参考视频预览'))
        self.resize(px(720), px(520))
        self.player = QMediaPlayer(self)
        if not self.player.isAvailable():
            self.deleteLater()
            raise RuntimeError('media backend unavailable')
        layout = QVBoxLayout(self)
        layout.addWidget(_ElidedMediaName(Path(path).name, self))
        self.video = _VideoPreviewWidget(self)
        layout.addWidget(self.video, 1)
        self.play_button = PushButton(tr('暂停'), self)
        layout.addWidget(self.play_button)
        self.player.setVideoOutput(self.video.surface)
        self.play_button.clicked.connect(self._toggle)
        self.player.stateChanged.connect(lambda state: self.play_button.setText(
            tr('暂停') if state == QMediaPlayer.PlayingState else tr('播放')))
        self.player.error.connect(self._failed)
        self._path = str(path)
        self._fallback_opened = False

    def play(self):
        self.show()
        self.player.setMedia(QMediaContent(QUrl.fromLocalFile(self._path)))
        self.player.play()

    def _toggle(self):
        if self.player.state() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _failed(self, *_args):
        if self._fallback_opened:
            return
        self._fallback_opened = True
        parent = self.parentWidget()
        self.close()
        if parent is not None:
            parent._open_system_video()

    def closeEvent(self, event):
        _ReferenceMediaRow._release_player(self.player)
        super().closeEvent(event)


class _ReferenceMediaRow(QFrame):
    remove_requested = pyqtSignal(str)

    def __init__(self, path, kind, warning_callback, parent=None, transcode_status=''):
        super().__init__(parent)
        self.path, self.kind = str(path), str(kind)
        self.warning_callback = warning_callback
        self.setObjectName('videoReferenceMediaRow')
        self.setMinimumHeight(px(44))
        self._player = None
        self._duration_player = None
        self._play_requested = False
        self._audio_loaded = False
        self._video_dialog = None
        self._duration_text = ''
        self._transcode_status = str(transcode_status or '')
        self.name_label = _ElidedMediaName(Path(self.path).name, self)
        self.name_label.setObjectName('videoReferenceMediaName')
        try:
            size = Path(self.path).stat().st_size
            size_text = f'{size / 1024**2:.1f} MB' if size >= 1024**2 else f'{max(1, size // 1024)} KB'
        except OSError:
            size_text = '—'
        self._size_text = size_text
        self.meta_label = QLabel(size_text, self)
        self.meta_label.setObjectName('videoReferenceMediaMeta')
        self.meta_label.setWordWrap(True)
        self.meta_label.setMinimumWidth(px(120))
        self.meta_label.setMaximumWidth(px(230))
        self.play_button = ToolButton(FIF.PLAY, self)
        self.play_button.setObjectName('videoReferenceMediaPlay')
        self.play_button.setFixedSize(px(30), px(30))
        self.play_button.setToolTip(tr('播放'))
        self.play_button.clicked.connect(self.toggle_playback)
        self.remove_button = ToolButton(FIF.DELETE, self)
        self.remove_button.setObjectName('videoReferenceMediaRemove')
        self.remove_button.setFixedSize(px(30), px(30))
        self.remove_button.setToolTip(tr('删除参考素材'))
        self.remove_button.clicked.connect(lambda: self.remove_requested.emit(self.path))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(8), px(4), px(4), px(4))
        layout.setSpacing(px(8))
        layout.addWidget(self.name_label, 1)
        layout.addWidget(self.meta_label)
        layout.addWidget(self.play_button)
        layout.addWidget(self.remove_button)
        if self.kind == 'videos':
            self._try_add_video_duration()
        elif self.kind == 'audios':
            self._try_add_audio_player()
        self.setCursor(Qt.PointingHandCursor)
        self._refresh_style()
        self._refresh_meta()

    def set_transcode_status(self, text):
        self._transcode_status = str(text or '')
        self._refresh_meta()

    def set_pending(self, pending):
        self.remove_button.setEnabled(not pending)
        self.remove_button.setToolTip(tr('参考视频正在压缩') if pending else tr('删除参考素材'))

    def _refresh_meta(self):
        parts = [part for part in (self._transcode_status, self._duration_text) if part]
        self.meta_label.setText(' · '.join(parts) if parts else self._size_text)
        self.meta_label.setToolTip(' · '.join(filter(None, [self._size_text,
                                                             self._transcode_status,
                                                             self._duration_text])))

    def _try_add_video_duration(self):
        if QMediaPlayer is None:
            return
        try:
            player = QMediaPlayer(self)
            if not player.isAvailable():
                player.deleteLater()
                return
            self._duration_player = player
            player.durationChanged.connect(self._set_duration)
            try:
                player.error.connect(self._release_duration_player)
            except (AttributeError, TypeError):
                pass
            player.setMedia(QMediaContent(QUrl.fromLocalFile(self.path)))
        except Exception:
            self._duration_player = None

    def _try_add_audio_player(self):
        if QMediaPlayer is None:
            return
        try:
            player = QMediaPlayer(self)
            if not player.isAvailable():
                player.deleteLater()
                return
            self._player = player
            player.stateChanged.connect(self._state_changed)
            try:
                player.error.connect(self._playback_failed)
            except (AttributeError, TypeError):
                pass
        except Exception:
            self._player = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_playback()
        super().mousePressEvent(event)

    def _state_changed(self, state):
        playing = QMediaPlayer is not None and state == QMediaPlayer.PlayingState
        self.play_button.setIcon(FIF.PAUSE.icon() if playing else FIF.PLAY.icon())
        self.play_button.setToolTip(tr('暂停') if playing else tr('播放'))

    def _set_duration(self, milliseconds):
        if int(milliseconds or 0) > 0:
            seconds = int(milliseconds) // 1000
            self._duration_text = f'{seconds // 60:02d}:{seconds % 60:02d}'
            self._refresh_meta()
            QTimer.singleShot(0, self._release_duration_player)

    def _release_duration_player(self, *_args):
        if self._duration_player is not None:
            self._release_player(self._duration_player)

    @staticmethod
    def _release_player(player):
        # DirectShow retains the file handle after stop(); detach its source
        # before the row is removed or its local file can be deleted.
        blocker = QSignalBlocker(player)
        player.stop()
        player.setMedia(QMediaContent())
        del blocker

    def toggle_playback(self):
        if self.kind == 'videos':
            if self._video_dialog is not None:
                self._video_dialog.raise_()
                self._video_dialog.activateWindow()
                return True
            if QMediaPlayer is not None and QAbstractVideoSurface is not None:
                try:
                    dialog = _ReferenceVideoDialog(self.path, self)
                    self._video_dialog = dialog
                    dialog.finished.connect(lambda _result, current=dialog: self._video_dialog_closed(current))
                    dialog.destroyed.connect(lambda _obj=None, current=dialog: self._video_dialog_closed(current))
                    dialog.play()
                    return True
                except Exception:
                    self._video_dialog = None
            return self._open_system_video()
        if self._player is None:
            self.warning_callback(tr('当前设备无法播放音频，请检查系统音频输出'))
            return False
        try:
            if self._player.state() == QMediaPlayer.PlayingState:
                self._player.pause()
            else:
                self._play_requested = True
                if not self._audio_loaded:
                    self._player.setMedia(QMediaContent(QUrl.fromLocalFile(self.path)))
                    self._audio_loaded = True
                self._player.play()
            return True
        except Exception:
            self._playback_failed()
            return False

    def _video_dialog_closed(self, dialog):
        if self._video_dialog is dialog:
            self._video_dialog = None

    def _open_system_video(self):
        try:
            if QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)):
                self.warning_callback(tr('已使用系统默认播放器打开参考视频'))
                return True
        except Exception:
            pass
        self.warning_callback(tr('无法打开参考视频，请检查文件关联'))
        return False

    def _playback_failed(self, *_args):
        self._state_changed(QMediaPlayer.StoppedState if QMediaPlayer is not None else 0)
        if self._play_requested:
            self._play_requested = False
            self._audio_loaded = False
            if self._player is not None:
                self._release_player(self._player)
            self.warning_callback(tr('音频播放失败，请检查文件或系统音频输出'))

    def stop(self):
        self._play_requested = False
        self._audio_loaded = False
        if self._video_dialog is not None:
            self._video_dialog.close()
        for player in (self._player, self._duration_player):
            if player is not None:
                self._release_player(player)

    def refresh_interface_scale(self):
        self.setMinimumHeight(px(44))
        for button in (self.play_button, self.remove_button):
            button.setFixedSize(px(30), px(30))
            button.setIconSize(QSize(px(16), px(16)))
        self.layout().setContentsMargins(px(8), px(4), px(4), px(4))
        self.layout().setSpacing(px(8))

    def _refresh_style(self):
        self.setStyleSheet(
            'QFrame#videoReferenceMediaRow {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QLabel#videoReferenceMediaMeta {color:%s;}'
            % (_color('video_creation_surface'), _color('video_creation_border'), px(6),
               _color('video_creation_muted')))

    def refresh_colors(self):
        self._refresh_style()


def _dispose_worker(worker):
    with _ORPHAN_WORKERS_LOCK:
        _ORPHAN_WORKERS.discard(worker)
    try:
        worker.deleteLater()
    except RuntimeError:
        pass


def _wait_orphan_workers():
    with _ORPHAN_WORKERS_LOCK:
        workers = tuple(_ORPHAN_WORKERS)
    for worker in workers:
        if worker.isRunning():
            worker.wait()
        _dispose_worker(worker)


class _CountStepper(QWidget):
    valueChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('videoGenerationCountStepper')
        self._minimum, self._maximum, self._value = 1, 10, 1
        self.setFixedHeight(px(34))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        layout = QHBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(0)
        self.minus_button = QToolButton(self); self.minus_button.setObjectName('videoCountMinus')
        self.minus_button.setText('\N{MINUS SIGN}'); self.minus_button.setFixedSize(px(28), px(28))
        self.minus_button.clicked.connect(lambda: self.setValue(self._value - 1))
        self.value_label = QLabel('1', self); self.value_label.setObjectName('videoCountValue')
        self.value_label.setAlignment(Qt.AlignCenter); self.value_label.setFixedSize(px(72), px(34))
        self.plus_button = QToolButton(self); self.plus_button.setObjectName('videoCountPlus')
        self.plus_button.setText('+'); self.plus_button.setFixedSize(px(28), px(28))
        self.plus_button.clicked.connect(lambda: self.setValue(self._value + 1))
        layout.addWidget(self.minus_button, 0, Qt.AlignVCenter); layout.addWidget(self.value_label, 0, Qt.AlignVCenter); layout.addWidget(self.plus_button, 0, Qt.AlignVCenter)
        self._refresh()

    def _refresh(self):
        self.minus_button.setEnabled(self._value > self._minimum)
        self.plus_button.setEnabled(self._value < self._maximum)

    def value(self): return self._value

    def setValue(self, value):
        try: value = int(value)
        except (TypeError, ValueError): return
        value = max(self._minimum, min(self._maximum, value))
        if value == self._value:
            self._refresh(); return
        self._value = value; self.value_label.setText(str(value)); self._refresh(); self.valueChanged.emit(value)

    def setRange(self, minimum, maximum):
        self._minimum, self._maximum = int(minimum), max(int(minimum), int(maximum)); self.setValue(self._value)

    def minimum(self): return self._minimum
    def maximum(self): return self._maximum

    def refresh_interface_scale(self):
        self.setFixedHeight(px(34)); self.minus_button.setFixedSize(px(28), px(28)); self.plus_button.setFixedSize(px(28), px(28)); self.value_label.setFixedSize(px(72), px(34))


def _paint_surface_highlight(painter, rect):
    """surface.card: 1px top highlight, matched to the workspace card material."""
    glow = QColor(255, 255, 255, 175 if materials.is_light() else 48)
    painter.setPen(QPen(glow, 1))
    inset = px(14)
    painter.drawLine(QPointF(rect.left() + inset, rect.top() + 1),
                     QPointF(rect.right() - inset, rect.top() + 1))


class _VideoCard(QFrame):
    def __init__(self, object_name='videoCreationCard', parent=None):
        super().__init__(parent); self.setObjectName(object_name); self.refresh_colors()

    def refresh_colors(self):
        self.setStyleSheet(
            'QFrame#%s {background:%s; border:1px solid %s; border-radius:%dpx;}'
            % (self.objectName(), _color('video_creation_surface'), _color('video_creation_border'), px(16)))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        _paint_surface_highlight(painter, self.rect())
        painter.end()


class _ReferenceImageDropZone(QFrame):
    files_dropped = pyqtSignal(object)
    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('videoReferenceImageDropZone')
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(8), px(6), px(8), px(6))
        self.label = QLabel(tr('点击或拖入参考图片'), self)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        layout.addWidget(self.label)

    @staticmethod
    def _paths(event):
        allowed = {'.jpg', '.jpeg', '.png', '.webp'}
        return [url.toLocalFile() for url in event.mimeData().urls()
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in allowed]

    def dragEnterEvent(self, event):
        paths = self._paths(event)
        if paths:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = self._paths(event)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

class _HistoryRow(QFrame):
    clicked = pyqtSignal(object)
    delete_requested = pyqtSignal(object)
    folder_requested = pyqtSignal(object)
    regenerate_requested = pyqtSignal(object)

    def __init__(self, record, parent=None):
        super().__init__(parent); self.record = dict(record or {}); self.setObjectName('videoHistoryRow')
        # Pagination creates rows at the active scale, so keep their px geometry
        # under one owner when the interface scale changes again.
        self.setProperty('studioManagedScale', True)
        self.setCursor(Qt.PointingHandCursor); self.setMinimumHeight(px(64))
        layout = QHBoxLayout(self); layout.setContentsMargins(px(8), px(6), px(8), px(6)); layout.setSpacing(px(8))
        thumb = QLabel(self); thumb.setObjectName('videoHistoryThumb'); thumb.setFixedSize(px(64), px(40)); thumb.setAlignment(Qt.AlignCenter); thumb.setText(tr('视频')); layout.addWidget(thumb)
        text_box = QVBoxLayout(); text_box.setSpacing(px(2));
        prompt = QLabel(str(self.record.get('prompt_name') or self.record.get('prompt') or tr('未命名视频')), self); prompt.setObjectName('videoHistoryPrompt'); prompt.setWordWrap(True); prompt.setMaximumHeight(px(34)); text_box.addWidget(prompt)
        created = self.record.get('created_at')
        try:
            stamp = datetime.fromtimestamp(float(created)).strftime('%Y-%m-%d %H:%M') if created else ''
        except (TypeError, ValueError, OSError):
            stamp = str(created or '').replace('T', ' ')[:16]
        meta = QLabel(' · '.join(filter(None, [stamp, f"{self.record.get('duration', '')}s" if self.record.get('duration') else '', str(self.record.get('output_size') or ''), str(self.record.get('model') or '')])), self); meta.setObjectName('videoHistoryMeta'); text_box.addWidget(meta)
        layout.addLayout(text_box, 1)
        meta.setWordWrap(True)
        meta.setMinimumWidth(0)
        meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        status_text = {'pending': tr('等待中'), 'running': tr('生成中'), 'processing': tr('生成中'), 'downloading': tr('下载中'), 'succeeded': tr('已完成'), 'completed': tr('已完成'), 'failed': tr('失败'), 'cancelled': tr('已取消')}
        self.status = QLabel(status_text.get(str(self.record.get('status') or '').lower(), tr('等待中')), self); self.status.setObjectName('videoHistoryStatus'); layout.addWidget(self.status)
        actions = (
            (FIF.PLAY, self.regenerate_requested, 'videoHistoryRegenerate', tr('重新生成')),
            (FIF.FOLDER, self.folder_requested, 'videoHistoryFolder', tr('打开文件夹')),
            (FIF.DELETE, self.delete_requested, 'videoHistoryDelete', tr('删除记录')),
        )
        for icon, signal, name, tooltip in actions:
            button = ToolButton(icon, self); button.setObjectName(name); button.setIconSize(QSize(px(16), px(16))); button.setFixedSize(px(30), px(30)); button.setToolTip(tooltip); button.clicked.connect(lambda _=False, s=signal: s.emit(self.record)); layout.addWidget(button)
        self._refresh_style()

    def refresh_interface_scale(self):
        self.setMinimumHeight(px(64))
        self.layout().setContentsMargins(px(8), px(6), px(8), px(6))
        self.layout().setSpacing(px(8))
        self.layout().itemAt(1).layout().setSpacing(px(2))
        self.findChild(QLabel, 'videoHistoryThumb').setFixedSize(px(64), px(40))
        self.findChild(QLabel, 'videoHistoryPrompt').setMaximumHeight(px(34))
        for button in self.findChildren(ToolButton):
            button.setFixedSize(px(30), px(30))
            button.setIconSize(QSize(px(16), px(16)))
        self._refresh_style()

    def retranslate_ui(self):
        statuses = {'pending': '等待中', 'running': '生成中', 'processing': '生成中',
                    'downloading': '下载中', 'succeeded': '已完成', 'completed': '已完成',
                    'failed': '失败', 'cancelled': '已取消'}
        self.status.setText(tr(statuses.get(str(self.record.get('status') or '').lower(), '等待中')))
        for name, text in [('videoHistoryRegenerate', '重新生成'),
                           ('videoHistoryFolder', '打开文件夹'), ('videoHistoryDelete', '删除记录')]:
            self.findChild(ToolButton, name).setToolTip(tr(text))

    def _refresh_style(self):
        self.setStyleSheet('QFrame#videoHistoryRow {background:%s; border:1px solid %s; border-radius:%dpx;} QLabel#videoHistoryThumb {background:%s; color:%s; border-radius:%dpx;} QPushButton {padding:0;}' % (_color('video_creation_surface'), _color('video_creation_border'), px(8), _color('video_creation_preview_bg'), _color('video_creation_muted'), px(6)))
        self.findChild(QLabel, 'videoHistoryMeta').setStyleSheet('color:%s;' % _color('video_creation_muted'))
        self.status.setStyleSheet('color:%s;' % materials.text_color(1))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and not any(button.geometry().contains(event.pos()) for button in self.findChildren(ToolButton)):
            self.clicked.emit(self.record)
        super().mouseReleaseEvent(event)


class _SubmitWorker(QThread):
    submitted = pyqtSignal(object)
    task_updated = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, manager, kwargs, parent=None):
        super().__init__(parent); self.manager = manager; self.kwargs = kwargs

    def run(self):
        try:
            if hasattr(self.manager, 'prepare_tasks') and hasattr(self.manager, 'run_tasks'):
                self.manager.on_task = self.task_updated.emit
                tasks = self.manager.prepare_tasks(**self.kwargs)
                self.submitted.emit(tasks); self.manager.run_tasks(tasks)
            elif callable(self.manager):
                self.submitted.emit(self.manager(**self.kwargs))
            else:
                raise RuntimeError(tr('视频生成服务暂不可用'))
        except Exception as error:  # noqa: BLE001
            self.failed.emit(str(error))


class _MediaUploadWorker(QThread):
    uploaded = pyqtSignal(str, str, str)
    progress = pyqtSignal(int, int)
    failed = pyqtSignal(str)

    def __init__(self, config, paths, kind, parent=None, transcoded_paths=()):
        super().__init__(parent)
        self.config, self.paths, self.kind = config, paths, kind
        self.remaining = list(paths)
        self.transcoded_paths = set(map(str, transcoded_paths))
        self._cancel = threading.Event()
        self.cancelled = False

    def cancel(self):
        self._cancel.set()

    def _check_cancel(self):
        if self._cancel.is_set():
            raise Cancelled()

    def run(self):
        uploader = None
        try:
            uploader = ImageUploader.from_config(self.config, check_cancel=self._check_cancel)
            for index, path in enumerate(self.paths):
                self._check_cancel()
                url = uploader.upload_file(path, kind=self.kind)
                self._check_cancel()
                self.remaining.remove(path)
                if str(path) in self.transcoded_paths:
                    cleanup_transcoded_video(path)
                    self.transcoded_paths.discard(str(path))
                self.uploaded.emit(self.kind, path, url)
                self.progress.emit(index + 1, len(self.paths))
        except Cancelled:
            self.cancelled = True
            for path in tuple(self.transcoded_paths):
                cleanup_transcoded_video(path)
            self.transcoded_paths.clear()
        except Exception as error:
            if self._cancel.is_set():
                self.cancelled = True
                for path in tuple(self.transcoded_paths):
                    cleanup_transcoded_video(path)
                self.transcoded_paths.clear()
                return
            status = getattr(error, 'status_code', None)
            if '内置上传凭据缺失' in str(error):
                message = tr('内置上传凭据缺失，请联系维护者')
            elif status in (401, 403):
                message = tr('参考素材上传鉴权失败，请联系维护者')
            elif status == 429:
                message = tr('素材上传限流，请稍后重试')
            elif status in (400, 413, 415, 422):
                message = tr('素材上传被拒绝，请检查文件格式与大小')
            else:
                message = tr('参考素材上传失败，请检查素材上传线路后重试')
            self.failed.emit(message)
        finally:
            if uploader is not None:
                uploader.close()


class _VideoCompressWorker(QThread):
    compressed = pyqtSignal(object)
    progress = pyqtSignal(int, int)
    failed = pyqtSignal(str)

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.paths = list(paths)
        self._cancel = threading.Event()
        self.cancelled = False
        self.created_paths = []

    def cancel(self):
        self._cancel.set()

    def run(self):
        results = []
        try:
            for index, path in enumerate(self.paths):
                if self._cancel.is_set():
                    raise TranscodeCancelled()
                output, original_size, compressed_size = compress_reference_video(
                    path, cancel_event=self._cancel)
                if self._cancel.is_set():
                    cleanup_transcoded_video(output)
                    raise TranscodeCancelled()
                self.created_paths.append(output)
                results.append((str(path), output, original_size, compressed_size))
                self.progress.emit(index + 1, len(self.paths))
            if self._cancel.is_set():
                raise TranscodeCancelled()
            self.compressed.emit(results)
        except TranscodeCancelled:
            self.cancelled = True
            for path in self.created_paths:
                cleanup_transcoded_video(path)
        except Exception as error:
            for path in self.created_paths:
                cleanup_transcoded_video(path)
            self.failed.emit(str(error) or tr('参考视频压缩失败，请检查文件或安装 ffmpeg'))


def _video_records(config_manager):
    try: records = catalog_snapshot(config_manager, 'video') or {}
    except Exception: records = builtin_models()
    result = {}
    for model_id, record in (records or {}).items():
        if isinstance(record, dict) and record.get('available', True) is not False and (
                record.get('kind') == 'video'
                or classify_model(model_id, record.get('supported_endpoint_types', ())) == 'video'):
            result[str(model_id)] = dict(record)
    return result


class VideoCreationPage(QWidget):
    task_submitted = pyqtSignal(object)
    history_changed = pyqtSignal()
    log_message = pyqtSignal(str, str)
    navigate_workspace = pyqtSignal()
    open_settings_requested = pyqtSignal()

    def __init__(self, config_manager, parent=None):
        super().__init__(parent); self.setObjectName('videoCreationPage'); self.config_manager = config_manager
        self._workers, self._worker, self._manager, self.manager_factory = [], None, None, None
        self._tasks = {}; self._history_records = []; self._history_page = 1; self._history_query = ''
        self._history_dirty = True
        self._upload_worker = None
        self._compress_worker = None
        self._media_names = {}
        self._media_local_paths = {}
        self._media_upload_display_paths = {}
        self._compressed_temp_paths = set()
        self._compression_pending_paths = []
        self._compression_kind = ''
        self._transcode_status_by_original = {}
        self._media_rows = {'videos': [], 'audios': []}
        self._retry_upload = None
        self._capabilities = None
        self._active_model = ''
        self._records = {}
        self._protocol_support = {}
        self._catalog_refresh_pending = False
        self._layout_mode = None
        self._ratio_explicit = False  # R1：窄屏空态默认 16:9，用户显式选过就照用户的选择
        self._layout_call = CoalescedCall(self, self._fit_columns, 80)
        self._preview_layout_call = CoalescedCall(self, self._update_preview_geometry, 80)
        self._build_ui(); self._load_config_defaults(); self._refresh_models(getattr(self, '_configured_model', '')); self._update_form_state()
        register_retranslate(self)
        materials.register_theme_callback(self.refresh_colors)
        self.refresh_colors()

    @property
    def busy(self): return self.has_running_workers()

    def _build_ui(self):
        self.setMinimumWidth(0)
        root = scrollable_body(self)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body_content.setMinimumWidth(0)
        self.body_content.installEventFilter(self)
        self.body_scroll.viewport().installEventFilter(self)
        root.setContentsMargins(px(GUTTER), px(16), px(GUTTER), px(20)); root.setSpacing(px(16))
        header = self.header_layout = QBoxLayout(QBoxLayout.LeftToRight)
        from ..shell.page_header import PageHeader
        self.page_header = PageHeader(title=tr('视频制作'),
                                      caption=tr('把想法写成画面，从这里开始。'))
        self.title_label = self.page_header.title_label
        self.caption_label = self.page_header.caption_label
        self.videoCreationCaption = self.caption_label
        self.caption_label.setObjectName('videoCreationCaption')
        self.caption_label.setMinimumWidth(0)
        header.addWidget(self.page_header, 1)
        self.workspace_link = PushButton(FIF.DOCUMENT, tr('AI 视频工作台'), self); self.workspace_link.setObjectName('videoWorkspaceLink'); self.workspace_link.clicked.connect(self.navigate_workspace.emit); header.addWidget(self.workspace_link); root.addLayout(header)
        self.body_layout = QBoxLayout(QBoxLayout.LeftToRight); self.body_layout.setSpacing(px(24));
        self.left_column = QWidget(self); self.left_column.setMinimumWidth(0); self.left_column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred); left = QVBoxLayout(self.left_column); left.setContentsMargins(0, 0, 0, 0); left.setSpacing(px(12)); left.addWidget(self._build_settings_card(), 1); self.body_layout.addWidget(self.left_column, 0)
        self.right_column = QWidget(self); self.right_column.setMinimumWidth(0); self.right_column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred); right = QVBoxLayout(self.right_column); right.setContentsMargins(0, 0, 0, 0); right.setSpacing(px(12)); right.addWidget(self._build_preview_card(), 2); right.addWidget(self._build_history_card(), 1); self.body_layout.addWidget(self.right_column, 1); root.addLayout(self.body_layout)
        for combo in (self.model_combo, self.ratio_combo, self.output_size_combo):
            combo.setMinimumWidth(0)
            combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.ratio_combo.currentIndexChanged.connect(self._on_ratio_selected)
        # 显式画幅追踪：默认画幅（9:16）被再次选中时 Qt 不发 currentIndexChanged，
        # 但这次选择仍应算用户显式指定，空态默认 16:9 不能覆盖；配置回填和模型
        # 能力同步会阻塞信号，不应算作用户选择。
        _base_set_ratio_text = self.ratio_combo.setCurrentText

        def _set_ratio_text_explicit(text):
            explicit = not self.ratio_combo.signalsBlocked()
            _base_set_ratio_text(text)
            if explicit:
                self._ratio_explicit = True
                self._preview_layout_call.schedule()

        self.ratio_combo.setCurrentText = _set_ratio_text_explicit
        for label in (self.settings_caption, self.preview_caption, self.history_caption,
                      self.history_detail_hint, self.progress_label, self.progress_model_label):
            label.setWordWrap(True)
            label.setMinimumWidth(0)
        # R1：正文最多约 72 字符宽，超长换行；不把说明文字拉成整页长行。
        for label in (self.caption_label, self.settings_caption, self.preview_caption,
                      self.history_caption, self.history_detail_hint, self.info_bar,
                      self.reference_hint, self.upload_status, self.parameters_hint,
                      self.prompt_count_label, self.prompt_limit_hint):
            limit_body_text(label)
        root.addStretch(1)
        self._fit_columns()

    def _build_settings_card(self):
        card = self.settings_card = _VideoCard('videoCreationSettingsCard', self.left_column); card.setMinimumWidth(0); card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred); layout = QVBoxLayout(card); layout.setContentsMargins(px(16), px(16), px(16), px(16)); layout.setSpacing(px(12))
        head = QHBoxLayout(); text = QVBoxLayout(); self.settings_title = StrongBodyLabel(tr('创作设置'), card); self.settings_title.setObjectName('sectionTitle'); self.settings_caption = QLabel(tr('选择模型，描述你的画面'), card); text.addWidget(self.settings_title); text.addWidget(self.settings_caption); head.addLayout(text, 1); self.settings_toggle = QToolButton(card); self.settings_toggle.setObjectName('videoSettingsToggle'); self.settings_toggle.setText('-'); self.settings_toggle.setCheckable(True); self.settings_toggle.setChecked(True); self.settings_toggle.setFixedSize(px(28), px(28)); self.settings_toggle.setCursor(Qt.PointingHandCursor); self.settings_toggle.setToolTip(tr('收起')); self.settings_toggle.clicked.connect(self._toggle_settings); head.addWidget(self.settings_toggle); layout.addLayout(head)
        self.settings_body = QWidget(card); body = QVBoxLayout(self.settings_body); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(px(12));
        layout.setAlignment(Qt.AlignTop); body.setAlignment(Qt.AlignTop)
        self.model_label = QLabel(tr('视频模型'), self.settings_body); self.model_label.setObjectName('sectionTitle'); body.addWidget(self.model_label); self.model_combo = ComboBox(self.settings_body); self.model_combo.setObjectName('videoModelCombo'); self.model_selector = self.model_combo; self.model_combo.currentIndexChanged.connect(self._model_changed); self.model_combo.currentIndexChanged.connect(lambda _index: self._update_form_state()); body.addWidget(self.model_combo)
        api_row = QHBoxLayout(); self.api_label = QLabel(tr('API 连接'), self.settings_body); self.api_label.setObjectName('sectionTitle'); api_row.addWidget(self.api_label); api_row.addStretch(1); self.api_status = QLabel(self._api_status_text(), self.settings_body); self.api_status.setObjectName('videoApiStatus'); api_row.addWidget(self.api_status); self._style_api_status(); self.api_button = QToolButton(self.settings_body); self.api_button.setObjectName('videoApiButton'); self.api_button.setText('>'); self.api_button.setFixedSize(px(28), px(28)); self.api_button.setCursor(Qt.PointingHandCursor); self.api_button.setToolTip(tr('打开设置')); self.api_button.clicked.connect(self.open_settings_requested.emit); api_row.addWidget(self.api_button); body.addLayout(api_row)
        self.mode_label = QLabel(tr('生成模式'), self.settings_body); self.mode_label.setObjectName('sectionTitle'); body.addWidget(self.mode_label); mode_row = QHBoxLayout(); self.text_mode_button = PushButton(tr('文生视频'), self.settings_body); self.text_mode_button.setCheckable(True); self.text_mode_button.setChecked(True); self.reference_mode_button = PushButton(tr('参考素材'), self.settings_body); self.reference_mode_button.setCheckable(True); mode_row.addWidget(self.text_mode_button); mode_row.addWidget(self.reference_mode_button); self.text_mode_button.clicked.connect(lambda: self._set_mode('text')); self.reference_mode_button.clicked.connect(lambda: self._set_mode('reference')); body.addLayout(mode_row)
        desc_row = QHBoxLayout(); self.prompt_label = QLabel(tr('画面描述'), self.settings_body); self.prompt_label.setObjectName('sectionTitle'); desc_row.addWidget(self.prompt_label); desc_row.addStretch(1); self.expand_prompt_button = QToolButton(self.settings_body); self.expand_prompt_button.setObjectName('videoExpandPromptButton'); self.expand_prompt_button.setText(tr('放大')); self.expand_prompt_button.setToolTip(tr('放大')); self.expand_prompt_button.setMinimumSize(px(44), px(28)); self.expand_prompt_button.setCursor(Qt.PointingHandCursor); self.copy_prompt_button = QToolButton(self.settings_body); self.copy_prompt_button.setObjectName('videoCopyPromptButton'); self.copy_prompt_button.setText(tr('复制')); self.copy_prompt_button.setToolTip(tr('复制')); self.copy_prompt_button.setMinimumSize(px(44), px(28)); self.copy_prompt_button.setCursor(Qt.PointingHandCursor); desc_row.addWidget(self.expand_prompt_button); desc_row.addWidget(self.copy_prompt_button); body.addLayout(desc_row)
        self.prompt_edit = QPlainTextEdit(self.settings_body); self.prompt_edit.setObjectName('videoPromptEdit'); self.description_edit = self.prompt_edit; self.prompt_edit.setPlaceholderText(tr('描述你要生成的视频画面（例如：光束掠过湿润的赛博朋克街道，镜头平稳推进，雨水从黑色风衣滴落...）')); self.prompt_edit.setFixedHeight(px(150)); self.prompt_edit.textChanged.connect(self._prompt_text_changed); body.addWidget(self.prompt_edit); self.expand_prompt_button.clicked.connect(self._expand_prompt); self.copy_prompt_button.clicked.connect(self._copy_prompt)
        self.prompt_count_label = QLabel(self.settings_body)
        self.prompt_count_label.setObjectName('videoPromptCount')
        self.prompt_count_label.setWordWrap(True)
        body.addWidget(self.prompt_count_label)
        self.prompt_limit_hint = QLabel(self.settings_body)
        self.prompt_limit_hint.setObjectName('videoPromptLimitHint')
        self.prompt_limit_hint.setWordWrap(True)
        self.prompt_limit_hint.hide()
        body.addWidget(self.prompt_limit_hint)
        self.reference_panel = self._build_reference_panel(self.settings_body); body.addWidget(self.reference_panel)
        self.parameters_panel = self._build_parameters_panel(self.settings_body); body.addWidget(self.parameters_panel)
        self.generate_button = PrimaryPushButton(FIF.PLAY, tr('生成视频 ×1'), self.settings_body); self.generate_button.setObjectName('videoGenerateButton'); self.generate_button.setFixedHeight(px(44)); self.generate_button.clicked.connect(self.submit_generation); body.addWidget(self.generate_button); body.addSpacing(px(16)); body.addStretch(1); layout.addWidget(self.settings_body); self._style_mode_buttons(); self._set_mode('text'); return card

    def _style_mode_buttons(self):
        """V5：分段按钮（文生视频 / 参考素材）双色对样式。

        底色取 ``surface.card.subtle``（主题 surface 的低透明度版本），文字取
        text1，未选中 1px 发丝描边，选中态 2px accent 描边；选中态另叠一层
        accent 微染，保证双主题下 checked / unchecked 有可测量的底色差
        （surface.rgb 与卡底同色，纯 subtle 填充在两套主题里都是 no-op）。
        颜色全部由 ``materials.THEMES`` 生成，不写死色值；切主题由
        qfluentwidgets 的双色对自动切换。
        """
        light_qss = self._mode_button_qss('light')
        dark_qss = self._mode_button_qss('dark')
        for button in (self.text_mode_button, self.reference_mode_button):
            setCustomStyleSheet(button, light_qss, dark_qss)

    def _mode_button_qss(self, theme_id):
        theme = materials.THEMES[theme_id]
        surface = theme['surface']
        subtle = materials.rgba(surface, max(24, surface[3] // 3))
        accent = QColor(theme['accent'])
        checked = materials.rgba((accent.red(), accent.green(), accent.blue()), 38)
        # 选择器必须带 [hasIcon=false]：Fluent 基础样式用同优先级的属性选择器
        # 写死了 padding:5px 12px 6px 12px，普通 PushButton 选择器会被它压过去。
        # 高度账：未选中 28 内容 + 1px 上下内边距 + 1px 描边 = 32；
        # 选中 28 内容 + 0 内边距 + 2px 描边 = 32。两态总高恒等，文字不跳动。
        return ('PushButton[hasIcon=false] {background:%s; color:%s; border:1px solid %s; '
                'border-radius:%dpx; min-height:%dpx; padding:%dpx %dpx;}'
                'PushButton[hasIcon=false]:hover {border-color:%s;}'
                'PushButton[hasIcon=false]:checked {background:%s; color:%s; '
                'border:2px solid %s; padding:0 %dpx; font-weight:600;}'
                'PushButton[hasIcon=false]:checked:hover {border-color:%s;}'
                % (subtle, theme['text1'], materials.rgba(theme['border']), px(8), px(28), px(1), px(14),
                   theme['accent'], checked, theme['text1'], theme['accent'], px(13),
                   theme['accent']))

    def _build_reference_panel(self, parent):
        panel = QWidget(parent); layout = QVBoxLayout(panel); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(px(8)); self.reference_images = []; self.reference_videos = []; self.reference_audios = []
        self.reference_images_label = QLabel(tr('参考图片（0/3）'), panel); layout.addWidget(self.reference_images_label)
        self.reference_image_drop_zone = _ReferenceImageDropZone(panel)
        self.reference_image_drop_zone.setFixedHeight(px(96))
        self.reference_image_drop_zone.setStyleSheet(
            'QFrame#videoReferenceImageDropZone { background:%s; border:1px dashed %s; border-radius:%dpx; } '
            'QLabel { color:%s; }'
            % (_color('video_creation_input'), _color('video_creation_border'), px(8), _color('video_creation_muted'))
        )
        self.reference_image_drop_zone.files_dropped.connect(self._accept_reference_images)
        self.reference_image_drop_zone.clicked.connect(self._choose_reference_images)
        layout.addWidget(self.reference_image_drop_zone)
        self.reference_images_grid_host = QWidget(panel)
        self.reference_images_grid = QGridLayout(self.reference_images_grid_host)
        self.reference_images_grid.setContentsMargins(0, 0, 0, 0)
        self.reference_images_grid.setHorizontalSpacing(px(10))
        self.reference_images_grid.setVerticalSpacing(px(10))
        layout.addWidget(self.reference_images_grid_host)
        # Kept as a compatibility handle for callers that used the old picker.
        self.reference_images_button = PushButton(tr('选择图片'), panel)
        self.reference_images_button.clicked.connect(self._choose_reference_images)
        self.reference_images_button.setVisible(False)
        self.reference_videos_label = QLabel(tr('参考视频（0/3）'), panel); layout.addWidget(self.reference_videos_label); self.reference_videos_button = PushButton(tr('选择视频'), panel); self.reference_videos_button.clicked.connect(lambda: self._choose_media('videos')); layout.addWidget(self.reference_videos_button)
        self.reference_videos_rows_host = QWidget(panel); self.reference_videos_rows_layout = QVBoxLayout(self.reference_videos_rows_host); self.reference_videos_rows_layout.setContentsMargins(0, 0, 0, 0); self.reference_videos_rows_layout.setSpacing(px(6)); layout.addWidget(self.reference_videos_rows_host)
        self.reference_videos_hint = QLabel('', panel); self.reference_videos_hint.setObjectName('videoReferenceUploadUnavailable'); self.reference_videos_hint.setWordWrap(True); self.reference_videos_hint.setVisible(False); layout.addWidget(self.reference_videos_hint)
        self.reference_audios_label = QLabel(tr('参考音频（0/3）'), panel); layout.addWidget(self.reference_audios_label); self.reference_audios_button = PushButton(tr('选择音频'), panel); self.reference_audios_button.clicked.connect(lambda: self._choose_media('audios')); layout.addWidget(self.reference_audios_button)
        self.reference_audios_rows_host = QWidget(panel); self.reference_audios_rows_layout = QVBoxLayout(self.reference_audios_rows_host); self.reference_audios_rows_layout.setContentsMargins(0, 0, 0, 0); self.reference_audios_rows_layout.setSpacing(px(6)); layout.addWidget(self.reference_audios_rows_host)
        self.reference_audios_hint = QLabel('', panel); self.reference_audios_hint.setObjectName('videoReferenceUploadUnavailable'); self.reference_audios_hint.setWordWrap(True); self.reference_audios_hint.setVisible(False); layout.addWidget(self.reference_audios_hint)
        self.reference_hint = QLabel(tr('参考素材按图片、视频、音频顺序提交，可在画面描述中引用。视频单个最多200MB，超过48MB会自动压缩后上传。'), panel); self.reference_hint.setWordWrap(True); self.reference_hint.setObjectName('videoReferenceHint'); layout.addWidget(self.reference_hint)
        self.upload_status = QLabel('', panel); self.upload_status.setWordWrap(True); layout.addWidget(self.upload_status)
        self.retry_upload_button = PushButton(tr('重试上传'), panel); self.retry_upload_button.hide(); self.retry_upload_button.clicked.connect(self._retry_media_upload); layout.addWidget(self.retry_upload_button)
        self.discard_upload_button = PushButton(tr('移除失败素材'), panel)
        self.discard_upload_button.hide()
        self.discard_upload_button.clicked.connect(self._discard_failed_upload)
        layout.addWidget(self.discard_upload_button)
        self._rebuild_reference_images()
        return panel

    def _build_parameters_panel(self, parent):
        panel = QFrame(parent); panel.setObjectName('videoGenerationParameters'); layout = QVBoxLayout(panel); layout.setContentsMargins(px(12), px(10), px(12), px(10)); layout.setSpacing(px(8))
        title_row = QHBoxLayout(); self.parameters_title = StrongBodyLabel(tr('生成参数'), panel); self.parameters_title.setObjectName('sectionTitle'); title_row.addWidget(self.parameters_title); title_row.addStretch(1); self.parameters_toggle = QToolButton(panel); self.parameters_toggle.setObjectName('videoParametersToggle'); self.parameters_toggle.setText('-'); self.parameters_toggle.setToolTip(tr('收起')); self.parameters_toggle.setCheckable(True); self.parameters_toggle.setChecked(True); self.parameters_toggle.setFixedSize(px(28), px(28)); self.parameters_toggle.setCursor(Qt.PointingHandCursor); self.parameters_toggle.clicked.connect(self._toggle_parameters); title_row.addWidget(self.parameters_toggle); layout.addLayout(title_row)
        self.parameters_content = QWidget(panel); content = QVBoxLayout(self.parameters_content); content.setContentsMargins(0, 0, 0, 0); content.setSpacing(px(8))
        # V4：「渲染时长 [5] 秒（…）」必须同排。SpinBox 定宽，单位标签不换行，
        # 三者 + 尾部弹簧组成一行，禁止单位被宽度换行挤到下一行。
        duration_row = QHBoxLayout(); duration_row.setSpacing(px(8)); self.duration_label = QLabel(tr('渲染时长'), self.parameters_content); self.duration_label.setObjectName('sectionTitle'); duration_row.addWidget(self.duration_label); self.duration_spin = QSpinBox(self.parameters_content); self.duration_spin.setObjectName('videoDurationSpin'); self.duration_spin.setRange(4, 15); self.duration_spin.setValue(5); self.duration_spin.setFixedWidth(px(56)); self.duration_spin.valueChanged.connect(self._duration_changed); duration_row.addWidget(self.duration_spin)
        self.duration_range_label = QLabel('', self.parameters_content)
        self.duration_range_label.setWordWrap(False)
        duration_row.addWidget(self.duration_range_label)
        duration_row.addStretch(1)
        content.addLayout(duration_row)
        # 快捷按钮只由 _rebuild_duration_buttons 创建。初始化时不要先放一套
        # 默认按钮，否则模型首次刷新时 deleteLater 可能在 Windows 上留下残影。
        duration_shortcuts = self.duration_shortcuts = QGridLayout()
        duration_shortcuts.setHorizontalSpacing(px(8))
        duration_shortcuts.setVerticalSpacing(px(8))
        self.duration_buttons = []
        content.addLayout(duration_shortcuts)
        self.model_parameters_title = StrongBodyLabel(tr('模型专属参数'), self.parameters_content); self.model_parameters_title.setObjectName('videoModelParametersTitle'); content.addWidget(self.model_parameters_title)
        row = QGridLayout(); row.setHorizontalSpacing(px(8)); self.ratio_label = QLabel(tr('画面'), self.parameters_content); self.ratio_label.setObjectName('sectionTitle'); self.ratio_combo = ComboBox(self.parameters_content); self.ratio_combo.setObjectName('videoRatioCombo'); self.aspect_ratio_combo = self.ratio_combo; self.ratio_combo.addItems(['9:16', '16:9', '1:1']); self.ratio_combo.currentTextChanged.connect(self._ratio_changed); self.output_size_label = QLabel(tr('输出尺寸'), self.parameters_content); self.output_size_combo = ComboBox(self.parameters_content); self.output_size_combo.setObjectName('videoOutputSizeCombo'); row.addWidget(self.ratio_label, 0, 0); row.addWidget(self.output_size_label, 0, 1); row.addWidget(self.ratio_combo, 1, 0); row.addWidget(self.output_size_combo, 1, 1); row.setColumnStretch(0, 1); row.setColumnStretch(1, 1); content.addLayout(row)
        self.parameters_hint = QLabel(tr('模型参数会根据画幅与线路能力自动调整。'), self.parameters_content); self.parameters_hint.setWordWrap(True); self.parameters_hint.setObjectName('videoParametersHint'); content.addWidget(self.parameters_hint)
        count_row = QHBoxLayout(); self.count_label = QLabel(tr('生成次数'), self.parameters_content); count_row.addWidget(self.count_label); count_row.addStretch(1); self.count_spin = _CountStepper(self.parameters_content); self.count_spin.valueChanged.connect(self._count_changed); count_row.addWidget(self.count_spin); content.addLayout(count_row); layout.addWidget(self.parameters_content); return panel

    def _build_preview_card(self):
        card = _VideoCard('videoPreviewCard', self.right_column)
        layout = QVBoxLayout(card); layout.setContentsMargins(px(16), px(16), px(16), px(16)); layout.setSpacing(px(10))
        head = QHBoxLayout(); title_box = QVBoxLayout(); title_row = QHBoxLayout(); title_row.setSpacing(px(8)); self.preview_icon = VectorGlyph(FIF.VIDEO, size=18, color_role='text2', parent=card); self.preview_icon.setObjectName('videoPreviewTitleIcon'); self.preview_title = StrongBodyLabel(tr('作品预览'), card); self.preview_title.setObjectName('sectionTitle'); title_row.addWidget(self.preview_icon); title_row.addWidget(self.preview_title); title_row.addStretch(1); self.preview_caption = QLabel(tr('播放、查看自动保存的生成结果'), card); title_box.addLayout(title_row); title_box.addWidget(self.preview_caption); head.addLayout(title_box, 1); self.status_badge = QLabel(self._status_badge_text(''), card); self.status_badge.setObjectName('videoStatusBadge'); self.status_badge.setAlignment(Qt.AlignCenter); head.addWidget(self.status_badge); layout.addLayout(head)
        self.preview_area = QFrame(card); self.preview_area.setObjectName('videoPreviewArea'); self.preview_area.setMinimumSize(0, 0); self.preview_area.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed); self.preview_area.setStyleSheet('QFrame#videoPreviewArea { background: %s; border-radius: %dpx; } QFrame#videoPreviewArea QLabel { color: %s; } QFrame#videoPreviewArea QStackedWidget { background: transparent; }' % (_color('video_creation_preview_bg'), px(8), _color('video_creation_preview_text'))); preview_layout = QVBoxLayout(self.preview_area); preview_layout.setContentsMargins(px(16), px(16), px(16), px(16)); self.preview_stack = QStackedWidget(self.preview_area)
        empty_icon = IconWidget(FIF.VIDEO)
        empty_icon.setFixedSize(px(38), px(38))
        self.preview_empty_play = QToolButton()
        self.preview_empty_play.setObjectName('videoEmptyPlayButton')
        self.preview_empty_play.setIcon(FIF.PLAY.icon())
        self.preview_empty_play.setIconSize(QSize(px(18), px(18)))
        self.preview_empty_play.setText(tr('开始生成'))
        self.preview_empty_play.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.preview_empty_play.setToolTip(tr('开始生成'))
        self.preview_empty_play.setMinimumHeight(px(44))
        self.preview_empty_play.setMinimumWidth(px(148))
        self.preview_empty_play.setCursor(Qt.PointingHandCursor)
        self.preview_empty_play.clicked.connect(self.submit_generation)
        # R2-3：页面本身就是公共 EmptyStateWidget，子控件坐标系保持与旧页面一致。
        self.preview_empty_page = EmptyStateWidget(
            icon=empty_icon,
            title=tr('下一帧，由你创作'),
            caption=tr('选择模型，写下画面描述\n生成的视频将在这里呈现'),
            action=self.preview_empty_play, icon_size=38)
        self.preview_empty_page.setObjectName('videoPreviewEmptyPage')
        empty_icon.setObjectName('videoEmptyIcon')
        self.preview_empty_title = self.preview_empty_page.title_label
        self.preview_empty_title.setObjectName('videoEmptyTitle')
        self.preview_empty = self.preview_empty_page.caption_label
        self.preview_empty_play = self.preview_empty_page.action_button
        empty_layout = self.preview_empty_page._layout
        empty_layout.setContentsMargins(0, 0, 0, 0)
        empty_layout.setSpacing(px(10))
        # 公共默认顺序 icon/title/caption/action；此处沿用旧顺序
        # icon/title/action/caption，保住 play 与文案的视觉中心。
        empty_layout.removeWidget(self.preview_empty_play)
        empty_layout.insertWidget(3, self.preview_empty_play, 0, Qt.AlignHCenter)
        empty_layout.insertSpacing(5, px(81))
        self.preview_empty_page.setStyleSheet(
            'QToolButton#videoEmptyPlayButton { background:%s; color:%s; border:0; border-radius:%dpx; '
            'font-size:%dpx; font-weight:600; padding:0 %dpx; } '
            'QToolButton#videoEmptyPlayButton:hover { background:%s; } '
            'QToolButton#videoEmptyPlayButton:disabled { background:%s; color:%s; }'
            % (_color('video_creation_primary'), _color('video_creation_preview_text'), px(22), px(15), px(20),
               _color('video_creation_primary_soft'), _color('video_creation_input'), _color('video_creation_muted'))
        )
        self.preview_stack.addWidget(self.preview_empty_page)
        self.preview_loading = QLabel(tr('生成中…'), self.preview_stack); self.preview_loading.setAlignment(Qt.AlignCenter); self.preview_stack.addWidget(self.preview_loading)
        self.preview_media_page = QWidget(self.preview_stack); media_layout = QVBoxLayout(self.preview_media_page); media_layout.setContentsMargins(0, 0, 0, 0)
        self.media_player = None
        try:
            if QMediaPlayer is not None and QAbstractVideoSurface is not None:
                self.media_player = QMediaPlayer(self.preview_media_page)
            self.media_available = bool(self.media_player is not None and self.media_player.isAvailable())
        except Exception:
            self.media_available = False
        if self.media_available:
            self.video_widget = _VideoPreviewWidget(self.preview_media_page)
            self.video_widget.setObjectName('videoPreviewWidget')
            self.video_widget.setAspectRatioMode(Qt.KeepAspectRatio)
            self.media_player.setVideoOutput(self.video_widget.surface)
            media_layout.addWidget(self.video_widget, 1)
            self.media_controls = QWidget(self.preview_media_page); controls = QHBoxLayout(self.media_controls); controls.setContentsMargins(0, 0, 0, 0); controls.setSpacing(px(6))
            self.media_play_button = QToolButton(self.media_controls); self.media_play_button.setObjectName('videoPlayPauseButton'); self.media_play_button.setIcon(FIF.PLAY.icon()); self.media_play_button.setIconSize(QSize(px(18), px(18))); self.media_play_button.setFixedSize(px(32), px(32)); self.media_play_button.setCursor(Qt.PointingHandCursor); self.media_play_button.setToolTip(tr('播放')); self.media_play_button.clicked.connect(self._toggle_media_playback); controls.addWidget(self.media_play_button)
            self.media_time_label = QLabel('00:00 / 00:00', self.media_controls); self.media_time_label.setObjectName('videoMediaTime'); controls.addWidget(self.media_time_label); controls.addStretch(1)
            self.media_mute_button = QToolButton(self.media_controls); self.media_mute_button.setObjectName('videoMuteButton'); self.media_mute_button.setIcon(FIF.VOLUME.icon()); self.media_mute_button.setIconSize(QSize(px(18), px(18))); self.media_mute_button.setFixedSize(px(32), px(32)); self.media_mute_button.setCursor(Qt.PointingHandCursor); self.media_mute_button.setToolTip(tr('静音')); self.media_mute_button.clicked.connect(self._toggle_media_mute); controls.addWidget(self.media_mute_button)
            self.media_fullscreen_button = QToolButton(self.media_controls); self.media_fullscreen_button.setObjectName('videoFullscreenButton'); self.media_fullscreen_button.setIcon(FIF.FULL_SCREEN.icon()); self.media_fullscreen_button.setIconSize(QSize(px(18), px(18))); self.media_fullscreen_button.setFixedSize(px(32), px(32)); self.media_fullscreen_button.setCursor(Qt.PointingHandCursor); self.media_fullscreen_button.setToolTip(tr('全屏')); self.media_fullscreen_button.clicked.connect(self._toggle_media_fullscreen); controls.addWidget(self.media_fullscreen_button)
            self.media_player.positionChanged.connect(self._media_position_changed); self.media_player.durationChanged.connect(self._media_duration_changed); self.media_player.stateChanged.connect(self._media_state_changed)
            try: self.media_player.error.connect(self._on_media_error)
            except (AttributeError, TypeError): pass
        else:
            if self.media_player is not None:
                self.media_player.deleteLater()
            self.video_widget = None; self.media_player = None; self.media_controls = None; self.media_play_button = self.media_time_label = self.media_mute_button = self.media_fullscreen_button = None; self.media_available = False
        self.preview_done = QLabel('', self.preview_media_page); self.preview_done.setAlignment(Qt.AlignCenter); self.preview_done.setWordWrap(True); self.preview_done.setVisible(not self.media_available); media_layout.addWidget(self.preview_done, 1); self.open_video_button = PushButton(FIF.FOLDER, tr('打开文件'), self.preview_media_page); self.open_video_button.clicked.connect(self._open_current_file);  self.preview_stack.addWidget(self.preview_media_page)
        failed_page = QWidget(self.preview_stack); failed_layout = QVBoxLayout(failed_page); self.preview_failed = QLabel('', failed_page); self.preview_failed.setAlignment(Qt.AlignCenter); self.preview_failed.setWordWrap(True); failed_layout.addWidget(self.preview_failed); self.retry_button = PushButton(FIF.SYNC, tr('重新生成'), failed_page); self.retry_button.clicked.connect(self._retry_current); failed_layout.addWidget(self.retry_button, 0, Qt.AlignCenter); self.preview_stack.addWidget(failed_page); preview_layout.addWidget(self.preview_stack); layout.addWidget(self.preview_area, 0, Qt.AlignHCenter)
        if self.media_controls is not None:
            layout.addWidget(self.media_controls)
            self.media_controls.hide()
        layout.addWidget(self.open_video_button, 0, Qt.AlignHCenter)
        self.open_video_button.hide()
        url_row = QHBoxLayout(); self.url_edit = LineEdit(card); self.url_edit.setObjectName('videoUrlEdit'); self.url_edit.setReadOnly(True); self.url_edit.setPlaceholderText(tr('生成完成后显示视频路径或 URL')); url_row.addWidget(self.url_edit, 1); self.copy_url_button = PushButton(FIF.COPY, tr('复制链接'), card); self.copy_url_button.clicked.connect(self._copy_url); url_row.addWidget(self.copy_url_button); layout.addLayout(url_row)
        self.history_detail_hint = QLabel('', card); self.history_detail_hint.setObjectName('videoHistoryDetailHint'); layout.addWidget(self.history_detail_hint)
        self.info_bar = QLabel(tr('视频生成后会自动保存到本地，可在任务历史中查看。'), card); self.info_bar.setWordWrap(True); self.info_bar.setObjectName('videoInfoBar'); layout.addWidget(self.info_bar)
        progress_row = QHBoxLayout(); self.progress_label = QLabel('', card); self.progress_model_label = QLabel('', card); self.progress_model_label.setObjectName('videoProgressModel'); self.progress_model_label.setStyleSheet('QLabel#videoProgressModel { color:%s; background:%s; border:1px solid %s; border-radius:%dpx; padding:0 %dpx; }' % (_color('video_creation_muted'), _color('video_creation_input'), _color('video_creation_border'), px(9), px(6))); self.progress_model_label.setVisible(False); self.copy_task_id_button = QToolButton(card); self.copy_task_id_button.setObjectName('videoCopyTaskIdButton'); self.copy_task_id_button.setText('复制'); self.copy_task_id_button.setToolTip(tr('复制')); self.copy_task_id_button.setMinimumSize(px(44), px(28)); self.copy_task_id_button.setCursor(Qt.PointingHandCursor); self.copy_task_id_button.setVisible(False); self.copy_task_id_button.clicked.connect(self._copy_task_id); self.progress_bar = QProgressBar(card); self.progress_bar.setRange(0, 100); self.progress_bar.setValue(0); self.progress_bar.setTextVisible(False); progress_row.addWidget(self.progress_label); progress_row.addWidget(self.progress_model_label); progress_row.addWidget(self.copy_task_id_button); progress_row.addWidget(self.progress_bar, 1); layout.addLayout(progress_row); return card

    def _build_history_card(self):
        card = _VideoCard('videoHistoryCard', self.right_column); layout = QVBoxLayout(card); layout.setContentsMargins(px(16), px(16), px(16), px(16)); layout.setSpacing(px(8)); head = QHBoxLayout(); self.history_title = StrongBodyLabel(tr('历史视频 (0)'), card); head.addWidget(self.history_title); head.addStretch(1); self.clear_history_button = PushButton(tr('清空'), card); self.clear_history_button.clicked.connect(self.clear_history); self.history_toggle = QToolButton(card); self.history_toggle.setObjectName('videoHistoryToggle'); self.history_toggle.setText('-'); self.history_toggle.setCheckable(True); self.history_toggle.setChecked(True); self.history_toggle.setFixedSize(px(28), px(28)); self.history_toggle.setCursor(Qt.PointingHandCursor); self.history_toggle.setToolTip(tr('收起')); self.history_toggle.clicked.connect(lambda checked: self.history_list.setVisible(checked)); head.addWidget(self.clear_history_button); head.addWidget(self.history_toggle); layout.addLayout(head); self.history_caption = QLabel(tr('保留最近 20 条，记录只存于当前浏览器。'), card); layout.addWidget(self.history_caption); self.history_search = LineEdit(card); self.history_search.setPlaceholderText(tr('搜索 Prompt、任务 ID 或模型')); self.history_search.textChanged.connect(self._history_search_changed); layout.addWidget(self.history_search); toolbar = QHBoxLayout(); toolbar.addStretch(1); self.history_result_count = QLabel(tr('0 条结果'), card); toolbar.addWidget(self.history_result_count); layout.addLayout(toolbar); self.history_list = QWidget(card); self.history_layout = QVBoxLayout(self.history_list); self.history_layout.setContentsMargins(0, 0, 0, 0); self.history_layout.setSpacing(px(6)); layout.addWidget(self.history_list, 1); page_row = QHBoxLayout(); self.history_page_label = QLabel('', card); self.history_page_label.setAlignment(Qt.AlignCenter); self.history_prev_button = QToolButton(card); self.history_prev_button.setObjectName('videoHistoryPrevButton'); self.history_prev_button.setText('‹'); self.history_prev_button.setToolTip(tr('上一页')); self.history_prev_button.setFixedSize(px(28), px(28)); self.history_prev_button.setCursor(Qt.PointingHandCursor); self.history_prev_button.clicked.connect(lambda: self._change_history_page(-1)); self.history_next_button = QToolButton(card); self.history_next_button.setObjectName('videoHistoryNextButton'); self.history_next_button.setText('>'); self.history_next_button.setToolTip(tr('下一页')); self.history_next_button.setFixedSize(px(28), px(28)); self.history_next_button.setCursor(Qt.PointingHandCursor); self.history_next_button.clicked.connect(lambda: self._change_history_page(1)); page_row.addWidget(self.history_prev_button); page_row.addWidget(self.history_page_label, 1); page_row.addWidget(self.history_next_button); layout.addLayout(page_row); return card

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_call.schedule()
        self._preview_layout_call.schedule()
    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize and watched in (
                getattr(self, 'body_content', None), self.body_scroll.viewport()):
            self._layout_call.schedule()
            self._preview_layout_call.schedule()
        return super().eventFilter(watched, event)

    def _fit_columns(self):
        if not hasattr(self, 'body_layout') or getattr(self, '_fitting_columns', False):
            return
        if QApplication.instance().property('interactiveWindowResize'):
            return
        width = self.body_scroll.viewport().width()
        layout_width = logical_width(width)
        # 两栏/堆叠切换点仍按视口 1280（既有布局矩阵冻结了这个口径）；
        # ≥1360 是宽档（左 560），1280–1359 是中档（左 320、右 ≥560）。
        wide = layout_width >= BREAK_CONTENT_STACK
        # 单列表单收进 CONTENT_FORM_MAX(840) 居中；双栏沿用 1120 内容栅格。
        apply_form_content_grid(self.body_scroll, self.body_content, layout_width,
                                two_column=wide)
        compact = layout_width < 900
        tier = content_mode(layout_width)
        mode = ('wide' if wide else 'compact' if compact else 'stacked')
        header_stacked = layout_width < 600
        if (self._layout_mode == mode and getattr(self, '_column_tier', None) == tier
                and getattr(self, '_header_stacked', None) == header_stacked):
            return
        self._layout_mode = mode
        self._column_tier = tier
        self._header_stacked = header_stacked
        self._fitting_columns = True
        try:
            root = self.body_content.layout()
            margin = px(16) if compact else px(GUTTER)
            root.setContentsMargins(margin, px(12) if compact else px(16),
                                    margin, px(16) if compact else px(20))
            root.setSpacing(px(12) if compact else px(16))
            for card in self.findChildren(_VideoCard):
                padding = px(12) if compact else px(16)
                card.layout().setContentsMargins(padding, padding, padding, padding)
            self.body_layout.setSpacing(px(24) if tier == 'wide' else px(16))
            # 同 image_generation_page：方向不变时不重设，避免一次稳定 resize
            # 因折叠/自动缩放先后各重排一次而被计成两次。
            body_direction = QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom
            if self.body_layout.direction() != body_direction:
                self.body_layout.setDirection(body_direction)
            header_direction = (QBoxLayout.TopToBottom if layout_width < 600
                                else QBoxLayout.LeftToRight)
            if self.header_layout.direction() != header_direction:
                self.header_layout.setDirection(header_direction)
            # F9：宽档（≥1360）表单列 560 + 预览自适应；中档沿用 320。
            left_width = px(560 if tier == 'wide' else 320) if wide else 0
            self.left_column.setMinimumWidth(left_width)
            self.left_column.setMaximumWidth(left_width if wide else 16777215)
            self.left_column.setSizePolicy(QSizePolicy.Fixed if wide else QSizePolicy.Expanding, QSizePolicy.Preferred)
            self.right_column.setMinimumWidth(0)
            self.right_column.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            self.body_layout.setStretch(0, 0)
            self.body_layout.setStretch(1, 1 if wide else 0)
            self.body_layout.invalidate()
            self.updateGeometry()
            self._preview_layout_call.schedule()
        finally:
            self._fitting_columns = False

    def _update_preview_geometry(self):
        if not hasattr(self, 'preview_area') or not self.preview_area.parentWidget():
            return
        if QApplication.instance().property('interactiveWindowResize'):
            return
        stacked = self.body_layout.direction() == QBoxLayout.TopToBottom
        ratio_text = self.ratio_combo.currentText() or '9:16'
        # 空态一律锁横向 16:9：宽档同样会被 9:16 默认比例挤成 367×652 的竖条；
        # 用户显式选过画幅、或打开的是历史媒体，则继续尊重既有比例。
        if not self._ratio_explicit and self.preview_stack.currentIndex() == 0:
            ratio_text = '16:9'
        record = getattr(self, '_current_record', {}) or {}
        if self.preview_stack.currentIndex() == 2:
            ratio_text = record.get('ratio') or ratio_text
        try:
            w, h = map(int, ratio_text.split(':'))
            ratio = w / h
        except (ValueError, ZeroDivisionError):
            ratio = 9 / 16
        if self.preview_stack.currentIndex() == 2 and self.video_widget is not None and not self.video_widget._image.isNull():
            ratio = self.video_widget._image.width() / self.video_widget._image.height()
        card = self.preview_area.parentWidget()
        margins = self.body_content.layout().contentsMargins()
        # 内容宿主已被内容栅格收窄，按它算预算；旧口径用视口会在 1920 下
        # 把预览算得比右栏还宽，窄屏又把预览压成 248px 的细条。
        column_width = self.body_content.width() - margins.left() - margins.right()
        if not stacked:
            column_width -= self.left_column.width() + self.body_layout.spacing()
        card_margins = card.layout().contentsMargins()
        available_width = max(1, min(card.contentsRect().width(), column_width)
                              - card_margins.left() - card_margins.right())
        if stacked:
            available_width = min(available_width, px(720))
        # Base the budget on the viewport, not the card's previous height:
        # the card includes this fixed-size preview and would feed back into
        # its own next measurement. Extra form content remains scrollable.
        available_height = min(px(720), max(px(440), self.body_scroll.viewport().height() - px(240)))
        # 空态在宽档和 stacked 下都锁 16:9 —— 先用可用高反推宽度，再由最终宽度推导高度。
        # 旧写法只在 stacked 生效，1920 宽档走 else 分支变成 367×652 竖条；
        # 旧写法直接夹高度、再单独夹宽度，窄屏会出现 720×495 这类破比例尺寸。
        locked_16_9 = (not self._ratio_explicit
                       and self.preview_stack.currentIndex() == 0)
        if locked_16_9:
            width = max(1, min(available_width, int(available_height * 16 / 9)))
            height = max(1, round(width * 9 / 16))
        else:
            height = min(available_height, int(available_width / ratio))
            width = max(1, round(height * ratio))
        size = QSize(width, height)
        if stacked:
            # 高缩放下卡片可能还留着上一次的几何缓存；再按当前视口夹一次，
            # 避免固定尺寸预览把滚动区撑出横向滚动条。
            viewport_cap = max(1, self.body_scroll.viewport().width()
                               - px(2 * GUTTER) - px(32))
            if size.width() > viewport_cap:
                cap_width = viewport_cap
                size = QSize(cap_width, max(1, round(cap_width * 9 / 16)
                                            if locked_16_9 else round(cap_width / ratio)))
        self._preview_available_height = size.height()
        # F9：宽档表单列加宽后右栏预览变矮，空态四件套需要更紧的行距才能
        # 保持视觉中心；高预览沿用原间距，不让原有居中契约因窄预览失效。
        empty_layout = self.preview_empty_page._layout
        gap = px(6 if size.height() < px(300) else 10)
        if empty_layout.spacing() != gap:
            empty_layout.setSpacing(gap)
        if self.preview_area.size() != size:
            self.preview_area.setFixedSize(size)

    def _api_status_text(self):
        try: configured = bool(resolve_line(getattr(self.config_manager, 'config', {}), 'video').get('api_key'))
        except Exception: configured = False
        return tr('已配置') if configured else tr('未配置')

    def _style_api_status(self):
        configured = self.api_status.text() == tr('已配置')
        color = _color('video_creation_success') if configured else _color('video_creation_error')
        self.api_status.setStyleSheet('QLabel#videoApiStatus { color:%s; font-weight:600; }' % color)

    def _copy_task_id(self):
        task_id = str(getattr(self, '_current_task_id', '') or '')
        app = QApplication.instance()
        if app is not None and task_id:
            app.clipboard().setText(task_id)

    def _toggle_settings(self, checked): self.settings_body.setVisible(bool(checked)); self.settings_toggle.setText('-' if checked else '+'); self.settings_toggle.setToolTip(tr('收起') if checked else tr('展开')); self.settings_toggle.setToolTip(tr('收起') if checked else tr('展开'))
    def _toggle_parameters(self, checked):
        self.parameters_content.setVisible(bool(checked)); self.parameters_toggle.setText('-' if checked else '+'); self.parameters_toggle.setToolTip(tr('收起') if checked else tr('展开'))
    def _set_mode(self, mode):
        self.mode = 'reference' if mode == 'reference' else 'text'; self.text_mode_button.setChecked(self.mode == 'text'); self.reference_mode_button.setChecked(self.mode == 'reference'); self.reference_panel.setVisible(self.mode == 'reference'); self._update_form_state()
    def _choose_reference_images(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr('选择参考图片'), '', tr('图片 (*.png *.jpg *.jpeg *.webp)'))
        self._accept_reference_images(paths)

    def _accept_reference_images(self, paths):
        allowed = {'.jpg', '.jpeg', '.png', '.webp'}
        incoming = []
        for path in paths or []:
            value = str(path or '')
            if value and Path(value).suffix.lower() in allowed and value not in self.reference_images:
                incoming.append(value)
        limit = (self._capabilities or {}).get('max_images', 9)
        if len(self.reference_images) + len(incoming) > limit:
            self._warning(tr('参考素材超出模型上限，已保留前 {n} 个').format(n=limit))
        self.reference_images = (list(self.reference_images) + incoming)[:limit]
        self._sync_reference_labels()

    def _clear_reference_image_tiles(self):
        while self.reference_images_grid.count():
            item = self.reference_images_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _rebuild_reference_images(self):
        self._clear_reference_image_tiles()
        has_images = bool(self.reference_images)
        self.reference_image_drop_zone.setVisible(not has_images)
        self.reference_images_grid_host.setVisible(has_images)
        if not has_images:
            return
        for index, path in enumerate(self.reference_images):
            tile = QFrame(self.reference_images_grid_host)
            tile.setObjectName('videoReferenceImageTile')
            tile.setFixedSize(px(96), px(96))
            tile.setStyleSheet(
                'QFrame#videoReferenceImageTile { background:%s; border:1px solid %s; border-radius:%dpx; }'
                % (_color('video_creation_surface'), _color('video_creation_border'), px(8))
            )
            tile_layout = QGridLayout(tile)
            tile_layout.setContentsMargins(0, 0, 0, 0)
            tile_layout.setSpacing(0)
            image = QToolButton(tile)
            image.setObjectName('videoReferenceImagePreview')
            image.clicked.connect(lambda _checked=False, item_index=index: self._preview_reference_image(item_index))
            image.setFixedSize(px(94), px(94))
            image.setStyleSheet('border-radius:%dpx;' % px(8))
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                image.setIcon(QIcon(pixmap))
                image.setIconSize(QSize(px(90), px(90)))
            else:
                image.setText(tr('图片'))
                image.setStyleSheet('color:%s; border-radius:%dpx;' % (_color('video_creation_muted'), px(8)))
            tile_layout.addWidget(image, 0, 0, 1, 2)
            remove = QToolButton(tile)
            remove.setText('×')
            remove.setToolTip(tr('删除参考图片'))
            remove.setObjectName('videoReferenceImageRemove')
            remove.setFixedSize(px(22), px(22))
            remove.clicked.connect(lambda _checked=False, item_index=index: self._remove_reference_image(item_index))
            tile_layout.addWidget(remove, 0, 1, Qt.AlignTop | Qt.AlignRight)
            insert = QToolButton(tile)
            insert.setText('+')
            insert.setToolTip(tr('插入参考图'))
            insert.setObjectName('videoReferenceImageInsert')
            insert.setFixedSize(px(22), px(22))
            insert.clicked.connect(lambda _checked=False, item_index=index: self._insert_reference_image(item_index))
            tile_layout.addWidget(insert, 0, 0, Qt.AlignBottom | Qt.AlignLeft)
            self.reference_images_grid.addWidget(tile, index // 3, index % 3)
            tile.show()
        if len(self.reference_images) < (self._capabilities or {}).get('max_images', 9):
            self.reference_image_add_zone = _ReferenceImageDropZone(self.reference_images_grid_host)
            self.reference_image_add_zone.setObjectName('videoReferenceImageAddTile')
            self.reference_image_add_zone.setFixedSize(px(96), px(96))
            self.reference_image_add_zone.label.setText(tr('继续添加参考图片（{n}/{limit}）').format(n=len(self.reference_images), limit=(self._capabilities or {}).get('max_images', 9)))
            self.reference_image_add_zone.files_dropped.connect(self._accept_reference_images)
            self.reference_image_add_zone.clicked.connect(self._choose_reference_images)
            self.reference_image_add_zone.setStyleSheet(
                'QFrame#videoReferenceImageAddTile { background:%s; border:1px dashed %s; border-radius:%dpx; } '
                'QLabel { color:%s; }'
                % (_color('video_creation_input'), _color('video_creation_border'), px(8), _color('video_creation_muted'))
            )
            add_index = len(self.reference_images)
            self.reference_images_grid.addWidget(self.reference_image_add_zone, add_index // 3, add_index % 3)
            self.reference_image_add_zone.show()

    def _remove_reference_image(self, index):
        if 0 <= int(index) < len(self.reference_images):
            self.reference_images.pop(int(index))
            self._sync_reference_labels()

    def _preview_reference_image(self, index):
        self._lightbox = ImageLightbox.show_images(self, self.reference_images, index)

    def _insert_reference_image(self, index):
        if not 0 <= int(index) < len(self.reference_images):
            return
        current = self.prompt_edit.toPlainText().rstrip()
        token = '@参考图'
        self.prompt_edit.setPlainText((current + (' ' if current else '') + token).strip())
    def _choose_media(self, kind):
        if kind == 'videos':
            paths, _ = QFileDialog.getOpenFileNames(self, tr('选择参考视频'), '', tr('视频 (*.mp4 *.webm *.mov)'))
        else:
            paths, _ = QFileDialog.getOpenFileNames(self, tr('选择参考音频'), '', tr('音频 (*.mp3 *.wav *.m4a *.aac *.ogg)'))
        self._accept_media_files(paths, kind)

    def _accept_media_files(self, paths, kind):
        if kind not in ('videos', 'audios') or self._upload_worker is not None or self._compress_worker is not None or not paths:
            return False
        limit = (self._capabilities or {})['max_' + kind]
        refs = getattr(self, 'reference_' + kind)
        if len(paths) + len(refs) > limit:
            self._warning(tr('参考素材超出模型上限，最多 {n} 个').format(n=limit))
            return False
        try:
            paths = [validate_media_file(path, kind) for path in paths]
        except ValueError as error:
            self._warning(tr(str(error)))
            return False
        except OSError:
            self._warning(tr('无法读取参考素材，请检查文件权限'))
            return False
        if kind == 'videos':
            large_paths = [path for path in paths
                           if Path(path).stat().st_size > MAX_REFERENCE_BYTES]
            if large_paths:
                if ffmpeg_binary() is None:
                    self._warning(tr('本机无法压缩，请换 48MB 以下视频或安装 ffmpeg'))
                    return False
                self._compression_pending_paths = list(paths)
                self._compression_kind = kind
                for path in large_paths:
                    original_mb = Path(path).stat().st_size / 1024**2
                    self._transcode_status_by_original[str(path)] = tr(
                        '{size}MB 超过48MB，正在压缩…').format(size=f'{original_mb:.1f}')
                self._retry_upload = None
                self.retry_upload_button.hide(); self.discard_upload_button.hide()
                self.upload_status.setText(
                    tr('参考视频超过48MB，正在压缩后上传（{n}个）').format(n=len(large_paths)))
                self._sync_reference_labels(rebuild=False)
                worker = _VideoCompressWorker(large_paths, self)
                self._compress_worker = worker; self._workers.append(worker)
                worker.compressed.connect(self._compression_done)
                worker.progress.connect(lambda n, total: self.upload_status.setText(
                    tr('参考视频正在压缩（{n}/{total}）').format(n=n, total=total)))
                worker.failed.connect(self._compression_failed)
                worker.finished.connect(lambda w=worker: self._compression_finished(w))
                self._update_form_state(); worker.start()
                return True
        return self._start_media_upload(paths, kind)

    def _start_media_upload(self, paths, kind):
        owned = [path for path in paths if str(path) in self._compressed_temp_paths]
        worker = _MediaUploadWorker(self.config_manager, paths, kind, self,
                                    transcoded_paths=owned)
        self._upload_worker = worker; self._workers.append(worker)
        self._retry_upload = None; self.retry_upload_button.hide(); self.discard_upload_button.hide()
        self.upload_status.setText(tr('正在上传参考素材（{n}/{total}）').format(n=0, total=len(paths)))
        worker.uploaded.connect(self._media_uploaded)
        worker.progress.connect(lambda n, total: self.upload_status.setText(tr('正在上传参考素材（{n}/{total}）').format(n=n, total=total)))
        worker.failed.connect(lambda message: self._media_upload_failed(worker, message))
        worker.finished.connect(lambda: self._media_upload_finished(worker))
        self._update_form_state(); worker.start()
        return True

    def _compression_done(self, results):
        replacements = {str(original): str(output)
                        for original, output, _original_size, _compressed_size in results}
        self._compressed_temp_paths.update(replacements.values())
        upload_paths = [replacements.get(str(path), str(path))
                        for path in self._compression_pending_paths]
        self._media_upload_display_paths.update(
            {str(output): str(original) for original, output in replacements.items()})
        for original, _output, _original_size, compressed_size in results:
            self._transcode_status_by_original[str(original)] = tr(
                '已压缩至 {size}MB（仅上传用）').format(size=f'{compressed_size / 1024**2:.1f}')
        self._sync_reference_labels(rebuild=False)
        sizes = [compressed_size for _original, _output, _original_size, compressed_size in results]
        size_text = f'{sum(sizes) / 1024**2:.1f}MB' if sizes else '较小文件'
        self.upload_status.setText(tr('已压缩至 {size}（仅上传用），正在上传').format(size=size_text))
        kind = self._compression_kind
        self._compression_pending_paths = []
        self._compression_kind = ''
        self._start_media_upload(upload_paths, kind)

    def _compression_failed(self, message):
        for path in self._compression_pending_paths:
            self._transcode_status_by_original.pop(str(path), None)
        self._compression_pending_paths = []
        self._compression_kind = ''
        self._sync_reference_labels(rebuild=False)
        self.upload_status.setText(message)
        self._warning(message)

    def _compression_finished(self, worker):
        if self._compress_worker is worker:
            self._compress_worker = None
        if worker.cancelled:
            for path in self._compression_pending_paths:
                self._transcode_status_by_original.pop(str(path), None)
            self._compression_pending_paths = []
            self._compression_kind = ''
            self._sync_reference_labels(rebuild=False)
        self._worker_finished(worker)
        self._update_form_state()

    def _media_uploaded(self, kind, path, url):
        refs = getattr(self, 'reference_' + kind)
        if len(refs) >= self._capabilities['max_' + kind]:
            if str(path) in self._compressed_temp_paths:
                cleanup_transcoded_video(path)
                self._compressed_temp_paths.discard(str(path))
            return
        display_path = self._media_upload_display_paths.pop(str(path), str(path))
        refs.append(url)
        self._media_names[url] = Path(display_path).name
        self._media_local_paths[url] = str(display_path)
        self._compressed_temp_paths.discard(str(path))
        self._sync_reference_labels(rebuild=False)

    def _clear_media_rows(self, kind):
        layout = getattr(self, 'reference_' + kind + '_rows_layout', None)
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.stop()
                widget.hide()
                widget.deleteLater()
        self._media_rows[kind] = []

    def _rebuild_media_rows(self, kind):
        layout = getattr(self, 'reference_' + kind + '_rows_layout', None)
        if layout is None:
            return
        existing = {row.path: row for row in self._media_rows[kind]}
        while layout.count():
            layout.takeAt(0)
        rows = []
        referenced = [self._media_local_paths.get(url)
                      for url in list(getattr(self, 'reference_' + kind, []))]
        pending = (list(self._transcode_status_by_original)
                   if kind == 'videos' else [])
        paths = list(dict.fromkeys(str(path) for path in referenced + pending if path))
        for path in paths:
            if not path or not Path(path).is_file():
                continue
            row = existing.pop(str(path), None)
            is_pending = path in self._transcode_status_by_original and path not in referenced
            if row is None:
                row = _ReferenceMediaRow(path, kind, self._warning, self,
                                         self._transcode_status_by_original.get(path, ''))
                row.remove_requested.connect(lambda _path, media_kind=kind: self._remove_reference_media(media_kind, _path))
            row.set_transcode_status(self._transcode_status_by_original.get(path, ''))
            row.set_pending(is_pending)
            layout.addWidget(row)
            row.show()
            rows.append(row)
        for row in existing.values():
            row.stop()
            row.hide()
            row.deleteLater()
        self._media_rows[kind] = rows

    def _remove_reference_media(self, kind, path):
        path = str(path)
        refs = getattr(self, 'reference_' + kind)
        removed = [url for url in refs if self._media_local_paths.get(url) == path]
        if not removed:
            return False
        for url in removed:
            refs.remove(url)
            self._media_local_paths.pop(url, None)
            self._media_names.pop(url, None)
        self._transcode_status_by_original.pop(path, None)
        self._sync_reference_labels()
        self._update_form_state()
        return True

    def _media_upload_failed(self, worker, message):
        self._retry_upload = (list(worker.remaining), worker.kind)
        self.upload_status.setText(message); self.retry_upload_button.show(); self.discard_upload_button.show()
        self._warning(message)

    def _media_upload_finished(self, worker):
        self._upload_worker = None
        if worker.cancelled:
            self._cleanup_temp_paths(worker.paths)
            self._retry_upload = None
            self.upload_status.setText(tr('参考素材上传已取消'))
        elif self._retry_upload is None:
            self.upload_status.setText(tr('参考素材上传完成'))
        else:
            remaining = set(map(str, worker.remaining))
            for path in tuple(worker.transcoded_paths):
                if path not in remaining:
                    cleanup_transcoded_video(path)
                    worker.transcoded_paths.discard(path)
                    self._compressed_temp_paths.discard(path)
                    self._media_upload_display_paths.pop(path, None)
        self._worker_finished(worker); self._update_form_state()
        if self._catalog_refresh_pending:
            self._catalog_refresh_pending = False
            self.refresh_catalog()

    def _retry_media_upload(self):
        if self._retry_upload:
            self._accept_media_files(*self._retry_upload)

    def _discard_failed_upload(self):
        if self._retry_upload:
            for upload_path in self._retry_upload[0]:
                original = self._media_upload_display_paths.pop(str(upload_path), None)
                if original:
                    self._transcode_status_by_original.pop(original, None)
            self._cleanup_temp_paths(self._retry_upload[0])
        self._retry_upload = None
        self.retry_upload_button.hide()
        self.discard_upload_button.hide()
        self.upload_status.clear()
        self._update_form_state()

    def _cleanup_temp_paths(self, paths):
        for path in tuple(paths or ()):
            if str(path) in self._compressed_temp_paths:
                cleanup_transcoded_video(path)
                self._compressed_temp_paths.discard(str(path))
            self._media_upload_display_paths.pop(str(path), None)
        self._sync_reference_labels(rebuild=False)

    def _sync_reference_labels(self, rebuild=True):
        caps = self._capabilities or dict(max_images=9, max_videos=3, max_audios=3)
        for kind, label, key in (('images', self.reference_images_label, tr('参考图片（{n}/{limit}）')),
                                 ('videos', self.reference_videos_label, tr('参考视频（{n}/{limit}）')),
                                 ('audios', self.reference_audios_label, tr('参考音频（{n}/{limit}）'))):
            values = getattr(self, 'reference_' + kind)
            label.setText(key.format(n=len(values), limit=caps['max_' + kind]))
            if kind != 'images':
                hint = self.reference_videos_hint if kind == 'videos' else self.reference_audios_hint
                names = [self._media_names.get(url, Path(url).name) for url in values]
                hint.setMinimumWidth(0)
                hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                hint.setText('\n'.join(hint.fontMetrics().elidedText(name, Qt.ElideMiddle, px(290)) for name in names))
                hint.setToolTip('\n'.join(names))
                hint.setVisible(False)
                self._rebuild_media_rows(kind)
                if kind == 'videos':
                    label.setToolTip(tr('当前接口最多 3 个参考视频').replace('3', str(caps['max_videos'])))
                else:
                    label.setToolTip('')
        if rebuild:
            self._rebuild_reference_images()

    def refresh_catalog(self, *_):
        if self._upload_worker is not None:
            self._catalog_refresh_pending = True
            return
        current = str(self.model_combo.currentData() or '')
        self._refresh_models(current)
        if current and current not in self._records:
            self._warning(tr('当前模型已不可用，已切换到首个可用模型'))
        self.api_status.setText(self._api_status_text()); self._style_api_status()

    def _refresh_models(self, selected=''):
        self._protocol_support.clear()
        self._records = _video_records(self.config_manager); current = selected or self.model_combo.currentData() or ''; blocker = QSignalBlocker(self.model_combo); self.model_combo.clear()
        for model_id, record in self._records.items():
            label = str(record.get('display_name') or record.get('name') or model_id)
            if not self._model_protocol_known(model_id):
                label += ' · ' + tr('协议待确认')
            self.model_combo.addItem(label, userData=model_id)
        del blocker; index = self.model_combo.findData(normalize_model_id(current, self._records.keys())); self.model_combo.setCurrentIndex(index if index >= 0 else (0 if self.model_combo.count() else -1)); self._model_changed(self.model_combo.currentIndex())
    def _model_changed(self, index):
        model = str(self.model_combo.itemData(index) or '')
        caps = capabilities(model, self._records) if model else dict(
            durations=(5,), default_duration=5, quick_presets=(5,), ratios=('9:16',),
            output_sizes={'9:16': ('720x1280',)}, max_images=0, max_videos=0, max_audios=0)
        previous_ratio = self.ratio_combo.currentText() or '9:16'
        previous_size = self.output_size_combo.currentText()
        changed = model != self._active_model
        self._capabilities = caps; self._active_model = model
        protocol_known = self._model_protocol_known(model)
        self.model_combo.setToolTip(model if protocol_known else model + '\n' + tr('模型提交协议尚未确认，无法提交'))
        self.parameters_hint.setText(
            tr('模型参数会根据画幅与线路能力自动调整。') if protocol_known
            else tr('协议待确认，参数仅供查看，当前模型不可提交'))
        blocker = QSignalBlocker(self.ratio_combo)
        self.ratio_combo.clear(); self.ratio_combo.addItems(list(caps['ratios']))
        self.ratio_combo.setCurrentText(previous_ratio if previous_ratio in caps['ratios'] else caps['ratios'][0]); del blocker
        previous = self.duration_spin.value()
        value = caps['default_duration'] if changed else min(caps['durations'], key=lambda n: abs(n - previous))
        self.duration_spin.setRange(min(caps['durations']), max(caps['durations'])); self.duration_spin.setValue(value)
        continuous = tuple(caps['durations']) == tuple(range(caps['durations'][0], caps['durations'][-1] + 1))
        step = (caps['durations'][1] - caps['durations'][0]
                if len(caps['durations']) > 1 and all(
                    right - left == caps['durations'][1] - caps['durations'][0]
                    for left, right in zip(caps['durations'], caps['durations'][1:])) else 1)
        self.duration_spin.setSingleStep(step)
        self.duration_spin.setReadOnly(not continuous)
        self._rebuild_duration_buttons(tuple(caps['quick_presets']))
        for control in (self.duration_spin, self.ratio_combo, self.output_size_combo, self.count_spin):
            control.setEnabled(protocol_known)
        for button in self.duration_buttons:
            button.setEnabled(protocol_known)
        self._duration_changed(self.duration_spin.value())
        self._style_duration_buttons()
        self._update_duration_range_label()
        clipped = False
        if protocol_known:
            for kind in ('images', 'videos', 'audios'):
                values = getattr(self, 'reference_' + kind)
                limit = caps['max_' + kind]
                clipped |= len(values) > limit
                kept = list(values[:limit])
                dropped = set(values[limit:])
                setattr(self, 'reference_' + kind, kept)
                for url in dropped:
                    self._media_local_paths.pop(url, None)
                    self._media_names.pop(url, None)
        if clipped:
            self._warning(tr('已按当前模型上限裁剪参考素材'))
        self._sync_reference_labels()
        self._ratio_changed(self.ratio_combo.currentText())
        if self.output_size_combo.findText(previous_size) >= 0: self.output_size_combo.setCurrentText(previous_size)
        self._update_form_state()

    def _rebuild_duration_buttons(self, presets):
        """Replace every shortcut widget before creating the new model set."""
        while self.duration_shortcuts.count():
            item = self.duration_shortcuts.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.duration_buttons.clear()
        presets = tuple(int(value) for value in presets)
        two_columns = len(presets) >= 4
        columns = 2 if two_columns else max(1, len(presets))
        for index, value in enumerate(presets):
            button = PushButton(tr('{n}秒').format(n=value), self.parameters_content)
            button.setProperty('duration', value)
            button.setCheckable(True)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setMinimumWidth(max(px(64), button.sizeHint().width() + px(12)))
            button.clicked.connect(lambda _=False, n=value: self._choose_duration(n))
            self.duration_buttons.append(button)
            row = index // columns if two_columns else 0
            column = index % columns if two_columns else index
            self.duration_shortcuts.addWidget(button, row, column)
        for column in range(max(3, columns)):
            self.duration_shortcuts.setColumnStretch(column, 1 if column < columns else 0)

    def _update_duration_range_label(self):
        if self._capabilities:
            values = self._capabilities['durations']
            continuous = tuple(values) == tuple(range(values[0], values[-1] + 1))
            self.duration_range_label.setText(tr('秒（{values}）').format(values=(f'{values[0]}–{values[-1]}' if continuous else ' / '.join(map(str, values)))))

    def _load_config_defaults(self):
        defaults = (getattr(self.config_manager, 'config', {}) or {}).get('video_creation') or {}; self._configured_model = str(defaults.get('model') or ''); self.mode = str(defaults.get('mode') or 'text'); self.ratio_combo.setCurrentText(str(defaults.get('ratio') or '9:16')); self.output_size_combo.setCurrentText(str(defaults.get('output_size') or '')); self.duration_spin.setValue(int(defaults.get('duration') or 5)); self.count_spin.setValue(int(defaults.get('count') or 1))
        # 配置回填不算用户改过画幅；窄屏空态仍可用 16:9 预览。
        self._ratio_explicit = False

    def _on_ratio_selected(self, _index=None):
        self._ratio_explicit = True
        self._preview_layout_call.schedule()

    def _ratio_changed(self, ratio):
        values = (self._capabilities or {}).get('output_sizes', {}).get(str(ratio), ())
        self.output_size_combo.clear(); self.output_size_combo.addItems(list(values))
        QTimer.singleShot(0, self._update_preview_geometry)

    def _duration_changed(self, value):
        if self._capabilities and int(value) not in self._capabilities['durations']:
            self.duration_spin.setValue(min(self._capabilities['durations'], key=lambda n: abs(n - int(value))))
            return
        for button in self.duration_buttons:
            button.setChecked(int(value) == button.property('duration'))

    def _choose_duration(self, value):
        self.duration_spin.setValue(value)
        self._duration_changed(self.duration_spin.value())

    def _style_duration_buttons(self):
        rules = ('PushButton:checked {background:%s; color:%s; border:1px solid %s; font-weight:600;}'
                 'PushButton:checked:hover {background:%s; color:%s;}') % (
                     _color('video_creation_primary'), _color('video_creation_preview_text'),
                     _color('video_creation_primary'), _color('video_creation_primary'),
                     _color('video_creation_preview_text'))
        for button in self.duration_buttons:
            setCustomStyleSheet(button, rules, rules)

    def _count_changed(self, value): self.generate_button.setText(tr('生成视频 ×{n}').format(n=int(value))); self._update_form_state()
    def _prompt_text_changed(self):
        self._update_form_state()

    def _prompt_limit_message(self, model):
        return tr('{model} 提示词不能超过{limit}字').format(
            model=model or tr('当前模型'), limit=prompt_limit_for(model))

    def _refresh_prompt_feedback(self, editor, count_label, hint):
        model = str(self.model_combo.currentData() or '')
        count = len(editor.toPlainText())
        limit = prompt_limit_for(model)
        count_label.setText(tr('当前 {count} / {limit} 字').format(count=count, limit=limit))
        message = ''
        if count > limit:
            message = self._prompt_limit_message(model)
        elif count == limit:
            message = tr('已达到该模型上限')
        hint.setText(message)
        hint.setVisible(bool(message))
        color = _color('video_creation_error') if count > limit else _color('video_creation_muted')
        count_label.setStyleSheet('color:%s;' % color)
        hint.setStyleSheet('color:%s;' % color)
        return count <= limit

    def _update_form_state(self):
        uploading = self._upload_worker is not None or self._compress_worker is not None
        failed_upload = self.mode == 'reference' and self._retry_upload is not None
        within_limit = self._refresh_prompt_feedback(self.prompt_edit, self.prompt_count_label, self.prompt_limit_hint)
        valid = bool(self.prompt_edit.toPlainText().strip()) and within_limit and bool(self.model_combo.currentData())
        supported = self._model_supported()
        can_generate = valid and supported and not uploading and not failed_upload
        generate_tip = self.prompt_limit_hint.text() if not within_limit else ('' if supported else self._unsupported_model_message())
        self.generate_button.setEnabled(can_generate)
        self.generate_button.setToolTip(generate_tip)
        if hasattr(self, 'preview_empty_play'):
            self.preview_empty_play.setEnabled(can_generate)
            self.preview_empty_play.setText(tr('开始生成') if can_generate else tr('请先完善参数'))
            self.preview_empty_play.setToolTip(generate_tip or tr('开始生成'))
        self.model_combo.setEnabled(not uploading)
        for kind, button in (('videos', self.reference_videos_button), ('audios', self.reference_audios_button)):
            limit = (self._capabilities or {}).get('max_' + kind, 0)
            button.setEnabled(bool(limit) and not uploading)
            button.setToolTip(tr('当前模型不支持此类参考素材') if not limit else '')

    def _model_supported(self):
        model = str(self.model_combo.currentData() or '')
        record = self._records.get(model, {})
        if not record.get('available', True) or record.get('kind') != 'video':
            return False
        return self._model_protocol_known(model)

    def _model_protocol_known(self, model):
        model = str(model or '')
        if not model:
            return False
        if 'veo' in model.lower() or 'gemini' in model.lower():
            return True  # The existing Gemini route has its own submission contract.
        if model not in self._protocol_support:
            self._protocol_support[model] = bool(model_options(model, self._records).get('protocol_known'))
        return self._protocol_support[model]

    def _unsupported_model_message(self):
        model = str(self.model_combo.currentData() or '')
        record = self._records.get(model, {})
        if record.get('kind') == 'video' and record.get('available', True) and not self._model_protocol_known(model):
            return tr('模型提交协议尚未确认，无法提交')
        return tr('当前模型不支持视频提交，请同步模型或更换模型')

    def _expand_prompt(self):
        dialog = QDialog(self)
        dialog.setObjectName('videoPromptDialog')
        dialog.setWindowTitle(tr('放大画面描述'))
        available = self.screen().availableGeometry().size()
        dialog.resize(min(px(640), available.width()), min(px(420), available.height()))
        layout = QVBoxLayout(dialog)
        editor = QPlainTextEdit(dialog)
        editor.setObjectName('videoExpandedPromptEdit')
        editor.setPlainText(self.prompt_edit.toPlainText())
        layout.addWidget(editor)
        count_label = QLabel(dialog)
        count_label.setObjectName('videoExpandedPromptCount')
        count_label.setWordWrap(True)
        layout.addWidget(count_label)
        hint = QLabel(dialog)
        hint.setObjectName('videoExpandedPromptHint')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        save = PrimaryPushButton(tr('保存'), dialog)
        save.setObjectName('videoExpandedPromptSave')
        layout.addWidget(save)

        def update_feedback():
            save.setEnabled(self._refresh_prompt_feedback(editor, count_label, hint))

        def save_prompt():
            if self._refresh_prompt_feedback(editor, count_label, hint):
                self.prompt_edit.setPlainText(editor.toPlainText())
                dialog.accept()

        editor.textChanged.connect(update_feedback)
        save.clicked.connect(save_prompt)
        update_feedback()
        dialog.exec_()
        dialog.deleteLater()
    def _copy_prompt(self):
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(self.prompt_edit.toPlainText())

    def _warning(self, text):
        try: InfoBar.warning(tr('提示'), text, position=InfoBarPosition.TOP_LEFT, parent=self)
        except Exception: pass
    def _success(self, text):
        try: InfoBar.success(tr('已提交'), text, parent=self)
        except Exception: pass
    def _manager_instance(self):
        if self._manager is not None: return self._manager
        if callable(self.manager_factory): self._manager = self.manager_factory(); return self._manager
        try:
            from core.manual_video import ManualVideoManager, get_manual_video_store
            store = get_manual_video_store(self.config_manager, log=getattr(self.config_manager, 'log_callback', None)); self._manager = ManualVideoManager(self.config_manager, store)
        except Exception: self._manager = None
        return self._manager
    def submit_generation(self):
        prompt = self.prompt_edit.toPlainText(); model = str(self.model_combo.currentData() or '').strip()
        if not prompt.strip(): self._warning(tr('请输入画面描述')); return False
        if len(prompt) > prompt_limit_for(model): self._warning(self._prompt_limit_message(model)); return False
        if not model: self._warning(tr('请选择视频模型')); return False
        if not self._model_supported():
            self._warning(self._unsupported_model_message()); return False
        if self._upload_worker is not None or self._compress_worker is not None:
            self._warning(tr('参考素材正在上传，请稍候')); return False
        if self.mode == 'reference' and self._retry_upload is not None:
            self._warning(tr('参考素材上传失败，请重试或移除失败素材')); return False
        caps = capabilities(model, self._records)
        if (self.duration_spin.value() not in caps['durations'] or self.ratio_combo.currentText() not in caps['ratios']
                or self.output_size_combo.currentText() not in caps['output_sizes'].get(self.ratio_combo.currentText(), ())):
            self._warning(tr('视频参数不在当前模型支持范围内')); return False
        if self.mode == 'reference' and any(len(getattr(self, 'reference_' + kind)) > caps['max_' + kind] for kind in ('images', 'videos', 'audios')):
            self._warning(tr('参考素材数量超出模型上限')); return False
        manager = self._manager_instance()
        if manager is None: self._warning(tr('视频生成服务暂不可用')); return False
        kwargs = dict(prompt=prompt, model=model, mode=self.mode, ratio=self.ratio_combo.currentText(), output_size=self.output_size_combo.currentText(), duration=int(self.duration_spin.value()), count=int(self.count_spin.value()), reference_images=list(self.reference_images) if self.mode == 'reference' else [], reference_videos=list(self.reference_videos) if self.mode == 'reference' else [], reference_audios=list(self.reference_audios) if self.mode == 'reference' else [])
        worker = _SubmitWorker(manager, kwargs, self); self._worker = worker; self._workers.append(worker); worker.submitted.connect(self._on_submitted); worker.task_updated.connect(self._on_task); worker.failed.connect(self._on_submit_failed); worker.finished.connect(lambda w=worker: self._worker_finished(w)); worker.start(); return True
    def _worker_finished(self, worker):
        try: self._workers.remove(worker)
        except ValueError: pass
        worker.deleteLater()
    def _on_submitted(self, records):
        for record in records if isinstance(records, (list, tuple)) else []: self._on_task(record)
        self.task_submitted.emit(records); self.history_changed.emit(); self._success(tr('已提交 {n} 个视频生成任务，可在任务历史查看').format(n=len(records) if isinstance(records, (list, tuple)) else self.count_spin.value()))
    def _on_task(self, record):
        if not isinstance(record, dict): return
        local_id = str(record.get('local_id') or record.get('task_id') or '');
        if local_id:
            self._tasks[local_id] = dict(record)
            self._current_record = dict(record)
        self.history_detail_hint.clear()
        status = str(record.get('status') or '').lower(); self._render_task(record); self.refresh_history(); self.history_changed.emit()
        if status in {'succeeded', 'completed'}: self._set_preview_done(record)
    def _render_task(self, record):
        status = str(record.get('status') or 'pending').lower(); progress = record.get('progress'); task_id = str(record.get('task_id') or record.get('local_id') or ''); model = str(record.get('model') or '')
        if status not in {'succeeded', 'completed'}:
            if self.media_player is not None:
                self.media_player.stop()
            if self.media_controls is not None:
                self.media_controls.hide()
            self.open_video_button.hide()
        QTimer.singleShot(0, self._update_preview_geometry)
        self.status_badge.setText(self._status_badge_text(status)); self.status_badge.setProperty('status', status); self.status_badge.setStyleSheet(self._status_badge_style(status));
        if status == 'downloading':
            progress_text = tr('下载中…')
            if progress is not None:
                progress_text += f' {int(progress)}%'
            if task_id:
                progress_text += f' · ID: {task_id}'
        else:
            progress_text = f"{int(progress)}% · ID: {task_id}" if progress is not None else (f"ID: {task_id}" if task_id else '')
        self.progress_label.setText(progress_text); self.progress_model_label.setText(model); self.progress_model_label.setVisible(bool(model)); self._current_task_id = task_id; self.copy_task_id_button.setVisible(bool(task_id));
        if progress is None and status in {'pending', 'running', 'processing', 'downloading'}:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(max(0, min(100, int(float(progress if progress is not None else (100 if status in {'succeeded', 'completed'} else 0))))))
        self.preview_stack.setCurrentIndex(1 if status in {'pending', 'running', 'processing', 'downloading'} else 3 if status in {'failed', 'error'} else 2 if status in {'succeeded', 'completed'} else 0); self.preview_failed.setText(str(record.get('error') or tr('视频生成失败')))

    @staticmethod
    def _status_badge_text(status):
        """预览卡状态徽章文案：空闲态也要有语义，不留下无字空胶囊。"""
        return {
            'pending': tr('排队中'), 'running': tr('生成中'),
            'processing': tr('生成中'), 'downloading': tr('下载中'),
            'succeeded': tr('已完成'), 'completed': tr('已完成'),
            'failed': tr('失败'), 'error': tr('失败'), 'cancelled': tr('已取消'),
        }.get(str(status or '').lower(), tr('待生成'))

    def _status_badge_style(self, status):
        color = _color('video_creation_primary') if status in {'pending', 'running', 'processing', 'downloading'} else _color('video_creation_success') if status in {'succeeded', 'completed'} else _color('video_creation_error') if status in {'failed', 'error', 'cancelled'} else _color('video_creation_muted')
        return 'QLabel#videoStatusBadge { color:%s; border:1px solid %s; border-radius:%dpx; padding:0 %dpx; font-weight:600; }' % (color, color, px(10), px(8))

    @staticmethod
    def _media_time(value):
        seconds = max(0, int(float(value or 0) / 1000))
        return f'{seconds // 60:02d}:{seconds % 60:02d}'

    def _media_position_changed(self, position):
        if self.media_player is None or self.media_time_label is None:
            return
        self.media_time_label.setText(f'{self._media_time(position)} / {self._media_time(self.media_player.duration())}')

    def _media_duration_changed(self, duration):
        self._media_position_changed(self.media_player.position() if self.media_player is not None else 0)

    def _media_state_changed(self, state):
        if self.media_play_button is None:
            return
        playing = state == QMediaPlayer.PlayingState
        self.media_play_button.setIcon((FIF.PAUSE if playing else FIF.PLAY).icon())
        self.media_play_button.setToolTip(tr('暂停') if playing else tr('播放'))

    def _toggle_media_playback(self):
        if self.media_player is None:
            return
        try:
            if self.media_player.state() == QMediaPlayer.PlayingState:
                self.media_player.pause()
            else:
                self.media_player.play()
        except Exception:
            self._on_media_error()

    def _toggle_media_mute(self):
        if self.media_player is None:
            return
        try:
            muted = not bool(self.media_player.isMuted())
            self.media_player.setMuted(muted)
            self.media_mute_button.setIcon((FIF.MUTE if muted else FIF.VOLUME).icon())
            self.media_mute_button.setToolTip(tr('取消静音') if muted else tr('静音'))
        except Exception:
            self._on_media_error()

    def _toggle_media_fullscreen(self):
        if self.video_widget is None:
            return
        try:
            if self.video_widget.isFullScreen():
                self.video_widget.showNormal()
            else:
                self.video_widget.showFullScreen()
        except Exception:
            self._on_media_error()

    def _on_media_error(self, _error=None):
        """Keep a usable file fallback when the optional multimedia backend fails."""
        record = getattr(self, '_current_record', None) or {}
        path = str(record.get('file_path') or self.url_edit.text() or '')
        self.media_available = False
        if self.video_widget is not None:
            self.video_widget.setVisible(False)
        if self.media_controls is not None:
            self.media_controls.setVisible(False)
        self.preview_done.setVisible(True)
        self.preview_done.setText(self._preview_done_text(record, path))
        self.open_video_button.setVisible(bool(path and os.path.isfile(path)))

    @staticmethod
    def _download_details(record):
        try:
            size_bytes = int(record.get('size_bytes') or 0)
            throughput = float(record.get('throughput_bps') or 0)
            if throughput <= 0:
                download_ms = float(record.get('download_ms') or 0)
                if download_ms > 0 and size_bytes > 0:
                    throughput = size_bytes * 1000 / download_ms
            if size_bytes <= 0 or throughput <= 0:
                return ''
            return f'{size_bytes / 1024**2:.1f} MB · {throughput / 1024**2:.1f} MB/s'
        except (TypeError, ValueError, OverflowError):
            return ''

    @classmethod
    def _preview_done_text(cls, record, path):
        if path and record.get('file_path'):
            details = cls._download_details(record)
            suffix = f'\n{details}' if details else ''
            return f'{tr("已保存到本地")}\n{path}{suffix}'
        return tr('视频已生成\n{path}').format(path=path or tr('暂无视频文件'))

    def _set_preview_done(self, record, *, from_history=False):
        self._current_record = dict(record or {})
        QTimer.singleShot(0, self._update_preview_geometry)
        path = str(record.get('file_path') or record.get('video_url') or '')
        self.open_video_button.setVisible(bool(record.get('file_path') and os.path.isfile(path)))
        self.url_edit.setText(path); self.preview_done.setText(self._preview_done_text(record, path))
        detail = self._download_details(record)
        if path and record.get('file_path'):
            detail = tr('已保存到本地') + (f' · {detail}' if detail else '')
        if from_history:
            detail = tr('已打开历史视频详情') + (f' · {detail}' if detail else '')
        self.history_detail_hint.setText(detail)
        if self.media_player is not None and path:
            try:
                self.media_available = True
                if self.video_widget is not None:
                    self.video_widget.setVisible(True)
                if self.media_controls is not None:
                    self.media_controls.setVisible(True)
                self.preview_done.setVisible(False)
                source = QUrl.fromLocalFile(path) if os.path.isfile(path) else QUrl(path)
                self.media_player.setMedia(QMediaContent(source)); self.media_player.play()
            except Exception:
                self._on_media_error()
        if not self.media_available:
            self._on_media_error()
    def _on_submit_failed(self, error): self._warning(tr('提交失败：{message}').format(message=error or tr('请稍后重试')))
    def _copy_url(self):
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(self.url_edit.text())

    def _open_current_file(self):
        """Open the completed local file with the platform default handler."""
        record = getattr(self, '_current_record', None) or {}
        path = str(record.get('file_path') or self.url_edit.text() or '')
        if path and os.path.isfile(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return True
        return False

    def _retry_current(self):
        """Create a new task using the current record's prompt."""
        record = getattr(self, '_current_record', None) or {}
        prompt = str(record.get('prompt') or '')
        if prompt.strip():
            self.prompt_edit.setPlainText(prompt)
        return self.submit_generation()
    def _history_store(self):
        try:
            from core.manual_video import get_manual_video_store
            return get_manual_video_store(self.config_manager, log=getattr(self.config_manager, 'log_callback', None))
        except Exception: return None
    def refresh_history(self):
        self._history_dirty = False
        store = self._history_store(); records = []
        try: records = store.list(limit=20) if store is not None else []
        except Exception: records = []
        records.extend(self._tasks.values()); unique = {str(item.get('local_id') or item.get('task_id')): item for item in records if isinstance(item, dict)}; self._history_records = list(unique.values()); self._render_history()
    def _history_search_changed(self, text): self._history_query = str(text or '').strip().lower(); self._history_page = 1; self._render_history()
    def _change_history_page(self, delta): self._history_page = max(1, self._history_page + int(delta)); self._render_history()
    def _render_history(self):
        records = [r for r in self._history_records if not self._history_query or self._history_query in ' '.join(str(r.get(k) or '') for k in ('prompt', 'prompt_name', 'task_id', 'model')).lower()]; page_size = 5; pages = max(1, (len(records) + page_size - 1) // page_size); self._history_page = min(self._history_page, pages); shown = records[(self._history_page - 1) * page_size:self._history_page * page_size]; self.history_title.setText(tr('历史视频 ({n})').format(n=len(self._history_records))); self.history_result_count.setText(tr('{n} 条结果').format(n=len(records))); self.history_page_label.setText(tr('第 {start}-{end} 条，共 {total} 条').format(start=((self._history_page - 1) * page_size + 1) if shown else 0, end=((self._history_page - 1) * page_size + len(shown)) if shown else 0, total=len(records)))
        while self.history_layout.count():
            item = self.history_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide(); widget.setParent(None); widget.deleteLater()
        for record in shown:
            row = _HistoryRow(record, self.history_list); row.clicked.connect(self._load_history_record); row.delete_requested.connect(self._delete_history_record); row.folder_requested.connect(self._open_history_folder); row.regenerate_requested.connect(self._regenerate_record); self.history_layout.addWidget(row)
        self.history_layout.addStretch(1)
        self.history_prev_button.setEnabled(self._history_page > 1); self.history_next_button.setEnabled(self._history_page < pages)
    def _load_history_record(self, record):
        self._current_record = dict(record or {})
        self._render_task(record)
        if str(record.get('status') or '').lower() in {'succeeded', 'completed'}:
            self._set_preview_done(record, from_history=True)
        self.history_detail_hint.setText(tr('已打开历史视频详情'))
    def _delete_history_record(self, record):
        store = self._history_store()
        try:
            if store is not None: store.delete(record.get('local_id'))
        except Exception: pass
        self.refresh_history()
    def _open_history_folder(self, record):
        path = record.get('output_dir') or record.get('file_path') or ''; path = str(Path(path).parent if Path(path).is_file() else path); QDesktopServices.openUrl(QUrl.fromLocalFile(path)) if path else None
    def _regenerate_record(self, record): self.prompt_edit.setPlainText(str(record.get('prompt') or '')); self.submit_generation()
    def clear_history(self):
        store = self._history_store()
        for record in list(self._history_records):
            try:
                if store is not None: store.delete(record.get('local_id'))
            except Exception: pass
        self._tasks.clear()
        self.refresh_history()
    def has_running_workers(self):
        return any(worker.isRunning() for worker in tuple(self._workers) if worker is not None)
    def shutdown_workers(self, wait_ms=1000):
        global _SHUTDOWN_HOOK_CONNECTED
        for worker in tuple(self._workers):
            if hasattr(worker, 'cancel'): worker.cancel()
            manager = getattr(worker, 'manager', None)
            if manager is not None and hasattr(manager, 'cancel'):
                try: manager.cancel()
                except Exception: pass
            if worker.isRunning(): worker.wait(wait_ms)
            if worker.isRunning():
                try: worker.setParent(None)
                except RuntimeError: pass
                with _ORPHAN_WORKERS_LOCK: _ORPHAN_WORKERS.add(worker)
                worker.finished.connect(lambda w=worker: _dispose_worker(w))
            else: worker.deleteLater()
        if _ORPHAN_WORKERS and not _SHUTDOWN_HOOK_CONNECTED and QCoreApplication.instance() is not None:
            QCoreApplication.instance().aboutToQuit.connect(_wait_orphan_workers); _SHUTDOWN_HOOK_CONNECTED = True
        return self.has_running_workers()
    def closeEvent(self, event):
        for rows in self._media_rows.values():
            for row in rows:
                row.stop()
        self.shutdown_workers()
        active = set()
        worker = self._upload_worker
        if worker is not None and worker.isRunning():
            active = set(worker.transcoded_paths)
        for path in tuple(self._compressed_temp_paths - active):
            cleanup_transcoded_video(path)
            self._compressed_temp_paths.discard(path)
            self._media_upload_display_paths.pop(path, None)
        super().closeEvent(event)
    def showEvent(self, event):
        super().showEvent(event)
        if self._history_dirty:
            self.refresh_history()

    def refresh_interface_scale(self):
        for button in self.duration_buttons:
            button.setMinimumWidth(max(px(64), button.fontMetrics().horizontalAdvance(button.text()) + px(24)))
        for rows in self._media_rows.values():
            for row in rows:
                row.refresh_interface_scale()
        self.preview_empty_page.refresh_interface_scale()
        self._layout_mode = None
        self._fit_columns()
        self._preview_layout_call.schedule()
    def refresh_colors(self):
        # V5：分段按钮的双色对必须最后装（style_controls 的 'push' 规则会覆盖
        # 先装的样式），主题切换后也要重装一次。
        self._style_mode_buttons()
        self._style_duration_buttons()
        self._refresh_prompt_feedback(self.prompt_edit, self.prompt_count_label, self.prompt_limit_hint)
        for rows in self._media_rows.values():
            for row in rows:
                row.refresh_colors()
        for card in self.findChildren(_VideoCard): card.refresh_colors()
        # U1-2：页头 caption 的色值由 PageHeader.refresh_theme() 按 palette text2
        # 统一维护（此处旧写法是固定 muted 色，切主题不跟随）。
        self.status_badge.setFixedHeight(px(24))
        self.body_content.setStyleSheet(
            'QToolButton {background:%s; color:%s; border:1px solid %s; border-radius:%dpx; padding:%dpx;}'
            'QToolButton:hover {background:%s;}'
            'QToolButton:disabled {color:%s;}'
            'QCheckBox {color:%s; background:transparent;}'
            'QCheckBox::indicator {width:%dpx; height:%dpx; background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QCheckBox::indicator:checked {background:%s;}'
            % (_color('video_creation_input'), materials.text_color(1), _color('video_creation_border'), px(5), px(3),
               _color('video_creation_primary_soft'), _color('video_creation_muted'), materials.text_color(1),
               px(14), px(14), _color('video_creation_input'), _color('video_creation_border'), px(3),
               _color('video_creation_primary')))
        self._style_api_status()
        self.progress_model_label.setStyleSheet('QLabel#videoProgressModel { color:%s; background:%s; border:1px solid %s; border-radius:%dpx; padding:0 %dpx; }' % (_color('video_creation_muted'), _color('video_creation_input'), _color('video_creation_border'), px(9), px(6)))
        self.preview_area.setStyleSheet(
            'QFrame#videoPreviewArea { background: %s; border-radius: %dpx; } '
            'QFrame#videoPreviewArea QLabel { color: %s; } '
            'QFrame#videoPreviewArea QStackedWidget { background: transparent; }'
            % (_color('video_creation_preview_bg'), px(8), _color('video_creation_preview_text'))
        )
        self.preview_empty_play.setStyleSheet(
            'QToolButton#videoEmptyPlayButton { background:%s; color:%s; border:0; border-radius:%dpx; '
            'font-size:%dpx; font-weight:600; padding:0 %dpx; } '
            'QToolButton#videoEmptyPlayButton:hover { background:%s; } '
            'QToolButton#videoEmptyPlayButton:disabled { background:%s; color:%s; }'
            % (_color('video_creation_primary'), _color('video_creation_preview_text'), px(22), px(15), px(20),
               _color('video_creation_primary_soft'), _color('video_creation_input'), _color('video_creation_muted'))
        )
        for button, icon in ((self.open_video_button, FIF.FOLDER), (self.retry_button, FIF.SYNC)):
            # The playback surface stays dark in both themes. Register both
            # variants so Fluent's deferred show polish retains the contrast.
            rules = ('PushButton {background:%s; color:%s; border:1px solid %s; border-radius:%dpx;}'
                     % (_color('video_creation_preview_bg'), _color('video_creation_preview_text'),
                        _color('video_creation_muted'), px(8)))
            setCustomStyleSheet(button, rules, rules)
            button.setIcon(icon.icon(color=QColor(_color('video_creation_preview_text'))))
        self.status_badge.setStyleSheet(self._status_badge_style(getattr(self.status_badge, 'property', lambda _name: '')('status') or ''))
        self.reference_image_drop_zone.setStyleSheet(
            'QFrame#videoReferenceImageDropZone { background:%s; border:1px dashed %s; border-radius:%dpx; } '
            'QLabel { color:%s; }'
            % (_color('video_creation_input'), _color('video_creation_border'), px(8), _color('video_creation_muted'))
        )
        surface = _color('video_creation_input')
        border = _color('video_creation_border')
        text = materials.text_color(1)
        self.prompt_edit.setStyleSheet(
            'QPlainTextEdit#videoPromptEdit {background:%s; color:%s; border:1px solid %s; '
            'border-radius:%dpx; padding:%dpx; font-size:%dpx;}'
            % (surface, text, border, px(8), px(10), px(13)))
        self.duration_spin.setStyleSheet(
            'QSpinBox {background:%s; color:%s; border:1px solid %s; border-radius:%dpx; padding:%dpx;}'
            % (surface, text, border, px(6), px(4)))
        self.parameters_content.parentWidget().setStyleSheet(
            'QFrame#videoGenerationParameters {background:%s; border:1px solid %s; border-radius:%dpx;}'
            % (surface, border, px(8)))
        self.progress_bar.setStyleSheet(
            'QProgressBar {background:%s; border:0; border-radius:%dpx; min-height:%dpx;}'
            'QProgressBar::chunk {background:%s; border-radius:%dpx;}'
            % (surface, px(4), px(8), _color('video_creation_primary'), px(4)))
        self.info_bar.setStyleSheet('background:%s; color:%s; border-radius:%dpx; padding:%dpx;'
                                   % (_color('video_creation_info_bg'), text, px(8), px(10)))
        for row in self.history_list.findChildren(_HistoryRow):
            row._refresh_style()
        for tile in self.reference_images_grid_host.findChildren(QFrame, 'videoReferenceImageTile'):
            tile.setStyleSheet('QFrame#videoReferenceImageTile {background:%s; border:1px solid %s; border-radius:%dpx;}'
                              % (surface, border, px(8)))
        add = getattr(self, 'reference_image_add_zone', None)
        if add is not None:
            add.setStyleSheet('QFrame#videoReferenceImageAddTile {background:%s; border:1px dashed %s; border-radius:%dpx;} QLabel {color:%s;}'
                             % (surface, border, px(8), _color('video_creation_muted')))
    def retranslate_ui(self):
        self.title_label.setText(tr('视频制作')); self.page_header.set_caption(tr('把想法写成画面，从这里开始。')); self.workspace_link.setText(tr('AI 视频工作台')); self.settings_title.setText(tr('创作设置')); self.settings_caption.setText(tr('选择模型，描述你的画面')); self.model_label.setText(tr('视频模型')); self.api_label.setText(tr('API 连接')); self.api_status.setText(self._api_status_text()); self._style_api_status(); self.status_badge.setText(self._status_badge_text(self.status_badge.property('status'))); self.mode_label.setText(tr('生成模式')); self.text_mode_button.setText(tr('文生视频')); self.reference_mode_button.setText(tr('参考素材')); self.prompt_label.setText(tr('画面描述')); self.prompt_edit.setPlaceholderText(tr('描述你要生成的视频画面（例如：光束掠过湿润的赛博朋克街道，镜头平稳推进，雨水从黑色风衣滴落...）')); self.parameters_title.setText(tr('生成参数')); self.model_parameters_title.setText(tr('模型专属参数')); self.parameters_toggle.setToolTip(tr('收起') if self.parameters_toggle.isChecked() else tr('展开')); self.info_bar.setText(tr('视频生成后会自动保存到本地，可在任务历史中查看。')); self.reference_image_drop_zone.label.setText(tr('点击或拖入参考图片')); self.reference_hint.setText(tr('参考素材按图片、视频、音频顺序提交，可在画面描述中引用。视频单个最多200MB，超过48MB会自动压缩后上传。')); self._sync_reference_labels(rebuild=False); self._update_duration_range_label(); self._duration_changed(self.duration_spin.value()); self._count_changed(self.count_spin.value()); self._update_form_state()
        for row in self.history_list.findChildren(_HistoryRow):
            row.retranslate_ui()
        self.retry_upload_button.setText(tr('重试上传'))
        self.discard_upload_button.setText(tr('移除失败素材'))
        for rows in self._media_rows.values():
            for row in rows:
                row.remove_button.setToolTip(tr('删除参考素材'))
                row._state_changed(row._player.state() if row._player is not None else 0)
        if self.media_play_button is not None: self.media_play_button.setToolTip(tr('暂停') if self.media_player is not None and self.media_player.state() == QMediaPlayer.PlayingState else tr('播放'))
        if self.media_mute_button is not None: self.media_mute_button.setToolTip(tr('取消静音') if self.media_player is not None and self.media_player.isMuted() else tr('静音'))
        if self.media_fullscreen_button is not None: self.media_fullscreen_button.setToolTip(tr('退出全屏') if self.video_widget is not None and self.video_widget.isFullScreen() else tr('全屏'))
