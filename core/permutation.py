"""块置换与方向变化：棱块 / 角块置换面板的数据来源。

一次基本旋转只改变 4 个棱块槽位和 4 个角块槽位。本模块把「谁从哪里
去了哪里、方向值前后各是多少」整理成面板可直接绘制的数据。

- 槽位代号：位置固定，例如 ``UR`` / ``UFL``。
- 块代号：块本身还原时所在的槽位代号；打乱后与槽位代号不同。
- 方向值：棱块 0/1，角块 0/1/2；增量分别按模 2、模 3 计算。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .enums import BlockKind
from .layout import (
    BLOCK_SIZE,
    BLOCK_SLOTS,
    BLOCK_SLOTS_BY_KIND,
    FACE_PLANE,
)
from .moves import Move, block_destinations
from .state import corner_orientations, edge_orientations

#: 各类型块在 block_at_slot 里的起始下标
_BASE: dict[BlockKind, int] = {
    BlockKind.EDGE: next(
        index
        for index, slot in enumerate(BLOCK_SLOTS)
        if slot.kind is BlockKind.EDGE
    ),
    BlockKind.CORNER: next(
        index
        for index, slot in enumerate(BLOCK_SLOTS)
        if slot.kind is BlockKind.CORNER
    ),
}

#: 方向值的模（棱块翻转只有 0/1，角块扭转有 0/1/2）
_ORIENT_MOD: dict[BlockKind, int] = {
    BlockKind.EDGE: 2,
    BlockKind.CORNER: 3,
}

#: 面板只关心这两种块
KINDS: tuple[BlockKind, ...] = (BlockKind.EDGE, BlockKind.CORNER)


def slots_of(kind: BlockKind):
    """该类型按槽位下标排列的槽位表。"""
    return BLOCK_SLOTS_BY_KIND[kind]


def slot_code(kind: BlockKind, index: int) -> str:
    """槽位代号，例如棱块 0 -> 'UR'。"""
    return slots_of(kind)[index].code


def piece_code(kind: BlockKind, piece: int) -> str:
    """块代号：块编号就是它还原时所在的槽位下标。"""
    return slots_of(kind)[piece].code


@dataclass(frozen=True)
class PieceMove:
    """一个块在本次旋转中的移动与方向变化。"""

    src: int  # 源槽位下标（该类型内）
    dst: int  # 目标槽位下标（该类型内）
    piece: int  # 块编号（还原时的槽位下标）
    before: int  # 旋转前的方向值
    after: int  # 旋转后的方向值
    delta: int  # 方向增量（已按模取值）


@dataclass(frozen=True)
class PermutationInfo:
    """一次旋转在某一类块上的完整置换信息。"""

    kind: BlockKind
    notation: str
    entries: tuple[PieceMove, ...]
    #: 槽位下标组成的环，例如 90° 是一个 4 环，180° 是两个 2 环
    cycles: tuple[tuple[int, ...], ...]

    @property
    def affected_slots(self) -> tuple[int, ...]:
        """发生移动的槽位下标，按从小到大排列。"""
        return tuple(entry.src for entry in self.entries)

    def entry_at(self, slot: int) -> PieceMove | None:
        for entry in self.entries:
            if entry.src == slot:
                return entry
        return None

    def piece_code_of(self, entry: PieceMove) -> str:
        return piece_code(self.kind, entry.piece)

    def slot_code_of(self, slot: int) -> str:
        return slot_code(self.kind, slot)

    def cubie_ids(self, before_blocks) -> set[int]:
        """返回 4 个移动块在 ``block_at_slot`` 里的全局编号（0~25）。"""
        base = _BASE[self.kind]
        return {
            before_blocks[base + entry.src] for entry in self.entries
        }


def _cycles(entries: tuple[PieceMove, ...]) -> tuple[tuple[int, ...], ...]:
    """把「源槽位 -> 目标槽位」分解成环，环内按实际去向排列。"""
    mapping = {entry.src: entry.dst for entry in entries}
    seen: set[int] = set()
    result: list[tuple[int, ...]] = []
    for start in sorted(mapping):
        if start in seen:
            continue
        cycle: list[int] = []
        slot = start
        while slot not in seen:
            seen.add(slot)
            cycle.append(slot)
            slot = mapping.get(slot, slot)
        result.append(tuple(cycle))
    return tuple(result)


def build_permutation(
    kind: BlockKind,
    move: Move,
    before_blocks,
    before_stickers,
    after_blocks,
    after_stickers,
) -> PermutationInfo:
    """计算一次旋转对指定类型块的影响。

    参数都是完整身份数组：``block_at_slot`` / ``sticker_ids``，长度分别为
    26 和 54。方向值取旋转前、旋转后两份状态。
    """
    if kind not in KINDS:
        raise ValueError(f"不支持的块类型：{kind!r}")
    base = _BASE[kind]
    slots = slots_of(kind)
    mod = _ORIENT_MOD[kind]
    if kind is BlockKind.EDGE:
        before_orient = edge_orientations(before_stickers, before_blocks)
        after_orient = edge_orientations(after_stickers, after_blocks)
    else:
        before_orient = corner_orientations(before_stickers)
        after_orient = corner_orientations(after_stickers)

    dest = block_destinations(move)
    entries: list[PieceMove] = []
    for slot_index, slot in enumerate(slots):
        if slot.coord[move.axis] != move.layer:
            continue
        src_global = base + slot_index
        dst_global = dest[src_global]
        dst = dst_global - base
        piece = before_blocks[src_global] - base
        if after_blocks[dst_global] - base != piece:
            raise ValueError("前后状态与旋转不一致，无法计算置换")
        before = before_orient[slot_index]
        after = after_orient[dst]
        entries.append(
            PieceMove(
                src=slot_index,
                dst=dst,
                piece=piece,
                before=before,
                after=after,
                delta=(after - before) % mod,
            )
        )
    entries.sort(key=lambda entry: entry.src)
    ordered = tuple(entries)
    return PermutationInfo(
        kind=kind,
        notation=move.notation,
        entries=ordered,
        cycles=_cycles(ordered),
    )


def build_permutation_from_snapshots(kind: BlockKind, move: Move, before, after):
    """用两个 CubeSnapshot（前 / 后）计算置换。"""
    return build_permutation(
        kind,
        move,
        before.block_at_slot,
        before.sticker_ids,
        after.block_at_slot,
        after.sticker_ids,
    )


Point3 = tuple[float, float, float]


@dataclass(frozen=True)
class PreviewCurve:
    """3D 预览里一个块的移动曲线。"""

    piece: int
    start: Point3  # 旋转前槽位中心
    middle: Point3  # 中途角度下块的几何中心
    end: Point3  # 目标槽位中心
    #: 曲线在中途角度下绕到块外侧的位置
    curve_middle: Point3
    #: 采样后的平滑轨迹点（包含起点和终点）
    points: tuple[Point3, ...]


def preview_outward(kind: BlockKind) -> float:
    """选中块移动到完全不与面槽位相交所需的径向距离。"""
    coord = slots_of(kind)[0].coord
    axes = sum(1 for value in coord if value)
    return (
        (FACE_PLANE - 1.0 + BLOCK_SIZE / 2.0) * math.sqrt(axes) + 0.05
    )


def _rotate_point(point: Point3, axis: int, angle: float) -> Point3:
    """把三维点绕坐标轴旋转 angle 弧度（与渲染层同一套左手系规则）。"""
    p, q = (axis + 1) % 3, (axis + 2) % 3
    values = [float(value) for value in point]
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    u, v = values[p], values[q]
    values[p] = u * cos_a - v * sin_a
    values[q] = u * sin_a + v * cos_a
    return (values[0], values[1], values[2])


def build_preview_curves(
    kind: BlockKind,
    move: Move,
    info: PermutationInfo,
    outward: float = 0.0,
    samples: int = 24,
) -> tuple[PreviewCurve, ...]:
    """为每个移动的块生成「前槽位中心 → 块中心 → 目标槽位中心」曲线。

    ``outward`` 是选中块向外平移的距离；中途角度固定为总角度的一半，
    因此 90° 旋转停在 45°，180° 旋转停在 90°。
    """
    samples = max(2, int(samples))
    slots = slots_of(kind)
    half_angle = move.angle * 0.5
    curves: list[PreviewCurve] = []
    for entry in info.entries:
        start: Point3 = tuple(
            float(value) for value in slots[entry.src].coord
        )
        end: Point3 = tuple(float(value) for value in slots[entry.dst].coord)
        length = math.sqrt(sum(value * value for value in start))
        unit = (
            tuple(value / length for value in start)
            if length > 1e-9
            else (0.0, 0.0, 0.0)
        )
        block_center = tuple(
            start[index] + unit[index] * outward for index in range(3)
        )
        middle = _rotate_point(block_center, move.axis, half_angle)
        # 曲线绕到块的外侧，不穿过块的中心。
        radial_half = BLOCK_SIZE / 2.0 * math.sqrt(
            sum(1 for value in start if value)
        )
        curve_outward = outward + radial_half + 0.12
        curve_middle = _rotate_point(
            tuple(
                start[index] + unit[index] * curve_outward
                for index in range(3)
            ),
            move.axis,
            half_angle,
        )
        # 沿真实运动轨迹采样：一边旋转，一边向外鼓出再收回。
        points = tuple(
            _rotate_point(
                tuple(
                    start[index]
                    + unit[index] * curve_outward * math.sin(math.pi * t)
                    for index in range(3)
                ),
                move.axis,
                move.angle * t,
            )
            for t in (index / samples for index in range(samples + 1))
        )
        curves.append(
            PreviewCurve(
                piece=entry.piece,
                start=start,
                middle=middle,
                end=end,
                curve_middle=curve_middle,
                points=points,
            )
        )
    return tuple(curves)
