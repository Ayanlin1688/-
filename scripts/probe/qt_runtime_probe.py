"""Headless Qt Runtime Geometry, Clipping, Overlap, and Multi-Theme Contrast Probe."""
import argparse
import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def _srgb_channel(v):
    c = v / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(r, g, b):
    return 0.2126 * _srgb_channel(r) + 0.7152 * _srgb_channel(g) + 0.0722 * _srgb_channel(b)


def contrast_ratio(c1, c2):
    l1 = luminance(*c1)
    l2 = luminance(*c2)
    bright, dark = max(l1, l2), min(l1, l2)
    return round((bright + 0.05) / (dark + 0.05), 2)


def widget_label(w):
    cls = w.__class__.__name__
    obj = w.objectName() or ""
    txt = ""
    if hasattr(w, "text") and callable(w.text):
        try:
            txt = str(w.text()).strip().replace("\n", " ")[:32]
        except Exception:
            txt = ""
    elif hasattr(w, "windowTitle") and callable(w.windowTitle):
        try:
            txt = str(w.windowTitle()).strip()[:32]
        except Exception:
            txt = ""
    return f"{cls}(name='{obj}', text='{txt}')"


_BINDING = None


def qt_binding():
    """Return the Qt binding name the target project uses, probing PyQt5 first.

    PyQt5 is probed first because mixing bindings makes Qt reject every widget
    created by the other one ("Must construct a QApplication before a QWidget").
    """
    global _BINDING
    if _BINDING is not None:
        return _BINDING
    errors = []
    for binding in ("PyQt5", "PySide6"):
        try:
            importlib.import_module(f"{binding}.QtWidgets")
            _BINDING = binding
            return _BINDING
        except ImportError as exc:
            errors.append(f"{binding}: {exc}")
    raise RuntimeError(
        "no Qt binding importable by this interpreter — "
        + "; ".join(errors)
        + f" | interpreter={sys.executable} version={sys.version.split()[0]}"
        + " | run this probe with the target project's own interpreter (this project: PyQt5 on Python 3.12)"
    )


def qt_module(submodule):
    """Import ``<binding>.<submodule>`` for the detected binding (e.g. QtGui)."""
    return importlib.import_module(f"{qt_binding()}.{submodule}")


def qt_widgets():
    """Return the QtWidgets module of the binding the target project uses."""
    return qt_module("QtWidgets")


def color_hex(color):
    return "#{:02x}{:02x}{:02x}".format(color.red(), color.green(), color.blue())


def rgb_hex(rgb):
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _opaque(color):
    return color.alpha() >= 255


def effective_foreground(widget, QPalette):
    """Foreground actually used for text: the widget's role first, then fallbacks."""
    pal = widget.palette()
    role = None
    try:
        role = widget.foregroundRole()
    except Exception:
        role = None
    for candidate in (role, QPalette.WindowText, QPalette.ButtonText, QPalette.Text):
        if candidate is None:
            continue
        color = pal.color(candidate)
        if _opaque(color):
            return color
    return None


def effective_background(widget, QPalette):
    """Nearest opaque background walking up the parent chain.

    Transparent children (``alpha == 0``, common for labels drawn on a styled
    card) are skipped: the first ancestor whose palette Window colour is fully
    opaque is what the glyphs are actually composited over.
    """
    node = widget
    while node is not None:
        color = node.palette().color(QPalette.Window)
        if _opaque(color):
            return color, node
        node = node.parentWidget()
    return None, None


def _qss_suspect(widget):
    """True when a stylesheet upstream may override the palette colour.

    Kept as metadata only: a stylesheet ``color:``/``background:`` declaration
    makes the palette value advisory, so a reviewer can tell a real contrast
    defect from a stale-palette artifact.
    """
    node = widget
    depth = 0
    while node is not None and depth < 6:
        sheet = ""
        try:
            sheet = node.styleSheet() or ""
        except Exception:
            sheet = ""
        low = sheet.lower()
        if "color:" in low or "background" in low:
            return True
        node = node.parentWidget()
        depth += 1
    return False


def _custom_painted(widget, QWidget):
    """True when the class paints itself instead of using the style's text path.

    Custom ``paintEvent`` widgets (status dots, chips) often carry a glyph in
    ``text()`` that is never drawn as text; flagging them keeps a reviewer from
    reading "body text" into a decorative dot.
    """
    return type(widget).paintEvent is not QWidget.paintEvent


INK_MIN_SHARE = 0.004      # 低于 0.4% 的像素算抗锯齿噪点，不能当墨水色
PREFILTER_RATIO = 5.0      # palette 比值 >= 5.0 才免像素复核（palette 常偏乐观，留余量）
SAMPLE_TOP_COLORS = 12

_DECORATIVE_HINTS = ("dot", "indicator", "badge", "glow", "breath")


def _padding_left(widget):
    """Left padding from the widget's own QSS: the icon sits before the text."""
    try:
        sheet = widget.styleSheet() or ""
    except Exception:
        return 0
    match = re.search(r"padding\s*:\s*([^;]+)", sheet)
    if not match:
        return 0
    parts = match.group(1).split()
    values = []
    for part in parts:
        digits = re.sub(r"[^0-9.]", "", part)
        try:
            values.append(float(digits or 0))
        except ValueError:
            return 0
    if len(values) == 4:
        return int(values[3])
    if len(values) == 2:
        return int(values[1])
    if len(values) == 1:
        return int(values[0])
    return 0


def _ink_band(widget, text):
    """Widget-local pixel columns that can hold glyphs (skips a leading icon)."""
    left = 0
    icon = getattr(widget, "icon", None)
    try:
        has_icon = bool(callable(icon) and not icon().isNull())
    except Exception:
        has_icon = False
    if has_icon:
        left = _padding_left(widget)
    try:
        text_w = qt_module("QtGui").QFontMetrics(widget.font()).horizontalAdvance(text)
    except Exception:
        text_w = widget.width()
    start = max(0, int(left))
    band_w = int(text_w + 4)
    # Centered / right-aligned labels (e.g. a hint under a CTA button) do not
    # start their glyphs at x=0. Sampling the left edge there only sees the
    # background gradient and mistakes its colour stops for ink -> false
    # low-contrast reports. Follow the widget's own horizontal alignment.
    alignment = getattr(widget, "alignment", None)
    if not has_icon and callable(alignment):
        try:
            flags = alignment()
            QtCore = qt_module("QtCore")
            if flags & QtCore.Qt.AlignHCenter:
                start = max(0, int((widget.width() - band_w) / 2))
            elif flags & QtCore.Qt.AlignRight:
                start = max(0, int(widget.width() - band_w))
        except Exception:
            pass
    end = min(widget.width(), start + band_w)
    return start, max(start + 1, end)


def _count_band(image, x0, x1, y0, y1):
    counts = {}
    opaque = 0
    total = 0
    for y in range(max(0, y0), min(image.height(), y1)):
        for x in range(max(0, x0), min(image.width(), x1)):
            total += 1
            px = image.pixel(x, y)
            if ((px >> 24) & 0xFF) < 200:
                continue
            opaque += 1
            rgb = ((px >> 16) & 0xFF, (px >> 8) & 0xFF, px & 0xFF)
            counts[rgb] = counts.get(rgb, 0) + 1
    return counts, opaque, total


def _pick_colors_bucketed(counts, total, source):
    """Gradient-aware fallback: merge near colours into 4-bit/channel buckets."""
    buckets = {}
    for (r, g, b), n in counts.items():
        key = (r >> 4, g >> 4, b >> 4)
        acc = buckets.setdefault(key, [0, 0, 0, 0])
        acc[0] += n
        acc[1] += r * n
        acc[2] += g * n
        acc[3] += b * n
    stats = []
    for n, sr, sg, sb in buckets.values():
        stats.append((n, (int(round(sr / n)), int(round(sg / n)), int(round(sb / n)))))
    stats.sort(key=lambda item: item[0], reverse=True)
    if not stats:
        return None
    bg_n, bg = stats[0]
    ink, ink_share, ink_ratio = None, 0.0, 0.0
    for n, rgb in stats[1:]:
        share = n / float(total)
        if share < INK_MIN_SHARE:
            continue
        value = contrast_ratio(rgb, bg)
        if ink is None or value > ink_ratio:
            ink, ink_share, ink_ratio = rgb, share, value
    if ink is None:
        return None
    return {
        "background": rgb_hex(bg),
        "background_share": round(bg_n / float(total), 3),
        "background_source": source + ":bucketed",
        "ink": rgb_hex(ink),
        "ink_share": round(ink_share, 3),
        "ratio": ink_ratio,
        "sampled_px": total,
        "top_colors": [{"hex": rgb_hex(rgb), "share": round(n / float(total), 3)}
                       for n, rgb in stats[:4]],
    }


def _pick_colors(counts, source):
    """bg = 主色；ink = 其余高频色里与背景对比度最大者（占比 < 0.4% 视为噪点）。"""
    if not counts:
        return None
    total = sum(counts.values())
    ordered = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:SAMPLE_TOP_COLORS]
    bg, bg_n = ordered[0]
    # 渐变/高变化背景（主色占比很低，精确色被大量近似色平分）会让渐变自身的
    # 色差排进「墨水」候选，把渐变卡片上的白字误报成低对比。此时改用分桶统计
    # 合并抗锯齿与渐变色阶，再按桶均色选墨水；平底区域仍走原精确直方图。
    if bg_n / float(total) < 0.10 and len(counts) > SAMPLE_TOP_COLORS:
        bucketed = _pick_colors_bucketed(counts, total, source)
        if bucketed is not None:
            return bucketed
    ink, ink_share, ink_ratio = None, 0.0, 0.0
    for rgb, n in ordered[1:]:
        share = n / total
        if share < INK_MIN_SHARE:
            continue
        value = contrast_ratio(rgb, bg)
        if ink is None or value > ink_ratio:
            ink, ink_share, ink_ratio = rgb, share, value
    if ink is None:
        return None
    return {
        "background": rgb_hex(bg),
        "background_share": round(bg_n / total, 3),
        "background_source": source,
        "ink": rgb_hex(ink),
        "ink_share": round(ink_share, 3),
        "ratio": ink_ratio,
        "sampled_px": total,
        "top_colors": [{"hex": rgb_hex(c), "share": round(n / total, 3)} for c, n in ordered[:4]],
    }


def sample_widget_colors(widget, text, window, window_image):
    """Derive (bg, ink) from real painted pixels.

    Two traps this avoids:

    * ``widget.palette()`` is not the painted colour — this project styles through
      ``ui/theme.py`` QSS, so the palette reports the app ink (#16233b) for a
      white-on-blue button.
    * ``widget.grab()`` on a ``background:transparent`` label returns transparent
      black, so the "background" it reports is really the glyph colour; and the
      window composite is wrong for a widget that is clipped by a scroll viewport.
      So: a widget that paints its own opaque background is measured from its own
      grab (position independent), a transparent one is measured where it sits in
      the window composite.

    The icon band is excluded either way: a white folder glyph inside a button
    otherwise outranks the real label colour and reports a healthy 5.17 for text
    that is unreadable.
    """
    left, right = _ink_band(widget, text)
    QtGui = qt_module("QtGui")

    # 1) 自绘不透明背景（按钮、卡片）：控件自身渲染，和它在哪无关
    try:
        own = widget.grab().toImage().convertToFormat(QtGui.QImage.Format_ARGB32)
    except Exception:
        own = None
    if own is not None and own.width() > 0 and own.height() > 0:
        counts, opaque, total = _count_band(own, left, right, 0, own.height())
        if total and opaque / float(total) >= 0.9:
            picked = _pick_colors(counts, "widget-grab")
            if picked is not None:
                picked["ink_band"] = [left, right]
                return picked

    # 2) 透明背景（正文标签）：取窗口合成图里它所在位置的底色
    if window_image is None or window is None:
        return None
    img_w, img_h = window_image.width(), window_image.height()
    try:
        origin = widget.mapTo(window, qt_module("QtCore").QPoint(0, 0))
    except Exception:
        return None
    scale = img_w / float(max(1, window.width()))
    x0 = int(origin.x() * scale) + int(left * scale)
    x1 = int(origin.x() * scale) + int(right * scale)
    y0 = int(origin.y() * scale)
    y1 = int((origin.y() + widget.height()) * scale)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    counts, _opaque, _total = _count_band(window_image, x0, x1, y0, y1)
    picked = _pick_colors(counts, "window-composite")
    if picked is not None:
        picked["ink_band"] = [x0, x1]
    return picked


def _is_decorative(widget, text, QWidget):
    """Custom-painted glyph carriers (status dots) carry no text semantics."""
    if not _custom_painted(widget, QWidget):
        return False
    cls = type(widget).__name__.lower()
    if any(hint in cls for hint in _DECORATIVE_HINTS):
        return True
    stripped = text.strip()
    return len(stripped) <= 2 and not any(ch.isalnum() for ch in stripped)


def inspect_contrast(window, viewport_w, viewport_h, QPalette=None):
    """WCAG contrast audit: palette screens candidates, pixels decide.

    Returns ``(pairs_checked, issues, decorative, unconfirmed)``.
    ``issues`` holds only pixel-confirmed text defects:
    ``ratio < 3.0`` high, ``3.0 <= ratio < 4.5`` medium.
    """
    QtWidgets = qt_widgets()
    if QPalette is None:
        QPalette = qt_module("QtGui").QPalette
    QLabel = QtWidgets.QLabel
    QAbstractButton = QtWidgets.QAbstractButton

    pairs = 0
    issues, decorative, unconfirmed = [], [], []
    # 一次窗口合成图，所有控件在同一张真实渲染图上取样。
    window_image = window.grab().toImage()
    for w in window.findChildren(QtWidgets.QWidget):
        if not w.isVisible():
            continue
        if not isinstance(w, (QLabel, QAbstractButton)):
            continue
        text = ""
        try:
            text = str(w.text() or "").strip()
        except Exception:
            text = ""
        if not text:
            continue
        fg = effective_foreground(w, QPalette)
        if fg is None:
            continue
        bg, bg_owner = effective_background(w, QPalette)
        if bg is None:
            continue
        pairs += 1
        palette_ratio = contrast_ratio(
            (fg.red(), fg.green(), fg.blue()),
            (bg.red(), bg.green(), bg.blue()),
        )
        if palette_ratio >= PREFILTER_RATIO:
            continue
        base = {
            "widget": widget_label(w),
            "text": text.replace("\n", " ")[:32],
            "palette_foreground": color_hex(fg),
            "palette_background": color_hex(bg),
            "background_from": widget_label(bg_owner) if bg_owner is not None else None,
            "palette_ratio": palette_ratio,
            "qss_may_override_palette": _qss_suspect(w),
            "custom_painted": _custom_painted(w, QtWidgets.QWidget),
            "viewport": f"{viewport_w}x{viewport_h}",
        }
        if _is_decorative(w, text, QtWidgets.QWidget):
            item = dict(base)
            item.update({
                "type": "decorative-non-text",
                "severity": "info",
                "reason": "custom-painted status glyph without text semantics",
            })
            decorative.append(item)
            continue
        sample = sample_widget_colors(w, text, window, window_image)
        if sample is None:
            item = dict(base)
            item.update({
                "type": "low-contrast-needs-pixel-confirmation",
                "severity": "info",
                "needs_pixel_confirmation": True,
                "reason": "grab() produced no ink pixel; palette value unverified",
            })
            unconfirmed.append(item)
            continue
        ratio = sample["ratio"]
        if ratio >= 4.5:
            continue
        critical = ratio < 3.0
        item = dict(base)
        item.update({
            "type": "low-contrast-critical" if critical else "low-contrast-body-text",
            "severity": "high" if critical else "medium",
            "foreground": sample["ink"],
            "background": sample["background"],
            "ink_share": sample["ink_share"],
            "ratio": ratio,
            "threshold": 3.0 if critical else 4.5,
            "pixel_confirmed": True,
            "ink_band": sample["ink_band"],
        })
        issues.append(item)
    return pairs, issues, decorative, unconfirmed


def inspect_window_geometry(window, viewport_w, viewport_h, screenshot_path=None):
    QtWidgets = qt_widgets()
    QAbstractButton = QtWidgets.QAbstractButton
    QComboBox = QtWidgets.QComboBox
    QLabel = QtWidgets.QLabel
    QLineEdit = QtWidgets.QLineEdit
    QTableView = QtWidgets.QTableView
    QTableWidget = QtWidgets.QTableWidget
    QWidget = QtWidgets.QWidget

    window.resize(viewport_w, viewport_h)
    window.show()
    app = QtWidgets.QApplication.instance()
    for _ in range(5):
        app.processEvents()

    if screenshot_path:
        pix = window.grab()
        Path(screenshot_path).parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(screenshot_path))

    win_rect = window.rect()
    issues = []
    checked_widgets = 0

    for w in window.findChildren(QWidget):
        if not w.isVisible():
            continue
        checked_widgets += 1
        geom = w.geometry()
        parent = w.parentWidget()
        p_rect = parent.rect() if parent else win_rect

        # 1. Zero-dimension visible widget
        if geom.width() <= 1 or geom.height() <= 1:
            if isinstance(w, (QAbstractButton, QLabel, QLineEdit, QComboBox, QTableView)):
                issues.append({
                    "type": "zero-size-visible-widget",
                    "severity": "high",
                    "widget": widget_label(w),
                    "geometry": [geom.x(), geom.y(), geom.width(), geom.height()],
                })
                continue

        # 2. Child overflowing parent horizontally or vertically
        if parent and (geom.right() > p_rect.width() + 6 or geom.bottom() > p_rect.height() + 6):
            if isinstance(w, (QAbstractButton, QLabel, QLineEdit, QComboBox, QTableView, QTableWidget)):
                issues.append({
                    "type": "parent-overflow-clipping",
                    "severity": "high",
                    "widget": widget_label(w),
                    "parent": widget_label(parent),
                    "widget_right_bottom": [geom.right(), geom.bottom()],
                    "parent_size": [p_rect.width(), p_rect.height()],
                })

        # 3. Text/button sizeHint truncation
        if isinstance(w, (QAbstractButton, QComboBox)):
            sh = w.sizeHint()
            if sh.width() > 0 and geom.width() + 4 < sh.width():
                issues.append({
                    "type": "button-or-combo-truncated",
                    "severity": "high",
                    "widget": widget_label(w),
                    "actual_width": geom.width(),
                    "required_size_hint_width": sh.width(),
                })
        elif isinstance(w, QLabel) and not w.wordWrap():
            txt = w.text().strip()
            if txt and len(txt) <= 40:
                sh = w.sizeHint()
                if sh.width() > 0 and geom.width() + 6 < sh.width():
                    issues.append({
                        "type": "single-line-label-truncated",
                        "severity": "medium",
                        "widget": widget_label(w),
                        "actual_width": geom.width(),
                        "required_size_hint_width": sh.width(),
                    })

        # 4. Table columns overflowing viewport
        if isinstance(w, (QTableWidget, QTableView)):
            model = w.model()
            col_count = model.columnCount() if model else 0
            total_col_w = sum(w.columnWidth(c) for c in range(col_count) if not w.isColumnHidden(c))
            vp_w = w.viewport().width()
            if col_count > 0 and total_col_w > vp_w + 8:
                hidden_or_clipped_cols = []
                running_x = 0
                for c in range(col_count):
                    if w.isColumnHidden(c):
                        continue
                    cw = w.columnWidth(c)
                    hdr = ""
                    try:
                        hdr = str(model.headerData(c, w.horizontalHeader().orientation()) or f"col_{c}")
                    except Exception:
                        hdr = f"col_{c}"
                    if running_x + cw > vp_w + 4:
                        hidden_or_clipped_cols.append({"col": c, "header": hdr, "col_width": cw, "ends_at": running_x + cw})
                    running_x += cw
                issues.append({
                    "type": "table-columns-clipped",
                    "severity": "critical",
                    "widget": widget_label(w),
                    "viewport_width": vp_w,
                    "total_columns_width": total_col_w,
                    "overflow_px": total_col_w - vp_w,
                    "clipped_columns": hidden_or_clipped_cols,
                })

    # 5. WCAG contrast for visible text: palette screens, real pixels decide
    contrast_pairs, contrast_issues, contrast_decorative, contrast_unconfirmed = inspect_contrast(
        window, viewport_w, viewport_h)

    return {
        "viewport": f"{viewport_w}x{viewport_h}",
        "actual_window_size": [window.width(), window.height()],
        "minimum_window_size": [window.minimumWidth(), window.minimumHeight()],
        "visible_widgets_checked": checked_widgets,
        "issues_count": len(issues),
        "issues": issues[:80],
        "contrast_pairs_checked": contrast_pairs,
        "contrast_issues_count": len(contrast_issues),
        "contrast_issues": contrast_issues[:80],
        "contrast_decorative_count": len(contrast_decorative),
        "contrast_decorative": contrast_decorative[:40],
        "contrast_unconfirmed_count": len(contrast_unconfirmed),
        "contrast_unconfirmed": contrast_unconfirmed[:40],
        "screenshot": str(screenshot_path) if screenshot_path else None,
    }


def _parse_scales(spec):
    scales = []
    for chunk in str(spec or "").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        value = float(chunk)
        if value <= 0:
            raise SystemExit(f"invalid scale {chunk!r}: must be > 0")
        if value not in scales:
            scales.append(value)
    return scales or [1.0]


def _parse_viewports(spec):
    viewports = []
    for chunk in str(spec or "").split(","):
        chunk = chunk.strip().lower()
        if not chunk:
            continue
        sep = "x" if "x" in chunk else "*"
        w, h = chunk.split(sep, 1)
        viewports.append((int(w), int(h)))
    return viewports or [(1180, 760), (1366, 768), (1600, 900)]


# Window attribute (property) holding each navigable page. The probe only
# touches the public ``switchTo`` entry point, same as a user clicking the nav.
PAGE_ATTRIBUTES = {
    "workspace": "workspace_page",
    "image_generation": "image_generation_page",
    "video_creation": "video_creation_page",
    "replica": "replica_page",
    "media_reverse": "media_reverse_page",
    "ecommerce": "ecommerce_page",
    "history": "history_page",
    "settings": "settings_page",
}


def _parse_pages(spec):
    """Parse ``--pages``: default workspace; ``all`` expands to every page."""
    names = []
    for chunk in str(spec or "workspace").split(","):
        name = chunk.strip().lower()
        if not name:
            continue
        if name == "all":
            for candidate in PAGE_ATTRIBUTES:
                if candidate not in names:
                    names.append(candidate)
            continue
        if name not in PAGE_ATTRIBUTES:
            raise SystemExit(
                "invalid page %r: expected 'all' or one of %s"
                % (chunk.strip(), ", ".join(PAGE_ATTRIBUTES))
            )
        if name not in names:
            names.append(name)
    return names or ["workspace"]


def _settle_after_switch(window, app, settle_ms=220):
    """Wait for lazy page build, the <=120ms page fade and queued layout."""
    import time

    deadline = time.monotonic() + settle_ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    QLayout = qt_module("QtWidgets").QLayout
    for layout in window.findChildren(QLayout):
        parent = layout.parentWidget()
        try:
            if parent is not None and parent.isVisible():
                layout.activate()
        except Exception:
            pass
    for _ in range(5):
        app.processEvents()


def _switch_page(window, name):
    attr = PAGE_ATTRIBUTES[name]
    if not hasattr(window, attr):
        raise SystemExit(
            "window %s has no page attribute %r" % (window.__class__.__name__, attr)
        )
    window.switchTo(getattr(window, attr))
    app = qt_widgets().QApplication.instance()
    _settle_after_switch(window, app)


def _detect_theme():
    """Return the actual UI theme of the running window ("light"/"dark").

    Read from the application material state (ui.materials) first, then fall
    back to the QApplication palette, so the report never merely echoes a
    requested theme when the window really rendered in the other one.
    """
    try:
        materials = importlib.import_module("ui.materials")
        is_light = getattr(materials, "is_light", None)
        if callable(is_light):
            return "light" if is_light() else "dark"
    except Exception:
        pass
    try:
        app = qt_widgets().QApplication.instance()
        if app is not None:
            return "light" if app.palette().window().color().lightness() >= 128 else "dark"
    except Exception:
        pass
    return ""


def _run_single_scale(module, class_name, out_dir, scale, viewports, pages=None):
    """Inspect one scale in this process. QT_SCALE_FACTOR must precede QApplication."""
    pages = list(pages or ["workspace"])
    os.environ["QT_SCALE_FACTOR"] = f"{scale:g}"
    QtWidgets = qt_widgets()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    mod = importlib.import_module(module)
    win = getattr(mod, class_name)()
    theme = _detect_theme()
    # Default single-page mode keeps the original startup-page path untouched
    # (no switchTo, same screenshot names, same timing).
    multi = pages != ["workspace"]
    results = []
    if multi:
        vw0, vh0 = viewports[0]
        win.resize(vw0, vh0)
        win.show()
        for _ in range(5):
            app.processEvents()
    for page_name in pages:
        if multi:
            _switch_page(win, page_name)
        for vw, vh in viewports:
            if multi:
                shot = out_dir / f"{page_name}_viewport_{vw}x{vh}.png"
            else:
                shot = out_dir / f"viewport_{vw}x{vh}.png"
            entry = inspect_window_geometry(win, vw, vh, shot)
            if multi:
                entry["page"] = page_name
            results.append(entry)
    return theme, results


def _run_scale_matrix(proj, module, class_name, out_dir, scales, viewports, viewports_spec,
                      pages_spec="workspace"):
    """One subprocess per scale: QT_SCALE_FACTOR is read once, at QApplication birth."""
    entries = []
    for scale in scales:
        sub_out = out_dir / f"scale-{scale:g}"
        cmd = [
            sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
            "--project-root", str(proj),
            "--module", module,
            "--class-name", class_name,
            "--output-dir", str(sub_out),
            "--scales", f"{scale:g}",
            "--viewports", viewports_spec,
            "--pages", pages_spec,
        ]
        env = dict(os.environ)
        env["QT_SCALE_FACTOR"] = f"{scale:g}"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(cmd, env=env, cwd=str(proj), capture_output=True, text=True)
        report_file = sub_out / "qt-geometry-report.json"
        if proc.returncode != 0 or not report_file.exists():
            tail = ((proc.stderr or "") + (proc.stdout or ""))[-800:]
            entries.append({"scale": scale, "ok": False, "issues_total": None,
                            "viewports": [], "error": f"exit={proc.returncode} {tail}"})
            continue
        child = json.loads(report_file.read_text(encoding="utf-8"))
        entries.append({
            "scale": scale,
            "theme": child.get("theme"),
            "ok": bool(child.get("ok", True)),
            "issues_total": sum(v.get("issues_count", 0) for v in child.get("viewports_tested", [])),
            "contrast_issues_total": sum(v.get("contrast_issues_count", 0) for v in child.get("viewports_tested", [])),
            "viewports": child.get("viewports_tested", []),
        })
    base = entries[0]["viewports"] if entries else []
    child_themes = {str(entry.get("theme") or "") for entry in entries}
    theme = next(iter(child_themes)) if len(child_themes) == 1 else ",".join(sorted(child_themes))
    return {
        "project_root": str(proj),
        "target": f"{module}:{class_name}",
        "theme": theme,
        # 兼容旧读法：viewports_tested 恒为第一档（默认 100%）的明细。
        "viewports_tested": base,
        "pages": _parse_pages(pages_spec),
        "scales": entries,
        "issues_total": sum(e.get("issues_total") or 0 for e in entries),
        "ok": all(e["ok"] for e in entries),
    }


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--module", required=True, help="Python module path, e.g. shell_qt.workbench")
    parser.add_argument("--class-name", required=True, help="Window class name, e.g. WorkbenchWindow")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--scales", default="1,1.25,1.5,1.75",
                        help="comma separated QT_SCALE_FACTOR values; >1 spawns one subprocess per scale")
    parser.add_argument("--viewports", default="1180x760,1366x768,1600x900")
    parser.add_argument("--pages", default="workspace",
                        help="comma separated page names switched via window.switchTo, "
                             "or 'all' for every page; default workspace")
    args = parser.parse_args()

    proj = Path(args.project_root).resolve()
    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    scales = _parse_scales(args.scales)
    viewports = _parse_viewports(args.viewports)
    pages = _parse_pages(args.pages)

    if len(scales) > 1:
        report = _run_scale_matrix(proj, args.module, args.class_name, out_dir,
                                   scales, viewports, args.viewports, args.pages)
    else:
        sys.path.insert(0, str(proj))
        theme, results = _run_single_scale(args.module, args.class_name, out_dir, scales[0],
                                           viewports, pages)
        report = {
            "project_root": str(proj),
            "target": f"{args.module}:{args.class_name}",
            "theme": theme,
            "scale": scales[0],
            "pages": pages,
            "viewports_tested": results,
            "issues_total": sum(r["issues_count"] for r in results),
            "ok": all(r["issues_count"] == 0 for r in results),
        }

    report_file = out_dir / "qt-geometry-report.json"
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report.get("ok") else 1)


if __name__ == "__main__":
    main()
