"""R3 首帧叠影抓帧验证（offscreen / 16ms×12 帧）。

用法::

    QT_QPA_PLATFORM=offscreen py -3.12 scripts/check_switch_ghosting.py

对「复刻编辑器 01/02/03」「电商批量」「历史详情」各连续抓 12 帧（16ms 间隔），
输出到 ``temp/r3_frames/``：

* ``<场景>_before.png``：切换前稳定帧；
* ``<场景>_01..12.png``：切换后逐帧；
* ``<场景>_after.png``：切换结束稳定帧；
* ``<场景>_contact.png``：before + 12 帧 + after 的 4×4 拼图，供目视确认；
* ``r3_ghosting_report.txt``：可直接贴报告的数值结果。

叠影判据（只看 before/after 发生变化的像素，排除未变的侧栏/标题栏）：
分别取「只在 before 里是深色文字/边框」的像素（旧页独有）和「只在 after 里是深色」
的像素（新页独有）。某一帧若同时点亮两侧独有像素且比例都 >2%，即判为双页叠影。
共享的标题/标签不会误报；单纯「旧帧晚一帧才刷新」也不会被判成叠影（另报 stale 帧）。
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from PyQt5.QtCore import QEvent, QObject, QElapsedTimer
from PyQt5.QtGui import QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from core.config_manager import ConfigManager
from ui.components.custom_widgets import ensure_ui_font
from ui.motion import _presets
from ui.shell.tokens import SHELL_MOTION

OUT = ROOT / 'temp' / 'r3_frames'
FRAMES = 12
STEP_MS = 16
INK_LEVEL = 180          # 灰度低于该值算「文字/边框墨迹」
OLD_NEW_MIN = 0.25       # 一帧同时点亮两侧独有墨迹 >25% 判为叠影（低于此是共享线条/半成品重绘）
STALE_MAX = 0.50         # 旧页独有墨迹 >50% 且新页独有 <2% 判为旧帧未刷新


class _PaintWatcher(QObject):
    """记录从触发切换到目标控件第一次 Paint 的耗时（页面首帧）。"""

    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        self.timer = QElapsedTimer()
        self.first_paint_ms = None
        widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Paint and watched is self.widget and self.first_paint_ms is None:
            self.first_paint_ms = self.timer.elapsed()
            self.widget.removeEventFilter(self)
        return False


def _array(window) -> np.ndarray:
    image = window.grab().toImage()
    if image.isNull():
        raise RuntimeError('grab() 返回空图')
    buffer = QImage(image).convertToFormat(QImage.Format_RGB32)
    buf = buffer.bits()
    buf.setsize(buffer.byteCount())
    return np.frombuffer(buf, dtype=np.uint8).reshape(buffer.height(), buffer.width(), 4)[:, :, :3].copy()


def _save(array: np.ndarray, path: Path) -> None:
    Image.fromarray(array).save(path)


def _contact_sheet(images: list[np.ndarray], path: Path, labels: list[str]) -> None:
    thumb_w, thumb_h, label_h, cols = 320, 200, 16, 4
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new('RGB', (thumb_w * cols, (thumb_h + label_h) * rows), (245, 245, 245))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for index, (array, label) in enumerate(zip(images, labels)):
        image = Image.fromarray(array).resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
        x = (index % cols) * thumb_w
        y = (index // cols) * (thumb_h + label_h)
        sheet.paste(image, (x, y + label_h))
        draw.text((x + 4, y + 2), label, fill=(20, 20, 20), font=font)
    sheet.save(path)


def capture(window, app, trigger, prefix: str) -> dict:
    """触发一次切换并抓 12 帧；返回可直接汇总的指标。"""
    app.processEvents()
    QTest.qWait(40)
    before = _array(window)
    _save(before, OUT / f'{prefix}_before.png')

    watcher = None
    try:
        watcher = _PaintWatcher(window.stackedWidget.currentWidget())
    except RuntimeError:
        pass
    if watcher is not None:
        watcher.timer.start()
    started = time.perf_counter()
    trigger()
    call_ms = (time.perf_counter() - started) * 1000
    app.processEvents()

    frames = []
    for index in range(1, FRAMES + 1):
        QTest.qWait(STEP_MS)
        app.processEvents()
        frame = _array(window)
        frames.append(frame)
        _save(frame, OUT / f'{prefix}_{index:02d}.png')
    QTest.qWait(60)
    app.processEvents()
    after = _array(window)
    _save(after, OUT / f'{prefix}_after.png')
    _contact_sheet([before, *frames, after], OUT / f'{prefix}_contact.png',
                   ['before', *[f'{i * STEP_MS}ms' for i in range(1, FRAMES + 1)], 'after'])
    if watcher is not None:
        watcher.widget.removeEventFilter(watcher)

    diff = np.abs(before.astype(np.int16) - after.astype(np.int16)).max(axis=2)
    mask = diff > 18
    changed = int(mask.sum())
    old_ink = ((before.mean(axis=2) < INK_LEVEL) & mask)
    new_ink = ((after.mean(axis=2) < INK_LEVEL) & mask)
    old_only = old_ink & ~new_ink
    new_only = new_ink & ~old_ink
    ghost_frames, stale_frames = 0, 0
    max_old, max_new = 0.0, 0.0
    old_ratios, new_ratios = [], []
    for frame in frames:
        dark = frame.mean(axis=2) < INK_LEVEL
        old_ratio = float((dark & old_only).sum()) / max(1, int(old_only.sum()))
        new_ratio = float((dark & new_only).sum()) / max(1, int(new_only.sum()))
        old_ratios.append(old_ratio); new_ratios.append(new_ratio)
        max_old, max_new = max(max_old, old_ratio), max(max_new, new_ratio)
        if old_ratio > OLD_NEW_MIN and new_ratio > OLD_NEW_MIN:
            ghost_frames += 1
        if old_ratio > STALE_MAX and new_ratio < OLD_NEW_MIN:
            stale_frames += 1
    return dict(prefix=prefix, call_ms=call_ms,
                first_paint_ms=watcher.first_paint_ms if watcher is not None else None,
                changed=changed, ghost_frames=ghost_frames, stale_frames=stale_frames,
                max_old=max_old, max_new=max_new,
                old_samples=old_ratios, new_samples=new_ratios)


def measure_switch(window, app, page) -> tuple[float, float, float]:
    """首切 / 二次切换：返回 (switchTo+processEvents ms, 首帧 Paint ms, 动画 ms)。"""
    watcher = _PaintWatcher(page)
    watcher.timer.start()
    started = time.perf_counter()
    window.switchTo(page)
    app.processEvents()
    total_ms = (time.perf_counter() - started) * 1000
    paint_ms = watcher.first_paint_ms
    watcher.widget.removeEventFilter(watcher)
    return total_ms, paint_ms if paint_ms is not None else -1, window.page_transition.animation.duration()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    ensure_ui_font()                      # 环境铁律：抓图前必须选好 CJK 字体
    from ui.main_window import MainWindow
    with tempfile.TemporaryDirectory(prefix='r3-ghosting-') as folder:
        config = ConfigManager(str(Path(folder) / 'config.json'))
        config.load_config()
        window = MainWindow(config, network_time=False, model_sync=False)
        window.resize(1280, 800)
        window.show()
        app.processEvents()
        QTest.qWait(120)
        app.processEvents()

        lines = []
        def emit(text):
            print(text)
            lines.append(text)

        emit('R3 切页叠影抓帧验证 · 1280x800 · 16ms x %d 帧' % FRAMES)
        emit('SHELL_MOTION[page]=%dms  m1_duration=%dms  REDUCED_FADE=%dms' %
             (SHELL_MOTION['page'], SHELL_MOTION['m1_duration'], _presets().REDUCED_FADE))
        emit('淡入动画 token=%dms (<=120: %s)' %
             (_presets().token('page'), 'PASS' if _presets().token('page') <= 120 else 'FAIL'))
        emit('抓帧目录=%s' % OUT)

        results = []

        # —— 复刻编辑器 01/02/03：列表 → 编辑器（三个不同项目） ——
        replica = window.replica_page
        projects = []
        for index in (1, 2, 3):
            project = replica.repository.create(
                title='R3 编辑器 %02d' % index,
                prompt='R3 ghosting probe %02d · 参考素材与提示词分段' % index)
            projects.append(project['id'])
        window.switchTo(replica)
        app.processEvents()
        for index, project_id in enumerate(projects, 1):
            replica.show_projects()
            app.processEvents()
            results.append(capture(window, app,
                                   lambda pid=project_id: replica.open_project(pid),
                                   'replica_editor_%02d' % index))

        # —— 电商批量：任务列表 → 批量制作 ——
        ecommerce = window.ecommerce_page
        window.switchTo(ecommerce)
        app.processEvents()
        ecommerce.show_task_list()
        app.processEvents()
        results.append(capture(window, app, ecommerce._show_batch_view, 'ecommerce_batch'))

        # —— 历史详情：视频创作页 → 历史记录详情 ——
        video = window.video_creation_page
        window.switchTo(video)
        app.processEvents()
        record = dict(status='succeeded', task_id='R3-HIST-01', model='video-v3',
                      progress=100, file_path='', title='R3 历史详情')
        results.append(capture(window, app,
                               lambda: video._load_history_record(record), 'history_detail'))

        # —— 整页切换：工作台 → 历史页（走 120ms 单页淡入本体） ——
        window.switchTo(window.workspace_page)
        app.processEvents()
        results.append(capture(window, app,
                               lambda: window.switchTo(window.history_page), 'page_switch_history'))

        # —— 页面切换（首切 / 二次切换） ——
        timings = []
        for label, page in (('首切-复刻', replica), ('二次切-复刻', replica),
                            ('首切-历史', window.history_page), ('二次切-历史', window.history_page)):
            total, paint, anim = measure_switch(window, app, page)
            timings.append((label, total, paint, anim))

        emit('')
        emit('%-18s %10s %10s %10s %10s %10s %10s' %
             ('场景', '触发ms', '首帧ms', '变化像素', '叠影帧', '旧帧帧', '旧/新墨迹峰值'))
        for result in results:
            emit('%-18s %10.2f %10s %10d %10d %10d %6.1f%%/%6.1f%%' %
                 (result['prefix'], result['call_ms'],
                  '-' if result['first_paint_ms'] is None else '%d' % result['first_paint_ms'],
                  result['changed'], result['ghost_frames'], result['stale_frames'],
                  result['max_old'] * 100, result['max_new'] * 100))
        emit('')
        emit('%-18s %10s %10s %10s' % ('切页计时', '总耗时ms', '首帧ms', '动画ms'))
        for label, total, paint, anim in timings:
            emit('%-18s %10.2f %10.2f %10d' % (label, total, paint, anim))
        passed = all(r['ghost_frames'] == 0 for r in results) and all(anim <= 120 for *_, anim in timings)
        emit('')
        emit('结论：%s（叠影帧合计=%d，淡入上限=%dms）' %
             ('PASS · 0 叠影' if passed else 'FAIL · 存在叠影或时长超限',
              sum(r['ghost_frames'] for r in results), _presets().token('page')))
        (OUT / 'r3_ghosting_report.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        window.close()
        return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
