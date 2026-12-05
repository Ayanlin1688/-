"""整壳重建的新界面骨架（shell）。

本包提供全新的侧栏 / 标题栏 / 内容宿主与骨架 token，与既有的
``ui.main_window`` 业务宿主解耦：业务页面、信号与 core 契约保持不变，
可见的导航与页面外框由本包接管。

设计依据见仓库根目录 ``DESIGN_EXTRACT.md``。所有颜色取自
``ui.materials`` 当前主题调色板，本包不硬编码任何色值，以守住
``tests/test_design_tokens.py`` 的颜色字面量预算护栏。
"""
from .tokens import SHELL_SPACE, SHELL_RADIUS, SHELL_FONT, SHELL_MOTION, SHELL_WIDTH, HIT_MIN  # noqa: F401

__all__ = [
    'ShellSideBar', 'ShellTitleBar', 'ShellContentHost', 'ShellBrandRow',
    'SHELL_SPACE', 'SHELL_RADIUS', 'SHELL_FONT', 'SHELL_MOTION', 'SHELL_WIDTH', 'HIT_MIN',
]


def __getattr__(name):
    # 延迟导入，避免包初始化时就要求 QApplication 存在（测试与脚本友好）。
    if name == 'ShellSideBar':
        from .sidebar import ShellSideBar
        return ShellSideBar
    if name == 'ShellTitleBar':
        from .titlebar import ShellTitleBar
        return ShellTitleBar
    if name == 'ShellContentHost':
        from .content_host import ShellContentHost
        return ShellContentHost
    if name == 'ShellBrandRow':
        from .brand import ShellBrandRow
        return ShellBrandRow
    raise AttributeError(name)
