"""Offline Qt integration tests: real orchestration/files, injected model clients."""
import base64
import json
import os
from pathlib import Path
import struct
import tempfile
import threading
import time
import unittest
import zlib
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication, QLabel

from core.builtin_relay import BUILTIN_RELAY
from core.config_manager import ConfigManager
from core.i18n import tr
from core.ecommerce.manager import EcommerceImageManager
from core.ecommerce.platforms import domestic, overseas, LANGUAGE_TEXT, RATIOS, MAX_PLATFORMS
from core.ecommerce.image_client import TIER_SHORT_EDGE
from core.ecommerce.persistence import EcommerceImageStore
from core.ecommerce.platforms import get_platform
from core.i18n import set_language
from core.line_routing import resolve_line
from tests.test_ecommerce_manager import TEST_KEY, fake_analysis, fake_image as manager_fake_image
from tests.test_task_manager import wait_until
from ui import materials
from ui.tokens import px
from ui.components.ecommerce_result_panel import EcommerceResultCard, EcommerceResultPanel
from ui.pages.ecommerce_page import EcommercePage, EcommerceWorker, _LIVE_WORKERS
from ui.pages.ecommerce_batch_page import EcommerceBatchPage


# The networking fixture only checks PNG magic; Qt thumbnails need valid CRCs.
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg==')


def solid_png(width, height, rgb):
    def chunk(name, payload):
        return (struct.pack('!I', len(payload)) + name + payload +
                struct.pack('!I', zlib.crc32(name + payload) & 0xFFFFFFFF))

    scanline = b'\x00' + bytes(rgb) * width
    raw = scanline * height
    header = struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) +
            chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def fake_image(*args, **kwargs):
    result = manager_fake_image(*args, **kwargs)
    result.png_bytes = PNG
    return result


class EcommerceResultCardWarningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')

    def test_reference_token_notices(self):
        base = dict(item_id='fixture-item', kind='carousel', seq=1, status='pending')

        cases = (
            ('no references and zero tokens',
             dict(reference_paths=[], image_tokens=0,
                  warnings=['参考图可能未被模型采用（image_tokens=0）',
                            '参考图可能未被模型采用，请核对']),
             '', False, 'warning'),
            ('references and zero tokens',
             dict(reference_paths=['reference.png'], image_tokens=0, warnings=[]),
             '参考图可能未被模型采用，请核对', False, 'warning'),
            ('references and positive tokens',
             dict(reference_paths=['one.png', 'two.png'], image_tokens=24, warnings=[]),
             '已参考 2 张图（image_tokens=24）', True, 'success'),
            ('references and unknown tokens',
             dict(reference_paths=['reference.png'], image_tokens=None,
                  warnings=['参考图可能未被模型采用（image_tokens=0）']),
             '', False, 'warning'),
        )
        colors = materials.palette()
        for label, fields, expected_text, feedback_positive, color in cases:
            with self.subTest(case=label):
                card = EcommerceResultCard(dict(base, **fields))
                self.assertEqual(card.warning_label.text(), expected_text)
                self.assertTrue(card.warning_label.isHidden())
                self.assertTrue(card.error_label.isHidden())
                self.assertTrue(card.size_label.isHidden())
                self.assertEqual(card._feedback_positive, feedback_positive)
                self.assertIn(colors[color], card.warning_label.styleSheet())
                card.deleteLater()
                self.app.processEvents()

    def test_thumbnail_uses_responsive_square_cover_and_shared_placeholder_size(self):
        from tests.qt_scale_support import reset_interface_scaling
        from tests.test_interface_scaling import FakeScreen
        from ui.scaling import apply_interface_scale
        reset_interface_scaling(self.app)
        self.addCleanup(reset_interface_scaling, self.app)
        image_path = Path(__file__).with_name('_result_thumbnail_fixture.png')
        card = failed = None
        try:
            image_path.write_bytes(solid_png(1024, 1820, (42, 157, 102)))

            base = dict(item_id='portrait-item', kind='carousel', seq=1,
                        file_path=str(image_path), status='succeeded')
            card = EcommerceResultCard(base, adaptive=False)
            card.resize(280, 280)
            card.show()
            self.app.processEvents()
            wait_until(lambda: not card.thumbnail._resize_timer.isActive())

            initial = card.thumbnail.size()
            self.assertGreater(initial.width(), 0)
            self.assertAlmostEqual(initial.width() / initial.height(), 1, delta=0.04)
            pixmap = card.thumbnail.pixmap()
            self.assertIsNotNone(pixmap)
            self.assertAlmostEqual((pixmap.width() / pixmap.devicePixelRatioF()) /
                                   (pixmap.height() / pixmap.devicePixelRatioF()),
                                   1, delta=0.04)

            # Ignore the rounded edge and sample the image canvas for uncovered pixels.
            rendered = pixmap.toImage()
            dpr = pixmap.devicePixelRatioF()
            left, top = round(5 * dpr), round(5 * dpr)
            right = rendered.width() - left
            bottom = rendered.height() - top
            covered = 0
            total = 0
            for y in range(top, bottom, max(1, round(8 * dpr))):
                for x in range(left, right, max(1, round(8 * dpr))):
                    total += 1
                    if rendered.pixelColor(x, y).alpha() > 240:
                        covered += 1
            self.assertGreaterEqual(covered / max(total, 1), 0.99)

            old_size = card.thumbnail.size()
            card.resize(420, 420)
            self.app.processEvents()
            wait_until(lambda: not card.thumbnail._resize_timer.isActive())
            self.assertGreater(card.thumbnail.width(), old_size.width())
            self.assertFalse(card.thumbnail.pixmap().isNull())

            failed = EcommerceResultCard(dict(base, item_id='failed-item', status='failed',
                                              error='失败'))
            failed.resize(420, 420)
            failed.show()
            self.app.processEvents()
            self.assertEqual(card.thumbnail.size(), failed.thumbnail.size())
            for scale in (1.0, 1.25, 1.5, 1.75):
                with self.subTest(scale=scale):
                    apply_interface_scale(self.app, FakeScreen(), '1.0')
                    self.app._interface_scaler.apply(scale)
                    for entry in (card, failed):
                        entry.resize(round(280 * scale), round(280 * scale))
                    self.app.processEvents()
                    wait_until(lambda: all(not entry.thumbnail._resize_timer.isActive()
                                           for entry in (card, failed)))
                    self.assertEqual(card.thumbnail.size(), failed.thumbnail.size())
                    self.assertAlmostEqual(card.thumbnail.width() / card.thumbnail.height(),
                                           1, delta=0.04)
                    pixmap = card.thumbnail.pixmap()
                    self.assertAlmostEqual(pixmap.width() / pixmap.devicePixelRatioF(),
                                           card.thumbnail.width(), delta=1)
                    rendered = pixmap.toImage()
                    # The vertical centre crosses both sides of a portrait cover.
                    for x in (round(rendered.width() * part) for part in (0.02, 0.5, 0.98)):
                        self.assertGreater(rendered.pixelColor(x, rendered.height() // 2).alpha(), 240)
        finally:
            if failed is not None:
                failed.deleteLater()
            if card is not None:
                card.deleteLater()
            self.app.processEvents()
            image_path.unlink(missing_ok=True)

    def test_multi_card_panel_keeps_failed_action_clear_after_initial_layout_and_resize(self):
        panel = EcommerceResultPanel()
        panel.resize(980, 1800)
        for index in range(6):
            panel.update_item(dict(
                item_id=f'failed-{index}', kind='carousel', seq=index + 1,
                status='failed', error='生成失败', warnings=[],
            ))
        panel.show()
        try:
            for width in (980, 620, 1080, 760):
                panel.resize(width, 1800)
                self.app.processEvents()
                QTest.qWait(20)

                button_rect = panel.regenerate_failed_button.geometry()
                self.assertTrue(panel.regenerate_failed_button.isEnabled())
                self.assertEqual(len(panel.cards), 6)
                for card in panel.ordered_cards():
                    self.assertGreaterEqual(card.geometry().top(), button_rect.bottom())
                    self.assertFalse(card.geometry().intersects(button_rect))
                    expected_height = card.thumbnail.width()
                    self.assertEqual(card.thumbnail.height(), expected_height)
        finally:
            panel.close()
            panel.deleteLater()
            self.app.processEvents()

    def test_legacy_error_details_are_summarized_with_original_in_tooltip(self):
        records = (
            ('{"error":{"type":"invalid_request_error","message":"Unknown parameter"}}',
             'HTTP 400'),
            ('AI 分析失败：{"error":{"code":503,"message":"Service unavailable"}}（旧诊断）',
             '上游服务暂时不可用'),
            ("HTTPSConnectionPool(host='api.example.test', port=443): SSLError: UNEXPECTED_EOF_WHILE_READING",
             'SSL'),
        )
        for raw_error, expected_fragment in records:
            with self.subTest(error=expected_fragment):
                card = EcommerceResultCard(dict(item_id='legacy-error', kind='carousel', seq=1,
                                                status='failed', error=raw_error))
                self.assertIn(expected_fragment, card.error_label.text())
                self.assertNotIn('HTTPSConnectionPool', card.error_label.text())
                self.assertNotIn('{"error"', card.error_label.text())
                self.assertEqual(card.error_label.toolTip(), raw_error)
                card.deleteLater()
                self.app.processEvents()


class EcommercePageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        set_language('zh-CN')
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.config = ConfigManager(self.root / 'config.json')
        self.config.config['api'].update(base_url='offline-fixture', api_key=TEST_KEY)
        self.config.config['paths']['output'] = str(self.root / 'output')
        self.network = patch('requests.sessions.Session.request', side_effect=AssertionError('禁止真实联网'))
        self.network_mock = self.network.start()
        self.notices = patch('ui.pages.ecommerce_page.InfoBar.error').start()
        self.warnings = patch('ui.pages.ecommerce_page.InfoBar.warning').start()
        self.probe_patch = patch('ui.pages.ecommerce_page.probe_line',
                                 return_value=dict(ok=True, message='离线示例'))
        self.probe = self.probe_patch.start()
        self.page = EcommercePage(self.config)
        self.analysis = Mock(side_effect=fake_analysis)
        self.image = Mock(side_effect=fake_image)
        self.factory_threads = []
        self.factory = Mock(side_effect=self.make_manager)
        self.page._make_manager = self.factory

    def tearDown(self):
        if self.page.busy:
            self.page.cancel_generation()
            self.wait_until(lambda: not self.page.busy)
        for timer in getattr(self.page, '_model_probe_timers', {}).values():
            timer.stop()
        if getattr(self.page, '_model_probe_workers', None):
            self.wait_until(lambda: not self.page._model_probe_workers, timeout=3000)
        self.page.close()
        self.page.deleteLater()
        QTest.qWait(20)
        self.network_mock.assert_not_called()
        patch.stopall()
        self.temp.cleanup()

    def make_manager(self):
        self.factory_threads.append(QThread.currentThread())
        manager = EcommerceImageManager.build_from_config(self.config)
        manager.analysis_func = self.analysis
        manager.image_func = self.image
        return manager

    def wait_until(self, predicate, timeout=8000):
        deadline = time.monotonic() + timeout / 1000
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate(), '等待电商图后台线程超时')

    def fill_valid(self):
        self.page.platform_selector.chips['douyin'].setChecked(True)
        self.page.product_name.setText('陶瓷茶杯')
        self.page.product_info.setPlainText('耐热陶瓷，便携易清洁')
        self.page.carousel_count.setValue(2)
        self.page.detail_count.setValue(1)

    def assert_blocked(self):
        self.page.start_generation()
        self.assertIsNone(self.page._worker)
        self.factory.assert_not_called()
        self.analysis.assert_not_called()
        self.image.assert_not_called()
        self.notices.assert_called()
        self.assertFalse((self.root / 'output').exists())

    def run_to_idle(self):
        idle = QSignalSpy(self.page.idle)
        self.page.start_generation()
        self.assertIsNotNone(self.page._worker)
        self.last_worker = self.page._worker
        result = QSignalSpy(self.page._worker.finished)
        self.wait_until(lambda: len(idle) == 1)
        self.assertEqual(len(result), 1)
        return list(result[0])

    def ui_text(self):
        return '\n'.join([self.page.log_box.toPlainText()] +
                         [label.text() for label in self.page.findChildren(QLabel)])

    def run_regenerate_to_idle(self, action):
        idle = QSignalSpy(self.page.idle)
        action()
        self.assertIsNotNone(self.page._worker)
        self.last_worker = self.page._worker
        self.wait_until(lambda: len(idle) == 1)

    def assert_results_match_store(self):
        records = self.config.ecommerce_store().list_items(self.page._group['group_id'])
        self.assertTrue(records)
        self.assertTrue(all(record['status'] not in ('pending', 'running') for record in records))
        self.assertEqual(len(self.page.result_panel.cards), len(records))
        for record in records:
            card = self.page.result_panel.cards[record['item_id']]
            for field, value in record.items():
                self.assertEqual(card.record[field], value, (record['item_id'], field))
            self.assertNotIn('生成中', card.status_label.text())

    def seed_history(self, group_id='history-fixture', status='partial', *,
                     states=('succeeded', 'failed', 'pending'), name='历史茶杯', updated=1000):
        store = self.config.ecommerce_store()
        output = self.root / 'saved-output' / group_id
        output.mkdir(parents=True, exist_ok=True)
        items = []
        for seq, state in enumerate(states, 1):
            file = output / f'轮{seq}.png'
            if state == 'succeeded':
                file.write_bytes(PNG)
            items.append(dict(group_id=group_id, kind='carousel', seq=seq, title=f'展示{seq}',
                              prompt=f'Saved product carousel {seq}', status=state,
                              reference_paths=[], ratio='1:1', tier='1K',
                              model=self.config.config['ecommerce']['image_model'],
                              file_path=str(file) if state == 'succeeded' else '',
                              size='1024x1024' if state == 'succeeded' else ''))
        totals = {state: states.count(state) for state in ('pending', 'running', 'succeeded', 'failed', 'skipped')}
        store.upsert_group(dict(group_id=group_id, created_at=updated - 10, updated_at=updated,
                                status=status, product_name=name, platforms=[get_platform('douyin')],
                                output_dir=str(output), totals=dict(totals, total=len(states)),
                                config=dict(self.config.config['ecommerce'], carousel_count=len(states),
                                            detail_count=0, product_info='保存的资料',
                                            carousel_ratio='1:1', detail_ratio='3:4', tier='1K')))
        store.upsert_items_many(items)
        return store.get_group(group_id), store.list_items(group_id)

    # —— 任务列表（段2：参考软件「电商图制作」页） ——
    def history_cards(self):
        return list(self.page.task_list.cards.values())

    def history_card(self, group_id):
        card = self.page.task_list.card_for(group_id)
        self.assertIsNotNone(card, '任务列表中找不到该任务卡：%s' % group_id)
        return card

    def test_item_progress_coalesces_thirty_history_refreshes(self):
        self.page.show()
        QTest.qWait(20)
        with patch.object(self.page, '_refresh_history',
                          wraps=self.page._refresh_history) as refresh:
            for index in range(30):
                self.page._on_item(dict(
                    item_id=f'memory-group:carousel:{index + 1}',
                    group_id='memory-group', kind='carousel', seq=index + 1,
                    status='running', updated_at=index + 1, warnings=[]))
            self.assertLessEqual(refresh.call_count, 2)
            before_timer = refresh.call_count
            QTest.qWait(300)
            self.assertEqual(refresh.call_count, before_timer + 1)
            self.assertFalse(self.page._history_dirty)
            self.page._flush_history_refresh()
            self.assertEqual(refresh.call_count, before_timer + 1)

    def test_history_signature_skips_unchanged_groups_and_preserves_selection(self):
        self.seed_history('signature-group', 'failed', states=('failed',))
        with patch.object(self.page.task_list, 'update_groups',
                          wraps=self.page.task_list.update_groups) as update:
            self.page._refresh_history()
            card = self.history_card('signature-group')
            self.page.task_list.set_manage_mode(True)
            card.checkbox.setChecked(True)
            self.page._refresh_history()
            self.assertEqual(update.call_count, 1)
            self.assertIs(self.page.task_list.card_for('signature-group'), card)
            self.assertEqual(self.page.task_list.selected_ids(), ['signature-group'])
            self.assertTrue(self.page.task_list.manage_mode)

    def test_history_enrich_cache_avoids_repeated_manifest_and_disk_work(self):
        groups = [dict(
            group_id=f'cached-group-{index}', status='succeeded', updated_at=1,
            manifest={'image_model': 'offline-model', 'items': [
                dict(kind='carousel', seq=seq, status='succeeded',
                     file=str(self.root / f'missing-{index}-{seq}.png'))
                for seq in range(1, 13)]}) for index in range(2)]
        store = Mock()
        with patch('ui.pages.ecommerce_page.os.path.isfile',
                   return_value=False) as exists:
            for group in groups:
                self.page._enrich_history_group(store, dict(group))
            self.assertEqual(exists.call_count, 3 * len(groups))
            exists.reset_mock()
            for _ in range(4):
                for group in groups:
                    cached = dict(group, manifest=Mock())
                    self.page._enrich_history_group(store, cached)
                    self.assertEqual(cached['thumbs'], [])
                    self.assertEqual(cached['image_model'], 'offline-model')
            exists.assert_not_called()
            store.list_items.assert_not_called()
            changed = dict(groups[0], updated_at=2)
            self.page._enrich_history_group(store, changed)
            self.assertEqual(exists.call_count, 3)

    def test_history_touch_invalidates_cached_empty_thumbnail_before_group_finishes(self):
        group, items = self.seed_history('live-touch', 'generating', states=('pending',))
        store = self.config.ecommerce_store()
        with patch.object(self.page.task_list, 'update_groups',
                          wraps=self.page.task_list.update_groups) as update:
            self.page._history_dirty = True
            self.page._flush_history_refresh()
            card = self.history_card(group['group_id'])
            self.assertEqual(card.group['thumbs'], [])
            self.assertFalse(card.thumb_labels[0].has_image)
            previous_signature = self.page._history_signature

            image = self.root / 'live-touch.png'
            image.write_bytes(solid_png(120, 120, (66, 134, 120)))
            store.upsert_item(dict(items[0], status='succeeded', file_path=str(image)))
            # Item 行变化本身不改变组签名：保留这个断言，避免只测了最终整组刷新。
            self.page._history_dirty = True
            self.page._flush_history_refresh()
            self.assertEqual(update.call_count, 1)
            self.assertEqual(card.group['thumbs'], [])

            touched = store.touch_group(group['group_id'], totals=store.item_counts(group['group_id']))
            self.assertEqual(touched['status'], 'generating')
            self.page._history_dirty = True
            self.page._flush_history_refresh()
            self.assertEqual(update.call_count, 2)
            self.assertNotEqual(self.page._history_signature, previous_signature)
            self.assertIs(self.history_card(group['group_id']), card)
            self.assertEqual(card.thumb_labels[0].path, str(image))
            self.assertEqual(self.page._enrich_cache[group['group_id']]['updated_at'],
                             touched['updated_at'])
            self.wait_until(lambda: card.thumb_labels[0].has_image, timeout=300)
            self.assertFalse(card.thumb_labels[0].pixmap().isNull())

    def test_item_success_becomes_visible_in_task_list_within_one_refresh_window(self):
        group, items = self.seed_history('live-event', 'generating', states=('pending',))
        store = self.config.ecommerce_store()
        self.page.show()
        QTest.qWait(20)
        self.page._on_group(group)
        self.page._on_item(items[0])
        self.page._flush_history_refresh()
        card = self.history_card(group['group_id'])
        self.assertFalse(card.thumb_labels[0].has_image)
        image = self.root / 'live-event.png'
        image.write_bytes(solid_png(120, 120, (80, 140, 120)))
        saved = store.upsert_item(dict(items[0], status='succeeded', file_path=str(image),
                                       updated_at=time.time()))

        started = time.monotonic()
        self.page._on_item(saved)
        # manager 发出 item 回调后才 touch；延迟快照必须读取 touch 后的新组记录。
        store.touch_group(group['group_id'], totals=store.item_counts(group['group_id']))
        self.assertTrue(self.page._history_timer.isActive())
        self.wait_until(lambda: card.thumb_labels[0].has_image, timeout=400)
        self.assertLessEqual(time.monotonic() - started, 0.4)
        self.assertEqual(card.thumb_labels[0].path, str(image))
        self.assertEqual(card.group['status'], 'generating')

    def test_group_notification_after_delayed_touch_recovers_consumed_item_refresh(self):
        group, items = self.seed_history('live-touch-race', 'generating', states=('pending',))
        store = self.config.ecommerce_store()
        self.page.show()
        self.app.processEvents()
        self.page._on_group(group)
        self.page._on_item(items[0])
        self.page._flush_history_refresh()
        card = self.history_card(group['group_id'])
        signature = self.page._history_signature
        self.assertFalse(card.thumb_labels[0].has_image)

        class QueuedProgress(QObject):
            item = pyqtSignal(object)
            group = pyqtSignal(object)

        bridge = QueuedProgress()
        bridge.item.connect(self.page._on_item, Qt.QueuedConnection)
        bridge.group.connect(self.page._on_group, Qt.QueuedConnection)
        manager = self.make_manager()
        manager.on_item = bridge.item.emit
        manager.on_group = bridge.group.emit
        entered, release = threading.Event(), threading.Event()
        touch = store.touch_group

        def delayed_touch(*args, **kwargs):
            entered.set()
            if not release.wait(3):
                raise AssertionError('离线 touch 屏障未释放')
            return touch(*args, **kwargs)

        worker = threading.Thread(target=manager._generate,
                                  args=(group, items[0], threading.Event()))
        with patch.object(store, 'touch_group', side_effect=delayed_touch):
            worker.start()
            try:
                self.assertTrue(entered.wait(2), '图片回调后未进入 touch 屏障')
                self.wait_until(lambda: self.page._items.get(('carousel', 1), {}).get(
                    'status') == 'succeeded', timeout=300)
                self.assertTrue(self.page._history_dirty)
                # 精确模拟旧 timer 在 touch 完成前触发：旧签名跳过绘制并消耗 dirty。
                self.page._flush_history_refresh()
                self.assertFalse(self.page._history_dirty)
                self.assertFalse(self.page._history_timer.isActive())
                self.assertEqual(self.page._history_signature, signature)
                self.assertFalse(card.thumb_labels[0].has_image)

                started = time.monotonic()
                release.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.wait_until(lambda: card.thumb_labels[0].has_image, timeout=400)
                self.assertLessEqual(time.monotonic() - started, 0.4)
            finally:
                release.set()
                worker.join(3)
        saved = store.list_items(group['group_id'])[0]
        self.assertEqual(saved['status'], 'succeeded')
        self.assertEqual(card.thumb_labels[0].path, saved['file_path'])
        self.assertIs(self.history_card(group['group_id']), card)
        self.assertEqual(card.group['status'], 'generating')
        self.assertGreater(card.group['updated_at'], group['updated_at'])
        self.assertFalse(card.thumb_labels[0].pixmap().isNull())

    def assert_final_group_visible_with_nonadvancing_clock(self, *, rollback=False):
        self.page.show_single_creation()
        self.page.show()
        self.app.processEvents()

        class QueuedProgress(QObject):
            item = pyqtSignal(object)
            group = pyqtSignal(object)

        bridge = QueuedProgress()
        bridge.item.connect(self.page._on_item, Qt.QueuedConnection)
        bridge.group.connect(self.page._on_group, Qt.QueuedConnection)
        manager = self.make_manager()
        clock = [1700000000.]
        groups = []

        def notify_group(record):
            groups.append(record)
            bridge.group.emit(record)
            # 图片成功后的 touch 已完成；此时模拟用户/系统将墙上时钟回拨。
            if (rollback and record['status'] == 'generating'
                    and record.get('totals', {}).get('succeeded')):
                clock[0] = 1699999940.

        manager.on_group = notify_group
        manager.on_item = bridge.item.emit
        try:
            with patch('core.ecommerce.manager.time.time', side_effect=lambda: clock[0]):
                group_id = manager.start_group(
                    ['douyin'], '同刻茶杯', '离线时序验证', 'zh', 1, 0, '1:1', '3:4', '1K')
            self.app.processEvents()
            self.assertEqual(groups[-1]['status'], 'succeeded')
            self.assertEqual(self.config.ecommerce_store().get_group(group_id)['status'], 'succeeded')
            # 直接检查组信号，避免 _on_result 的最终读取掩盖过期判断导致的终态丢失。
            self.assertEqual(self.page._group['status'], 'succeeded')
            self.assertEqual(self.page._right_state, 'finished')
            self.assertTrue(self.page.result_panel.isVisible())
            self.assertEqual(len(self.page.result_panel.cards), 1)
            self.assertEqual(next(iter(self.page.result_panel.cards.values())).record['status'], 'succeeded')
        finally:
            manager.on_group = manager.on_item = None
            bridge.group.disconnect(self.page._on_group)
            bridge.item.disconnect(self.page._on_item)
            bridge.deleteLater()
            self.app.processEvents()

    def test_same_clock_tick_final_group_is_not_discarded_after_live_touch(self):
        self.assert_final_group_visible_with_nonadvancing_clock()

    def test_clock_rollback_final_group_is_not_discarded_after_live_touch(self):
        self.assert_final_group_visible_with_nonadvancing_clock(rollback=True)

    def test_success_item_updates_submission_cell_immediately_then_decodes_within_200ms(self):
        group, items = self.seed_history('live-grid', 'generating', states=('pending',))
        self.page.show_single_creation()
        self.page.show()
        QTest.qWait(20)
        self.page._on_group(group)
        self.page._on_item(items[0])
        image = self.root / 'live-grid.png'
        image.write_bytes(solid_png(120, 120, (85, 148, 130)))
        saved = self.config.ecommerce_store().upsert_item(
            dict(items[0], status='succeeded', file_path=str(image), updated_at=time.time()))

        started = time.monotonic()
        self.page._on_item(saved)
        cell = self.page.submission_view.cells[('carousel', 1)]
        self.assertEqual(cell.property('cellState'), 'succeeded')
        self.wait_until(lambda: cell.thumbnail.has_image, timeout=200)
        self.assertLessEqual(time.monotonic() - started, 0.2)
        self.assertFalse(cell.thumbnail.pixmap().isNull())
        self.assertEqual(cell.thumbnail.path, str(image))

    def test_history_refresh_timer_does_not_restart_for_continuous_item_progress(self):
        self.page.show()
        QTest.qWait(20)
        self.page._schedule_history_refresh()
        QTest.qWait(80)
        remaining = self.page._history_timer.remainingTime()
        self.assertGreater(remaining, 0)
        self.page._schedule_history_refresh()
        self.assertLessEqual(self.page._history_timer.remainingTime(), remaining)

    def test_generating_history_uses_live_items_instead_of_previous_manifest(self):
        group, items = self.seed_history('live-manifest', 'generating', states=('pending',))
        store = self.config.ecommerce_store()
        store.upsert_group(dict(group, manifest={'items': [
            dict(kind='carousel', seq=1, status='failed', title='旧结果')]}))
        self.page._history_dirty = True
        self.page._flush_history_refresh()
        self.assertEqual(self.history_card(group['group_id']).group['thumbs'], [])

        image = self.root / 'live-manifest.png'
        image.write_bytes(solid_png(120, 120, (91, 155, 135)))
        store.upsert_item(dict(items[0], status='succeeded', file_path=str(image)))
        store.touch_group(group['group_id'], totals=store.item_counts(group['group_id']))
        self.page._history_dirty = True
        self.page._flush_history_refresh()
        self.assertEqual(self.history_card(group['group_id']).thumb_labels[0].path, str(image))

    def test_hidden_history_waits_for_show_and_first_frame_flush_is_deferred(self):
        self.seed_history('show-group', 'succeeded', states=())
        with patch.object(self.page, '_refresh_history',
                          wraps=self.page._refresh_history) as refresh:
            self.page._schedule_history_refresh()
            self.assertTrue(self.page._history_dirty)
            self.assertFalse(self.page._history_timer.isActive())
            self.page.show()
            refresh.assert_not_called()
            self.assertFalse(self.page.task_list.updatesEnabled())
            QTest.qWait(20)
            refresh.assert_called_once_with()
            self.assertTrue(self.page.task_list.updatesEnabled())
            self.assertIsNotNone(self.page.task_list.card_for('show-group'))
            self.page.show_single_creation()
            self.page.show_task_list()
            QTest.qWait(180)
            self.assertEqual(len(self.page.task_list.cards), 1)

    def test_history_flush_restores_first_frame_updates_on_error(self):
        self.page._history_dirty = True
        self.page._history_signature = (('failed-snapshot', 1, 'failed'),)
        self.page._history_persistence_available = True
        self.page.task_list.setUpdatesEnabled(False)
        with patch.object(self.page, '_refresh_history', side_effect=OSError('fixture')):
            with self.assertRaises(OSError):
                self.page._flush_history_refresh()
        self.assertTrue(self.page.task_list.updatesEnabled())
        self.assertFalse(self.page._history_timer.isActive())
        self.assertTrue(self.page._history_dirty)
        self.assertIsNone(self.page._history_signature)
        self.assertIsNone(self.page._history_persistence_available)
        self.page._flush_history_refresh()
        self.assertFalse(self.page._history_dirty)
        self.assertEqual(self.page._history_signature, ())

    def test_terminal_group_flushes_pending_history_and_stops_timer(self):
        group, _ = self.seed_history('terminal-group', 'succeeded', states=())
        self.page.show()
        QTest.qWait(20)
        self.page._schedule_history_refresh()
        self.assertTrue(self.page._history_timer.isActive())
        with patch.object(self.page, '_refresh_history',
                          wraps=self.page._refresh_history) as refresh:
            self.page._on_group(group)
            refresh.assert_called_once_with()
            self.assertFalse(self.page._history_timer.isActive())
            QTest.qWait(220)
            refresh.assert_called_once_with()
            refresh.reset_mock()
            self.page._on_result(group['group_id'], '')
            refresh.assert_called_once_with()
            refresh.reset_mock()
            self.page._thread_stopped()
            refresh.assert_called_once_with()

    def test_history_buttons_defer_refresh_and_delete_clears_enrich_cache(self):
        group, _ = self.seed_history('deferred-group', 'succeeded', states=())
        self.page._refresh_history()
        self.assertIn(group['group_id'], self.page._enrich_cache)
        with patch.object(self.page, '_refresh_history',
                          wraps=self.page._refresh_history) as refresh:
            self.history_card(group['group_id']).view_button.click()
            refresh.assert_not_called()
            QTest.qWait(10)
            refresh.assert_called_once_with()
            refresh.reset_mock()
            self.page._delete_history_groups([group['group_id']])
            self.assertNotIn(group['group_id'], self.page._enrich_cache)
            refresh.assert_not_called()
            QTest.qWait(10)
            refresh.assert_called_once_with()
            self.assertIsNone(self.page.task_list.card_for(group['group_id']))

    def test_default_view_is_task_list_and_switches(self):
        page = self.page
        self.assertEqual(page.stack.count(), 3)
        self.assertEqual(page.current_view_index(), page.TASK_VIEW)
        page.task_list.new_create_button.click()
        self.assertEqual(page.current_view_index(), page.SINGLE_VIEW)
        self.assertEqual(page.product_name.text(), '')
        page.show_task_list()
        self.assertEqual(page.current_view_index(), page.TASK_VIEW)
        page.task_list.batch_create_button.click()
        self.assertEqual(page.current_view_index(), page.BATCH_VIEW)
        self.assertIsInstance(page.batch_page, EcommerceBatchPage)
        self.assertIn('批量制作', page.batch_page.title_label.text())
        self.assertEqual(page.task_list.manage_mode, False)

    def test_history_lists_latest_groups_names_platforms_stages_times_and_totals(self):
        from datetime import datetime
        records = []
        for index, status in enumerate(('succeeded', 'partial', 'failed', 'analyzing')):
            group, _items = self.seed_history(f'history-{index}', status, updated=1000 + index,
                                             name='' if index == 3 else f'商品{index}',
                                             states=('succeeded',) if status == 'succeeded' else ('failed',))
            records.append(group)
        self.page._refresh_history()
        QTest.qWait(10)
        groups = self.page.task_list.groups()
        self.assertEqual([group['group_id'] for group in groups],
                         [group['group_id'] for group in records[::-1]])
        cards = self.history_cards()
        self.assertEqual([card.status_badge.text() for card in cards],
                         ['分析中', '出错', '部分·失败', '已完成'])
        self.assertEqual(cards[0].name_label.text(), records[-1]['group_id'][:8])
        self.assertEqual(cards[1].name_label.text(), '商品2')
        self.assertEqual([chip.text() for chip in cards[0].platform_chips],
                         [get_platform('douyin')['name']])
        self.assertEqual(cards[0].time_label.text(),
                         datetime.fromtimestamp(993).strftime('%Y-%m-%d %H:%M'))
        self.assertIn('轮播图 1 张', cards[-1].counts_label.text())
        self.assertIn(materials.palette()['error'], cards[1].status_badge.styleSheet())
        self.assertIn(materials.palette()['warning'], cards[2].status_badge.styleSheet())
        self.assertTrue(all(card.resume_action.isEnabled() for card in cards[:-1]))
        self.assertFalse(cards[-1].resume_action.isEnabled())
        self.assertEqual([thumbs for thumbs in cards[0].thumbs], [])
        self.assertEqual(cards[1].thumb_count, 0)
        self.factory.assert_not_called()

    def test_history_tabs_and_counts_filter_groups(self):
        self.seed_history('done-task', 'succeeded', updated=1003, states=('succeeded',))
        self.seed_history('running-task', 'generating', updated=1002, states=('running',))
        self.seed_history('failed-task', 'failed', updated=1001, states=('failed',))
        self.page._refresh_history()
        ledger = self.page.task_list
        expected = {'all': 3, 'generating': 1, 'done': 1, 'issue': 1}
        for key, count in expected.items():
            self.assertEqual(ledger.tab_buttons[key].count_label.text(), str(count), key)
        self.assertEqual(ledger.tab_buttons['all'].name_label.text(), '全部')
        ledger.set_tab('done')
        self.assertEqual([card.group_id for card in self.history_cards()], ['done-task'])
        ledger.set_tab('issue')
        self.assertEqual([card.group_id for card in self.history_cards()], ['failed-task'])
        ledger.set_tab('generating')
        self.assertEqual([card.group_id for card in self.history_cards()], ['running-task'])
        ledger.set_tab('all')
        self.assertEqual(len(self.history_cards()), 3)
        self.assertEqual(ledger.current_tab, 'all')
        self.factory.assert_not_called()

    def test_interrupted_history_group_shows_reconciliation_reason(self):
        group, _items = self.seed_history('interrupted-history', 'failed', states=('failed',))
        group['error'] = '上次运行未正常结束（程序中断）'
        self.config.ecommerce_store().upsert_group(group)

        self.page._refresh_history()

        status = self.history_card(group['group_id']).status_badge.text()
        self.assertEqual(status, tr('上次运行未正常结束（程序中断）'))
        self.assertNotEqual(status, tr('分析中'))

    def test_history_item_progress_summarizes_raw_errors_and_preserves_diagnostics(self):
        cases = (
            ('{"error":{"code":503,"message":"service unavailable","type":"upstream_error"}}',
             '上游服务暂时不可用'),
            ('HTTPSConnectionPool(host=probe.invalid): SSLError: UNEXPECTED_EOF',
             '与中转站的 SSL 连接被中断'),
            ('上次运行未正常结束（程序中断）', '上次运行未正常结束（程序中断）'),
        )
        for index, (raw, expected) in enumerate(cases):
            with self.subTest(error=raw):
                group, items = self.seed_history(f'raw-error-{index}', 'failed', states=('failed',))
                items[0]['error'] = raw
                store = self.config.ecommerce_store()
                store.upsert_items_many(items)
                self.page._on_group(group)
                label = self.page.item_labels[('carousel', 1)]
                self.assertIn(expected, label.text())
                self.assertNotIn('HTTPSConnectionPool', label.text())
                self.assertNotIn('{"error"', label.text())
                self.assertEqual(label.toolTip(), raw)
                self.assertEqual(store.list_items(group['group_id'])[0]['error'], raw)

    def test_group_error_is_logged_once_per_worker_run(self):
        record = dict(group_id='dedup-group', status='failed', updated_at=10,
                      totals={'succeeded': 0, 'failed': 1, 'skipped': 0},
                      error='同一组错误')
        self.page._on_group(record)
        self.page._on_group(dict(record))
        self.page._on_result('dedup-group', '同一组错误')
        self.page._thread_stopped()
        self.assertEqual(sum(message == '同一组错误' for message, _level in self.page._logs), 1)

        self.page._clear_results()
        self.page._on_group(dict(record, updated_at=11))
        self.assertEqual(sum(message == '同一组错误' for message, _level in self.page._logs), 2)

    def test_history_refreshes_on_page_entry_and_limits_to_fifty(self):
        self.assertFalse(self.page.task_list.empty_label.isHidden())
        store = self.config.ecommerce_store()
        for index in range(52):
            store.upsert_group(dict(group_id=f'group-{index:02d}', status='succeeded', updated_at=index))
        self.page.show()
        QTest.qWait(20)
        groups = self.page.task_list.groups()
        self.assertEqual(len(groups), 50)
        self.assertEqual(groups[0]['group_id'], 'group-51')
        self.assertNotIn('group-00', [group['group_id'] for group in groups])
        self.assertEqual(len(self.page.task_list.cards), 50)
        self.assertTrue(self.page.task_list.empty_label.isHidden())
        self.factory.assert_not_called()

    def test_empty_state_labels_never_clip_wrapped_text(self):
        from PyQt5.QtGui import QFontMetrics
        from tests.qt_scale_support import flush_layout

        def overflow(label):
            metrics = QFontMetrics(label.font())
            needed = metrics.boundingRect(0, 0, label.width(), 10000,
                                          Qt.TextWordWrap | Qt.AlignCenter,
                                          label.text()).height()
            return max(0, needed - label.height())

        self.page.show()
        overflows = 0
        for width in (1024, 1280, 1920):
            with self.subTest(width=width):
                self.page.resize(width, 900)
                flush_layout(self.app, self.page)
                labels = (self.page.task_list.empty_label,
                          self.page.task_list.empty_caption)
                counts = tuple(overflow(label) for label in labels)
                self.assertEqual(counts, (0, 0),
                                 (width, [label.text() for label in labels], counts))
                overflows += sum(counts)
        self.assertEqual(overflows, 0)

        # 即使栅格把说明压到 218px 宽（复核实测的溢出场景），高度也要按折行撑开。
        label = self.page.task_list.empty_label
        previous_minimum = label.minimumWidth()
        previous_maximum = label.maximumWidth()
        label.setFixedWidth(218)
        self.page.task_list._sync_empty_text_heights()
        flush_layout(self.app, self.page)
        self.assertEqual(overflow(label), 0, (label.width(), label.height(), label.text()))
        label.setMinimumWidth(previous_minimum)
        label.setMaximumWidth(previous_maximum)

    def test_history_view_switches_groups_without_factory_and_allows_regeneration(self):
        first, _ = self.seed_history('first-history', states=('succeeded', 'failed'))
        second, _ = self.seed_history('second-history', 'succeeded', states=('succeeded',))
        self.page._refresh_history()
        self.history_card(first['group_id']).view_button.click()
        self.assertEqual(self.page.current_view_index(), self.page.SINGLE_VIEW)
        self.assertEqual(len(self.page.result_panel.cards), 2)
        self.history_card(second['group_id']).view_button.click()
        self.assertEqual(self.page._group['group_id'], second['group_id'])
        self.assertEqual(len(self.page.result_panel.cards), 1)
        self.assertEqual(len(self.page.item_labels), 1)
        self.assertEqual(self.page.stage_label.text(), '已完成')
        self.factory.assert_not_called()
        self.image.assert_not_called()
        self.analysis.assert_not_called()
        self.run_regenerate_to_idle(self.page.result_panel.ordered_cards()[0].regenerate_button.click)
        self.assertEqual(self.image.call_count, 1)
        self.assertEqual(self.image.call_args.args[3], 'Saved product carousel 1')
        self.analysis.assert_not_called()

    def test_history_resume_after_reopening_store_only_requests_unfinished_or_missing_files(self):
        group, items = self.seed_history(states=('succeeded', 'pending', 'running', 'failed', 'succeeded'))
        Path(items[-1]['file_path']).unlink()
        # A fresh store has no session cache; recovery must use persisted prompts.
        self.config._ecommerce_store = EcommerceImageStore(self.config.ecommerce_store().path)
        self.page._refresh_history()
        self.run_regenerate_to_idle(
            self.history_card(group['group_id']).resume_action.trigger)
        prompts = sorted(call.args[3] for call in self.image.call_args_list)
        self.assertEqual(prompts, [f'Saved product carousel {i}' for i in range(2, 6)])
        self.analysis.assert_not_called()
        self.assertEqual(Path(items[0]['file_path']).read_bytes(), PNG)
        self.assertEqual(self.page.stage_label.text(), '已完成')
        card = self.history_card(group['group_id'])
        self.assertEqual(card.status_badge.text(), '已完成')
        self.assertIn('轮播图 5 张', card.counts_label.text())
        self.assertFalse(card.resume_action.isEnabled())
        self.wait_until(lambda: card.thumb_count == 3)
        self.assertEqual(card.thumb_count, 3)
        self.assertTrue(all(card.record['status'] == 'succeeded'
                            for card in self.page.result_panel.ordered_cards()))
        self.assertNotEqual(self.factory_threads[0], self.app.thread())
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_history_resume_leaves_skipped_items_for_explicit_regeneration(self):
        group, _ = self.seed_history(states=('succeeded', 'failed', 'skipped'))
        self.page._refresh_history()
        self.run_regenerate_to_idle(lambda: self.page._run_resume(group['group_id']))
        self.assertEqual(self.image.call_count, 1)
        self.assertEqual(self.image.call_args.args[3], 'Saved product carousel 2')
        cards = self.page.result_panel.ordered_cards()
        self.assertEqual(cards[-1].record['status'], 'skipped')
        self.run_regenerate_to_idle(cards[-1].regenerate_button.click)
        self.assertEqual(self.image.call_count, 2)
        self.assertEqual(self.page.stage_label.text(), '已完成')
        self.analysis.assert_not_called()

    def test_history_resume_locks_actions_updates_live_rows_and_supports_cancellation(self):
        group, _ = self.seed_history('resume-running', 'generating', states=('running', 'pending', 'failed'))
        self.page._refresh_history()
        self.config.config['ecommerce']['max_concurrency'] = 1
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        callback_threads = []
        original = self.page._on_item

        def observe(record):
            callback_threads.append(QThread.currentThread())
            original(record)

        def blocking_image(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError('未释放断点恢复任务')
            return fake_image(*args, **kwargs)

        self.page._on_item = observe
        self.image.side_effect = blocking_image
        self.page._run_resume(group['group_id'])
        self.wait_until(entered.is_set)
        self.assertEqual(self.page.current_view_index(), self.page.SINGLE_VIEW)
        card = self.history_card(group['group_id'])
        self.assertEqual(card.status_badge.text(), '生成中')
        self.assertFalse(card.view_button.isEnabled())
        self.assertFalse(card.resume_action.isEnabled())
        self.assertFalse(card.delete_button.isEnabled())
        self.assertTrue(all(not c.isEnabled() for c in self.page._form_cards))
        self.assertTrue(self.page.cancel_button.isEnabled())
        self.assertEqual(self.page._worker.operation, 'resume')
        self.page._view_history_group('missing')  # Busy navigation is ignored.
        self.page._delete_history_groups([group['group_id']])
        self.page.cancel_button.click()
        release.set()
        self.wait_until(lambda: not self.page.busy)
        self.assertEqual(self.image.call_count, 1)
        card = self.history_card(group['group_id'])
        self.assertEqual(card.status_badge.text(), '已取消')
        self.assertIn('轮播图 3 张', card.counts_label.text())
        self.assertTrue(card.view_button.isEnabled())
        self.assertTrue(all(t == self.app.thread() for t in callback_threads))
        self.assertNotEqual(self.factory_threads[0], self.app.thread())
        self.analysis.assert_not_called()

    def test_history_preset_resume_cancellation_makes_no_image_requests(self):
        group, _ = self.seed_history(status='failed', states=('failed', 'pending'))
        self.page.cancel_event.set()
        self.run_regenerate_to_idle(lambda: self.page._run_resume(group['group_id']))
        self.assertEqual(self.page.stage_label.text(), '已取消')
        self.assertFalse(self.history_card(group['group_id']).resume_action.isEnabled())
        self.image.assert_not_called()
        self.analysis.assert_not_called()

    def test_history_no_analysis_results_reports_error_without_reanalyzing(self):
        group, _ = self.seed_history(status='analyzing', states=())
        self.run_regenerate_to_idle(lambda: self.page._run_resume(group['group_id']))
        self.assertIn('尚无分析结果', self.page.log_box.toPlainText())
        self.assertTrue(self.page.start_button.isEnabled())
        self.image.assert_not_called()
        self.analysis.assert_not_called()

    def test_history_missing_groups_and_completed_resume_are_rejected_without_worker(self):
        group, _ = self.seed_history(status='succeeded', states=('succeeded',))
        self.page._run_resume(group['group_id'])
        self.page._run_resume('missing')
        self.page._view_history_group('missing')
        self.factory.assert_not_called()
        self.assertEqual(self.notices.call_count, 3)

    def test_history_delete_confirmation_cascades_only_records_and_keeps_disk_files(self):
        group, items = self.seed_history(name='删除测试 ' + TEST_KEY)
        manifest = Path(group['output_dir']) / 'manifest.json'
        manifest.write_text('{}', encoding='utf-8')
        self.page._refresh_history()
        self.page._view_history_group(group['group_id'])
        for accept in (False, True):
            with patch.object(self.page.task_list, 'confirm_delete',
                              return_value=accept) as confirm:
                self.history_card(group['group_id']).delete_button.click()
            QTest.qWait(10)
            confirm.assert_called_once_with(1)
            store = self.config.ecommerce_store()
            if accept:
                self.assertIsNone(store.get_group(group['group_id']))
                self.assertEqual(store.list_items(group['group_id']), [])
                self.assertIsNone(self.page.task_list.card_for(group['group_id']))
                self.assertFalse(self.page.result_panel.cards)
            else:
                self.assertIsNotNone(store.get_group(group['group_id']))
                self.assertEqual(len(store.list_items(group['group_id'])), 3)
            self.assertEqual(Path(items[0]['file_path']).read_bytes(), PNG)
            self.assertTrue(manifest.is_file())
        self.factory.assert_not_called()

    def test_history_delete_confirm_dialog_uses_reference_copy(self):
        from ui.components.studio_dialog import safe_delete_dialog
        ledger = self.page.task_list
        dialog, confirm_button, cancel_button = ledger._build_delete_dialog(1, '茶杯')
        try:
            self.assertEqual(dialog.delete_message_labels[0].text(),
                             tr('确认删除任务「{name}」？').format(name='茶杯'))
            self.assertEqual(dialog.delete_message_labels[1].text(),
                             tr('此操作不可恢复，生成完成的图片不受影响'))
            self.assertEqual(confirm_button.text(), tr('删除'))
            self.assertEqual(cancel_button.text(), tr('取消'))
        finally:
            safe_delete_dialog(dialog)
        dialog, _confirm, _cancel = ledger._build_delete_dialog(3)
        try:
            self.assertEqual(dialog.delete_message_labels[0].text(),
                             tr('确认删除选中的 {count} 个任务？').format(count=3))
        finally:
            safe_delete_dialog(dialog)

    def test_manage_mode_bulk_delete_removes_records_only(self):
        first, first_items = self.seed_history('bulk-1', 'succeeded', updated=1001,
                                               states=('succeeded',))
        second, second_items = self.seed_history('bulk-2', 'succeeded', updated=1000,
                                                 states=('succeeded',))
        self.page._refresh_history()
        ledger = self.page.task_list
        ledger.set_manage_mode(True)
        self.assertTrue(ledger.manage_mode)
        self.assertTrue(ledger.bottom_bar.isVisible() or not ledger.isVisible())
        ledger.cards['bulk-1'].checkbox.setChecked(True)
        ledger.cards['bulk-2'].checkbox.setChecked(True)
        self.assertEqual(set(ledger.selected_ids()), {'bulk-1', 'bulk-2'})
        self.assertEqual(ledger.delete_selected_button.text(),
                         tr('删除 {count} 个').format(count=2))
        with patch.object(ledger, 'confirm_delete', return_value=True) as confirm:
            ledger.delete_selected_button.click()
        QTest.qWait(10)
        confirm.assert_called_once_with(2)
        store = self.config.ecommerce_store()
        self.assertIsNone(store.get_group('bulk-1'))
        self.assertIsNone(store.get_group('bulk-2'))
        self.assertTrue(Path(first_items[0]['file_path']).read_bytes() == PNG)
        self.assertIsNone(ledger.card_for('bulk-1'))
        self.assertEqual(ledger.selected_ids(), [])
        ledger.set_manage_mode(False)
        self.assertFalse(ledger.bottom_bar.isVisible())

    def _batch_ready_rows(self, count=2):
        page = self.page
        page._show_batch_view()
        batch = page.batch_page
        batch.select_platform(['douyin'])
        batch.carousel_check.setChecked(True)
        batch.detail_check.setChecked(True)
        batch.carousel_spin.setValue(1)
        batch.detail_spin.setValue(1)
        while len(batch.rows) < count:
            batch.add_row()
        for index, row in enumerate(batch.rows[:count]):
            path = str(self.root / f'batch-{index}.png')
            Path(path).write_bytes(PNG)
            row.set_name(f'批量商品{index}')
            row.set_info(f'批量信息{index}')
            row.set_images([path])
        return batch

    def test_batch_submit_runs_rows_sequentially_with_independent_groups(self):
        page = self.page
        batch = self._batch_ready_rows(2)
        submissions = batch.build_submissions()
        self.assertEqual(len(submissions), 2)
        self.assertEqual([item['product_name'] for item in submissions],
                         ['批量商品0', '批量商品1'])
        idle = QSignalSpy(page.idle)
        batch.submit_button.click()
        self.assertIsNotNone(page._worker)
        self.assertEqual(page._worker.operation, 'batch')
        self.wait_until(lambda: len(idle) == 1)
        self.assertEqual(self.analysis.call_count, 2)
        store = self.config.ecommerce_store()
        saved = store.list_groups(limit=10)
        self.assertEqual(len(saved), 2)
        self.assertEqual({group['product_name'] for group in saved},
                         {'批量商品0', '批量商品1'})
        self.assertEqual(len({group['group_id'] for group in saved}), 2)
        self.assertTrue(all(group['status'] == 'succeeded' for group in saved))
        self.assertEqual(len(page.task_list.groups()), 2)
        # 批量运行完成后仍停留在批量页，用户可以直接看到每行状态和操作。
        self.assertEqual(page.current_view_index(), page.BATCH_VIEW)
        self.assertFalse(batch._running)
        self.assertTrue(batch.add_one_button.isEnabled())
        self.assertEqual(batch.run_status_label.text(), '完成 2/2')
        self.assertEqual(self.image.call_count, 4)
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_batch_stop_button_requests_page_cancellation(self):
        page = self.page
        page._show_batch_view()
        page._worker = Mock()
        page.batch_page.set_running(True, total=1)
        page.batch_page.stop_button.click()
        self.assertTrue(page.cancel_event.is_set())
        page.batch_page.set_running(False)
        page._worker = None

    def test_batch_submit_without_ready_rows_is_rejected(self):
        page = self.page
        page._show_batch_view()
        batch = page.batch_page
        self.assertEqual(batch.ready_count(), 0)
        self.assertFalse(batch.submit_button.isEnabled())
        page._start_batch([])
        self.assertIsNone(page._worker)
        self.notices.assert_called()
        self.assertIn('没有可提交', self.notices.call_args.args[1])

    def test_batch_worker_row_indices_failures_continue_and_redact(self):
        manager = Mock(api_key=TEST_KEY)

        def start(**arguments):
            self.assertNotIn('row_index', arguments)
            name = arguments['product_name']
            manager.on_group(dict(group_id=name, status='analyzing'))
            if name == 'first':
                raise ValueError('本地测试失败 ' + TEST_KEY)
            manager.on_group(dict(group_id=name, status='succeeded',
                                  totals=dict(total=1, succeeded=1)))
            return name

        manager.start_group.side_effect = start
        token = threading.Event()
        worker = EcommerceWorker(lambda: manager, dict(groups=[
            dict(row_index=2, product_name='first'),
            dict(row_index=5, product_name='second'),
        ]), token, operation='batch')
        changed = QSignalSpy(worker.batch_row_changed)
        failed = QSignalSpy(worker.batch_row_failed)
        finished = QSignalSpy(worker.finished)
        worker.start()
        self.wait_until(lambda: len(finished) == 1 and not worker.isRunning())
        self.assertEqual([record[0] for record in changed], [2, 5, 5])
        self.assertEqual([record[1]['group_id'] for record in changed], ['first', 'second', 'second'])
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0][0], 2)
        self.assertNotIn(TEST_KEY, failed[0][1])
        self.assertEqual(manager.start_group.call_count, 2)
        self.assertEqual(finished[0][0], 'second')
        worker.deleteLater()

    def test_batch_failure_is_reported_as_partial_completion(self):
        page = self.page
        with patch.object(page, '_worker', Mock(operation='batch')), \
                patch.object(page, '_append_log') as append, \
                patch.object(page, '_notice') as notice, \
                patch.object(page, 'show_task_list'), \
                patch.object(page, '_flush_history_refresh'), \
                patch.object(page, '_sync_right_states'), \
                patch.object(page, '_refresh_results'):
            page._on_result('', '第 2 行失败')
        message = '批量制作结束，失败行已标记：第 2 行失败'
        append.assert_called_once_with(message, 'warning')
        notice.assert_called_once_with(message, warning=True)

    def test_batch_live_progress_partial_preview_and_final_row_groups(self):
        page, batch = self.page, self._batch_ready_rows(2)
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls = []

        def slow_image(*args, **kwargs):
            calls.append(True)
            if len(calls) == 2:
                entered.set()
                if not release.wait(5):
                    raise AssertionError('测试未释放批量图片任务')
            return fake_image(*args, **kwargs)

        self.config.config['ecommerce']['max_concurrency'] = 1
        self.image.side_effect = slow_image
        batch.submit_button.click()
        self.wait_until(entered.is_set)
        first = batch.rows[0]
        self.wait_until(lambda: first.progress_label.text() == '出图中 1/2')
        self.assertTrue(batch.isEnabled())
        self.assertTrue(first.platform_preview_button.isEnabled())
        self.assertFalse(first.detail_button.isEnabled())
        self.assertFalse(first.regenerate_button.isEnabled())
        self.assertFalse(batch.submit_button.isEnabled())
        release.set()
        self.wait_until(lambda: not page.busy)
        self.assertNotEqual(batch.rows[0].group_id, batch.rows[1].group_id)
        for row in batch.rows:
            self.assertEqual(row.progress_label.text(), '完成 2/2')
            self.assertTrue(row.detail_button.isEnabled())
            self.assertTrue(row.regenerate_button.isEnabled())
        self.assertEqual(page._batch_row_snapshot, {})
        self.assertIsNone(batch._run_rows)

    def test_batch_row_fallback_items_and_stable_host_mapping(self):
        page, batch = self.page, self._batch_ready_rows(2)
        group, items = self.seed_history('row-fallback', 'generating',
                                         states=('succeeded', 'running', 'pending'))
        group.pop('totals', None)
        original_second = batch.rows[1]
        page._batch_row_snapshot = batch.begin_run({1, 2})
        batch.delete_row(batch.rows[0])
        page._on_batch_row_changed(2, group)
        self.assertEqual(original_second.group_id, 'row-fallback')
        self.assertEqual(original_second.progress_label.text(), '出图中 1/3')
        page._on_batch_row_failed(1, '已删除行')
        self.assertEqual(original_second.progress_label.text(), '出图中 1/3')
        page._on_batch_row_failed(2, '测试失败')
        self.assertEqual(original_second.progress_label.text(), '失败')
        self.assertEqual(original_second.progress_label.toolTip(), '测试失败')
        page._batch_row_snapshot = {}
        batch.end_run()

    def test_batch_and_single_platform_preview_use_identical_dialog_payload(self):
        page, batch = self.page, self.page.batch_page
        group, items = self.seed_history('same-preview', 'partial',
                                         states=('succeeded', 'failed'))
        batch.update_row_group(1, group)
        fake = Mock()
        fake.exec_.return_value = 0
        with patch('ui.pages.ecommerce_page.PlatformPreviewDialog', return_value=fake) as dialog:
            batch.rows[0].platform_preview_button.click()
            page._show_platform_preview('same-preview')
        self.assertEqual(dialog.call_count, 2)
        first, second = (call.args[1] for call in dialog.call_args_list)
        self.assertEqual(first, second)
        self.assertEqual(first['group_id'], 'same-preview')
        self.assertEqual(len(first['manifest']['items']), len(items))
        self.assertEqual(first['manifest']['items'][0]['file'], items[0]['file_path'])

    def test_batch_open_detail_loads_correct_group_and_restores_single_view(self):
        page, batch = self.page, self.page.batch_page
        group, items = self.seed_history('batch-detail', 'succeeded',
                                         states=('succeeded', 'succeeded'), name='批量详情商品')
        batch.update_row_group(1, group)
        page._show_batch_view()
        batch.rows[0].detail_button.click()
        self.assertEqual(page.current_view_index(), page.SINGLE_VIEW)
        self.assertEqual(page._group['group_id'], 'batch-detail')
        self.assertEqual(page.product_name.text(), '批量详情商品')
        self.assertEqual(page.product_info.toPlainText(), '保存的资料')
        self.assertEqual(len(page._items), 2)

    def test_batch_regenerate_confirmation_completed_all_items_and_resume(self):
        page, batch = self.page, self.page.batch_page
        group, items = self.seed_history('batch-recreate', 'succeeded',
                                         states=('succeeded', 'succeeded'))
        batch.update_row_group(1, group)
        with patch.object(page, '_confirm_batch_regenerate', return_value=False), \
                patch.object(page, '_launch_worker') as launch:
            batch.rows[0].regenerate_button.click()
            launch.assert_not_called()
        with patch.object(page, '_confirm_batch_regenerate', return_value=True), \
                patch.object(page, '_launch_worker') as launch:
            batch.rows[0].regenerate_button.click()
            launch.assert_called_once_with(dict(group_id='batch-recreate',
                item_keys=[item['item_id'] for item in items]), operation='regenerate')
        self.seed_history('batch-resume', 'partial')
        with patch.object(page, '_confirm_batch_regenerate', return_value=True), \
                patch.object(page, '_run_resume') as resume:
            page._regenerate_batch_group('batch-resume')
            resume.assert_called_once_with('batch-resume')
        with patch.object(page, '_confirm_batch_regenerate') as confirm, \
                patch.object(page, '_launch_worker') as launch:
            page._regenerate_batch_group('nonexistent')
            confirm.assert_not_called()
            launch.assert_not_called()

    def test_batch_detail_and_recreate_busy_guard(self):
        page = self.page
        with patch.object(page, '_view_history_group') as detail, \
                patch.object(page, '_confirm_batch_regenerate') as confirm:
            page._worker = Mock()
            try:
                page._open_batch_detail('busy-group')
                page._regenerate_batch_group('busy-group')
            finally:
                page._worker = None
            detail.assert_not_called()
            confirm.assert_not_called()

    def test_batch_cancel_skips_all_remaining_rows(self):
        page = self.page
        batch = self._batch_ready_rows(2)
        idle = QSignalSpy(page.idle)
        page.cancel_event.set()
        batch.submit_button.click()
        self.wait_until(lambda: len(idle) == 1)
        self.analysis.assert_not_called()
        self.image.assert_not_called()
        self.assertEqual(page.task_list.groups(), [])

    def test_batch_page_header_buttons_switch_views(self):
        page = self.page
        page._show_batch_view()
        page.batch_page.history_button.click()
        self.assertEqual(page.current_view_index(), page.TASK_VIEW)
        page._show_batch_view()
        page.batch_page.single_button.click()
        self.assertEqual(page.current_view_index(), page.SINGLE_VIEW)

    def test_language_switch_localizes_ecommerce_page_and_children(self):
        from core.i18n import set_language
        self.page.show()
        self.page.show_single_creation()
        self.page._refresh_references()
        set_language('English')
        try:
            self.page.retranslate_ui()
            self.app.processEvents()
            self.assertEqual(self.page.stage_label.text(), tr('等待开始'))
            self.assertIn('Start', self.page.start_button.text())
            self.assertEqual(self.page.product_grid.add_tile().text_label.text(),
                             tr('点击上传产品图'))
            self.assertEqual(self.page.task_list.title_label.text(), tr('电商图制作'))
            self.assertIn('Maker', self.page.task_list.title_label.text())
            self.page._show_batch_view()
            self.assertIn('Batch', self.page.batch_page.title_label.text())
            self.page.show_single_creation()
            self.assertEqual(self.page.result_panel.title_label.text(), tr('结果'))
            self.assertEqual(self.page.thinking_switch.toolTip(), tr(
                '开启后按模型族自动下发思考参数：DeepSeek 线路的 deepseek-chat/flash 自动切换 '
                'deepseek-v4-pro 并下发 reasoning_effort=high；Gemini 下发 thinkingConfig；'
                '其他推理模型（R1 / QwQ / o1 / o3 / o4 / Thinking 等）下发 enable_thinking；'
                'Claude 走 thinking budget；非推理模型不会盲发参数'))
        finally:
            set_language('zh-CN')
            self.page.retranslate_ui()
            self.app.processEvents()
        self.assertEqual(self.page.stage_label.text(), '等待开始')
        self.assertEqual(self.page.result_panel.title_label.text(), '结果')
        self.assertNotIn('Maker', self.page.task_list.title_label.text())

    def test_language_switch_localizes_ecommerce_page_and_children(self):
        from core.i18n import set_language
        self.page.show()
        self.page.show_single_creation()
        self.page._refresh_references()
        set_language('English')
        try:
            self.page.retranslate_ui()
            self.app.processEvents()
            self.assertEqual(self.page.stage_label.text(), tr('等待开始'))
            self.assertIn('Start', self.page.start_button.text())
            self.assertEqual(self.page.product_grid.add_tile().text_label.text(),
                             tr('点击上传产品图'))
            self.assertEqual(self.page.task_list.title_label.text(), tr('电商图制作'))
            self.assertIn('Ecommerce', self.page.task_list.title_label.text())
            self.page._show_batch_view()
            self.assertIn('Batch', self.page.batch_page.title_label.text())
            self.page.show_single_creation()
            self.assertEqual(self.page.result_panel.title_label.text(), tr('结果'))
            self.assertEqual(self.page.thinking_switch.toolTip(), tr(
                '开启后按模型族自动下发思考参数：DeepSeek 线路的 deepseek-chat/flash 自动切换 '
                'deepseek-v4-pro 并下发 reasoning_effort=high；Gemini 下发 thinkingConfig；'
                '其他推理模型（R1 / QwQ / o1 / o3 / o4 / Thinking 等）下发 enable_thinking；'
                'Claude 走 thinking budget；非推理模型不会盲发参数'))
        finally:
            set_language('zh-CN')
            self.page.retranslate_ui()
            self.app.processEvents()
        self.assertEqual(self.page.stage_label.text(), '等待开始')
        self.assertEqual(self.page.result_panel.title_label.text(), '结果')
        self.assertNotIn('Tasks', self.page.task_list.title_label.text())

    def test_platform_preview_opens_with_group_manifest(self):
        group, items = self.seed_history('preview-group', 'succeeded',
                                         states=('succeeded', 'succeeded'))
        self.page._refresh_history()
        fake = Mock()
        fake.exec_.return_value = 0
        with patch('ui.pages.ecommerce_page.PlatformPreviewDialog',
                   return_value=fake) as dialog_class:
            self.history_card('preview-group').preview_button.click()
        dialog_class.assert_called_once()
        payload = dialog_class.call_args.args[1]
        self.assertEqual(payload['group_id'], 'preview-group')
        self.assertTrue(payload['manifest']['items'])
        self.assertTrue(all(item.get('file') for item in payload['manifest']['items']))
        fake.exec_.assert_called_once()
        self.assertNotIn(TEST_KEY, str(payload))

    def test_completion_platform_preview_button_constructs_current_group_dialog(self):
        from tests.qt_scale_support import flush_layout
        from ui.components.platform_preview_dialog import PlatformPreviewDialog

        group, items = self.seed_history('completion-preview-current', 'succeeded',
                                         states=('succeeded', 'succeeded'))
        self.page._view_history_group(group['group_id'])
        self.page.resize(1440, 900)
        self.page.show()
        flush_layout(self.app, self.page)
        self.assertTrue(self.page.completion_preview_button.isVisible())
        dialogs = []

        def construct(parent, payload):
            dialog = PlatformPreviewDialog(parent, payload)
            dialogs.append(dialog)
            return dialog

        with patch('ui.pages.ecommerce_page.PlatformPreviewDialog',
                   side_effect=construct) as constructor, \
                patch.object(PlatformPreviewDialog, 'exec_', return_value=0) as execute:
            self.page.completion_preview_button.click()
        constructor.assert_called_once()
        self.assertIs(constructor.call_args.args[0], self.page)
        payload = constructor.call_args.args[1]
        self.assertEqual(payload['group_id'], self.page._group['group_id'])
        self.assertEqual(payload['group_id'], 'completion-preview-current')
        self.assertEqual(dialogs[0].group['group_id'], payload['group_id'])
        self.assertEqual(dialogs[0].selected_count('carousel'), len(items))
        self.assertTrue(all(item.get('file') for item in payload['manifest']['items']))
        execute.assert_called_once_with()
        self.assertNotIn(TEST_KEY, str(payload))

    def test_task_list_platform_preview_button_constructs_clicked_group_dialog(self):
        from tests.qt_scale_support import flush_layout
        from ui.components.platform_preview_dialog import PlatformPreviewDialog

        current, _ = self.seed_history('different-current-group', 'succeeded',
                                       states=('succeeded',), updated=1000)
        target, items = self.seed_history('clicked-preview-group', 'succeeded',
                                          states=('succeeded', 'succeeded'), updated=2000)
        self.page._view_history_group(current['group_id'])
        self.page.show_task_list()
        self.page.resize(1440, 900)
        self.page.show()
        flush_layout(self.app, self.page)
        dialogs = []

        def construct(parent, payload):
            dialog = PlatformPreviewDialog(parent, payload)
            dialogs.append(dialog)
            return dialog

        with patch('ui.pages.ecommerce_page.PlatformPreviewDialog',
                   side_effect=construct) as constructor, \
                patch.object(PlatformPreviewDialog, 'exec_', return_value=0) as execute:
            self.history_card(target['group_id']).preview_button.click()
        constructor.assert_called_once()
        self.assertIs(constructor.call_args.args[0], self.page)
        payload = constructor.call_args.args[1]
        self.assertEqual(payload['group_id'], target['group_id'])
        self.assertNotEqual(payload['group_id'], self.page._group['group_id'])
        self.assertEqual(dialogs[0].group['group_id'], target['group_id'])
        self.assertEqual(dialogs[0].selected_count('carousel'), len(items))
        execute.assert_called_once_with()
        self.assertNotIn(TEST_KEY, str(payload))

    def test_history_folder_opens_existing_directory_and_reports_missing_directory(self):
        group, _ = self.seed_history()
        self.page._refresh_history()
        with patch('ui.pages.ecommerce_page.open_local') as opener:
            self.history_card(group['group_id']).open_action.trigger()
            opener.assert_called_once_with(group['output_dir'], self.page._append_log,
                                           folder=True)
            self.config.ecommerce_store().upsert_group(
                dict(group, output_dir=str(self.root / 'absent')))
            opener.reset_mock()
            self.page._open_history_folder(group['group_id'])
            opener.assert_not_called()
        self.assertIn('输出文件夹不存在', self.notices.call_args.args[1])

    def test_history_database_corruption_preserves_current_session_results(self):
        corrupt = self.root / 'corrupt.sqlite3'
        corrupt.write_bytes(b'invalid sqlite database')
        self.config._ecommerce_store = EcommerceImageStore(corrupt)
        self.page._refresh_history()
        self.assertFalse(self.config.ecommerce_store().persistence_available)
        self.assertEqual(self.page.task_list.notice_label.text(),
                         '数据库不可用，仅展示本次会话结果')
        self.fill_valid()
        group_id, _ = self.run_to_idle()
        self.assertEqual(self.page.stage_label.text(), '已完成')
        card = self.history_card(group_id)
        card.view_button.click()
        self.assertEqual(len(self.page.result_panel.cards), 3)
        self.assertEqual(self.factory.call_count, 1)
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_new_group_completion_refreshes_history_and_moves_it_to_top(self):
        self.seed_history('older-group', 'succeeded', states=('succeeded',))
        self.fill_valid()
        group_id, _ = self.run_to_idle()
        self.assertEqual(self.page.task_list.groups()[0]['group_id'], group_id)
        self.assertEqual(self.history_card(group_id).status_badge.text(), '已完成')
        self.assertEqual(len(self.page.task_list.groups()), 2)

    def test_form_uses_all_platforms_and_catalog_options_and_config_defaults(self):
        page = self.page
        self.assertEqual(page.objectName(), 'ecommercePage')
        self.assertEqual(len(page.platform_selector.chips), 25)
        self.assertEqual(set(page.platform_selector.group_labels), {'recent', 'domestic', 'overseas'})
        for group, records in (('国内', domestic()), ('海外', overseas())):
            for record in records:
                checkbox = page.platform_selector.chips[record['id']]
                self.assertEqual(checkbox.text(), record['name'])
                self.assertTrue(page.platform_selector.popup.isAncestorOf(checkbox))
        self.assertEqual([page.language.itemData(i) for i in range(page.language.count())], list(LANGUAGE_TEXT))
        self.assertEqual([page.language.itemText(i) for i in range(page.language.count())], list(LANGUAGE_TEXT.values()))
        for combo in (page.carousel_ratio, page.detail_ratio):
            self.assertEqual([combo.itemText(i) for i in range(combo.count())], RATIOS)
        self.assertEqual([page.tier.itemText(i) for i in range(page.tier.count())], list(TIER_SHORT_EDGE))
        defaults = self.config.config['ecommerce']
        self.assertEqual(page.language.currentData(), defaults['language'])
        self.assertEqual(page.carousel_count.value(), defaults['default_carousel_count'])
        self.assertEqual(page.detail_count.value(), defaults['default_detail_count'])
        self.assertEqual(page.carousel_ratio.currentText(), defaults['default_carousel_ratio'])
        self.assertEqual(page.detail_ratio.currentText(), defaults['default_detail_ratio'])
        self.assertEqual(page.tier.currentText(), defaults['default_tier'])
        self.assertEqual((page.carousel_count.minimum(), page.carousel_count.maximum()), (1, 6))
        self.assertEqual((page.detail_count.minimum(), page.detail_count.maximum()), (1, 15))

    def test_sixth_platform_cannot_be_checked(self):
        keys = list(self.page.platform_selector.chips)
        for key in keys[:MAX_PLATFORMS + 1]:
            self.page.platform_selector.chips[key].setChecked(True)
        self.assertEqual(len(self.page.selected_platforms()), MAX_PLATFORMS)
        self.assertFalse(self.page.platform_selector.chips[keys[MAX_PLATFORMS]].isChecked())
        self.warnings.assert_called_once()

    def test_background_conflict_is_red_and_blocks_start(self):
        self.fill_valid()
        self.page.platform_selector.chips['amazon'].setChecked(True)
        self.page.platform_selector.chips['xiaohongshu'].setChecked(True)
        label = self.page.background_conflict
        self.assertIn('白底', label.text())
        self.assertIn(materials.palette()['error'], label.styleSheet())
        self.assertFalse(label.isHidden())
        self.assertFalse(self.page.start_button.isEnabled())
        self.assert_blocked()

    def test_ratio_warning_allows_explicit_ratio(self):
        self.fill_valid()
        records = domestic() + overseas()
        base = next(p for p in records if p['id'] == 'douyin')
        other = next(p for p in records if p['bgRule'] != 'white' and
                     p['defaultCarouselRatio'] != base['defaultCarouselRatio'])
        self.page.platform_selector.chips[other['id']].setChecked(True)
        # 勾选第二个平台后仍以最先选中的平台为准自动套用比例。
        applied = get_platform('douyin')
        self.page.carousel_ratio.setCurrentText(other['defaultCarouselRatio'])
        self.assertTrue(self.page.ratio_conflict.text())
        self.assertIn(materials.palette()['warning'], self.page.ratio_conflict.styleSheet())
        self.assertTrue(self.page.start_button.isEnabled())
        self.assertEqual(self.page._arguments()['carousel_ratio'], self.page.carousel_ratio.currentText())
        del applied

    def test_platform_check_applies_first_selected_platform_defaults(self):
        page = self.page
        record = get_platform('taobao')
        page.platform_selector.chips['taobao'].setChecked(True)
        self.assertEqual(page.carousel_count.value(), record['defaultCarouselCount'])
        self.assertEqual(page.detail_count.value(), record['defaultDetailCount'])
        self.assertEqual(page.carousel_ratio.currentText(), record['defaultCarouselRatio'])
        self.assertEqual(page.detail_ratio.currentText(), record['defaultDetailRatio'])
        others = [item for item in domestic() + overseas()
                  if item['id'] != 'taobao'
                  and (item['defaultCarouselRatio'] != record['defaultCarouselRatio']
                       or item['defaultCarouselCount'] != record['defaultCarouselCount'])]
        second = others[0]
        page.platform_selector.chips[second['id']].setChecked(True)
        self.assertEqual(page.carousel_count.value(), record['defaultCarouselCount'])
        self.assertEqual(page.carousel_ratio.currentText(), record['defaultCarouselRatio'])
        page.platform_selector.chips['taobao'].setChecked(False)
        self.assertEqual(page.carousel_count.value(), second['defaultCarouselCount'])
        self.assertEqual(page.carousel_ratio.currentText(), second['defaultCarouselRatio'])
        page.platform_selector.chips[second['id']].setChecked(False)
        self.assertEqual(page._platform_selection_order, [])

    def test_no_platform_blocks_before_worker_creation(self):
        self.assert_blocked()

    def test_validation_also_rejects_injected_excess_platform_selection(self):
        self.fill_valid()
        self.page.platform_selector._selected = list(self.page.platform_selector.records)[:MAX_PLATFORMS + 1]
        self.assert_blocked()

    def test_empty_product_name_blocks_before_worker_creation(self):
        self.fill_valid()
        self.page.product_name.setText('  ')
        self.assert_blocked()

    def test_empty_product_information_blocks_before_worker_creation(self):
        self.fill_valid()
        self.page.product_info.setPlainText('  \n ')
        self.assert_blocked()

    def test_empty_api_key_blocks_and_missing_custom_url_uses_builtin(self):
        self.fill_valid()
        self.config.config['api']['base_url'] = ' '
        for api_key in ('', ' '):
            with self.subTest(api_key=repr(api_key)):
                self.config.config['api']['api_key'] = api_key
                self.assert_blocked()
                self.assertIn('文本模型', self.notices.call_args.args[1])
        self.config.config['api']['api_key'] = TEST_KEY
        self.assertEqual(self.page._arguments()['product_name'], '陶瓷茶杯')
        manager = EcommerceImageManager.build_from_config(self.config)
        self.assertEqual(manager.analysis_base_url, BUILTIN_RELAY['base_url'])
        self.assertEqual(manager.image_base_url, BUILTIN_RELAY['base_url'])
        self.assertEqual(manager.analysis_api_key, TEST_KEY)
        self.assertEqual(manager.image_api_key, TEST_KEY)
        self.assertIsNone(self.page._worker)
        self.factory.assert_not_called()
        self.analysis.assert_not_called()
        self.image.assert_not_called()

    def test_output_count_ranges_match_reference_and_clamp(self):
        page = self.page
        page.carousel_count.setValue(0)
        page.detail_count.setValue(0)
        self.assertEqual((page.carousel_count.value(), page.detail_count.value()), (1, 1))
        page.carousel_count.setValue(99)
        page.detail_count.setValue(99)
        self.assertEqual((page.carousel_count.value(), page.detail_count.value()), (6, 15))
        self.fill_valid()
        arguments = page._arguments()
        self.assertEqual((arguments['carousel_count'], arguments['detail_count']), (2, 1))

    def test_too_many_reference_images_block_before_worker_creation(self):
        self.fill_valid()
        self.page.product_image_paths = [str(self.root / f'{i}.png') for i in range(7)]
        self.assert_blocked()
        self.page.product_image_paths = []
        self.page.style_image_paths = [str(self.root / f'style{i}.png') for i in range(4)]
        self.assert_blocked()

    def test_success_pipeline_updates_main_thread_progress_files_and_summary(self):
        self.fill_valid()
        callback_threads = []
        original = self.page._on_item

        def observe(record):
            callback_threads.append(QThread.currentThread())
            original(record)

        self.page._on_item = observe
        group_id, error = self.run_to_idle()
        self.assertTrue(group_id)
        self.assertEqual(error, '')
        self.assertEqual(self.page.stage_label.text(), '已完成')
        self.assertEqual(self.page.summary_label.text(), '成功 3 / 失败 0 / 取消 0')
        self.assertEqual(len(self.page.item_labels), 3)
        for label in self.page.item_labels.values():
            self.assertIn('成功', label.text())
            self.assertIn('1024x1024', label.text())
            self.assertIn('离线示例', label.text())
        self.assertTrue(self.page.open_output_button.isEnabled())
        self.assertTrue(self.page.start_button.isEnabled())
        self.assertFalse(self.page.cancel_button.isEnabled())
        self.assertTrue(all(c.isEnabled() for c in self.page._form_cards))
        self.assertTrue(all(t == self.app.thread() for t in callback_threads))
        self.assertNotEqual(self.factory_threads[0], self.app.thread())
        output = Path(self.page._group['output_dir'])
        for name in ('轮1.png', '轮2.png', '详1.png'):
            self.assertEqual((output / name).read_bytes(), PNG)
        manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest, self.config.ecommerce_store().get_group(group_id)['manifest'])
        with patch('ui.pages.ecommerce_page.open_local') as opener:
            self.page.open_output_button.click()
        self.assertEqual(opener.call_args.args[0], str(output))
        self.assertTrue(opener.call_args.kwargs['folder'])
        self.assertNotIn(TEST_KEY, self.ui_text())
        self.assertNotIn(self.last_worker, _LIVE_WORKERS)

    def test_style_upload_title_does_not_repeat_optional_badge(self):
        card = self.page.style_upload_card
        titles = [label.text() for label in card.findChildren(QLabel)
                  if '风格参考图' in label.text()]
        self.assertEqual(titles, [tr('风格参考图（可选，最多3张）')])
        self.assertEqual([label.text() for label in card.findChildren(QLabel)
                          if label.text() == tr('可选')], [])

    def test_upload_grid_preserves_order_remove_clear_and_replace(self):
        paths = [str(self.root / name) for name in ('产品一.png', '产品二.jpg')]
        self.page._refresh_references()
        self.assertEqual(self.page.product_grid.count(), 0)
        self.assertIsNotNone(self.page.product_grid.add_tile())
        self.assertEqual(self.page.style_grid.count(), 0)
        self.assertIsNotNone(self.page.style_grid.add_tile())
        with patch('ui.pages.ecommerce_page.QFileDialog.getOpenFileNames', return_value=(paths, '')):
            self.page.product_grid.add_tile().clicked.emit()
        self.assertEqual(self.page.product_image_paths, paths)
        self.assertEqual(self.page.product_grid.count(), 2)
        self.assertEqual(self.page.product_grid.tile_at(0).path, paths[0])
        self.assertEqual(self.page.product_grid.tile_at(1).path, paths[1])
        self.assertEqual(self.page.product_grid.add_tile().text_label.text(), '继续添加 2/6')
        self.page.product_grid.tile_at(0).remove_button.clicked.emit()
        self.assertEqual(self.page.product_image_paths, paths[1:])
        self.assertEqual(self.page.product_grid.count(), 1)
        self.assertEqual(self.page.product_grid.tile_at(0).path, paths[1])
        self.page._clear_products()
        self.assertEqual(self.page.product_image_paths, [])
        self.assertEqual(self.page.product_grid.count(), 0)

        styles = [str(self.root / f'style-{i}.png') for i in range(4)]
        with patch('ui.pages.ecommerce_page.QFileDialog.getOpenFileNames', return_value=(styles[:2], '')):
            self.page.style_grid.add_tile().clicked.emit()
        self.assertEqual(self.page.style_image_paths, styles[:2])
        self.assertEqual(self.page.style_grid.count(), 2)
        self.assertIsNotNone(self.page.style_grid.add_tile())
        with patch('ui.pages.ecommerce_page.QFileDialog.getOpenFileNames', return_value=(styles[2:3], '')):
            self.page._choose_style()
        self.assertEqual(self.page.style_image_paths, styles[:3])
        self.assertIsNone(self.page.style_grid.add_tile())
        with patch('ui.pages.ecommerce_page.QFileDialog.getOpenFileNames', return_value=(styles[3:], '')):
            self.page._choose_style()
        self.assertEqual(self.page.style_image_paths, styles[:3])
        self.notices.assert_called_once()
        self.assertIn('风格图最多3张', self.notices.call_args.args[1])
        self.page.style_grid.tile_at(1).remove_button.clicked.emit()
        self.assertEqual(self.page.style_image_paths, [styles[0], styles[2]])
        self.page._clear_style()
        self.assertEqual(self.page.style_image_paths, [])
        self.assertEqual(self.page.style_grid.count(), 0)
        self.assertIsNotNone(self.page.style_grid.add_tile())

    def test_thumbnail_close_button_removes_its_product_and_missing_style_is_safe(self):
        paths = [str(self.root / name) for name in ('first.png', 'missing.png', 'third.png')]
        self.page.product_image_paths = paths.copy()
        self.page._refresh_references()
        self.page.product_grid.tile_at(1).remove_button.clicked.emit()
        self.assertEqual(self.page.product_image_paths, [paths[0], paths[2]])
        self.assertEqual([self.page.product_grid.tile_at(i).path
                          for i in range(self.page.product_grid.count())], [paths[0], paths[2]])
        self.page.style_image_paths = [str(self.root / 'absent-style.png')]
        self.page._refresh_references()
        style_tile = self.page.style_grid.tile_at(0)
        self.assertEqual(style_tile.path, str(self.root / 'absent-style.png'))
        self.assertTrue(style_tile._pixmap.isNull())

    def test_arguments_preserve_product_order_and_submit_style_last(self):
        self.fill_valid()
        products = [str(self.root / name) for name in ('second.png', 'first.png')]
        style = str(self.root / 'style.png')
        self.page.product_image_paths = products.copy()
        self.page.style_image_paths = [style]
        self.page._refresh_references()
        arguments = self.page._arguments()
        self.assertEqual(arguments['product_image_paths'], [str(Path(path).resolve()) for path in products])
        self.assertEqual(arguments['style_image_paths'], [str(Path(style).resolve())])

    def test_three_style_uploads_reject_fourth_preview_and_restore_history(self):
        self.fill_valid()
        products = [str(self.root / f'product{i}.png') for i in range(4)]
        styles = [str(self.root / f'style{i}.png') for i in range(3)]
        self.page.product_image_paths = products
        self.page.style_image_paths = styles.copy()
        self.page._refresh_references()
        with patch('ui.pages.ecommerce_page.QFileDialog.getOpenFileNames',
                   return_value=([str(self.root / 'fourth.png')], '')):
            self.page._choose_style()
        self.assertEqual(self.page.style_image_paths, styles)
        self.notices.assert_called_once()
        with patch('ui.pages.ecommerce_page.ImageLightbox.show_images') as show:
            self.page.style_grid.tile_at(2).clicked.emit(2)
        self.assertEqual(show.call_args.args[1:], (styles, 2))
        self.assertEqual(self.page.style_grid.max_count, 3)
        self.assertIsNone(self.page.style_grid.add_tile())
        self.assertEqual(self.page.product_grid.columns, 4)
        for grid in (self.page.product_grid, self.page.style_grid):
            grid.resize(460, 300)
        self.app.processEvents()
        self.assertEqual(self.page.product_grid.tile_at(0).size(), self.page.style_grid.tile_at(0).size())
        self.run_to_idle()
        group_id = self.page._group['group_id']
        self.page.style_image_paths = []
        self.page._view_history_group(group_id)
        self.assertEqual(self.page.style_image_paths, styles)
        self.assertEqual(self.page.product_image_paths, products)

    def test_legacy_history_reference_suffix_restores_single_style(self):
        from core.ecommerce.prompt_builder import append_reference_order
        group, _ = self.seed_history()
        group['config']['reference_paths'] = ['product.png', 'legacy-style.png']
        group['manifest'] = {'items': [{'prompt': append_reference_order('old prompt', 1, True)}]}
        self.config.ecommerce_store().upsert_group(group)
        self.page._view_history_group(group['group_id'])
        self.assertEqual(self.page.style_image_paths, ['legacy-style.png'])
        self.assertEqual(self.page.product_image_paths, ['product.png'])

    def test_product_picker_rejects_seventh_image_without_changing_order(self):
        paths = [str(self.root / f'{i}.png') for i in range(6)]
        self.page.product_image_paths = paths.copy()
        self.page._refresh_references()
        self.assertIsNone(self.page.product_grid.add_tile())
        with patch('ui.pages.ecommerce_page.QFileDialog.getOpenFileNames',
                   return_value=([str(self.root / 'extra.png')], '')):
            self.page._choose_products()
        self.assertEqual(self.page.product_image_paths, paths)
        self.notices.assert_called_once()

    def test_style_references_flow_through_factory_in_product_first_order(self):
        self.fill_valid()
        products = [str(self.root / name) for name in ('first.png', 'second.jpg')]
        style = str(self.root / 'style.webp')
        self.page.product_image_paths = products
        self.page.style_image_paths = [style]
        self.run_to_idle()
        for call in self.image.call_args_list:
            self.assertEqual(call.kwargs['reference_paths'], products + [style])
            self.assertIn('Reference image order', call.args[3])

    def test_preset_cancellation_skips_every_image_and_finishes_cancelled(self):
        self.page.show_single_creation()
        self.page.show()
        self.fill_valid()
        token = self.page.cancel_event
        token.set()
        self.run_to_idle()
        self.image.assert_not_called()
        self.assertEqual(self.page.stage_label.text(), '已取消')
        self.assertEqual(self.page.summary_label.text(), '成功 0 / 失败 0 / 取消 3')
        self.assertEqual(self.page.completion_title_label.text(), '已取消 · 成功 0 / 失败 0 / 取消 3')
        self.assertEqual(self.page.step_bar.stage, 'cancelled')
        self.assertEqual(self.page.step_bar.labels[2].text(), '已取消')
        self.assertTrue(self.page.completion_bar.isVisible())
        self.assertTrue(all('取消' in label.text() for label in self.page.item_labels.values()))
        self.assertIsNot(self.page.cancel_event, token)
        self.assertFalse(self.page.cancel_event.is_set())

    def test_cancel_button_locks_form_and_skips_queued_images_without_termination(self):
        self.page.show_single_creation()
        self.page.show()
        self.fill_valid()
        self.config.config['ecommerce']['max_concurrency'] = 1
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def blocking_image(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError('测试未释放出图任务')
            return fake_image(*args, **kwargs)

        self.image.side_effect = blocking_image
        self.page.start_generation()
        self.wait_until(entered.is_set)
        self.assertFalse(self.page.start_button.isEnabled())
        self.assertTrue(all(not c.isEnabled() for c in self.page._form_cards))
        self.assertIn(self.page._worker, _LIVE_WORKERS)
        clicked = time.monotonic()
        self.page.cancel_button.click()
        self.assertLess(time.monotonic() - clicked, 0.1)
        self.assertEqual(self.page.stage_label.text(), '取消中…')
        self.assertFalse(self.page.submission_view.cancel_button.isEnabled())
        self.wait_until(lambda: bool(self.page._group) and sum(
            i['status'] == 'cancelled' for i in self.config.ecommerce_store().list_items(
                self.page._group['group_id'])) == 2)
        self.assertTrue(self.page.cancel_event.is_set())
        self.assertFalse(self.page.cancel_button.isEnabled())
        release.set()
        self.wait_until(lambda: not self.page.busy)
        self.assertEqual(self.image.call_count, 1)
        self.assertEqual(self.page.stage_label.text(), '已取消')
        self.assertEqual(self.page.summary_label.text(), '成功 1 / 失败 0 / 取消 2')
        self.assertEqual(self.page.completion_title_label.text(), '已取消 · 成功 1 / 失败 0 / 取消 2')
        self.assertEqual(self.page.step_bar.stage, 'cancelled')
        self.assertEqual(self.page.step_bar.labels[2].text(), '已取消')
        self.assertTrue(self.page.completion_bar.isVisible())
        self.assert_results_match_store()

    def test_analysis_error_is_redacted_in_notice_and_log_and_restores_form(self):
        self.fill_valid()
        self.analysis.side_effect = RuntimeError('无文本权限 ' + TEST_KEY)
        group_id, error = self.run_to_idle()
        self.assertEqual(group_id, self.page._group['group_id'])
        self.assertEqual(self.config.ecommerce_store().get_group(group_id)['status'], 'failed')
        self.assertEqual(error, 'AI 分析失败：分析处理异常，请检查配置或诊断日志')
        self.assertEqual(self.page.stage_label.text(), '失败')
        self.assertIn(error, self.ui_text())
        self.notices.assert_called_once()
        self.assertIn(error, str(self.notices.call_args))
        self.assertNotIn(TEST_KEY, error + self.ui_text() + str(self.notices.call_args))
        self.assertTrue(self.page.start_button.isEnabled())
        self.image.assert_not_called()
        self.assertFalse(self.page._analysis_timer.isActive())
        self.assertEqual(self.page.analysis_view._analysis_state, 'failed')
        self.assertEqual(self.page.step_bar.stage, 'analysis_failed')
        self.assertEqual(
            tuple(circle.property('stepState') for circle in self.page.step_bar.circles),
            ('failed', 'pending', 'pending'),
        )
        self.assertFalse(self.page.analysis_view.retry_button.isHidden())
        with patch.object(self.page, 'start_generation') as retry:
            self.page.analysis_view.retry_button.click()
            retry.assert_called_once_with()

    def test_analysis_watchdog_shows_inactivity_and_slow_state_without_network_work(self):
        self.page._worker = object()
        self.page._analysis_started_at = time.monotonic() - 91
        self.page._analysis_last_reasoning_at = time.monotonic() - 31
        try:
            self.page._tick_analysis()
            self.assertIn('91', self.page.stage_label.text())
            self.assertFalse(self.page.analysis_view.slow_warning.isHidden())
            self.assertTrue(self.page.analysis_view.inactivity_warning.isHidden())
            self.assertIn('91', self.page.step_bar.progress_label.text())
        finally:
            self.page._worker = None
            self.page._analysis_started_at = None
            self.page._analysis_last_reasoning_at = None
            self.page._stop_analysis_watchdog()

    def test_submission_phase_is_reflected_in_step_bar_progress(self):
        self.page._group = {'group_id': 'submitting-group', 'status': 'generating',
                            'totals': {'total': 3}}
        self.page._submission_phase_active = True
        self.page._submission_submitted = 2
        self.page._sync_right_states()

        self.assertIn('提交中', self.page.step_bar.progress_label.text())
        self.assertIn('2/3', self.page.step_bar.progress_label.text())
        self.assertEqual(self.page.submission_view.progress_label.text(), '已提交 2/3')

    def test_partial_image_failure_and_warning_logs_are_redacted(self):
        self.fill_valid()

        def sometimes_fails(*args, **kwargs):
            if args[3].endswith('carousel 1'):
                raise RuntimeError('出图失败 ' + TEST_KEY)
            result = fake_image(*args, **kwargs)
            result.warnings.append('降档提示 ' + TEST_KEY)
            return result

        self.image.side_effect = sometimes_fails
        self.run_to_idle()
        self.assertEqual(self.page.stage_label.text(), '部分成功')
        self.assertEqual(self.page.summary_label.text(), '成功 2 / 失败 1 / 取消 0')
        self.assert_results_match_store()
        self.assertTrue(self.page.result_panel.regenerate_failed_button.isEnabled())
        self.assertNotIn(TEST_KEY, self.ui_text())
        self.page._append_log('测试警告 ' + TEST_KEY, 'warning')
        self.assertIn('[warning]', self.page.log_box.toPlainText())
        self.assertNotIn(TEST_KEY, self.ui_text())
        self.page._refresh_colors()
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_factory_failure_is_redacted_and_thread_released(self):
        self.fill_valid()
        self.factory.side_effect = RuntimeError(TEST_KEY)
        _group_id, error = self.run_to_idle()
        self.assertEqual(error, '[REDACTED]')
        self.assertEqual(self.page.stage_label.text(), '失败')
        self.assertFalse(_LIVE_WORKERS)

    def test_another_run_uses_a_fresh_token_and_does_not_overwrite_previous_output(self):
        self.fill_valid()
        first_id, _ = self.run_to_idle()
        first_output = self.page._group['output_dir']
        second_id, _ = self.run_to_idle()
        self.assertNotEqual(first_id, second_id)
        self.assertNotEqual(first_output, self.page._group['output_dir'])
        self.assertEqual(len(self.page.item_labels), 3)
        self.assertEqual(self.page.stage_label.text(), '已完成')
        self.assertTrue((Path(first_output) / 'manifest.json').is_file())

    def test_used_and_gallery_picker_buttons_merge_into_upload_grid(self):
        product = str(self.root / 'picked.png')
        style = str(self.root / 'style-picked.png')

        class _FakeDialog:
            Accepted = 1

            def __init__(self, *args, **kwargs):
                self.result_paths = []

            def exec_(self):
                return self.Accepted

            def deleteLater(self):
                pass

        dialog = _FakeDialog()
        dialog.result_paths = [product]
        with patch('ui.pages.ecommerce_page.UsedImagePickerDialog', return_value=dialog):
            self.page._pick_used_images('product')
        self.assertEqual(self.page.product_image_paths, [product])
        self.assertEqual(self.page.product_grid.count(), 1)
        dialog.result_paths = [style]
        with patch('ui.pages.ecommerce_page.GalleryPickerDialog', return_value=dialog):
            self.page._pick_gallery_images('style')
        self.assertEqual(self.page.style_image_paths, [style])
        self.assertEqual(self.page.style_grid.count(), 1)

    def test_product_thumbnail_click_opens_lightbox_via_page(self):
        paths = [str(self.root / f'thumb{index}.png') for index in range(2)]
        self.page.product_image_paths = list(paths)
        self.page._refresh_references()
        with patch('ui.pages.ecommerce_page.ImageLightbox.show_images') as show:
            self.page.product_grid.tile_at(1).clicked.emit(1)
        show.assert_called_once()
        self.assertEqual(show.call_args.args[1], paths)
        self.assertEqual(show.call_args.args[2], 1)

    def test_result_cards_show_ordered_thumbnails_sizes_and_open_actions(self):
        self.fill_valid()
        self.run_to_idle()
        panel = self.page.result_panel
        self.assertEqual(len(panel.cards), 3)
        cards = panel.ordered_cards()
        self.assertEqual([card.badge_label.text() for card in cards], ['轮1', '轮2', '详1'])
        for card in cards:
            self.assertEqual(card.record['status'], 'succeeded')
            self.assertFalse(card.thumbnail.pixmap().isNull())
            self.assertIn('1024x1024', card.size_label.text())
            self.assertEqual(card.status_label.text(), '成功')
            self.assertIn('gpt-image-2.5-sunburst', card.status_label.toolTip())
            self.assertTrue(card.regenerate_button.isEnabled())
            self.assertTrue(card.folder_button.isEnabled())
        self.assertFalse(self.page.regenerate_failed_button.isEnabled())
        first = cards[0]
        succeeded_paths = [str(card.record['file_path']) for card in cards]
        with patch('ui.pages.ecommerce_page.ImageLightbox.show_images') as lightbox, \
                patch('ui.components.ecommerce_result_panel.open_local') as opener:
            QTest.mouseClick(first.thumbnail, Qt.LeftButton)
            lightbox.assert_called_once()
            self.assertEqual(lightbox.call_args.args[1], succeeded_paths)
            self.assertEqual(lightbox.call_args.args[2], 0)
            first.folder_button.click()
            self.assertEqual(opener.call_args.args[0], str(Path(first.record['file_path']).parent))
            self.assertTrue(opener.call_args.kwargs['folder'])
        self.page._refresh_results()
        self.assertEqual(panel.ordered_cards(), cards, '刷新结果应就地更新已有卡片')
        self.page.show_single_creation()
        self.page.show()
        self.assertTrue(self.page.result_scroll.widget().isAncestorOf(panel))
        for width in (480, 1800):
            self.page.resize(width, 800)
            QTest.qWait(30)
            self.assertGreaterEqual(panel.grid.columns, 1)
            self.assertTrue(all(c.width() >= px(90) for c in panel.ordered_cards()))
            self.assertTrue(all(abs(c.width() - c.height()) <= 1 for c in panel.ordered_cards()))
            self.assertEqual(self.page.body_scroll.horizontalScrollBar().maximum(), 0)
            self.assertEqual(self.page.result_scroll.horizontalScrollBar().maximum(), 0)
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_thumbnail_refresh_reads_replaced_file_without_using_old_pixmap_cache(self):
        self.fill_valid()
        self.run_to_idle()
        card = self.page.result_panel.ordered_cards()[0]
        path = Path(card.record['file_path'])
        canvas = card.thumbnail.pixmap().toImage()
        previous = canvas.pixelColor(canvas.width() // 2, canvas.height() // 2)
        image = QImage(1, 1, QImage.Format_ARGB32)
        color = QColor('#12ab56')
        self.assertNotEqual(previous, color)
        image.fill(color)
        self.assertTrue(image.save(str(path), 'PNG'))
        self.page._refresh_results()
        self.assertIs(self.page.result_panel.ordered_cards()[0], card)
        canvas = card.thumbnail.pixmap().toImage()
        self.assertEqual(canvas.pixelColor(canvas.width() // 2, canvas.height() // 2), color)

    def test_failed_cards_redact_errors_and_retry_only_failed_items(self):
        self.fill_valid()

        def sometimes_fails(*args, **kwargs):
            if args[3].endswith('carousel 1'):
                raise RuntimeError('出图失败 ' + TEST_KEY)
            return fake_image(*args, **kwargs)

        self.image.side_effect = sometimes_fails
        self.run_to_idle()
        cards = self.page.result_panel.ordered_cards()
        failed = cards[0]
        self.assertEqual(failed.record['status'], 'failed')
        self.assertEqual(failed.status_label.text(), '失败')
        self.assertIn('gpt-image-2.5-sunburst', failed.status_label.toolTip())
        self.assertIn('[REDACTED]', failed.error_label.text())
        self.assertNotIn(TEST_KEY, failed.error_label.text())
        self.assertTrue(failed.regenerate_button.isEnabled())
        self.assertTrue(failed.folder_button.isEnabled())
        with patch('ui.components.ecommerce_result_panel.open_local') as opener:
            failed.folder_button.click()
        self.assertEqual(opener.call_args.args[0], self.page._group['output_dir'])
        self.assertTrue(opener.call_args.kwargs['folder'])
        self.assertTrue(self.page.regenerate_failed_button.isEnabled())
        old_calls = self.image.call_count
        self.image.side_effect = fake_image
        self.run_regenerate_to_idle(self.page.regenerate_failed_button.click)
        self.assertEqual(self.image.call_count - old_calls, 1)
        self.assertEqual(self.image.call_args.args[3], failed.record['prompt'])
        self.assertEqual(self.analysis.call_count, 1, '重生成不得再次分析产品')
        self.assertEqual(self.page.result_panel.ordered_cards(), cards)
        self.assertTrue(all(card.record['status'] == 'succeeded' for card in cards))
        self.assertEqual(self.page.stage_label.text(), '已完成')
        self.assertEqual(self.page.summary_label.text(), '成功 3 / 失败 0 / 取消 0')
        self.assertFalse(self.page.regenerate_failed_button.isEnabled())
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_failed_selection_visibility_all_toggle_busy_and_clear_reset(self):
        group, records = self.seed_history(states=('failed', 'failed', 'failed', 'succeeded', 'succeeded'))
        self.page._view_history_group(group['group_id'])
        panel = self.page.result_panel
        cards = panel.ordered_cards()
        self.assertEqual([not card.select_checkbox.isHidden() for card in cards],
                         [True, True, True, False, False])
        self.assertFalse(panel.regenerate_selected_button.isEnabled())
        cards[0].select_checkbox.setChecked(True)
        cards[2].select_checkbox.setChecked(True)
        self.assertEqual(panel.selected_keys(), [records[0]['item_id'], records[2]['item_id']])
        self.assertEqual(panel.regenerate_selected_button.text(), '重生成选中（2）')
        self.assertTrue(panel.regenerate_selected_button.isEnabled())
        self.assertFalse(panel.select_all_checkbox.isChecked())
        panel.select_all_checkbox.setChecked(True)
        self.assertEqual(panel.selected_keys(), [record['item_id'] for record in records[:3]])
        cards[1].select_checkbox.setChecked(False)
        self.assertFalse(panel.select_all_checkbox.isChecked())
        cards[1].select_checkbox.setChecked(True)
        self.assertTrue(panel.select_all_checkbox.isChecked())
        panel.select_all_checkbox.setChecked(False)
        self.assertEqual(panel.selected_keys(), [])
        panel.select_all_checkbox.setChecked(True)
        panel.set_busy(True)
        self.assertEqual(panel.selected_keys(), [])
        self.assertFalse(panel.select_all_checkbox.isEnabled())
        self.assertFalse(panel.regenerate_selected_button.isEnabled())
        self.assertFalse(panel.regenerate_failed_button.isEnabled())
        self.assertTrue(all(not card.regenerate_button.isEnabled() for card in cards))
        self.assertTrue(all(not card.select_checkbox.isEnabled() for card in cards))
        panel.set_busy(False)
        self.assertFalse(panel.regenerate_selected_button.isEnabled())
        panel.select_all_checkbox.setChecked(True)
        panel.clear()
        self.assertEqual(panel.selected_keys(), [])
        self.assertTrue(all(not card.select_checkbox.isChecked() for card in cards))
        self.assertFalse(panel.select_all_checkbox.isChecked())
        self.assertEqual(panel.regenerate_selected_button.text(), '重生成选中（0）')
        self.assertFalse(panel.regenerate_selected_button.isEnabled())

    def test_selected_signal_launches_regenerate_with_current_item_ids(self):
        group, records = self.seed_history(states=('failed', 'failed', 'failed', 'succeeded', 'succeeded'))
        self.page._view_history_group(group['group_id'])
        panel = self.page.result_panel
        keys = [records[0]['item_id'], records[2]['item_id']]
        for key in keys:
            panel.cards[key].select_checkbox.setChecked(True)
        selected = QSignalSpy(panel.regenerate_selected_requested)
        with patch.object(self.page, '_launch_worker') as launch:
            panel.regenerate_selected_button.click()
        self.assertEqual(list(selected[0]), [keys])
        launch.assert_called_once_with(dict(group_id=group['group_id'], item_keys=keys),
                                       operation='regenerate')

    def test_selected_regeneration_updates_only_two_chosen_failed_items(self):
        group, records = self.seed_history(states=('failed', 'failed', 'failed', 'succeeded', 'succeeded'))
        self.page._view_history_group(group['group_id'])
        panel = self.page.result_panel
        for index in (0, 2):
            panel.cards[records[index]['item_id']].select_checkbox.setChecked(True)
        self.run_regenerate_to_idle(panel.regenerate_selected_button.click)
        self.assertEqual(self.last_worker.operation, 'regenerate')
        self.assertEqual(self.last_worker.arguments['item_keys'],
                         [records[0]['item_id'], records[2]['item_id']])
        self.assertEqual(self.image.call_count, 2)
        self.assertEqual({call.args[3] for call in self.image.call_args_list},
                         {records[0]['prompt'], records[2]['prompt']})
        self.analysis.assert_not_called()
        current = self.config.ecommerce_store().list_items(group['group_id'])
        for index in (1, 3, 4):
            self.assertEqual(current[index], records[index])
        self.assertEqual([record['status'] for record in current],
                         ['succeeded', 'failed', 'succeeded', 'succeeded', 'succeeded'])
        self.assertEqual(panel.selected_keys(), [])
        self.assertTrue(panel.regenerate_failed_button.isEnabled())
        self.assertTrue(all(panel.cards[records[index]['item_id']].select_checkbox.isHidden()
                            for index in (0, 2)))
        self.assert_results_match_store()

    def test_finished_refreshes_database_even_without_terminal_progress_callbacks(self):
        self.fill_valid()

        def make_quiet_manager():
            manager = self.make_manager()
            start = manager.start_group

            def quiet_start(**arguments):
                item_callback, group_callback = manager.on_item, manager.on_group
                manager.on_item = lambda record: (
                    item_callback(record) if record['status'] in ('pending', 'running') else None)
                manager.on_group = lambda record: (
                    group_callback(record) if record['status'] in ('analyzing', 'generating') else None)
                return start(**arguments)

            manager.start_group = quiet_start
            return manager

        self.factory.side_effect = make_quiet_manager

        def image(*args, **kwargs):
            if args[3].endswith('carousel 2'):
                raise RuntimeError('offline image failed')
            return fake_image(*args, **kwargs)

        self.image.side_effect = image
        self.run_to_idle()
        self.assertEqual(self.page.stage_label.text(), '部分成功')
        self.assertEqual(self.page.summary_label.text(), '成功 2 / 失败 1 / 取消 0')
        self.assert_results_match_store()
        self.assertTrue(self.page.regenerate_failed_button.isEnabled())

    def test_worker_exception_settles_cards_and_late_progress_cannot_restore_running(self):
        self.fill_valid()

        def make_crashing_manager():
            manager = self.make_manager()
            generate = manager._generate

            def crash(group, item, cancel_event):
                if item['kind'] == 'carousel' and item['seq'] == 2:
                    manager._item(dict(item, status='running'))
                    raise RuntimeError('worker failed ' + TEST_KEY)
                return generate(group, item, cancel_event)

            manager._generate = crash
            return manager

        self.factory.side_effect = make_crashing_manager
        self.run_to_idle()
        self.assert_results_match_store()
        group = self.page._group.copy()
        record = self.config.ecommerce_store().list_items(group['group_id'])[0]
        self.page._on_item(dict(record, status='running', updated_at=record['updated_at'] - 1))
        self.page._on_group(dict(group, status='generating', updated_at=group['updated_at'] - 1))
        self.assert_results_match_store()
        self.assertEqual(self.page._group['status'], 'failed')
        self.assertEqual(self.page.stage_label.text(), '失败')
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_successful_card_can_explicitly_regenerate_its_own_prompt(self):
        self.fill_valid()
        self.run_to_idle()
        cards = self.page.result_panel.ordered_cards()
        selected = cards[1]
        prompt = selected.record['prompt']
        old_calls = self.image.call_count
        self.run_regenerate_to_idle(selected.regenerate_button.click)
        self.assertEqual(self.image.call_count - old_calls, 1)
        self.assertEqual(self.image.call_args.args[3], prompt)
        self.assertEqual(self.analysis.call_count, 1)
        self.assertEqual(self.page.result_panel.ordered_cards(), cards)
        self.assertEqual(selected.record['status'], 'succeeded')
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_model_pickers_filter_by_kind_and_available_and_refresh_effective_lines(self):
        records = {
            'chat-good': {'id': 'chat-good', 'kind': 'chat', 'available': True},
            'chat-hidden-pack': {'id': 'chat-hidden-pack', 'kind': 'chat', 'available': False},
            'image-good': {'id': 'image-good', 'kind': 'image', 'available': True},
            'image-hidden-pack': {'id': 'image-hidden-pack', 'kind': 'image', 'available': False},
            'video-good': {'id': 'video-good', 'kind': 'video', 'available': True},
        }
        with patch('ui.pages.ecommerce_page.catalog_snapshot', return_value=records):
            self.page.refresh_model_pickers()

        def values(combo):
            return [combo.itemData(index) for index in range(combo.count())
                    if not str(combo.itemData(index) or '').startswith('__separator__:')]

        self.assertEqual(values(self.page.analysis_model_picker), ['chat-good'])
        self.assertEqual(values(self.page.image_model_picker), ['image-good'])
        for picker in (self.page.analysis_model_picker, self.page.image_model_picker):
            self.assertGreaterEqual(picker.minimumWidth(), px(260))
            self.assertGreaterEqual(picker.sizeHint().width(), px(260))
        self.page.analysis_model_picker.set_value('chat-good')
        self.page.image_model_picker.set_value('image-good')
        self.assertEqual(self.page.analysis_model_picker.value(), 'chat-good')
        self.assertEqual(self.page.image_model_picker.value(), 'image-good')

        self.config.config['stations'] = [
            {'id': 'chat-route', 'name': 'Chat', 'enabled': True,
             'base_url': 'https://chat.example/v1', 'api_key': 'test-chat-key'},
            {'id': 'image-route', 'name': 'Image', 'enabled': True,
             'base_url': 'https://image.example/v1', 'api_key': 'test-image-key'},
        ]
        self.config.config['line_routing'] = {'chat': 'chat-route', 'image': 'image-route'}
        self.page.refresh_effective_lines()
        for capability, label in (('chat', self.page.analysis_line_label),
                                  ('image', self.page.image_line_label)):
            self.assertEqual(label.text(), '已生效')
            self.assertEqual(label.toolTip(), '地址已内置，无需填写')
            self.assertEqual(resolve_line(self.config.config, capability)['base_url'],
                             BUILTIN_RELAY['base_url'])
            self.assertEqual(resolve_line(self.config.config, capability)['api_key'], TEST_KEY)

        self.config.config['line_routing']['chat'] = 'deleted-route'
        self.config.config['api']['base_url'] = 'https://active.example/v1'
        self.page.refresh_effective_lines()
        self.assertEqual(self.page.analysis_line_label.text(), '已生效')
        self.assertEqual(self.page.analysis_line_label.toolTip(), '地址已内置，无需填写')
        self.assertEqual(resolve_line(self.config.config, 'chat')['base_url'], BUILTIN_RELAY['base_url'])
        self.assertEqual(self.page.analysis_model_picker.value(), 'chat-good')
        self.assertEqual(self.page.image_model_picker.value(), 'image-good')

    def test_builtin_routes_and_key_settings_refresh_pickers_and_persist(self):
        from ui.pages.settings_page import SettingsPage

        legacy_stations = [
            {'id': 'chat-station', 'name': '文本站', 'enabled': True,
             'base_url': 'https://chat.example/v1', 'api_key': 'test-chat-key'},
            {'id': 'image-station', 'name': '图片站', 'enabled': True,
             'base_url': 'https://image.example/v1', 'api_key': 'test-image-key'},
            {'id': 'disabled-station', 'name': '停用站', 'enabled': False,
             'base_url': 'https://disabled.example/v1', 'api_key': 'test-disabled-key'},
        ]
        self.config.config['stations'].extend(legacy_stations)
        self.config.config['line_routing'] = {'chat': 'chat-station', 'image': 'image-station'}
        self.config.config['api']['upload_api_key'] = 'fixture-hidden-upload'
        settings = SettingsPage(self.config, lambda *_: None, self.page)
        settings.api_credentials_changed.connect(self.page.refresh_effective_lines)
        settings.api_credentials_changed.connect(self.page.refresh_line_routes)
        key_changes = QSignalSpy(settings.api_credentials_changed)
        self.page.refresh_line_routes()
        for combo in (self.page.analysis_line_combo, self.page.image_line_combo):
            self.assertEqual(combo.count(), 1)
            self.assertEqual(combo.itemData(0), 'active')
            self.assertEqual(combo.currentText(), '内置线路')
            self.assertFalse(combo.isEnabled())
        records_seen = []
        selected_models = {
            'chat': self.page.analysis_model_picker.value(),
            'image': self.page.image_model_picker.value(),
        }

        def snapshot(_config, capability):
            line = resolve_line(self.config.config, capability)
            revision = 'updated' if line['api_key'] == 'fixture-updated-key' else 'initial'
            model_id = f'{revision}-{capability}-model'
            records_seen.append((capability, revision))
            return {model_id: {'id': model_id, 'kind': capability, 'available': True}}

        with patch('ui.pages.ecommerce_page.catalog_snapshot', side_effect=snapshot), \
                patch.object(self.page, 'refresh_model_pickers', wraps=self.page.refresh_model_pickers) as refresh:
            settings.api_credentials_changed.connect(self.page.refresh_model_pickers)
            self.page.refresh_model_pickers()
            refresh.assert_called_once_with()
            for capability, picker in (('chat', self.page.analysis_model_picker),
                                       ('image', self.page.image_model_picker)):
                values = [picker.itemData(index) for index in range(picker.count())]
                self.assertIn(f'initial-{capability}-model', values)
                self.assertEqual(picker.value(), selected_models[capability])
            settings.api_key.setText('fixture-updated-key')
            self.assertEqual(len(key_changes), 1)
            self.assertEqual(refresh.call_count, 2)
            for capability, picker in (('chat', self.page.analysis_model_picker),
                                       ('image', self.page.image_model_picker)):
                values = [picker.itemData(index) for index in range(picker.count())]
                self.assertIn(f'updated-{capability}-model', values)
                self.assertNotIn(f'initial-{capability}-model', values)
                self.assertIn((capability, 'updated'), records_seen)
                self.assertEqual(picker.value(), selected_models[capability])
                self.assertGreaterEqual(picker.minimumWidth(), px(260))
                line = resolve_line(self.config.config, capability)
                self.assertEqual(line['source'], 'active')
                self.assertEqual(line['base_url'], BUILTIN_RELAY['base_url'])
                self.assertEqual(line['api_key'], 'fixture-updated-key')
        persisted = json.loads(self.config.path.read_text(encoding='utf-8'))
        self.assertEqual(persisted['line_routing'], {kind: 'active' for kind in ('video', 'chat', 'image')})
        self.assertEqual(persisted['api']['api_key'], 'fixture-updated-key')
        self.assertEqual(persisted['api']['upload_api_key'], 'fixture-hidden-upload')
        builtin = next(station for station in persisted['stations']
                       if station['id'] == persisted['stations_active'])
        self.assertEqual(builtin['api_key'], 'fixture-updated-key')
        self.assertEqual([station for station in persisted['stations']
                          if station['id'] != persisted['stations_active']], legacy_stations)

    def test_model_picker_values_and_thinking_persist_and_empty_overrides_are_omitted(self):
        records = {
            'chat-choice': {'id': 'chat-choice', 'kind': 'chat', 'available': True,
                            'display_name': 'Chat Choice'},
            'image-choice': {'id': 'image-choice', 'kind': 'image', 'available': True,
                             'display_name': 'Image Choice'},
        }
        with patch('ui.pages.ecommerce_page.catalog_snapshot', return_value=records):
            self.page.refresh_model_pickers()

        self.page.analysis_model_picker.setCurrentIndex(
            self.page.analysis_model_picker.findData('chat-choice'))
        self.page.image_model_picker.setCurrentIndex(
            self.page.image_model_picker.findData('image-choice'))
        self.page.thinking_switch.setChecked(True)
        self.assertEqual(self.config.config['ecommerce']['analysis_model'], 'chat-choice')
        self.assertEqual(self.config.config['ecommerce']['image_model'], 'image-choice')
        self.assertTrue(self.config.config['ecommerce']['thinking'])
        self.assertEqual(self.page.model_overrides(), {
            'analysis_model': 'chat-choice', 'image_model': 'image-choice'})

        self.page.analysis_model_picker.set_value('')
        self.page.image_model_picker.set_value('')
        self.assertEqual(self.page.model_overrides(), {})

    def test_regeneration_locks_all_actions_supports_cancel_and_queues_ui_callbacks(self):
        self.page.show_single_creation()
        self.page.show()
        self.fill_valid()
        self.config.config['ecommerce']['max_concurrency'] = 1
        self.run_to_idle()
        cards = self.page.result_panel.ordered_cards()
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        callback_threads = []
        original = self.page._on_item

        def observe(record):
            callback_threads.append(QThread.currentThread())
            original(record)

        def blocking_image(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError('测试未释放重生成任务')
            return fake_image(*args, **kwargs)

        self.page._on_item = observe
        self.image.side_effect = blocking_image
        old_calls = self.image.call_count
        self.page._run_regenerate([(card.record['kind'], card.record['seq']) for card in cards])
        self.wait_until(entered.is_set)
        self.assertTrue(self.page.busy)
        self.assertFalse(self.page.start_button.isEnabled())
        self.assertTrue(all(not form.isEnabled() for form in self.page._form_cards))
        self.assertTrue(all(not card.regenerate_button.isEnabled() for card in cards))
        self.assertFalse(self.page.regenerate_failed_button.isEnabled())
        self.assertTrue(self.page.cancel_button.isEnabled())
        self.assertNotEqual(self.factory_threads[-1], self.app.thread())
        clicked = time.monotonic()
        self.page.cancel_button.click()
        self.assertLess(time.monotonic() - clicked, 0.1)
        self.assertEqual(self.page.stage_label.text(), '取消中…')
        self.assertFalse(self.page.submission_view.cancel_button.isEnabled())
        self.wait_until(lambda: sum(i['status'] == 'cancelled' for i in self.config.ecommerce_store().list_items(self.page._group['group_id'])) == 2)
        self.assertTrue(self.page.cancel_event.is_set())
        release.set()
        self.wait_until(lambda: not self.page.busy)
        self.assertEqual(self.image.call_count - old_calls, 1)
        self.assertTrue(callback_threads)
        self.assertTrue(all(thread == self.app.thread() for thread in callback_threads))
        self.assertTrue(all(form.isEnabled() for form in self.page._form_cards))
        self.assertFalse(self.page.cancel_button.isEnabled())
        self.assertTrue(all(card.regenerate_button.isEnabled() for card in cards))
        self.assertEqual(self.page.summary_label.text(), '成功 1 / 失败 0 / 取消 2')
        self.assertEqual(self.page.completion_title_label.text(), '已取消 · 成功 1 / 失败 0 / 取消 2')
        self.assertEqual(self.page.step_bar.stage, 'cancelled')
        self.assertEqual(self.page.step_bar.labels[2].text(), '已取消')
        self.assertTrue(self.page.completion_bar.isVisible())
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_result_without_references_hides_token_warning_and_missing_file_placeholder(self):
        self.fill_valid()

        def warned_image(*args, **kwargs):
            result = fake_image(*args, **kwargs)
            if args[3].endswith('carousel 1'):
                result.image_tokens = 0
                result.warnings = []
            else:
                result.warnings = ['尺寸已降档 4K → 1K ' + TEST_KEY]
            return result

        self.image.side_effect = warned_image
        self.run_to_idle()
        cards = self.page.result_panel.ordered_cards()
        self.assertNotIn('参考图可能未被模型采用', cards[0].warning_label.text())
        self.assertIn('尺寸已降档', cards[1].warning_label.text())
        self.assertIn('[REDACTED]', cards[1].warning_label.text())
        Path(cards[0].record['file_path']).unlink()
        self.page._refresh_results()
        self.assertIs(self.page.result_panel.ordered_cards()[0], cards[0])
        placeholder = '\n'.join(label.text() for label in cards[0].findChildren(QLabel))
        self.assertNotIn('文件缺失', placeholder)
        self.assertEqual(cards[0].thumbnail.toolTip(), '文件缺失')
        pixmap = cards[0].thumbnail.pixmap()
        self.assertTrue(pixmap is None or pixmap.isNull())
        # A stale persisted reference warning must not affect pure text-to-image items.
        store = self.config.ecommerce_store()
        store.upsert_item(dict(cards[1].record, image_tokens=None,
                               warnings=['参考图可能未被模型采用（image_tokens=0）']))
        self.page._refresh_results()
        self.assertNotIn('参考图可能未被模型采用', cards[1].warning_label.text())
        Path(cards[0].record['file_path']).write_bytes(b'invalid-image')
        self.page._refresh_results()
        self.assertEqual(cards[0].thumbnail.text(), '')
        self.assertEqual(cards[0].thumbnail.toolTip(), '文件缺失')
        self.assertNotIn(TEST_KEY, self.ui_text())

    def test_regeneration_rejects_missing_group_or_foreign_item_before_worker(self):
        self.page._run_regenerate()
        self.assertIsNone(self.page._worker)
        self.factory.assert_not_called()
        self.assertTrue(self.notices.called)
        self.fill_valid()
        self.run_to_idle()
        group = self.page._group.copy()
        old_factory_calls = self.factory.call_count
        old_image_calls = self.image.call_count
        for key in [('carousel', 99), 'foreign-group:carousel:1']:
            with self.subTest(key=key):
                self.notices.reset_mock()
                self.page._run_regenerate([key])
                self.assertIsNone(self.page._worker)
                self.notices.assert_called()
        self.page._group = dict(group, group_id='missing-group')
        self.page._run_regenerate([('carousel', 1)])
        self.assertIsNone(self.page._worker)
        self.page._group = group
        self.assertEqual(self.factory.call_count, old_factory_calls)
        self.assertEqual(self.image.call_count, old_image_calls)

    def test_worker_resume_operation_uses_cancel_event_in_background(self):
        manager = Mock(api_key=TEST_KEY)
        manager.resume_group.return_value = 'resume-fixture-group'
        token = threading.Event()
        factory_threads = []

        def factory():
            factory_threads.append(QThread.currentThread())
            return manager

        worker = EcommerceWorker(factory, {'group_id': 'resume-fixture-group'}, token,
                                 (TEST_KEY,), operation='resume')
        finished = QSignalSpy(worker.finished)
        worker.start()
        self.wait_until(lambda: len(finished) == 1 and not worker.isRunning())
        self.assertEqual(list(finished[0]), ['resume-fixture-group', ''])
        manager.resume_group.assert_called_once_with(group_id='resume-fixture-group', cancel_event=token)
        manager.start_group.assert_not_called()
        manager.regenerate_items.assert_not_called()
        self.assertNotEqual(factory_threads[0], self.app.thread())
        worker.deleteLater()

    def test_responsive_form_fits_narrow_and_wide_viewports(self):
        from tests.qt_scale_support import flush_layout

        self.page.show_single_creation()
        self.page.show()
        for width in (480, 1000, 1440, 1800):
            self.page.resize(width, 800)
            flush_layout(self.app, self.page)
            QApplication.processEvents()
            self.assertLessEqual(self.page.body_content.width(), self.page.body_scroll.viewport().width())
            active_scroll = (self.page.body_scroll if self.page._single_layout_mode == 'wide'
                             else self.page.single_columns_scroll)
            self.assertGreater(active_scroll.verticalScrollBar().maximum(), 0)
            self.assertEqual(self.page.single_columns_scroll.horizontalScrollBar().maximum(), 0)
            self.assertEqual(self.page.body_scroll.horizontalScrollBar().maximum(), 0)
            self.assertLessEqual(self.page.result_scroll.widget().width(),
                                 self.page.result_scroll.viewport().width())
            self.assertEqual(self.page.result_scroll.horizontalScrollBar().maximum(), 0)

    def test_main_window_close_waits_for_ecommerce_thread(self):
        from ui.main_window import MainWindow

        window = MainWindow(ConfigManager(self.root / 'window-config.json'), network_time=False)
        entered, release = threading.Event(), threading.Event()
        try:
            page = window.ecommerce_page
            page.config_manager.config['api'].update(base_url='offline-fixture', api_key=TEST_KEY)
            page.config_manager.config['paths']['output'] = str(self.root / 'window-output')

            def blocking_analysis(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise AssertionError('测试未释放窗口分析任务')
                return fake_analysis(*args, **kwargs)

            def factory():
                manager = EcommerceImageManager.build_from_config(page.config_manager)
                manager.analysis_func = blocking_analysis
                manager.image_func = self.image
                return manager

            page._make_manager = factory
            page.platform_selector.chips['douyin'].setChecked(True)
            page.product_name.setText('茶杯')
            page.product_info.setPlainText('耐热陶瓷')
            page.start_generation()
            self.wait_until(entered.is_set)
            self.assertFalse(window.close())
            self.assertTrue(page.busy)
            self.assertTrue(page.cancel_event.is_set())
            release.set()
            self.wait_until(lambda: not page.busy)
            self.image.assert_not_called()
        finally:
            release.set()
            self.wait_until(lambda: not window.ecommerce_page.busy)
            window.close()
            window.deleteLater()
            QTest.qWait(20)

    def test_page_close_requests_cancel_and_keeps_worker_until_it_finishes(self):
        self.fill_valid()
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def blocking_analysis(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise AssertionError('测试未释放分析任务')
            return fake_analysis(*args, **kwargs)

        self.analysis.side_effect = blocking_analysis
        self.page.start_generation()
        self.wait_until(entered.is_set)
        self.assertFalse(self.page.close())
        self.assertTrue(self.page.cancel_event.is_set())
        self.assertIsNotNone(self.page._worker)
        release.set()
        self.wait_until(lambda: not self.page.busy)
        self.image.assert_not_called()
        self.assertEqual(self.page.stage_label.text(), '已取消')


if __name__ == '__main__':
    unittest.main()

