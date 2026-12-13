"""棱块原地翻转 180°：轴、贴纸交换与状态提交。

棱块围绕「从魔方中心指向该棱块」的对角线旋转 180°。块本身仍在原槽位，
两张贴纸互换；本模块只处理纯数据，供渲染层动画结束时提交颜色和贴纸身份。
"""

from __future__ import annotations

import math

from .corner_twist import rotate_vector_axis
from .enums import BlockKind
from .layout import BLOCK_SLOTS, EDGE_SLOTS, STICKER_SLOTS, stickers_of_block

#: 棱块在 block_at_slot 里的起始下标
EDGE_BASE = BLOCK_SLOTS.index(EDGE_SLOTS[0])

#: 翻转角度
FLIP_ANGLE = math.pi

Point3 = tuple[float, float, float]


def edge_axis(slot: int) -> Point3:
    """从魔方中心指向该棱块槽位的单位向量。"""
    coord = EDGE_SLOTS[slot].coord
    length = math.sqrt(sum(value * value for value in coord))
    return (
        coord[0] / length,
        coord[1] / length,
        coord[2] / length,
    )


def sticker_cycle(slot: int) -> dict[int, int]:
    """翻转后贴纸槽位的去向：``src -> dst``，两张贴纸互换。"""
    if not 0 <= slot < len(EDGE_SLOTS):
        raise ValueError(f"棱块槽位必须在 0~{len(EDGE_SLOTS) - 1}：{slot}")
    axis = edge_axis(slot)
    slots = stickers_of_block(BlockKind.EDGE, slot)
    mapping: dict[int, int] = {}
    for source in slots:
        normal = STICKER_SLOTS[source].normal
        rotated = rotate_vector_axis(normal, axis, FLIP_ANGLE)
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


def apply_flip(colors, sticker_ids, slot: int):
    """返回翻转后的 ``(colors, sticker_ids)``；块身份不变。"""
    mapping = sticker_cycle(slot)
    new_colors = list(colors)
    new_ids = list(sticker_ids)
    for source, target in mapping.items():
        new_colors[target] = colors[source]
        new_ids[target] = sticker_ids[source]
    return new_colors, new_ids


__all__ = [
    "EDGE_BASE",
    "FLIP_ANGLE",
    "apply_flip",
    "edge_axis",
    "sticker_cycle",
]
