"""v3.8.4 参考动效（M1-M8）的落地层：``SHELL_MOTION`` 里 m* 参数的**唯一读取点**。

设计约束（与 ``tests/test_motion_tokens.py`` 一一对应）：

* 组件里不允许出现 m1..m8 的字面时长/曲线/位移——一律经本模块取。
  这样「参数是否集中」是可测的：测试会校验组件引用的每个 ``m*`` 键都真实存在，
  且 ``SHELL_MOTION`` 里的每个 ``m*`` 键都有消费方（没有无主参数）。
* **减弱动效**分两类处理，不能混用（这是最容易做错的地方）：
  - 位移 / 缩放 / 循环 → :func:`duration` 返回 0，动画对象直接落终态；
  - 淡入 → :func:`fade` 返回 ``min(120, base)``，保留「有变化」的可感知性。
  ``reduced_motion()`` 除了用户开关，还会在拖动窗口时自动为真（``ui/motion.py:33``），
  所以这里不缓存结果，每次现取。
* 参考组只取参数不取代码：不引入任何 JS 运行时、不新增第三方依赖。
"""
from __future__ import annotations

import math
from functools import lru_cache

from PyQt5.QtCore import QEasingCurve

from .motion import reduced_motion
from .shell.tokens import MOTION_GROUPS, SHELL_MOTION

# 曲线名 → Qt 枚举。只登记 SHELL_MOTION 里实际用到的名字，拼错会在这里直接 KeyError。
EASING = {
    'OutCubic': QEasingCurve.OutCubic,
    'InCubic': QEasingCurve.InCubic,
    'InOutCubic': QEasingCurve.InOutCubic,
    'InOutQuad': QEasingCurve.InOutQuad,
    'InOutSine': QEasingCurve.InOutSine,
}

# 八组各自的「主时长」键，供测试做上限校验与降级校验。
PRIMARY_DURATION = {
    'm1': 'm1_duration',
    'm2': 'm2_duration',
    'm3': 'm3_charge',
    'm4': 'm4_enter',
    'm5': 'm5_duration',
    'm6': 'm6_period',
    'm7': 'm7_duration',
    'm8': 'm8_duration',
}

# 时长上限（执行令 §三.2）：微交互 / 转场 / 通知。
# ``loop`` 是循环周期，不是「一次过渡」，不受前三条约束——呼吸太快的循环本身就是
# 视觉噪音，所以反过来给它一个下限（见 tests/test_motion_tokens.py）。
DURATION_CAPS = {
    'micro': 180,
    'transition': 260,
    'notice': 320,
    'loop': 2000,
    'reference': 0,    # 无落点：只登记参考组实测值，不参与 UI 上限校验
}
GROUP_CAP = {
    'm1': 'transition',
    'm2': 'micro',
    'm3': 'micro',
    'm4': 'notice',
    'm5': 'micro',     # hover 属三态反馈，按微交互上限收敛（参考组实测 367ms）
    'm6': 'loop',      # 循环周期不是「一次过渡」
    'm7': 'micro',
    'm8': 'reference',  # 无落点，见 NO_LANDING
}
# 循环周期下限：慢于 1s 才不会读成「闪烁」。
LOOP_MIN = 1000

# 本期**没有落点**的组：全仓 0 个 QSlider / 自绘滑杆，界面缩放是 9 档离散 ComboBox
# （settings_page.py:2123），数值输入是 SpinBox。强行落地等于新造控件并破坏离散语义，
# 所以 M8 只登记参考组参数、不写实现——参数留着是为了下一期真做滑杆时不用重新考古。
NO_LANDING = ('m8',)

# 减弱动效下允许保留的最长淡入（执行令 §三.3）。
REDUCED_FADE = 120


def token(key):
    """取一个 m* 原始参数。拼错立刻 KeyError，不允许静默回落到默认值。"""
    if key not in SHELL_MOTION:
        raise KeyError('未知动效参数：%s' % key)
    return SHELL_MOTION[key]


def easing(key):
    """按参数名取 QEasingCurve。``m6_easing`` 是自定义曲线，见 :func:`sync_curve`。"""
    name = token(key)
    if name == 'SyncRamp':
        return sync_curve()
    return QEasingCurve(EASING[name])


def duration(key):
    """位移 / 缩放 / 循环类时长：减弱动效时归零。"""
    return 0 if reduced_motion() else int(token(key))


def fade(key):
    """淡入类时长：减弱动效时保留不超过 120ms 的淡入，而不是全黑硬切。"""
    base = int(token(key))
    return min(REDUCED_FADE, base) if reduced_motion() else base


def spring_curve(stiffness, damping, mass=1.0):
    """线性弹簧 (k, c, m) → Qt 弹性曲线的 (amplitude, period)，单位为秒。

    Qt 没有真正的弹簧积分器，``OutElastic`` 用振幅与周期两个参数近似。
    这里按欠阻尼二阶系统的解析解换算：

    * ``w0 = sqrt(k/m)``，``zeta = c / (2*sqrt(k*m))``
    * 阻尼振荡周期 ``period = 2*pi / (w0*sqrt(1-zeta^2))``
    * 首个超调量 ``exp(-pi*zeta/sqrt(1-zeta^2))``

    过阻尼（zeta >= 1）时没有超调，退回 ``OutCubic``（amplitude 0）。
    """
    if stiffness <= 0 or mass <= 0 or damping < 0:
        raise ValueError('弹簧参数非法：k=%r c=%r m=%r' % (stiffness, damping, mass))
    w0 = math.sqrt(stiffness / mass)
    zeta = damping / (2.0 * math.sqrt(stiffness * mass))
    if zeta >= 1.0:
        return 0.0, 2.0 * math.pi / w0
    wd = w0 * math.sqrt(1.0 - zeta * zeta)
    period = 2.0 * math.pi / wd
    overshoot = math.exp(-math.pi * zeta / math.sqrt(1.0 - zeta * zeta))
    return overshoot, period


def spring_easing(stiffness, damping, mass=1.0):
    """把弹簧常数直接变成可用的 QEasingCurve（振幅 >0 时用 OutElastic）。"""
    overshoot, period = spring_curve(stiffness, damping, mass)
    if overshoot <= 0.001:
        return QEasingCurve(QEasingCurve.OutCubic)
    curve = QEasingCurve(QEasingCurve.OutElastic)
    curve.setAmplitude(overshoot)
    curve.setPeriod(period)
    return curve


def switch_curve():
    """M2 开关滑块：读 ``m2_spring`` 的三元组。"""
    stiffness, damping, mass = token('m2_spring')
    return spring_easing(stiffness, damping, mass)


# Qt 全局最多登记 10 个不同的自定义 easing 函数；每次 setCustomType 传一个新
# lambda 都会占用一个槽位，多个进度条 / 多次测试后就会抛
# "a maximum of 10 different easing functions are supported"。
# 因此自定义函数必须在模块级定义一次，曲线模板只构造一次后返回副本。
_SYNC_TAIL = 1.0 - math.exp(-3.6)


def _sync_value(x):
    return 0.74 * x + 0.26 * (1.0 - math.exp(-3.6 * x)) / _SYNC_TAIL


@lru_cache(maxsize=1)
def _sync_curve_template():
    curve = QEasingCurve(QEasingCurve.Linear)
    curve.setCustomType(_sync_value)
    return curve


def sync_curve():
    """M6 的合成曲线：74% 线性 + 26% 归一化指数（参考组 source 原式）。

    ``f(x) = 0.74x + 0.26 * (1 - e^(-3.6x)) / (1 - e^(-3.6))``

    每次返回模板的副本，既避开 Qt 自定义函数槽位上限，也防止某个调用方改动
    period/amplitude 污染其他进度条。
    """
    return QEasingCurve(_sync_curve_template())


def group_duration(group):
    """某组的主时长（含降级）。测试与组件共用同一入口，避免两套口径。"""
    if group not in PRIMARY_DURATION:
        raise KeyError('未知动效分组：%s' % group)
    return duration(PRIMARY_DURATION[group])


def groups():
    """八组分组名（顺序与 SHELL_MOTION 注释一致）。"""
    return MOTION_GROUPS
