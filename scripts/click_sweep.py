"""全键位点击动态巡检（一次性验证工具，只读业务代码）。

用法::

    py -3.12 scripts/click_sweep.py

脚本在 offscreen 下用独立临时配置目录构造 ``MainWindow``（离线：
``network_time=False, model_sync=False``），遍历 8 个主页面 + 复刻编辑器、
电商单制作、设置 9 个分栏，逐个触发所有可见 ``QAbstractButton`` /
``QComboBox``。文件对话框、消息框、子进程、网络请求全部拦截，避免弹窗阻塞、
真实扣费或写入用户配置。每次点击后检查未捕获异常、Qt 致命消息、意外顶层窗口、
页面尺寸、busy cursor 与新空控件，并记录耗时。

产物（不入库）::

    temp/click_sweep/report.csv
    temp/click_sweep/summary.md

退出码恒为 0（超阈只标记不中断），便于 lead 看完整报告后再决定是否修复。
v3.8.7 K4 起判定口径：0 异常 / 0 意外窗口 / P95 ≤120ms / max ≤400ms（豁免项之外）。
"""
from __future__ import annotations

import csv
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
# 隔离配置：绝不使用 %APPDATA%\Yanlin，也不写用户真实目录。
CONFIG_DIR = tempfile.mkdtemp(prefix='yanlin-click-')
os.environ['YANLIN_CONFIG_DIR'] = CONFIG_DIR

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT, ROOT / 'scripts'):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
OUT = ROOT / 'temp' / 'click_sweep'

from PyQt5.QtCore import (Qt, QProcess, QtCriticalMsg, QtFatalMsg,  # noqa: E402
                          qInstallMessageHandler)
from PyQt5.QtGui import QColor, QFont, QIcon  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import (QAbstractButton, QApplication, QColorDialog,  # noqa: E402
                             QComboBox, QDialog, QFileDialog, QFontDialog,
                             QInputDialog, QMenu, QMessageBox, QWidget)

PAGES = (
    ('workspacePage', 'workspace_page'),
    ('imageGenerationPage', 'image_generation_page'),
    ('videoCreationPage', 'video_creation_page'),
    ('replicaPage', 'replica_page'),
    ('mediaReversePage', 'media_reverse_page'),
    ('ecommercePage', 'ecommerce_page'),
    ('historyPage', 'history_page'),
    ('settingsPage', 'settings_page'),
)
SETTINGS_KEYS = ('overview', 'license', 'appearance', 'pool', 'defaults',
                 'api', 'sync', 'task', 'schedule')
BLACKLIST = (
    '开始生成', '生成视频', '生成', '删除', '清空', '卸载', '退出', '购买',
    '支付', '提交', '关闭窗口', '退出程序',
    'generate', 'delete', 'clear', 'uninstall', 'quit', 'exit', 'buy',
    'purchase', 'submit',
)
# 点击后允许出现的顶层窗口：按类名精确匹配（不是子串，也不是放行所有窗口）。
# RoundMenu=菜单，StudioDialog=自定义对话框，PickerPanel 是 qfluentwidgets
# TimePicker 的合法时间选择弹层；其余为 Qt/qfluentwidgets 既有对话框/提示类。
WINDOW_WHITELIST = frozenset({
    'QMessageBox', 'MessageBox', 'InfoBar', 'QDialog', 'Dialog', 'StudioDialog',
    'QMenu', 'Menu', 'RoundMenu', 'QToolTip', 'ToolTip', 'Popup', 'Flyout',
    'PickerPanel',
})
# E4 的“空控件”口径只适用于用户可见的交互按钮/下拉框（text/icon/条目三缺一才算空）。
# qfluentwidgets 的这些结构性控件靠自绘或子元素表达状态，text()/icon() 天然为空，
# 与“有 text/icon 位置却空着的胶囊”（如 videoStatusBadge 空 text）不同，故精确豁免。
STRUCTURAL_CONTROL_CLASSES = frozenset({
    'Indicator', 'SpinButton', 'ArrowButton', 'TimePicker', 'CheckBox',
    'QRadioButton', 'LineEditButton', 'PickerPanel',
})
# qfluentwidgets 中以 Indicator 结尾的自绘指示器类同样按类名后缀精确豁免。
STRUCTURAL_CONTROL_SUFFIXES = ('Indicator',)
SETTLE_MS = 200
SIZE_TOL = 2
P95_LIMIT_MS = 120.0
MAX_LIMIT_MS = 400.0
# K4 单动作上限豁免清单，键为 (控件名, 页面)，与 report.csv 中的名称完全一致。
# 来源：docs/review/exceptions-v387-20261210.md（v3.8.7 本轮豁免 0 项）。
# K3 三项（匹配详情 / 模型池 SegmentedItem / TimePicker）修后均已 ≤120ms，故留空。
# 新增豁免必须同时更新该文档与此处，禁止直接放宽 MAX_LIMIT_MS。
EXEMPT_OVER_MAX = frozenset({
    # ('PushButton#-[匹配详情]', 'workspacePage'),
})


def is_exempt_over_max(row: dict) -> bool:
    """是否属于「允许超过 400ms」的登记豁免项。"""
    return (row['name'], row['page']) in EXEMPT_OVER_MAX


# ---------------------------------------------------------------------------
# 拦截与捕获
# ---------------------------------------------------------------------------
class Tracer:
    def __init__(self) -> None:
        self.exceptions: list[str] = []
        self.qt_messages: list[str] = []
        self.blocked_calls: list[str] = []

    def excepthook(self, exc_type, exc, tb) -> None:
        self.exceptions.append(''.join(
            traceback.format_exception(exc_type, exc, tb)).strip())

    def thread_hook(self, args) -> None:
        if args.exc_type is SystemExit:
            return
        self.exceptions.append(''.join(
            traceback.format_exception(args.exc_type, args.exc_value,
                                       args.exc_traceback)).strip())

    def qt_handler(self, mode, context, message) -> None:
        if mode in (QtCriticalMsg, QtFatalMsg):
            tag = 'QtFatal' if mode == QtFatalMsg else 'QtCritical'
            self.qt_messages.append('[%s] %s' % (tag, message))

    def call(self, kind: str, detail: str = '') -> None:
        self.blocked_calls.append('%s %s' % (kind, detail[:160]))


class _ProcStub:
    """subprocess.Popen/run 的空壳返回值，避免业务分支因 None 报错。"""

    def __init__(self, args=()) -> None:
        self.args = args
        self.pid = 0
        self.returncode = 0
        self.stdout = b''
        self.stderr = b''
        self.stdin = None

    def wait(self, *a, **k):
        return 0

    def poll(self):
        return 0

    def communicate(self, *a, **k):
        return (b'', b'')

    def terminate(self):
        pass

    def kill(self):
        pass

    def send_signal(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def install_patches(tracer: Tracer) -> None:
    """所有副作用出口统一改写成“记录 + 空操作/受控异常”。"""
    sys.excepthook = tracer.excepthook
    try:
        import threading
        threading.excepthook = tracer.thread_hook
    except Exception:
        pass
    qInstallMessageHandler(tracer.qt_handler)

    # —— 文件/消息对话框 ——
    QFileDialog.getOpenFileName = lambda *a, **k: ('', '')
    QFileDialog.getOpenFileNames = lambda *a, **k: ([], '')
    QFileDialog.getSaveFileName = lambda *a, **k: ('', '')
    QFileDialog.getExistingDirectory = lambda *a, **k: ''
    for name in ('information', 'warning', 'critical', 'question'):
        def _msg_box(*a, _name=name, **k):
            tracer.call('QMessageBox.' + _name)
            return QMessageBox.Ok
        setattr(QMessageBox, name, _msg_box)

    # 自定义对话框的模态 exec_ 会永久阻塞 offscreen，这里直接返回“取消”。
    def _dialog_exec(self, *a, **k):
        tracer.call('QDialog.exec_', type(self).__name__)
        return QDialog.Rejected
    QDialog.exec_ = _dialog_exec
    QDialog.exec = lambda self, *a, **k: _dialog_exec(self, *a, **k)
    QMenu.exec_ = lambda self, *a, **k: (tracer.call('QMenu.exec_'), None)[1]
    QMenu.exec = lambda self, *a, **k: (tracer.call('QMenu.exec'), None)[1]
    QInputDialog.getText = lambda *a, **k: (tracer.call('QInputDialog.getText'), ('', False))[1]
    QInputDialog.getInt = lambda *a, **k: (tracer.call('QInputDialog.getInt'), (0, False))[1]
    QInputDialog.getItem = lambda *a, **k: (tracer.call('QInputDialog.getItem'), ('', False))[1]
    QInputDialog.getDouble = lambda *a, **k: (tracer.call('QInputDialog.getDouble'), (0.0, False))[1]
    QColorDialog.getColor = lambda *a, **k: (tracer.call('QColorDialog.getColor'), (QColor(), False))[1]
    QFontDialog.getFont = lambda *a, **k: (tracer.call('QFontDialog.getFont'), (QFont(), False))[1]

    # —— 子进程 ——
    import os as _os
    import subprocess

    def _popen(*a, **k):
        tracer.call('subprocess.Popen', str(a[0] if a else ''))
        return _ProcStub(a)
    subprocess.Popen = _popen
    subprocess.run = lambda *a, **k: (tracer.call('subprocess.run', str(a[0] if a else '')), _ProcStub(a))[1]
    subprocess.call = lambda *a, **k: (tracer.call('subprocess.call', str(a[0] if a else '')), 0)[1]
    subprocess.check_call = lambda *a, **k: (tracer.call('subprocess.check_call', str(a[0] if a else '')), 0)[1]
    subprocess.check_output = lambda *a, **k: (tracer.call('subprocess.check_output', str(a[0] if a else '')), b'')[1]
    _os.system = lambda cmd: (tracer.call('os.system', str(cmd)), 0)[1]
    QProcess.start = lambda self, *a, **k: tracer.call('QProcess.start', str(a[0] if a else ''))
    QProcess.startDetached = lambda *a, **k: (tracer.call('QProcess.startDetached'), True)[1]

    # —— 网络：全部拦截为受控失败 ——
    import socket

    def _no_net(kind):
        def _blocked(*a, **k):
            tracer.call(kind, str(a[0] if a else ''))
            raise ConnectionRefusedError('click_sweep: network blocked')
        return _blocked
    socket.create_connection = _no_net('socket.create_connection')
    socket.socket.connect = _no_net('socket.connect')
    socket.socket.connect_ex = _no_net('socket.connect_ex')

    import urllib.request
    import urllib.error

    def _urlopen(*a, **k):
        tracer.call('urllib.urlopen', str(a[0] if a else ''))
        raise urllib.error.URLError('click_sweep: network blocked')
    urllib.request.urlopen = _urlopen
    urllib.request.OpenerDirector.open = lambda self, *a, **k: _urlopen(*a, **k)

    try:
        import requests

        def _request(*a, **k):
            tracer.call('requests.request', str(a[0] if a else ''))
            raise requests.exceptions.ConnectionError('click_sweep: network blocked')
        requests.sessions.Session.request = lambda self, *a, **k: _request(*a, **k)
        requests.api.request = _request
        requests.get = _request
        requests.post = _request
        requests.put = _request
        requests.delete = _request
    except ImportError:
        pass

    try:
        from PyQt5.QtGui import QDesktopServices
        from PyQt5.QtCore import QUrl
        QDesktopServices.openUrl = lambda *a, **k: (tracer.call('openUrl', str(a[-1] if a else '')), True)[1]
    except ImportError:
        pass
    try:
        import webbrowser
        webbrowser.open = lambda *a, **k: (tracer.call('webbrowser.open'), True)[1]
    except ImportError:
        pass


# ---------------------------------------------------------------------------
# 控件遍历 / 断言
# ---------------------------------------------------------------------------
def blacklist_hit(widget) -> str:
    targets = []
    for getter in ('text', 'objectName'):
        try:
            value = getattr(widget, getter)()
        except Exception:
            value = ''
        if value:
            targets.append(str(value))
    low = ' '.join(targets).lower()
    for word in BLACKLIST:
        if word.lower() in low:
            return word
    return ''


def widget_name(widget) -> str:
    cls = type(widget).__name__
    obj = ''
    try:
        obj = widget.objectName() or ''
    except RuntimeError:
        pass
    if isinstance(widget, QComboBox):
        try:
            text = widget.itemText(widget.currentIndex()) if widget.count() else ''
        except RuntimeError:
            text = ''
    else:
        try:
            text = widget.text() or ''
        except RuntimeError:
            text = ''
    text = ' '.join(str(text).split())[:40]
    return '%s#%s[%s]' % (cls, obj or '-', text)


def desc(widget) -> tuple[str, str, str]:
    try:
        cls = type(widget).__name__
        obj = widget.objectName() or ''
        text = ''
        if isinstance(widget, QComboBox):
            text = widget.itemText(widget.currentIndex()) if widget.count() else ''
        else:
            text = widget.text() or ''
        return (cls, obj, ' '.join(str(text).split()))
    except RuntimeError:
        return (type(widget).__name__, '', '')


def collect(root: QWidget) -> list:
    """递归收集当前可见的按钮与下拉框（含子视图），按对象去重。"""
    found, seen = [], set()
    if root is None:
        return found
    # root 只作为扫描容器；仅当它本身就是按钮/下拉框时才纳入控件集合。
    candidates = []
    if isinstance(root, (QAbstractButton, QComboBox)):
        candidates.append(root)
    for cls in (QAbstractButton, QComboBox):
        try:
            candidates.extend(root.findChildren(cls))
        except RuntimeError:
            pass
    for widget in candidates:
        try:
            if id(widget) in seen or not widget.isVisible():
                continue
        except RuntimeError:
            continue
        seen.add(id(widget))
        found.append(widget)
    return found


def _icon_present(widget) -> bool:
    """兼容 icon() 方法与 IconWidget.icon 的 QIcon 属性两种形式。"""
    getter = getattr(widget, 'icon', None)
    if callable(getter):
        try:
            return not getter().isNull()
        except (AttributeError, TypeError, RuntimeError):
            pass
    icon = getattr(widget, 'icon', None)
    if isinstance(icon, QIcon):
        try:
            return not icon.isNull()
        except RuntimeError:
            pass
    return False


def _visual_child_present(widget) -> bool:
    """自身无 text/icon 时，可见子图标或子文本也算有内容。

    platformSelectButton 是 QPushButton#platformSelectButton（自身 text/icon 均空），
    但内部有 IconWidget 与“请选择平台”QLabel 自绘内容；按子元素识别即可，
    不需要笼统豁免所有 QPushButton。
    """
    try:
        children = widget.findChildren(QWidget)
    except RuntimeError:
        return False
    for child in children:
        try:
            if not child.isVisible():
                continue
        except RuntimeError:
            continue
        if _icon_present(child):
            return True
        try:
            if hasattr(child, 'text') and str(child.text()).strip():
                return True
        except (AttributeError, TypeError, RuntimeError):
            pass
    return False


def is_structural_control(cls: str) -> bool:
    return (cls in STRUCTURAL_CONTROL_CLASSES
            or cls.endswith(STRUCTURAL_CONTROL_SUFFIXES))


def empty_controls(root: QWidget) -> set[tuple[str, str, str]]:
    """用户可见交互按钮/下拉框：text、icon/子视觉、条目三缺一才算空。

    结构性控件（开关指示器、数值增减、展开箭头、时间选择器等）不计入，
    避免把自绘状态控件误判为 E4 空胶囊；其余按钮的检查强度不变。
    """
    empties = set()
    for widget in collect(root):
        cls, obj, text = desc(widget)
        if is_structural_control(cls):
            continue
        try:
            has_text = bool(text.strip())
        except Exception:
            has_text = False
        has_icon = _icon_present(widget) or _visual_child_present(widget)
        has_items = isinstance(widget, QComboBox) and widget.count() > 0
        if not (has_text or has_icon or has_items):
            empties.add((cls, obj, text))
    return empties


def visible_toplevels(app: QApplication) -> set[int]:
    return {id(w) for w in app.topLevelWidgets()
            if w.isVisible() and w is not None}


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = (len(ordered) - 1) * ratio
    lo = int(pos)
    hi = min(lo + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


class Sweeper:
    def __init__(self, app: QApplication, tracer: Tracer) -> None:
        self.app = app
        self.tracer = tracer
        self.rows: list[dict] = []
        self.fatal = ''

    def check(self, context: dict, label: str, window, root) -> str:
        """返回该控件的 FAIL 备注（空字符串表示通过）。"""
        problems = []
        exc_new = self.tracer.exceptions[context['exc_n']:]
        qt_new = self.tracer.qt_messages[context['qt_n']:]
        if exc_new:
            problems.append('未捕获异常: ' + ' || '.join(exc_new)[:600])
        if qt_new:
            problems.append('Qt 致命消息: ' + ' || '.join(qt_new)[:300])

        before_ids = context['windows']
        after = visible_toplevels(self.app)
        unexpected = []
        for widget in self.app.topLevelWidgets():
            if id(widget) not in after or id(widget) in before_ids:
                continue
            klass = type(widget).__name__
            if klass not in WINDOW_WHITELIST:
                unexpected.append(klass)
            try:
                widget.hide()  # 避免残留窗口污染后续点击
            except RuntimeError:
                pass
        if unexpected:
            problems.append('意外顶层窗口: ' + ', '.join(unexpected))

        size_now = (window.size().width(), window.size().height(),
                    root.size().width(), root.size().height())
        if any(abs(a - b) > SIZE_TOL for a, b in zip(size_now, context['size'])):
            problems.append('尺寸变化: %s -> %s' % (context['size'], size_now))
        try:
            cursor = self.app.overrideCursor()
        except RuntimeError:
            cursor = None
        if cursor is not None:
            problems.append('残留 busy cursor')

        empties_now = empty_controls(root)
        new_empty = empties_now - context['empties']
        if new_empty:
            problems.append('新空控件: ' + '; '.join(
                '%s#%s[%s]' % item for item in sorted(new_empty))[:300])
        context['exc_n'] = len(self.tracer.exceptions)
        context['qt_n'] = len(self.tracer.qt_messages)
        context['windows'] = visible_toplevels(self.app)
        return '; '.join(problems)

    def prepare(self, root: QWidget, window) -> dict:
        return {
            'exc_n': len(self.tracer.exceptions),
            'qt_n': len(self.tracer.qt_messages),
            'windows': visible_toplevels(self.app),
            'size': (window.size().width(), window.size().height(),
                     root.size().width(), root.size().height()),
            'empties': empty_controls(root),
        }

    def record(self, name: str, page: str, result: str, ms: float,
               note: str = '') -> None:
        self.rows.append({'name': name, 'page': page, 'result': result,
                          'ms': round(ms, 2), 'note': note})

    def sweep(self, label: str, root: QWidget, window) -> None:
        """扫描 root 下所有可见控件；下拉框逐条目切换后恢复原值。"""
        self.app.processEvents()
        QTest.qWait(60)
        self.app.processEvents()
        for widget in collect(root):
            try:
                exists = widget.isVisible()
            except RuntimeError:
                exists = False
            if not exists:
                continue
            name = widget_name(widget)
            hit = blacklist_hit(widget)
            if hit:
                context = self.prepare(root, window)
                QTest.qWait(0)
                problem = self.check(context, label, window, root)
                note = '黑名单命中:%s' % hit
                if problem:
                    note += '; ' + problem
                self.record(name, label, 'FAIL' if problem else 'SKIP', 0.0, note)
                continue

            if isinstance(widget, QComboBox):
                try:
                    count = widget.count()
                    original = widget.currentIndex()
                    items = [(i, widget.itemText(i)) for i in range(count)]
                except RuntimeError:
                    continue
                if not items:
                    context = self.prepare(root, window)
                    self.record(name, label, 'PASS', 0.0, '空下拉框（无条目可切换）')
                    continue
                for index, item_text in items:
                    self._click_one(label, root, window, name + ' -> ' + str(item_text),
                                    lambda w=widget, i=index: w.setCurrentIndex(i),
                                    restore=lambda w=widget, i=original: w.setCurrentIndex(i))
            else:
                self._click_one(label, root, window, name,
                                lambda w=widget: w.click(), restore=None)

    def _click_one(self, label: str, root: QWidget, window, name: str,
                   trigger, restore=None) -> None:
        context = self.prepare(root, window)
        local_error = ''
        if os.environ.get('CLICK_SWEEP_VERBOSE'):
            print('  -> %s @ %s' % (name, label), flush=True)
        start = time.perf_counter()
        try:
            trigger()
            self.app.processEvents()
        except BaseException as error:  # 同步抛出的异常也要计入
            local_error = '%s: %s' % (type(error).__name__, error)
        ms = (time.perf_counter() - start) * 1000.0
        QTest.qWait(SETTLE_MS)
        self.app.processEvents()
        problem = self.check(context, label, window, root)
        if local_error:
            problem = ('; '.join([local_error, problem]) if problem else local_error)
        if restore is not None:
            try:
                restore()
                self.app.processEvents()
            except (RuntimeError, BaseException):
                pass
        self.record(name, label, 'FAIL' if problem else 'PASS', ms, problem)


def build_contexts(window, app):
    """逐个激活页面/子视图并立即 yield；避免先建齐再巡检时前面页面已隐藏。"""

    def resolve(attr_name: str):
        """懒页代理 → 真实页面（代理会把 text() 等转发给页面引发误判）。"""
        holder = getattr(window, attr_name, None)
        if holder is None:
            return None
        return getattr(holder, '_lazy_page', None) or holder

    for label, attr in PAGES:
        holder = getattr(window, attr, None)
        if holder is None:
            continue
        window.switchTo(holder)
        app.processEvents()
        QTest.qWait(80)
        app.processEvents()
        yield (label, resolve(attr))

    # 复刻编辑器：造一条临时项目进入 editor 子视图（数据落在隔离目录）。
    replica = resolve('replica_page')
    if replica is not None:
        window.switchTo(replica)
        app.processEvents()
        try:
            project = replica.repository.create(
                title='click-sweep sample', prompt='click-sweep editor probe')
            replica.open_project(project['id'])
            app.processEvents()
            QTest.qWait(80)
            yield ('replica/editor', replica)
        except Exception as error:
            yield ('replica/editor(进入失败)', replica)
            print('replica editor 进入失败:', error)
        try:
            replica.show_projects()
            app.processEvents()
        except Exception:
            pass

    # 电商单制作子视图。
    ecommerce = resolve('ecommerce_page')
    if ecommerce is not None:
        window.switchTo(ecommerce)
        app.processEvents()
        try:
            ecommerce.show_single_creation()
            app.processEvents()
            QTest.qWait(80)
            yield ('ecommerce/single_view', ecommerce)
        except Exception as error:
            yield ('ecommerce/single_view(进入失败)', ecommerce)
            print('ecommerce single_view 进入失败:', error)
        try:
            ecommerce.show_task_list()
            app.processEvents()
        except Exception:
            pass

    # 设置：左侧子导航 + 9 个分栏（各自 pane 内容区）。
    settings = resolve('settings_page')
    if settings is not None:
        window.switchTo(settings)
        app.processEvents()
        rail = getattr(settings, 'rail', None)
        if rail is not None:
            yield ('settingsPage/rail', rail)
        for key in SETTINGS_KEYS:
            pane = getattr(settings, '_pages', {}).get(key)
            content = pane[1] if pane else None
            if content is None:
                continue
            try:
                settings._switch_page(key, persist=False)
                app.processEvents()
                QTest.qWait(60)
                app.processEvents()
            except Exception as error:
                print('settings pane %s 切换失败: %s' % (key, error))
            yield ('settingsPage/' + key, content)


def write_reports(sweeper: Sweeper, tracer: Tracer) -> tuple[int, int, float, float, float, str]:
    OUT.mkdir(parents=True, exist_ok=True)
    csv_path = OUT / 'report.csv'
    md_path = OUT / 'summary.md'
    with csv_path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['控件名', '页面', '结果', '耗时ms', '备注'])
        for row in sweeper.rows:
            writer.writerow([row['name'], row['page'], row['result'],
                             row['ms'], row['note']])

    total = len(sweeper.rows)
    passes = sum(r['result'] == 'PASS' for r in sweeper.rows)
    fails = sum(r['result'] == 'FAIL' for r in sweeper.rows)
    skips = sum(r['result'] == 'SKIP' for r in sweeper.rows)
    times = [r['ms'] for r in sweeper.rows if r['result'] != 'SKIP']
    p50, p95, max_ms = percentile(times, .5), percentile(times, .95), max(times or [0])
    unexpected_count = sum('意外顶层窗口' in r['note'] for r in sweeper.rows)
    new_empty_count = sum('新空控件' in r['note'] for r in sweeper.rows)
    over_limit = [r for r in sweeper.rows if r['result'] != 'SKIP' and r['ms'] > P95_LIMIT_MS]
    # K4：max ≤400ms，仅豁免表登记项可越过该上限。
    over_max = [r for r in over_limit
                if r['ms'] > MAX_LIMIT_MS and not is_exempt_over_max(r)]
    max_non_exempt = max((r['ms'] for r in sweeper.rows
                          if r['result'] != 'SKIP' and not is_exempt_over_max(r)),
                         default=0.0)

    per_page: dict[str, list[float]] = {}
    for row in sweeper.rows:
        if row['result'] != 'SKIP':
            per_page.setdefault(row['page'], []).append(row['ms'])

    lines = ['# 全键位点击动态巡检报告', '',
             '环境：offscreen / 独立临时配置目录（%s）/ MainWindow(network_time=False, model_sync=False)' % CONFIG_DIR,
             '断言：0 异常 / 0 意外窗口 / P95 ≤ %.0fms / max ≤ %.0fms（豁免项除外）/ 0 新空控件 / 页面尺寸不变 / 无残留 busy cursor'
             % (P95_LIMIT_MS, MAX_LIMIT_MS),
             '', '## 总数', '',
             '- 控件动作总数：**%d**（PASS %d / FAIL %d / SKIP %d）' % (total, passes, fails, skips),
             '- 未捕获异常：**%d**；Qt 致命消息：**%d**' % (len(tracer.exceptions), len(tracer.qt_messages)),
             '- 新空控件：**%d**；意外顶层窗口：**%d**' % (new_empty_count, unexpected_count),
             '- 耗时 P50 / P95 / max：**%.2f / %.2f / %.2f ms**' % (p50, p95, max_ms),
             '- P95 %s（限制 %.0fms）；超过 %.0fms 的控件动作 **%d** 个' % (
                 'PASS' if p95 <= P95_LIMIT_MS else '**FAIL（超标）**',
                 P95_LIMIT_MS, P95_LIMIT_MS, len(over_limit)),
             '- 单动作 max（豁免外）**%.2fms** %s（限制 %.0fms）；超上限项 **%d** 个；豁免登记 **%d** 项' % (
                 max_non_exempt,
                 'PASS' if max_non_exempt <= MAX_LIMIT_MS else '**FAIL（超标）**',
                 MAX_LIMIT_MS, len(over_max), len(EXEMPT_OVER_MAX)),
             '- 拦截调用总数：%d（文件/消息框、子进程、网络）' % len(tracer.blocked_calls),
             '', '## 各页面耗时（非 SKIP）', '',
             '| 页面 | 动作数 | P50 ms | P95 ms | max ms |', '| --- | ---: | ---: | ---: | ---: |']
    for page, values in per_page.items():
        lines.append('| %s | %d | %.2f | %.2f | %.2f |' % (
            page, len(values), percentile(values, .5), percentile(values, .95), max(values)))
    lines += ['', '## 失败清单', '']
    failures = [r for r in sweeper.rows if r['result'] == 'FAIL']
    if failures:
        for row in failures:
            lines.append('- **%s** @ %s：%s' % (row['name'], row['page'], row['note']))
    else:
        lines.append('- 无')
    if tracer.exceptions:
        lines += ['', '### 未捕获异常原文', '']
        for item in tracer.exceptions:
            lines.append('```\n%s\n```' % item)
    if tracer.qt_messages:
        lines += ['', '### Qt 致命消息原文', '']
        lines.extend('- ' + item for item in tracer.qt_messages)
    # K4：单列「超 120ms 清单」（控件名|页面|耗时|是否豁免），summary.md 与 CI 日志同源。
    lines += ['', '## 超 120ms 清单', '',
              '| 控件名 | 页面 | 耗时 ms | 是否豁免 |',
              '| --- | --- | ---: | --- |']
    if over_limit:
        for row in over_limit:
            lines.append('| %s | %s | %.2f | %s |' % (
                row['name'], row['page'], row['ms'],
                '是' if is_exempt_over_max(row) else '否'))
    else:
        lines.append('| 无 | — | — | — |')
    print('超 120ms 清单（控件名|页面|耗时ms|是否豁免）：')
    if over_limit:
        for row in over_limit:
            print('  %s | %s | %.2f | %s' % (
                row['name'], row['page'], row['ms'],
                '是' if is_exempt_over_max(row) else '否'))
    else:
        print('  无')
    if sweeper.fatal:
        lines += ['', '### 脚本级致命错误', '', '```', sweeper.fatal, '```']
    verdict = ('PASS' if (fails == 0 and not tracer.exceptions
                          and not tracer.qt_messages and p95 <= P95_LIMIT_MS
                          and not unexpected_count and not new_empty_count
                          and not sweeper.fatal
                          and not over_max and max_non_exempt <= MAX_LIMIT_MS)
               else 'FAIL')
    lines += ['', '## 结论', '',
              '**%s**' % verdict,
              '',
              '判定口径：0 异常 / 0 意外窗口 / P95 ≤ %.0fms / max ≤ %.0fms（豁免项之外 0 项）。' % (
                  P95_LIMIT_MS, MAX_LIMIT_MS), '']
    md_path.write_text('\n'.join(lines), encoding='utf-8')
    print('报告：%s / %s' % (csv_path, md_path))
    print('验收判定：%s（0 异常 / 0 意外窗口 / P95≤%.0f / max≤%.0f 豁免外 %d 项超标）'
          % (verdict, P95_LIMIT_MS, MAX_LIMIT_MS, len(over_max)))
    return total, fails, p50, p95, max_ms, verdict


def run() -> int:
    tracer = Tracer()
    install_patches(tracer)
    from core.config_manager import ConfigManager
    from ui.components.custom_widgets import ensure_ui_font
    from ui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ensure_ui_font()
    config = ConfigManager(str(Path(CONFIG_DIR) / 'config.json'))
    config.load_config()
    window = MainWindow(config, network_time=False, model_sync=False)
    window.resize(1280, 800)
    window.show()
    app.processEvents()
    QTest.qWait(120)
    app.processEvents()

    sweeper = Sweeper(app, tracer)
    for label, root in build_contexts(window, app):
        print('巡检 %s ...' % label)
        sweeper.sweep(label, root, window)
    total, fails, p50, p95, max_ms, verdict = write_reports(sweeper, tracer)
    print('控件 %d / FAIL %d / 异常 %d / Qt致命 %d / P50 %.2f / P95 %.2f / max %.2f ms / 验收 %s'
          % (total, fails, len(tracer.exceptions), len(tracer.qt_messages),
             p50, p95, max_ms, verdict))
    try:
        window.close()
    except Exception:
        pass
    return 0


def main() -> int:
    try:
        return run()
    except BaseException as error:
        detail = traceback.format_exc()
        # 即使启动阶段就失败也要留报告，便于定位。
        try:
            OUT.mkdir(parents=True, exist_ok=True)
            (OUT / 'summary.md').write_text(
                '# 全键位点击动态巡检报告\n\n脚本级致命错误：\n```\n%s\n```\n' % detail,
                encoding='utf-8')
            with (OUT / 'report.csv').open('w', encoding='utf-8-sig', newline='') as stream:
                csv.writer(stream).writerow(['控件名', '页面', '结果', '耗时ms', '备注'])
        except Exception:
            pass
        print('巡检脚本致命错误：%s\n%s' % (error, detail))
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
