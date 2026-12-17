"""UI 探针门禁的多主题编排：解析、隔离配置、主题回显校验与汇总判定。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts import ui_probe_gate as gate

PAGES = ('workspace', 'image_generation', 'video_creation', 'replica',
         'media_reverse', 'ecommerce', 'history', 'settings')

FAKE_RUNTIME_PROBE = r'''
import argparse, json, os, sys
from pathlib import Path
ap = argparse.ArgumentParser()
for name in ('--project-root', '--module', '--class-name', '--output-dir',
             '--scales', '--pages', '--viewports'):
    ap.add_argument(name, default='')
args, _ = ap.parse_known_args()
out = Path(args.output_dir)
out.mkdir(parents=True, exist_ok=True)
cfg = json.loads((Path(os.environ['YANLIN_CONFIG_DIR']) / 'config.json').read_text(encoding='utf-8'))
requested = cfg['appearance']['theme']
side = json.loads((Path(__file__).parent / 'fake_behavior.json').read_text(encoding='utf-8'))
beh = side.get(requested, {})
reported = beh.get('reported_theme', requested)
issues = int(beh.get('issues', 0))
scales = [float(x) for x in args.scales.split(',') if x.strip()]
pages = list(%r) if args.pages == 'all' else [p for p in args.pages.split(',') if p]
viewports = []
for page in pages:
    for vp in ('1180x760', '1366x768', '1600x900'):
        viewports.append({'viewport': vp, 'page': page, 'issues_count': issues,
                          'contrast_pairs_checked': 10, 'contrast_issues_count': 0})
report = {'theme': reported, 'scale': scales[0], 'pages': pages,
          'viewports_tested': viewports, 'issues_total': issues * len(viewports),
          'ok': issues == 0}
(out / 'qt-geometry-report.json').write_text(json.dumps(report), encoding='utf-8')
sys.exit(0 if issues == 0 else 1)
''' % (PAGES,)

FAKE_STATE_PROBE = r'''
import argparse, json, os, sys
from pathlib import Path
ap = argparse.ArgumentParser()
for name in ('--project-root', '--module', '--class-name', '--states', '--output-dir'):
    ap.add_argument(name, default='')
args, _ = ap.parse_known_args()
out = Path(args.output_dir)
out.mkdir(parents=True, exist_ok=True)
cfg = json.loads((Path(os.environ['YANLIN_CONFIG_DIR']) / 'config.json').read_text(encoding='utf-8'))
requested = cfg['appearance']['theme']
side = json.loads((Path(__file__).parent / 'fake_behavior.json').read_text(encoding='utf-8'))
beh = side.get(requested, {})
issues = int(beh.get('state_issues', 0))
states = {}
for name in ('collapsed', 'expanded'):
    states[name] = {'expanded': name == 'expanded',
                    'sidebar_width': 240 if name == 'expanded' else 64,
                    'width_assert': True, 'issues_total': 0,
                    'viewports': [{'viewport': '1180x760', 'issues_count': issues,
                                   'contrast_issues_count': 0}]}
report = {'states': states,
          'totals': {'issues': issues, 'width_assert_failures': 0, 'contrast_issues': 0},
          'ok': issues == 0}
if 'state_reported_theme' in beh:
    if beh['state_reported_theme'] is not None:
        report['theme'] = beh['state_reported_theme']
else:
    report['theme'] = requested
(out / 'qt-state-report.json').write_text(json.dumps(report), encoding='utf-8')
'''


class ProbeGateThemeTests(unittest.TestCase):
    def test_requested_themes_parsing(self):
        self.assertEqual(gate._requested_themes('light,dark'), ['light', 'dark'])
        self.assertEqual(gate._requested_themes(' light '), ['light'])
        self.assertEqual(gate._requested_themes('dark,light,dark'), ['dark', 'light'])
        for bad in ('', '  ', 'sepia', 'light,sepia'):
            with self.subTest(bad=bad):
                self.assertIsNone(gate._requested_themes(bad))

    def test_isolate_config_dir_writes_fixed_theme_and_migration_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'cfg'
            path.mkdir()
            (path / 'config.json').write_text('{"appearance": {"theme": "auto"}}', encoding='utf-8')
            gate._isolate_config_dir(path, 'dark')
            data = json.loads((path / 'config.json').read_text(encoding='utf-8'))
            self.assertEqual(data['appearance']['theme'], 'dark')
            # 预置 r10 迁移标志，否则 ConfigManager 会把显式 dark 改回 auto。
            self.assertTrue(data['migrations']['r10_theme_auto'])
            self.assertTrue((path / 'models_cache.json').is_file())
            self.assertTrue((path / 'history.sqlite3').is_file())

    def _run_gate(self, behavior, themes=None, pages='all'):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        probe = base / 'qt_runtime_probe.py'
        probe.write_text(FAKE_RUNTIME_PROBE, encoding='utf-8')
        (base / 'qt_state_probe.py').write_text(FAKE_STATE_PROBE, encoding='utf-8')
        (base / 'fake_behavior.json').write_text(json.dumps(behavior), encoding='utf-8')
        out = base / 'out'
        cmd = [sys.executable, '-X', 'utf8', str(ROOT / 'scripts' / 'ui_probe_gate.py'),
               '--probe', str(probe), '--scales', '1', '--pages', pages, '--out', str(out)]
        if themes is not None:
            cmd += ['--themes', themes]
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen')
        result = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=120)
        return result, out

    def test_both_themes_pass_produces_separate_reports_and_total_pass(self):
        result, out = self._run_gate({})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('总判定: PASS', result.stdout)
        self.assertIn('主题 light: 1 档 × 3 视口 × 8 页（共 24 组）', result.stdout)
        self.assertIn('主题 dark: 1 档 × 3 视口 × 8 页（共 24 组）', result.stdout)
        self.assertIn('主题 dark 折叠态:', result.stdout)
        runs = list(out.glob('run-*'))
        self.assertEqual(len(runs), 1)
        light = json.loads((runs[0] / 'light' / 'qt-geometry-report.json').read_text(encoding='utf-8'))
        dark = json.loads((runs[0] / 'dark' / 'qt-geometry-report.json').read_text(encoding='utf-8'))
        self.assertEqual(light['theme'], 'light')
        self.assertEqual(dark['theme'], 'dark')
        light_cfg = json.loads((runs[0] / 'light' / 'isolated-config' / 'config.json').read_text(encoding='utf-8'))
        dark_cfg = json.loads((runs[0] / 'dark' / 'isolated-config' / 'config.json').read_text(encoding='utf-8'))
        self.assertEqual(light_cfg['appearance']['theme'], 'light')
        self.assertEqual(dark_cfg['appearance']['theme'], 'dark')

    def test_one_theme_failure_fails_total(self):
        result, _ = self._run_gate({'dark': {'issues': 2}})
        self.assertEqual(result.returncode, 1)
        self.assertIn('主题 light: 1 档 × 3 视口 × 8 页（共 24 组）：几何 0、对比度 0（取样 240 对）  PASS',
                      result.stdout)
        self.assertIn('主题 dark: 1 档 × 3 视口 × 8 页（共 24 组）：几何 48', result.stdout)
        self.assertIn('总判定: FAIL', result.stdout)

    def test_theme_echo_mismatch_fails_even_with_zero_issues(self):
        result, _ = self._run_gate({'dark': {'reported_theme': 'light'}})
        self.assertEqual(result.returncode, 1)
        self.assertIn("主题回显不符: 期望 dark，报告 'light'", result.stdout)
        self.assertIn('总判定: FAIL', result.stdout)

    def test_state_theme_echo_mismatch_or_missing_fails(self):
        mismatch, _ = self._run_gate({'dark': {'state_reported_theme': 'light'}})
        self.assertEqual(mismatch.returncode, 1, mismatch.stdout + mismatch.stderr)
        self.assertIn('主题 dark 折叠态:', mismatch.stdout)
        self.assertIn("主题回显不符: 期望 dark，报告 'light'", mismatch.stdout)
        self.assertIn('总判定: FAIL', mismatch.stdout)

        missing, _ = self._run_gate({'dark': {'state_reported_theme': None}})
        self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
        self.assertIn("主题回显不符: 期望 dark，报告 '(缺失)'", missing.stdout)
        self.assertIn('总判定: FAIL', missing.stdout)

    def test_light_only_theme_is_compatible_and_skips_dark(self):
        result, out = self._run_gate({'dark': {'issues': 5}}, themes='light')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('主题 light:', result.stdout)
        self.assertNotIn('主题 dark:', result.stdout)
        self.assertIn('总判定: PASS', result.stdout)
        runs = list(out.glob('run-*'))
        self.assertTrue((runs[0] / 'light' / 'qt-geometry-report.json').is_file())
        self.assertFalse((runs[0] / 'dark').exists())

    def test_unknown_theme_is_rejected(self):
        result, _ = self._run_gate({}, themes='sepia')
        self.assertEqual(result.returncode, 1)
        self.assertIn('主题参数非法或为空', result.stdout)
        self.assertIn('总判定: FAIL', result.stdout)


if __name__ == '__main__':
    unittest.main()
