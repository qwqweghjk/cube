"""脚本编辑补全：根据光标所在位置给出可选的指令和参数。"""

from __future__ import annotations

import re

from core.script.commands import BLOCK_CODES, COMMAND_NAMES, LAYER_NAMES

#: 填色 / 文本颜色里常用的颜色写法
COLOR_WORDS = (
    "U",
    "R",
    "F",
    "D",
    "L",
    "B",
    "白",
    "红",
    "绿",
    "黄",
    "橙",
    "蓝",
    "none",
)

#: 只需要 on / off 的开关指令
SWITCH_COMMANDS = ("centers", "edges", "corners", "showcube")

#: 面向棱块和角块的块代号（不含中心块）
PIECE_CODES = tuple(
    code for code in BLOCK_CODES if len(code) in (2, 3)
)


def current_part(line_prefix: str) -> str:
    """只取最后一个分号后面的内容，前面已经写完的指令不参与提示。"""
    return re.split(r"[;；]", line_prefix)[-1]


def completion_prefix(line_prefix: str) -> str:
    """光标前正在输入的词；光标在空格后时为空。"""
    part = current_part(line_prefix)
    if not part or part[-1].isspace():
        return ""
    words = part.split()
    return words[-1] if words else ""


def _with_space(words) -> list[str]:
    return [f"{word} " for word in words]


def completion_candidates(
    line_prefix: str,
    space_names=(),
    macro_names=(),
) -> list[str]:
    """返回当前光标位置的候选补全；没有可用提示时返回空列表。"""
    part = current_part(line_prefix)
    stripped = part.lstrip()
    if not stripped or stripped.startswith("#"):
        return []

    words = part.split()
    if part[-1].isspace():
        context = words
    else:
        context = words[:-1]
    top = context[0].lower() if context else ""

    if not context:
        candidates = _with_space(COMMAND_NAMES)
        candidates.append("def ")
        candidates.extend(_with_space(macro_names))
        return candidates

    if top == "space":
        if len(context) == 1:
            return _with_space(
                (
                    "create",
                    "select",
                    "deselect",
                    "delete",
                    "clear",
                    "clearall",
                )
            )
        if context[1].lower() in ("select", "deselect", "delete"):
            return _with_space(space_names)
        return []

    if top == "record":
        if len(context) == 1:
            return _with_space(("select", "clear", "start", "stop"))
        if context[1].lower() == "select":
            return _with_space(space_names)
        return []

    if top == "voice":
        if len(context) == 1:
            return ["list ", "default "]
        return []

    if top == "layer":
        if len(context) == 1:
            return _with_space(LAYER_NAMES)
        if len(context) == 2:
            return ["on ", "off "]
        return []

    if top in SWITCH_COMMANDS:
        if len(context) == 1:
            return ["on ", "off "]
        return []

    if top == "blocks":
        if len(context) == 1:
            return ["on ", "off "]
        return _with_space(("all",) + BLOCK_CODES)

    if top == "stickers":
        if len(context) == 1:
            return ["on ", "off "]
        if len(context) == 2:
            return ["all "]
        return []

    if top == "select":
        if len(context) == 1:
            return ["blocks ", "stickers ", "clear"]
        kind = context[1].lower()
        if kind == "blocks":
            return _with_space(BLOCK_CODES)
        if kind == "stickers":
            return ["all "]
        return []

    if top == "fill":
        if len(context) == 1:
            return _with_space(COLOR_WORDS)
        return ["all "]

    if top == "flip":
        if len(context) == 1:
            return _with_space(PIECE_CODES)
        if len(context) == 2 and len(context[1]) == 3:
            return ["顺 ", "逆 ", "- "]
        return []

    if top in ("rotation", "mirror"):
        if len(context) == 1:
            return _with_space(str(index) for index in range(1, 25))
        return []

    if top == "text":
        if len(context) == 1:
            return ["style ", "clear"]
        return []

    return []
