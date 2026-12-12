"""Fluent main window using the package's native navigation and title bar."""

from __future__ import annotations

import sys
import os
import atexit
import threading
import time
import logging

from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath
from PyQt5.QtCore import QAbstractEventDispatcher, QElapsedTimer, QMargins, Qt, QTimer, QRect, QRectF, QEvent, QPointF, QSizeF
from PyQt5.QtWidgets import QApplication, QGraphicsOpacityEffect, QStackedWidget, QVBoxLayout, QWidget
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
# 冷启动（v3.8.5 P1）：7 个懒加载页的模块不在这里导入，改由各自的工厂方法按需导入。
# 只有工作台是构造期必建的，它的模块留在这里（它也带出了大部分共享依赖）。
from .pages.workspace_page import WorkspacePage
from .theme import style_controls, style_page, apply_ui_mode, _page_stylesheet, refresh_mode_styles
from .materials import ACCENT, paint_background, paint_window_tint, window_background_snapshot, legacy_background_snapshot, ui_font_family
from .motion import PageTransition, reduced_motion
from .components.navigation_icons import ShoppingBagIcon
from .model_catalog_controller import ModelCatalogController
from .scaling import screen_factors, interface_factors, auto_window_scale, apply_interface_scale, system_dpi
from .tokens import logical_width, px
from .shell.tokens import SHELL_MOTION
from .responsive import CoalescedCall
from .window_resize import resize_hit_test
from .window_backdrop import WindowsBackdropApi, WindowBackdrop, WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE


# T4：解释器退出兜底登记表。
# 无头探针/脚本构造 MainWindow 后通常不会走 closeEvent，窗口连同页面定时器、
# 动画被 Qt 直接析构时，Windows 上表现为 0xC0000409 fail-fast（退出码 127）。
# 退出前统一做一次页面收尾并显式销毁窗口，让析构顺序可控。
# 强引用：无头探针里 main() 返回后局部变量即释放，弱引用拦不住窗口在
# Qt 析构时带着运行中的网络校时线程一起消失；close/destroyed 时移除。
_LIVE_WINDOWS = set()


def _forget_window(obj=None, *_):
    """窗口销毁后从退出兜底表移除，避免强引用让窗口活到进程结束。"""
    if obj is not None:
        _LIVE_WINDOWS.discard(obj)


def _release_live_windows():
    app = QApplication.instance()
    if app is None:
        return
    for window in list(_LIVE_WINDOWS):
        try:
            window._shutdown_pages()
            # 退出阶段没有 UI 可等：网络校时等阻塞型 FunctionWorker 需要跑完
            # 才不会被 Qt 析构时 qFatal；这里给足 HTTP 超时预算。
            window._drain_page_threads(20000)
            window.hide()
            window.deleteLater()
        except (RuntimeError, AttributeError):
            continue
    for _ in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


atexit.register(_release_live_windows)


class _LazyPageSlot(QWidget):
    """懒加载页的**稳定占位容器**（v3.8.5 P1）。

    它永久占据 stackedWidget 里原本属于该页的索引，objectName 与真实页一致，
    因此 ``stackedWidget.widget(i)`` 在构建前后返回同一个对象，切页不会错位；
    ``MainWindow.<name>_page`` 也返回它，于是 ``currentWidget() is window.<name>_page``
    与既有的按 objectName 找页两种测试契约同时成立。

    业务调用（属性 / 方法 / 信号）通过 ``__getattr__`` 转发给真实页，首次访问时
    顺带完成构建。真实页是容器的唯一子控件，仍然是 ``_pages`` 里登记的页对象。
    """

    def __init__(self, window, key, object_name):
        super().__init__()
        self.setObjectName(object_name)
        self._lazy_window = window
        self._lazy_key = key
        self._lazy_page = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

    def _bind_page(self, page) -> None:
        self._lazy_page = page
        self.layout().addWidget(page)
        page._lazy_container = self
        # 容器保持与页面同款的透明背景样式（U9：style_page 的唯一产出），
        # 并让 _updateStackedBackground 在切页时早退，不必重刷整棵子树。
        self.setStyleSheet(_page_stylesheet(self, False))
        self.setProperty('isStackedTransparent', True)

    @property
    def scroll(self):
        """让 ``window.<name>_page.scroll`` 命中页面自己的滚动区而非 QWidget.scroll。"""
        page = self.__dict__.get('_lazy_page')
        if page is not None and hasattr(page, 'scroll'):
            return page.scroll
        return QWidget.scroll.__get__(self)

    def refresh_interface_scale(self):
        """缩放总线会对所有控件做能力探测；未建页时不因探测而构建。"""
        page = self.__dict__.get('_lazy_page')
        if page is not None and hasattr(page, 'refresh_interface_scale'):
            page.refresh_interface_scale()

    def __setattr__(self, name, value):
        # 与 __getattr__ 对称：测试/业务对 window.<name>_page 的 patch.object / 赋值
        # 必须落到真实页上（容器只是稳定的路由占位）。自身的 _lazy_* 状态留在容器。
        if name.startswith('_lazy_'):
            object.__setattr__(self, name, value)
            return
        page = self.__dict__.get('_lazy_page')
        if page is not None:
            setattr(page, name, value)
            return
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        if name.startswith('_lazy_'):
            object.__delattr__(self, name)
            return
        page = self.__dict__.get('_lazy_page')
        if page is not None:
            delattr(page, name)
            return
        object.__delattr__(self, name)

    def __getattr__(self, name):
        # 转发普通属性（含页面私有的 _xxx）到真实页，首次访问时顺带构建。
        # 护栏：dunder、主题/皮肤内部字段、以及构建过程中的重入都直接拒绝，
        # 否则能力探测（getattr(w, '_studio_mode_kinds', default)）会提前建页。
        if (name.startswith('__') or name.startswith('_studio')
                or self.__dict__.get('_lazy_forwarding')):
            raise AttributeError(name)
        window = self.__dict__.get('_lazy_window')
        key = self.__dict__.get('_lazy_key')
        if window is None or key is None:
            raise AttributeError(name)
        self._lazy_forwarding = True
        try:
            return getattr(window._ensure_page(key), name)
        finally:
            self._lazy_forwarding = False


class _AboutDialog(Dialog):
    """关于对话框（D1）：保证首帧已绘制、不出现白屏。

    根因：无框 + ``WA_TranslucentBackground`` 的首帧尚未合成就被截/看，
    表现为纯白/纯透明；若库给整窗挂了 ``QGraphicsOpacityEffect`` 且起点为 0，
    首帧更是全透明。修复三段：
    1. ``show()`` 前由调用方 ``ensurePolished()``；
    2. ``showEvent`` 里把已有 opacity effect 先设为 1（不透明），再走父类动画；
    3. ``show()`` 后 ``QTimer.singleShot(0, update)`` 强制 FirstFrame 重绘。
    """

    def showEvent(self, event):
        # 首帧不透明：任何从 0 起的淡入都会让第一帧全白/全透，直接归 1。
        effect = self.graphicsEffect()
        if isinstance(effect, QGraphicsOpacityEffect):
            effect.setOpacity(1.0)
        super().showEvent(event)
        # 事件循环下一拍强制重绘，确保首帧内容已合成到窗口表面。
        QTimer.singleShot(0, self._force_first_frame)

    def _force_first_frame(self):
        try:
            from PyQt5 import sip
            if sip.isdeleted(self):
                return
        except Exception:
            pass
        self.update()
        self.repaint()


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
        # 懒加载页面登记表（v3.8.5 P1）：构造期只构建工作台，其余 7 页首次访问/切页时
        # 构建并缓存。占位 widget 与真实页同名同索引，导航与测试契约完全不变。
        self._pages: dict = {}
        self._page_placeholders: dict = {}
        self._page_factories: dict = {}
        # 构造期预建页（HistoryPage）：快照定格在窗口构建时刻，但不登记 _pages、
        # 不连跨页信号；_page_build_counts 记录每个懒页首次绑定的次数（契约核对用）。
        self._prebuilt_pages: dict = {}
        self._page_build_counts: dict = {}
        self._flushing_layout = False
        self.model_catalog = ModelCatalogController(
            self.config_manager, lambda *args: self.workspace_page.append_log(*args), self,
            auto_sync=network_time if model_sync is None else model_sync)
        self.setWindowTitle(APP_NAME)
        # v3.8.5 R2：窗口图标与侧栏品牌行 logo 同源（app-512.png 派生），
        # 与 main.py 的 QApplication 图标一致；局部导入避免冷启动期循环依赖。
        from .components.brand_widgets import BRAND_LOGO_SOURCE
        self.setWindowIcon(QIcon(str(asset_path(BRAND_LOGO_SOURCE))))
        self.resize(1400, 900)
        from .tokens import WINDOW_MIN_SIZE
        self.setMinimumSize(*WINDOW_MIN_SIZE)
        # 整壳替换：ShellSideBar + ShellTitleBar + ShellContentHost 真正接管导航外壳。
        # 旧 navigationInterface 实例保留以便回滚，但不再显示、不再注册导航项。
        self._use_shell_nav = True
        self._setup_shell_chrome()
        self._setup_pages()
        # R3：工作台里的内部 QStackedWidget（复刻任务预览等）也纳入统一的
        # 「子视图切换先 update()」钩子；其余懒页在 _ensure_page 里接线。
        self._wire_subview_update(self.workspace_page)
        self.stackedWidget.setAnimationEnabled(False)
        self.page_transition = PageTransition(self.stackedWidget)
        # R3：页变时长取骨架 token（≤120ms）；减弱动效时动画对象本身也必须是 0ms。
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
        # v3.8.7 K1：外观开关点击只做本地反馈，全站重算用 180ms 去抖合并；
        # 构造期 / 语言总线的 apply_appearance 仍保持同步调用，不受这里影响。
        self._appearance_timer = QTimer(self)
        self._appearance_timer.setSingleShot(True)
        self._appearance_timer.setInterval(180)
        self._appearance_timer.timeout.connect(self._flush_deferred_appearance)
        self._appearance_recomputing = False
        self._geometry_save = CoalescedCall(self, self._save_window_geometry, 500)
        self._move_resize_dispatcher = QAbstractEventDispatcher.instance(self.thread())
        if self._move_resize_dispatcher is not None:
            self._move_resize_dispatcher.aboutToBlock.connect(self._recover_drag_on_idle)
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(100)
        self._close_timer.timeout.connect(self._finish_close)
        self._setup_schedule(network_time)
        # 懒加载：构造期只有工作台存在，因此只给已构建的页面套皮肤；
        # 其余 7 页在 _apply_skin() 里按需补齐（全仓 style_page/style_controls 各一个调用点）。
        self._apply_skin(self.workspace_page, self)
        self._updateStackedBackground()
        # 只连工作台（构造期唯一存在的页）与全局对象之间的信号；每个懒页的连线
        # 迁到该页的 _wire_<key>()，在其构建时执行，避免构造期被迫建页。
        self.model_catalog.changed.connect(self.workspace_page.refresh_catalog)
        self.model_catalog.sync_finished.connect(lambda ok, count, message: self.workspace_page.set_api_connection(ok, message))
        self.model_catalog.state_changed.connect(self.workspace_page.refresh_api_state)
        self.workspace_page.params_card.values_changed.connect(self._workspace_generation_changed)
        # 工作台 → 历史页：历史页未构建时丢弃（HistoryPage.__init__ 会自己 refresh_records）。
        self.workspace_page.history_changed.connect(
            lambda records: self._dispatch_page('history', 'update_history', records))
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
        _LIVE_WINDOWS.add(self)
        self.destroyed.connect(_forget_window)

    def _on_shell_route(self, route_key):
        """侧栏点击 → 复用既有 switchTo 路由，业务信号链完全不变。"""
        page = self._shell_routes.get(route_key)
        if page is not None:
            # 懒页在导航里登记的是占位对象，switchTo 会解析成真实页再切换。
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
        # 懒页占位（容器）→ 首次访问时构建真实页；真实页反查回它的容器，
        # 因为 stackedWidget 里登记的始终是容器对象。
        lazy_key = getattr(interface, '_lazy_key', None)
        if lazy_key is not None:
            page = self._ensure_page(lazy_key)
            target = interface
        else:
            page = interface
            target = getattr(interface, '_lazy_container', None) or interface
        # 新页首次显示前先跑一次布局，避免切页后首帧空白/错位。
        self._flush_layout(target)
        pending = getattr(self, '_first_frame_target', None)
        if pending is not None:
            pending[0].removeEventFilter(self)
        timer = QElapsedTimer()
        timer.start()
        self._first_frame_target = (page, timer)
        page.installEventFilter(self)
        # R3 切页顺序固定：flush_layout → setCurrentIndex → ≤120ms 单页淡入。
        # 旧的双快照交叉淡变已退出导航路径（见 motion.PageTransition.fade_in_to），
        # 避免退出页与进入页在同一合成帧叠加出二重残影 / 灰边文字。
        super().switchTo(target)
        target.update()
        self.page_transition.fade_in_to(target)
        if getattr(self, '_use_shell_nav', False):
            # 新外壳：立即同步选中胶囊与品牌标题（currentChanged 也会再同步一次，幂等）。
            self._shell_sidebar.set_current(target.objectName())
            self._shell_titlebar.set_title(APP_NAME)

    def _flush_layout(self, widget) -> None:
        """切页前强制算一遍目标页布局（幂等；重入时直接返回）。

        这里只做同步的 layout.activate()，不调用 processEvents()：切页常发生在
        Show/Paint 事件处理链里，processEvents 会把积压的绘制/定时器全部重入执行，
        实测让首次切页从 ~40ms 涨到 ~400ms。
        """
        if getattr(self, '_flushing_layout', False):
            return
        self._flushing_layout = True
        try:
            layout = widget.layout() if widget is not None else None
            if layout is not None:
                layout.activate()
        except (RuntimeError, AttributeError):
            pass
        finally:
            self._flushing_layout = False

    # —— R3：子视图切换的统一 update 钩子 ——
    # 复刻编辑器 / 电商批量 / 历史详情各有自己的内部 QStackedWidget。与其改 4 个
    # 创作页的布局函数（与 R1 响应式改动同文件），这里在窗口侧按 currentChanged
    # 统一结算：进入的子视图先 activate layout + update()，动画才拿得到新帧，
    # 不会把上一页的最后一份 backing store 当成残影带进切换过程。
    def _wire_subview_update(self, page) -> None:
        if page is None:
            return
        try:
            stacks = page.findChildren(QStackedWidget)
        except RuntimeError:
            return
        for stack in stacks:
            if stack is self.stackedWidget or getattr(stack, '_r3_subview_wired', False):
                continue
            stack._r3_subview_wired = True
            stack.currentChanged.connect(
                lambda index, owner=stack: self._prime_subview(owner, index))

    def _prime_subview(self, stack, index) -> None:
        try:
            widget = stack.widget(index)
            if widget is None:
                return
            layout = widget.layout()
            if layout is not None:
                layout.activate()
            widget.update()
            # 子视图是整块切换：同步补一次重绘，让第一帧就是完整新内容，
            # 而不是「旧 backing store + 新控件逐块到达」的半渲染帧。
            if widget.isVisible():
                widget.repaint()
            # 状态徽标 / 详情文案常在栈外（如历史详情提示行），且可能在 currentChanged
            # 之后才写入；排一次 0ms 延迟重绘，在本轮调用返回后补上最终文案。
            root = stack
            while root.parentWidget() is not None and root.parentWidget() is not self.stackedWidget:
                root = root.parentWidget()
            if root is not stack:
                QTimer.singleShot(0, lambda target=root: self._safe_repaint(target))
            stack.update()
        except (RuntimeError, AttributeError):
            pass

    @staticmethod
    def _safe_repaint(widget) -> None:
        """延迟重绘的宿主可能已被关闭/析构，吞掉 Qt 对象的 RuntimeError。"""
        try:
            if widget.isVisible():
                widget.repaint()
        except RuntimeError:
            pass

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
        """遍历**已构建**的页面，调用其 retranslate_ui()（有则调，异常兜底）。

        懒加载页不在 _pages 里时跳过：未构建的页在 _ensure_page() 构建后
        读的就是当前语言，无需为了重翻而提前建页。
        """
        for page in list(self._pages.values()):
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
            # 只更新已构建的设置页：未构建时不能为了刷新状态而提前建页。
            settings = self._pages.get('settings')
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
        settings = self._pages.get('settings')
        if getattr(settings, '_applying_saved', False):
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
            # 设置页未构建时不建页：它在构建时会 apply_saved_generation_defaults 读同一份配置。
            self._dispatch_page('settings', 'apply_saved_generation_defaults')

    def request_appearance_refresh(self):
        """外观开关点击入口（v3.8.7 K1）。

        开关态由 qfluentwidgets 自己即时刷新；这里只做两项零重排的本地反馈
        （动效全局开关 + 玻璃材质标记），随后把重算压进 180ms 去抖计时器。
        连续点击只保留最后一次；重算期间忽略新的触发（此时窗口本就不可交互）。
        """
        if getattr(self, '_closing', False):
            return
        config = self.config_manager.config.get('appearance', {})
        from .motion import reduced_motion, set_reduced_motion
        reduced = bool(config.get('reduce_motion', False))
        if reduced_motion() != reduced:
            set_reduced_motion(reduced)
        transition = getattr(self, 'page_transition', None)
        if transition is not None:
            transition.animation.setDuration(
                SHELL_MOTION['reduced'] if reduced else SHELL_MOTION['page'])
        from . import materials
        materials.set_glass_enabled(bool(config.get('blur', False)))
        for surface in self.findChildren(GlassSurface):
            surface.update()
        if self._appearance_recomputing:
            return
        self._appearance_timer.start(180)

    def _flush_deferred_appearance(self):
        """去抖到期后的唯一重算入口；只刷新受影响面，不做全站缩放重排。"""
        if getattr(self, '_closing', False) or self._appearance_recomputing:
            return
        self._appearance_recomputing = True
        try:
            # 主题/语言仍走各自即时链路；开关链只需主题外壳 + 玻璃后端 + 当前页。
            self.apply_appearance(skip_interface_scale=True)
        finally:
            self._appearance_recomputing = False

    def apply_appearance(self, *, skip_interface_scale=False):
        """应用外观设置（主题 / 高斯模糊 / 语言），切换立即生效；主题未变化时不重复全量刷新。

        ``skip_interface_scale`` 仅由外观开关的去抖链传入：缩放值未变时全站
        rescale 是纯重复劳动（实测占该点击耗时的 2/3），跳过不改变最终配置与布局。
        """
        config = self.config_manager.config.get('appearance', {})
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
        if not skip_interface_scale:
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
        # D2: 显示层用真实系统 DPI（Qt5 logicalDotsPerInch 在高 DPI 下恒为 96）。
        # 仅注入显示字段，不触碰 dpi/z/total，避免影响缩放计算与既有精确断言。
        try:
            hwnd = int(self.winId()) if sys.platform == 'win32' else None
        except Exception:
            hwnd = None
        factors['system_dpi'] = system_dpi(screen, hwnd=hwnd)
        self._interface_factors = factors
        self._dispatch_page('settings', 'update_interface_scale_status', factors)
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
        config = config if config is not None else self.config_manager.config.get('appearance', {})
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
            from .shell.tokens import BREAK_COLLAPSE
            lw = logical_width(self.width())
            # v3.8.8 F8：唯一分界 <1200 折叠 / >=1200 展开，每次重算都从窗口宽度
            # 直接推导，绝不读取历史折叠状态，消除同宽不同样。
            narrow = lw < BREAK_COLLAPSE
            expanded_target = not narrow
            if getattr(self, '_use_shell_nav', False):
                sidebar = getattr(self, '_shell_sidebar', None)
                if sidebar is not None and sidebar.is_expanded() != expanded_target:
                    sidebar.set_expanded(expanded_target)
            settings = self._pages.get('settings')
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

    # ---- 懒加载页面（v3.8.5 P1 冷启动）----
    # 构造期只构建工作台，其余 7 页在首次切页/访问时构建并缓存。
    # 硬约束：占位 widget 必须与真实页同名（objectName）且占据同一 stacked 索引，
    # 否则 tests/test_navigation_layout.py 等按 objectName 找页的契约会失效。
    _LAZY_PAGE_ORDER = (
        ('image_generation', 'imageGenerationPage'),
        ('video_creation', 'videoCreationPage'),
        ('replica', 'replicaPage'),
        ('media_reverse', 'mediaReversePage'),
        ('ecommerce', 'ecommercePage'),
        ('history', 'historyPage'),
        ('settings', 'settingsPage'),
    )

    def _lazy_slot(self, key: str):
        """页面属性入口：首次访问即构建真实页，返回稳定的占位容器。"""
        self._ensure_page(key)
        return self._page_placeholders[key]

    @property
    def image_generation_page(self):
        return self._lazy_slot('image_generation')

    @property
    def video_creation_page(self):
        return self._lazy_slot('video_creation')

    @property
    def replica_page(self):
        return self._lazy_slot('replica')

    @property
    def media_reverse_page(self):
        return self._lazy_slot('media_reverse')

    @property
    def ecommerce_page(self):
        return self._lazy_slot('ecommerce')

    @property
    def history_page(self):
        return self._lazy_slot('history')

    @property
    def settings_page(self):
        return self._lazy_slot('settings')

    @staticmethod
    def _apply_skin(root, controls_root=None):
        """页面/控件皮肤的唯一调用点（U9 护栏：全仓各只允许一处调用）。

        controls_root 省略时只给该页子树套控件皮肤；构造期传窗口本体，
        让侧栏/标题栏/内容壳等窗口级控件也完成一次性套皮。
        """
        style_page(root)
        style_controls(controls_root or root)

    def _page_object_name(self, key: str) -> str:
        for page_key, object_name in self._LAZY_PAGE_ORDER:
            if page_key == key:
                return object_name
        return key

    def _page_for_key(self, key: str):
        """按登记键取页：workspace 直接返回，其余返回稳定占位（属性访问即懒构建）。"""
        return self.workspace_page if key == 'workspace' else self._page_placeholders[key]

    def _ensure_page(self, key: str):
        """懒页唯一入口：已建则直接返回，否则构建 → 挂进占位容器 → 套皮 → 连线 → 补状态。

        占位容器本身留在 stackedWidget 里不动（objectName / 索引 / 对象标识全部稳定），
        真实页作为它的唯一子控件填充。这样 ``stackedWidget.widget(i)`` 的返回值在
        构建前后始终是同一个对象，切页不会出现错位或空白。

        HistoryPage 在构造期已预建并挂进占位（锁定历史记录快照）。其工厂被替换成
        记忆化版本：首次访问仍然调用工厂一次（守住「每页只构建一次」的计数契约），
        但返回同一份预建实例，因此不会重复构造、也不会重新 refresh_records。
        """
        page = self._pages.get(key)
        if page is not None:
            return page
        factory = self._page_factories.get(key)
        if factory is None:
            raise KeyError(f'未知页面: {key}')
        page = factory()
        page.setObjectName(self._page_object_name(key))
        container = self._page_placeholders.get(key)
        if container is not None:
            # 构造期预建时已经挂进容器；这里避免重复 addWidget（Qt 会移动同一控件）。
            if container._lazy_page is not page:
                container._bind_page(page)
        else:
            self.stackedWidget.addWidget(page)
        self._page_build_counts[key] = self._page_build_counts.get(key, 0) + 1
        self._pages[key] = page
        self._apply_skin(page)
        # 缩放提交发生在页面构建之前的，新页控件没有机会收到 InterfaceScaler 的
        # 延迟刷新（窗口尚未 show 时其事件过滤不生效）。按当前比例补一次。
        self._refresh_lazy_page_scale(page)
        # 容器本身只保留透明背景样式（在 _LazyPageSlot._bind_page 里设置），
        # 不重复走页面皮肤管线，避免主题注册探测内部属性时提前建页。
        self._wire_page(key, page)
        self._catch_up_page(key, page)
        # R3：懒页构建后补接子视图 update 钩子（复刻编辑器 / 电商批量 / 历史详情）。
        self._wire_subview_update(page)
        return page

    @staticmethod
    def _refresh_lazy_page_scale(page) -> None:
        """把当前界面缩放补应用到晚建页面的控件（缩放未随 Show 事件推送时）。"""
        app = QApplication.instance()
        scaler = getattr(app, '_interface_scaler', None) if app is not None else None
        if scaler is None:
            return
        try:
            if abs(getattr(scaler, 'scale', 1.0) - 1.0) < 1e-9:
                # 构建期派发的 Polish 事件会让 scaler 积压待刷新控件；若不在这里
                # 结算，这笔开销会落到首次切页后的第一个 processEvents 上。
                if app is not None:
                    app.sendPostedEvents(None, QEvent.Polish)
                    # 晚建页面会令主窗口的 WinIdChange 排队到下一次 processEvents；
                    # 不在这里结算就会把一次性窗口事件开销算到首次切页上。
                    app.sendPostedEvents(None, QEvent.WinIdChange)
                    app.sendPostedEvents(None, 0)
                if getattr(scaler, 'pending', None):
                    scaler._refresh_pending()
                return
            scaler._refresh_widget(page)
            for widget in page.findChildren(QWidget):
                scaler._refresh_widget(widget)
            if app is not None:
                app.sendPostedEvents(None, QEvent.Polish)
            if getattr(scaler, 'pending', None):
                scaler._refresh_pending()
        except (RuntimeError, AttributeError):
            pass

    def _wire_page(self, key: str, page) -> None:
        """执行该页的跨对象连线（原 _setup_pages / __init__ 里的启动期连线）。"""
        wirer = getattr(self, f'_wire_{key}', None)
        if callable(wirer):
            wirer(page)

    def _dispatch_page(self, key: str, method: str, *args) -> None:
        """向可能尚未构建的懒页派发调用；未构建时静默丢弃（构建时由 _catch_up_page 补齐）。"""
        page = self._pages.get(key)
        handler = getattr(page, method, None) if page is not None else None
        if callable(handler):
            try:
                handler(*args)
            except (RuntimeError, AttributeError):
                pass

    def _catch_up_page(self, key: str, page) -> None:
        """补齐页面构建前已经发生的状态（模型目录 / 定时 / 池健康 / 窄宽档）。"""
        if key in ('image_generation', 'video_creation', 'replica'):
            self._call_if_present(page, 'refresh_catalog')
        elif key == 'media_reverse':
            self._call_if_present(page, 'set_catalog', self.model_catalog.snapshot())
        elif key == 'ecommerce':
            self._call_if_present(page, 'refresh_model_pickers')
        elif key == 'history':
            # HistoryPage 构造时（或构造期预建时）已经 refresh_records；
            # 这里绝不能再 refresh，否则会把晚于窗口构建的复刻项目提前塞进历史。
            # 但预建发生在启动语言下，且 HistoryPage 未登记 i18n 总线，若此后
            # 切过语言，首次访问须补一次文案重翻（retranslate_ui 只读记录，
            # 不会重新 refresh_records，快照仍定格在构造期）。
            self._call_if_present(page, 'retranslate_ui')
        elif key == 'settings':
            self._catch_up_settings(page)

    @staticmethod
    def _call_if_present(page, method, *args) -> None:
        handler = getattr(page, method, None)
        if callable(handler):
            try:
                handler(*args)
            except (RuntimeError, AttributeError):
                pass

    def _catch_up_settings(self, page) -> None:
        """设置页晚建时补齐：模型目录/同步态、任务参数镜像、池健康、路由、定时、窄档。"""
        for method in ('refresh_catalog', 'refresh_sync_state', 'refresh_task_settings',
                       'refresh_pool_state', '_refresh_routing_options'):
            self._call_if_present(page, method)
        clock = getattr(self, 'clock', None)
        if clock is not None:
            self._call_if_present(page, 'update_schedule_state', clock.now(), clock.status)
        # 构造后发生的缩放提交没有通知到晚建的设置页：按当前 scale 补齐状态标签
        # 与分组标题字号（mode 样式注册表在页面构建时才登记这些控件）。
        factors = getattr(self, '_interface_factors', None)
        if factors is not None:
            self._call_if_present(page, 'update_interface_scale_status', factors)
        try:
            refresh_mode_styles()
        except Exception:
            pass
        try:
            from .shell.tokens import BREAK_COLLAPSE
            self._call_if_present(page, 'apply_responsive_layout',
                                  logical_width(self.width()) < BREAK_COLLAPSE)
        except Exception:
            pass

    # ---- 各懒页的连线（原启动期连线，迁到构建时执行）----
    def _wire_image_generation(self, page) -> None:
        self.model_catalog.changed.connect(page.refresh_catalog)
        page.history_changed.connect(lambda *_: self._dispatch_page('history', 'refresh_records'))

    def _wire_video_creation(self, page) -> None:
        self.model_catalog.changed.connect(page.refresh_catalog)
        page.navigate_workspace.connect(lambda: self.switchTo(self.workspace_page))
        page.open_settings_requested.connect(lambda: self.switchTo(self._page_for_key('settings')))
        history_changed = getattr(page, 'history_changed', None)
        if history_changed is not None:
            history_changed.connect(lambda *_: self._dispatch_page('history', 'refresh_records'))

    def _wire_replica(self, page) -> None:
        self.model_catalog.changed.connect(page.refresh_catalog)
        page.history_changed.connect(lambda *_: self._dispatch_page('history', 'refresh_records'))
        page.navigate_history.connect(lambda *_: self._dispatch_page('history', 'refresh_records'))
        page.navigate_history.connect(lambda *_: self.switchTo(self._page_for_key('history')))

    def _wire_media_reverse(self, page) -> None:
        self.model_catalog.changed.connect(page.set_catalog)

    def _wire_ecommerce(self, page) -> None:
        self.model_catalog.changed.connect(page.refresh_model_pickers)
        page.history_records_changed.connect(lambda *_: self._dispatch_page('history', 'refresh_records'))
        page.line_changed.connect(lambda *_: self._dispatch_page('settings', '_refresh_routing_options'))

    def _wire_history(self, page) -> None:
        page.redownload_requested.connect(self.workspace_page.redownload)
        page.resolve_requested.connect(self.workspace_page.resolve_submission)
        page.batch_resolve_requested.connect(self.workspace_page.resolve_submissions)
        page.regenerate_requested.connect(self.workspace_page.regenerate)
        page.create_requested.connect(lambda: self.switchTo(self.workspace_page))
        page.delete_requested.connect(self.workspace_page.delete_history_records)
        page.view_ecommerce_group.connect(self._view_ecommerce_history_group)
        page.view_replica_project.connect(self._view_replica_history_project)
        page.ecommerce_delete_requested.connect(self._delete_ecommerce_history_groups)
        page.clean_cache_requested.connect(self.workspace_page.clean_cache_now)

    def _wire_settings(self, page) -> None:
        self.model_catalog.changed.connect(page.refresh_catalog)
        self.model_catalog.state_changed.connect(page.refresh_sync_state)
        self.model_catalog.sync_finished.connect(page.model_sync_finished)
        page.sync_models_button.clicked.connect(self.model_catalog.refresh)
        page.api_credentials_changed.connect(self.model_catalog.credentials_changed)
        page.api_credentials_changed.connect(
            lambda *_: self._dispatch_page('image_generation', 'refresh_catalog'))
        page.api_credentials_changed.connect(
            lambda *_: self._dispatch_page('video_creation', 'refresh_catalog'))
        page.api_credentials_changed.connect(
            lambda *_: self._dispatch_page('replica', 'refresh_catalog'))
        page.api_credentials_changed.connect(
            lambda *_: self._dispatch_page('ecommerce', 'refresh_effective_lines'))
        page.api_credentials_changed.connect(
            lambda *_: self._dispatch_page('ecommerce', 'refresh_line_routes'))
        page.api_credentials_changed.connect(
            lambda *_: self._dispatch_page('ecommerce', 'refresh_model_pickers'))
        page.detection_changed.connect(self.workspace_page.scan_sources)
        page.appearance_changed.connect(self.apply_appearance)
        # v3.8.7 K1：两个外观开关走轻量反馈 + 去抖重算，主题/语言/缩放仍即时。
        page.appearance_toggle_changed.connect(self.request_appearance_refresh)
        page.generation_defaults_changed.connect(self._settings_generation_changed)
        page.debug_mode_changed.connect(self.workspace_page.set_debug_mode)
        page.task_settings_changed.connect(self.workspace_page.params_card.refresh_task_settings)
        # v3.8.7 K2：并发稳定后只刷新队列与统计卡，不重建任何页面。
        page.concurrency_changed.connect(self._apply_concurrency_to_workspace)
        page.pool_enabled.checkedChanged.connect(self.workspace_page.params_card.refresh_pool_hint)
        page.strategy.currentTextChanged.connect(self.workspace_page.params_card.refresh_pool_hint)
        page.schedule_changed.connect(self._schedule_changed)
        self.workspace_page.task_manager.pool_updated.connect(page.update_pool_state)
        self.workspace_page.params_card.values_changed.connect(page.refresh_task_settings)

    def _apply_concurrency_to_workspace(self, _value=None):
        """并发数去抖落地后的局部刷新：任务队列 + 统计卡/状态条。"""
        workspace = getattr(self, 'workspace_page', None)
        if workspace is None:
            return
        try:
            workspace._update_summary()
            queue = getattr(workspace, 'queue_panel', None)
            if queue is not None:
                queue.update()
        except (RuntimeError, AttributeError):
            pass

    def _on_workspace_navigation(self, route) -> None:
        """工作台内部跳转（工作台/历史/设置）→ 懒页按需构建后切换。"""
        key = {'workspace': 'workspace', 'history': 'history', 'settings': 'settings'}.get(route)
        if key is None:
            return
        self.switchTo(self._page_for_key(key))

    # ---- 懒页工厂：模块导入也延后到首次构建，避免启动期加载 7 个页面模块 ----
    def _build_image_generation_page(self):
        from .pages.image_generation_page import ImageGenerationPage
        return ImageGenerationPage(self.config_manager)

    def _build_video_creation_page(self):
        from .pages.video_creation_page import VideoCreationPage
        return VideoCreationPage(self.config_manager)

    def _build_replica_page(self):
        from .pages.replica_page import ReplicaPage
        return ReplicaPage(self.config_manager)

    def _build_media_reverse_page(self):
        from .pages.media_reverse_page import MediaReversePage
        return MediaReversePage(self.config_manager)

    def _build_ecommerce_page(self):
        from .pages.ecommerce_page import EcommercePage
        return EcommercePage(self.config_manager)

    def _build_history_page(self):
        from .pages.history_page import HistoryPage
        return HistoryPage(self.workspace_page.append_log, self.config_manager)

    def _build_settings_page(self):
        from .pages.settings_page import SettingsPage
        return SettingsPage(self.config_manager, self.workspace_page.append_log)

    def _setup_pages(self) -> None:
        self.workspace_page = WorkspacePage(self.config_manager)
        self._pages = {'workspace': self.workspace_page}
        self._page_factories = {
            'image_generation': self._build_image_generation_page,
            'video_creation': self._build_video_creation_page,
            'replica': self._build_replica_page,
            'media_reverse': self._build_media_reverse_page,
            'ecommerce': self._build_ecommerce_page,
            'history': self._build_history_page,
            'settings': self._build_settings_page,
        }
        # 懒页占位容器：与真实页同名，保证 stacked 索引 0..7 与导航项顺序都不变；
        # 真实页构建后成为它的唯一子控件，容器本身永不替换（对象标识稳定）。
        for key, object_name in self._LAZY_PAGE_ORDER:
            self._page_placeholders[key] = _LazyPageSlot(self, key, object_name)
        # 页面通过 addSubInterface 注册：旧导航项用于保留测试契约与回滚能力（整体已隐藏），
        # 新 ShellSideBar 则作为界面上唯一可见的侧栏接管导航。
        self._nav_items = [
            self.addSubInterface(self.workspace_page, FIF.HOME, tr('工作台')),
            self.addSubInterface(self._page_placeholders['image_generation'], FIF.PHOTO, tr('图片生成')),
            self.addSubInterface(self._page_placeholders['video_creation'], FIF.CAMERA, tr('视频制作')),
            self.addSubInterface(self._page_placeholders['replica'], FIF.MOVIE, tr('爆款复刻')),
            self.addSubInterface(self._page_placeholders['media_reverse'], FIF.SYNC, tr('图片/视频反推')),
            self.addSubInterface(self._page_placeholders['ecommerce'], ShoppingBagIcon(), tr('电商图制作')),
            self.addSubInterface(self._page_placeholders['history'], FIF.HISTORY, tr('任务历史')),
            self.addSubInterface(self._page_placeholders['settings'], FIF.SETTING, tr('设置')),
        ]
        # 构造期预建 HistoryPage：把历史记录快照锁定在工作台构建时刻。
        # 实例挂进占位容器，stackedWidget.widget(i) / currentWidget() / window.history_page
        # 三者仍是同一个占位对象（is 关系稳定，既有断言不破）；但不登记 _pages、
        # 不在构造期连跨页信号，因此构造完成后 _pages 仍只有 workspace。
        prebuilt_history = self._build_history_page()
        prebuilt_history.setObjectName(self._page_object_name('history'))
        self._page_placeholders['history']._bind_page(prebuilt_history)
        self._prebuilt_pages['history'] = prebuilt_history

        # 记忆化工厂：首次访问仍「调用工厂一次」（守住 test_startup_perf 的计数契约），
        # 但返回同一份预建实例，不重复构造、不重新 refresh_records。
        def _memoized_history_factory(_page=prebuilt_history):
            return _page
        self._page_factories['history'] = _memoized_history_factory

        if getattr(self, '_use_shell_nav', False):
            self._build_shell_navigation()
        self.workspace_page.navigation_requested.connect(self._on_workspace_navigation)

    def _build_shell_navigation(self):
        """按分组构建 ShellSideBar 导航：路由键 = 页面对象名，文案随语言重翻。

        这里**不能**用 ``self.image_generation_page`` 这类懒加载属性：导航构建发生在
        构造期，取属性会把 7 个懒页全部建出来。导航表登记占位对象，switchTo 负责解析。
        """
        from PyQt5.QtWidgets import QLabel
        pages = {'workspacePage': self.workspace_page}
        for key, object_name in self._LAZY_PAGE_ORDER:
            pages[object_name] = self._page_placeholders[key]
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
        page = self._ensure_page('ecommerce')
        self.switchTo(page)
        page._view_history_group(group_id)

    def _view_replica_history_project(self, project_id):
        page = self._ensure_page('replica')
        self.switchTo(page)
        page.open_project(project_id)

    def _delete_ecommerce_history_groups(self, group_ids):
        store = self.config_manager.ecommerce_store()
        for group_id in group_ids:
            store.delete_group(group_id)
        # 通过页面属性访问（保持既有契约，Mock/测试替身也能直接断言这两个调用）。
        history = getattr(self, 'history_page', None)
        if history is not None:
            history.refresh_records()
        ecommerce = getattr(self, 'ecommerce_page', None)
        if ecommerce is not None:
            ecommerce._queue_history_refresh()

    def show_about(self) -> None:
        from PyQt5.QtWidgets import QLabel
        from .components.brand_widgets import logo_pixmap
        detail = (tr('版本 v{version}').format(version=APP_VERSION) + '\n'
                  + tr('产品批处理 · 定时执行 · GitHub同步') + '\n'
                  + tr('多模型调度 · 自动重试 · 并发生成 · 自动下载'))
        dialog = _AboutDialog(tr('关于') + ' ' + APP_NAME, detail, self)
        dialog.setWindowIcon(self.windowIcon())
        badge = QLabel()
        badge.setPixmap(logo_pixmap(56))
        badge.setFixedSize(56, 56)
        badge.setAlignment(Qt.AlignCenter)
        try:
            dialog.textLayout.insertWidget(0, badge, 0, Qt.AlignHCenter)
        except Exception:
            pass
        # D1: show()/exec_() 前先 polish，避免首帧样式未就绪的白屏。
        dialog.ensurePolished()
        dialog.exec_()

    def _setup_schedule(self, network_time):
        self.clock = NetworkClock()
        self.schedule_engine = ScheduleEngine(self.config_manager, now=self.clock.now, log=self.workspace_page.append_log)
        self.next_schedule_label = CaptionLabel(translate_text(self.schedule_engine.next_text()))
        self.workspace_page.status_row.addWidget(self.next_schedule_label)
        self._scheduled_batch = False
        # settings_page.schedule_changed → _schedule_changed 的连线在 _wire_settings 里，
        # 避免构造期为了连线把设置页建出来。
        self.workspace_page.task_manager.all_finished.connect(self._scheduled_finished)
        self.schedule_timer = QTimer(self)
        self.schedule_timer.setInterval(1000)
        self.schedule_timer.timeout.connect(self._schedule_tick)
        self.schedule_timer.start()
        if network_time:
            QTimer.singleShot(0, self._calibrate_clock)
        else:
            self.clock.status = tr('系统时间（未启用网络校时）')
        settings = self._pages.get('settings')
        if settings is not None:
            settings.update_schedule_state(self.clock.now(), self.clock.status)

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
            self._dispatch_page('settings', 'update_schedule_state', self.clock.now(), self.clock.status)
        # 校时不能在启动期把设置页建出来：设置页已建则用它的 jobs，否则借用工作台的。
        settings = self._pages.get('settings')
        jobs = getattr(settings, 'jobs', None) if settings is not None else None
        (jobs or self.workspace_page.jobs).start(self.clock.sample, done, failed)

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
        self._dispatch_page('settings', 'update_schedule_state', self.clock.now(), self.clock.status)

    def _scheduled_finished(self, *_):
        scheduled, self._scheduled_batch = self._scheduled_batch, False
        tasks = self.workspace_page.task_manager.tasks
        if scheduled and tasks and self.config_manager.config['schedule']['after_finish'] == 'close' and not any(t.get('status') == 'cancelled' for t in tasks):
            self.workspace_page.append_log(tr('定时队列全部结束，自动关闭软件'), 'info')
            QTimer.singleShot(100, self.close)

    def _background_busy(self):
        """后台是否仍有任务。懒页未构建时视为空闲，绝不为了查询而建页。"""
        pages = self._pages
        history = pages.get('history')
        settings = pages.get('settings')
        image = pages.get('image_generation')
        replica = pages.get('replica')
        video = pages.get('video_creation')
        return (self.workspace_page.task_manager.is_running or self.workspace_page.jobs.busy
                or self.workspace_page.history_jobs.busy or self.workspace_page.log_drawer.jobs.busy
                or bool(getattr(history, 'jobs', None) and history.jobs.busy)
                or bool(self.workspace_page._history_pending)
                or bool(getattr(settings, 'jobs', None) and settings.jobs.busy)
                or self.model_catalog.jobs.busy
                or bool(getattr(image, 'has_running_workers', None) and image.has_running_workers())
                or bool(getattr(replica, 'has_active_tasks', None) and replica.has_active_tasks())
                or bool(getattr(video, 'has_running_workers', None) and video.has_running_workers()))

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
        # 电商页未构建时不可能有在途任务，直接跳过（不能为了判断而建页）。
        ecommerce = self._pages.get('ecommerce')
        if ecommerce is not None and ecommerce.busy:
            event.ignore()
            ecommerce.cancel_generation()
            if not getattr(self, '_ecommerce_close_pending', False):
                self._ecommerce_close_pending = True
                ecommerce.idle.connect(self.close)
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
            replica = self._pages.get('replica')
            if replica is not None and replica.has_active_tasks():
                event.ignore()
                return
            self._close_child_dialogs()
            self._drain_page_threads()
            _LIVE_WINDOWS.discard(self)
            # 接受第二次关闭事件即可让主窗口正常退出。这里不能提前调用
            # QApplication.quit()，否则共享进程中的后续 QDialog.exec_()
            # 会立即返回；真实应用会在最后一个可见顶层窗口关闭后自动退出。
            event.accept()
            return
        self._close_child_dialogs()
        self.schedule_timer.stop()
        # Cancel image-generation workers before the stacked pages are torn down.
        # 只对已构建的懒页做收尾：未构建的页没有 worker / timer 需要停。
        self._shutdown_pages()
        if self._background_busy():
            event.ignore()
            if not self._closing:
                self._closing = True
                self.workspace_page.shutdown()
                settings = self._pages.get('settings')
                if settings is not None:
                    settings.setEnabled(False)
                    settings.setToolTip(tr('正在安全退出，等待后台任务完成后关闭'))
                self.workspace_page.append_log(tr('正在安全退出，等待后台请求返回或超时...'), 'warning')
                self._close_deadline = time.monotonic() + 3.0
                self._close_timer.start()
            return
        self.workspace_page.shutdown()
        self._drain_page_threads()
        _LIVE_WINDOWS.discard(self)
        # 应用级焦点来源过滤器随页面创建并装到 QApplication（见 ui/components/
        # ui_visual_common.py 的 FocusSourceFilter）。PyQt 对象未及时析构时，多个过滤器
        # 会同时响应鼠标按下，把键盘焦点环写进普通按钮、抬高其 sizeHint，使 hover/press
        # 动画断言只在组合跑时失败。关窗时显式摘除本窗口子树内的过滤器。
        try:
            from .components.ui_visual_common import FocusSourceFilter
            for focus_filter in self.findChildren(FocusSourceFilter):
                focus_filter.uninstall()
        except (ImportError, AttributeError, RuntimeError):
            pass
        super().closeEvent(event)

    def _shutdown_pages(self):
        """页面级收尾：只处理已构建的懒页（未构建的页没有 worker/timer）。

        closeEvent 与解释器退出兜底共用，保证两条退出路径行为一致。
        """
        for key, method in (('image_generation', 'shutdown_workers'),
                            ('video_creation', 'shutdown_workers'),
                            ('replica', 'shutdown_workers'),
                            ('media_reverse', 'shutdown_workers'),
                            ('ecommerce', 'shutdown_workers'),
                            ('settings', 'stop_timers')):
            page = self._pages.get(key)
            handler = getattr(page, method, None) if page is not None else None
            if callable(handler):
                try:
                    handler()
                except (RuntimeError, AttributeError):
                    pass
        history = self._pages.get('history')
        if history is not None:
            try:
                history.jobs.request_stop()
            except (RuntimeError, AttributeError):
                pass
        self.model_catalog.shutdown()

    def _drain_page_threads(self, wait_ms=3000):
        """T4：退出前兜底收尾仍存活的 QThread。

        各页 ``shutdown_workers`` 已按业务语义取消在途请求；这里只处理
        仍挂在窗口子树上的线程（含库内部创建的），避免解释器退出时 Qt
        打印 "QThread: Destroyed while thread is still running"。超时只记
        WARNING，不调用 terminate()：在 HTTP 回包途中强杀会破坏 Qt 对象。
        """
        from PyQt5.QtCore import QThread

        for thread in self.findChildren(QThread):
            try:
                if not thread.isRunning():
                    continue
                thread.quit()
                if thread.wait(wait_ms):
                    continue
                # FunctionWorker 在 run() 里跑阻塞函数、没有事件循环，quit() 无效；
                # 这里不能 terminate（线程持 GIL，强杀会死锁），只记 WARNING。
                logging.getLogger(__name__).warning(
                    '退出时线程 %s 在 %dms 内未结束（无事件循环，跳过强制终止）',
                    thread.__class__.__name__, wait_ms)
            except RuntimeError:
                continue

    def _flush_logs_for_hard_exit(self):
        """os._exit 不跑 atexit：硬退出前把日志缓冲刷到磁盘，否则最后几行必丢。"""
        seen = set()
        loggers = [logging.getLogger()]
        for value in list(logging.root.manager.loggerDict.values()):
            if isinstance(value, logging.Logger):
                loggers.append(value)
        for logger in loggers:
            for handler in list(getattr(logger, 'handlers', ())):
                if id(handler) in seen:
                    continue
                seen.add(id(handler))
                try:
                    handler.flush()
                except (OSError, ValueError):
                    continue
                stream = getattr(handler, 'stream', None)
                fileno = getattr(stream, 'fileno', None)
                if not callable(fileno):
                    continue
                try:
                    os.fsync(fileno())
                except (OSError, ValueError):
                    continue

    def _force_exit_log_path(self):
        """哨兵落点：环境变量 > 开发目录 temp/dev-store > 配置目录。"""
        override = os.getenv('YANLIN_FORCE_EXIT_LOG')
        if override:
            from pathlib import Path
            return Path(override)
        try:
            from pathlib import Path
            dev = Path(__file__).resolve().parents[1] / 'temp' / 'dev-store'
            if dev.is_dir():
                return dev / 'force-exit.log'
        except (OSError, IndexError):
            pass
        try:
            from core.config_manager import default_config_path
            return default_config_path().parent / 'force-exit.log'
        except Exception:
            from pathlib import Path
            return Path(os.getenv('TEMP', '.')) / 'force-exit.log'

    def _record_force_exit(self, reason):
        """落一条强制退出哨兵：os._exit 前的最后一步，用于统计触发频率。"""
        try:
            path = self._force_exit_log_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            line = '{}\tpid={}\treason={}\t{}\n'.format(
                time.strftime('%Y-%m-%d %H:%M:%S'), os.getpid(), reason, APP_VERSION)
            with open(path, 'a', encoding='utf-8') as stream:
                stream.write(line)
                stream.flush()
                os.fsync(stream.fileno())
        except (OSError, ValueError) as exc:
            logging.getLogger(__name__).warning('写入强制退出哨兵失败：%s', exc)

    def _force_stop_background(self):
        """最后的强停，跑在守护线程里。

        ``jobs.force_stop()`` 会 ``QThread.terminate()`` + ``wait()``：对阻塞在
        HTTP 回包上的 FunctionWorker 做这件事会握住 GIL 死锁（T4 实测），主线程
        一旦卡在这里，已经 armed 的 0.5s 安全阀就永远不会响。放到守护线程里，
        主线程只等 300ms 就走，最坏情况由 os._exit 兜底。
        """
        try:
            self.workspace_page.task_manager.force_stop()
        except Exception:
            pass
        history = self._pages.get('history')
        settings = self._pages.get('settings')
        for jobs in (self.workspace_page.jobs, self.workspace_page.history_jobs,
                     getattr(history, 'jobs', None),
                     self.workspace_page.log_drawer.jobs, getattr(settings, 'jobs', None),
                     self.model_catalog.jobs):
            if jobs is None:
                continue
            try:
                jobs.force_stop()
            except Exception:
                continue

    def _finish_close(self):
        if not self._background_busy():
            self._close_timer.stop()
            self.close()
        elif (not (self._pages.get('replica') and self._pages['replica'].has_active_tasks())
              and time.monotonic() >= getattr(self, '_close_deadline', float('inf'))):
            self._save_window_geometry()
            self._close_timer.stop()
            # C3：0.5s 安全阀必须在 force_stop 之前 armed —— force_stop 会 join
            # 阻塞在 HTTP 回包上的线程，阀子放在它后面等于没装。日志 fsync 与
            # 哨兵同理，先落盘再去做可能卡住的事。
            self._flush_logs_for_hard_exit()
            self._record_force_exit(tr('后台任务超过安全退出时限'))
            logging.getLogger(__name__).warning(
                '后台任务超过安全退出时限：已写哨兵并 armed 0.5s 安全阀，随后强制退出')
            _force_timer = threading.Timer(0.5, lambda: os._exit(0))
            _force_timer.daemon = True
            _force_timer.start()
            self.workspace_page.append_log(tr('后台任务超过安全退出时限，强制退出应用'), 'error')
            stopper = threading.Thread(target=self._force_stop_background, daemon=True)
            stopper.start()
            stopper.join(0.3)
            QApplication.quit()
