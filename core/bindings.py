"""自定义键盘按键绑定（纯 Python，不依赖 Qt）。

绑定表结构（写入 settings.json）::

    {
      "keyboard": {"turn_U": "U", "turn_U_prime": "Shift+U", ...},
      "sequences": [
        {"name": "Sune", "moves": "R U R' U R U2 R'", "key": "F2"}
      ]
    }

键盘值使用 Qt 的可移植按键文本（如 ``U``、``Shift+U``、``Space``、``Esc``、
``Home``、``1``）。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

from .moves import Move, parse_algorithm


@dataclass(frozen=True)
class ActionSpec:
    """一个可绑定操作。"""

    id: str
    label: str
    group: str
    default_key: str
    kind: str = "command"  # face / command / layer
    face: str | None = None
    turns: int = 1


FACE_ACTIONS = tuple(
    spec
    for face in "URFDLB"
    for spec in (
        ActionSpec(
            id=f"turn_{face}",
            label=f"{face} 顺时针",
            group="面转",
            default_key=face,
            kind="face",
            face=face,
            turns=1,
        ),
        ActionSpec(
            id=f"turn_{face}_prime",
            label=f"{face} 逆时针",
            group="面转",
            default_key=f"Shift+{face}",
            kind="face",
            face=face,
            turns=-1,
        ),
    )
)

COMMAND_ACTIONS = (
    ActionSpec("scramble", "随机打乱", "常用操作", "Space"),
    ActionSpec("scramble_instant", "随机打乱并立即完成", "常用操作", "Shift+Space"),
    ActionSpec("reset", "复原空间", "常用操作", "Esc"),
    ActionSpec("reset_view", "复位视角", "常用操作", "Home"),
    ActionSpec("undo", "撤销上一步旋转", "常用操作", "Ctrl+Z"),
    ActionSpec("redo", "重做上一步旋转", "常用操作", "Ctrl+Y"),
)

LAYER_ACTIONS = (
    ActionSpec("axes", "显示 / 隐藏坐标系", "图层", "1", kind="layer"),
    ActionSpec("block_slots", "显示 / 隐藏块槽位", "图层", "2", kind="layer"),
    ActionSpec("sticker_slots", "显示 / 隐藏贴纸槽位", "图层", "3", kind="layer"),
    ActionSpec("face_slots", "显示 / 隐藏面槽位", "图层", "4", kind="layer"),
    ActionSpec("toggle_centers", "显示 / 隐藏中心块", "图层", "5"),
    ActionSpec("toggle_edges", "显示 / 隐藏棱块", "图层", "6"),
    ActionSpec("toggle_corners", "显示 / 隐藏角块", "图层", "7"),
)

ACTION_SPECS = FACE_ACTIONS + COMMAND_ACTIONS + LAYER_ACTIONS
ACTION_BY_ID = {spec.id: spec for spec in ACTION_SPECS}

DEFAULT_KEYBOARD = {spec.id: spec.default_key for spec in ACTION_SPECS}
DEFAULT_BINDINGS = {
    "keyboard": dict(DEFAULT_KEYBOARD),
    "sequences": [],
}

#: 纯修饰键的名字（只按这些键不能作为绑定）
_MODIFIER_NAMES = {"shift", "ctrl", "control", "alt", "meta", "win", "super"}


def is_modifier_only(text: str) -> bool:
    """判断按键文本是不是只有修饰键，例如 ``Shift`` / ``Shift+Shift``。"""
    if not text:
        return False
    parts = [part.strip().lower() for part in text.split("+")]
    parts = [part for part in parts if part]
    return bool(parts) and all(part in _MODIFIER_NAMES for part in parts)


def _clean_key(value: str, default: str = "") -> str:
    """纯修饰键绑定视为无效，回退到默认值。"""
    text = value.strip()
    return default if is_modifier_only(text) else text


def default_bindings() -> dict:
    """返回一份全新的默认绑定（深拷贝，可安全修改）。"""
    return copy.deepcopy(DEFAULT_BINDINGS)


def normalize_bindings(raw) -> dict:
    """把外部数据规整成完整绑定表；非法项回退默认或丢弃。"""
    result = default_bindings()
    if not isinstance(raw, dict):
        return result

    keyboard = raw.get("keyboard")
    if isinstance(keyboard, dict):
        for action_id in ACTION_BY_ID:
            if action_id not in keyboard:
                continue
            value = keyboard[action_id]
            default = DEFAULT_KEYBOARD.get(action_id, "")
            if isinstance(value, str):
                result["keyboard"][action_id] = _clean_key(value, default)
            elif value is None:
                result["keyboard"][action_id] = ""

    sequences = raw.get("sequences")
    cleaned_sequences = []
    if isinstance(sequences, list):
        for item in sequences:
            if not isinstance(item, dict):
                continue
            moves_text = str(item.get("moves", "")).strip()
            if not moves_text:
                continue
            try:
                parse_algorithm(moves_text)
            except ValueError:
                continue
            name = str(item.get("name", "")).strip() or "自定义序列"
            key = item.get("key", "")
            key = _clean_key(key) if isinstance(key, str) else ""
            cleaned_sequences.append(
                {"name": name, "moves": moves_text, "key": key}
            )
    result["sequences"] = cleaned_sequences
    return result


@dataclass
class _BindingState:
    keyboard: dict[str, str]
    sequences: list[dict]
    key_to_action: dict[str, str]
    parsed_sequences: list[tuple[Move, ...]]


def _build_state(bindings: dict) -> _BindingState:
    key_to_action: dict[str, str] = {}
    for action_id, key in bindings["keyboard"].items():
        if key and not is_modifier_only(key):
            key_to_action[key] = action_id
    for index, sequence in enumerate(bindings["sequences"]):
        key = sequence.get("key", "")
        if key and not is_modifier_only(key):
            key_to_action[key] = f"seq:{index}"

    parsed = [
        tuple(parse_algorithm(sequence["moves"]))
        for sequence in bindings["sequences"]
    ]
    return _BindingState(
        keyboard=dict(bindings["keyboard"]),
        sequences=copy.deepcopy(bindings["sequences"]),
        key_to_action=key_to_action,
        parsed_sequences=parsed,
    )


_state = _build_state(default_bindings())


def set_bindings(raw) -> dict:
    """应用一份绑定表，返回规整后的完整表。"""
    global _state
    bindings = normalize_bindings(raw)
    _state = _build_state(bindings)
    return copy.deepcopy(bindings)


def get_bindings() -> dict:
    """当前生效的绑定表（深拷贝）。"""
    return copy.deepcopy(
        {
            "keyboard": _state.keyboard,
            "sequences": _state.sequences,
        }
    )


def action_for_key(text: str) -> str | None:
    """按键文本 -> 操作 id；未绑定返回 None。"""
    if not text:
        return None
    return _state.key_to_action.get(text)


def action_spec(action_id: str) -> ActionSpec | None:
    return ACTION_BY_ID.get(action_id)


def sequence_moves(index: int) -> tuple[Move, ...]:
    if 0 <= index < len(_state.parsed_sequences):
        return _state.parsed_sequences[index]
    return ()


def binding_text(action_id: str) -> str:
    """某个内置操作当前的按键描述，给帮助文本用。"""
    key = _state.keyboard.get(action_id, "")
    return key or "未绑定"


def sequence_binding_text(index: int) -> str:
    if not (0 <= index < len(_state.sequences)):
        return "未绑定"
    return _state.sequences[index].get("key") or "未绑定"


def validate_bindings(raw) -> list[str]:
    """检查一份原始绑定表，返回中文错误列表；空列表表示合法。"""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return ["绑定数据格式不正确"]

    keyboard = raw.get("keyboard", {})
    if not isinstance(keyboard, dict):
        keyboard = {}
    seen_keys: dict[str, str] = {}
    for action_id, value in keyboard.items():
        if action_id not in ACTION_BY_ID or not isinstance(value, str):
            continue
        text = value.strip()
        if not text:
            continue
        label = ACTION_BY_ID[action_id].label
        if is_modifier_only(text):
            errors.append(
                f"按键「{text}」只包含修饰键，不能单独作为绑定：{label}"
            )
            continue
        if text in seen_keys:
            errors.append(
                f"键盘按键「{text}」被重复绑定："
                f"{seen_keys[text]} 和 {label}"
            )
        else:
            seen_keys[text] = label

    sequences = raw.get("sequences", [])
    if not isinstance(sequences, list):
        sequences = []
    for index, item in enumerate(sequences):
        if not isinstance(item, dict):
            errors.append(f"第 {index + 1} 条自定义序列格式不正确")
            continue
        name = str(item.get("name", "")).strip() or f"自定义序列 {index + 1}"
        moves_text = str(item.get("moves", "")).strip()
        if not moves_text:
            errors.append(f"自定义序列「{name}」的旋转序列为空")
        else:
            try:
                parse_algorithm(moves_text)
            except ValueError as exc:
                errors.append(f"自定义序列「{name}」无法解析：{exc}")
        key = item.get("key", "")
        if isinstance(key, str) and key.strip():
            key = key.strip()
            if is_modifier_only(key):
                errors.append(
                    f"按键「{key}」只包含修饰键，不能绑定到"
                    f"自定义序列「{name}」"
                )
                continue
            if key in seen_keys:
                errors.append(
                    f"键盘按键「{key}」被重复绑定："
                    f"{seen_keys[key]} 和 自定义序列「{name}」"
                )
            else:
                seen_keys[key] = f"自定义序列「{name}」"

    return errors
