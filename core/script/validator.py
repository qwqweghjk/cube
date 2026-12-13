"""把原始指令转换成可执行指令，并检查参数。"""

from __future__ import annotations

import math

from ..enums import BlockKind
from ..layout import BLOCK_SLOTS
from ..moves import parse_algorithm
from .commands import (
    BLOCK_CODE_TO_INDEX,
    BLOCK_CODES,
    CAMERA_DISTANCE_RANGE,
    CAMERA_PITCH_RANGE,
    DEFAULT_CAMERA_SECONDS,
    FILL_CLEAR,
    FILL_COLORS,
    LAYER_NAMES,
    MAX_WAIT_SECONDS,
    MIRRORS,
    ON_OFF,
    ROTATIONS,
    SCRAMBLE_MAX,
    SPEED_RANGE,
    STICKER_COUNT,
    TEXT_POSITION_RANGE,
    TEXT_SIZE_RANGE,
    ZOOM_RANGE,
    text_color_hex,
)
from .model import Instruction, RawInstruction, ScriptError

#: 参数解析失败时用来区分“all”（None）和“出错了”
_INVALID = object()


def _expect_args(
    raw: RawInstruction, count: int, errors: list[ScriptError]
) -> bool:
    if len(raw.tokens) == count:
        return True
    errors.append(
        ScriptError(
            raw.line,
            f"「{raw.op}」需要 {count} 个参数，实际 {len(raw.tokens)} 个",
        )
    )
    return False


def _is_number(text: str) -> bool:
    try:
        value = float(text)
    except ValueError:
        return False
    return math.isfinite(value)


def _looks_like_size(text: str) -> bool:
    try:
        int(text)
    except ValueError:
        return False
    return True


def _text_size(
    text: str, raw: RawInstruction, errors: list[ScriptError]
) -> int | None:
    """文本字号：6~200 的整数像素。"""
    try:
        size = int(text)
    except ValueError:
        size = 0
    low, high = TEXT_SIZE_RANGE
    if not low <= size <= high:
        errors.append(
            ScriptError(
                raw.line,
                f"文本字号必须在 {low}~{high} 之间：{text!r}",
            )
        )
        return None
    return size


def _float(
    text: str, raw: RawInstruction, errors: list[ScriptError], label: str
) -> float | None:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        errors.append(
            ScriptError(raw.line, f"「{raw.op}」的 {label} 必须是数字：{text!r}")
        )
        return None
    return value


def _seconds(
    text: str | None,
    raw: RawInstruction,
    errors: list[ScriptError],
    default: float,
) -> float | None:
    """解析可选的过渡秒数；缺省用 default。"""
    if text is None:
        return default
    value = _float(text, raw, errors, "过渡秒数")
    if value is None:
        return None
    if value < 0 or value > MAX_WAIT_SECONDS:
        errors.append(
            ScriptError(
                raw.line,
                f"过渡秒数必须在 0~{MAX_WAIT_SECONDS:g} 之间：{value:g}",
            )
        )
        return None
    return value


def _resolve_symmetry(
    tokens: tuple[str, ...],
    table,
    raw: RawInstruction,
    errors: list[ScriptError],
    label: str,
):
    """按编号或完整名称解析一个对称操作。"""
    if not tokens:
        errors.append(ScriptError(raw.line, f"「{raw.op}」需要编号或名称"))
        return None

    if len(tokens) == 1:
        try:
            index = int(tokens[0])
        except ValueError:
            index = None
        if index is not None:
            if 1 <= index <= len(table):
                return table[index - 1]
            errors.append(
                ScriptError(
                    raw.line,
                    f"{label}编号必须在 1~{len(table)} 之间：{index}",
                )
            )
            return None

    name = " ".join(tokens)
    for symmetry in table:
        if symmetry.name == name:
            return symmetry
    errors.append(
        ScriptError(
            raw.line,
            f"未知的{label}「{name}」，可用编号 1~{len(table)}"
            "（点「指令说明」查看全部编号）",
        )
    )
    return None


def _targets(
    tokens: tuple[str, ...],
    raw: RawInstruction,
    errors: list[ScriptError],
    kind: str,
):
    """解析块代号或贴纸编号列表；``all`` 返回 None，出错返回 _INVALID。"""
    if not tokens:
        errors.append(
            ScriptError(raw.line, f"「{raw.op}」需要至少一个{kind}（或 all）")
        )
        return _INVALID
    if len(tokens) == 1 and tokens[0].lower() == "all":
        return None

    values: list[int] = []
    for token in tokens:
        if kind == "块代号":
            value = BLOCK_CODE_TO_INDEX.get(token.upper())
            if value is None:
                errors.append(
                    ScriptError(
                        raw.line,
                        f"未知的块代号「{token}」，可用："
                        + " / ".join(BLOCK_CODES),
                    )
                )
                return _INVALID
        else:
            try:
                value = int(token)
            except ValueError:
                value = -1
            if not 0 <= value < STICKER_COUNT:
                errors.append(
                    ScriptError(
                        raw.line,
                        f"贴纸编号必须在 0~{STICKER_COUNT - 1} 之间：{token!r}",
                    )
                )
                return _INVALID
        if value not in values:
            values.append(value)
    return tuple(values)


def _crop(
    tokens: tuple[str, ...], raw: RawInstruction, errors: list[ScriptError]
):
    """解析可选裁剪区域 x y w h（0~100 百分比）。"""
    values: list[float] = []
    for label, text in zip(("x", "y", "宽", "高"), tokens):
        value = _float(text, raw, errors, f"裁剪{label}")
        if value is None:
            return None
        values.append(value)
    x, y, width, height = values
    if not (
        0.0 <= x < 100.0
        and 0.0 <= y < 100.0
        and 0.0 < width <= 100.0
        and 0.0 < height <= 100.0
        and x + width <= 100.0 + 1e-9
        and y + height <= 100.0 + 1e-9
    ):
        errors.append(
            ScriptError(
                raw.line,
                "裁剪区域 x y w h 必须是 0~100 的百分比，"
                "且 x+w、y+h 不能超过 100",
            )
        )
        return None
    return (x, y, width, height)


def _on_off(
    text: str, raw: RawInstruction, errors: list[ScriptError], label: str
) -> bool | None:
    value = ON_OFF.get(text.lower())
    if value is None:
        errors.append(
            ScriptError(
                raw.line,
                f"「{raw.op}」的 {label} 只能是 on 或 off：{text!r}",
            )
        )
    return value


def validate_instruction(
    raw: RawInstruction, errors: list[ScriptError]
) -> Instruction | None:
    """校验一条原始指令；合法时返回 Instruction，否则记录错误并返回 None。"""
    op = raw.op
    tokens = raw.tokens

    if op == "turn":
        if not tokens:
            errors.append(
                ScriptError(raw.line, "「turn」后面需要至少一个旋转记号")
            )
            return None
        text = " ".join(tokens)
        try:
            moves = tuple(parse_algorithm(text))
        except ValueError as exc:
            errors.append(
                ScriptError(raw.line, f"旋转记号无法解析：{exc}")
            )
            return None
        return Instruction(op, (text,), raw.line, moves, raw.raw)

    if op == "wait":
        if not _expect_args(raw, 1, errors):
            return None
        seconds = _float(tokens[0], raw, errors, "等待秒数")
        if seconds is None:
            return None
        if seconds < 0 or seconds > MAX_WAIT_SECONDS:
            errors.append(
                ScriptError(
                    raw.line,
                    f"等待秒数必须在 0~{MAX_WAIT_SECONDS:g} 之间：{seconds:g}",
                )
            )
            return None
        return Instruction(op, (seconds,), raw.line, (), raw.raw)

    if op == "say":
        text = raw.raw.strip()
        if text[:3].lower() == "say":
            text = text[3:].strip()
        if not text:
            errors.append(
                ScriptError(raw.line, "「say」后面需要朗读的文本")
            )
            return None
        return Instruction(op, (text,), raw.line, (), raw.raw)

    if op == "read":
        text = raw.raw.strip()
        if text[:4].lower() == "read":
            text = text[4:].strip()
        if not text:
            errors.append(
                ScriptError(raw.line, "「read」后面需要朗读的文本")
            )
            return None
        return Instruction(op, (text,), raw.line, (), raw.raw)

    if op == "waitread":
        if not _expect_args(raw, 0, errors):
            return None
        return Instruction(op, (), raw.line, (), raw.raw)

    if op == "waitword":
        if not tokens:
            errors.append(
                ScriptError(raw.line, "「waitword」后面需要等待的词或字")
            )
            return None
        keyword = " ".join(tokens)
        return Instruction(op, (keyword,), raw.line, (), raw.raw)

    if op == "voice":
        text = raw.raw.strip()
        selector = text[5:].strip()
        if not selector:
            errors.append(
                ScriptError(
                    raw.line,
                    "「voice」需要 list、编号、名称或 default",
                )
            )
            return None
        lower = selector.lower()
        if lower in ("list", "default"):
            return Instruction(op, (lower,), raw.line, (), raw.raw)
        try:
            index = int(selector)
        except ValueError:
            return Instruction(op, ("name", selector), raw.line, (), raw.raw)
        if index < 0:
            errors.append(ScriptError(raw.line, "语音编号不能小于 0"))
            return None
        return Instruction(op, ("index", index), raw.line, (), raw.raw)

    if op == "reset":
        if not _expect_args(raw, 0, errors):
            return None
        return Instruction(op, (), raw.line, (), raw.raw)

    if op == "space":
        if not tokens:
            errors.append(
                ScriptError(
                    raw.line,
                    "「space」需要子指令：create / select / deselect / delete / clear / clearall",
                )
            )
            return None
        action = tokens[0].lower()
        if action not in (
            "create",
            "select",
            "deselect",
            "delete",
            "clear",
            "clearall",
        ):
            errors.append(
                ScriptError(
                    raw.line,
                    "未知的空间操作"
                    f"「{tokens[0]}」，可用 create / select / deselect / "
                    "delete / clear / clearall",
                )
            )
            return None
        if action in ("clear", "clearall"):
            if len(tokens) != 1:
                errors.append(
                    ScriptError(
                        raw.line, f"「space {action}」后面不能有参数"
                    )
                )
                return None
            return Instruction(op, (action,), raw.line, (), raw.raw)
        name = " ".join(tokens[1:]).strip()
        if not name:
            errors.append(
                ScriptError(raw.line, f"「space {action}」需要空间名称")
            )
            return None
        return Instruction(op, (action, name), raw.line, (), raw.raw)

    if op == "record":
        if not tokens:
            errors.append(
                ScriptError(
                    raw.line,
                    "「record」需要子指令：select / clear / start / stop",
                )
            )
            return None
        action = tokens[0].lower()
        if action == "stop":
            # 可选的文件名允许包含空格，整行剩余部分都是文件名。
            name = " ".join(tokens[1:]).strip()
            args = ("stop", name) if name else ("stop",)
            return Instruction(op, args, raw.line, (), raw.raw)
        if action in ("clear", "start"):
            if len(tokens) != 1:
                errors.append(
                    ScriptError(
                        raw.line, f"「record {action}」后面不能有参数"
                    )
                )
                return None
            return Instruction(op, (action,), raw.line, (), raw.raw)
        if action != "select":
            errors.append(
                ScriptError(
                    raw.line,
                    f"未知的录制操作「{tokens[0]}」，"
                    "可用 select / clear / start / stop",
                )
            )
            return None

        rest = tokens[1:]
        if not rest:
            errors.append(
                ScriptError(
                    raw.line,
                    "「record select」需要画面名称，例如：record select 空间 042",
                )
            )
            return None
        if len(rest) == 1 and rest[0].lower() == "clear":
            return Instruction(op, ("clear",), raw.line, (), raw.raw)

        crop = None
        name_tokens = rest
        if len(rest) >= 5:
            tail = rest[-4:]
            try:
                for token in tail:
                    float(token)
            except ValueError:
                pass
            else:
                crop = _crop(tail, raw, errors)
                if crop is None:
                    return None
                name_tokens = rest[:-4]
        name = " ".join(name_tokens).strip()
        if not name:
            errors.append(
                ScriptError(raw.line, "「record select」的画面名称不能为空")
            )
            return None
        return Instruction(op, ("select", name, crop), raw.line, (), raw.raw)

    if op == "scramble":
        if len(tokens) > 1:
            errors.append(
                ScriptError(raw.line, "「scramble」最多 1 个步数参数")
            )
            return None
        count = 20
        if tokens:
            try:
                count = int(tokens[0])
            except ValueError:
                count = -1
            if not 1 <= count <= SCRAMBLE_MAX:
                errors.append(
                    ScriptError(
                        raw.line,
                        f"打乱步数必须在 1~{SCRAMBLE_MAX} 之间：{tokens[0]!r}",
                    )
                )
                return None
        return Instruction(op, (count,), raw.line, (), raw.raw)

    if op == "speed":
        if not _expect_args(raw, 1, errors):
            return None
        factor = _float(tokens[0], raw, errors, "速度倍率")
        if factor is None:
            return None
        low, high = SPEED_RANGE
        if not low <= factor <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"速度倍率必须在 {low:g}~{high:g} 之间：{factor:g}",
                )
            )
            return None
        return Instruction(op, (factor,), raw.line, (), raw.raw)

    if op == "layer":
        if not _expect_args(raw, 2, errors):
            return None
        name = tokens[0].lower()
        if name not in LAYER_NAMES:
            errors.append(
                ScriptError(
                    raw.line,
                    f"未知图层「{tokens[0]}」，可用："
                    + " / ".join(LAYER_NAMES),
                )
            )
            return None
        visible = _on_off(tokens[1], raw, errors, "开关值")
        if visible is None:
            return None
        return Instruction(op, (name, visible), raw.line, (), raw.raw)

    if op == "showcube":
        if not _expect_args(raw, 1, errors):
            return None
        visible = _on_off(tokens[0], raw, errors, "开关值")
        if visible is None:
            return None
        return Instruction(op, (visible,), raw.line, (), raw.raw)

    if op in ("centers", "edges", "corners"):
        if not _expect_args(raw, 1, errors):
            return None
        visible = _on_off(tokens[0], raw, errors, "开关值")
        if visible is None:
            return None
        return Instruction(op, (visible,), raw.line, (), raw.raw)

    if op == "opacity":
        if not _expect_args(raw, 1, errors):
            return None
        value = _float(tokens[0], raw, errors, "不透明度")
        if value is None:
            return None
        if not 0.0 <= value <= 1.0:
            errors.append(
                ScriptError(
                    raw.line, f"不透明度必须在 0~1 之间：{value:g}"
                )
            )
            return None
        return Instruction(op, (value,), raw.line, (), raw.raw)

    if op in ("rotation", "mirror"):
        table = ROTATIONS if op == "rotation" else MIRRORS
        label = "整体旋转" if op == "rotation" else "镜像操作"
        symmetry = _resolve_symmetry(tokens, table, raw, errors, label)
        if symmetry is None:
            return None
        return Instruction(op, (symmetry,), raw.line, (), raw.raw)

    if op == "flip":
        if not 1 <= len(tokens) <= 2:
            errors.append(
                ScriptError(
                    raw.line,
                    "「flip」需要块代号，可选方向："
                    "flip URF / flip URF - / flip UF",
                )
            )
            return None
        index = BLOCK_CODE_TO_INDEX.get(tokens[0].upper())
        if index is None:
            errors.append(
                ScriptError(
                    raw.line,
                    f"未知的块代号「{tokens[0]}」，可用："
                    + " / ".join(BLOCK_CODES),
                )
            )
            return None
        kind = BLOCK_SLOTS[index].kind
        if kind is BlockKind.CENTER:
            errors.append(
                ScriptError(
                    raw.line,
                    f"中心块没有方向值，不能翻转：{tokens[0]}",
                )
            )
            return None
        turns = 1
        if len(tokens) == 2:
            if kind is BlockKind.EDGE:
                errors.append(
                    ScriptError(
                        raw.line,
                        f"棱块只有 180° 翻转，不需要方向参数："
                        f"{tokens[1]!r}",
                    )
                )
                return None
            text = tokens[1].lower()
            if text in ("-", "-1", "逆", "逆时针"):
                turns = -1
            elif text in ("+", "1", "顺", "顺时针"):
                turns = 1
            else:
                errors.append(
                    ScriptError(
                        raw.line,
                        "角块方向只能写 顺 / 逆（或 + / -）："
                        f"{tokens[1]!r}",
                    )
                )
                return None
        return Instruction(op, (index, turns), raw.line, (), raw.raw)

    if op == "camera":
        if len(tokens) not in (3, 4):
            errors.append(
                ScriptError(
                    raw.line,
                    "「camera」需要 3 或 4 个参数：yaw pitch 距离 [过渡秒数]",
                )
            )
            return None
        yaw = _float(tokens[0], raw, errors, "yaw")
        pitch = _float(tokens[1], raw, errors, "pitch")
        distance = _float(tokens[2], raw, errors, "距离")
        if yaw is None or pitch is None or distance is None:
            return None
        low, high = CAMERA_PITCH_RANGE
        if not low <= pitch <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"pitch 必须在 {low:g}~{high:g} 度之间：{pitch:g}",
                )
            )
            return None
        low, high = CAMERA_DISTANCE_RANGE
        if not low <= distance <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"相机距离必须在 {low:g}~{high:g} 之间：{distance:g}",
                )
            )
            return None
        seconds = _seconds(
            tokens[3] if len(tokens) == 4 else None,
            raw,
            errors,
            DEFAULT_CAMERA_SECONDS,
        )
        if seconds is None:
            return None
        return Instruction(op, (yaw, pitch, distance, seconds), raw.line, (), raw.raw)

    if op == "orbit":
        if len(tokens) not in (2, 3):
            errors.append(
                ScriptError(
                    raw.line,
                    "「orbit」需要 2 或 3 个参数：dyaw dpitch [过渡秒数]",
                )
            )
            return None
        dyaw = _float(tokens[0], raw, errors, "dyaw")
        dpitch = _float(tokens[1], raw, errors, "dpitch")
        if dyaw is None or dpitch is None:
            return None
        seconds = _seconds(
            tokens[2] if len(tokens) == 3 else None,
            raw,
            errors,
            DEFAULT_CAMERA_SECONDS,
        )
        if seconds is None:
            return None
        return Instruction(op, (dyaw, dpitch, seconds), raw.line, (), raw.raw)

    if op == "zoom":
        if len(tokens) not in (1, 2):
            errors.append(
                ScriptError(
                    raw.line, "「zoom」需要 1 或 2 个参数：倍率 [过渡秒数]"
                )
            )
            return None
        factor = _float(tokens[0], raw, errors, "缩放倍率")
        if factor is None:
            return None
        low, high = ZOOM_RANGE
        if not low <= factor <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"缩放倍率必须在 {low:g}~{high:g} 之间：{factor:g}",
                )
            )
            return None
        seconds = _seconds(
            tokens[1] if len(tokens) == 2 else None,
            raw,
            errors,
            DEFAULT_CAMERA_SECONDS,
        )
        if seconds is None:
            return None
        return Instruction(op, (factor, seconds), raw.line, (), raw.raw)

    if op == "resetview":
        if len(tokens) > 1:
            errors.append(
                ScriptError(raw.line, "「resetview」最多 1 个参数：过渡秒数")
            )
            return None
        seconds = _seconds(
            tokens[0] if tokens else None,
            raw,
            errors,
            DEFAULT_CAMERA_SECONDS,
        )
        if seconds is None:
            return None
        return Instruction(op, (seconds,), raw.line, (), raw.raw)

    if op in ("blocks", "stickers"):
        kind = "块代号" if op == "blocks" else "贴纸编号"
        if len(tokens) < 2:
            errors.append(
                ScriptError(
                    raw.line,
                    f"「{op}」需要 on/off 和至少一个{kind}（或 all）",
                )
            )
            return None
        visible = _on_off(tokens[0], raw, errors, "开关值")
        if visible is None:
            return None
        targets = _targets(tokens[1:], raw, errors, kind)
        if targets is _INVALID:
            return None
        return Instruction(op, (visible, targets), raw.line, (), raw.raw)

    if op == "select":
        if not tokens:
            errors.append(
                ScriptError(
                    raw.line,
                    "「select」需要 blocks / stickers / clear",
                )
            )
            return None
        kind = tokens[0].lower()
        if kind == "clear":
            if len(tokens) != 1:
                errors.append(
                    ScriptError(raw.line, "「select clear」后面不能有参数")
                )
                return None
            return Instruction(op, ("clear", ()), raw.line, (), raw.raw)
        if kind in ("blocks", "stickers"):
            label = "块代号" if kind == "blocks" else "贴纸编号"
            targets = _targets(tokens[1:], raw, errors, label)
            if targets is _INVALID:
                return None
            return Instruction(op, (kind, targets), raw.line, (), raw.raw)
        errors.append(
            ScriptError(
                raw.line,
                f"select 的第二个参数只能是 blocks / stickers / clear：{tokens[0]!r}",
            )
        )
        return None

    if op == "fill":
        if len(tokens) < 2:
            errors.append(
                ScriptError(
                    raw.line,
                    "「fill」需要颜色和至少一个贴纸编号（或 all）",
                )
            )
            return None
        key = tokens[0].lower()
        if key in FILL_CLEAR:
            color = None
        elif key in FILL_COLORS:
            color = FILL_COLORS[key]
        else:
            errors.append(
                ScriptError(
                    raw.line,
                    f"未知的填色颜色「{tokens[0]}」，可用 U/R/F/D/L/B、"
                    "白/红/绿/黄/橙/蓝，或 none",
                )
            )
            return None
        targets = _targets(tokens[1:], raw, errors, "贴纸编号")
        if targets is _INVALID:
            return None
        return Instruction(op, (color, targets), raw.line, (), raw.raw)

    if op == "text":
        body = raw.raw.strip()[4:].strip()
        if body.lower() == "clear":
            return Instruction(op, ("clear",), raw.line, (), raw.raw)

        head = body.split(None, 1)
        if head and head[0].lower() == "style":
            style = head[1].split() if len(head) > 1 else []
            if len(style) != 2:
                errors.append(
                    ScriptError(
                        raw.line,
                        "「text style」需要字号和颜色，例如 "
                        "text style 24 白",
                    )
                )
                return None
            size = _text_size(style[0], raw, errors)
            if size is None:
                return None
            color = text_color_hex(style[1])
            if color is None:
                errors.append(
                    ScriptError(
                        raw.line,
                        f"未知的文本颜色「{style[1]}」，可用 U/R/F/D/L/B、"
                        "白/红/绿/黄/橙/蓝、black/white/gray 或 RRGGBB"
                        "（十六进制不要加 #）",
                    )
                )
                return None
            return Instruction(
                op, ("style", size, color), raw.line, (), raw.raw
            )

        short = body.split(None, 2)
        explicit = (
            len(short) >= 3
            and _is_number(short[0])
            and _is_number(short[1])
        )
        if not explicit:
            content = body.replace("\\n", "\n")
            if not content.strip():
                errors.append(
                    ScriptError(raw.line, "「text」显示的内容不能为空")
                )
                return None
            return Instruction(
                op,
                ("add", None, None, None, None, content),
                raw.line,
                (),
                raw.raw,
            )

        x = _float(short[0], raw, errors, "x 坐标")
        y = _float(short[1], raw, errors, "y 坐标")
        if x is None or y is None:
            return None
        low, high = TEXT_POSITION_RANGE
        if not (low <= x <= high and low <= y <= high):
            errors.append(
                ScriptError(
                    raw.line,
                    f"文本坐标必须在 {low:g}~{high:g} 之间："
                    f"{short[0]} {short[1]}",
                )
            )
            return None

        size = None
        color = None
        content = short[2]
        parts = body.split(None, 4)
        if len(parts) >= 5 and _looks_like_size(parts[2]):
            size = _text_size(parts[2], raw, errors)
            if size is None:
                return None
            color = text_color_hex(parts[3])
            if color is None:
                errors.append(
                    ScriptError(
                        raw.line,
                        f"未知的文本颜色「{parts[3]}」，可用 U/R/F/D/L/B、"
                        "白/红/绿/黄/橙/蓝、black/white/gray 或 RRGGBB"
                        "（十六进制不要加 #）",
                    )
                )
                return None
            content = parts[4]

        content = content.replace("\\n", "\n")
        if not content.strip():
            errors.append(
                ScriptError(raw.line, "「text」显示的内容不能为空")
            )
            return None
        args = ("add", x, y, size, color, content)
        return Instruction(op, args, raw.line, (), raw.raw)

    if op == "setview":
        if not _expect_args(raw, 3, errors):
            return None
        yaw = _float(tokens[0], raw, errors, "yaw")
        pitch = _float(tokens[1], raw, errors, "pitch")
        distance = _float(tokens[2], raw, errors, "距离")
        if yaw is None or pitch is None or distance is None:
            return None
        low, high = CAMERA_PITCH_RANGE
        if not low <= pitch <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"pitch 必须在 {low:g}~{high:g} 度之间：{pitch:g}",
                )
            )
            return None
        low, high = CAMERA_DISTANCE_RANGE
        if not low <= distance <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"相机距离必须在 {low:g}~{high:g} 之间：{distance:g}",
                )
            )
            return None
        return Instruction(op, (yaw, pitch, distance), raw.line, (), raw.raw)

    if op == "setzoom":
        if not _expect_args(raw, 1, errors):
            return None
        factor = _float(tokens[0], raw, errors, "缩放倍率")
        if factor is None:
            return None
        low, high = ZOOM_RANGE
        if not low <= factor <= high:
            errors.append(
                ScriptError(
                    raw.line,
                    f"缩放倍率必须在 {low:g}~{high:g} 之间：{factor:g}",
                )
            )
            return None
        return Instruction(op, (factor,), raw.line, (), raw.raw)

    errors.append(ScriptError(raw.line, f"未知指令：{op!r}"))
    return None
