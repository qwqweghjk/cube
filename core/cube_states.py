"""魔方状态（54 张贴纸颜色）的生成与文本序列化。

状态用 54 个字符表示：`U R F D L B` 表示六种颜色，`.` 表示未填色。
"""

from __future__ import annotations

from .enums import COLOR_CHARS, Color
from .layout import solved_sticker_colors
from .moves import Move, apply_move

#: 未填色贴纸的占位符
EMPTY_CHAR = "."

_COLOR_BY_CHAR = {char: Color(index) for index, char in enumerate(COLOR_CHARS)}


def state_after_sequence(moves: list[Move]) -> list[Color]:
    """还原态经过该旋转序列后的 54 个贴纸颜色。"""
    colors = solved_sticker_colors()
    for move in moves:
        colors = apply_move(colors, move)
    return colors


def colors_to_text(colors) -> str:
    """54 个颜色 -> 54 个字符。"""
    if len(colors) != 54:
        raise ValueError(f"需要 54 个贴纸颜色，实际 {len(colors)} 个")
    chars = []
    for color in colors:
        chars.append(EMPTY_CHAR if color is None else COLOR_CHARS[int(color)])
    return "".join(chars)


def colors_from_text(text: str) -> list[Color | None]:
    """54 个字符 -> 54 个颜色；`.` 表示未填色。"""
    if len(text) != 54:
        raise ValueError(f"需要 54 个字符，实际 {len(text)} 个")
    colors: list[Color | None] = []
    for char in text:
        if char == EMPTY_CHAR:
            colors.append(None)
        elif char in _COLOR_BY_CHAR:
            colors.append(_COLOR_BY_CHAR[char])
        else:
            raise ValueError(f"无法识别的颜色字符：{char!r}")
    return colors
