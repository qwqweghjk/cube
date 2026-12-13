"""魔方逻辑状态：位置数组、方向数组、方向总和、六个坐标、状态分类。

输入是"身份"状态，而不是颜色：

- ``block_at_slot[槽位] = 块编号``（编号 = 还原时所在的槽位下标）
- ``sticker_ids[槽位] = 贴纸编号``（编号 = 还原时所在的贴纸槽位下标）

方向和位置的定义与参考实现 ``kociemba/cubiecube.py`` 一致：

- 角块位置从前面的面的顺序是 ``slot.code`` 的字母顺序（URF → U, R, F），
  这个顺序就是"U/D → 顺时针下一个 → 再下一个"
- 角块方向 = U/D 贴纸在这个顺序里的下标
- 棱块方向 = 位置上两张贴纸的原生面顺序，和棱块代号的字母顺序一致时 0，相反时 1
- 位置数组按下标（槽位）索引，``cp[槽位] = 角块编号``
"""

from __future__ import annotations

from dataclasses import dataclass
from math import comb

from .enums import BlockKind, Color
from .layout import BLOCK_SLOTS_BY_KIND, STICKER_SLOTS
from .moves import permute
from .solver.model import CubieCube, verify_cubie_cube
from .symmetry import Symmetry
from .symmetry import block_destinations as symmetry_block_destinations
from .symmetry import mirrors as symmetry_mirrors
from .symmetry import rotations as symmetry_rotations
from .symmetry import sticker_destinations as symmetry_sticker_destinations

_CORNERS = BLOCK_SLOTS_BY_KIND[BlockKind.CORNER]  # 8，BLOCK_SLOTS 里下标 18~25
_EDGES = BLOCK_SLOTS_BY_KIND[BlockKind.EDGE]  # 12，BLOCK_SLOTS 里下标 6~17
_CORNER_BASE = 18
_EDGE_BASE = 6

#: 六个中心块贴纸下标 -> 标准颜色
_CENTER_COLORS = {
    4: Color.U,
    13: Color.R,
    22: Color.F,
    31: Color.D,
    40: Color.L,
    49: Color.B,
}


@dataclass(frozen=True)
class CenterSymmetry:
    """把当前配色变回标准中心配色的对称操作。"""

    kind: str
    symmetry: Symmetry
    facelets: tuple[Color | None, ...]


def find_center_symmetry(colors) -> "CenterSymmetry | None":
    """判断配色是否由标准配色经过整体旋转 / 镜像得到。

    返回的 ``symmetry`` 是把当前配色变回标准中心配色的操作：
    ``kind`` 为 ``rotation`` 时状态合法（只是整体转向了），为 ``mirror``
    时是镜像状态，无法用正常转动还原。中心配色本来就是标准配色时返回
    ``None``。
    """
    values = list(colors)
    if len(values) != 54 or any(value is None for value in values):
        return None
    if all(values[slot] == color for slot, color in _CENTER_COLORS.items()):
        return None
    for symmetry in symmetry_rotations() + symmetry_mirrors():
        dest = symmetry_sticker_destinations(symmetry)
        mapped = permute(values, dest)
        if all(
            mapped[slot] == color for slot, color in _CENTER_COLORS.items()
        ):
            return CenterSymmetry(symmetry.kind, symmetry, tuple(mapped))
    return None

#: (块类型, 块下标, 面) -> 该块在该面上的贴纸槽位
_STICKER_SLOT_OF: dict[tuple[BlockKind, int, str], int] = {}
for _slot in STICKER_SLOTS:
    _kind, _index = _slot.owner
    _STICKER_SLOT_OF[(_kind, _index, _slot.face)] = _slot.index

#: 每个角块位置的三个贴纸：(面, 贴纸槽位)，顺序即 slot.code 的字母顺序
_CORNER_STICKERS: list[list[tuple[str, int]]] = [
    [
        (face, _STICKER_SLOT_OF[(BlockKind.CORNER, pos, face)])
        for face in slot.code
    ]
    for pos, slot in enumerate(_CORNERS)
]

#: 每个棱块位置的两个贴纸：(面, 贴纸槽位)，第一张决定方向
_EDGE_STICKERS: list[list[tuple[str, int]]] = [
    [
        (face, _STICKER_SLOT_OF[(BlockKind.EDGE, pos, face)])
        for face in slot.code
    ]
    for pos, slot in enumerate(_EDGES)
]


# =============================================================================
# 位置与方向
# =============================================================================


def corner_positions(block_at_slot: list[int]) -> list[int]:
    """``cp[槽位] = 角块编号``（0~7）。"""
    return [block_at_slot[_CORNER_BASE + pos] - _CORNER_BASE for pos in range(8)]


def edge_positions(block_at_slot: list[int]) -> list[int]:
    """``ep[槽位] = 棱块编号``（0~11）。"""
    return [block_at_slot[_EDGE_BASE + pos] - _EDGE_BASE for pos in range(12)]


def corner_orientations(sticker_ids: list[int]) -> list[int]:
    """``co[槽位]``：U/D 贴纸在该位置三张中的顺时针序号（0/1/2）。"""
    co = [0] * 8
    for pos, entries in enumerate(_CORNER_STICKERS):
        for k, (_face, slot) in enumerate(entries):
            sticker = STICKER_SLOTS[sticker_ids[slot]]
            if sticker.face in ("U", "D"):
                co[pos] = k
                break
    return co


def edge_orientations(sticker_ids: list[int], block_at_slot: list[int]) -> list[int]:
    """``eo[槽位]``：两张贴纸的原生面顺序是否和棱块代号一致。

    棱块 FR 在两面的原生顺序是 (F, R)；如果当前这个位置上，位置的第一面
    放的是 F 原生贴纸、第二面放的是 R 原生贴纸，方向值就是 0，否则是 1。
    只看第一张会在 "顺序被打乱但第一张恰好对" 的情况下出错，所以要成对比。
    """
    eo = [0] * 12
    for pos, entries in enumerate(_EDGE_STICKERS):
        cubie = block_at_slot[_EDGE_BASE + pos] - _EDGE_BASE
        code = _EDGES[cubie].code
        homes = []
        for _face, slot in entries:
            homes.append(STICKER_SLOTS[sticker_ids[slot]].face)
        eo[pos] = 0 if tuple(homes) == tuple(code) else 1
    return eo


# =============================================================================
# 坐标
# =============================================================================


def twist(co: list[int]) -> int:
    return sum(co[i] * 3 ** (6 - i) for i in range(7))


def flip(eo: list[int]) -> int:
    return sum(eo[i] * 2 ** (10 - i) for i in range(11))


def slice_coord(ep: list[int]) -> int:
    """中层棱（编号 8~11）落到哪些位置，按需求文档的组合数算法。"""
    value = 0
    found = 0
    for pos in range(11, -1, -1):
        if ep[pos] >= 8:
            value += comb(11 - pos, found + 1)
            found += 1
    return value


def permutation_rank(perm) -> int:
    """Lehmer 编码，算法与参考实现 ``coordcube.get_corners`` 一致。

    逐位循环左移直到该位置归位，把循环次数按阶乘进制累加。
    还原置换的编号为 0。
    """
    values = list(perm)
    n = len(values)
    if sorted(values) != list(range(n)):
        raise ValueError(f"置换必须恰好包含 0..{n - 1}：{values}")
    rank = 0
    for j in range(n - 1, 0, -1):
        turns = 0
        while values[j] != j:
            values[0 : j + 1] = values[1 : j + 1] + [values[0]]
            turns += 1
        rank = (j + 1) * rank + turns
    return rank


def permutation_parity(perm) -> int:
    """逆序数奇偶：0 偶、1 奇。"""
    inversions = sum(
        1
        for i in range(len(perm))
        for j in range(i + 1, len(perm))
        if perm[i] > perm[j]
    )
    return inversions % 2


# =============================================================================
# 状态汇总
# =============================================================================


@dataclass(frozen=True)
class CubeState:
    cp: tuple[int, ...]
    ep: tuple[int, ...]
    co: tuple[int, ...]
    eo: tuple[int, ...]
    corner_twist: int
    edge_flip: int
    slice: int
    corner_perm: int
    edge_perm: int | None
    slice_perm: int | None
    corner_orientation_sum: int
    edge_orientation_sum: int
    solved: bool
    legal: bool
    g1: bool
    status: str
    symmetry_kind: str | None = None
    symmetry_name: str = ""


def normalize_state(block_at_slot: list[int], sticker_ids: list[int]):
    """用对称操作把中心块转回原位。

    整体旋转和镜像都只改变观察视角、不改变魔方本身，所以逻辑状态要先按
    中心块的朝向归一化；这样做完整体操作前后，逻辑状态面板显示的内容一致。
    """
    for symmetry in symmetry_rotations() + symmetry_mirrors():
        dest = symmetry_block_destinations(symmetry)
        if all(block_at_slot[i] == dest[i] for i in range(6)):
            return (
                permute(block_at_slot, dest),
                permute(sticker_ids, symmetry_sticker_destinations(symmetry)),
            )
    return list(block_at_slot), list(sticker_ids)


def compute(block_at_slot: list[int], sticker_ids: list[int]) -> CubeState:
    """由块/贴纸身份算出完整逻辑状态（按中心块朝向归一化后）。"""
    block_at_slot, sticker_ids = normalize_state(block_at_slot, sticker_ids)
    cp = corner_positions(block_at_slot)
    ep = edge_positions(block_at_slot)
    co = corner_orientations(sticker_ids)
    eo = edge_orientations(sticker_ids, block_at_slot)

    corner_twist = twist(co)
    edge_flip = flip(eo)
    slice_value = slice_coord(ep)
    corner_perm = permutation_rank(cp)
    # 与参考实现一致：棱块排列只编号 8 个 U/D 棱，中层棱单独编号。
    # 这两个坐标只有在四个中层棱都在中层位置（slice == 0）时才有定义。
    if slice_value == 0:
        edge_perm = permutation_rank(ep[:8])
        slice_perm = permutation_rank([cubie - 8 for cubie in ep[8:12]])
    else:
        edge_perm = None
        slice_perm = None

    co_sum = sum(co)
    eo_sum = sum(eo)
    valid_permutations = sorted(cp) == list(range(8)) and sorted(ep) == list(range(12))
    legal = (
        valid_permutations
        and co_sum % 3 == 0
        and eo_sum % 2 == 0
        and permutation_parity(cp) == permutation_parity(ep)
    )
    solved = (
        cp == list(range(8))
        and ep == list(range(12))
        and co == [0] * 8
        and eo == [0] * 12
    )
    g1 = co == [0] * 8 and eo == [0] * 12 and slice_value == 0

    if not legal:
        status = "非法状态"
    elif solved:
        status = "还原态"
    elif g1:
        status = "G1"
    else:
        status = "一般状态"

    return CubeState(
        cp=tuple(cp),
        ep=tuple(ep),
        co=tuple(co),
        eo=tuple(eo),
        corner_twist=corner_twist,
        edge_flip=edge_flip,
        slice=slice_value,
        corner_perm=corner_perm,
        edge_perm=edge_perm,
        slice_perm=slice_perm,
        corner_orientation_sum=co_sum,
        edge_orientation_sum=eo_sum,
        solved=solved,
        legal=legal,
        g1=g1,
        status=status,
    )


def compute_colors(colors) -> CubeState:
    """由 54 张贴纸颜色计算逻辑状态。

    和求解器使用同一套合法性规则：填色完整、每种颜色 9 张、中心块标准配色、
    排列/方向/奇偶性都合法。这样展开图直接填色后，状态面板不会再用旧的
    块身份数据误判为“合法”。
    """
    normalized: list[Color | None] = []
    try:
        values = list(colors)
    except TypeError:
        values = []
    for color in values:
        if color is None:
            normalized.append(None)
        else:
            try:
                normalized.append(Color(int(color)))
            except (TypeError, ValueError):
                normalized.append(None)
    if len(normalized) != 54:
        normalized = (normalized + [None] * 54)[:54]

    symmetric = find_center_symmetry(normalized)
    facelets = list(symmetric.facelets) if symmetric is not None else normalized
    complete = all(color is not None for color in facelets)
    counts_ok = complete and all(
        facelets.count(color) == 9 for color in Color
    )
    centers_ok = all(
        facelets[index] == color
        for index, color in _CENTER_COLORS.items()
    )
    cube = CubieCube.from_facelets(facelets)
    legal = bool(
        complete
        and counts_ok
        and centers_ok
        and verify_cubie_cube(cube)
    )
    # 镜像得到的状态即使"转回来"是合法状态，也不能由正常转动还原
    if symmetric is not None and symmetric.kind == "mirror":
        legal = False

    cp = list(cube.cp)
    co = list(cube.co)
    ep = list(cube.ep)
    eo = list(cube.eo)
    co_sum = sum(co)
    eo_sum = sum(eo)
    corner_twist = twist(co) if all(value >= 0 for value in co) else 0
    edge_flip = flip(eo) if all(value >= 0 for value in eo) else 0
    slice_value = slice_coord(ep) if all(value >= 0 for value in ep) else 0
    try:
        corner_perm = permutation_rank(cp)
    except ValueError:
        corner_perm = -1
    if slice_value == 0 and all(value >= 0 for value in ep):
        try:
            edge_perm = permutation_rank(ep[:8])
        except ValueError:
            edge_perm = None
        try:
            slice_perm = permutation_rank(
                [value - 8 for value in ep[8:12]]
            )
        except ValueError:
            slice_perm = None
    else:
        edge_perm = None
        slice_perm = None

    solved = bool(
        legal
        and cp == list(range(8))
        and co == [0] * 8
        and ep == list(range(12))
        and eo == [0] * 12
    )
    g1 = bool(
        legal
        and co == [0] * 8
        and eo == [0] * 12
        and slice_value == 0
    )
    if symmetric is not None:
        status = "对称状态"
    elif not legal:
        status = "非法状态"
    elif solved:
        status = "还原态"
    elif g1:
        status = "G1"
    else:
        status = "一般状态"

    return CubeState(
        cp=tuple(cp),
        ep=tuple(ep),
        co=tuple(co),
        eo=tuple(eo),
        corner_twist=corner_twist,
        edge_flip=edge_flip,
        slice=slice_value,
        corner_perm=corner_perm,
        edge_perm=edge_perm,
        slice_perm=slice_perm,
        corner_orientation_sum=co_sum,
        edge_orientation_sum=eo_sum,
        solved=solved,
        legal=legal,
        g1=g1,
        status=status,
        symmetry_kind=None if symmetric is None else symmetric.kind,
        symmetry_name="" if symmetric is None else symmetric.symmetry.name,
    )
