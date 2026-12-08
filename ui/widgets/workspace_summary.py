"""Workspace statistics strip and asynchronous directory metrics."""
from datetime import datetime
from pathlib import Path
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget, QFrame, QLabel, QSizePolicy
from core.i18n import tr
from .workspace_surface import WorkspaceCard, label, MUTED, BLUE, GREEN, RED, YELLOW
from ..responsive import WrapLayout


def directory_metrics(paths):
    result = dict(images=0, products=0, videos=0, bytes=0)
    image_root, output_root = paths.get('images'), paths.get('output')
    if image_root and Path(image_root).is_dir():
        root = Path(image_root)
        result['products'] = sum(path.is_dir() for path in root.iterdir())
        result['images'] = sum(path.is_file() and path.suffix.lower() in {'.jpg', '.jpeg', '.png', '.webp', '.bmp'} for path in root.rglob('*'))
    if output_root and Path(output_root).is_dir():
        for path in Path(output_root).rglob('*'):
            if path.is_file() and path.suffix.lower() in {'.mp4', '.mov', '.avi', '.webm'}:
                try:
                    result['bytes'] += path.stat().st_size; result['videos'] += 1
                except OSError:
                    pass
    return result


class MiniBar(QWidget):
    """3px 微型进度条（任务进度/成功率的直观补充）。双主题适配。"""

    def __init__(self, color='#5B8DEF', parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self._ratio = 0.0
        self._color = QColor(color)

    def set_ratio(self, ratio):
        self._ratio = max(0.0, min(1.0, float(ratio)))
        self.update()

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        try:
            from ..materials import is_light
            track = QColor(0, 0, 0, 28) if is_light() else QColor(255, 255, 255, 26)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(track)
            painter.drawRoundedRect(self.rect(), 1.5, 1.5)
            if self._ratio > 0:
                width = max(3, int(self.width() * self._ratio))
                painter.setBrush(self._color)
                painter.drawRoundedRect(0, 0, width, self.height(), 1.5, 1.5)
            painter.end()
        except Exception:
            pass


class StatBlock(QWidget):
    def __init__(self, title, value='—', parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self); layout.setContentsMargins(15, 8, 15, 8); layout.setSpacing(2)
        self._title_text = title
        self.title = label(title, 12, '#8B93A3')
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.title)
        self.value = label(value, 22, '#f0f0f5', True, mono=True)
        self.value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.value)
        self.value.setTextFormat(Qt.RichText)
        self.sub = label('', 11, '#8B93A3')
        self.sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.sub)
        self.bar = MiniBar()
        self.bar.setVisible(False)
        layout.addWidget(self.bar)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def retranslate_ui(self):
        try:
            self.title.setText(tr(self._title_text))
        except RuntimeError:
            pass


class CompoundStat(QWidget):
    """复合指标卡：产品进度 / 失败 / 并发 三行紧凑排布。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        root = WrapLayout(self, spacing=16); root.setContentsMargins(15, 8, 15, 8)
        self.rows = {}
        self.name_labels = {}
        self._title_keys = {'product': '产品进度', 'failed': '失败', 'active': '并发'}
        for key, title in (('product', tr(self._title_keys['product'])),
                           ('failed', tr(self._title_keys['failed'])),
                           ('active', tr(self._title_keys['active']))):
            row = QHBoxLayout(); row.setContentsMargins(0, 0, 0, 0); row.setSpacing(8)
            name = label(title, 12, '#8B93A3')
            value = label('—', 12, '#f0f0f5', True, mono=True)
            row.addWidget(name); row.addStretch(1); row.addWidget(value)
            root.addLayout(row)
            self.rows[key] = value
            self.name_labels[key] = name

    def retranslate_ui(self):
        try:
            for key, name in self.name_labels.items():
                name.setText(tr(self._title_keys[key]))
        except RuntimeError:
            pass


class _CompatCard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent); self.setFixedSize(0, 0)
        self.number = label('0'); self.detail = label('')
        self.choose_button = QWidget(self); self.choose_button.setFixedSize(0, 0)


class WorkspaceSummary(QWidget):
    directory_requested = pyqtSignal(str)
    # W4/R06：四张主卡配色改为语义 token（accent/success/warning/secondary），
    # 由 materials.semantic_colors() 按主题取色；不再硬编码蓝绿橙紫。
    _SEMANTIC_KEYS = ('accent', 'success', 'warning', 'secondary')
    def __init__(self, parent=None):
        super().__init__(parent)
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(8)
        self.metrics_row = WrapLayout(spacing=12, card_width=220)
        self._block_title_keys = ['任务进度', '成功率', '今日完成', '待处理']
        specs = [(tr('任务进度'), '0/0'), (tr('成功率'), '0%'),
                 (tr('今日完成'), '0'), (tr('待处理'), '0')]
        self.blocks = []
        self.stat_cards = []
        for index, (title, value) in enumerate(specs):
            card = WorkspaceCard(); card.setMinimumHeight(84)
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            lay = QVBoxLayout(card); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
            block = StatBlock(title, value)
            lay.addWidget(block)
            self.metrics_row.addWidget(card, 4)
            self.blocks.append(block); self.stat_cards.append(card)
        compound_card = WorkspaceCard()
        compound_layout = QVBoxLayout(compound_card); compound_layout.setContentsMargins(0, 0, 0, 0); compound_layout.setSpacing(0)
        self.compound = CompoundStat()
        compound_layout.addWidget(self.compound)
        self.compound_card = compound_card
        root.addLayout(self.metrics_row)
        root.addWidget(compound_card)
        self.cards = [_CompatCard(self) for _ in range(4)]
        self.blocks[0].bar.setVisible(True)
        self.blocks[1].bar.setVisible(True)
        self._last_tasks = ([], [], 0, False)
        from ..materials import register_theme_callback, semantic_colors
        self._semantic = {name: rgb for name, rgb in semantic_colors()}
        register_theme_callback(self._apply_mode_style)
        self._apply_mode_style()

    def _apply_mode_style(self):
        """按主题刷新四张卡的微染 + 进度条语义色（W4）。"""
        try:
            from ..materials import card_fill, semantic_colors, is_light
            self._semantic = {name: rgb for name, rgb in semantic_colors()}
            light = is_light()
            for index, card in enumerate(self.stat_cards):
                key = self._SEMANTIC_KEYS[index % len(self._SEMANTIC_KEYS)]
                rgb = self._semantic.get(key)
                # V9：深色下四张统计卡原来只靠 1px 描边，几乎与页面底同色；
                # U4-4：深色改 surface.card 实心填充（alpha 235），浅色保持语义色微染。
                if light and rgb:
                    card.set_tint(QColor(rgb[0], rgb[1], rgb[2], 96))
                else:
                    card.set_tint(card_fill())
                bar_color = '#%02x%02x%02x' % rgb if rgb else None
                if bar_color:
                    self.blocks[index].bar.set_color(bar_color)
        except RuntimeError:
            pass
        except Exception:
            pass

    def update_paths(self, paths):
        self._paths = dict(paths)

    def update_metrics(self, metrics):
        self._metrics = dict(metrics)

    def retranslate_ui(self):
        """语言切换后重建概览卡标题与统计文字；数字沿用当前数据。"""
        try:
            for block, key in zip(self.blocks, self._block_title_keys):
                block._title_text = key
                block.title.setText(tr(key))
            self.compound.retranslate_ui()
            tasks, history, elapsed, running = self._last_tasks
            self.update_tasks(tasks, history, elapsed, running)
        except RuntimeError:
            pass

    def update_tasks(self, tasks, history, elapsed, running):
        self._last_tasks = (list(tasks), list(history), elapsed, running)
        completed = sum(t.get('status') == 'completed' for t in tasks)
        failed = sum(t.get('status') == 'failed' for t in tasks)
        pending = sum(t.get('status', 'waiting') not in {'completed', 'failed', 'cancelled', 'skipped', 'duplicate', 'submission_unknown'} for t in tasks)
        total = len(tasks); done = completed + failed
        groups = {t.get('product') or '未分组' for t in tasks}
        product_done = sum(all(t.get('status') in {'completed','failed','cancelled','skipped','duplicate','submission_unknown'} for t in tasks if (t.get('product') or '未分组') == group) for group in groups) if groups else 0
        active = sum(t.get('status') in {'queued','uploading','submitting','processing','downloading'} for t in tasks)
        waiting = sum(t.get('status', 'waiting') == 'waiting' for t in tasks)
        today = sum(t.get('status') == 'completed' for t in history if str(t.get('finished_at','')).startswith(datetime.now().date().isoformat()))
        from ..materials import map_text_color
        dim = '#8B93A3'

        def assign(block, text, strong=True):
            block.value.setText(text)
            color = '#f0f0f5' if strong else dim
            mapped = map_text_color(color)
            block.value.setTextColor(mapped, mapped)

        assign(self.blocks[0], f'{completed}/{total}', total > 0)
        self.blocks[0].sub.setText(f"{tr('生成中')} {active}")
        self.blocks[0].bar.set_ratio(completed / total if total else 0)
        assign(self.blocks[1], f'{completed/done*100:.0f}%' if done else '0%', done > 0)
        self.blocks[1].sub.setText(f"{tr('已完成')} {completed} · {tr('失败')} {failed}" if total else '')
        self.blocks[1].bar.set_ratio(completed / done if done else 0)
        assign(self.blocks[2], str(today), today > 0)
        assign(self.blocks[3], str(pending), pending > 0)
        self.blocks[3].sub.setText(f"{tr('等待中')} {waiting}" if waiting else '')
        self.compound.rows['product'].setText(f'{product_done}/{len(groups)}' if groups else '—')
        self.compound.rows['failed'].setText(str(failed))
        mapped = map_text_color(RED if failed else dim)
        self.compound.rows['failed'].setTextColor(mapped, mapped)
        self.compound.rows['active'].setText(str(active))
        self.cards[0].number.setText(str(total))
        matched = sum(bool(t.get('images')) for t in tasks)
        self.cards[0].detail.setText(f'{tr("已匹配")} {matched} · {tr("未匹配")} {total-matched}')
