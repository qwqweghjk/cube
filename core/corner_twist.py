"""角块原地旋转 120°：旋转轴、贴纸三循环与状态提交。

角块围绕「从魔方中心指向该角块」的对角线旋转 120°。贴纸跟着块一起
旋转，但贴纸槽位 / 块槽位保持固定。本模块只处理纯数据，供渲染层动画
结束时提交颜色和贴纸身份。
"""

from __future__ import annotations

import math

from .enums import BlockKind
from .layout import (
    BLOCK_SIZE,
    BLOCK_SLOTS,
    BLOCK_SLOT_SIZE,
    CORNER_SLOTS,
    STICKER_SLOTS,
    stickers_of_block,
)

#: 角块在 block_at_slot 里的起始下标
CORNER_BASE = BLOCK_SLOTS.index(CORNER_SLOTS[0])

#: 一次旋转的角度
TWIST_ANGLE = 2.0 * math.pi / 3.0

#: 角块和它的槽位沿体对角线完全不重叠所需的最小外移距离。
#: 两个立方体投影到对角线上的半宽分别是 BLOCK_SIZE/2*√3 和
#: BLOCK_SLOT_SIZE/2*√3，所以中心间距要大于两者之和。
CLEAR_DISTANCE = (
    (BLOCK_SIZE + BLOCK_SLOT_SIZE) / 2.0 * math.sqrt(3.0) + 0.03
)

Point3 = tuple[float, float, float]


def corner_axis(slot: int) -> Point3:
    """从魔方中心指向该角块槽位的单位向量。"""
    coord = CORNER_SLOTS[slot].coord
    length = math.sqrt(sum(value * value for value in coord))
    return (
        coord[0] / length,
        coord[1] / length,
        coord[2] / length,
    )


def rotate_vector_axis(vector, axis, angle: float) -> Point3:
    """把向量绕单位轴旋转 angle 弧度（Rodrigues 公式）。"""
    x, y, z = (float(value) for value in vector)
    ux, uy, uz = (float(value) for value in axis)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    dot = x * ux + y * uy + z * uz
    cross = (
        uy * z - uz * y,
        uz * x - ux * z,
        ux * y - uy * x,
    )
    return (
        x * cos_a + cross[0] * sin_a + ux * dot * (1.0 - cos_a),
        y * cos_a + cross[1] * sin_a + uy * dot * (1.0 - cos_a),
        z * cos_a + cross[2] * sin_a + uz * dot * (1.0 - cos_a),
    )


def _sticker_slots(slot: int) -> tuple[int, ...]:
    return stickers_of_block(BlockKind.CORNER, slot)


def sticker_cycle(slot: int, turns: int = 1) -> dict[int, int]:
    """旋转后贴纸槽位的去向：``src -> dst``。

    ``turns=1`` 为 +120°，``turns=-1`` 为 -120°。三个贴纸槽位构成
    一个三循环，其他槽位不变。
    """
    if not 0 <= slot < len(CORNER_SLOTS):
        raise ValueError(f"角块槽位必须在 0~{len(CORNER_SLOTS) - 1}：{slot}")
    axis = corner_axis(slot)
    angle = TWIST_ANGLE * (1 if turns >= 0 else -1)
    slots = _sticker_slots(slot)
    mapping: dict[int, int] = {}
    for source in slots:
        normal = STICKER_SLOTS[source].normal
        rotated = rotate_vector_axis(normal, axis, angle)
        target = min(
            slots,
            key=lambda index: sum(
                (STICKER_SLOTS[index].normal[axis_index] - rotated[axis_index])
                ** 2
                for axis_index in range(3)
            ),
        )
        mapping[source] = target
    return mapping


def apply_twist(colors, sticker_ids, slot: int, turns: int = 1):
    """返回旋转后的 ``(colors, sticker_ids)``；块身份不变。"""
    mapping = sticker_cycle(slot, turns)
    new_colors = list(colors)
    new_ids = list(sticker_ids)
    for source, target in mapping.items():
        new_colors[target] = colors[source]
        new_ids[target] = sticker_ids[source]
    return new_colors, new_ids
