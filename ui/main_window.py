"""Fluent main window using the package's native navigation and title bar."""

from __future__ import annotations

import sys
import os
import threading
import time
import logging

from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath
from PyQt5.QtCore import QAbstractEventDispatcher, QElapsedTimer, QMargins, Qt, QTimer, QRect, QRectF, QEvent, QPointF, QSizeF
from PyQt5.QtWidgets import QApplication, QVBoxLayout, QWidget
from qfluentwidgets import CaptionLabel, Dialog, FluentIcon as FIF, FluentWindow, InfoBar, NavigationItemPosition, Theme, setTheme, setThemeColor

from core.config_manager import ConfigManager
from core.crash_reporter import set_notify
from core.i18n import current_language, register_retranslate, set_language, translate_text, tr
from core.version import APP_NAME, APP_VERSION
from core.network_clock import NetworkClock
from core.scheduler import ScheduleEngine
from .components.custom_widgets import ensure_ui_font
from .components.glass_surface import GlassSurface
from .components.a11y import fill_accessible_names, install_a11y_filter
from .components.control_skin import install_skin_filter
from .assets import asset_path
from .components.studio_dialog import safe_delete_dialog
from .pages.history_page import HistoryPage
from .pages.ecommerce_page import EcommercePage
from .pages.image_generation_page import ImageGenerationPage
from .pages.video_creation_page import VideoCreationPage
from .pages.replica_page import ReplicaPage
from .pages.media_reverse_page import MediaReversePage
from .pages.settings_page import SettingsPage
from .pages.workspace_page import WorkspacePage
from .theme import style_controls, style_page, apply_ui_mode
from .materials import ACCENT, paint_background, paint_window_tint, window_background_snapshot, legacy_background_snapshot, ui_font_family
from .motion import PageTransition, reduced_motion
from .components.navigation_icons import ShoppingBagIcon
from .model_catalog_controller import ModelCatalogController
from .scaling import screen_factors, interface_factors, auto_window_scale, apply_interface_scale
from .tokens import logical_width, px
from .shell.tokens import SHELL_MOTION
from .responsive import CoalescedCall
from .window_resize import resize_hit_test
from .window_backdrop import WindowsBackdropApi, WindowBackdrop, WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE


class MainWindow(FluentWindow):
    def __init__(self, config_manager: ConfigManager | None = None, network_time=True, model_sync=None) -> None:
        app = QApplication.instance()
        if app is not None and not getattr(app, '_yanlin_ui_font_initialized', False):
            ensure_ui_font()
            font = QFont(app.font())
            font.setPointSize(9)
            app.setFont(font)
            app._yanlin_ui_font_initialized = True
        manager = config_manager or ConfigManager(migrate=True)
        manager.load_config()
        apply_ui_mode(manager.config.get('appearance', {}).get('theme', 'auto'))
        super().__init__()
        # Every page uses the window's painted material. The native stacked
        # container therefore needs no theme-dependent QSS; repolishing this
        # ancestor on every theme change also repolishes every hidden page.
        from qfluentwidgets.common.style_sheet import styleSheetManager
        styleSheetManager.deregister(self.stackedWidget)
        self.stackedWidget.setStyleSheet('StackedWidget {background:transparent; border:0;}')
        self._dpi_window_handle = None
        self._dpi_screen = None
        self._geometry_ready = False
        self._restoring_geometry = False
        self._restore_maximized = False
        # 自绘圆角窗口：无边框 + 透明外圈，在 Win10 上也能获得一致的 12px 圆角与高光描边。
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._window_margin = 8
        self._window_radius = 12
        self._frame_margin = None
        self._frame_margins = None
        self._fullscreen_restore_geometry = None
        self._fullscreen_restore_maximized = False
        self._glass_material = 'gradient'
        self._drag_background = None
        self.setMicaEffectEnabled(False)
        from . import materials
        initial_background = materials.palette()['bg1']
        self.setCustomBackgroundColor(initial_background, initial_background)
        self._backdrop = WindowBackdrop(int(self.winId()), WindowsBackdropApi(
            available=QApplication.platformName() == 'windows'))
        self.config_manager = manager
        # 语言须在界面构建前生效：否则构建期 tr() 拿不到配置语言（重启后英文也显示中文）。
        set_language(self.config_manager.config.get('appearance', {}).get('language', '简体中文'))
        # 记录最近一次已完整重翻的语言，避免 apply_appearance 与语言总线重复重翻。
        self._last_retranslated_language = None
        self.model_catalog = ModelCatalogController(
            self.config_manager, lambda *args: self.workspace_page.append_log(*args), self,
            auto_sync=network_time if model_sync is None else model_sync)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(asset_path('app.ico'))))
        self.resize(1400, 900)
        self.setMinimumSize(1000, 680)
        # 整壳替换：ShellSideBar + ShellTitleBar + ShellContentHost 真正接管导航外壳。
        # 旧 navigationInterface 实例保留以便回滚，但不再显示、不再注册导航项。
        self._use_shell_nav = True
        self._setup_shell_chrome()
        self._setup_pages()
        self.stackedWidget.setAnimationEnabled(False)
        self.page_transition = PageTransition(self.stackedWidget)
        # R1：页变时长取骨架 token 180ms；减弱动效时动画对象本身也必须是 0ms。
        self.page_transition.animation.setDuration(
            SHELL_MOTION['reduced'] if reduced_motion() else SHELL_MOTION['page'])
        # Native direct switching avoids two synchronous full-page snapshots.
        # Keep the transition owner for cancellation/cleanup of existing callers.
        self.stackedWidget.setCurrentWidget = self.page_transition._set_current
        self.stackedWidget.currentChanged.connect(self._on_shell_interface_changed)
        # 旧 navigationInterface 实例已从布局摘除并保持隐藏，仅保留对象/测试契约/回滚能力。
        # 界面上只出现新 ShellSideBar，二者不会同时可见。
        self.navigationInterface.hide()
        self.config_manager.error_callback = self.workspace_page.append_log
        if getattr(self.config_manager, 'load_error', ''):
            self.workspace_page.append_log(self.config_manager.load_error, 'warning')
        self._closing = False
        self._responsive_resize = CoalescedCall(self, self._apply_responsive_window, 80)
        self._auto_scale_resize = QTimer(self)
        self._auto_scale_resize.setSingleShot(True)
        self._auto_scale_resize.setInterval(120)
        self._auto_scale_resize.timeout.connect(self._apply_auto_window_scale)
        self._material_repaint = CoalescedCall(self, self._repaint_material, 32)
        self._geometry_save = CoalescedCall(self, self._save_window_geometry, 500)
        self._move_resize_dispatcher = QAbstractEventDispatcher.instance(self.thread())
        if self._move_resize_dispatcher is not None:
            self._move_resize_dispatcher.aboutToBlock.connect(self._recover_drag_on_idle)
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(100)
        self._close_timer.timeout.connect(self._finish_close)
        self._setup_schedule(network_time)
        for page in (self.workspace_page, self.image_generation_page, self.video_creation_page, self.replica_page,
                     self.media_reverse_page, self.ecommerce_page, self.history_page, self.settings_page):
            style_page(page)
        self._updateStackedBackground()
        style_controls(self)
        self.model_catalog.changed.connect(self.image_generation_page.refresh_catalog)
        self.model_catalog.changed.connect(self.video_creation_page.refresh_catalog)
        self.model_catalog.changed.connect(self.replica_page.refresh_catalog)
        self.model_catalog.changed.connect(self.media_reverse_page.set_catalog)
        self.model_catalog.changed.connect(self.workspace_page.refresh_catalog)
        self.model_catalog.changed.connect(self.settings_page.refresh_catalog)
        self.model_catalog.changed.connect(self.ecommerce_page.refresh_model_pickers)
        self.model_catalog.state_changed.connect(self.settings_page.refresh_sync_state)
        self.model_catalog.sync_finished.connect(self.settings_page.model_sync_finished)
        self.model_catalog.sync_finished.connect(lambda ok, count, message: self.workspace_page.set_api_connection(ok, message))
        self.model_catalog.state_changed.connect(self.workspace_page.refresh_api_state)
        self.settings_page.sync_models_button.clicked.connect(self.model_catalog.refresh)
        self.settings_page.api_credentials_changed.connect(self.model_catalog.credentials_changed)
        self.settings_page.api_credentials_changed.connect(self.image_generation_page.refresh_catalog)
        self.settings_page.api_credentials_changed.connect(self.video_creation_page.refresh_catalog)
        self.settings_page.api_credentials_changed.connect(self.replica_page.refresh_catalog)
        self.settings_page.api_credentials_changed.connect(self.ecommerce_page.refresh_effective_lines)
        self.settings_page.api_credentials_changed.connect(self.ecommerce_page.refresh_line_routes)
        self.settings_page.api_credentials_changed.connect(self.ecommerce_page.refresh_model_pickers)
        self.ecommerce_page.line_changed.connect(self.settings_page._refresh_routing_options)
        self.settings_page.detection_changed.connect(self.workspace_page.scan_sources)
        self.settings_page.appearance_changed.connect(self.apply_appearance)
        self.settings_page.generation_defaults_changed.connect(self._settings_generation_changed)
        self.workspace_page.params_card.values_changed.connect(self._workspace_generation_changed)
        QTimer.singleShot(0, self.model_catalog.start)
        QTimer.singleShot(0, self._sync_window_frame)
        QTimer.singleShot(5000, self._check_updates)
        set_notify(self._uncaught_exception)
        self._announce_license()
        # Apply the saved scale before choosing the first visible geometry.
        self.apply_appearance()
        self._restore_window_geometry()
        # 登记到语言总线：设置里切语言（set_language 广播）时整窗重翻。
        register_retranslate(self)
        from . import materials
        materials.register_theme_callback(self._refresh_theme_chrome)

    # ---- 新整壳：ShellSideBar + ShellTitleBar + ShellContentHost ----
    # 分组结构（分组标题 / 路由键 / 中文文案 / 图标标识）。图标在注册时解析，
    # 避免在类定义阶段构造 QIcon；文案在语言切换时按 tr() 重新取。
    _SHELL_NAV_GROUPS = (
        ('主工作台', (
            ('workspacePage', '工作台', 'home'),
        )),
        ('创作中心', (
            ('imageGenerationPage', '图片生成', 'photo'),
            ('videoCreationPage', '视频制作', 'camera'),
            ('replicaPage', '爆款复刻', 'movie'),
            ('mediaReversePage', '图片/视频反推', 'sync'),
            ('ecommercePage', '电商图制作', 'shopping'),
        )),
        ('系统', (
            ('historyPage', '任务历史', 'history'),
            ('settingsPage', '设置', 'setting'),
        )),
    )

    def _shell_icon(self, name):
        return {
            'home': FIF.HOME, 'photo': FIF.PHOTO, 'camera': FIF.CAMERA,
            'movie': FIF.MOVIE, 'sync': FIF.SYNC, 'history': FIF.HISTORY,
            'setting': FIF.SETTING, 'shopping': ShoppingBagIcon(),
        }.get(name)

    def _shell_page_title(self, route_key):
        """按路由键取走 tr() 的页面标题（W2/G08：标题随路由与语言切换）。

        V23 后 chrome 标题固定为品牌名，本方法保留供页面/调试复用，不再写入
        ``ShellTitleBar``；页面标题由各页 PageHeader 承担。
        复用 ``_SHELL_NAV_GROUPS`` 的既有文案，不新增中文字面量（i18n ratchet）。
        """
        for _group, routes in self._SHELL_NAV_GROUPS:
            for key, text, _icon in routes:
                if key == route_key:
                    return tr(text)
        return self.windowTitle()

    def _hide_native_title(self):
        """清空并隐藏原生 titleBar 的标题与图标（W2）：标题只留在内容区头部行。"""
        bar = getattr(self, 'titleBar', None)
        if bar is None:
            return
        native_title = getattr(bar, 'titleLabel', None)
        if native_title is not None:
            native_title.setText('')
            native_title.hide()
        native_icon = getattr(bar, 'iconLabel', None)
        if native_icon is not None:
            native_icon.hide()

    def setWindowTitle(self, title):
        """QFluentWidgets 可能在 setWindowTitle 时把文案写回原生 titleLabel。

        shell 模式下每次写回后立即再清空隐藏，保证 chrome 带内标题唯一（G08）。
        """
        super().setWindowTitle(title)
        if getattr(self, '_use_shell_nav', False):
            self._hide_native_title()

    def _setup_shell_chrome(self):
        """装配新外壳：停用原生 NavigationInterface，接上 Shell 三件套。

        FluentWindow 原生布局为 hBoxLayout = [navigationInterface, widgetLayout(stackedWidget)]，
        titleBar 是 48px 覆盖层。这里从布局摘除旧侧栏与内容槽（对象保留供回滚），
        换成「ShellSideBar | (ShellTitleBar / ShellContentHost)」；原生 titleBar 继续
        承担窗口按钮与拖动逻辑，整壳内容统一下移 48px 为其让位。
        """
        from .shell import ShellSideBar, ShellTitleBar, ShellContentHost

        self.hBoxLayout.removeWidget(self.navigationInterface)
        self.widgetLayout.removeWidget(self.stackedWidget)
        self.hBoxLayout.removeItem(self.widgetLayout)
        self.navigationInterface.hide()

        # 旧轨道的品牌/头像对象保留为业务入口（隐藏但可点击）：品牌回工作台，
        # 头像开关于弹窗。新外壳的可见品牌与折叠入口由 ShellSideBar 承担。
        from .components.brand_widgets import BrandLogo, UserAvatar
        self.brand_logo = BrandLogo(self)
        self.brand_logo.clicked.connect(lambda: self.switchTo(self.workspace_page))
        # U1-1：窗口层旧品牌 logo 与 ShellBrandRow 重复，对象保留为隐藏业务入口
        # （品牌回工作台），不删除、不改路由——几何 (0,0,64,68) 会压在品牌行
        # LIN logo 上并越出窗口圆角外沿，明暗主题都可见。
        self.brand_logo.hide()
        self.user_avatar = UserAvatar(self)
        # R2-1：旧头像几何 (0,0,64,56) 会压在 ShellBrandRow 的 LIN logo 上；
        # 对象保留为隐藏的可点击业务入口（关于弹窗），不删除，不迁路由。
        self.user_avatar.hide()
        self.user_avatar.clicked.connect(self.show_about)
        self.user_avatar.setToolTip(tr('当前用户 · 版本信息'))

        self._shell_sidebar = ShellSideBar(self, config_manager=self.config_manager)
        self._shell_titlebar = ShellTitleBar(APP_NAME, self)
        self._shell_host = ShellContentHost(self.stackedWidget, self)
        # W2：标题归属内容区头部行——ShellTitleBar 嵌入卡片之上的 24px 边距内，
        # 页面标题走 tr() 随路由切换；原生 48px titleBar 只留窗口按钮与拖动热区。
        self._shell_titlebar.title_label.show()
        self._shell_host.set_header(self._shell_titlebar)
        # 原生 48px titleBar 只留窗口按钮与拖动热区，标题/图标一律清空隐藏。
        self._hide_native_title()
        # 最大化按钮与双击热区沿用带校验的全屏切换；拖拽抖动加固独立于导航外壳。
        QTimer.singleShot(30, self._apply_titlebar_tweak)
        try:
            max_button = self.titleBar.maxBtn
            try:
                max_button.clicked.disconnect()
            except Exception:
                pass
            max_button.clicked.connect(self._studio_toggle_maximized)
            self.titleBar.setDoubleClickEnabled(False)
            self.titleBar.mouseDoubleClickEvent = self._studio_titlebar_double_click
        except Exception:
            pass
        # U8：窗口三键是 qfluentwidgets/qframelesswindow 库内控件（无 text/tooltip/
        # objectName），中央扫描兜底取不到名，必须显式命名；语言切换链尾会重设。
        self._apply_titlebar_a11y_names()
        self._harden_titlebar_drag()

        shell_right = QVBoxLayout()
        shell_right.setContentsMargins(0, 0, 0, 0)
        shell_right.setSpacing(0)
        shell_right.addWidget(self._shell_host, 1)

        self.hBoxLayout.setContentsMargins(0, 48, 0, 0)
        self.hBoxLayout.addWidget(self._shell_sidebar, 0)
        self.hBoxLayout.addLayout(shell_right, 1)
        self.hBoxLayout.setStretchFactor(shell_right, 1)

        self._shell_sidebar.routeRequested.connect(self._on_shell_route)
        # W1.7：品牌区折叠按钮与标题栏入口共用同一条状态链（折叠 + 记忆偏好）。
        self._shell_sidebar.toggleRequested.connect(self._toggle_shell_sidebar)
        self._shell_titlebar.toggleRequested.connect(self._toggle_shell_sidebar)
        self._shell_routes = {}
        self._shell_group_labels = []
        self._shell_sidebar.set_expanded(False)

    def _on_shell_route(self, route_key):
        """侧栏点击 → 复用既有 switchTo 路由，业务信号链完全不变。"""
        page = self._shell_routes.get(route_key)
        if page is not None:
            self.switchTo(page)

    def _apply_titlebar_a11y_names(self):
        """U8：窗口三键显式可访问名（随语言重设，幂等）。"""
        for attr, key in (('minBtn', '最小化'), ('maxBtn', '最大化'), ('closeBtn', '关闭')):
            try:
                button = getattr(self.titleBar, attr, None)
                if button is not None:
                    button.setAccessibleName(tr(key))
            except RuntimeError:
                continue

    def _toggle_shell_sidebar(self):
        """标题栏折叠按钮：扩展/收起侧栏并记忆偏好。"""
        if not getattr(self, '_use_shell_nav', False):
            return
        expanded = not self._shell_sidebar.is_expanded()
        self._shell_sidebar.set_expanded(expanded)
        try:
            self.config_manager.update(('appearance', 'nav_expanded'), expanded)
        except Exception:
            pass
        QTimer.singleShot(0, lambda: self._shell_sidebar._sync_capsule(animate=False))
        self.updateGeometry()
        self._shell_host.updateGeometry()

    def _on_shell_interface_changed(self, index):
        """页面栈切换 → 同步侧栏选中胶囊与标题语义条（替代旧原生指示条）。"""
        if not getattr(self, '_use_shell_nav', False):
            return
        widget = self.stackedWidget.widget(index)
        if widget is None:
            return
        self._shell_sidebar.set_current(widget.objectName())
        # V23/G08：chrome 只留品牌 + 全局状态；页面名只由各页 PageHeader 承担，
        # 避免「工作台 / 工作台」重复（title_label 保持可见、字体契约不变）。
        self._shell_titlebar.set_title(APP_NAME)
        self._updateStackedBackground()

    def _refresh_theme_chrome(self):
        from . import materials
        bg = materials.palette()['bg1']
        self.setCustomBackgroundColor(bg, bg)
        for item in self._nav_items:
            item.update()
        if getattr(self, '_use_shell_nav', False):
            self._shell_sidebar.refresh_theme()
            self._shell_titlebar.refresh_theme()
            self._shell_host.refresh_theme()

    def switchTo(self, interface):
        pending = getattr(self, '_first_frame_target', None)
        if pending is not None:
            pending[0].removeEventFilter(self)
        timer = QElapsedTimer()
        timer.start()
        self._first_frame_target = (interface, timer)
        interface.installEventFilter(self)
        super().switchTo(interface)
        interface.update()
        if getattr(self, '_use_shell_nav', False):
            # 新外壳：立即同步选中胶囊与品牌标题（currentChanged 也会再同步一次，幂等）。
            self._shell_sidebar.set_current(interface.objectName())
            self._shell_titlebar.set_title(APP_NAME)

    def eventFilter(self, watched, event):
        pending = getattr(self, '_first_frame_target', None)
        if event.type() == QEvent.Paint and pending is not None and watched is pending[0]:
            watched.removeEventFilter(self)
            self._first_frame_target = None
            # Run after this paint event has completed, including lazy QSS.
            QTimer.singleShot(0, lambda name=watched.objectName(), timer=pending[1]:
                              logging.getLogger(__name__).debug('页面首帧 %s: %d ms', name, timer.elapsed()))
        return super().eventFilter(watched, event)

    @staticmethod
    def _bounded_geometry(rect, available, minimum):
        """将窗口约束在 Qt 提供的可用工作区内，兼容负坐标多屏。"""
        width = max(minimum.width(), min(available.width(), rect.width()))
        height = max(minimum.height(), min(available.height(), rect.height()))
        # 小于最低布局尺寸的远程桌面仍须保留最小尺寸，并将溢出均分到两侧。
        x = (available.x() + (available.width() - width) // 2 if width > available.width()
             else max(available.left(), min(rect.x(), available.right() - width + 1)))
        y = (available.y() + (available.height() - height) // 2 if height > available.height()
             else max(available.top(), min(rect.y(), available.bottom() - height + 1)))
        return QRect(x, y, width, height)

    def _restore_window_geometry(self):
        """首帧前恢复正常窗口位置；副屏已拔除时回到主屏中央。"""
        app = QApplication.instance()
        screens = app.screens()
        primary = app.primaryScreen()
        if primary is None:
            return
        available = primary.availableGeometry()
        saved = self.config_manager.config.get('appearance', {}).get('window_geometry')
        self._restoring_geometry = True
        try:
            rect = None
            if isinstance(saved, dict):
                try:
                    values = [saved[key] for key in ('x', 'y', 'w', 'h')]
                    if not all(isinstance(value, int) and not isinstance(value, bool) for value in values):
                        raise ValueError('invalid geometry')
                    candidate = QRect(*values)
                    if not candidate.isValid():
                        raise ValueError('invalid geometry')
                    candidate.setWidth(max(self.minimumWidth(), candidate.width()))
                    candidate.setHeight(max(self.minimumHeight(), candidate.height()))
                    matches = [(screen, candidate.intersected(screen.availableGeometry())) for screen in screens]
                    matches = [(screen, intersection) for screen, intersection in matches
                               if intersection.width() >= 120 and intersection.height() >= 80]
                    if matches:
                        screen, _intersection = max(matches, key=lambda pair: pair[1].width() * pair[1].height())
                        available = screen.availableGeometry()
                        rect = self._bounded_geometry(candidate, available, self.minimumSize())
                        self._restore_maximized = saved.get('maximized') == 1
                except (KeyError, TypeError, ValueError, OverflowError):
                    pass
            if rect is None:
                rect = QRect(0, 0, min(1400, available.width()), min(900, available.height()))
                rect.moveCenter(available.center())
                self._restore_maximized = False
            self.setGeometry(self._bounded_geometry(rect, available, self.minimumSize()))
        finally:
            self._restoring_geometry = False
            self._geometry_ready = True

    def _save_window_geometry(self):
        """仅保存正常几何与最大化标记，不记录最小化时的坐标。"""
        if not self._geometry_ready or self._restoring_geometry or self.isMinimized():
            return
        try:
            maximized = self.isMaximized()
            rect = self.normalGeometry() if maximized else self.geometry()
            if not rect.isValid():
                rect = self.geometry()
            value = dict(x=int(rect.x()), y=int(rect.y()), w=int(rect.width()), h=int(rect.height()),
                         maximized=int(maximized))
            if self.config_manager.config.get('appearance', {}).get('window_geometry') != value:
                self.config_manager.update(('appearance', 'window_geometry'), value)
        except Exception:
            # Geometry persistence must never prevent a normal or forced shutdown.
            pass

    def _schedule_geometry_save(self):
        save = getattr(self, '_geometry_save', None)
        if (save is not None and self._geometry_ready and not self._restoring_geometry
                and self.isVisible() and not getattr(self, '_closing', False)):
            save.timer.start()

    def on_interface_scale_committed(self, old_scale, new_scale):
        """在冻结更新期间同步导航，保持用户选定的窗口几何。"""
        if getattr(self, '_use_shell_nav', False):
            self._shell_sidebar.refresh_theme()
            self._shell_titlebar.refresh_theme()
            self._shell_host.refresh_theme()
            self._shell_sidebar._sync_capsule(animate=False)

    def _uncaught_exception(self, exc_type, exc, path):
        """未捕获异常：写入口志；主线程内同时提示 UI（子线程只落盘）。"""
        message = tr('未捕获异常已拦截：') + f'{exc_type.__name__}: {exc}' + tr('；现场文件：') + (path or tr('logs 目录'))
        try:
            from PyQt5.QtCore import QThread
            page = getattr(self, 'workspace_page', None)
            if page is None:
                return
            app = QApplication.instance()
            if app is not None and QThread.currentThread() is app.thread():
                page.append_log(message, 'error')
            else:
                page.run_log.write(message, 'error')
        except Exception:
            pass

    def _check_updates(self):
        """启动时可选更新检查：读取配置的版本清单地址，发现新版本提示下载。"""
        updates = self.config_manager.config.get('updates') or {}
        url = str(updates.get('manifest_url') or '').strip()
        if not url or not updates.get('check_on_start', True):
            return
        from core.update_check import check_for_update

        def done(result):
            if not result or self._closing:
                return
            self.workspace_page.append_log(f"发现新版本 v{result['version']}（当前 v{APP_VERSION}），可前往下载更新", 'info')
            InfoBar.info(tr('发现新版本'), tr('v{version} 已发布（当前 v{current}）').format(
                version=result['version'], current=APP_VERSION), parent=self, duration=8000)

        self.workspace_page.jobs.start(lambda: check_for_update(url), done, lambda message: None)

    def _retranslate_shell_chrome(self):
        """新外壳重翻：侧栏分组标题 / 导航项文案 / 折叠提示 / 标题语义条。"""
        sidebar = getattr(self, '_shell_sidebar', None)
        if sidebar is None:
            return
        labels = {
            'workspacePage': tr('工作台'), 'imageGenerationPage': tr('图片生成'),
            'videoCreationPage': tr('视频制作'), 'replicaPage': tr('爆款复刻'),
            'mediaReversePage': tr('图片/视频反推'), 'ecommercePage': tr('电商图制作'),
            'historyPage': tr('任务历史'), 'settingsPage': tr('设置'),
        }
        # 旧轨道 _nav_items 仍保留为测试契约与回滚能力，切语言必须同步重翻，
        # 否则 test_language_switch 断言的 8 项导航文案会残留中文（W1.1 回归）。
        for item, text in zip(getattr(self, '_nav_items', []),
                              [tr('工作台'), tr('图片生成'), tr('视频制作'), tr('爆款复刻'),
                               tr('图片/视频反推'), tr('电商图制作'), tr('任务历史'), tr('设置')]):
            try:
                item.setText(text)
            except Exception:
                pass
        for item in sidebar._items:
            text = labels.get(item._key)
            if text:
                item._text = text
                item.set_expanded(sidebar.is_expanded())
        # R1：关于入口已迁到新侧栏底部，仍随语言总线即时重翻。
        for item in getattr(sidebar, '_bottom_items', ()):
            if item._key == 'about':
                item._text = tr('关于')
                item.set_expanded(sidebar.is_expanded())
        about_item = getattr(self, '_about_item', None)
        if about_item is not None:
            try:
                about_item.setText(tr('关于'))
            except Exception:
                pass
        for label, key in getattr(self, '_shell_group_labels', []):
            try:
                label.setText(tr(key))
            except Exception:
                pass
        for trigger in getattr(sidebar, '_group_triggers', {}).values():
            try:
                trigger.retranslate_ui()
            except RuntimeError:
                pass
        try:
            self._shell_titlebar.menu_button.setToolTip(tr('展开 / 收起导航'))
        except Exception:
            pass
        # V23：语言切换只重翻品牌名；页面标题仍由各页 PageHeader 承担。
        self._shell_titlebar.set_title(APP_NAME)
        # 语言切换可能触发 setWindowTitle 写回原生 label，重翻后再清一次。
        self._hide_native_title()

    def _retranslate_chrome(self):
        """语言切换即时生效：导航项 / 关于入口 / 菜单按钮提示。"""
        if getattr(self, '_use_shell_nav', False):
            self._retranslate_shell_chrome()
            return
        for item, text in zip(getattr(self, '_nav_items', []), [tr('工作台'), tr('图片生成'), tr('视频制作'), tr('爆款复刻'), tr('图片/视频反推'), tr('电商图制作'), tr('任务历史'), tr('设置')]):
            try:
                item.setText(text)
            except Exception:
                pass
        about_item = getattr(self, '_about_item', None)
        if about_item is not None:
            try:
                about_item.setText(tr('关于'))
            except Exception:
                pass
        try:
            avatar = getattr(self, 'user_avatar', None)
            if avatar is not None:
                avatar.setToolTip(tr('当前用户 · 版本信息'))
        except Exception:
            pass

    def _retranslate_pages(self):
        """遍历各页面与关于入口，调用其 retranslate_ui()（有则调，异常兜底）。"""
        for name in ('workspace_page', 'image_generation_page', 'video_creation_page', 'replica_page',
                     'media_reverse_page', 'ecommerce_page', 'history_page', 'settings_page'):
            page = getattr(self, name, None)
            handler = getattr(page, 'retranslate_ui', None)
            if not callable(handler):
                continue
            try:
                handler()
            except Exception:
                # 单个页面重翻失败不得影响其它页面的语言切换。
                pass

    def _retranslate_dynamic_chrome(self):
        """重翻由主窗口持有的动态文案：定时状态、网络校时、下一个定时提示。"""
        try:
            engine = getattr(self, 'schedule_engine', None)
            label = getattr(self, 'next_schedule_label', None)
            if engine is not None and label is not None:
                label.setText(translate_text(engine.next_text()))
        except Exception:
            pass
        try:
            settings = getattr(self, 'settings_page', None)
            clock = getattr(self, 'clock', None)
            if settings is not None and clock is not None:
                settings.update_schedule_state(clock.now(), clock.status)
        except Exception:
            pass
        try:
            from core.version import APP_NAME as _name
            title_label = getattr(self, 'titleLabel', None)
            if title_label is not None:
                title_label.setText(_name)
            self.setWindowTitle(_name)
            # shell 模式：任何窗口标题写回后，原生 titleLabel/iconLabel 都不能重现。
            if getattr(self, '_use_shell_nav', False):
                self._hide_native_title()
        except Exception:
            pass

    def _retranslate_all(self):
        """语言切换全量应用：先外壳，再各页面，最后刷新窗口标题与动态状态。"""
        if getattr(self, '_retranslating_ui', False):
            return
        self._retranslating_ui = True
        try:
            self._retranslate_chrome()
            self._retranslate_pages()
            self._retranslate_dynamic_chrome()
            # U8：重翻后重跑中央扫描，自动取名的 accName 跟随新语言文案。
            self._apply_titlebar_a11y_names()
            fill_accessible_names(self)
            self._last_retranslated_language = current_language()
        finally:
            self._retranslating_ui = False

    def retranslate_ui(self):
        """语言总线回调：整窗（导航 / 页面 / 标题）按当前语言重翻，幂等。"""
        self._retranslate_all()

    def _announce_license(self):
        """启动公告许可状态；首次运行写入试用起点。"""
        from core.licensing import license_status
        status = license_status(self.config_manager.config)
        try:
            self.config_manager.save_config()
        except Exception:
            pass
        detail = translate_text(status['detail'])
        self.workspace_page.append_log(tr('许可状态：') + detail, 'info')
        if status['state'] in {'expired', 'invalid'}:
            InfoBar.warning(tr('许可提示'), detail, parent=self, duration=8000)

    def _settings_generation_changed(self):
        if getattr(self.settings_page, '_applying_saved', False):
            return
        page = self.workspace_page
        previous = page.params_card.model.currentText()
        page.params_card.apply_saved_workspace()
        page._refresh_row_parameters()
        if page.params_card.model.currentText() != previous:
            page.scan_sources()

    def _workspace_generation_changed(self, key, _value):
        if getattr(self.workspace_page.params_card, '_applying_saved', False):
            return
        if key in ('model', 'aspect_ratio', 'resolution', 'duration', 'poll_interval'):
            self.settings_page.apply_saved_generation_defaults()

    def apply_appearance(self):
        """应用外观设置（主题 / 高斯模糊 / 语言），切换立即生效；主题未变化时不重复全量刷新。"""
        config = self.settings_page.config_manager.config.get('appearance', {})
        set_language(config.get('language', '简体中文'))
        # 语言实际变化时由语言总线（MainWindow 已登记）同步重翻；若本次未变化
        # （首次构建 / 仅主题刷新）则在这里补一次幂等重翻，保证界面文案与配置一致。
        if getattr(self, '_last_retranslated_language', None) != current_language():
            self._retranslate_all()
        from .motion import set_reduced_motion
        set_reduced_motion(bool(config.get('reduce_motion', False)))
        # 减弱动效可在运行中切换：同步页变动画对象的时长，便于断言与后续切页。
        transition = getattr(self, 'page_transition', None)
        if transition is not None:
            transition.animation.setDuration(
                SHELL_MOTION['reduced'] if reduced_motion() else SHELL_MOTION['page'])
        try:
            from . import materials
            from .palettes import resolve
            desired = resolve(config.get('theme', 'auto'))
            # T1：开机回读 accent 覆盖（r13 迁移 / 用户选色都靠它生效）
            accent = config.get('accent', '') or None
            before = materials.accent_color()
            materials.set_accent_override(accent)
            accent_changed = materials.accent_color() != before
            if desired != materials.THEME_ID or accent_changed:
                from .theme import apply_ui_mode
                apply_ui_mode(config.get('theme', 'auto'))
        except Exception:
            pass
        # 主题相关的窗口级外观：导航栏底色、自绘背景色、轨道指示条。
        try:
            from . import materials
            bg = materials.palette()['bg1']
            self.setCustomBackgroundColor(bg, bg)
            if getattr(self, '_use_shell_nav', False):
                self._shell_sidebar.refresh_theme()
                self._shell_titlebar.refresh_theme()
                self._shell_host.refresh_theme()
        except Exception:
            pass
        self._apply_interface_scale()
        self._apply_blur_setting(config)

    def _apply_interface_scale(self, *, native_frame=True):
        if getattr(self, '_closing', False):
            return
        app = QApplication.instance()
        scale_setting = self.config_manager.config.get('appearance', {}).get('ui_scale', 'auto')
        if app is None or app.property('interactiveWindowResize'):
            return
        screen = self._dpi_screen or app.primaryScreen()
        base = interface_factors(screen, scale_setting)
        extra_scale = auto_window_scale(self.width(), self.height(), base['z'])
        factors = apply_interface_scale(app, screen, scale_setting, extra_scale=extra_scale)
        self._interface_factors = factors
        self.settings_page.update_interface_scale_status(factors)
        if getattr(self, '_use_shell_nav', False):
            # 新外壳：缩放改变 px()，刷新字体/度量并重算胶囊几何。
            self._shell_sidebar.refresh_theme()
            self._shell_titlebar.refresh_theme()
            self._shell_host.refresh_theme()
            self._shell_sidebar._sync_capsule(animate=False)
        self._frame_margin = None
        self._frame_margins = None
        self._sync_window_frame(native=native_frame)
        responsive = getattr(self, '_responsive_resize', None)
        if responsive is not None:
            responsive.schedule()

    def _apply_auto_window_scale(self):
        if getattr(self, '_closing', False):
            return
        app = QApplication.instance()
        ui_scale = self.config_manager.config.get('appearance', {}).get('ui_scale', 'auto')
        if app is None or app.property('interactiveWindowResize'):
            return
        screen = self._dpi_screen or app.primaryScreen()
        base = interface_factors(screen, ui_scale)
        extra = auto_window_scale(self.width(), self.height(), base['z'])
        current = getattr(self, '_interface_factors', None)
        if current is not None and current.get('z') == extra and current.get('dpi') == base['dpi']:
            return
        self._apply_interface_scale(native_frame=False)

    def _apply_blur_setting(self, config=None):
        if getattr(self, '_closing', False):
            return
        config = config if config is not None else self.settings_page.config_manager.config.get('appearance', {})
        enabled = bool(config.get('blur', False))
        from . import materials
        # R10：玻璃开关同时驱动卡片/悬浮岛的不透明兜底（无透明、无模糊），
        # 并在切换后立即重绘所有 GlassSurface，避免残留旧态半透明像素。
        materials.set_glass_enabled(enabled)
        for surface in self.findChildren(GlassSurface):
            surface.update()
        self._backdrop.bind(int(self.winId()))
        previous = self._backdrop.backend
        if self._backdrop.configure(enabled, materials.acrylic_tint(), not materials.is_light()):
            self._glass_material = self._backdrop.backend
            if not self._backdrop.dragging:
                self._present_backdrop()
            if previous != self._backdrop.backend:
                self.workspace_page.append_log(tr('窗口玻璃后端：') + f'{self._backdrop.backend}（Windows build {self._backdrop.api.build}）', 'info')

    def _interactive_move_resize(self, entering):
        backdrop = getattr(self, '_backdrop', None)
        if backdrop is None or getattr(self, '_closing', False):
            return
        app = QApplication.instance()
        was_dragging = backdrop.dragging
        if entering and not was_dragging:
            app.setProperty('interactiveWindowResize', True)
            self._auto_scale_resize.stop()
            for call in self.findChildren(CoalescedCall):
                call.suspend()
            self._responsive_resize.schedule()
            from .motion import WidgetMotion
            for motion in self.findChildren(WidgetMotion):
                motion.reset()
        previous = backdrop._applied
        changed = backdrop.begin_drag(self._prepare_drag_background) if entering else backdrop.end_drag()
        if not entering and was_dragging:
            app.setProperty('interactiveWindowResize', False)
            # Commit the final window scale before pending page callbacks can
            # observe the resized viewport with the previous scale.
            self._auto_scale_resize.stop()
            self._apply_auto_window_scale()
            for call in self.findChildren(CoalescedCall):
                call.resume()
        if changed:
            self._glass_material = backdrop.backend
            if not entering:
                self._drag_background = None
                if backdrop.backend == 'dwm' and backdrop.paint_mode == 'clear' and previous == backdrop._applied:
                    self._material_repaint.schedule()
                else:
                    self._present_backdrop()

    def _present_backdrop(self):
        self._material_repaint.timer.stop()
        if self.isVisible():
            self.repaint()
            self._backdrop.api.redraw(self._backdrop.hwnd)
        else:
            self.update()

    def _prepare_drag_background(self):
        self._material_repaint.timer.stop()
        if self._backdrop.backend == 'legacy':
            self._drag_background = legacy_background_snapshot(self)
        self.repaint()

    def _recover_drag_on_idle(self):
        if not self._closing and self._backdrop.dragging:
            if self._backdrop.api.is_move_resize_active(self._backdrop.hwnd) is False:
                self._interactive_move_resize(False)

    def _repaint_material(self):
        if not self._closing:
            self.update()

    def _harden_titlebar_drag(self) -> None:
        """标题栏拖拽加固：7px 位移阈值，杜绝点击手抖被误判为“拖动窗口”。

        库原实现会在每个鼠标移动事件上触发 startSystemMove（SC_MOVE），
        点击最大化按钮时的手指细微抖动都可能让窗口开始跟随鼠标漂移。
        这里加阈值：位移不足 7px 的移动一律不启动窗口移动；超过阈值后
        维持库原有的“每次移动调用一次”行为，拖动体验不变。
        """
        try:
            bar = self.titleBar
            state = {'press': None, 'seen': False}
            original_press = bar.mousePressEvent
            original_move = bar.mouseMoveEvent
            original_release = getattr(bar, 'mouseReleaseEvent', None)

            def guarded_press(event):
                if event.button() == Qt.LeftButton:
                    state['press'] = event.pos()
                    state['seen'] = True
                return original_press(event)

            def guarded_move(event):
                try:
                    if event.buttons() & Qt.LeftButton:
                        if not state['seen'] or state['press'] is None:
                            # 未收到按下（例如被其它控件吞掉）：先记录参考点，不触发移动。
                            state['press'] = event.pos()
                            state['seen'] = True
                            return None
                        delta = event.pos() - state['press']
                        if delta.manhattanLength() < 7 or not bar.canDrag(event.pos()):
                            return None
                    return original_move(event)
                except Exception:
                    return original_move(event)

            def guarded_release(event):
                state['press'] = None
                state['seen'] = False
                if original_release is not None:
                    return original_release(event)
                return None

            bar.mousePressEvent = guarded_press
            bar.mouseMoveEvent = guarded_move
            bar.mouseReleaseEvent = guarded_release
        except Exception:
            pass

    @staticmethod
    def _rail_margins(margins: QMargins) -> QMargins:
        # Preserve native margins inside the compact row's 48px click area.
        return QMargins(margins.left() + px(8), margins.top(), margins.right(), margins.bottom())

    def _apply_windows_material(self) -> str:
        """Apply the configured native backdrop without opaque material overdraw."""
        self._apply_blur_setting()
        return self._glass_material

    def _window_margins_px(self):
        state = self.windowState()
        if state & Qt.WindowFullScreen:
            return 0
        if state & Qt.WindowMaximized:
            return 0
        return px(self._window_margin)

    def _native_window_is_maximized(self) -> bool:
        if sys.platform != 'win32':
            return False
        try:
            from qframelesswindow.utils.win32_utils import isMaximized
            return bool(isMaximized(self.winId()))
        except Exception:
            return False

    def _refresh_native_window_frame(self) -> None:
        """让无边框窗口在状态切换后重新计算 Win32 非客户区。"""
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            import win32con
            import win32gui

            hwnd = int(self.winId())
            style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
            if getattr(self, '_isResizeEnabled', True) and not style & win32con.WS_THICKFRAME:
                win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style | win32con.WS_THICKFRAME)
            flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, flags)
        except Exception:
            pass

    def _resize_hit_test(self, point, size=None):
        if (getattr(self, '_closing', False) or not getattr(self, '_isResizeEnabled', True)
                or self.windowState() & (Qt.WindowMaximized | Qt.WindowFullScreen | Qt.WindowMinimized)):
            return 0
        return resize_hit_test(point, self.size() if size is None else size)

    def nativeEvent(self, event_type, message):
        if sys.platform == 'win32':
            from ctypes import c_short
            from ctypes.wintypes import MSG
            import win32con
            import win32gui

            native_message = MSG.from_address(int(message))
            if native_message.hWnd and native_message.message in (WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE):
                self._interactive_move_resize(native_message.message == WM_ENTERSIZEMOVE)
            if native_message.hWnd and native_message.message == win32con.WM_NCHITTEST:
                screen_point = (
                    c_short(native_message.lParam & 0xffff).value,
                    c_short((native_message.lParam >> 16) & 0xffff).value,
                )
                client_point = win32gui.ScreenToClient(native_message.hWnd, screen_point)
                client_rect = win32gui.GetClientRect(native_message.hWnd)
                ratio = self.devicePixelRatioF()
                point = QPointF(client_point[0] / ratio, client_point[1] / ratio)
                size = QSizeF((client_rect[2] - client_rect[0]) / ratio,
                             (client_rect[3] - client_rect[1]) / ratio)
                hit = self._resize_hit_test(point, size)
                if hit:
                    return True, hit
        result = super().nativeEvent(event_type, message)
        if (sys.platform == 'win32' and native_message.message == win32con.WM_NCCALCSIZE
                and result == (True, win32con.WVR_REDRAW)):
            return True, 0
        return result

    def _sync_window_state_controls(self) -> None:
        try:
            state = self.windowState()
            maximized = (
                bool(state & Qt.WindowFullScreen)
                or bool(state & Qt.WindowMaximized)
            )
            self.titleBar.maxBtn.setMaxState(maximized)
        except Exception:
            pass

    def _sync_window_frame(self, native=True) -> None:
        """把标题栏与内容同步到圆角内缩区，并在最大化时放大到整屏。"""
        margin = self._window_margins_px()
        # shell 模式把整壳让到原生 titleBar 下方；非 shell 维持原样。
        top_margin = margin
        if getattr(self, '_use_shell_nav', False):
            top_margin += self.titleBar.height()
        frame_margins = (margin, top_margin, margin, margin)
        if self._frame_margins != frame_margins:
            self._frame_margins = frame_margins
            self._frame_margin = margin  # 保留旧属性语义：窗口外圈 margin
            try:
                self.hBoxLayout.setContentsMargins(*frame_margins)
            except Exception:
                pass
        try:
            geometry = (margin, margin, max(0, self.width() - 2 * margin), self.titleBar.height())
            if self.titleBar.geometry().getRect() != geometry:
                self.titleBar.setGeometry(*geometry)
        except Exception:
            pass
        backdrop = getattr(self, '_backdrop', None)
        if native and not (backdrop is not None and backdrop.dragging):
            self._refresh_native_window_frame()
        if backdrop is not None and backdrop.enabled and backdrop.dragging:
            self._material_repaint.schedule()
        else:
            self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_window_frame(native=False)
        app = QApplication.instance()
        if (getattr(self, '_auto_scale_resize', None) is not None
                and not (app is not None and app.property('interactiveWindowResize'))):
            self._auto_scale_resize.start()
        responsive = getattr(self, '_responsive_resize', None)
        if responsive is not None:
            responsive.schedule()
        self._schedule_geometry_save()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._schedule_geometry_save()

    def _apply_responsive_window(self):
        """Keep the full navigation reachable without stealing narrow content width."""
        if getattr(self, '_closing', False) or self._backdrop.dragging:
            return
        try:
            from .shell.tokens import BREAK_COLLAPSE, BREAK_EXPAND
            lw = logical_width(self.width())
            # W5 三段滞回：窄于 1200 强制折叠，宽于 1400 恢复展开，中间保持当前状态。
            if lw < BREAK_COLLAPSE:
                narrow = True
                expanded_target = False
            elif lw > BREAK_EXPAND:
                narrow = False
                expanded_target = True
            else:
                narrow = False  # 滞回带内不改窄档语义（设置页按自身 1200 判据另算）
                expanded_target = None
            if getattr(self, '_use_shell_nav', False):
                sidebar = getattr(self, '_shell_sidebar', None)
                if sidebar is not None and expanded_target is not None \
                        and sidebar.is_expanded() != expanded_target:
                    sidebar.set_expanded(expanded_target)
            settings = getattr(self, 'settings_page', None)
            apply_layout = getattr(settings, 'apply_responsive_layout', None)
            if apply_layout is not None:
                # 设置页窄档改上下堆叠：断点与整壳侧栏同一判据，避免两处各算一套。
                apply_layout(narrow)
            self._sync_window_frame(native=False)
        except (AttributeError, RuntimeError):
            pass

    def showEvent(self, event):
        super().showEvent(event)
        # U8：中央可访问名扫描（幂等；弹开与切页后新控件也会被后续 show 覆盖）。
        install_a11y_filter()
        # U9：运行期新建控件（弹窗 / 动态行）的套皮兜底，紧跟补名钩子安装。
        install_skin_filter()
        fill_accessible_names(self)
        if self._restore_maximized:
            self._restore_maximized = False
            self.showMaximized()
        self._connect_screen_signals()
        if hasattr(self, '_material_repaint'):
            self._apply_blur_setting()

    def event(self, event):
        if event.type() == QEvent.WinIdChange and hasattr(self, '_material_repaint'):
            QTimer.singleShot(0, self._apply_blur_setting)
        return super().event(event)

    def _connect_screen_signals(self):
        if getattr(self, '_closing', False):
            return
        handle = self.windowHandle()
        if handle is None or handle is self._dpi_window_handle:
            return
        self._disconnect_screen_signals()
        self._dpi_window_handle = handle
        handle.screenChanged.connect(self._on_screen_changed)
        self._on_screen_changed(handle.screen())

    def _disconnect_screen_signals(self):
        if self._dpi_screen is not None:
            try:
                self._dpi_screen.logicalDotsPerInchChanged.disconnect(self._on_screen_dpi_changed)
            except (TypeError, RuntimeError):
                pass
        if self._dpi_window_handle is not None:
            try:
                self._dpi_window_handle.screenChanged.disconnect(self._on_screen_changed)
            except (TypeError, RuntimeError):
                pass
        self._dpi_screen = None
        self._dpi_window_handle = None

    def _on_screen_changed(self, screen):
        if getattr(self, '_closing', False):
            return
        if screen is not self._dpi_screen:
            if self._dpi_screen is not None:
                try:
                    self._dpi_screen.logicalDotsPerInchChanged.disconnect(self._on_screen_dpi_changed)
                except (TypeError, RuntimeError):
                    pass
            self._dpi_screen = screen
            if screen is not None:
                screen.logicalDotsPerInchChanged.connect(self._on_screen_dpi_changed)
        self._log_screen_factors('screen-changed')
        self._apply_interface_scale()

    def _on_screen_dpi_changed(self, _dpi):
        self._log_screen_factors('logical-dpi-changed')
        self._apply_interface_scale()

    def _log_screen_factors(self, reason):
        """Record logical screen metrics independently of the extra interface scale."""
        if self._dpi_screen is None or getattr(self, '_closing', False):
            return
        factors = screen_factors(self._dpi_screen)
        self.workspace_page.append_log(
            f"Screen metrics ({reason}): {self._dpi_screen.name()} · dpi={factors['dpi']:.3f} · "
            f"logical={factors['logical_width']}x{factors['logical_height']} · "
            f"available={factors['available_width']}x{factors['available_height']}", 'info')

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            QTimer.singleShot(0, self._sync_window_frame)
            QTimer.singleShot(0, self._sync_window_state_controls)
            self._schedule_geometry_save()

    def _apply_titlebar_tweak(self):
        """Keep the title at its usual position with the brand's regular 14px font."""
        try:
            title_bar = self.titleBar
            if getattr(title_bar, '_studio_gap', False):
                return
            layout = getattr(title_bar, 'hBoxLayout', None) or title_bar.layout()
            if layout is None:
                return
            title_widget = None
            want = self.windowTitle()
            for index in range(layout.count()):
                item = layout.itemAt(index)
                widget = item.widget() if item is not None else None
                if widget is not None and hasattr(widget, 'text') and callable(getattr(widget, 'text', None)) and widget.text() == want:
                    title_widget = widget
                    break
            if title_widget is None:
                for index in range(layout.count()):
                    item = layout.itemAt(index)
                    widget = item.widget() if item is not None else None
                    if widget is not None and hasattr(widget, 'text') and callable(getattr(widget, 'text', None)) and widget.text():
                        title_widget = widget
                        break
            if title_widget is None:
                return
            # 空白的标题图标隐藏，避免与导航徽标争抢左侧区域。
            for index in range(layout.count()):
                item = layout.itemAt(index)
                widget = item.widget() if item is not None else None
                if (widget is not None and widget is not title_widget
                        and hasattr(widget, 'text') and callable(getattr(widget, 'text', None))
                        and not widget.text()):
                    widget.hide()
            # 标题移到徽标右侧：目标 titlebar 坐标 x=80（绝对 88 × 徽标右缘 ~62 + 26px 间距）。
            target_x = 80
            for _ in range(2):
                try:
                    layout.activate()
                except Exception:
                    pass
                extra = target_x - title_widget.x()
                if extra <= 0:
                    break
                layout.insertSpacing(layout.indexOf(title_widget), extra)
            title_widget.setStyleSheet('font-size:14px; font-weight:400; background:transparent;')
            title_bar._studio_gap = True
        except Exception:
            pass

    def _studio_titlebar_double_click(self, event):
        if event.button() == Qt.LeftButton and self.titleBar.canDrag(event.pos()):
            self._studio_toggle_maximized()
            event.accept()
            return
        event.ignore()

    def _studio_toggle_maximized(self):
        """标题栏按钮切换全屏，并可靠恢复到进入全屏前的窗口状态。"""
        target_fullscreen = not self.isFullScreen()
        self._max_toggle_generation = getattr(self, '_max_toggle_generation', 0) + 1
        generation = self._max_toggle_generation
        self._apply_fullscreen_state(target_fullscreen)
        self._release_titlebar_mouse()
        QTimer.singleShot(160, lambda: self._verify_fullscreen_state(target_fullscreen, generation))

    def _apply_max_state(self, maximized: bool):
        """保留给外部调用方的 Qt 最大化兼容入口。"""
        if self.isFullScreen():
            self.showNormal()
        if maximized:
            self.showMaximized()
        else:
            self.showNormal()
        self._sync_window_state_controls()
        QTimer.singleShot(0, self._sync_window_frame)
        QTimer.singleShot(40, self._sync_window_frame)
        self.update()

    def _screen_geometry(self, fullscreen: bool):
        screen = self.windowHandle().screen() if self.windowHandle() is not None else QApplication.primaryScreen()
        if screen is None:
            return None
        return screen.geometry() if fullscreen else screen.availableGeometry()

    def _window_geometry_matches(self, fullscreen: bool) -> bool:
        target = self._screen_geometry(fullscreen)
        if target is None:
            return True
        actual = self.geometry()
        return (
            abs(actual.x() - target.x()) <= 2
            and abs(actual.y() - target.y()) <= 2
            and abs(actual.width() - target.width()) <= 2
            and abs(actual.height() - target.height()) <= 2
        )

    def _fullscreen_state_matches(self, target_fullscreen: bool) -> bool:
        if self.isFullScreen() != target_fullscreen:
            return False
        if target_fullscreen:
            return self._window_geometry_matches(True)
        return self.isMaximized() == bool(self._fullscreen_restore_maximized)

    def _apply_fullscreen_state(self, fullscreen: bool):
        if fullscreen:
            if not self.isFullScreen():
                self._fullscreen_restore_maximized = self.isMaximized()
                normal_geometry = self.normalGeometry()
                if normal_geometry.isValid():
                    self._fullscreen_restore_geometry = normal_geometry
                elif not self.isMaximized() and self.geometry().isValid():
                    self._fullscreen_restore_geometry = self.geometry()
            if self.isMaximized():
                self.showNormal()
            self.showFullScreen()
        else:
            restore_maximized = bool(self._fullscreen_restore_maximized)
            restore_geometry = self._fullscreen_restore_geometry
            self.showNormal()
            if restore_maximized:
                self.showMaximized()
            elif restore_geometry is not None and restore_geometry.isValid():
                self.setGeometry(restore_geometry)
        self._sync_window_state_controls()
        QTimer.singleShot(0, self._sync_window_frame)
        QTimer.singleShot(40, self._sync_window_frame)
        self.update()

    def _verify_fullscreen_state(self, target_fullscreen: bool, generation=None, attempt=0):
        try:
            if generation is not None and generation != getattr(self, '_max_toggle_generation', 0):
                return
            if self._fullscreen_state_matches(target_fullscreen):
                self._sync_window_state_controls()
                self._sync_window_frame()
                if not target_fullscreen:
                    self._fullscreen_restore_geometry = None
                    self._fullscreen_restore_maximized = False
                return
            if attempt < 2:
                self._apply_fullscreen_state(target_fullscreen)
                QTimer.singleShot(
                    100,
                    lambda: self._verify_fullscreen_state(target_fullscreen, generation, attempt + 1),
                )
                return
            if attempt >= 3:
                self._sync_window_state_controls()
                self._sync_window_frame()
                return
            if not target_fullscreen:
                self._force_max_state_win32(bool(self._fullscreen_restore_maximized))
            self._apply_fullscreen_state(target_fullscreen)
            QTimer.singleShot(
                100,
                lambda: self._verify_fullscreen_state(target_fullscreen, generation, attempt + 1),
            )
        except Exception:
            pass

    def _verify_max_state(self, target_max: bool, generation=None):
        try:
            if generation is not None and generation != getattr(self, '_max_toggle_generation', 0):
                # 后续又发生了新的切换，旧校验不得推翻新的意图（快速连点竞态）。
                return
            state_matches = (
                self.isMaximized() == target_max
                and not self.isFullScreen()
                and (not target_max or self._window_geometry_matches(False))
            )
            if not state_matches:
                self._apply_max_state(target_max)
                state_matches = (
                    self.isMaximized() == target_max
                    and not self.isFullScreen()
                    and (not target_max or self._window_geometry_matches(False))
                )
                if not state_matches:
                    self._force_max_state_win32(target_max)
                    QTimer.singleShot(0, self._sync_window_frame)
                    QTimer.singleShot(40, self._sync_window_frame)
                    QTimer.singleShot(120, lambda: self._verify_max_state(target_max, generation))
        except Exception:
            pass

    def _release_titlebar_mouse(self):
        """点击最大化后主动释放左键状态（对齐 qframelesswindow 原处理，防后续点击被吞）。"""
        try:
            if sys.platform == 'win32':
                from qframelesswindow.utils.win32_utils import releaseMouseLeftButton
                releaseMouseLeftButton(self.winId())
        except Exception:
            pass

    def _force_max_state_win32(self, maximized: bool):
        """Win32 兜底：绕过 Qt 状态直接用系统命令最大化/还原。"""
        try:
            if sys.platform != 'win32':
                return
            import ctypes
            sw = 3 if maximized else 9  # SW_MAXIMIZE / SW_RESTORE
            ctypes.windll.user32.ShowWindow(int(self.winId()), sw)
        except Exception:
            pass

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        margin = self._window_margins_px()
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        if margin:
            painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        radius = px(self._window_radius) if margin else 0
        rect = QRectF(self.rect()).adjusted(margin, margin, -margin, -margin)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.setClipPath(path)
        backdrop = getattr(self, '_backdrop', None)
        mode = backdrop.paint_mode if backdrop is not None else 'gradient'
        if mode == 'clear':
            painter.setCompositionMode(QPainter.CompositionMode_Source)
            painter.fillRect(rect, QColor(0, 0, 0, 1))
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        elif mode == 'tint':
            if self._drag_background is not None:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.setCompositionMode(QPainter.CompositionMode_Source)
                painter.drawPixmap(rect, self._drag_background, QRectF(self._drag_background.rect()))
                painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            else:
                paint_window_tint(painter, rect)
        elif backdrop is not None and backdrop.dragging:
            if self._drag_background is None:
                self._drag_background = window_background_snapshot(rect.size(), self.devicePixelRatioF())
            painter.drawPixmap(rect, self._drag_background, QRectF(self._drag_background.rect()))
        else:
            paint_background(painter, rect, opaque=True)
        painter.setClipping(False)
        if margin:
            # 1px 高光描边，让圆角边缘在深色桌面上有物理厚度感。
            from .materials import frame_line_color
            painter.setPen(frame_line_color())
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def _setup_pages(self) -> None:
        self.workspace_page = WorkspacePage(self.config_manager)
        self.image_generation_page = ImageGenerationPage(self.config_manager)
        self.video_creation_page = VideoCreationPage(self.config_manager)
        self.replica_page = ReplicaPage(self.config_manager)
        self.media_reverse_page = MediaReversePage(self.config_manager)
        self.ecommerce_page = EcommercePage(self.config_manager)
        self.history_page = HistoryPage(self.workspace_page.append_log, self.config_manager)
        self.settings_page = SettingsPage(self.config_manager, self.workspace_page.append_log)
        self.video_creation_page.navigate_workspace.connect(
            lambda: self.switchTo(self.workspace_page))
        self.video_creation_page.open_settings_requested.connect(
            lambda: self.switchTo(self.settings_page))
        self.settings_page.debug_mode_changed.connect(self.workspace_page.set_debug_mode)
        self.workspace_page.task_manager.pool_updated.connect(self.settings_page.update_pool_state)
        self.settings_page.task_settings_changed.connect(self.workspace_page.params_card.refresh_task_settings)
        self.workspace_page.params_card.values_changed.connect(self.settings_page.refresh_task_settings)
        self.settings_page.pool_enabled.checkedChanged.connect(self.workspace_page.params_card.refresh_pool_hint)
        self.settings_page.strategy.currentTextChanged.connect(self.workspace_page.params_card.refresh_pool_hint)
        self.workspace_page.history_changed.connect(self.history_page.update_history)
        self.image_generation_page.history_changed.connect(self.history_page.refresh_records)
        video_history_changed = getattr(self.video_creation_page, 'history_changed', None)
        if video_history_changed is not None:
            video_history_changed.connect(self.history_page.refresh_records)
        self.ecommerce_page.history_records_changed.connect(self.history_page.refresh_records)
        self.replica_page.history_changed.connect(self.history_page.refresh_records)
        self.replica_page.navigate_history.connect(self.history_page.refresh_records)
        self.replica_page.navigate_history.connect(lambda: self.switchTo(self.history_page))
        self.history_page.redownload_requested.connect(self.workspace_page.redownload)
        self.history_page.resolve_requested.connect(self.workspace_page.resolve_submission)
        self.history_page.batch_resolve_requested.connect(self.workspace_page.resolve_submissions)
        self.history_page.regenerate_requested.connect(self.workspace_page.regenerate)
        self.history_page.create_requested.connect(lambda: self.switchTo(self.workspace_page))
        self.history_page.delete_requested.connect(self.workspace_page.delete_history_records)
        self.history_page.view_ecommerce_group.connect(self._view_ecommerce_history_group)
        self.history_page.view_replica_project.connect(self._view_replica_history_project)
        self.history_page.ecommerce_delete_requested.connect(self._delete_ecommerce_history_groups)
        self.history_page.clean_cache_requested.connect(self.workspace_page.clean_cache_now)
        # 页面通过 addSubInterface 注册：旧导航项用于保留测试契约与回滚能力（整体已隐藏），
        # 新 ShellSideBar 则作为界面上唯一可见的侧栏接管导航。
        self._nav_items = [
            self.addSubInterface(self.workspace_page, FIF.HOME, tr('工作台')),
            self.addSubInterface(self.image_generation_page, FIF.PHOTO, tr('图片生成')),
            self.addSubInterface(self.video_creation_page, FIF.CAMERA, tr('视频制作')),
            self.addSubInterface(self.replica_page, FIF.MOVIE, tr('爆款复刻')),
            self.addSubInterface(self.media_reverse_page, FIF.SYNC, tr('图片/视频反推')),
            self.addSubInterface(self.ecommerce_page, ShoppingBagIcon(), tr('电商图制作')),
            self.addSubInterface(self.history_page, FIF.HISTORY, tr('任务历史')),
            self.addSubInterface(self.settings_page, FIF.SETTING, tr('设置')),
        ]
        if getattr(self, '_use_shell_nav', False):
            self._build_shell_navigation()
        self.workspace_page.navigation_requested.connect(lambda route: self.switchTo({
            'workspace': self.workspace_page, 'history': self.history_page, 'settings': self.settings_page}[route]))

    def _build_shell_navigation(self):
        """按分组构建 ShellSideBar 导航：路由键 = 页面对象名，文案随语言重翻。"""
        from PyQt5.QtWidgets import QLabel
        pages = {
            'workspacePage': self.workspace_page,
            'imageGenerationPage': self.image_generation_page,
            'videoCreationPage': self.video_creation_page,
            'replicaPage': self.replica_page,
            'mediaReversePage': self.media_reverse_page,
            'ecommercePage': self.ecommerce_page,
            'historyPage': self.history_page,
            'settingsPage': self.settings_page,
        }
        for group_text, routes in self._SHELL_NAV_GROUPS:
            group_widget = self._shell_sidebar.add_group(tr(group_text))
            label = group_widget.findChild(QLabel, 'shellNavGroupLabel')
            if label is not None:
                self._shell_group_labels.append((label, group_text))
            for route, text, icon_name in routes:
                page = pages[route]
                self._shell_routes[route] = page
                self._shell_sidebar.add_item(route, tr(text), self._shell_icon(icon_name),
                                             group=group_widget)
        # E1-06：偏好顺序只改侧栏视觉顺序，_shell_routes / switchTo 完全不动。
        try:
            self._shell_sidebar.restore_order(
                self.config_manager.config.get('appearance', {}).get('nav_order'))
        except Exception:
            pass
        # R1/G17：旧 navigationInterface 彻底不再 addItem；关于迁移到新侧栏
        # 底部非关键区，不参与路由选择，只负责打开关于对话框。
        self._about_item = self._shell_sidebar.add_bottom_item(
            'about', tr('关于'), FIF.INFO, self.show_about)
        # 恢复上次展开状态（记忆化）。
        try:
            if self.config_manager.config.get('appearance', {}).get('nav_expanded'):
                self._shell_sidebar.set_expanded(True)
        except Exception:
            pass
        # G01：启动即须有一个选中项，否则胶囊与字重线索在首次点击前完全不存在。
        current = self.stackedWidget.currentWidget()
        first_route = current.objectName() if current is not None else next(iter(self._shell_routes), None)
        if first_route in self._shell_routes:
            self._shell_sidebar.set_current(first_route, animate=False)

    def _view_ecommerce_history_group(self, group_id):
        self.switchTo(self.ecommerce_page)
        self.ecommerce_page._view_history_group(group_id)

    def _view_replica_history_project(self, project_id):
        self.switchTo(self.replica_page)
        self.replica_page.open_project(project_id)

    def _delete_ecommerce_history_groups(self, group_ids):
        store = self.config_manager.ecommerce_store()
        for group_id in group_ids:
            store.delete_group(group_id)
        self.history_page.refresh_records()
        self.ecommerce_page._queue_history_refresh()

    def show_about(self) -> None:
        from PyQt5.QtWidgets import QLabel
        from .components.brand_widgets import logo_pixmap
        detail = (tr('版本 v{version}').format(version=APP_VERSION) + '\n'
                  + tr('产品批处理 · 定时执行 · GitHub同步') + '\n'
                  + tr('多模型调度 · 自动重试 · 并发生成 · 自动下载'))
        dialog = Dialog(tr('关于') + ' ' + APP_NAME, detail, self)
        dialog.setWindowIcon(self.windowIcon())
        badge = QLabel()
        badge.setPixmap(logo_pixmap(56))
        badge.setFixedSize(56, 56)
        badge.setAlignment(Qt.AlignCenter)
        try:
            dialog.textLayout.insertWidget(0, badge, 0, Qt.AlignHCenter)
        except Exception:
            pass
        dialog.exec_()

    def _setup_schedule(self, network_time):
        self.clock = NetworkClock()
        self.schedule_engine = ScheduleEngine(self.config_manager, now=self.clock.now, log=self.workspace_page.append_log)
        self.next_schedule_label = CaptionLabel(translate_text(self.schedule_engine.next_text()))
        self.workspace_page.status_row.addWidget(self.next_schedule_label)
        self._scheduled_batch = False
        self.settings_page.schedule_changed.connect(self._schedule_changed)
        self.workspace_page.task_manager.all_finished.connect(self._scheduled_finished)
        self.schedule_timer = QTimer(self)
        self.schedule_timer.setInterval(1000)
        self.schedule_timer.timeout.connect(self._schedule_tick)
        self.schedule_timer.start()
        if network_time:
            QTimer.singleShot(0, self._calibrate_clock)
        else:
            self.clock.status = tr('系统时间（未启用网络校时）')
        self.settings_page.update_schedule_state(self.clock.now(), self.clock.status)

    def _calibrate_clock(self):
        if self._closing:
            return
        def done(sample):
            self.clock.apply(sample)
            if abs(sample['offset']) >= 60:
                self.schedule_engine.configure(reset=True)
            self.workspace_page.append_log(self.clock.status, 'info')
            self._schedule_tick()
        def failed(message):
            self.clock.use_system_time()
            self.workspace_page.append_log(message, 'warning')
            self.settings_page.update_schedule_state(self.clock.now(), self.clock.status)
        self.settings_page.jobs.start(self.clock.sample, done, failed)

    def _schedule_changed(self):
        self.schedule_engine.configure(reset=True)
        self._schedule_tick()

    def _schedule_tick(self):
        if self._closing:
            return
        workspace = self.workspace_page
        busy = workspace.task_manager.is_running or workspace._redownloading
        if self.schedule_engine.tick(busy=busy):
            workspace.start_generation()
            self._scheduled_batch = workspace.task_manager.is_running
        self.next_schedule_label.setText(translate_text(self.schedule_engine.next_text()))
        self.settings_page.update_schedule_state(self.clock.now(), self.clock.status)

    def _scheduled_finished(self, *_):
        scheduled, self._scheduled_batch = self._scheduled_batch, False
        tasks = self.workspace_page.task_manager.tasks
        if scheduled and tasks and self.config_manager.config['schedule']['after_finish'] == 'close' and not any(t.get('status') == 'cancelled' for t in tasks):
            self.workspace_page.append_log(tr('定时队列全部结束，自动关闭软件'), 'info')
            QTimer.singleShot(100, self.close)

    def _background_busy(self):
        return (self.workspace_page.task_manager.is_running or self.workspace_page.jobs.busy
                or self.workspace_page.history_jobs.busy or self.workspace_page.log_drawer.jobs.busy
                or self.history_page.jobs.busy
                or bool(self.workspace_page._history_pending)
                or self.settings_page.jobs.busy or self.model_catalog.jobs.busy
                or self.image_generation_page.has_running_workers()
                or self.replica_page.has_active_tasks()
                or bool(getattr(self.video_creation_page, 'has_running_workers', lambda: False)()))

    def _close_child_dialogs(self):
        """Reject all child dialogs so no modal loop can hold the app open."""
        workspace = getattr(self, 'workspace_page', None)
        if workspace is not None:
            workspace._close_child_dialogs()
        try:
            from PyQt5.QtWidgets import QDialog
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QDialog) and widget is not self:
                    try:
                        widget.done(0)
                        widget.close()
                        safe_delete_dialog(widget)
                    except RuntimeError:
                        pass
        except Exception:
            pass

    def closeEvent(self, event):
        self._save_window_geometry()
        self._geometry_save.timer.stop()
        # Images already submitted may be billable: wait for their result/timeout.
        # Keep this guard separate from the existing workspace shutdown sequence.
        if self.ecommerce_page.busy:
            event.ignore()
            self.ecommerce_page.cancel_generation()
            if not getattr(self, '_ecommerce_close_pending', False):
                self._ecommerce_close_pending = True
                self.ecommerce_page.idle.connect(self.close)
            return
        self._disconnect_screen_signals()
        if self._move_resize_dispatcher is not None:
            try:
                self._move_resize_dispatcher.aboutToBlock.disconnect(self._recover_drag_on_idle)
            except (TypeError, RuntimeError):
                pass
            self._move_resize_dispatcher = None
        self._material_repaint.timer.stop()
        if self._backdrop.dragging:
            QApplication.instance().setProperty('interactiveWindowResize', False)
        self._backdrop.close()
        if self._closing:
            if self.replica_page.has_active_tasks():
                event.ignore()
                return
            self._close_child_dialogs()
            # 接受第二次关闭事件即可让主窗口正常退出。这里不能提前调用
            # QApplication.quit()，否则共享进程中的后续 QDialog.exec_()
            # 会立即返回；真实应用会在最后一个可见顶层窗口关闭后自动退出。
            event.accept()
            return
        self._close_child_dialogs()
        self.schedule_timer.stop()
        # Cancel image-generation workers before the stacked pages are torn down.
        self.image_generation_page.shutdown_workers()
        shutdown_video = getattr(self.video_creation_page, 'shutdown_workers', None)
        if callable(shutdown_video):
            shutdown_video()
        self.replica_page.shutdown_workers()
        self.media_reverse_page.shutdown_workers()
        self.history_page.jobs.request_stop()
        self.settings_page.stop_timers()
        self.model_catalog.shutdown()
        if self._background_busy():
            event.ignore()
            if not self._closing:
                self._closing = True
                self.workspace_page.shutdown()
                self.settings_page.setEnabled(False)
                self.settings_page.setToolTip(tr('正在安全退出，等待后台任务完成后关闭'))
                self.workspace_page.append_log(tr('正在安全退出，等待后台请求返回或超时...'), 'warning')
                self._close_deadline = time.monotonic() + 3.0
                self._close_timer.start()
            return
        self.workspace_page.shutdown()
        super().closeEvent(event)

    def _finish_close(self):
        if not self._background_busy():
            self._close_timer.stop()
            self.close()
        elif (not self.replica_page.has_active_tasks()
              and time.monotonic() >= getattr(self, '_close_deadline', float('inf'))):
            self._save_window_geometry()
            self._close_timer.stop()
            self.workspace_page.append_log(tr('后台任务超过安全退出时限，强制退出应用'), 'error')
            self.workspace_page.task_manager.force_stop()
            for jobs in (self.workspace_page.jobs, self.workspace_page.history_jobs,
                         self.history_page.jobs,
                         self.workspace_page.log_drawer.jobs, self.settings_page.jobs,
                         self.model_catalog.jobs):
                jobs.force_stop()
            QApplication.quit()
            _force_timer = threading.Timer(0.5, lambda: os._exit(0))
            _force_timer.daemon = True
            _force_timer.start()
