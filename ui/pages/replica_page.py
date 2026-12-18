"""Native project workspace for reference-video product replication."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from PyQt5.QtCore import (
    QEvent, QObject, QRect, QSignalBlocker, QSize, QPointF, Qt, QThread, QTimer, QUrl, pyqtSignal,
)
from PyQt5.QtGui import QColor, QDesktopServices, QFontMetrics, QImageReader, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QApplication, QBoxLayout, QFrame, QGraphicsDropShadowEffect,
    QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox, QWIDGETSIZE_MAX,
    QPlainTextEdit, QProgressBar, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget, QFileDialog,
    QTabBar,
)
from qfluentwidgets import ComboBox, FluentIcon as FIF, IconWidget, InfoBar, LineEdit, PrimaryPushButton, PushButton, ToolButton

from core.http_client import Cancelled
from core.i18n import is_known_message, register_retranslate, translate_text, tr
from core.replica_capabilities import capabilities_for, replica_model_records, replica_models, validate_project
from core.replica_director import duration_failure_message, probe_duration
from core.replica_errors import message_for, normalize
from core.replica_repository import ReplicaRepository
from core.replica_submission import ReplicaService
from core.skill_registry import SkillRegistry, SkillRegistryError
from core.video_prompt_limits import prompt_limit_for
from .. import materials
from ..components.glass_surface import GlassActionBar, GlassPrimaryButton, GlassSurface
from ..components.empty_state import EmptyStateWidget
from ..components.image_lightbox import ImageLightbox
from ..components.model_selector import ModelComboBox, catalog_snapshot
from ..responsive import (
    CoalescedCall, ContentHeight, WrapLayout, apply_content_grid,
    fit_combo_width, limit_body_text, scrollable_body,
)
from ..shell.tokens import GUTTER
from .. import tokens
from ..tokens import logical_width, px
from .video_creation_page import QMediaContent, QMediaPlayer, _VideoPreviewWidget

from ..components.ui_visual_common import apply_selected


_ORPHAN_WORKERS = set()
_SHUTDOWN_HOOK_CONNECTED = False
_POLL_STATES = {'queued', 'processing', 'saving', 'uncertain'}


def _paint_surface_highlight(painter, rect):
    """surface.card: 1px top highlight, matched to the workspace card material."""
    glow = QColor(255, 255, 255, 175 if materials.is_light() else 48)
    painter.setPen(QPen(glow, 1))
    inset = px(14)
    painter.drawLine(QPointF(rect.left() + inset, rect.top() + 1),
                     QPointF(rect.right() - inset, rect.top() + 1))


_STATUS_TEXT = {
    'draft': '草稿', 'uploading': '上传素材中', 'submitting': '正在提交',
    'queued': '排队中', 'processing': '生成中', 'saving': '保存结果中',
    'succeeded': '已完成', 'failed': '失败', 'uncertain': '等待确认', 'cancelled': '已取消',
}


def _status_text(status):
    return tr(_STATUS_TEXT.get(status, '等待确认'))


def _timestamp(value):
    try:
        stamp = datetime.fromisoformat(str(value or '').replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone()
    except (TypeError, ValueError):
        return None


def _display_timestamp(value):
    stamp = _timestamp(value)
    if stamp is not None:
        return stamp.strftime('%Y/%m/%d %H:%M:%S')
    text = str(value or '').strip().replace('T', ' ')
    return text.replace('-', '/')[:19]


def _display_clock(value):
    stamp = _timestamp(value)
    if stamp is not None:
        return stamp.strftime('%H:%M:%S')
    text = str(value or '').replace('T', ' ')
    return text[11:19] if len(text) >= 19 else '—'


def _safe_error(error):
    code, message_text = normalize(error)
    if code:
        return message_for(code)
    message = str(error or '')
    if re.search(r'https?://|sk-[A-Za-z0-9]|Bearer\s', message, re.I):
        return tr('操作失败，请检查素材与连接后重试')
    if re.search(r'[\u4e00-\u9fff]', message):
        return translate_text(message)[:240]
    if is_known_message(message):
        return translate_text(message)[:240]
    return tr('操作失败，请检查素材与连接后重试')


def _wait_orphan_workers():
    for worker in tuple(_ORPHAN_WORKERS):
        worker.wait()


class _WrappedLabelFit(QObject):
    """让自动换行的空态文案既不横向压扁，也不纵向裁切。

    QLabel 打开 wordWrap 后，sizeHint 会挑一个接近方形的窄宽（中文没有空格，
    这个宽度往往只有自然宽的一半）。EmptyStateWidget 用 Qt.AlignCenter 排布，
    标签于是被压到 84px 这类宽度：文字折成两行，高度却仍按一行分配，下半截被裁掉。
    这里在标签/父容器尺寸变化时重算：

      * 宽的下限 = min(单行自然宽, 父容器可用宽)，优先让整句一行放得下；
      * 高 = 以最终宽度做 TextWordWrap 排版的墨迹高度，直接钉死。

    高度必须钉 min/max 而不是只给 minimum：QLayout 空间充裕时按 sizeHint 分配，
    minimumHeight 只是收缩下限，救不回被裁的那一行。不改字号、不删文案、不加省略号。
    """

    def __init__(self, label, horizontal_padding=24):
        super().__init__(label)
        self._label = label
        self._padding = horizontal_padding
        # 构造时的宽度上限（CaptionLabel 自带 px(360) 限宽）要单独记下来：
        # 下面会把最小宽钉到自然宽，若再拿 label.maximumWidth() 当上限，
        # 字号变大后就会被自己上一次的钉值卡住，永远差一行。
        self._max_width = label.maximumWidth()
        label.installEventFilter(self)
        parent = label.parentWidget()
        if parent is not None:
            parent.installEventFilter(self)
        self.sync()

    def _available_width(self):
        parent = self._label.parentWidget()
        width = parent.width() if parent is not None else self._label.width()
        return max(px(48), width - px(self._padding))

    def sync(self, width=None):
        label = self._label
        try:
            text = label.text()
        except RuntimeError:  # 页面销毁后语言总线仍可能回调
            return
        if not text or not label.isVisible():
            return
        metrics = label.fontMetrics()
        natural = metrics.boundingRect(text).width()
        target = max(px(48), min(natural, self._available_width(), self._max_width))
        if label.minimumWidth() != target:
            label.setMinimumWidth(target)
        if label.maximumWidth() != self._max_width:
            label.setMaximumWidth(self._max_width)
        measured = target if width is None else max(px(48), min(target, int(width)))
        needed = metrics.boundingRect(
            QRect(0, 0, measured, 10000), int(Qt.TextWordWrap), text).height()
        needed = max(needed, metrics.height())
        if (label.minimumHeight(), label.maximumHeight()) != (needed, needed):
            label.setFixedHeight(needed)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Resize:
            self.sync(width=obj.width() if obj is self._label else None)
        elif kind in (QEvent.Show, QEvent.FontChange):
            # 主题/界面缩放会换字体，字号变了高度也要跟着重算。
            self.sync()
        return False


from core.version import APP_VERSION


class _DropZone(QFrame):
    files_dropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()


class _PageStack(QStackedWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        # QStackedWidget 被加入 layout 后会被 Qt 重挂到 body_content；保存页面引用，
        # 供历史页按可视高度自适应（不能用 self.parent()，那是内部容器 QWidget）。
        self._owner = parent
        self._height_call = CoalescedCall(self, self._fit_height, 80)
        self.currentChanged.connect(self._height_call.schedule)

    def sizeHint(self):
        widget = self.currentWidget()
        return widget.sizeHint() if widget is not None else QSize()

    def minimumSizeHint(self):
        widget = self.currentWidget()
        return widget.minimumSizeHint() if widget is not None else QSize()

    def hasHeightForWidth(self):
        widget = self.currentWidget()
        return widget is not None and widget.hasHeightForWidth()

    def heightForWidth(self, width):
        widget = self.currentWidget()
        if widget is None:
            return 0
        return widget.heightForWidth(width) if widget.hasHeightForWidth() else widget.sizeHint().height()

    def _fit_height(self):
        height = max(0, self.heightForWidth(self.width()))
        # 复刻任务历史页是整页滚动列表：让视图占满可视高度，列表内部自行滚动；
        # 其它页面（项目列表/编辑器）仍按内容高度自适应。
        page = self._owner
        history_page = getattr(page, 'history_page', None)
        if history_page is not None and self.currentWidget() is history_page:
            try:
                viewport = page.body_scroll.viewport().height()
                margins = page.body_content.layout().contentsMargins()
                available = viewport - margins.top() - margins.bottom()
                height = max(height, available)
            except Exception:
                pass
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.LayoutRequest, QEvent.Show) and hasattr(self, '_height_call'):
            self._height_call.schedule()
        return result

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._height_call.schedule()


class _AspectPreview(QFrame):
    """Qt playback uses the same painted video surface as the video creation page."""

    def __init__(self, placeholder, parent=None):
        super().__init__(parent)
        self.setObjectName('replicaPreview')
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._height_call = CoalescedCall(self, self._fit_height, 80)
        self._height_call.schedule()
        self.placeholder_text = placeholder
        self.path = ''
        self._duration = 0
        self._resolution = QSize()
        self._metadata_failed = False
        self.player = None
        self._metadata_timer = QTimer(self)
        self._metadata_timer.setSingleShot(True)
        self._metadata_timer.setInterval(10000)
        self._metadata_timer.timeout.connect(self._metadata_unavailable)
        layout = QVBoxLayout(self)
        self.screen = QStackedWidget(self)
        self.empty = QLabel(tr(placeholder), self)
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.screen.addWidget(self.empty)
        layout.addWidget(self.screen, 1)
        self.metadata = QLabel(self)
        self.metadata.setWordWrap(True)
        self.metadata.setMinimumWidth(0)
        self.metadata.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.metadata)
        self.play_button = PushButton(tr('播放'), self)
        self.play_button.setEnabled(False)
        self.play_button.clicked.connect(self.toggle_playback)
        layout.addWidget(self.play_button)

    def _ensure_player(self):
        if self.player is not None or QMediaPlayer is None:
            return
        self.video_widget = _VideoPreviewWidget(self)
        self.screen.addWidget(self.video_widget)
        self.player = QMediaPlayer(self)
        self.player.setVideoOutput(self.video_widget.surface)
        self.player.durationChanged.connect(self._duration_changed)
        self.player.metaDataChanged.connect(self._metadata_changed)
        self.player.stateChanged.connect(self._state_changed)
        self.player.error.connect(self._playback_error)
        if not self.player.isAvailable():
            self._metadata_unavailable()

    def hasHeightForWidth(self):
        return True

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._height_call.schedule()

    def _fit_height(self):
        height = self.heightForWidth(self.width())
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)

    def heightForWidth(self, width):
        return max(px(190), min(px(360), int(max(1, width - px(24)) * 9 / 16) + px(95)))

    def sizeHint(self):
        return QSize(px(360), self.heightForWidth(px(360)))

    def set_path(self, path):
        path = str(path or '')
        if path == self.path:
            return
        self.stop()
        self.path = path
        self._duration = 0
        self._resolution = QSize()
        self._metadata_failed = False
        self.empty.setText(tr(self.placeholder_text))
        self.screen.setCurrentWidget(self.empty)
        available = bool(path and Path(path).is_file())
        self.play_button.setEnabled(available)
        if available:
            self._ensure_player()
        if self.player is not None and available:
            self.player.setMedia(QMediaContent(QUrl.fromLocalFile(str(Path(path).resolve()))))
            self._metadata_timer.start()
        elif available:
            self._metadata_unavailable()
        self._update_metadata()

    def _duration_changed(self, duration):
        self._duration = duration
        self._update_metadata()

    def _metadata_changed(self):
        value = self.player.metaData('Resolution') if self.player is not None else None
        if isinstance(value, QSize):
            self._resolution = value
        self._update_metadata()

    def _update_metadata(self):
        if not self.path:
            self.metadata.clear()
            return
        try:
            size = Path(self.path).stat().st_size / (1024 * 1024)
        except OSError:
            size = 0
        seconds = self._duration // 1000
        duration = (f'{seconds // 60:02d}:{seconds % 60:02d}' if self._duration
                    else tr('时长暂不可用') if self._metadata_failed else tr('时长读取中'))
        resolution = (f'{self._resolution.width()} × {self._resolution.height()}'
                      if self._resolution.isValid()
                      else tr('分辨率暂不可用') if self._metadata_failed else tr('分辨率读取中'))
        self.metadata.setText(f'{Path(self.path).name}\n{duration} · {resolution} · {size:.1f} MB')

    def _state_changed(self, state):
        self.play_button.setText(tr('暂停') if state == QMediaPlayer.PlayingState else tr('播放'))

    def _playback_error(self, *_):
        self._metadata_unavailable()
        if self.path:
            self.empty.setText(tr('预览暂不可用，可通过打开文件查看'))
            self.screen.setCurrentWidget(self.empty)
            self.play_button.setText(tr('播放'))

    def _metadata_unavailable(self):
        self._metadata_timer.stop()
        self._metadata_failed = True
        self._update_metadata()

    def toggle_playback(self):
        if not self.path:
            return
        if self.player is None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.path).resolve())))
        elif self.player.state() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.screen.setCurrentWidget(self.video_widget)
            self.player.play()

    def stop(self):
        self._metadata_timer.stop()
        if self.player is not None:
            blocker = QSignalBlocker(self.player)
            self.player.stop()
            self.player.setMedia(QMediaContent())
            del blocker
        self.path = ''

    def shutdown(self):
        self.stop()
        if self.player is not None:
            self.player.setVideoOutput(None)
            self.video_widget.surface.stop()


class _ServiceWorker(QThread):
    progress = pyqtSignal(dict)
    result = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, service, project_id, action, parent=None, **kwargs):
        super().__init__(parent)
        self.service, self.project_id, self.action = service, project_id, action
        self.extra_kwargs = kwargs
        self.cancel_event = threading.Event()

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise Cancelled()

    def run(self):
        try:
            record = getattr(self.service, self.action)(
                self.project_id, check_cancel=self.check_cancel, on_progress=self.progress.emit,
                **self.extra_kwargs)
            if record:
                self.result.emit(record)
        except Cancelled:
            pass
        except Exception as error:
            self.failed.emit(_safe_error(error))


class _UrlMediaWorker(QThread):
    """Download a public media URL without blocking the UI thread."""

    downloaded = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, url, suffix, max_bytes, parent=None):
        super().__init__(parent)
        self.url = str(url or '').strip()
        self.suffix = suffix
        self.max_bytes = int(max_bytes)

    def run(self):
        path = ''
        try:
            parsed = urllib.parse.urlparse(self.url)
            if parsed.scheme not in ('http', 'https') or not parsed.hostname:
                raise ValueError(tr('请输入有效的 HTTP/HTTPS 媒体 URL'))
            request = urllib.request.Request(
                self.url, headers={'User-Agent': 'YanlinMatrix/3.6'})
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read(self.max_bytes + 1)
            if len(data) > self.max_bytes:
                raise ValueError(tr('媒体文件超过大小限制'))
            if not data:
                raise ValueError(tr('媒体文件为空'))
            handle, path = tempfile.mkstemp(suffix=self.suffix)
            with os.fdopen(handle, 'wb') as stream:
                stream.write(data)
            self.downloaded.emit(path)
        except Exception as error:
            if path and Path(path).exists():
                try:
                    Path(path).unlink()
                except OSError:
                    pass
            self.failed.emit(str(error))


class _ProjectCard(QFrame):
    def __init__(self, project, page):
        super().__init__(page.cards_host)
        self.setObjectName('replicaCard')
        self.setMinimumWidth(0)
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(14), px(14), px(14), px(12))
        layout.setSpacing(px(6))
        self.card_icon_frame = QFrame(self)
        self.card_icon_frame.setObjectName('replicaCardIconFrame')
        self.card_icon_frame.setFixedSize(px(40), px(40))
        self.card_icon_frame.setAttribute(Qt.WA_TransparentForMouseEvents)
        icon_layout = QVBoxLayout(self.card_icon_frame)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        self.card_icon = IconWidget(FIF.MOVIE, self.card_icon_frame)
        self.card_icon.setObjectName('replicaCardMovieIcon')
        self.card_icon.setIcon(FIF.MOVIE.icon(color=QColor(materials.palette()['accent'])))
        self.card_icon.setFixedSize(px(20), px(20))
        self.card_icon.setAttribute(Qt.WA_TransparentForMouseEvents)
        icon_layout.addWidget(self.card_icon, 0, Qt.AlignCenter)
        layout.addWidget(self.card_icon_frame, 0, Qt.AlignLeft)
        title = QLabel(project.get('title') or tr('未命名复刻项目'), self)
        title.setObjectName('replicaProjectTitle')
        title.setWordWrap(True)
        title.setMinimumWidth(0)
        title.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(title)
        ratio_language = f"{project.get('ratio') or '9:16'} · {project.get('language') or 'zh-CN'}"
        ratio_label = QLabel(ratio_language, self)
        ratio_label.setObjectName('replicaProjectRatioLanguage')
        ratio_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shots_label = QLabel('', self)
        self.shots_label.setObjectName('replicaProjectShots')
        self.shots_label.setAlignment(Qt.AlignCenter)
        self.shots_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shots_label.hide()
        status_key = str(project.get('status') or 'draft')
        self.status_label = QLabel(_status_text(status_key), self)
        self.status_label.setObjectName('replicaProjectStatus')
        self.status_label.setProperty('statusTone', status_key)
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.status_label.hide()

        summary = ' '.join(str(project.get('prompt') or '').split())
        if len(summary) > 64:
            summary = summary[:63].rstrip() + '…'
        self.prompt_summary = QLabel(summary or tr('尚未填写创作要求'), self)
        self.prompt_summary.setObjectName('replicaPromptSummary')
        self.prompt_summary.setWordWrap(True)
        self.prompt_summary.setMinimumWidth(0)
        self.prompt_summary.setMaximumHeight(px(42))
        self.prompt_summary.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(self.prompt_summary)
        layout.addWidget(ratio_label)

        self.model_label = QLabel(project.get('model') or tr('尚未选择模型'), self)
        self.model_label.setObjectName('replicaProjectModel')
        self.model_label.setToolTip(project.get('model') or '')
        self.model_label.hide()
        layout.addWidget(self.model_label)

        timestamp = _display_timestamp(project.get('updated_at') or project.get('created_at') or '')
        time_label = QLabel(timestamp, self)
        time_label.setObjectName('replicaProjectTime')
        time_label.setMinimumWidth(0)
        time_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        time_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(time_label)

        self._actions_host = QWidget(self)
        self._actions_host.setObjectName('replicaCardActions')
        self._actions_host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        actions = QHBoxLayout(self._actions_host)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(px(6))
        self.continue_button = PushButton(tr('继续制作'), self._actions_host)
        self.continue_button.setObjectName('replicaCardContinue')
        self.continue_button.setMinimumWidth(px(84))
        self.continue_button.setFixedHeight(px(30))
        self.continue_button.clicked.connect(lambda: page.open_project(project['id']))
        actions.addWidget(self.continue_button)
        self.open_button = ToolButton(FIF.DOWNLOAD, self._actions_host)
        self.open_button.setObjectName('replicaCardOpen')
        self.open_button.setFixedSize(px(36), px(32))
        self.open_button.setToolTip(tr('下载结果视频'))
        self.open_button.setEnabled(bool(
            (project.get('result_path') and Path(project['result_path']).is_file())
            or project.get('result_url')))
        self.open_button.clicked.connect(lambda: page.download_project_result(project))
        actions.addWidget(self.open_button)
        self.copy_button = ToolButton(FIF.COPY, self._actions_host)
        self.copy_button.setObjectName('replicaCardCopy')
        self.copy_button.setFixedSize(px(30), px(30))
        self.copy_button.setToolTip(tr('拷贝链接'))
        self.copy_button.setEnabled(bool(project.get('result_url') or project.get('result_path')))
        self.copy_button.clicked.connect(lambda: page.copy_project_result(project))
        self.copy_button.hide()
        archive_icon = getattr(FIF, 'ARCHIVE', FIF.FOLDER)
        if project.get('archived'):
            self.archive_button = ToolButton(FIF.RETURN, self._actions_host)
            self.archive_button.setObjectName('replicaCardRestore')
            self.archive_button.setToolTip(tr('恢复项目'))
            self.archive_button.clicked.connect(lambda: page.restore_project(project['id']))
        else:
            self.archive_button = ToolButton(archive_icon, self._actions_host)
            self.archive_button.setObjectName('replicaCardArchive')
            self.archive_button.setToolTip(tr('归档项目'))
            self.archive_button.clicked.connect(lambda: page.archive_project(project['id']))
        self.archive_button.setFixedSize(px(36), px(32))
        actions.addWidget(self.archive_button)
        self.delete_button = ToolButton(FIF.DELETE, self._actions_host)
        self.delete_button.setObjectName('replicaCardDelete')
        self.delete_button.setFixedSize(px(36), px(32))
        self.delete_button.setToolTip(tr('删除'))
        self.delete_button.setEnabled(project['id'] not in page._workers and project.get('status') not in {'uploading', 'submitting'})
        self.delete_button.clicked.connect(lambda: page.delete_project(project['id']))
        actions.addWidget(self.delete_button)
        self.actions_row = QHBoxLayout()
        self.actions_row.setContentsMargins(0, 0, 0, 0)
        self.actions_row.setSpacing(0)
        self.actions_row.addWidget(self._actions_host, 0, Qt.AlignLeft | Qt.AlignVCenter)
        self.actions_row.addStretch(1)
        layout.addLayout(self.actions_row)

        self._card_shadow = QGraphicsDropShadowEffect(self)
        self._card_shadow.setBlurRadius(px(14))
        self._card_shadow.setOffset(0, px(3))
        self._card_shadow.setColor(QColor(15, 23, 42, 14))
        self.setGraphicsEffect(self._card_shadow)

        # 已按 px() 设定尺寸，避免全局缩放再次缩放。
        self.setProperty('studioManagedScale', True)
        self.prompt_summary.setProperty('studioManagedScale', True)
        self.setMinimumHeight(px(224))
        self.setMaximumHeight(px(242))
        self._project_id = project['id']
        self._page = page
        self._selected = False

    def isChecked(self):
        return self._selected

    def setChecked(self, checked):
        """B1: UNSELECTED ⇄ SELECTED，只叠加描边/浅底，不动 _actions_host。"""
        checked = bool(checked)
        if checked == self._selected:
            return
        self._selected = checked
        # 同时写 selected 属性以兼容共用件不同版本的选择器命名。
        self.setProperty('selected', checked)
        apply_selected(self, checked)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        _paint_surface_highlight(painter, self.rect())
        painter.end()

    def enterEvent(self, event):
        self._card_shadow.setBlurRadius(px(26))
        self._card_shadow.setOffset(0, px(8))
        self._card_shadow.setColor(QColor(37, 99, 235, 34))
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._card_shadow.setBlurRadius(px(14))
        self._card_shadow.setOffset(0, px(3))
        self._card_shadow.setColor(QColor(15, 23, 42, 14))
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        # B1：单击切换选中态；进入编辑器改由「继续制作」或双击触发。
        if event.button() == Qt.LeftButton:
            self.setChecked(not self._selected)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._page.open_project(self._project_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ReplicaPage(QWidget):
    """Persistent project list and responsive editor sharing one native page."""

    history_changed = pyqtSignal()
    navigate_history = pyqtSignal()
    # This page owns video players, image previews and a long project list;
    # cross-fading it requires two expensive full-page grabs. Use an instant
    # native switch so navigation stays responsive on low-end Windows machines.
    instant_transition = True

    def __init__(self, config_manager, parent=None, repository=None, service=None):
        super().__init__(parent)
        self.setObjectName('replicaPage')
        self.config_manager = config_manager
        path = Path(config_manager.path).with_name('replica_projects.sqlite3')
        self.repository = repository or ReplicaRepository(path)
        self._catalog = {}
        self.service = service or ReplicaService(config_manager, self.repository)
        self.current_project_id = None
        self._loading = False
        self._closing = False
        self._workers = {}
        self.product_images = []
        self.reference_video_path = ''
        self._card_widgets = []
        self._image_widgets = []
        self._url_workers = []
        self._label_fits = []
        self._layout_mode = None
        self._layout_call = CoalescedCall(self, self._reflow, 80)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(350)
        self._save_timer.timeout.connect(self.save_project)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._poll_projects)
        self._initial_poll = QTimer(self)
        self._initial_poll.setSingleShot(True)
        self._initial_poll.timeout.connect(self._poll_projects)
        self.skill_registry = SkillRegistry(Path(config_manager.path).with_name('skills.json'))
        self._ensure_default_replica_skill()
        self._build_ui()
        self.refresh_catalog()
        self.refresh_projects()
        self.refresh_appearance()
        materials.register_theme_callback(self.refresh_appearance)
        register_retranslate(self)
        try:
            self.service.recover()
            self.refresh_projects()
        except Exception:
            self._warning(tr('项目恢复失败，请刷新后重试'))
        self._poll_timer.start()
        self._initial_poll.start(0)

    def _build_ui(self):
        body = scrollable_body(self)
        body.setContentsMargins(px(24), px(24), px(24), px(24))
        body.setSpacing(px(16))
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body_scroll.viewport().installEventFilter(self)
        from ..shell.page_header import PageHeader
        self.page_header = PageHeader(title=tr('爆款复刻'),
                                      caption=tr('导入参考视频和商品图片，选择模型生成复刻视频'))
        self.title_label = self.page_header.title_label
        self.caption_label = self.page_header.caption_label
        self.replicaTitle = self.page_header.title_label
        body.addWidget(self.page_header)
        self.new_button = PrimaryPushButton('+ ' + tr('新建复刻项目'), self.page_header)
        self.new_button.setObjectName('replicaNewProject')
        self.new_button.clicked.connect(self.new_project)
        self.page_header.add_action(self.new_button)
        self.message_label = QLabel(self)
        self.message_label.setObjectName('replicaMessage')
        self.message_label.setWordWrap(True)
        self.message_label.hide()
        body.addWidget(self.message_label)
        self.stack = _PageStack(self)
        self.stack.currentChanged.connect(self.stack.updateGeometry)
        self.stack.currentChanged.connect(self._sync_page_header)
        self.stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        body.addWidget(self.stack)
        self._build_list()
        self._build_editor()
        self._build_history()
        self._sync_page_header()
        body.addStretch(1)
        # R1：卡片正文 ≤72 字符宽；_WrappedLabelFit 管理的空态文案保持原样。
        for label in (self.caption_label, self.message_label, self.empty_label,
                      self.editor_banner_title, self.editor_banner_subtitle,
                      self.replica_goal_hint, self.video_hint, self.material_footer_hint,
                      self.prompt_count_label, self.prompt_limit_hint, self.model_hint,
                      self.reference_billing_hint, self.generate_hint, self.status_label, self.error_label,
                      self.task_id_label, self.result_hint):
            limit_body_text(label)

    def _build_history(self):
        self.history_page = QWidget(self)
        layout = QVBoxLayout(self.history_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(16))
        from ..shell.page_header import PageHeader
        self.history_header = PageHeader(
            title=tr('复刻任务历史'),
            caption=tr('查看所有项目的任务和生成记录，包含已归档项目。'),
            parent=self.history_page)
        self.history_title = self.history_header.title_label
        self.history_title.setObjectName('replicaHistoryTitle')
        self.history_subtitle = self.history_header.caption_label
        self.history_subtitle.setObjectName('replicaHistorySubtitle')
        layout.addWidget(self.history_header)
        self.history_back_button = PushButton(tr('返回项目'), self.history_page)
        self.history_back_button.clicked.connect(self.show_projects)
        back_icon = getattr(FIF, 'LEFT_ARROW', None)
        if back_icon is not None:
            self.history_back_button.setIcon(back_icon.icon())
        self.history_header.add_action(self.history_back_button)
        self.history_new_button = PrimaryPushButton(tr('新建复刻项目'), self.history_page)
        self.history_new_button.clicked.connect(self.new_project)
        self.history_header.add_action(self.history_new_button)
        self.history_tabs_panel = QFrame(self.history_page)
        self.history_tabs_panel.setObjectName('replicaHistoryTabsPanel')
        tabs_panel_layout = QHBoxLayout(self.history_tabs_panel)
        tabs_panel_layout.setContentsMargins(px(8), px(8), px(8), px(8))
        tabs_panel_layout.setSpacing(0)
        self.history_tabs = QTabBar(self.history_page)
        self.history_tabs.setObjectName('replicaHistoryTabs')
        self.history_tabs.setExpanding(True)
        self.history_tabs.setDrawBase(False)
        for label, key in (('全部', 'all'), ('进行中', 'active'), ('已完成', 'succeeded'),
                           ('失败', 'failed'), ('已取消', 'cancelled'), ('待核对', 'uncertain')):
            index = self.history_tabs.addTab(tr(label))
            self.history_tabs.setTabData(index, key)
        self.history_tabs.currentChanged.connect(self._refresh_history_page)
        tabs_panel_layout.addWidget(self.history_tabs)
        layout.addWidget(self.history_tabs_panel)
        controls = QHBoxLayout()
        controls.setSpacing(px(10))
        self.history_search = LineEdit(self.history_page)
        self.history_search.setObjectName('replicaHistorySearch')
        self.history_search.setPlaceholderText(tr('搜索项目名称或任务 ID'))
        self.history_search.setMinimumWidth(0)
        self.history_search.textChanged.connect(self._refresh_history_page)
        controls.addWidget(self.history_search, 1)
        self.history_refresh_button = PushButton(tr('刷新'), self.history_page)
        self.history_refresh_button.clicked.connect(self._refresh_history_page)
        controls.addWidget(self.history_refresh_button)
        layout.addLayout(controls)
        self.history_empty_label = QLabel(tr('还没有复刻历史'), self.history_page)
        self.history_empty_label.setWordWrap(True)
        self.history_empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.history_empty_label)
        self.history_list = QListWidget(self.history_page)
        self.history_list.setObjectName('replicaHistoryList')
        self.history_list.setMinimumWidth(0)
        self.history_list.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.history_list.setSpacing(px(10))
        self.history_list.itemClicked.connect(self._history_item_clicked)
        layout.addWidget(self.history_list, 1)
        self.stack.addWidget(self.history_page)

    def _sync_page_header(self, *_):
        if not hasattr(self, 'stack') or not hasattr(self, 'list_page'):
            return
        is_list = self.stack.currentWidget() is self.list_page
        self.page_header.setVisible(is_list)
        if hasattr(self, 'editor_header'):
            self.editor_header.setVisible(self.stack.currentWidget() is self.editor_page)
        if hasattr(self, 'history_header'):
            self.history_header.setVisible(self.stack.currentWidget() is self.history_page)
        self.new_button.setVisible(is_list)
        if hasattr(self, 'history_page'):
            self.stack._fit_height()

    def _begin_title_edit(self, event):
        if not self._can_edit_inputs():
            return
        self.editor_header_row.replaceWidget(self.editor_title_label, self.project_title_edit)
        self.project_title_edit.setText(self.editor_title_label.text())
        self.project_title_edit.show()
        self.project_title_edit.setFocus()
        self.project_title_edit.selectAll()

    def _finish_title_edit(self):
        if not self.project_title_edit.isVisible():
            return
        title = self.project_title_edit.text().strip() or tr('新建复刻项目')
        self.editor_title_label.setText(title)
        self.editor_header_row.replaceWidget(self.project_title_edit, self.editor_title_label)
        self.project_title_edit.hide()
        self.save_project()

    def _history_project_matches(self, project):
        search = self.history_search.text().strip().lower() if hasattr(self, 'history_search') else ''
        if search:
            haystack = ' '.join(str(project.get(key) or '') for key in
                                ('title', 'prompt', 'id', 'task_id', 'error')).lower()
            if search not in haystack:
                return False
        key = self.history_tabs.tabData(self.history_tabs.currentIndex()) if hasattr(self, 'history_tabs') else 'all'
        status = str(project.get('status') or '')
        if key == 'active':
            return status in {'draft', 'uploading', 'submitting', 'queued', 'processing', 'saving'}
        if key in {'succeeded', 'failed', 'cancelled', 'uncertain'}:
            return status == key
        return True

    def _history_message(self, project):
        value = project.get('error') or project.get('status_message') or project.get('message') or ''
        for _ in range(3):
            if isinstance(value, dict):
                value = next((value.get(key) for key in
                              ('message', 'detail', 'text', 'error', 'status_message')
                              if value.get(key)), '')
            elif isinstance(value, (list, tuple)):
                value = next((part for part in value if part), '')
            else:
                break
        message = str(value or '').strip()
        if message and not any(marker in message.casefold() for marker in
                                ('[circular]', '[object object]', 'object at 0x')):
            return _safe_error(message)
        status = str(project.get('status') or '')
        if status == 'succeeded':
            return tr('作业已完成')
        if status == 'cancelled':
            return tr('作业已取消')
        if status == 'uncertain':
            return tr('失联前的远端请求仍需核对')
        if status in _POLL_STATES:
            return tr('正在获取生成结果')
        return tr('暂无运行消息')

    @staticmethod
    def _elapsed_text(project):
        def parse(value):
            try:
                stamp = datetime.fromisoformat(str(value or '').replace('Z', '+00:00'))
                return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                return None
        created = parse(project.get('created_at'))
        updated = parse(project.get('updated_at'))
        if created is None:
            return '—'
        terminal = project.get('status') not in _POLL_STATES | {'uploading', 'submitting'}
        end = updated if terminal and updated else datetime.now(timezone.utc)
        seconds = max(0, int((end - created).total_seconds()))
        if seconds >= 3600:
            return f'{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}'
        return f'{seconds // 60}:{seconds % 60:02d}'

    def _history_card_widget(self, project, number=1):
        card = QFrame(self.history_list)
        card.setObjectName('replicaHistoryCard')
        card.setMinimumHeight(px(124))
        row = QHBoxLayout(card)
        row.setContentsMargins(px(12), px(8), px(12), px(8))
        row.setSpacing(px(10))

        serial = QLabel(str(number), card)
        serial.setObjectName('replicaHistorySerial')
        serial.setAlignment(Qt.AlignCenter)
        serial.setFixedWidth(px(24))
        row.addWidget(serial, 0, Qt.AlignVCenter)

        icon_frame = QFrame(card)
        icon_frame.setObjectName('replicaHistoryIconFrame')
        icon_frame.setFixedSize(px(64), px(64))
        icon_layout = QVBoxLayout(icon_frame)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon = IconWidget(FIF.MOVIE, icon_frame)
        icon.setObjectName('replicaHistoryMovieIcon')
        icon.setIcon(FIF.MOVIE.icon(color=QColor(materials.palette()['accent'])))
        icon.setFixedSize(px(28), px(28))
        icon_layout.addWidget(icon, 0, Qt.AlignCenter)
        row.addWidget(icon_frame, 0, Qt.AlignVCenter)

        body = QVBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(px(2))
        top = QHBoxLayout()
        top.setSpacing(px(8))
        stamp = QLabel(_display_timestamp(project.get('created_at') or project.get('updated_at') or ''), card)
        stamp.setObjectName('replicaHistoryTimestamp')
        top.addWidget(stamp, 0, Qt.AlignVCenter)
        model = QLabel(str(project.get('model') or 'default_seedance'), card)
        model.setObjectName('replicaHistoryModel')
        model.setToolTip(str(project.get('model') or ''))
        top.addWidget(model, 0, Qt.AlignVCenter)
        status = QLabel(_status_text(project.get('status')), card)
        status.setObjectName('replicaHistoryStatus')
        status.setProperty('statusTone', str(project.get('status') or 'uncertain'))
        top.addWidget(status, 0, Qt.AlignVCenter)
        top.addStretch(1)
        body.addLayout(top)

        title = QLabel(project.get('title') or tr('未命名的复刻项目'), card)
        title.setObjectName('replicaHistoryProjectTitle')
        title.setWordWrap(False)
        body.addWidget(title)
        meta = QLabel(f"{tr('ID')} · {project.get('id', '')}", card)
        meta.setObjectName('replicaHistoryTaskId')
        meta.setWordWrap(False)
        body.addWidget(meta)
        message_label = QLabel(self._history_message(project), card)
        message_label.setObjectName('replicaHistoryMessage')
        message_label.setWordWrap(False)
        message_label.setMaximumHeight(px(18))
        body.addWidget(message_label)
        updated_at = _display_clock(project.get('updated_at') or project.get('created_at') or '')
        details = QLabel(
            tr('已用时间 {elapsed}    后台更新于 {updated}').format(
                elapsed=self._elapsed_text(project), updated=updated_at), card)
        details.setObjectName('replicaHistoryDetails')
        body.addWidget(details)
        progress = max(0, min(100, int(float(project.get('last_progress') or 0))))
        bar = QProgressBar(card)
        bar.setObjectName('replicaHistoryProgress')
        bar.setRange(0, 100)
        bar.setValue(progress)
        bar.setTextVisible(False)
        bar.setFixedHeight(px(6))
        body.addWidget(bar)
        percent = QLabel(f'{progress}%', card)
        percent.setObjectName('replicaHistoryPercent')
        body.addWidget(percent)
        row.addLayout(body, 1)

        actions = QVBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(px(8))
        open_button = PrimaryPushButton(tr('打开复刻项目'), card)
        open_button.setObjectName('replicaHistoryOpen')
        open_button.clicked.connect(lambda: self.open_project(project['id']))
        actions.addWidget(open_button)
        log_button = PushButton(tr('运行日志'), card)
        log_button.setObjectName('replicaHistoryLog')
        log_button.clicked.connect(lambda: self.show_project_log(project))
        actions.addWidget(log_button)
        if project.get('archived'):
            restore = PushButton(tr('恢复项目'), card)
            restore.setObjectName('replicaHistoryRestore')
            restore.clicked.connect(lambda: self.restore_project(project['id']))
            actions.addWidget(restore)
        row.addLayout(actions, 0)
        return card

    def _refresh_history_page(self, *_):
        self.history_list.clear()
        try:
            all_projects = self.repository.list_projects(include_archived=True)
        except Exception as error:
            self._warning(_safe_error(error))
            all_projects = []
        projects = [project for project in all_projects if self._history_project_matches(project)]
        projects = sorted(projects, key=lambda project: str(project.get('updated_at') or ''), reverse=True)
        counts = {'all': 0, 'active': 0, 'succeeded': 0, 'failed': 0,
                  'cancelled': 0, 'uncertain': 0}
        for project in all_projects:
            counts['all'] += 1
            status = str(project.get('status') or '')
            if status in counts:
                counts[status] += 1
            if status in {'draft', 'uploading', 'submitting', 'queued', 'processing', 'saving'}:
                counts['active'] += 1
        self.history_counts = counts
        labels = {'all': '全部', 'active': '进行中', 'succeeded': '已完成',
                  'failed': '失败', 'cancelled': '已取消', 'uncertain': '待核对'}
        for index in range(self.history_tabs.count()):
            key = self.history_tabs.tabData(index)
            self.history_tabs.setTabText(index, tr(labels.get(key, key)) + f" {counts.get(key, 0)}")
        self.history_empty_label.setVisible(not projects)
        self.history_list.setVisible(bool(projects))
        for number, project in enumerate(projects, 1):
            item = QListWidgetItem('')
            item.setData(Qt.UserRole, project.get('id'))
            self.history_list.addItem(item)
            card = self._history_card_widget(project, number)
            self.history_list.setItemWidget(item, card)
            item.setSizeHint(QSize(0, max(px(124), card.sizeHint().height())))

    def _history_item_clicked(self, item):
        project_id = item.data(Qt.UserRole)
        if project_id:
            self.open_project(project_id)

    def _show_active_projects(self):
        self.show_projects()
        idx = self.status_filter.findData('active')
        if idx >= 0:
            self.status_filter.setCurrentIndex(idx)

    def _show_history_page(self):
        self.save_project()
        self._refresh_history_page()
        self.stack.setCurrentWidget(self.history_page)

    def _build_list(self):
        self.list_page = QWidget(self)
        layout = QVBoxLayout(self.list_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(16))
        layout.setAlignment(Qt.AlignTop)
        self.list_content = QWidget(self.list_page)
        self.list_content.setMinimumWidth(0)
        self.list_content.setMaximumWidth(QWIDGETSIZE_MAX)
        self.list_content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        content_layout = QVBoxLayout(self.list_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(px(16))
        controls = WrapLayout(spacing=px(10))
        self.search_edit = LineEdit(self.list_content)
        self.search_edit.setPlaceholderText(tr('搜索项目名称与创作要求'))
        self.search_edit.setMinimumWidth(0)
        self.search_edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.search_edit.textChanged.connect(self.refresh_projects)
        controls.addWidget(self.search_edit)
        self.status_filter = ComboBox(self.list_content)
        self.status_filter.addItem(tr('全部状态'), userData='')
        self.status_filter.addItem(tr('进行中的项目'), userData='active')
        for key in ('draft', 'queued', 'processing', 'succeeded', 'failed', 'uncertain', 'cancelled'):
            self.status_filter.addItem(_status_text(key), userData=key)
        fit_combo_width(self.status_filter)
        self.status_filter.setCurrentIndex(1)
        self.status_filter.currentIndexChanged.connect(self.refresh_projects)
        controls.addWidget(self.status_filter)
        self.refresh_button = PushButton(tr('刷新'), self.list_content)
        self.refresh_button.clicked.connect(self.refresh_projects)
        controls.addWidget(self.refresh_button)
        self.history_nav_button = PushButton(tr('历史'), self.list_content)
        self.history_nav_button.clicked.connect(self._show_history_page)
        self.history_nav_button.hide()
        content_layout.addLayout(controls)
        self.empty_label = QLabel(tr('新建后上传原片，系统会自动拆镜并给出结构模板。'), self.list_content)
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignCenter)
        content_layout.addWidget(self.empty_label)
        self.cards_host = QWidget(self.list_content)
        self.cards_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.cards_layout = WrapLayout(self.cards_host, spacing=px(16), card_width=315,
                                       max_columns=5, stretch_cards=False)
        self._cards_height = ContentHeight(self.cards_host)
        content_layout.addWidget(self.cards_host)
        list_wrapper = QWidget(self.list_page)
        list_wrapper.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        centering = QHBoxLayout(list_wrapper)
        centering.setContentsMargins(0, 0, 0, 0)
        centering.addStretch(1)
        centering.addWidget(self.list_content, 1000)
        centering.addStretch(1)
        layout.addWidget(list_wrapper)
        self.stack.addWidget(self.list_page)

    def _empty_state(self, icon, title, subtitle, parent, zone=False,
                     action_icon=None, action_slot=None, action_object_name=None):
        frame = _DropZone(parent) if zone else QFrame(parent)
        frame.setObjectName('replicaEmptyState')
        frame.setMinimumWidth(0)
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(px(12), px(12), px(12), px(12))
        layout.setSpacing(px(6))
        frame.title_source = title
        frame.subtitle_source = subtitle
        inner = EmptyStateWidget(
            icon, tr(title), tr(subtitle), '',
            parent=frame, icon_size=36,
            action_slot=action_slot)
        inner.icon_widget.setProperty('studioManagedScale', True)
        inner.setObjectName('replicaEmptyStateContent')
        frame.title_label = inner.title_label
        frame.subtitle_label = inner.caption_label
        font = frame.title_label.font()
        font.setBold(True)
        frame.title_label.setFont(font)
        frame.action_button = inner.action_button
        if frame.action_button is not None:
            frame.action_button.setObjectName(action_object_name or 'replicaEmptyAction')
            frame.action_button.setMinimumHeight(px(28))
            frame.action_button.setIcon((action_icon or FIF.ADD).icon())
        # 标题/说明都开了 wordWrap：按实际宽度兜住高度，避免窄列下折行后被裁。
        frame.label_fits = [_WrappedLabelFit(frame.title_label),
                            _WrappedLabelFit(frame.subtitle_label)]
        self._label_fits.extend(frame.label_fits)
        layout.addWidget(inner, 1)
        return frame

    def _update_material_empty_states(self):
        has_video = bool(getattr(self, 'reference_video_path', ''))
        has_images = bool(getattr(self, 'product_images', None))
        self.video_empty.setVisible(not has_video)
        self.reference_preview.setVisible(has_video)
        self.images_empty.setVisible(not has_images)
        self.images_host.setVisible(has_images)
        # 空态高度贴近原版，加入缩略图后按内容增高，避免裁切商品图。
        if has_images:
            self.images_box.setMinimumHeight(px(tokens.METRICS['DROPZONE_H']))
            self.images_box.setMaximumHeight(QWIDGETSIZE_MAX)
        else:
            self.images_box.setFixedHeight(px(tokens.METRICS['DROPZONE_H']))
        if hasattr(self, 'choose_video_button'):
            self.choose_video_button.setText(tr('更换') if has_video else tr('手动上传'))

    def _card(self, title, section_number=None, heading_note=None, section_label=None):
        frame = GlassSurface(self.editor_page, radius=16)
        frame.setObjectName('replicaCard')
        frame.setMinimumWidth(0)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(tokens.METRICS['CONTENT_INSET'], tokens.METRICS['CONTENT_INSET'],
                                  tokens.METRICS['CONTENT_INSET'], tokens.METRICS['CONTENT_INSET'])
        layout.setSpacing(px(12))
        label = QLabel(tr(title), frame)
        label.setObjectName('replicaSectionTitle')
        label.setWordWrap(True)
        if section_number:
            heading = QHBoxLayout()
            heading.setSpacing(px(8))
            number = QLabel(
                f"{tr(section_number)} · {tr(section_label or title)}", frame)
            number.setObjectName('replicaSectionNumber')
            heading.addWidget(number, 0, Qt.AlignVCenter)
            heading.addStretch(1)
            if heading_note is not None:
                note = QLabel(tr(heading_note), frame)
                note.setObjectName('replicaHeadingNote')
                note.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                note.setMinimumWidth(0)
                frame.heading_note_label = note
                heading.addWidget(note, 0, Qt.AlignRight | Qt.AlignBaseline)
            layout.addLayout(heading)
            layout.addWidget(label)
        else:
            layout.addWidget(label)
        return frame, layout, label

    def _build_editor(self):
        self.editor_page = QWidget(self)
        outer = QVBoxLayout(self.editor_page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(px(16))
        self.editor_header = QWidget(self.editor_page)
        self.editor_header.setObjectName('replicaEditorHeader')
        editor_header_layout = QVBoxLayout(self.editor_header)
        editor_header_layout.setContentsMargins(0, 0, 0, 0)
        editor_header_layout.setSpacing(px(2))
        header = QHBoxLayout()
        self.editor_header_row = header
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(px(8))
        self.back_button = PushButton(tr('返回项目'), self.editor_header)
        self.back_button.clicked.connect(self.show_projects)
        self.back_button.hide()
        self.editor_title_label = QLabel(tr('新建复刻项目'), self.editor_header)
        self.editor_title_label.setObjectName('replicaEditorVisibleTitle')
        self.editor_title_label.setWordWrap(False)
        self.editor_title_label.setMinimumWidth(0)
        self.editor_title_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.project_title_edit = LineEdit(self.editor_header)
        self.project_title_edit.setObjectName('replicaEditorTitle')
        self.project_title_edit.setPlaceholderText(tr('新建复刻项目'))
        self.project_title_edit.setMaxLength(120)
        self.project_title_edit.setMinimumWidth(0)
        self.project_title_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.project_title_edit.setFixedHeight(px(34))
        self.project_title_edit.textChanged.connect(self._schedule_save)
        self.project_title_edit.editingFinished.connect(self._finish_title_edit)
        self.editor_title_label.installEventFilter(self)
        self.project_title_edit.hide()
        header.addWidget(self.editor_title_label, 1)
        self.save_button = PushButton(tr('保存项目'), self.editor_header)
        self.save_button.clicked.connect(self.save_project)
        self.save_button.hide()
        self.history_button = PushButton(tr('历史任务'), self.editor_header)
        self.history_button.clicked.connect(self._open_history)
        header.addWidget(self.history_button)
        self.active_projects_button = PushButton(tr('进行中的项目'), self.editor_header)
        self.active_projects_button.clicked.connect(self._show_active_projects)
        header.insertWidget(1, self.active_projects_button)
        self.version_label = QLabel(f'v{APP_VERSION}', self.editor_header)
        self.version_label.setObjectName('replicaVersionLabel')
        self.version_label.hide()
        editor_header_layout.addLayout(header)
        self.editor_caption = QLabel(
            tr('导入参考视频与商品图片，生成复刻视频'), self.editor_header)
        self.editor_caption.setObjectName('replicaEditorCaption')
        editor_header_layout.addWidget(self.editor_caption)
        outer.addWidget(self.editor_header)

        self.processing_banner = QFrame(self.editor_page)
        self.processing_banner.setObjectName('replicaProcessingBanner')
        processing_layout = QVBoxLayout(self.processing_banner)
        processing_layout.setContentsMargins(px(14), px(10), px(14), px(10))
        processing_layout.setSpacing(px(8))
        processing_header = QHBoxLayout()
        self.processing_message_label = QLabel(self.processing_banner)
        self.processing_message_label.setObjectName('replicaProcessingMessage')
        self.processing_message_label.setWordWrap(True)
        processing_header.addWidget(self.processing_message_label, 1)
        self.check_status_button = PushButton(tr('检查运行状态'), self.processing_banner)
        self.check_status_button.setObjectName('replicaCheckStatus')
        self.check_status_button.clicked.connect(self.check_current_status)
        processing_header.addWidget(self.check_status_button)
        self.cancel_job_button = PushButton(tr('取消作业'), self.processing_banner)
        self.cancel_job_button.setObjectName('replicaCancelJob')
        self.cancel_job_button.clicked.connect(self.cancel_current_job)
        processing_header.addWidget(self.cancel_job_button)
        processing_layout.addLayout(processing_header)
        self.progress_bar = QProgressBar(self.processing_banner)
        self.progress_bar.setObjectName('replicaProcessingProgress')
        self.progress_bar.setRange(0, 100)
        processing_layout.addWidget(self.progress_bar)
        self.processing_percent_label = QLabel('0%', self.processing_banner)
        self.processing_percent_label.setObjectName('replicaProcessingPercent')
        self.processing_percent_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        processing_layout.addWidget(self.processing_percent_label)
        self.processing_banner.hide()
        outer.addWidget(self.processing_banner)
        self.editor_banner = QFrame(self.editor_page)
        self.editor_banner.setObjectName('replicaEditorBanner')
        banner_layout = QVBoxLayout(self.editor_banner)
        banner_layout.setContentsMargins(px(28), px(22), px(28), px(22))
        banner_layout.setSpacing(px(6))
        self.editor_banner_title = QLabel(tr('输入参考素材，快速复刻成片'), self.editor_banner)
        self.editor_banner_title.setObjectName('replicaBannerTitle')
        self.editor_banner_title.setWordWrap(True)
        banner_layout.addWidget(self.editor_banner_title)
        self.editor_banner_subtitle = QLabel(
            tr('使用参考视频的动作和镜头节奏，将原商品替换为你的商品图片。'),
            self.editor_banner)
        self.editor_banner_subtitle.setObjectName('replicaBannerSubtitle')
        self.editor_banner_subtitle.setWordWrap(True)
        banner_layout.addWidget(self.editor_banner_subtitle)
        outer.addWidget(self.editor_banner)
        self.replica_goal_card, goal_layout, self.replica_goal_title = self._card('一比一复刻目标')
        self.replica_goal_title.setObjectName('replicaGoalTitle')
        self.replica_goal_hint = QLabel(
            tr('商品外观参考商品图，镜头、动作与节奏参考视频。生成后可对照参考视频与生成预览检查商品外观和视频风格的一致性；一致程度以实际预览为准。无参考素材时显示占位画面，开始生成仍需参考视频与至少1张商品图。'),
            self.replica_goal_card,
        )
        self.replica_goal_hint.setObjectName('replicaGoalHint')
        self.replica_goal_hint.setWordWrap(True)
        goal_layout.addWidget(self.replica_goal_hint)
        outer.addWidget(self.replica_goal_card)
        self.replica_goal_card.hide()
        self.editor_columns = QBoxLayout(QBoxLayout.LeftToRight)
        self.editor_columns.setSpacing(px(16))
        self.left_column = QWidget(self.editor_page)
        left = QVBoxLayout(self.left_column)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(px(16))
        self.materials_card, material, self.materials_title = self._card(
            '参考素材', '01', heading_note='本地立即可用，远端自动同步',
            section_label=tr('素材'))
        self.materials_sync_label = self.materials_card.heading_note_label
        self.materials_sync_label.setObjectName('replicaMaterialsSync')
        self.material_columns = QBoxLayout(QBoxLayout.LeftToRight)
        self.material_columns.setSpacing(tokens.SPACE['md'])
        video_panel = QWidget(self.materials_card)
        video_panel.setMinimumWidth(0)
        video_panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        video_panel_layout = QVBoxLayout(video_panel)
        video_panel_layout.setContentsMargins(0, 0, 0, 0)
        video_panel_layout.setSpacing(tokens.SPACE['sm'])
        # A1: 两列同高表头；左列留空占位，避免右列多一行注记顶偏。
        self.video_header = QWidget(video_panel)
        self.video_header.setFixedHeight(tokens.METRICS['DROPZONE_HEADER_H'])
        video_header = QHBoxLayout(self.video_header)
        video_header.setContentsMargins(0, 0, 0, 0)
        video_header_spacer = QLabel(self.video_header)
        video_header_spacer.setFixedHeight(tokens.METRICS['DROPZONE_HEADER_H'])
        video_header.addWidget(video_header_spacer)
        video_panel_layout.addWidget(self.video_header)
        self.video_header.hide()
        self.video_drop = _DropZone(self.materials_card)
        self.video_drop.setObjectName('replicaDropZone')
        self.video_drop.setMinimumWidth(0)
        self.video_drop.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.video_drop.setFixedHeight(px(tokens.METRICS['DROPZONE_H']))
        video = QVBoxLayout(self.video_drop)
        video.setContentsMargins(0, 0, 0, tokens.METRICS['CONTENT_INSET'])
        video.setSpacing(tokens.SPACE['sm'])
        self.video_empty = self._empty_state(FIF.VIDEO, '参考视频', '导入爆款原视频', self.video_drop,
                                             action_icon=FIF.ADD, action_slot=self._choose_video,
                                             action_object_name='replicaVideoEmptyAction')
        video.addWidget(self.video_empty, 1)
        self.reference_preview = _AspectPreview('选择或拖入一个参考视频', self.video_drop)
        video.addWidget(self.reference_preview, 1)
        self.choose_video_button = PushButton(tr('手动上传'), self.video_drop)
        self.choose_video_button.setFixedHeight(tokens.METRICS['CONTROL_H'])
        self.choose_video_button.clicked.connect(self._choose_video)
        video.addWidget(self.choose_video_button, 0, Qt.AlignHCenter)
        self.video_drop.files_dropped.connect(self._accept_video)
        video_panel_layout.addWidget(self.video_drop)
        # A3: URL 行独立成一行，宿主与 dropzone 左右边对齐，高 CONTROL_H。
        self.video_url_row = QWidget(video_panel)
        self.video_url_row.setObjectName('replicaVideoUrlRow')
        self.video_url_row.setFixedHeight(tokens.METRICS['CONTROL_H'])
        video_url_row = QHBoxLayout(self.video_url_row)
        video_url_row.setContentsMargins(0, 0, 0, 0)
        video_url_row.setSpacing(tokens.SPACE['sm'])
        self.video_url_edit = LineEdit(self.video_url_row)
        self.video_url_edit.setPlaceholderText(tr('粘贴视频 URL'))
        self.video_url_edit.setFixedHeight(tokens.METRICS['CONTROL_H'])
        self.video_url_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.video_url_button = PushButton(tr('导入'), self.video_url_row)
        self.video_url_button.setFixedSize(tokens.METRICS['URL_BTN_W'], tokens.METRICS['CONTROL_H'])
        self.video_url_button.clicked.connect(self._import_video_url)
        self.video_url_row.setObjectName('replicaMaterialToolbar')
        video.removeWidget(self.choose_video_button)
        self.choose_video_button.setParent(self.video_url_row)
        video_url_row.addWidget(self.choose_video_button, 0)
        video_url_row.addWidget(self.video_url_edit, 1)
        video_url_row.addWidget(self.video_url_button, 0)
        video_panel_layout.addWidget(self.video_url_row)
        self.video_hint = QLabel(tr('视频单个最多200MB，超过48MB会自动压缩后上传。'), video_panel)
        self.video_hint.setWordWrap(True)
        video_panel_layout.addWidget(self.video_hint)
        self.video_hint.hide()
        image_panel = QWidget(self.materials_card)
        image_panel.setMinimumWidth(0)
        image_panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        image_panel_layout = QVBoxLayout(image_panel)
        image_panel_layout.setContentsMargins(0, 0, 0, 0)
        image_panel_layout.setSpacing(tokens.SPACE['sm'])
        self.image_header = QWidget(image_panel)
        self.image_header.setFixedHeight(tokens.METRICS['DROPZONE_HEADER_H'])
        image_header = QHBoxLayout(self.image_header)
        image_header.setContentsMargins(0, 0, 0, 0)
        self.product_label = QLabel(self.image_header)
        self.product_label.setObjectName('replicaProductCount')
        self.product_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.product_label.setMinimumWidth(0)
        image_header.addWidget(self.product_label)
        image_panel_layout.addWidget(self.image_header)
        self.image_header.hide()
        # A1: 图片侧统一盒体，空态与缩略图网格互斥，按钮固定在盒内距底 CONTENT_INSET。
        self.images_box = _DropZone(self.materials_card)
        self.images_box.setObjectName('replicaDropZone')
        self.images_box.setMinimumWidth(0)
        self.images_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.images_box.setFixedHeight(px(tokens.METRICS['DROPZONE_H']))
        images_box_layout = QVBoxLayout(self.images_box)
        images_box_layout.setContentsMargins(0, 0, 0, tokens.METRICS['CONTENT_INSET'])
        images_box_layout.setSpacing(tokens.SPACE['sm'])
        self.images_empty = self._empty_state(FIF.PHOTO, '商品图片', '导入需要替换的商品', self.images_box, zone=True,
                                              action_icon=FIF.ADD, action_slot=self._choose_images,
                                              action_object_name='replicaImagesEmptyAction')
        self.images_empty.files_dropped.connect(self.add_product_images)
        images_box_layout.addWidget(self.images_empty, 1)
        self.images_host = _DropZone(self.images_box)
        self.images_host.setObjectName('replicaImageGrid')
        self.images_host.setMinimumWidth(0)
        self.images_host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.images_layout = WrapLayout(self.images_host, spacing=px(10), card_width=150, max_columns=3)
        self._images_height = ContentHeight(self.images_host)
        self.images_host.files_dropped.connect(self.add_product_images)
        images_box_layout.addWidget(self.images_host, 1)
        self.images_box.files_dropped.connect(self.add_product_images)
        self.add_images_button = PushButton(tr('添加图片'), self.images_box)
        self.add_images_button.setFixedHeight(tokens.METRICS['CONTROL_H'])
        self.add_images_button.clicked.connect(self._choose_images)
        images_box_layout.addWidget(self.add_images_button, 0, Qt.AlignHCenter)
        image_panel_layout.addWidget(self.images_box)
        self.image_url_row = QWidget(image_panel)
        self.image_url_row.setObjectName('replicaImageUrlRow')
        self.image_url_row.setFixedHeight(tokens.METRICS['CONTROL_H'])
        image_url_row = QHBoxLayout(self.image_url_row)
        image_url_row.setContentsMargins(0, 0, 0, 0)
        image_url_row.setSpacing(tokens.SPACE['sm'])
        self.images_url_edit = LineEdit(self.image_url_row)
        self.images_url_edit.setPlaceholderText(tr('粘贴图片 URL'))
        self.images_url_edit.setFixedHeight(tokens.METRICS['CONTROL_H'])
        self.images_url_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.images_url_button = PushButton(tr('导入'), self.image_url_row)
        self.images_url_button.setFixedSize(tokens.METRICS['URL_BTN_W'], tokens.METRICS['CONTROL_H'])
        self.images_url_button.clicked.connect(self._import_image_url)
        self.image_url_row.setObjectName('replicaMaterialToolbar')
        images_box_layout.removeWidget(self.add_images_button)
        self.add_images_button.setParent(self.image_url_row)
        self.product_label.setParent(self.image_url_row)
        self.product_label.setFixedWidth(px(68))
        image_url_row.addWidget(self.product_label, 0)
        image_url_row.addWidget(self.add_images_button, 0)
        image_url_row.addWidget(self.images_url_edit, 1)
        image_url_row.addWidget(self.images_url_button, 0)
        image_panel_layout.addWidget(self.image_url_row)
        self._update_material_empty_states()
        # 两列必须顶边对齐：不依赖 sizeHint 分配，显式 AlignTop。
        self.material_columns.addWidget(video_panel, 1, Qt.AlignTop)
        self.material_columns.addWidget(image_panel, 1, Qt.AlignTop)
        material.addLayout(self.material_columns)
        self.material_footer_hint = QLabel(tr('提交时自动同步图床，然后通过当前客户端网关生成。'), self.materials_card)
        self.material_footer_hint.setObjectName('replicaMaterialFooterHint')
        self.material_footer_hint.setWordWrap(True)
        self.material_footer_hint.setMinimumWidth(0)
        # 原版：同步说明在 01·素材 标题右上方；footer 只留提交时自动同步提示。
        materials_footer = QHBoxLayout()
        materials_footer.setContentsMargins(0, 0, 0, 0)
        materials_footer.setSpacing(tokens.METRICS['CONTENT_INSET'])
        materials_footer.addWidget(self.material_footer_hint, 1, Qt.AlignVCenter)
        material.addLayout(materials_footer)
        left.addWidget(self.materials_card)
        self.prompt_card, prompt, self.prompt_title = self._card(
            '复刻要求', '02', heading_note='字幕和声音可按提示词自由处理',
            section_label=tr('指令'))
        self.prompt_hint_label = self.prompt_card.heading_note_label
        self.prompt_edit = QPlainTextEdit(self.prompt_card)
        self.prompt_edit.setObjectName('replicaPrompt')
        self.prompt_edit.setPlaceholderText(tr('例如：保持参考视频的动作、镜头和节奏，将原商品全部替换为参考商品；禁止原商品出现在尾帧、边缘、遮挡区域、反射和残影中。'))
        self.prompt_edit.setFixedHeight(px(96))
        self.prompt_edit.textChanged.connect(self._prompt_changed)
        prompt.addWidget(self.prompt_edit)
        self.prompt_count_label = QLabel(self.prompt_card)
        self.prompt_count_label.setWordWrap(True)
        prompt.addWidget(self.prompt_count_label)
        self.prompt_count_label.hide()
        self.prompt_limit_hint = QLabel(self.prompt_card)
        self.prompt_limit_hint.setWordWrap(True)
        prompt.addWidget(self.prompt_limit_hint)
        self.prompt_limit_hint.hide()
        self.notes_edit = QPlainTextEdit(self.prompt_card)
        self.notes_edit.setPlaceholderText(tr('项目备注（可选）'))
        self.notes_edit.setFixedHeight(px(70))
        self.notes_edit.textChanged.connect(self._schedule_save)
        prompt.addWidget(self.notes_edit)
        self.notes_edit.hide()
        self.language_combo = ComboBox(self.prompt_card)
        self.language_combo.addItem(tr('中文（简体）'), userData='zh-CN')
        self.language_combo.addItem('English', userData='en-US')
        self.language_combo.currentIndexChanged.connect(self._schedule_save)
        prompt.addWidget(self.language_combo)
        self.language_combo.hide()
        # 参数行（模型/版本/画幅/时长/分辨率/开始生成）改为显示在指令卡内，紧跟语言选择之后；
        # 独立的 parameters_card 仍会创建并保留其控件，仅隐藏不再单独展示，避免破坏既有测试依赖。
        self.parameters_card, parameters, self.parameters_title = self._card('模型与参数')
        self.parameter_layout = WrapLayout(spacing=px(4))
        self.model_field = self._parameter_host('模型')
        self.model_combo = ModelComboBox(self.model_field)
        self.model_combo.setFixedHeight(px(33))
        self.model_combo.setMinimumWidth(px(116))
        self.model_combo.setFixedWidth(px(112))
        self.model_combo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.model_field.setFixedWidth(px(112))
        self.model_combo.currentIndexChanged.connect(self._model_changed)
        self.model_field.layout().addWidget(self.model_combo)
        self.version_field = self._parameter_host(tr('模型版本'))
        self.version_field.setFixedWidth(px(150))
        self.version_value = QLabel(f'v{APP_VERSION}', self.version_field)
        self.version_value.setObjectName('replicaVersionValue')
        self.version_value.setWordWrap(False)
        self.version_value.setMinimumWidth(0)
        self.version_value.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.version_success_label = QLabel(tr('成功率 —'), self.version_field)
        self.version_success_label.setObjectName('replicaSuccessRate')
        version_row = QWidget(self.version_field)
        version_row_layout = QHBoxLayout(version_row)
        version_row_layout.setContentsMargins(0, 0, 0, 0)
        version_row_layout.setSpacing(px(6))
        version_row_layout.addWidget(self.version_value, 1)
        version_row_layout.addWidget(self.version_success_label, 0)
        self.version_success_label.setToolTip(tr('暂无本地完成记录'))
        # 规范里的 version_combo 即本页只读“版本/已选模型 id”控件；保持原功能不变。
        self.version_combo = self.version_value
        self.version_field.layout().addWidget(version_row)
        self.ratio_combo = self._parameter_combo('画幅', parameters)
        self.duration_combo = self._parameter_combo('时长', parameters)
        self.resolution_combo = self._parameter_combo('分辨率', parameters)
        self.duration_combo.currentIndexChanged.connect(self._duration_changed)
        self.parameter_capsule = QFrame(self.prompt_card)
        self.parameter_capsule.setObjectName('replicaParameterCapsule')
        capsule_layout = QHBoxLayout(self.parameter_capsule)
        capsule_layout.setContentsMargins(px(6), 0, px(6), 0)
        capsule_layout.setSpacing(px(2))
        for index, (host, combo, width) in enumerate((
                (self.ratio_combo.parentWidget(), self.ratio_combo, 80),
                (self.duration_combo.parentWidget(), self.duration_combo, 56),
                (self.resolution_combo.parentWidget(), self.resolution_combo, 80))):
            self.parameter_layout.removeWidget(host)
            host.hide()
            host.layout().removeWidget(combo)
            combo.setParent(self.parameter_capsule)
            combo.setMinimumWidth(px(width))
            combo.setFixedWidth(px(width))
            combo.setFixedHeight(px(33))
            capsule_layout.addWidget(combo)
            if index < 2:
                separator = QLabel('·', self.parameter_capsule)
                separator.setObjectName('replicaParameterSeparator')
                capsule_layout.addWidget(separator)
        self.parameter_layout.addWidget(self.parameter_capsule)

        self.generation_action = GlassActionBar(self.parameters_card)
        self.generation_action.setMinimumWidth(0)
        self.generation_action.setFixedHeight(self._parameter_host_height())
        self.generation_action.setFixedWidth(px(160))
        self.generation_action.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        generation_action_layout = QVBoxLayout(self.generation_action)
        generation_action_layout.setContentsMargins(px(10), px(8), px(10), px(8))
        self.parameter_layout.addWidget(self.generation_action)
        generation_item = self.parameter_layout.takeAt(self.parameter_layout.count() - 1)
        self.parameter_layout.items.insert(0, generation_item)
        self.parameter_layout.invalidate()
        self.generate_button = GlassPrimaryButton(tr('开始生成复刻'), self.generation_action)
        self.generate_button.setObjectName('replicaGenerateBtn')
        self.generate_button.setFixedHeight(px(34))
        self.generate_button.clicked.connect(self.submit_generation)
        generation_action_layout.addWidget(self.generate_button)
        self.model_hint = QLabel(self.prompt_card)
        self.model_hint.setWordWrap(True)
        prompt.addWidget(self.model_hint)
        self.reference_billing_hint = QLabel(tr('参考视频时长按秒额外计费'), self.prompt_card)
        self.reference_billing_hint.setObjectName('replicaReferenceBillingHint')
        self.reference_billing_hint.setWordWrap(True)
        self.reference_billing_hint.hide()
        prompt.addWidget(self.reference_billing_hint)
        self.generate_hint = QLabel(self.prompt_card)
        self.generate_hint.setObjectName('replicaGenerateHint')
        self.generate_hint.setWordWrap(True)
        self.generate_hint.hide()
        prompt.addWidget(self.generate_hint)
        prompt.addLayout(self.parameter_layout)
        self.parameters_card.hide()
        left.addWidget(self.prompt_card)
        self.right_column = QWidget(self.editor_page)
        right = QVBoxLayout(self.right_column)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(px(16))
        self.result_card, result, self.result_title = self._card(
            '生成预览', '03', section_label=tr('结果'))
        self.result_preview = _AspectPreview(
            '生成结果会显示在这里\n提交后可在此预览视频', self.result_card)
        self.result_preview.setStyleSheet('QFrame#replicaPreview {border-style:dashed;}')
        # 预览占位两行文案同样按宽度兜高度（预览高度是固定的，只补下限不撑高）。
        self._label_fits.append(_WrappedLabelFit(self.result_preview.empty))
        self.result_empty = self._empty_state(FIF.PLAY, '生成结果会显示在这里', '提交后可在此预览视频', self.result_card,
                                              action_icon=FIF.PLAY, action_slot=self.submit_generation,
                                              action_object_name='replicaResultEmptyAction')
        # 原版结果预览占位是白底虚线框；素材拖放区才是浅灰实底。
        self.result_empty.setProperty('resultPreviewCue', True)
        result.addWidget(self.result_empty)
        self.result_preview.hide()
        result.addWidget(self.result_preview)
        self.status_label = QLabel(self.result_card)
        self.status_label.setWordWrap(True)
        result.addWidget(self.status_label)
        self.result_progress_group = QWidget(self.result_card)
        progress_group_layout = QVBoxLayout(self.result_progress_group)
        progress_group_layout.setContentsMargins(0, 0, 0, 0)
        progress_group_layout.setSpacing(px(8))
        self.error_label = QLabel(self.result_progress_group)
        self.error_label.setWordWrap(True)
        progress_group_layout.addWidget(self.error_label)
        self.task_id_label = QLabel(self.result_progress_group)
        self.task_id_label.setWordWrap(True)
        self.task_id_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.task_id_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        progress_group_layout.addWidget(self.task_id_label)
        self.result_hint = QLabel(tr('结果会自动保存到项目目录，可打开文件或复制结果链接。'), self.result_progress_group)
        self.result_hint.setWordWrap(True)
        progress_group_layout.addWidget(self.result_hint)
        result_actions = WrapLayout(spacing=px(8))
        self.open_file_button = PushButton(tr('打开文件'), self.result_progress_group)
        self.open_file_button.clicked.connect(lambda: self.open_result())
        result_actions.addWidget(self.open_file_button)
        self.copy_link_button = PushButton(tr('复制链接'), self.result_progress_group)
        self.copy_link_button.clicked.connect(self.copy_result_link)
        result_actions.addWidget(self.copy_link_button)
        progress_group_layout.addLayout(result_actions)
        result.addWidget(self.result_progress_group)
        self.result_progress_group.hide()
        self.cost_label = QLabel(self.result_card)
        self.cost_label.setObjectName('replicaCostHint')
        self._update_cost_label(None)
        result.addWidget(self.cost_label)

        self.result_empty.setMinimumHeight(px(292))
        self.result_empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.workflow_card, workflow, self.workflow_title = self._card('WORKFLOW 三步完成复刻')
        self.workflow_card.setObjectName('replicaWorkflowCard')
        self.workflow_title.setObjectName('replicaWorkflowTitle')
        self.workflow_title.setWordWrap(False)
        workflow.removeWidget(self.workflow_title)
        workflow_heading = QHBoxLayout()
        workflow_heading.setSpacing(px(8))
        workflow_heading.addWidget(self.workflow_title)
        workflow_heading.addStretch(1)
        self.workflow_model_badge = QLabel(self.workflow_card)
        self.workflow_model_badge.setObjectName('replicaWorkflowModelBadge')
        workflow_heading.addWidget(self.workflow_model_badge)
        workflow.insertLayout(0, workflow_heading)
        self._update_workflow_model_badge()
        self.workflow_steps = []
        workflow_steps_layout = WrapLayout(spacing=px(8), card_width=160, max_columns=3)
        for number, text, subtitle in (
            ('01', '准备素材', '参考视频 + 商品图片'),
            ('02', '描述复刻', '动作、镜头与替换要求'),
            ('03', '生成预览', '同步图床后生成视频'),
        ):
            step = QFrame(self.workflow_card)
            step.setObjectName('replicaWorkflowStep')
            step.setMinimumWidth(0)
            step.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            step_layout = QVBoxLayout(step)
            step_layout.setContentsMargins(px(10), px(10), px(10), px(10))
            step_layout.setSpacing(px(4))
            number_label = QLabel(number, step)
            number_label.setObjectName('replicaWorkflowNumber')
            step_layout.addWidget(number_label)
            text_label = QLabel(text, step)
            text_label.setWordWrap(True)
            step_layout.addWidget(text_label)
            subtitle_label = QLabel(subtitle, step)
            subtitle_label.setObjectName('replicaWorkflowSubtitle')
            subtitle_label.setWordWrap(True)
            step_layout.addWidget(subtitle_label)
            workflow_steps_layout.addWidget(step)
            self.workflow_steps.append(step)
        workflow.addLayout(workflow_steps_layout)
        self.workflow_card.setParent(self.result_card)
        result.addWidget(self.workflow_card)
        right.addWidget(self.result_card)
        right.addStretch(1)
        self.editor_columns.addWidget(self.left_column, 57)
        self.editor_columns.addWidget(self.right_column, 43)
        outer.addLayout(self.editor_columns)
        outer.addWidget(self.parameters_card)
        self.stack.addWidget(self.editor_page)
        # A2: 空态里保留四件套的 action 节点（供读屏/既有测试），但文案与独立入口
        # 区分并隐藏，避免「手动上传 / 添加图片」出现两个可点击入口。
        for empty, action_text in (
            (self.video_empty, '选择本地视频'),
            (self.images_empty, '选择本地图片'),
            (self.result_empty, '提交复刻'),
        ):
            if empty.action_button is not None:
                empty.action_button.setText(tr(action_text))
                empty.action_button.setToolTip(tr(action_text))
                empty.action_button.hide()

    @staticmethod
    def _parameter_host_height():
        """参数行固定高度：字体/样式注入不得改变 WrapLayout 的行中心。"""
        return (tokens.METRICS['TITLE_ROW_H'] + tokens.METRICS['CONTROL_H']
                + tokens.SPACE['sm'])

    def _parameter_host(self, label):
        host = QWidget(self.parameters_card)
        host.setMinimumWidth(0)
        host.setFixedHeight(self._parameter_host_height())
        host.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        column = QVBoxLayout(host)
        column.setContentsMargins(0, 0, 0, 0)
        title = QLabel(tr(label) if label else '', host)
        title.setProperty('replicaSourceText', label)
        column.addWidget(title)
        self.parameter_layout.addWidget(host)
        return host

    def _parameter_combo(self, label, layout):
        host = self._parameter_host(label)
        column = host.layout()
        combo = ComboBox(host)
        # 小字体污染会把普通下拉 sizeHint 压窄到不该一行容纳的宽度；
        # 用列类型最小宽 token 钉住下限，换行决策只受布局宽度影响。
        combo.setMinimumWidth(tokens.METRICS['COL_TYPE_MIN'])
        combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        combo.currentIndexChanged.connect(self._schedule_save)
        column.addWidget(combo)
        return combo

    def set_catalog(self, snapshot):
        selected = self.model_combo.currentText()
        loading = self._loading
        self._loading = True
        self._catalog = dict(getattr(snapshot, 'models', snapshot) or {})
        self.service.catalog = self._catalog
        if self.current_project_id:
            project = self.repository.get(self.current_project_id) or {}
            locked = project.get('task_id') or project.get('status') not in {'draft', 'failed'}
            # 占位项（index 0、data ''）是用户显式「未选模型」，目录刷新时不能悄悄恢复旧模型；
            # 只有没有可选项（index<0，如首次加载/旧 wan-3.0 分支）或项目已锁定才回退到项目保存值。
            if locked or self.model_combo.currentIndex() < 0:
                selected = project.get('model') or selected
        self._set_model_choices(selected)
        self._model_changed()
        self._loading = loading

    def _set_model_choices(self, selected):
        removed = str(selected or '').strip().casefold() == 'wan-3.0'
        records = replica_model_records(self._catalog)
        # 爆款复刻不替用户默认挑模型：目录非空时提供占位项，未显式选择即停在占位项；
        # 目录为空时保持 0 项，由提示文案引导先同步模型目录。
        placeholder = '请选择模型' if records else ''
        self.model_combo.set_models(records, selected,
                                    keep_missing=bool(selected and self.current_project_id and not removed),
                                    plain=True, placeholder=placeholder)
        if removed:
            blocker = QSignalBlocker(self.model_combo)
            self.model_combo.setCurrentIndex(-1)
            self.model_combo.setText(tr('请选择模型'))
            self.model_combo.setToolTip('')
            del blocker

    def refresh_catalog(self, *_):
        try:
            controller = getattr(self.config_manager, 'model_catalog_controller', None)
            self.set_catalog(catalog_snapshot(self.config_manager, 'video') if controller is not None else {})
        except Exception:
            self.set_catalog({})

    def _model_changed(self, *_):
        model = self.model_combo.currentText().strip()
        # A4: 选中 id 全文进 tooltip，显示走 ElideRight，禁止缩字号掩盖截断。
        version_text = model or '—'
        self.version_value.setToolTip(version_text)
        # 显示宽度夹在 [COMBO_MIN_W, COMBO_MIN_W_MODEL]，长 id 只进 tooltip；
        # 不让 elide 后的文本把整列最小宽撑到视口之外。
        available = min(max(tokens.METRICS['COMBO_MIN_W'], self.version_value.width()),
                        tokens.METRICS['COMBO_MIN_W_MODEL'])
        self.version_value.setText(QFontMetrics(self.version_value.font()).elidedText(
            version_text, Qt.ElideRight, available))
        rate, rate_detail = self._local_success_rate(model)
        self.version_success_label.setText(tr('成功率 {rate}').format(rate=rate))
        self.version_success_label.setToolTip(rate_detail)
        project = self.repository.get(self.current_project_id) if self.current_project_id else None
        locked = project and (project.get('task_id') or project.get('status') not in {'draft', 'failed'})
        if model:
            caps = capabilities_for(model, self._catalog)
            ratios = (project['ratio'],) if locked else caps.get('ratios', ())
            durations = (project['duration'],) if locked else caps.get('durations', ())
            default_duration = caps.get('default_duration')
            resolutions = (project['resolution'],) if locked else caps.get('resolutions', ())
        else:
            # 未选模型时不套用 capabilities_for('') 的兜底结果，避免把空模型
            # 误当成某个已确认协议去填参数；已提交快照仍按项目保存值回显。
            caps = {}
            ratios = (project['ratio'],) if locked else ()
            durations = (project['duration'],) if locked else ()
            default_duration = None
            resolutions = (project['resolution'],) if locked else ()
        ratio_fallback = (project or {}).get('ratio') or '16:9'
        duration_fallback = (project or {}).get('duration') or 5
        resolution_fallback = str((project or {}).get('resolution') or '480p').upper()
        self._fill_combo(self.ratio_combo, ratios, '9:16', empty_text=ratio_fallback)
        self._fill_combo(self.duration_combo, durations, default_duration, suffix='s',
                         empty_text=f'{duration_fallback}s')
        self._fill_combo(self.resolution_combo, resolutions, empty_text=resolution_fallback)
        for index in range(self.resolution_combo.count()):
            value = self.resolution_combo.itemData(index)
            if value is not None:
                self.resolution_combo.setItemText(index, str(value).upper())
        if model:
            self.model_hint.setText(tr('仅显示支持视频参考的可用模型。') if replica_models(self._catalog)
                                    else tr('暂无支持视频参考的可用模型，请先到设置同步模型目录。'))
            if not caps.get('enabled', False):
                self.model_hint.setText(_safe_error(caps.get('reason') or tr('该模型暂不可提交，请同步模型目录。')))
        elif project and str(project.get('model') or '').strip().casefold() == 'wan-3.0':
            self.model_hint.setText(tr('该模型已不再支持，请重新选择模型'))
        elif not replica_models(self._catalog):
            self.model_hint.setText(tr('暂无支持视频参考的可用模型，请先到设置同步模型目录。'))
        else:
            self.model_hint.setText(tr('请先选择复刻模型'))
        self.model_hint.setVisible(self.model_hint.text().strip() != tr('请先选择复刻模型'))
        self.reference_billing_hint.setText(tr('参考视频时长按秒额外计费'))
        self.reference_billing_hint.setVisible(bool(model and caps.get('reference_sum_billing')))
        self._prompt_changed()
        self._update_editable()
        self._update_workflow_model_badge()

    def _local_success_rate(self, model):
        if not model:
            return '—', tr('选择模型后显示本地任务成功率')
        try:
            projects = self.repository.list_projects(include_archived=True)
        except Exception:
            return '—', tr('无法读取本地任务记录')
        matching = [project for project in projects
                    if str(project.get('model') or '').casefold() == model.casefold()
                    and project.get('status') in {'succeeded', 'failed'}]
        if not matching:
            return '—', tr('暂无本地完成记录')
        successes = sum(project.get('status') == 'succeeded' for project in matching)
        percentage = successes * 100.0 / len(matching)
        rate = f'{percentage:.1f}%'
        detail = tr('基于本地 {total} 个已完成任务，其中成功 {successes} 个').format(
            total=len(matching), successes=successes)
        return rate, detail

    def _update_workflow_model_badge(self):
        text = self.model_combo.currentText().strip() or tr('尚未选择模型')
        # 长模型 id 用 ElideRight + tooltip，避免把右列最小宽顶到视口之外（I3）。
        self.workflow_model_badge.setMinimumWidth(0)
        self.workflow_model_badge.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.workflow_model_badge.setToolTip(text)
        self.workflow_model_badge.setText(QFontMetrics(self.workflow_model_badge.font()).elidedText(
            text, Qt.ElideRight, tokens.METRICS['COMBO_MIN_W_MODEL']))

    def _ensure_default_replica_skill(self):
        try:
            if any(skill.id == 'replica-hypit' for skill in self.skill_registry.list_skills()):
                return
            source = Path(__file__).resolve().parents[2] / 'skills' / 'replica-hypit' / 'SKILL.md'
            if source.is_file():
                self.skill_registry.import_skill_md_file(source, skill_id='replica-hypit')
        except (OSError, SkillRegistryError, ValueError):
            pass

    def _update_workflow_highlight(self):
        steps = getattr(self, 'workflow_steps', None)
        if not steps:
            return
        project = self.repository.get(self.current_project_id) if self.current_project_id else None
        has_video = bool(getattr(self, 'reference_video_path', ''))
        has_images = bool(getattr(self, 'product_images', None))
        prompt = self.prompt_edit.toPlainText().strip() if hasattr(self, 'prompt_edit') else ''
        model = self.model_combo.currentText().strip() if hasattr(self, 'model_combo') else ''
        submitted = bool(project and (project.get('task_id') or project.get('result_path')))
        if not has_video or not has_images:
            active_index = 0
        elif not prompt or not model:
            active_index = 1
        elif submitted:
            active_index = 2
        else:
            active_index = 0
        for index, step in enumerate(steps):
            step.setObjectName('replicaWorkflowStepActive' if index == active_index else 'replicaWorkflowStep')
            step.style().unpolish(step)
            step.style().polish(step)

    @staticmethod
    def _fill_combo(combo, values, preferred=None, suffix='', empty_text=''):
        previous = combo.currentData()
        blocker = QSignalBlocker(combo)
        combo.clear()
        for value in values:
            suffix_text = (suffix if suffix == 's' else f' {suffix}') if suffix else ''
            combo.addItem(str(value) + suffix_text, userData=value)
        index = combo.findData(previous)
        if index < 0:
            index = combo.findData(preferred)
        combo.setCurrentIndex(max(0, index) if combo.count() else -1)
        # 无选项（未选模型）时显示占位提示，避免三个下拉成为空白控件；
        # 有可选项时清空占位。语言切换会经 _model_changed 重建并同步翻译。
        if combo.count():
            # qfluentwidgets 的 setPlaceholderText 在 currentIndex()==0 时会把显示文本
            # 一并清空，这里只清内部占位字段，不动当前选中项文本。
            if hasattr(combo, '_placeholderText'):
                combo._placeholderText = ''
            else:
                combo.setPlaceholderText('')
        else:
            combo.setPlaceholderText(empty_text or tr('选择模型后可选'))
        del blocker

    def new_project(self):
        self.save_project()
        project = self.repository.create(title=tr('新建复刻项目'), language='zh-CN')
        self.history_changed.emit()
        self.open_project(project['id'])

    def open_project(self, project_id):
        self.save_project()
        project = self.repository.get(project_id)
        if not project:
            self._warning(tr('项目不存在，请刷新列表'))
            return
        self.current_project_id = project_id
        self._loading = True
        self.message_label.hide()
        self.project_title_edit.setText(project.get('title') or '')
        self.editor_title_label.setText(project.get('title') or tr('新建复刻项目'))
        self.product_images = list(project.get('product_images') or [])
        self.reference_video_path = str(project.get('reference_video_path') or '')
        self.reference_preview.set_path(self.reference_video_path)
        self._update_material_empty_states()
        self.prompt_edit.setPlainText(project.get('prompt') or '')
        self.notes_edit.setPlainText(project.get('notes') or '')
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(project.get('language') or 'zh-CN')))
        # 新项目/未保存模型的项目不继承上一个项目的下拉选择，停在占位项。
        selected = project.get('model') or ''
        self._set_model_choices(selected)
        self._model_changed()
        for combo, key in ((self.ratio_combo, 'ratio'), (self.duration_combo, 'duration'), (self.resolution_combo, 'resolution')):
            index = combo.findData(project.get(key))
            if index >= 0:
                combo.setCurrentIndex(index)
        self._model_changed()
        self._rebuild_images()
        self._render_result(project)
        self._loading = False
        self.stack.setCurrentWidget(self.editor_page)
        self._update_editable()
        self._prompt_changed()
        self._layout_call.schedule()
        self.body_scroll.verticalScrollBar().setValue(0)

    def _editor_values(self):
        project = self.repository.get(self.current_project_id) or {}
        return dict(title=self.project_title_edit.text().strip() or tr('未命名复刻项目'),
                    reference_video_path=self.reference_video_path, product_images=list(self.product_images),
                    prompt=self.prompt_edit.toPlainText(), notes=self.notes_edit.toPlainText(),
                    model=self.model_combo.currentText().strip(),
                    ratio=self.ratio_combo.currentData() or project.get('ratio', '9:16'),
                    duration=self.duration_combo.currentData() or project.get('duration', 5),
                    resolution=self.resolution_combo.currentData() or project.get('resolution', '720p'),
                    language=self.language_combo.currentData() or 'zh-CN')

    def _schedule_save(self, *_):
        if not self._loading and self.current_project_id and not self._closing:
            self._save_timer.start()

    def _open_history(self):
        # 先保存当前项目，再进入此页内的复刻任务历史视图。
        self.save_project()
        self._show_history_page()

    def save_project(self):
        self._save_timer.stop()
        if self._loading or not self.current_project_id:
            return
        project = self.repository.get(self.current_project_id)
        if not project:
            return
        values = self._editor_values()
        if not values.get('model') and project.get('model'):
            # 区分两种“空”：用户显式选中占位项（index 0、data ''）= 清空模型并写库；
            # 无可选项（旧已下架 wan-3.0 的 index -1，或模型目录为空）保留旧模型快照。
            placeholder_selected = (self.model_combo.currentIndex() == 0
                                    and self.model_combo.currentData() == '')
            if not placeholder_selected:
                values.pop('model', None)
        if project.get('task_id') or project.get('status') not in {'draft', 'failed'}:
            return
        try:
            self.repository.update(self.current_project_id, **values)
            if any(project.get(key) != value for key, value in values.items()):
                self.history_changed.emit()
        except Exception as error:
            self._warning(_safe_error(error))

    def show_projects(self):
        self.save_project()
        self.reference_preview.stop()
        self.result_preview.stop()
        self.current_project_id = None
        self.stack.setCurrentWidget(self.list_page)
        self.refresh_projects()
        self.body_scroll.verticalScrollBar().setValue(0)

    def refresh_projects(self, *_):
        for widget in self._card_widgets:
            widget.hide()
            self.cards_layout.removeWidget(widget)
            widget.deleteLater()
        self._card_widgets = []
        try:
            selected_status = self.status_filter.currentData() or None
            query = dict(search=self.search_edit.text().strip(),
                         status=None if selected_status == 'active' else selected_status)
            try:
                projects = self.repository.list_projects(include_archived=False, **query)
            except TypeError:
                projects = self.repository.list_projects(**query)
            if selected_status == 'active':
                projects = [project for project in projects
                            if project.get('status') not in {'succeeded', 'failed', 'cancelled'}]
        except Exception as error:
            self._warning(_safe_error(error))
            projects = []
        for project in projects:
            card = _ProjectCard(project, self)
            self.cards_layout.addWidget(card)
            self._card_widgets.append(card)
        self.empty_label.setVisible(not projects)
        self._cards_height.update.schedule()
        self._layout_call.schedule()

    def archive_project(self, project_id):
        if project_id in self._workers:
            self._warning(tr('项目正在处理中，请稍后再归档'))
            return
        answer = QMessageBox.question(
            self, tr('归档项目'), tr('归档后项目会从当前列表隐藏，但仍可在复刻任务历史中恢复。'),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            if hasattr(self.repository, 'archive'):
                self.repository.archive(project_id)
            else:
                self.repository.update(project_id, _internal=True, archived=1)
            self.history_changed.emit()
            self.refresh_projects()
        except Exception as error:
            self._warning(_safe_error(error))

    def restore_project(self, project_id):
        try:
            if hasattr(self.repository, 'restore'):
                self.repository.restore(project_id)
            else:
                self.repository.update(project_id, _internal=True, archived=0)
            self.history_changed.emit()
            self.refresh_projects()
            if self.stack.currentWidget() is self.history_page:
                self._refresh_history_page()
        except Exception as error:
            self._warning(_safe_error(error))

    def download_project_result(self, project=None):
        project = project or (self.repository.get(self.current_project_id) if self.current_project_id else {})
        path = str(project.get('result_path') or '')
        if path and Path(path).is_file():
            target, _ = QFileDialog.getSaveFileName(
                self, tr('下载结果视频'), Path(path).name, 'Video (*.mp4 *.webm *.mov)')
            if not target:
                return
            try:
                shutil.copy2(path, target)
                InfoBar.success(tr('下载完成'), tr('结果视频已保存'), parent=self, duration=2500)
            except Exception as error:
                self._warning(_safe_error(error))
            return
        url = str(project.get('result_url') or '')
        if url:
            if not QDesktopServices.openUrl(QUrl(url)):
                self._warning(tr('结果下载地址暂不可用'))
            return
        self._warning(tr('结果文件尚未保存完成'))

    def check_current_status(self):
        project_id = self.current_project_id
        if not project_id or project_id in self._workers:
            return
        project = self.repository.get(project_id) or {}
        if not project.get('task_id') and not self.repository.list_shots(project_id):
            self._warning(tr('当前项目还没有可检查的作业'))
            return
        action = 'refresh_shot_progress' if isinstance(self.service, ReplicaService) else 'poll'
        self._start_worker(project_id, action)

    def cancel_current_job(self):
        project_id = self.current_project_id
        if not project_id:
            return
        worker = self._workers.get(project_id)
        if worker is not None:
            worker.cancel_event.set()
            return
        project = self.repository.get(project_id) or {}
        if project.get('status') not in _POLL_STATES:
            return
        try:
            self.repository.update(project_id, _internal=True, status='cancelled', error=tr('本地作业已取消'))
            self._project_progress(self.repository.get(project_id) or {})
        except Exception as error:
            self._warning(_safe_error(error))

    def show_project_log(self, project):
        history = project.get('task_history') or []
        lines = []
        for entry in history:
            if isinstance(entry, dict):
                lines.append(f"{entry.get('created_at', '')} · {entry.get('task_id', '')}")
        if project.get('error'):
            lines.append(str(project['error']))
        if not lines:
            lines.append(tr('暂无运行日志，任务状态会在后台继续刷新。'))
        QMessageBox.information(self, tr('运行日志'), '\n'.join(lines))

    def delete_project(self, project_id):
        if project_id in self._workers:
            self._warning(tr('项目正在处理中，请稍后再删除'))
            return
        answer = QMessageBox.question(self, tr('删除复刻项目'),
                                      tr('确定删除这个项目及项目内的副本和结果吗？外部原素材会保留。'),
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            self.repository.delete(project_id)
            self.history_changed.emit()
            self.refresh_projects()
        except Exception as error:
            self._warning(_safe_error(error))

    def _choose_video(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('选择参考视频'), '', 'Video (*.mp4 *.webm *.mov)')
        if path:
            self._accept_video([path])

    def _import_video_url(self):
        if not self.current_project_id or not self._can_edit_inputs():
            return
        url = self.video_url_edit.text().strip()
        if not url:
            self._warning(tr('请先粘贴视频 URL'))
            return
        self.video_url_edit.clear()
        self.video_hint.setText(tr('正在下载参考视频…'))
        worker = _UrlMediaWorker(url, '.mp4', 200 * 1024 * 1024, self)
        self._url_workers.append(worker)

        def done(path):
            try:
                self._accept_video([path])
            finally:
                try:
                    Path(path).unlink()
                except OSError:
                    pass
                self.video_hint.setText(tr('视频单个最多200MB，超过48MB会自动压缩后上传。'))

        def failed(message):
            self.video_hint.setText(tr('视频 URL 导入失败：{message}').format(message=message))

        worker.downloaded.connect(done)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self._url_workers.remove(worker) if worker in self._url_workers else None)
        worker.start()

    def _import_image_url(self):
        if not self.current_project_id or not self._can_edit_inputs():
            return
        url = self.images_url_edit.text().strip()
        if not url:
            self._warning(tr('请先粘贴图片 URL'))
            return
        self.images_url_edit.clear()
        worker = _UrlMediaWorker(url, '.png', 20 * 1024 * 1024, self)
        self._url_workers.append(worker)

        def done(path):
            try:
                self.add_product_images([path])
            finally:
                try:
                    Path(path).unlink()
                except OSError:
                    pass

        def failed(message):
            self._warning(tr('图片 URL 导入失败：{message}').format(message=message))

        worker.downloaded.connect(done)
        worker.failed.connect(failed)
        worker.finished.connect(lambda: self._url_workers.remove(worker) if worker in self._url_workers else None)
        worker.start()

    def _accept_video(self, paths):
        if not self.current_project_id or not self._can_edit_inputs():
            return
        if len(paths) != 1:
            self._warning(tr('每个项目请选择一个参考视频'))
            return
        from core.video_capabilities import validate_media_file
        try:
            validate_media_file(paths[0], 'videos')
            path = self.repository.copy_media(self.current_project_id, paths[0], kind='video')
            self.reference_video_path = str(path)
            self.reference_preview.set_path(path)
            self._update_material_empty_states()
            self.save_project()
            self._update_editable()
        except Exception as error:
            self._warning(_safe_error(error))

    def _choose_images(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr('添加商品图'), '', 'Images (*.png *.jpg *.jpeg *.webp)')
        self.add_product_images(paths)

    def add_product_images(self, paths):
        if not paths or not self.current_project_id or not self._can_edit_inputs():
            return
        if len(self.product_images) + len(paths) > 6:
            self._warning(tr('商品图最多6张，请先移除多余图片'))
            return
        copied = []
        try:
            for path in paths:
                source = Path(path)
                if (source.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp'}
                        or not source.is_file() or source.stat().st_size <= 0
                        or not QImageReader(str(source)).canRead()):
                    raise ValueError(tr('商品图无法读取，请选择有效图片'))
                if source.stat().st_size > 20 * 1024 * 1024:
                    raise ValueError(tr('商品图不能超过20MB'))
                copied.append(str(self.repository.copy_media(self.current_project_id, source, kind='image')))
        except Exception as error:
            self._warning(_safe_error(error))
            return
        self.product_images.extend(copied)
        self._rebuild_images()
        self.save_project()

    def move_product_image(self, index, offset):
        target = index + offset
        if not self._can_edit_inputs() or not 0 <= target < len(self.product_images):
            return
        self.product_images[index], self.product_images[target] = self.product_images[target], self.product_images[index]
        self._rebuild_images()
        self.save_project()

    def remove_product_image(self, index):
        if self._can_edit_inputs() and 0 <= index < len(self.product_images):
            self.product_images.pop(index)
            self._rebuild_images()
            self.save_project()

    def _rebuild_images(self):
        for widget in self._image_widgets:
            widget.hide()
            self.images_layout.removeWidget(widget)
            widget.deleteLater()
        self._image_widgets = []
        for index, path in enumerate(self.product_images):
            frame = QFrame(self.images_host)
            frame.setObjectName('replicaThumbCard')
            frame.setMinimumWidth(0)
            column = QVBoxLayout(frame)
            column.setContentsMargins(px(8), px(8), px(8), px(8))
            column.setSpacing(px(6))
            preview = PushButton(f'@图片{index + 1}', frame)
            preview.setObjectName('replicaThumbPreviewBtn')
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                from PyQt5.QtGui import QIcon
                preview.setIcon(QIcon(pixmap))
                preview.setIconSize(QSize(px(70), px(70)))
            preview.setMinimumWidth(0)
            # 已按 px() 设定尺寸，避免全局缩放再次缩放。
            preview.setProperty('studioManagedScale', True)
            preview.setFixedHeight(px(105))
            preview.clicked.connect(lambda checked=False, i=index: ImageLightbox.show_images(self, self.product_images, i))
            column.addWidget(preview)
            top_meta = QHBoxLayout()
            top_meta.setContentsMargins(0, 0, 0, 0)
            top_meta.setSpacing(px(4))
            index_badge = QLabel(f'@{index + 1}', frame)
            index_badge.setObjectName('replicaThumbIndex')
            top_meta.addWidget(index_badge, 0, Qt.AlignLeft)
            top_meta.addStretch(1)
            synced = QLabel(tr('已同步'), frame)
            synced.setObjectName('replicaSyncedBadge')
            synced.setAlignment(Qt.AlignCenter)
            top_meta.addWidget(synced, 0, Qt.AlignRight)
            column.addLayout(top_meta)
            actions = WrapLayout(spacing=px(4))
            for text, delta in (('←', -1), ('→', 1)):
                button = PushButton(text, frame)
                button.setObjectName('replicaThumbActionBtn')
                button.setProperty('studioManagedScale', True)
                button.setFixedWidth(px(34))
                button.setEnabled(self._can_edit_inputs() and 0 <= index + delta < len(self.product_images))
                button.clicked.connect(lambda checked=False, i=index, offset=delta: self.move_product_image(i, offset))
                actions.addWidget(button)
            remove = PushButton('×', frame)
            remove.setObjectName('replicaThumbRemoveBtn')
            remove.setProperty('studioManagedScale', True)
            remove.setFixedWidth(px(34))
            remove.setEnabled(self._can_edit_inputs())
            remove.clicked.connect(lambda checked=False, i=index: self.remove_product_image(i))
            actions.addWidget(remove)
            column.addLayout(actions)
            self.images_layout.addWidget(frame)
            self._image_widgets.append(frame)
        self.product_label.setText(tr('图片 {count}/6').format(count=len(self.product_images)))
        self.add_images_button.setEnabled(self._can_edit_inputs() and len(self.product_images) < 6)
        self._update_material_empty_states()
        self._update_editable()
        self._images_height.update.schedule()

    def _prompt_changed(self):
        count = len(self.prompt_edit.toPlainText())
        limit = prompt_limit_for(self.model_combo.currentText(), self._catalog)
        self.prompt_count_label.setText(tr('当前 {count} / {limit} 字').format(count=count, limit=limit))
        if count > limit:
            self.prompt_limit_hint.setText(tr('已超过该模型上限，请缩短复刻要求'))
        elif count == limit:
            self.prompt_limit_hint.setText(tr('已达到该模型上限'))
        else:
            self.prompt_limit_hint.clear()
        self.prompt_limit_hint.setVisible(count >= limit)
        self._prompt_count, self._prompt_limit = count, limit
        self._schedule_save()
        self._update_editable()

    def _can_edit_inputs(self):
        if not self.current_project_id:
            return False
        project = self.repository.get(self.current_project_id) or {}
        return not project.get('task_id') and project.get('status', 'draft') in {'draft', 'failed'} and self.current_project_id not in self._workers

    def _duration_changed(self, *_):
        self._update_editable()

    def _reference_video_duration(self, path):
        """缓存参考视频时长探测结果；返回 0 表示无法读取（调用方按规则阻断）。"""
        if not path:
            return 0.0
        try:
            stat = os.stat(path)
            key = (str(path), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return 0.0
        cache = getattr(self, '_reference_duration_cache', None)
        if cache is None:
            cache = self._reference_duration_cache = {}
        if key in cache:
            return cache[key]
        try:
            value = float(probe_duration(path) or 0)
        except Exception:
            value = 0.0
        if value > 0:
            cache[key] = value
        return value

    def _update_editable(self):
        if not hasattr(self, 'generate_button'):
            return
        editable = self._can_edit_inputs()
        for widget in (self.project_title_edit, self.notes_edit, self.language_combo, self.save_button,
                       self.choose_video_button, self.add_images_button,
                       self.video_url_edit, self.video_url_button,
                       self.images_url_edit, self.images_url_button,
                       self.prompt_edit, self.model_combo,
                       self.ratio_combo, self.duration_combo, self.resolution_combo):
            widget.setEnabled(editable)
        self.add_images_button.setEnabled(editable and len(self.product_images) < 6)
        caps = capabilities_for(self.model_combo.currentText(), self._catalog)
        reason = ''
        if editable:
            has_video = bool(getattr(self, 'reference_video_path', ''))
            has_images = bool(self.product_images)
            count = getattr(self, '_prompt_count', 0)
            limit = getattr(self, '_prompt_limit', 0)
            if not caps.get('enabled'):
                reason = self.model_hint.text() or tr('当前模型暂不可用，请选择其他模型')
            elif not has_video and not has_images:
                reason = tr('请添加参考视频与至少1张商品图')
            elif not has_video:
                reason = tr('请添加参考视频')
            elif not has_images:
                reason = tr('请添加至少1张商品图')
            elif not self.prompt_edit.toPlainText().strip():
                reason = tr('请填写复刻要求')
            elif limit and count > limit:
                reason = tr('复刻要求超过 {limit} 字上限，请缩短').format(limit=limit)
            if not reason:
                total_limit = caps.get('max_total_media')
                total_media = len(self.product_images) + (1 if has_video else 0)
                if type(total_limit) is int and total_limit > 0 and total_media > total_limit:
                    reason = tr('参考素材（图片+视频+音频）合计最多 {limit} 个，当前为 {total} 个').format(
                        limit=total_limit, total=total_media)
                elif has_video and (caps.get('reference_video_within_output')
                                    or caps.get('max_total_reference_seconds')):
                    seconds = self._reference_video_duration(self.reference_video_path)
                    if seconds <= 0:
                        # 声明了时长规则却读不到时长：不静默放行，并区分
                        # 「本机缺少探测组件」与「视频本身读不出」。
                        reason = duration_failure_message()
                    else:
                        project = self.repository.get(self.current_project_id) or {}
                        output = self.duration_combo.currentData()
                        if type(output) is not int:
                            output = project.get('duration')
                        limit = caps.get('max_total_reference_seconds')
                        if type(limit) in (int, float) and not isinstance(limit, bool) \
                                and limit > 0 and seconds > limit + 1e-6:
                            reason = tr('参考视频合计时长不能超过 {limit} 秒（当前 {total} 秒）').format(
                                limit=f'{limit:g}', total=f'{seconds:g}')
                        elif caps.get('reference_video_within_output') and type(output) is int \
                                and output > 0 and seconds > output + 1e-6:
                            reason = tr('每段参考视频时长不能超过本次输出时长（{duration} 秒），当前参考视频为 {seconds:g} 秒').format(
                                duration=output, seconds=seconds)
        self.generate_button.setEnabled(editable and not reason)
        self.generate_button.setToolTip(reason)
        self.generate_hint.setText(reason)
        # 禁用原因与 model_hint 文案相同时只显示一次（model_hint 已展示），
        # 避免「请先选择复刻模型」等提示在相邻两行重复出现。
        self.generate_hint.setVisible(bool(reason) and reason != self.model_hint.text().strip())
        self._update_workflow_highlight()

    def submit_generation(self):
        if not self.current_project_id or not self._can_edit_inputs():
            return
        self.save_project()
        self._update_editable()
        if self.generate_hint.text():
            self._warning(self.generate_hint.text())
            return
        project = self.repository.get(self.current_project_id)
        if not str(project.get('model') or '').strip():
            self._warning(tr('请先选择复刻模型'))
            return
        try:
            validate_project(project, self._catalog)
        except Exception as error:
            self._warning(_safe_error(error))
            return
        self.message_label.hide()
        action = 'submit_shots' if isinstance(self.service, ReplicaService) else 'submit'
        worker_kwargs = {}
        if action == 'submit_shots':
            # 复刻页不展示技能选择：始终自动调用内置 replica-hypit 技能（停用时不用技能）。
            skill = self.skill_registry.get('replica-hypit')
            if skill is not None and skill.enabled:
                worker_kwargs['skill_text'] = skill.instructions
        self._start_worker(project['id'], action, **worker_kwargs)

    def _start_worker(self, project_id, action, **kwargs):
        if self._closing or project_id in self._workers:
            return
        worker = _ServiceWorker(self.service, project_id, action, self, **kwargs)
        self._workers[project_id] = worker
        worker.progress.connect(self._project_progress)
        worker.result.connect(self._project_progress)
        worker.failed.connect(self._warning)
        worker.finished.connect(lambda w=worker: self._worker_finished(w))
        worker.start()
        self._update_editable()

    def _worker_finished(self, worker):
        self._workers.pop(worker.project_id, None)
        if not self._closing:
            project = self.repository.get(worker.project_id)
            if project:
                self._project_progress(project)
            self._update_editable()
        worker.deleteLater()

    def _project_progress(self, project):
        self.history_changed.emit()
        if project.get('id') == self.current_project_id:
            self._render_result(project)
            self._update_editable()
        if self.stack.currentWidget() == self.list_page:
            self.refresh_projects()

    def _update_cost_label(self, project):
        count = 0
        if project and project.get('id'):
            try:
                count = len(self.repository.list_shots(project['id']) or [])
            except Exception:
                count = 0
        self.cost_label.setText(tr('预计消耗 {count} 次').format(count=count if count else '-'))

    def _render_result(self, project):
        self.status_label.setText(_status_text(project.get('status')))
        progress = max(0, min(100, int(float(project.get('last_progress') or 0))))
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(progress)
        self.processing_percent_label.setText(f'{progress}%')
        status = str(project.get('status') or '')
        processing = status in _POLL_STATES or status in {'uploading', 'submitting'}
        model = str(project.get('model') or '').strip()
        if status in _POLL_STATES:
            message = tr('处理中 · 正在获取 {model} 生成结果').format(
                model=model or tr('生成任务'))
        elif status == 'uploading':
            message = tr('正在上传复刻素材')
        elif status == 'submitting':
            message = tr('正在提交复刻任务')
        else:
            message = ''
        self.processing_message_label.setText(message)
        self.processing_banner.setVisible(processing)
        self.generate_button.setText(tr('生成中…') if processing else tr('开始生成复刻'))
        if status in {'succeeded', 'failed'} and model:
            rate, detail = self._local_success_rate(model)
            self.version_success_label.setText(tr('成功率 {rate}').format(rate=rate))
            self.version_success_label.setToolTip(detail)
        self._update_cost_label(project)
        has_result = bool(project.get('result_path') and Path(project['result_path']).is_file())
        self.result_empty.setVisible(not has_result)
        self.result_preview.setVisible(has_result)
        self.error_label.setText(_safe_error(project['error']) if project.get('error') else '')
        self.error_label.setVisible(bool(project.get('error')))
        ids = [str(value.get('task_id') if isinstance(value, dict) else value)
               for value in project.get('task_history', []) if value]
        if project.get('task_id') and project['task_id'] not in ids:
            ids.append(str(project['task_id']))
        self.task_id_label.setText(tr('任务 ID') + '\n' + '\n'.join(ids) if ids else '')
        self.result_preview.set_path(project.get('result_path') or '')
        self.open_file_button.setEnabled(bool(project.get('result_path') and Path(project['result_path']).is_file()))
        self.copy_link_button.setEnabled(bool(project.get('result_url')))
        self.result_progress_group.setVisible(bool(
            project.get('result_path') or project.get('error') or project.get('task_id')
            or project.get('status') in {'queued', 'processing', 'succeeded', 'failed', 'uncertain'}))
        self._update_workflow_highlight()

    def _poll_projects(self):
        if self._closing:
            return
        try:
            projects = self.repository.recoverable()
        except Exception:
            self._warning(tr('项目恢复失败，请刷新后重试'))
            return
        for project in projects:
            if project.get('status') not in _POLL_STATES:
                continue
            if isinstance(self.service, ReplicaService):
                if not project.get('task_id') and not self.repository.list_shots(project['id']):
                    continue
                action = 'refresh_shot_progress'
            else:
                if not project.get('task_id'):
                    continue
                action = 'poll'
            self._start_worker(project['id'], action)

    def open_result(self, project=None):
        project = project or (self.repository.get(self.current_project_id) if self.current_project_id else {})
        path = project.get('result_path') if project else None
        if path and Path(path).is_file():
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).resolve()))):
                self._warning(tr('无法打开结果文件，请检查系统默认播放器'))
        else:
            self._warning(tr('结果文件尚未保存完成'))

    def copy_result_link(self):
        project = self.repository.get(self.current_project_id) if self.current_project_id else None
        if project and project.get('result_url'):
            QApplication.clipboard().setText(project['result_url'])

    def copy_project_result(self, project):
        value = project.get('result_url') or project.get('result_path') or ''
        if not value:
            return
        QApplication.clipboard().setText(str(value))
        InfoBar.success(tr('已复制'), tr('已复制结果链接'), parent=self, duration=2500)

    def _warning(self, message):
        if self._closing:
            return
        self.message_label.setText(_safe_error(message))
        self.message_label.show()

    def eventFilter(self, watched, event):
        if (watched is getattr(self, 'editor_title_label', None)
                and event.type() == QEvent.MouseButtonDblClick):
            self._begin_title_edit(event)
            return True
        if watched is self.body_scroll.viewport() and event.type() == QEvent.Resize:
            self._layout_call.schedule()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_call.schedule()

    def _reflow(self):
        if not hasattr(self, 'editor_columns'):
            return
        if QApplication.instance().property('interactiveWindowResize'):
            return
        width = max(1, self.width())
        layout_width = logical_width(width)
        apply_content_grid(self.body_scroll, self.body_content, layout_width)
        # 此页采用原版宽屏工作区；仅覆盖本页壳宽，保持其他创作页 CONTENT_MAX 不变。
        self.body_content.setMaximumWidth(max(1, width))
        self.list_content.setMaximumWidth(max(1, width))
        stacked = layout_width < 1280
        compact = layout_width < 900
        if layout_width >= 1600:
            columns = 5
        elif layout_width >= 1280:
            columns = 4
        elif layout_width >= 960:
            columns = 3
        elif layout_width >= 640:
            columns = 2
        else:
            columns = 1
        self.cards_layout.max_columns = columns
        self.cards_layout.invalidate()
        if hasattr(self, 'history_page') and self.stack.currentWidget() is self.history_page:
            self.stack._fit_height()
        mode = ('compact' if compact else 'stacked' if stacked else 'wide', columns)
        if self._layout_mode == mode:
            self._cards_height.update.schedule()
            return
        self._layout_mode = mode
        # Apply one geometry pass without letting each intermediate layout
        # change repaint the whole page; this removes the flash while a window
        # is being enlarged continuously.
        updates = self.updatesEnabled()
        if updates:
            self.setUpdatesEnabled(False)
        try:
            padding = px(14) if compact else px(GUTTER)
            self.body_content.layout().setContentsMargins(padding, padding, padding, padding)
            self.body_content.layout().setSpacing(px(12) if compact else px(16))
            self.editor_columns.setSpacing(px(16))
            for card in (self.materials_card, self.prompt_card, self.result_card,
                         self.workflow_card, self.parameters_card, self.replica_goal_card):
                inset = tokens.METRICS['CONTENT_INSET']
                card.layout().setContentsMargins(inset, inset, inset, inset)
            for columns_layout, vertical in ((self.editor_columns, stacked), (self.material_columns, compact)):
                direction = QBoxLayout.TopToBottom if vertical else QBoxLayout.LeftToRight
                if columns_layout.direction() != direction:
                    columns_layout.setDirection(direction)
            self.editor_page.setProperty('replicaStacked', stacked)
            self.cards_layout.invalidate()
            self._cards_height.update.schedule()
            self._images_height.update.schedule()
            self.body_content.updateGeometry()
        finally:
            if updates:
                self.setUpdatesEnabled(True)
                self.update()

    def refresh_appearance(self):
        colors = materials.palette()
        dark = not bool(colors.get('light'))
        surface = materials.rgba(colors['surface'])
        surface_alt = materials.rgba(colors.get('surface_alt', colors['surface']))
        border = materials.rgba(colors['border'])
        accent = colors['accent']
        accent2 = colors.get('accent2', accent)
        text1 = materials.text_color(1)
        text2 = materials.text_color(2)
        text3 = materials.text_color(3)
        banner_bg = surface
        drop_border = border
        workflow_bg = surface
        step_active_bg = 'rgba(37,99,235,0.18)' if dark else 'rgb(239,246,255)'
        pill_bg = 'rgba(59,130,246,0.16)' if dark else 'rgb(239,246,255)'
        icon_bg = pill_bg
        drop_bg = surface_alt if dark else '#E9EAEC'
        thumb_bg = 'rgba(15,23,42,0.55)' if dark else 'rgb(248,250,252)'
        synced_bg = 'rgba(16,185,129,0.18)' if dark else 'rgb(236,253,245)'
        synced_fg = 'rgb(52,211,153)' if dark else 'rgb(5,150,105)'
        danger_bg = 'rgba(239,68,68,0.14)' if dark else 'rgb(254,242,242)'
        danger_fg = 'rgb(248,113,113)' if dark else 'rgb(220,38,38)'
        preview_bg = 'rgba(15,23,42,0.88)' if dark else 'rgba(241,245,249,0.99)'
        # B1: 选中浅底来自双主题 palettes token，禁止在 widget 内硬编码颜色。
        selected_bg = materials.rgba(colors.get(
            'surface_selected', colors.get('surface_alt', colors['surface'])))

        self.body_content.setStyleSheet(
            'QFrame#replicaEditorBanner {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QLabel#replicaBannerTitle {font-size:%dpx; font-weight:700; color:%s;}'
            'QLabel#replicaBannerSubtitle {font-size:%dpx; color:%s;}'
            'QFrame#replicaCard {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QFrame#replicaCard:hover {border:1px solid %s;}'
            'QFrame#replicaCard[selected="true"] {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QFrame#replicaCardIconFrame {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QLabel#replicaProjectTitle {font-size:%dpx; font-weight:700; color:%s;}'
            'QLabel#replicaProjectRatioLanguage, QLabel#replicaProjectTime {font-size:%dpx; color:%s;}'
            'QLabel#replicaPromptSummary {font-size:%dpx; color:%s; line-height:1.4;}'
            'QLabel#replicaProjectShots {background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:600;}'
            'QLabel#replicaProjectStatus {background:%s; color:%s; border:1px solid %s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:600;}'
            'QLabel#replicaProjectStatus[statusTone="succeeded"] {background:%s; color:%s; border-color:%s;}'
            'QLabel#replicaProjectStatus[statusTone="failed"], QLabel#replicaProjectStatus[statusTone="cancelled"] {background:%s; color:%s; border-color:%s;}'
            'QLabel#replicaProjectStatus[statusTone="queued"], QLabel#replicaProjectStatus[statusTone="processing"], QLabel#replicaProjectStatus[statusTone="uploading"], QLabel#replicaProjectStatus[statusTone="submitting"], QLabel#replicaProjectStatus[statusTone="saving"] {background:%s; color:%s; border-color:%s;}'
            'QFrame#replicaDropZone, QFrame#replicaEmptyState {background:%s; border:1.5px dashed %s; border-radius:%dpx;}'
            'QFrame#replicaThumbCard {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QLabel#replicaThumbIndex {background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:700;}'
            'QLabel#replicaSyncedBadge {background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:600;}'
            'QPushButton#replicaThumbPreviewBtn {background:%s; border:1px solid %s; border-radius:%dpx; text-align:left; padding:%dpx;}'
            'QPushButton#replicaThumbActionBtn {background:%s; border:1px solid %s; border-radius:%dpx; padding:%dpx;}'
            'QPushButton#replicaThumbRemoveBtn {background:%s; color:%s; border:1px solid transparent; border-radius:%dpx; padding:%dpx; font-weight:700;}'
            'QFrame#replicaWorkflowCard {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QLabel#replicaWorkflowModelBadge {background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:600;}'
            'QLabel#replicaMaterialsSync, QLabel#replicaHeadingNote, QLabel#replicaWorkflowSubtitle, QLabel#replicaCostHint, QLabel#replicaMaterialFooterHint {color:%s; font-size:%dpx;}'
            'QLabel#replicaProductCount {color:%s; font-size:%dpx;}'
            'QFrame#replicaPreview {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QFrame#replicaWorkflowStep {background:%s; border:1px solid %s; border-radius:%dpx;}'
            'QFrame#replicaWorkflowStepActive {background:%s; border:1.5px solid %s; border-radius:%dpx;}'
            'QLabel#replicaWorkflowNumber {color:%s; font-weight:700; font-size:%dpx;}'
            'QLabel#replicaSectionNumber {background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:700;}'
            'QLabel#replicaSectionTitle {font-size:%dpx; font-weight:700; color:%s;}'
            'QLabel#replicaTitle {font-size:%dpx; font-weight:700; color:%s;}'
            'QLabel#replicaMessage {color:%s; padding:%dpx;}'
            'QPlainTextEdit {background:%s; color:%s; border:1px solid %s; border-radius:%dpx; padding:%dpx;}'
            'QPlainTextEdit:focus {border:1.5px solid %s;}'
            'QPushButton#replicaGenerateBtn {background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 %s, stop:1 %s); color:%s; border:none; border-radius:%dpx; padding:%dpx %dpx; font-weight:600;}'
            'QPushButton#replicaGenerateBtn:disabled {background:%s; color:%s;}'
            % (banner_bg, border, px(16),
               px(20), text1,
               px(13), text2,
               surface, border, px(16),
               accent,
               selected_bg, accent, px(16),
               icon_bg, border, px(12),
               px(15), text1,
               px(12), text3,
               px(13), text2,
               pill_bg, accent, px(7), px(2), px(8), px(11),
               surface_alt, text2, border, px(7), px(2), px(8), px(11),
               synced_bg, synced_fg, synced_fg,
               danger_bg, danger_fg, danger_fg,
               pill_bg, accent, accent,
               drop_bg, drop_border, px(14),
               thumb_bg, border, px(12),
               pill_bg, accent, px(6), px(2), px(6), px(11),
               synced_bg, synced_fg, px(6), px(2), px(6), px(11),
               surface, border, px(10), px(6),
               surface, border, px(8), px(2),
               danger_bg, danger_fg, px(8), px(2),
               workflow_bg, border, px(16),
               pill_bg, accent, px(8), px(3), px(10), px(11),
               text3, tokens.FONT['caption'],
               text2, tokens.FONT['caption'],
               preview_bg, border, px(14),
               surface, border, px(12),
               step_active_bg, accent, px(12),
               accent, px(13),
               pill_bg, accent, px(8), px(3), px(9), px(13),
               tokens.FONT['subtitle'], text1,
               px(24), text1,
               colors.get('warning', accent), px(8),
               surface, text1, border, px(10), px(10),
               accent,
               accent, accent2, colors.get('on_accent', '#FFFFFF'), px(10), px(8), px(18),
               surface_alt, text3))
        self.body_content.setStyleSheet(self.body_content.styleSheet() + (
            f'QLineEdit#replicaEditorTitle{{background:transparent;border:0;color:{text1};'
            f'font-size:{px(20)}px;font-weight:700;padding:0;}}'
            f'QLabel#replicaEditorCaption{{color:{text2};font-size:{px(12)}px;}}'
            f'QLabel#replicaEditorVisibleTitle{{color:{text1};font-size:{px(24)}px;font-weight:700;}}'
            f'QLabel#replicaSectionNumber{{background:transparent;color:{accent};border:0;'
            f'padding:0;font-size:{px(12)}px;font-weight:700;}}'
            f'QLabel#replicaSectionTitle{{font-size:{px(17)}px;font-weight:700;color:{text1};}}'
            f'QFrame#replicaDropZone{{background:{drop_bg};border:0;border-radius:{px(10)}px;}}'
            f'QFrame#replicaDropZone QFrame#replicaEmptyState{{background:transparent;border:0;}}'
            f'QFrame#replicaEmptyState[resultPreviewCue="true"]{{background:{surface};'
            f'border:1.5px dashed {border};border-radius:{px(14)}px;}}'
            f'QWidget#replicaMaterialToolbar{{background:{surface};border:1px solid {border};'
            f'border-radius:{px(8)}px;}}'
            f'QFrame#replicaParameterCapsule{{background:{surface_alt};border:1px solid {border};'
            f'border-radius:{px(16)}px;}}'
            f'QFrame#replicaProcessingBanner{{background:{surface};border:1px solid {accent};'
            f'border-radius:{px(10)}px;}}'
            f'QLabel#replicaProcessingMessage{{color:{accent};font-weight:600;}}'
            f'QLabel#replicaProcessingPercent{{color:{text2};font-size:{px(11)}px;}}'
            f'QFrame#replicaHistoryTabsPanel{{background:{surface};border:1px solid {border};'
            f'border-radius:{px(12)}px;}}'
            f'QTabBar#replicaHistoryTabs{{background:transparent;border:0;}}'
            f'QTabBar#replicaHistoryTabs::tab{{background:transparent;border:0;border-bottom:0;color:{text2};'
            f'padding:{px(11)}px {px(14)}px;}}'
            f'QTabBar#replicaHistoryTabs::tab:selected{{background:{surface_alt};color:{accent};'
            f'border:0;border-bottom:0;border-radius:{px(8)}px;font-weight:600;}}'
            f'IconWidget#replicaCardMovieIcon, IconWidget#replicaHistoryMovieIcon{{color:{accent};}}'
            'QListWidget#replicaHistoryList{background:transparent;border:0;}'
            f'QFrame#replicaHistoryCard{{background:{surface};border:1px solid {border};'
            f'border-radius:{px(14)}px;}}'
            f'QFrame#replicaHistoryIconFrame{{background:{icon_bg};border:0;'
            f'border-radius:{px(10)}px;}}'
            f'QLabel#replicaHistorySerial{{color:{accent};font-size:{px(14)}px;font-weight:700;}}'
            f'QLabel#replicaHistoryTimestamp{{color:{text2};font-size:{px(12)}px;}}'
            f'QLabel#replicaHistoryModel{{background:{surface_alt};color:{text2};'
            f'border-radius:{px(7)}px;padding:{px(2)}px {px(8)}px;font-size:{px(11)}px;}}'
            f'QLabel#replicaHistoryStatus{{background:{pill_bg};color:{accent};'
            f'border-radius:{px(7)}px;padding:{px(2)}px {px(8)}px;font-size:{px(11)}px;}}'
            f'QLabel#replicaHistoryStatus[statusTone="succeeded"]{{background:{synced_bg};color:{synced_fg};}}'
            f'QLabel#replicaHistoryStatus[statusTone="failed"]{{background:{danger_bg};color:{danger_fg};}}'
            f'QLabel#replicaHistoryProjectTitle{{color:{text1};font-size:{px(15)}px;font-weight:700;}}'
            f'QLabel#replicaHistoryTaskId,QLabel#replicaHistoryDetails{{color:{text2};'
            f'font-size:{px(11)}px;}}'
            f'QLabel#replicaHistoryMessage{{color:{text1};font-size:{px(12)}px;}}'
            f'QLabel#replicaHistoryPercent{{color:{text3};font-size:{px(11)}px;}}'
            f'QProgressBar#replicaHistoryProgress,QProgressBar#replicaProcessingProgress{{'
            f'border:0;background:{surface_alt};border-radius:{px(3)}px;}}'
            f'QProgressBar#replicaHistoryProgress::chunk,QProgressBar#replicaProcessingProgress::chunk{{'
            f'background:{accent};border-radius:{px(3)}px;}}'
            f'QLabel#replicaSuccessRate{{color:{synced_fg};font-size:{px(11)}px;}}'
        ))
        for icon in self.findChildren(IconWidget, 'replicaCardMovieIcon'):
            icon.setIcon(FIF.MOVIE.icon(color=QColor(accent)))
        for icon in self.findChildren(IconWidget, 'replicaHistoryMovieIcon'):
            icon.setIcon(FIF.MOVIE.icon(color=QColor(accent)))
        # A5: 字号不同（subtitle 15 / caption 12）时，把说明行盒钉到标题行盒高，
        # 保证 AlignBaseline 下两文字底边差 ≤BASELINE_TOL，而不是靠目测。
        note = getattr(self, 'prompt_hint_label', None)
        if note is not None:
            note.setFixedHeight(self.prompt_title.sizeHint().height())
        # 选中态配色同源：主题切换后重刷浅底/描边，不改按钮状态。
        for card in getattr(self, '_card_widgets', ()):
            if getattr(card, 'isChecked', lambda: False)():
                apply_selected(card, True)
        self._layout_call.schedule()
        self._update_workflow_highlight()

    def retranslate_ui(self):
        self.title_label.setText(tr('爆款复刻'))
        self.page_header.set_caption(tr('导入参考视频和商品图片，选择模型生成复刻视频'))
        self.search_edit.setPlaceholderText(tr('搜索项目名称与创作要求'))
        self.refresh_button.setText(tr('刷新'))
        self.new_button.setText('+ ' + tr('新建复刻项目'))
        self.history_title.setText(tr('复刻任务历史'))
        self.history_subtitle.setText(tr('查看所有项目的任务和生成记录，包含已归档项目。'))
        self.history_back_button.setText(tr('返回项目'))
        self.history_new_button.setText('+ ' + tr('新建复刻项目'))
        self.history_search.setPlaceholderText(tr('搜索项目名称或任务 ID'))
        self.history_refresh_button.setText(tr('刷新'))
        self._refresh_history_page()
        self.back_button.setText(tr('返回项目'))
        self.save_button.setText(tr('保存项目'))
        self.editor_caption.setText(tr('导入参考视频与商品图片，生成复刻视频'))
        current_project = (self.repository.get(self.current_project_id)
                           if self.current_project_id else None)
        self.editor_title_label.setText(
            (current_project or {}).get('title') or tr('新建复刻项目'))
        self.editor_banner_title.setText(tr('输入参考素材，快速复刻成片'))
        self.editor_banner_subtitle.setText(
            tr('使用参考视频的动作和镜头节奏，将原商品替换为你的商品图片。'))
        self.replica_goal_title.setText(tr('一比一复刻目标'))
        self.replica_goal_hint.setText(
            tr('商品外观参考商品图，镜头、动作与节奏参考视频。生成后可对照参考视频与生成预览检查商品外观和视频风格的一致性；一致程度以实际预览为准。无参考素材时显示占位画面，开始生成仍需参考视频与至少1张商品图。')
        )
        self.choose_video_button.setText(tr('更换') if getattr(self, 'reference_video_path', '') else tr('手动上传'))
        for empty in (self.video_empty, self.images_empty, self.result_empty):
            empty.title_label.setText(tr(empty.title_source))
            empty.subtitle_label.setText(tr(empty.subtitle_source))
        # 语言切换后文案宽度变了，重新兜一次换行高度。
        for fit in getattr(self, '_label_fits', ()):
            fit.sync()
        self.add_images_button.setText(tr('添加图片'))
        self.video_url_edit.setPlaceholderText(tr('粘贴视频 URL'))
        self.images_url_edit.setPlaceholderText(tr('粘贴图片 URL'))
        self.video_url_button.setText(tr('导入'))
        self.images_url_button.setText(tr('导入'))
        self.generate_button.setText(
            tr('生成中…') if self.processing_banner.isVisible() else tr('开始生成复刻'))
        for empty, action_text in (
            (self.video_empty, '选择本地视频'),
            (self.images_empty, '选择本地图片'),
            (self.result_empty, '提交复刻'),
        ):
            if empty.action_button is not None:
                empty.action_button.setText(tr(action_text))
                empty.action_button.setToolTip(tr(action_text))
        self.materials_sync_label.setText(tr('本地立即可用，远端自动同步'))
        self.prompt_hint_label.setText(tr('字幕和声音可按提示词自由处理'))
        self.product_label.setText(tr('图片 {count}/6').format(
            count=len(self.product_images)))
        self.materials_title.setText(tr('参考素材'))
        self.prompt_title.setText(tr('复刻要求'))
        self.result_title.setText(tr('生成预览'))
        self.parameters_title.setText(tr('模型与参数'))
        self.project_title_edit.setPlaceholderText(tr('新建复刻项目'))
        self.prompt_edit.setPlaceholderText(
            tr('例如：保持参考视频的动作、镜头和节奏，将原商品全部替换为参考商品；禁止原商品出现在尾帧、边缘、遮挡区域、反射和残影中。'))
        self.notes_edit.setPlaceholderText(tr('项目备注（可选）'))
        self.empty_label.setText(tr('新建后上传原片，系统会自动拆镜并给出结构模板。'))
        self.video_hint.setText(tr('视频单个最多200MB，超过48MB会自动压缩后上传。'))
        self.result_hint.setText(tr('结果会自动保存到项目目录，可打开文件或复制结果链接。'))
        self.open_file_button.setText(tr('打开文件'))
        self.copy_link_button.setText(tr('复制链接'))
        self.check_status_button.setText(tr('检查运行状态'))
        self.cancel_job_button.setText(tr('取消作业'))
        self.processing_percent_label.setText(
            f"{int(float((self.repository.get(self.current_project_id) or {}).get('last_progress') or 0))}%")
        self.language_combo.setItemText(0, tr('中文（简体）'))
        self.status_filter.setItemText(0, tr('全部状态'))
        for index in range(1, self.status_filter.count()):
            self.status_filter.setItemText(index, _status_text(self.status_filter.itemData(index)))
        fit_combo_width(self.status_filter)
        for label in self.parameters_card.findChildren(QLabel):
            source = label.property('replicaSourceText')
            if source:
                label.setText(tr(source))
        for preview in (self.reference_preview, self.result_preview):
            preview.empty.setText(tr(preview.placeholder_text))
            preview.play_button.setText(tr('播放'))
            preview._update_metadata()
        selected = self.model_combo.currentText()
        project = self.repository.get(self.current_project_id) if self.current_project_id else None
        # 与 set_catalog 一致：占位项是用户显式「未选模型」，语言切换不得恢复旧模型；
        # 只有 index<0（无有效选择项/旧 wan-3.0 分支）才回退到项目保存值。
        if self.model_combo.currentIndex() < 0:
            selected = selected or (project or {}).get('model', '')
        self._set_model_choices(selected)
        self._model_changed()
        self._rebuild_images()
        self._prompt_changed()
        self._update_cost_label(project)
        if self.current_project_id:
            self._render_result(self.repository.get(self.current_project_id) or {})
        self.refresh_projects()

    def refresh_interface_scale(self):
        self.model_combo.setFixedHeight(
            max(px(33), self.model_combo.fontMetrics().height() + px(12)))
        self.refresh_appearance()
        self._layout_mode = None
        self._reflow()

    refresh_colors = refresh_appearance

    def has_active_tasks(self):
        return bool(self._workers) or any(worker.owner_id == id(self) and worker.isRunning()
                                          for worker in tuple(_ORPHAN_WORKERS))

    def shutdown_workers(self, wait_ms=2000):
        global _SHUTDOWN_HOOK_CONNECTED
        self.save_project()
        self._closing = True
        self._poll_timer.stop()
        self._initial_poll.stop()
        self._save_timer.stop()
        self.reference_preview.shutdown()
        self.result_preview.shutdown()
        for worker in list(self._workers.values()):
            worker.cancel_event.set()
        joined = True
        for worker in list(self._workers.values()):
            if worker.isRunning() and not worker.wait(wait_ms):
                joined = False
                worker.progress.disconnect()
                worker.result.disconnect()
                worker.failed.disconnect()
                worker.finished.disconnect()
                worker.setParent(QApplication.instance())
                worker.owner_id = id(self)
                _ORPHAN_WORKERS.add(worker)
                worker.finished.connect(lambda w=worker: (_ORPHAN_WORKERS.discard(w), w.deleteLater()))
        if _ORPHAN_WORKERS and not _SHUTDOWN_HOOK_CONNECTED:
            QApplication.instance().aboutToQuit.connect(_wait_orphan_workers)
            _SHUTDOWN_HOOK_CONNECTED = True
        self._workers.clear()
        return joined

    shutdown = shutdown_workers

    def closeEvent(self, event):
        self.shutdown_workers()
        super().closeEvent(event)
