"""基础枚举：颜色、块类型。

数值与参考实现 `kociemba/enums.py` 完全一致，方便后面直接复用那套
已验证的求解代码（Color.U == 0 ... Color.B == 5）。
"""

from __future__ import annotations

from enum import IntEnum


class Color(IntEnum):
    """魔方的 6 种颜色，编号顺序 URFDLB（Kociemba 标准）。"""

    U = 0  # 白
    R = 1  # 红
    F = 2  # 绿
    D = 3  # 黄
    L = 4  # 橙
    B = 5  # 蓝


# 颜色字符表：COLOR_CHARS[Color.U] == 'U'
COLOR_CHARS = "URFDLB"

# 标准配色（需求：白色面朝上、绿色面朝前 → 橙左、红右、黄下、蓝后）
STANDARD_COLOR_HEX: dict[Color, str] = {
    Color.U: "#F4F4F0",  # 白
    Color.R: "#CE2618",  # 红
    Color.F: "#0E9E48",  # 绿
    Color.D: "#F2C400",  # 黄
    Color.L: "#EE7410",  # 橙
    Color.B: "#1747C4",  # 蓝
}

#: 红绿色盲友好配色（Okabe-Ito 调色板）：红→朱红、绿→蓝绿、橙→琥珀
COLORBLIND_COLOR_HEX: dict[Color, str] = {
    Color.U: "#F4F4F0",  # 白
    Color.R: "#D55E00",  # 朱红
    Color.F: "#009E73",  # 蓝绿
    Color.D: "#F0E442",  # 黄
    Color.L: "#E69F00",  # 琥珀橙
    Color.B: "#0072B2",  # 蓝
}

#: 当前生效的配色。模块内原地修改，所有 ``from ... import COLOR_HEX``
#: 拿到的都是同一个字典，切换后立即生效。
COLOR_HEX: dict[Color, str] = dict(STANDARD_COLOR_HEX)

_colorblind_friendly = False


def set_colorblind_friendly(enabled: bool) -> None:
    """切换红绿色盲友好配色。"""
    global _colorblind_friendly
    _colorblind_friendly = bool(enabled)
    source = COLORBLIND_COLOR_HEX if _colorblind_friendly else STANDARD_COLOR_HEX
    COLOR_HEX.clear()
    COLOR_HEX.update(source)


def colorblind_friendly() -> bool:
    return _colorblind_friendly


class BlockKind(IntEnum):
    """可见块的三种类型。"""

    CENTER = 0  # 中心块，1 张贴纸
    EDGE = 1  # 棱块，2 张贴纸
    CORNER = 2  # 角块，3 张贴纸


BLOCK_KIND_NAMES = {
    BlockKind.CENTER: "中心块",
    BlockKind.EDGE: "棱块",
    BlockKind.CORNER: "角块",
}

# 每种类型有几种贴纸
STICKERS_PER_KIND = {
    BlockKind.CENTER: 1,
    BlockKind.EDGE: 2,
    BlockKind.CORNER: 3,
}
