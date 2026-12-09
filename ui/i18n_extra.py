"""高保真界面新增文案的双语注册（不改动 core 业务代码）。

在产品启动阶段把新增 UI 词条补进现有 i18n 词典，使语言总线与既有
retranslate_tree 流程自动覆盖设置中心 / 历史筛选胶囊等新控件。
"""
from __future__ import annotations

from core import i18n as _i18n

_EXTRA = {
    'LIN AIGC 自动化客户端': 'LIN AIGC Studio',
    '设置中心': 'Settings Center',
    '把常用外观与任务偏好调成你喜欢的样子': 'Tune appearance and task preferences to your liking',
    '保存更改': 'Save Changes',
    '主题模式': 'Theme Mode',
    '选择界面的整体明暗与跟随策略': 'Choose the overall light/dark strategy',
    '浅色 · 默认': 'Light · Default',
    '柔和浅灰白底，适合明亮环境': 'Soft grey-white background for bright environments',
    '深色': 'Dark',
    '浅色': 'Light',
    '本组仅一项，无需折叠': 'Single item in this group, nothing to collapse',
    '深海军蓝底，专注夜间创作': 'Deep navy background for focused night creation',
    '跟随系统': 'Follow System',
    '自动匹配操作系统外观': 'Automatically match the operating system appearance',
    '强调色': 'Accent Color',
    '一键切换主色，按钮与状态同步更新': 'Switch the primary color instantly across buttons and status',
    '经典蓝': 'Classic Blue',
    '靛蓝': 'Indigo',
    '紫色强调': 'Purple Accent',
    '青绿': 'Teal',
    '任务偏好': 'Task Preferences',
    '这些开关会立即应用到生成队列': 'These switches apply to the generation queue immediately',
    '自动识别模型': 'Auto Detect Model',
    '从提示词推断最合适的模型与分辨率': 'Infer the best model and resolution from the prompt',
    '失败自动重试': 'Auto Retry on Failure',
    '网络波动时自动重试，不中断队列': 'Retry on network hiccups without interrupting the queue',
    '完成后打开文件夹': 'Open Folder on Completion',
    '任务成功时自动展示输出目录': 'Show the output folder when a task succeeds',
    '开': 'On',
    '关': 'Off',
    '搜索任务名 / 产品 / 模型': 'Search task / product / model',
    '全部': 'All',
    '视频': 'Video',
    '图片': 'Image',
    '电商': 'E-commerce',
    '复刻': 'Replica',
    '许可证：专业版 · 已激活': 'License: Pro · Activated',
    '许可证：试用中 · 剩余 {days} 天': 'License: Trial · {days} days left',
    '许可证：已过期 · 点击激活': 'License: Expired · Click to activate',
    '许可证：未激活': 'License: Not activated',
    '设置更改已写入本地配置': 'Settings saved to local configuration',
    '请检查配置目录写入权限': 'Please check write permission of the config directory',
    '已保存': 'Saved',
    '保存失败': 'Save Failed',
    '新增 1 行': 'Add 1 row',
    '新增商品行后即可填写批量制作参数': 'Add a product row to configure batch generation',
    '上传参考图片': 'Upload reference images',
    '选择图片': 'Choose images',
}


def install() -> None:
    """幂等注册新增词条。"""
    _i18n.EN.update(_EXTRA)
    _i18n.REVERSE_EN = _i18n._build_reverse(_i18n.EN)


install()
