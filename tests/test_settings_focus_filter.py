"""Regression coverage for settings ComboBox focus filtering."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt5.QtCore import QEvent
from PyQt5.QtWidgets import QApplication, QWidget
from qfluentwidgets import ComboBox

from ui.pages.settings_page import _SettingsFocusSourceFilter


def test_focus_filter_only_binds_registered_combo_boxes():
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    combo = ComboBox(page)
    popup_like_widget = QWidget(page)
    focus_filter = _SettingsFocusSourceFilter(page)
    focus_filter.register(combo)

    # The filter is installed on the page as well as its registered combos.
    # Clicking the page or a popup-menu object must never treat that object as
    # a ComboBox with a dropMenu attribute.
    focus_filter._bind_popup(page)
    focus_filter._bind_popup(popup_like_widget)

    scheduled = []
    focus_filter._bind_popup = scheduled.append
    for watched in (page, popup_like_widget):
        focus_filter.eventFilter(watched, QEvent(QEvent.MouseButtonPress))
        focus_filter.eventFilter(watched, QEvent(QEvent.MouseButtonRelease))
    app.processEvents()
    assert scheduled == []

    # Real ComboBox mouse events still schedule popup discovery.
    focus_filter.eventFilter(combo, QEvent(QEvent.MouseButtonPress))
    focus_filter.eventFilter(combo, QEvent(QEvent.MouseButtonRelease))
    app.processEvents()
    assert scheduled and all(widget is combo for widget in scheduled)

    page.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
