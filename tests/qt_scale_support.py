"""Explicit teardown and layout settling for shared-QApplication tests."""
from PyQt5 import sip
from PyQt5.QtCore import QCoreApplication, QElapsedTimer, QEvent, QEventLoop
from PyQt5.QtWidgets import QLayout

from ui import tokens
from ui.responsive import CoalescedCall


def reset_interface_scaling(app):
    # A resize-drag test can leave this application flag set while its
    # top-level window is being torn down.  Clear it with the shared scaler so
    # later UI fixtures do not inherit the suspended-resize state.
    app.setProperty('interactiveWindowResize', False)
    scaler = getattr(app, '_interface_scaler', None)
    if scaler is not None and not sip.isdeleted(scaler):
        scaler.dispose()
    tokens.set_interface_scale(1.0)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents(QEventLoop.AllEvents, 50)


def flush_layout(app, root):
    previous = None
    deadline = QElapsedTimer()
    deadline.start()
    # Establish hidden fixture geometry once. Re-activating every hidden page
    # on each poll can post fresh LayoutRequests and keep restarting its
    # coalesced timer, so the helper itself prevents the tree from settling.
    for layout in root.findChildren(QLayout):
        layout.activate()
    # processEvents may return immediately; wait for the idle predicate instead
    # of exhausting a fixed number of turns before delayed layout events run.
    while deadline.elapsed() < 15000:
        app.processEvents(QEventLoop.AllEvents, 50)
        scaler = getattr(app, '_interface_scaler', None)
        if scaler is not None and scaler.pending:
            scaler._refresh_pending()
        calls = root.findChildren(CoalescedCall)
        layouts = root.findChildren(QLayout)
        geometry = tuple((layout.geometry().getRect(), getattr(layout, 'columns', None)) for layout in layouts)
        # The scaler is application-wide, while this helper verifies one root.
        # Unrelated top-level controls from another fixture can schedule polish
        # without changing any geometry owned by the root under test.
        scale_pending = scaler is not None and any(
            not sip.isdeleted(widget) and (widget is root or root.isAncestorOf(widget))
            for widget in scaler.pending)
        calls_pending = any(call.pending or call.timer.isActive() or call._guard_timer.isActive()
                            for call in calls)
        # MainWindow applies its window-fit scale after the resize debounce.
        # Stable page geometry before that timer fires is only an intermediate
        # frame, including when the caller is settling a nested page widget.
        resize_timer = getattr(root.window(), '_auto_scale_resize', None)
        resize_pending = (resize_timer is not None and not sip.isdeleted(resize_timer)
                          and resize_timer.isActive())
        if geometry == previous and not scale_pending and not calls_pending and not resize_pending:
            return
        previous = geometry
    active_calls = [f'{type(call.parent()).__name__}:{call.parent().objectName()}'
                    for call in calls
                    if call.pending or call.timer.isActive() or call._guard_timer.isActive()]
    pending_widgets = [f'{type(widget).__name__}:{widget.objectName()}'
                       for widget in (scaler.pending if scaler is not None else ())
                       if not sip.isdeleted(widget)
                       and (widget is root or root.isAncestorOf(widget))]
    raise AssertionError(
        'layout did not settle after explicit flushes '
        f'(root={root.objectName()}, calls={active_calls}, scale={pending_widgets}, '
        f'resize={resize_pending})')
