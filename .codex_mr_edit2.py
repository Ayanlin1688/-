import io

path = "ui/pages/media_reverse_page.py"
with io.open(path, "r", encoding="utf-8", newline="") as f:
    content = f.read()

def count_of(s):
    return content.count(s)

anchor_qtcore = "from PyQt5.QtCore import Qt, QThread, pyqtSignal\n"
anchor_qtwidgets = "from PyQt5.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel,\n                             QListWidget, QListWidgetItem, QPlainTextEdit, QVBoxLayout, QWidget)\n"
anchor_qfluent = "from qfluentwidgets import ComboBox, LineEdit, PrimaryPushButton, PushButton\n"
anchor_files_list = "        self.files_list = QListWidget(self)\n        self.files_list.setMaximumHeight(px(110))\n        right.addWidget(self.files_list)\n"
anchor_add_file = "    def _add_file(self, path):\n        if len(self._files) >= 8:\n            self.status_label.setText(tr('\u6700\u591a\u6dfb\u52a0 8 \u4e2a\u6587\u4ef6'))\n            return\n        if path in self._files:\n            return\n        self._files.append(path)\n        self.files_list.addItem(QListWidgetItem(Path(path).name))\n        self.status_label.setText(tr('\u5df2\u6dfb\u52a0 {count}/8').format(count=len(self._files)))\n"

checks = {
    "qtcore": count_of(anchor_qtcore),
    "qtwidgets": count_of(anchor_qtwidgets),
    "qfluent": count_of(anchor_qfluent),
    "files_list": count_of(anchor_files_list),
    "add_file": count_of(anchor_add_file),
}
print("counts", checks)
if any(v != 1 for v in checks.values()):
    print("ABORT_COUNTS")
else:
    new_qtcore = "from PyQt5.QtCore import QSize, Qt, QThread, pyqtSignal\n"
    content = content.replace(anchor_qtcore, new_qtcore, 1)

    new_qtwidgets = (
        "from PyQt5.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel,\n"
        "                             QListView, QListWidget, QListWidgetItem, QPlainTextEdit,\n"
        "                             QVBoxLayout, QWidget)\n"
        "from PyQt5.QtGui import QIcon, QPixmap\n"
    )
    content = content.replace(anchor_qtwidgets, new_qtwidgets, 1)

    new_qfluent = "from qfluentwidgets import ComboBox, FluentIcon as FIF, LineEdit, PrimaryPushButton, PushButton\n"
    content = content.replace(anchor_qfluent, new_qfluent, 1)

    new_files_list = (
        "        self.files_list = QListWidget(self)\n"
        "        self.files_list.setViewMode(QListView.IconMode)\n"
        "        self.files_list.setIconSize(QSize(96, 96))\n"
        "        self.files_list.setGridSize(QSize(108, 128))\n"
        "        self.files_list.setResizeMode(QListView.Adjust)\n"
        "        self.files_list.setWrapping(True)\n"
        "        self.files_list.setSpacing(6)\n"
        "        self.files_list.setMaximumHeight(px(140))\n"
        "        right.addWidget(self.files_list)\n"
    )
    content = content.replace(anchor_files_list, new_files_list, 1)

    new_add_file = (
        "    @staticmethod\n"
        "    def _file_display_name(path):\n"
        "        value = str(path)\n"
        "        if value.startswith(('http://', 'https://')):\n"
        "            name = Path(value.split('?', 1)[0]).name\n"
        "            return name or value\n"
        "        return Path(value).name\n"
        "\n"
        "    def _file_icon(self, path):\n"
        "        value = str(path)\n"
        "        if value.startswith(('http://', 'https://')):\n"
        "            return FIF.LINK.icon()\n"
        "        suffix = Path(value).suffix.lower()\n"
        "        if suffix in _EXT['video']:\n"
        "            try:\n"
        "                frame = Path(tempfile.mkstemp(prefix='reverse-thumb-', suffix='.jpg')[1])\n"
        "            except OSError:\n"
        "                return FIF.VIDEO.icon()\n"
        "            try:\n"
        "                if extract_frame(value, 0, frame):\n"
        "                    pixmap = QPixmap(str(frame))\n"
        "                    if not pixmap.isNull():\n"
        "                        return QIcon(pixmap)\n"
        "            finally:\n"
        "                try:\n"
        "                    frame.unlink()\n"
        "                except OSError:\n"
        "                    pass\n"
        "            return FIF.VIDEO.icon()\n"
        "        pixmap = QPixmap(value)\n"
        "        if not pixmap.isNull():\n"
        "            return QIcon(pixmap)\n"
        "        return FIF.PHOTO.icon()\n"
        "\n"
        "    def _add_file(self, path):\n"
        "        if len(self._files) >= 8:\n"
        "            self.status_label.setText(tr('\u6700\u591a\u6dfb\u52a0 8 \u4e2a\u6587\u4ef6'))\n"
        "            return\n"
        "        if path in self._files:\n"
        "            return\n"
        "        self._files.append(path)\n"
        "        item = QListWidgetItem(self._file_display_name(path))\n"
        "        item.setIcon(self._file_icon(path))\n"
        "        item.setTextAlignment(Qt.AlignHCenter | Qt.AlignBottom)\n"
        "        self.files_list.addItem(item)\n"
        "        self.status_label.setText(tr('\u5df2\u6dfb\u52a0 {count}/8').format(count=len(self._files)))\n"
    )
    content = content.replace(anchor_add_file, new_add_file, 1)

    with io.open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    print("OK")
