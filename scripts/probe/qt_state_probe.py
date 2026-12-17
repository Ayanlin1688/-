"""Headless Qt probe for *hidden* shell states (collapsed / expanded sidebar).

``qt_runtime_probe.py`` skips every widget that is not ``isVisible()``, so a
collapsed sidebar, an inactive tab page and a hidden flyout are all blind spots:
their labels can be 0 px wide or clipped and the geometry probe stays green.

This probe drives the real shell into a named state first (``ShellSideBar
.set_expanded``), then reuses the same inspector. It also asserts the state is
actually applied — ``sidebar.width() == sidebar.width_hint()`` — because a
probe that reports "0 issues" on a state it failed to enter is worse than no
probe at all.

Usage:
    python -X utf8 qt_state_probe.py \
        --project-root D:\\bendihua \
        --output-dir D:\\bendihua\\temp\\probe-states \
        --states collapsed,expanded
"""
import argparse
import importlib
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

DEFAULT_VIEWPORTS = ((1180, 760), (1366, 768), (1600, 900))
STATE_FLAGS = {"collapsed": False, "expanded": True}


def _parse_viewports(spec):
    viewports = []
    for chunk in str(spec or "").split(","):
        chunk = chunk.strip().lower()
        if not chunk:
            continue
        sep = "x" if "x" in chunk else "*"
        w, h = chunk.split(sep, 1)
        viewports.append((int(w), int(h)))
    return viewports or list(DEFAULT_VIEWPORTS)


def _parse_states(spec):
    states = []
    for chunk in str(spec or "").split(","):
        name = chunk.strip().lower()
        if not name:
            continue
        if name not in STATE_FLAGS:
            raise SystemExit(f"unknown state {name!r}; expected one of {sorted(STATE_FLAGS)}")
        if name not in states:
            states.append(name)
    return states or ["collapsed", "expanded"]


def _process_events(app, rounds=3):
    for _ in range(rounds):
        app.processEvents()


def _apply_state(sidebar, expanded, app):
    """Force the sidebar state; ``animate=False`` makes it land instantly."""
    try:
        sidebar.set_expanded(expanded, animate=False)
    except TypeError:
        sidebar.set_expanded(expanded)
    _process_events(app)
    # A QPropertyAnimation from an earlier resize could still be running.
    for attr in ("_width_min_anim", "_width_max_anim"):
        anim = getattr(sidebar, attr, None)
        if anim is not None:
            try:
                anim.stop()
            except Exception:
                pass
    _process_events(app)


def _disable_responsive_override(window):
    """Freeze the breakpoint controller for the duration of the probe.

    ``MainWindow._apply_responsive_window`` derives the sidebar state from the
    window width on every resize, so a forced state would be reverted mid-run
    (1180 px flips "expanded" back to "collapsed" — the sidebar ends at 240 px
    while width_hint() reports 64). Reassigning ``window._apply_responsive_window``
    alone is not enough: ``CoalescedCall`` captured that bound method when the
    window was built, so the controller still fires. Suspend the caller itself,
    and record the fact in the report instead of silently changing the numbers.
    """
    frozen = {"original": None, "calls": []}
    call = getattr(window, "_responsive_resize", None)
    if call is not None and hasattr(call, "suspend"):
        try:
            call.suspend()
            frozen["calls"].append(call)
        except Exception:
            pass
    original = getattr(window, "_apply_responsive_window", None)
    if original is not None:
        try:
            window._apply_responsive_window = lambda *a, **k: None
            frozen["original"] = original
        except Exception:
            pass
    if not frozen["calls"] and frozen["original"] is None:
        return None
    return frozen


def _restore_responsive_override(window, frozen):
    if not frozen:
        return
    for call in frozen.get("calls") or ():
        try:
            call.resume()
        except Exception:
            pass
    original = frozen.get("original")
    if original is not None:
        try:
            window._apply_responsive_window = original
        except Exception:
            pass


def probe(project_root, module_name, class_name, states, viewports, out_dir, sidebar_attr):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from qt_runtime_probe import _detect_theme, inspect_window_geometry, qt_widgets

    QtWidgets = qt_widgets()
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    sys.path.insert(0, str(project_root))
    window = getattr(importlib.import_module(module_name), class_name)()
    window.show()
    _process_events(app)
    theme = _detect_theme()

    sidebar = getattr(window, sidebar_attr, None)
    report = {
        "target": f"{module_name}:{class_name}",
        "theme": theme,
        "sidebar": {
            "attr": sidebar_attr,
            "found": sidebar is not None,
            "type": type(sidebar).__name__ if sidebar is not None else None,
            "width_hint_available": bool(sidebar is not None and hasattr(sidebar, "width_hint")),
        },
        "states": {},
    }
    if sidebar is None:
        report["error"] = f"{class_name} has no {sidebar_attr!r} attribute"
        return report, 2

    original_responsive = _disable_responsive_override(window)
    report["responsive_override_disabled"] = original_responsive is not None

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    totals = {"states": 0, "viewports": 0, "issues": 0, "contrast_issues": 0, "width_assert_failures": 0}

    try:
        for state in states:
            expanded = STATE_FLAGS[state]
            per_viewport = []
            for vw, vh in viewports:
                # Resize first: the resize event (and its responsive pass) must be
                # consumed before the state is forced, otherwise the pass would
                # fire while the inspector is walking the tree.
                window.resize(vw, vh)
                _process_events(app)
                _apply_state(sidebar, expanded, app)

                width = sidebar.width()
                hint = sidebar.width_hint() if hasattr(sidebar, "width_hint") else width
                width_ok = width == hint
                if not width_ok:
                    totals["width_assert_failures"] += 1

                shot = out_dir / state / f"viewport_{vw}x{vh}.png"
                result = inspect_window_geometry(window, vw, vh, shot)
                # The inspector resizes to the same size, but a stray event could
                # still move the sidebar: re-read after the walk for honest numbers.
                width_after = sidebar.width()
                totals["viewports"] += 1
                totals["issues"] += result["issues_count"]
                totals["contrast_issues"] += result.get("contrast_issues_count", 0)
                per_viewport.append({
                    "viewport": result["viewport"],
                    "sidebar_width": width,
                    "sidebar_width_hint": hint,
                    "sidebar_width_after_inspect": width_after,
                    "width_assert": "PASS" if width_ok else "FAIL",
                    "visible_widgets_checked": result["visible_widgets_checked"],
                    "issues_count": result["issues_count"],
                    "issues": result["issues"],
                    "contrast_pairs_checked": result.get("contrast_pairs_checked"),
                    "contrast_issues_count": result.get("contrast_issues_count"),
                    "contrast_issues": result.get("contrast_issues"),
                    "screenshot": result["screenshot"],
                })

            state_ok = all(v["width_assert"] == "PASS" for v in per_viewport)
            totals["states"] += 1
            report["states"][state] = {
                "expanded": expanded,
                "sidebar_width": per_viewport[0]["sidebar_width"],
                "sidebar_width_hint": per_viewport[0]["sidebar_width_hint"],
                "width_assert": "PASS" if state_ok else "FAIL",
                "issues_total": sum(v["issues_count"] for v in per_viewport),
                "viewports": per_viewport,
            }
    finally:
        _restore_responsive_override(window, original_responsive)

    report["totals"] = totals
    report["ok"] = totals["issues"] == 0 and totals["width_assert_failures"] == 0
    return report, 0 if report["ok"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-root", required=True)
    parser.add_argument("--module", default="ui.main_window")
    parser.add_argument("--class-name", default="MainWindow")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--states", default="collapsed,expanded",
                        help="comma separated: collapsed,expanded")
    parser.add_argument("--viewports", default="1180x760,1366x768,1600x900")
    parser.add_argument("--sidebar-attr", default="_shell_sidebar")
    args = parser.parse_args()

    report, code = probe(
        Path(args.project_root).resolve(),
        args.module,
        args.class_name,
        _parse_states(args.states),
        _parse_viewports(args.viewports),
        args.output_dir,
        args.sidebar_attr,
    )
    out = Path(args.output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "qt-state-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
