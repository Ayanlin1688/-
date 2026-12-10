"""整壳骨架专用度量 token。

设计数值全部来自 ``DESIGN_EXTRACT.md`` 的 R01-R18 与层级 token 表。
本模块只承载度量，**不承载颜色**——颜色一律由 ``ui.materials.palette()``
按当前主题实时取得，避免硬编码色值突破 test_design_tokens 的 160 预算。

既有 ``ui/tokens.py`` 的 SPACE/RADIUS/ICON/FONT/NAV_* 被测试精确冻结，
不得修改；本模块是新骨架的独立补充，与旧常量并存。
"""
from __future__ import annotations

from ..materials import SURFACE_FLOATING
from ..tokens import px

# 8px 基准间距栅格（R03）。
SHELL_SPACE = {
    'xxs': 4,
    'xs': 8,
    'sm': 12,
    'md': 16,
    'lg': 20,
    'xl': 24,
    'xxl': 32,
    'xxxl': 40,
}

# v3.8.5 R2 品牌/导航行度量：图标 18、chevron 16、紧凑行高 32、图标-文字 10、
# 折叠按钮热区 32。集中在此，避免折叠按钮与分组箭头各写一套尺寸。
# 注意：SHELL_WIDTH['nav_row']=40 是被测试冻结的路由行高，不在此覆盖。
SHELL_METRIC = {
    'nav_icon': 18,
    'chevron': 16,
    'chevron_hit': 32,
    'row': 32,
    'icon_text_gap': 10,
}

# 层级圆角（R02）：卡片 16、悬浮岛 20、控件 10、胶囊 10、子导航 12。
SHELL_RADIUS = {
    'control': 10,
    'capsule': 10,
    'subnav': 12,
    'card': 16,
    'glass': 16,
    'floating': SURFACE_FLOATING['radius'],  # 20
}

# 字号阶梯（R06）：display/title/subtitle/body/caption/overline，含行高倍率。
SHELL_FONT = {
    'display': (24, 32),
    'title': (18, 26),
    'subtitle': (15, 22),
    'body': (13, 20),
    'caption': (12, 18),
    'overline': (11, 16),
    # v3.8.9 F11：侧栏组标题专用字号。overline 11px 是拉丁小标，中文偏小；
    # 组标题独立取 12px / 行高 20 / 字重 600，不与 overline 复用。
    'group_header': (12, 20),
}

# 动效（R10/R14/R16-R18）：毫秒 + QEasingCurve 名称。
SHELL_MOTION = {
    'indicator': 240,     # 侧栏滑动胶囊（OutCubic）
    'sidebar': 260,       # 侧栏宽度与主内容重排（OutCubic）
    'hover': 120,         # 悬停提亮（OutCubic）
    'press': 100,         # 按压反馈（OutCubic）
    # R3 首帧叠影：切页从「整页交叉淡变」收敛为「单页淡入」，上限 120ms。
    # 180ms 的双快照叠画会让退出页与进入页在同一帧共存，抓帧可见二重残影/文字发灰；
    # 120ms 也正好是 reduced 档允许保留的最长淡入（见 motion_presets.REDUCED_FADE）。
    'page': 120,          # 页面淡变（OutCubic；仅进入页 opacity 0→1）
    'accordion': 180,     # 手风琴子项高度 / 透明度 / 箭头旋转（OutCubic）
    'flyout': 140,        # 折叠态浮层进出（透明度 + 轻微位移）
    'grace': 120,         # 触发器 ↔ 浮层鼠标移动宽限
    'reorder': 120,       # 拖拽让位动画
    'collapse': 180,      # 悬浮岛 56 ↔ 40 场景收缩
    'stagger': 40,        # 快捷操作交错展开间隔
    'reduced': 0,         # 减弱动效：位移归零
    'easing': 'OutCubic',

    # -----------------------------------------------------------------------
    # v3.8.4 参考动效 M1-M8（来源：xiaxia-motion-library，MIT，只取参数不取代码）
    #
    # 纪律（tests/test_motion_tokens.py 会逐条断言）：
    #   1. 八组每组至少四个维度：duration / easing（或 spring）/ stagger / hit。
    #      某一维在原片里确实不存在时写 0，并在注释里注明「该组无此维度」，
    #      不允许留空、不允许拿别的组的数字顶上。
    #   2. 参考组的实测值一律写在行尾注释里（`src=`），与落地值不同时两者都留，
    #      便于逐条核对「参数是否与 note/source 对得上」。
    #   3. 时长上限：微交互 ≤180ms、转场 ≤260ms、通知 ≤320ms。参考组超限时按上限收敛，
    #      收敛差额在注释里写明理由——不静默改数。
    #   4. 减弱动效（reduced_motion=True）时位移动画取 `reduced`(0)，只留 ≤120ms 淡入。
    #   5. 参数只在这里；组件里出现 m1..m8 的字面数字即为违规（见测试）。
    # -----------------------------------------------------------------------

    # M1 切页 / 弹窗进出场 —— 06-rm01-02 墨滴展开 + 06-rm01-03 横向拉开
    # 原片（bpm=126，1 beat≈476ms，L175）：四入口显隐 out=1-(1-t)^3（L101）、
    #   位移 pop=1-e^(-6.1t)·cos(8.8t)·(1-t)（L102，t≈0.30 超调约 +10%）；
    #   每段 0.83 beat≈395ms、入口交错 0.18 beat≈86ms（L794,796）。
    # 收敛：转场 ≤260ms → 240ms；交错执行令写死 40-60ms → 48ms
    #   （参考库 86ms 超出令区间，仅水滴层 0.095 beat≈45ms 落在区间内）。
    'm1_duration': 240,       # src: 0.83 beat≈395ms（旧注释「830」把 beat 误当 ms）
    'm1_easing': 'OutCubic',  # src: out=1-(1-t)^3（L101）；位移段 pop 阻尼曲线另计
    'm1_stagger': 48,         # src: 0.18 beat≈86ms（旧注释「180」把 beat 误当 ms）
    'm1_hit': 0,              # 按压脉冲当帧起（L750）；主形变前另有 0.25 beat≈119ms
    'm1_offset': 16,          # 展开位移 px；原片 7 设计单位（L796）等比放大

    # M2 设置开关 —— 25-switch-apple + 25-switch-glass
    # 原片：轨道 560x280 / 580x264，圆角均为高的一半（r/h=0.5）；滑块 236 高，占轨道 0.843。
    #       按下横向拉伸 easeOutCubic*52（苹果）/ *32（玻璃），整体缩 1.8%；
    #       松手用线性叠加弹簧 k=380 c=25 m=1（拇指）→ 固有周期 322ms、阻尼比 0.641。
    #       按压→吸合延迟：苹果 109/118/116ms、玻璃 134/133/131ms（demoEvents）。
    'm2_duration': 180,       # src=322（弹簧周期）；按微交互上限收敛，残余振幅 <11%
    'm2_spring': (380, 25, 1.0),   # k / c / m，src=25-switch-apple L183
    'm2_stagger': 0,          # 该组无此维度（单控件）
    'm2_hit': 120,            # src=109-134
    'm2_press_offset': 1,     # 按下蓄力位移 1px（令：1-2px）
    'm2_radius_ratio': 0.5,   # 轨道圆角/高，src=25-switch-apple L181

    # M3 主按钮蓄力 —— 21-diffuse-charge
    # 原片（60fps）：按下键面下沉 pressAt 559→569 帧=167ms（L230）；真正蓄力
    #   charge 560→700 帧=2333ms（L826）、满电保持 517ms、松手回落 731→746=250ms；
    #   曲线 ramp=smoothstep t²(3-2t)（L119/405-407），无弹簧、无 OutCubic。
    # 收敛：执行令写死「蓄力 ~120ms / 回弹 ~180ms」，与参考库 2333/250ms 差距极大，
    #   是刻意按桌面工具手感压缩；下沉 2px 为令 1-2px（原片是 10% 键高非 px）。
    'm3_charge': 120,         # 令=120ms；src: 下沉 167ms(L230)、蓄力 2333ms(L826)，非同一段
    'm3_release': 180,        # 令=180ms；src: 回落 250ms(L231)，源码无「183ms」
    'm3_easing': 'OutCubic',  # 收敛值；src: smoothstep t²(3-2t)（L119），Qt 用 OutCubic 近似
    'm3_stagger': 0,          # 该组无此维度
    'm3_hit': 0,              # 按下当帧下沉（L230）
    'm3_sink': 2,             # 下沉位移 px（令：1-2px；原片是 10% 按钮高）

    # M4 通知 —— 08-rm16-01 流体通知岛 + 17-ice-toast
    # 原片：入场 ramp 0.25s、出场 0.10s（快出慢进），smoothstep t²(3-2t)（17 L3）；
    #       胶囊→消息卡 r 43→31 实为「由大变小」（08 L284）；底座确认瞬间 +12% 放大
    #       （0.45s 正弦）；文字层晚于底形 383ms、纸卡 i×8 帧=133ms 交错。
    # 收敛：出/入 240/180ms 按通知 ≤320ms；令指定 ease-in 收尾（180>100 才看得出
    #   方向）；圆角 12→20、位移 24px、停留 2.5s 均为令指定，与参考库方向不同。
    'm4_enter': 240,          # src=250（17-ice-toast L7）；收敛到 240
    'm4_exit': 180,           # src=100（快出）；令改 ease-in 收 180 以看出方向
    'm4_easing_in': 'OutCubic',  # 收敛值；src: smoothstep t²(3-2t)（L3），Qt 用 OutCubic
    'm4_easing_out': 'InCubic',  # 令指定 ease-in；src 出场同为 smoothstep 反向
    'm4_stagger': 0,          # 令：单条无此维度；src 08 另有 133/383ms 交错（未取）
    'm4_hit': 0,              # 当帧起（08 f28 / toast B(52.5) 同帧）
    'm4_offset': 24,          # 位移 px（令）；src 08 L284 y 354→330 恰 24 设计单位
    'm4_dwell': 2500,         # 停留 ms（令）；17 无停留参数，note-08 另记 6s
    'm4_radius': (12, 20),    # 圆角 12→20（令）；src 08 为 43→31 由大变小，方向相反

    # M5 卡片 hover —— 23-card-tech
    # 原片：悬停标量驱动全部子效果，上升 22 帧=366.7ms、退出 24 帧=400ms，easeInOutCubic；
    #       抬升 18px、放大 1.016、橙光扫描线余弦往返 2327ms；颜色阈值 smoothstep(0.12,0.78)。
    'm5_duration': 180,       # src=367；hover 属三态反馈，按 ≤180ms 收敛
    'm5_easing': 'InOutCubic',  # src: easeInOutCubic（L59-62）
    'm5_stagger': 0,          # 该组无此维度（三卡各自独立触发）
    'm5_hit': 12,             # 见色延迟 12ms（项目换算）；src: smoothstep(0.12,0.78,L228) 是标量阈值非时间
    'm5_lift': 2,             # 抬升 px（令：2px；原片 18px 是 4:3 舞台）
    'm5_shadow': (8, 16),     # 阴影模糊 8→16（令）
    'm5_scan': 320,           # 高光单向扫描 ms（令；原片往返 2327ms 不适合桌面工具）

    # M6 进度呼吸 —— 21-diffuse-sync
    # 原片：进度不是缓动而是 74% 线性 + 26% 归一化指数；行程 144 帧 = 2400ms；
    #       光环三层同半径 86、alpha 0.09/0.2/0.95；径向 alpha 在 0.25r 处已掉到 61%。
    #       注意：源码里该组**没有循环呼吸**，period=23 的 damp 不作用于第 7 站。
    'm6_period': 1600,        # 不确定态呼吸周期（令 1.6s；原片无循环，此值为本项目设计值）
    'm6_easing': 'SyncRamp',  # src: 0.74x + 0.26(1-e^-3.6x)/(1-e^-3.6)（21-diffuse-charge L150 同源）
    'm6_stagger': 0,          # 该组无此维度
    'm6_hit': 0,              # 该组无此维度（时间轴驱动）
    'm6_travel': 2400,        # src=2400（144 帧）
    'm6_ring_radius': 86,     # src=21-diffuse-charge L272
    'm6_ring_alpha': (0.09, 0.2, 0.95),

    # M7 下拉 —— 18-mono-menu
    # 原片：黑色高亮块在行间滑动 0.12s，smoothstep；文字/对勾在块过半时二值切换。
    'm7_duration': 120,       # src=120
    'm7_easing': 'InOutQuad',  # src: ease = n*n*(3-2n)（18-mono-menu L3）
    'm7_stagger': 20,         # src=0（该组无此维度）；选项逐条淡入按令取 20ms
    'm7_hit': 60,             # src: smoothstep 半程 = 0.12*0.5

    # M8 滑尺 —— 07-rm09-02
    # 原片：主行程 90 帧=1500ms + 回落 26 帧=433ms，分段 smoothstep，关键帧 [0,1.025,1]；
    #       指针与刻度 1:1.0012 硬耦合（172 vs 172.2），无跟手阻尼。
    'm8_duration': 1500,      # src=1500
    'm8_settle': 433,         # src=433
    'm8_easing': 'InOutSine',  # 近似 src 的分段 smoothstep
    'm8_stagger': 0,          # 该组无此维度
    'm8_hit': 0,              # 接触当帧起波纹
    'm8_overshoot': 0.025,    # 超调 2.5%（src 关键帧 1.025）
    'm8_coupling': 1.0012,    # 指针:刻度 耦合比（src 172 / 172.2）
}

# 八组动效的分组索引：test_motion_tokens 用它校验「每组四个维度都在」。
MOTION_GROUPS = ('m1', 'm2', 'm3', 'm4', 'm5', 'm6', 'm7', 'm8')


# 侧栏双态宽度与热区（R01/R07），复用 ui.tokens 冻结常量以免两处漂移。
from ..tokens import NAV_COLLAPSED_WIDTH, NAV_EXPAND_WIDTH  # noqa: E402

SHELL_WIDTH = {
    'collapsed': NAV_COLLAPSED_WIDTH,   # 64
    'expanded': NAV_EXPAND_WIDTH,       # 240
    'titlebar': 40,    # W2：内容区头部行高度（原生 titleBar 仍占 48px 拖动带）
    'nav_row': 40,                      # 导航项高 40px（热区 ≥ 28）
    'group_header': 28,
    'floating_gap': SURFACE_FLOATING['bottom_gap'],  # 悬浮岛距内容底边 24
}

# 悬浮岛高度与场景感知阈值（EP12-05）：热区恒定 ≥ HIT_MIN。
SHELL_HEIGHT = {
    'floating_expanded': 56,
    'floating_compact': 40,
    'scroll_threshold': 24,
}

HIT_MIN = 28  # 所有可点击控件热区下限（R07，100% 基准，随 px() 缩放）

# v3.8.8 F8 响应式断点：以 1200 为唯一分界，宽 <1200 自动折叠侧栏，
# 宽 >=1200 自动展开；不再保留 1200–1400 滞回带，避免同宽不同样。
# 与 settings_page.SETTINGS_NARROW_LOGICAL_WIDTH=1200 对齐（同一逻辑宽度口径）。
BREAK_COLLAPSE = 1200
# 兼容旧名：F8 后不再作为第二个阈值使用，始终等于唯一分界，禁止形成滞回带。
BREAK_EXPAND = BREAK_COLLAPSE

# ---------------------------------------------------------------------------
# R1 内容栅格（创作页）：所有创作页共用一套「内容列」口径。
#
# 规则：内容列宽 = min(可用宽 - 2*GUTTER, CONTENT_MAX)；低于 CONTENT_MIN
# 时保留内容列下限并允许横向滚动，绝不把控件压扁。超出部分居中留白，
# 不允许整页铺满（Apple HIG：长行文本 ≈72 字符宽）。
# ---------------------------------------------------------------------------
CONTENT_MAX = 1120
# v3.8.8 F9 表单页专用上限：图片生成 / 视频制作在单列档把内容列收窄到 840
# （HIG 的舒适阅读宽度），居中留白；仅双栏档继续沿用 CONTENT_MAX。
CONTENT_FORM_MAX = 840
CONTENT_MIN = 720
GUTTER = 24
BODY_TEXT_MAX = 640          # ≈72 字符（13px 中英混排的经验值）
BREAK_CONTENT_WIDE = 1360    # ≥：宽档双栏（左 360–420 固定 / 表单双列）
BREAK_CONTENT_STACK = 1280   # ≥：中档双栏（左 320 / 右 ≥560）；< 则上下堆叠
                             # 注：1120 是目标下限，但既有布局测试把 <1280 视口
                             # 冻结为堆叠档，故实际切换点取 1280，见 ui/responsive.py。


def shell_px(value: int) -> int:
    """骨架度量的缩放入口，语义上等价于 ui.tokens.px。"""
    return px(value)
