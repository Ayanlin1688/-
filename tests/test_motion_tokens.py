"""v3.8.4 参考动效 token 护栏（M1-M8）。

三层断言，对应执行令 §三 与 §五：

1. **参数齐**：八组每组都有 duration / easing（或 spring）/ stagger / hit 四个维度，
   缺一维即失败。原片里确实不存在的维度必须显式写 0，不允许留空。
2. **上限与换算**：微交互 ≤180ms、转场 ≤260ms、通知 ≤320ms；弹簧常数能换算成
   有限振幅/周期的 Qt 曲线（不允许出现 NaN 或无穷周期）。
3. **降级与集中**：``reduced_motion=True`` 时位移动画 0ms、淡入 ≤120ms；
   组件里引用的每个 ``m*`` 键都真实存在，``SHELL_MOTION`` 里也没有无主的 ``m*`` 键。
"""
import math
import re
import unittest
from pathlib import Path

from PyQt5.QtCore import QEasingCurve

from ui import motion_presets
from ui.motion import reduced_motion, set_reduced_motion
from ui.shell.tokens import MOTION_GROUPS, SHELL_MOTION

UI_ROOT = Path(__file__).resolve().parents[1] / 'ui'
# 这两个文件本身就是参数的「定义处 / 读取处」，不参与「消费方」统计。
DEFINITION_FILES = {'tokens.py', 'motion_presets.py'}

# 每组四个维度：(键后缀, 说明)。easing 允许用 spring 三元组替代。
FOUR_DIMENSIONS = (
    ('duration', '时长'),
    ('stagger', '交错'),
    ('hit', '命中反馈延迟'),
)


def _motion_keys():
    return [key for key in SHELL_MOTION if re.fullmatch(r'm[1-8]_.+', key)]


class MotionTokenShapeTests(unittest.TestCase):
    """八组的四个维度必须齐，且不允许用空值占位。"""

    def test_eight_groups_declared(self):
        self.assertEqual(list(MOTION_GROUPS), ['m%d' % i for i in range(1, 9)])

    def test_every_group_has_duration_stagger_and_hit(self):
        for group in MOTION_GROUPS:
            keys = [('duration', motion_presets.PRIMARY_DURATION[group])]
            keys += [('%s_%s' % (group, suffix), '%s_%s' % (group, suffix))
                     for suffix, _ in FOUR_DIMENSIONS[1:]]
            for label, key in keys:
                self.assertIn(key, SHELL_MOTION, '%s 缺 %s（%s）' % (group, label, key))
                self.assertIsInstance(SHELL_MOTION[key], (int, float), '%s 必须是数字' % key)
                self.assertGreaterEqual(SHELL_MOTION[key], 0, '%s 不允许为负' % key)

    def test_every_group_has_curve_or_spring(self):
        for group in MOTION_GROUPS:
            # 单段用 mX_easing；进出场两段（M4）用 mX_easing_in / mX_easing_out
            curves = [SHELL_MOTION[key] for key in
                      ('%s_easing' % group, '%s_easing_in' % group, '%s_easing_out' % group)
                      if key in SHELL_MOTION]
            spring = SHELL_MOTION.get('%s_spring' % group)
            self.assertTrue(curves or spring, '%s 既没有 easing 也没有 spring' % group)
            for curve in curves:
                self.assertIsInstance(curve, str)

    def test_spring_tuple_is_k_c_m(self):
        stiffness, damping, mass = SHELL_MOTION['m2_spring']
        self.assertGreater(stiffness, 0)
        self.assertGreater(damping, 0)
        self.assertGreater(mass, 0)

    def test_no_group_key_left_behind(self):
        """键名必须严格是 m<1-8>_<name>，防止写成 m0_ 或 m9_ 这类漏网。"""
        for key in _motion_keys():
            self.assertIn(key.split('_')[0], MOTION_GROUPS)


class MotionTokenLimitTests(unittest.TestCase):
    """时长上限：超限即退回，除非在 token 注释里写了理由（理由靠人工审，测试只管数）。"""

    def test_primary_duration_within_cap(self):
        for group, cap_name in motion_presets.GROUP_CAP.items():
            key = motion_presets.PRIMARY_DURATION[group]
            if cap_name == 'reference':
                # 无落点的组只登记参考组实测值，不参与 UI 上限校验；
                # 但它必须确实在 NO_LANDING 里，不能拿这个分类当「超限避难所」。
                self.assertIn(group, motion_presets.NO_LANDING,
                              '%s 被标为 reference 却不在 NO_LANDING 里' % group)
                continue
            cap = motion_presets.DURATION_CAPS[cap_name]
            self.assertLessEqual(SHELL_MOTION[key], cap,
                                 '%s=%sms 超过%s上限 %sms' % (key, SHELL_MOTION[key], cap_name, cap))

    def test_notice_dwell_matches_order(self):
        self.assertEqual(SHELL_MOTION['m4_dwell'], 2500)

    def test_loop_period_is_slow_enough_to_read_as_breathing(self):
        """循环周期不受「过渡」上限约束，但慢于 1s 才不会被读成闪烁（WCAG 2.3.1）。"""
        period = SHELL_MOTION[motion_presets.PRIMARY_DURATION['m6']]
        self.assertGreaterEqual(period, motion_presets.LOOP_MIN)
        self.assertLessEqual(period, motion_presets.DURATION_CAPS['loop'])

    def test_notice_enter_exit_within_notice_cap(self):
        self.assertLessEqual(SHELL_MOTION['m4_enter'], 320)
        self.assertLessEqual(SHELL_MOTION['m4_exit'], 320)
        # 退出必须比入场快，否则「关掉提示」会显得拖沓
        self.assertLess(SHELL_MOTION['m4_exit'], SHELL_MOTION['m4_enter'])

    def test_stagger_ranges(self):
        # M1 的 40-60ms 是执行令写死的区间；M7 的 20ms 是选项逐条淡入
        self.assertGreaterEqual(SHELL_MOTION['m1_stagger'], 40)
        self.assertLessEqual(SHELL_MOTION['m1_stagger'], 60)
        self.assertEqual(SHELL_MOTION['m7_stagger'], 20)


class MotionCurveTests(unittest.TestCase):
    """弹簧常数 → Qt 曲线：换算必须是解析解，不允许 NaN / 无穷。"""

    def test_spring_conversion_is_analytic(self):
        overshoot, period = motion_presets.spring_curve(*SHELL_MOTION['m2_spring'])
        self.assertTrue(0.0 < overshoot < 0.2, '超调应在 0-20%%：%r' % overshoot)
        self.assertTrue(0.0 < period < 1.0, '周期应在 1s 内：%r' % period)
        # 与手算一致：k=380 c=25 m=1 → zeta≈0.641、超调≈7.2%、周期≈0.42s
        self.assertAlmostEqual(overshoot, 0.0724, places=3)
        self.assertAlmostEqual(period, 0.4202, places=3)

    def test_overdamped_spring_falls_back_to_cubic(self):
        overshoot, period = motion_presets.spring_curve(100, 100, 1.0)
        self.assertEqual(overshoot, 0.0)
        self.assertAlmostEqual(period, 2 * math.pi / 10.0, places=6)
        curve = motion_presets.spring_easing(100, 100, 1.0)
        self.assertEqual(curve.type(), QEasingCurve.OutCubic)

    def test_switch_curve_is_elastic_with_amplitude(self):
        curve = motion_presets.switch_curve()
        self.assertEqual(curve.type(), QEasingCurve.OutElastic)
        self.assertGreater(curve.amplitude(), 0.0)

    def test_invalid_spring_rejected(self):
        for args in ((0, 10, 1.0), (100, -1, 1.0), (100, 10, 0)):
            with self.assertRaises(ValueError):
                motion_presets.spring_curve(*args)

    def test_sync_curve_endpoints(self):
        curve = motion_presets.sync_curve()
        self.assertAlmostEqual(curve.valueForProgress(0.0), 0.0, places=6)
        self.assertAlmostEqual(curve.valueForProgress(1.0), 1.0, places=6)
        # 合成曲线应轻微 ease-out：中点略高于 0.5
        self.assertGreater(curve.valueForProgress(0.5), 0.5)

    def test_easing_names_all_resolve(self):
        for key in _motion_keys():
            if key.endswith('_easing'):
                motion_presets.easing(key)  # 拼错会 KeyError


class MotionReducedTests(unittest.TestCase):
    """减弱动效：位移 0ms，淡入 ≤120ms，且必须是「真的全静态」。"""

    def setUp(self):
        self._original = reduced_motion()
        set_reduced_motion(True)
        self.addCleanup(set_reduced_motion, self._original)

    def test_displacement_collapses_to_zero(self):
        for group in MOTION_GROUPS:
            self.assertEqual(motion_presets.group_duration(group), 0,
                             '%s 在减弱动效下仍有位移时长' % group)

    def test_fade_stays_within_120ms(self):
        for group in MOTION_GROUPS:
            key = motion_presets.PRIMARY_DURATION[group]
            self.assertLessEqual(motion_presets.fade(key), motion_presets.REDUCED_FADE)

    def test_fade_never_exceeds_base(self):
        for group in MOTION_GROUPS:
            key = motion_presets.PRIMARY_DURATION[group]
            self.assertLessEqual(motion_presets.fade(key), SHELL_MOTION[key])

    def test_reduced_flag_actually_takes_effect(self):
        self.assertTrue(reduced_motion())

    def test_unknown_key_raises_instead_of_defaulting(self):
        with self.assertRaises(KeyError):
            motion_presets.token('m9_not_exists')
        with self.assertRaises(KeyError):
            motion_presets.group_duration('m9')


class MotionCentralisationTests(unittest.TestCase):
    """参数集中：组件不许自带 m1..m8 的魔法数字，也不许引用不存在的键。"""

    @classmethod
    def setUpClass(cls):
        cls.sources = {}
        for path in UI_ROOT.rglob('*.py'):
            if path.name in DEFINITION_FILES:
                continue
            cls.sources[path] = path.read_text(encoding='utf-8', errors='replace')

    def test_referenced_keys_exist(self):
        pattern = re.compile(r"['\"](m[1-8]_[a-z_]+)['\"]")
        for path, text in self.sources.items():
            for key in pattern.findall(text):
                self.assertIn(key, SHELL_MOTION,
                              '%s 引用了不存在的动效参数 %s' % (path.name, key))

    def test_every_token_has_a_consumer(self):
        consumed = set()
        for text in self.sources.values():
            consumed.update(re.findall(r"['\"](m[1-8]_[a-z_]+)['\"]", text))
        # motion_presets 里按主时长键间接消费
        consumed.update(motion_presets.PRIMARY_DURATION.values())
        consumed.update('%s_easing' % group for group in MOTION_GROUPS)
        consumed.update({'m2_spring', 'm4_dwell'})
        unused = [key for key in _motion_keys() if key not in consumed]
        # 值为 0 的维度是「该组本来就没有这个维度」的显式声明，不需要消费方。
        unused = [key for key in unused if SHELL_MOTION[key] != 0]
        # 无落点的组允许留着不读；其余组出现无主参数即为「写了参数没人用」。
        unused = [key for key in unused if key.split('_')[0] not in motion_presets.NO_LANDING]
        self.assertEqual(unused, [], '存在无人读取的动效参数（无主代码）：%s' % unused)

    def test_no_landing_groups_are_really_unwired(self):
        """NO_LANDING 必须是真的没接线：一旦有人给 M8 写了实现，这条会先红，
        提醒把 m8 从 NO_LANDING 里摘掉并补上落点测试。"""
        for group in motion_presets.NO_LANDING:
            pattern = re.compile(r"['\"](%s_[a-z_]+)['\"]" % group)
            hits = [path.name for path, text in self.sources.items() if pattern.search(text)]
            self.assertEqual(hits, [], '%s 声明无落点却被引用了：%s' % (group, hits))

    def test_components_do_not_hardcode_group_durations(self):
        """组件里不得出现与 token 同值的裸数字（魔法数字回潮检测）。

        只检查「赋值给 m* 名字或直接当 duration 用」这一种最危险的形态：
        `setDuration(240)` 这类裸调用。取值来自 token 的写法不受影响。
        """
        hardcoded = {SHELL_MOTION[key] for key in _motion_keys()
                     if isinstance(SHELL_MOTION[key], int) and SHELL_MOTION[key] > 0}
        pattern = re.compile(r'setDuration\(\s*(\d+)\s*\)')
        for path, text in self.sources.items():
            for value in pattern.findall(text):
                self.assertNotIn(int(value), hardcoded,
                                 '%s 里 setDuration(%s) 与动效 token 同值，应改为读 SHELL_MOTION'
                                 % (path.name, value))


if __name__ == '__main__':
    unittest.main()
