# -*- coding: utf-8 -*-
"""滚动条箭头命中区：把 qfluentwidgets 的 10px 箭头放大到可用尺寸。

qfluentwidgets 的 ``ArrowButton`` 在构造时 ``setFixedSize(10, 10)``，
而 ``ScrollBarGroove`` 的槽宽只有 12px。运行期几何探针会把这种箭头判为
``button-or-combo-truncated``（actual 10 / sizeHint 24）：命中区不足，
鼠标难以点中，也不满足 44px 触控目标的降级下限。

这里提供唯一入口 :func:`ensure_scroll_hit`，由控件皮肤层对所有
``ScrollBar`` / ``SmoothScrollBar`` 调用一次：

* 槽与箭头统一放大到 ``HIT``（16px），箭头字形仍按 8px 绘制；
* 同步声明 ``setIconSize``，让 ``sizeHint`` 与真实绘制尺寸一致，
  不再虚报 24px（ArrowButton 自绘时并不读 iconSize）；
* 重绑 ``_adjustPos``，因为库内该方法把 12px 槽宽与 -13 偏移写死了，
  不改就会在父级每次 resize 时把宽度压回 12。

只改几何与命中区，不碰 a11y 命名：``ui/components/a11y.py`` 仍按
``groove.upButton is widget`` 判断方向并为箭头写语义名。
"""
from types import MethodType

from PyQt5.QtCore import QSize, Qt

from ..tokens import px

HIT = 16      # 箭头命中区边长（逻辑 px，运行期按界面缩放）
GLYPH = 8     # 箭头字形边长（与 ArrowButton.paintEvent 的 s=8 对齐）
_PROP = '_studioScrollHit'


def _adjust_pos(bar, size):
    """``ScrollBar._adjustPos`` 的可变宽度版本（16px 槽）。"""
    hit = getattr(bar, _PROP, px(HIT))
    if bar.orientation() == Qt.Vertical:
        bar.resize(hit, max(0, size.height() - 2))
        bar.move(size.width() - hit - 1, 1)
    else:
        bar.resize(max(0, size.width() - 2), hit)
        bar.move(1, size.height() - hit - 1)


def ensure_scroll_hit(bar):
    """放大单个 Fluent 滚动条的箭头命中区；幂等，非 Fluent 滚动条返回 False。"""
    groove = getattr(bar, 'groove', None)
    if groove is None or not hasattr(groove, 'upButton'):
        return False
    hit = px(HIT)
    if getattr(bar, _PROP, None) == hit:
        return False
    setattr(bar, _PROP, hit)
    if bar.orientation() == Qt.Vertical:
        groove.setFixedWidth(hit)
    else:
        groove.setFixedHeight(hit)
    glyph = px(GLYPH)
    for button in (groove.upButton, groove.downButton):
        button.setFixedSize(hit, hit)
        button.setIconSize(QSize(glyph, glyph))
    # 实例属性优先于类方法：库内 eventFilter 仍调用 self._adjustPos(...)。
    bar._adjustPos = MethodType(_adjust_pos, bar)
    parent = bar.parentWidget()
    if parent is not None:
        _adjust_pos(bar, parent.size())
    return True
