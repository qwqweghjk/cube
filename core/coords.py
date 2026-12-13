"""六个坐标的换算，以及按 16 个对称操作的压缩坐标。

坐标（与参考实现一致）：

- ``twist``       角块方向 0~2186
- ``flip``        棱块方向 0~2047
- ``slice``       中层棱位置 0~494
- ``corners``     角块排列 0~40319
- ``ud_edges``    棱块排列（8 个 U/D 棱）0~40319
- ``slice_sorted`` 中层棱排列 0~23（仅当中层棱都在中层时）

压缩坐标：保持 U/D 轴不变的 16 个对称操作把坐标归到一起，
等价坐标排序后取最小值就是压缩值。
"""

from __future__ import annotations

from math import comb

from .enums import BlockKind
from .layout import BLOCK_SLOTS_BY_KIND, STICKER_SLOTS
from .moves import permute
from .state import (
    corner_orientations,
    corner_positions,
    edge_orientations,
    edge_positions,
    flip as flip_coord,
    permutation_rank,
    slice_coord,
    twist as twist_coord,
)
from .symmetry import (
    block_destinations,
    mirrors,
    rotations,
    sticker_destinations,
)

#: 坐标类型，顺序与查询面板一致
KINDS: tuple[tuple[str, str], ...] = (
    ("twist", "角块方向"),
    ("flip", "棱块方向"),
    ("slice", "中层棱位置"),
    ("corners", "角块排列"),
    ("ud_edges", "棱块排列"),
    ("slice_sorted", "中层棱排列"),
)

KIND_LABELS = dict(KINDS)

#: 每种坐标数组的说明（查询面板提示用）
ARRAY_HINTS = {
    "twist": "8 个 0~2 的数（co）",
    "flip": "12 个 0~1 的数（eo）",
    "slice": "12 个数（ep 排列）",
    "corners": "8 个数（cp 排列，0~7）",
    "ud_edges": "8 个数（前 8 个棱块排列，0~7）",
    "slice_sorted": "4 个数（中层棱顺序，0~3）",
}

_CORNERS = BLOCK_SLOTS_BY_KIND[BlockKind.CORNER]
_EDGES = BLOCK_SLOTS_BY_KIND[BlockKind.EDGE]

#: (块类型, 块下标, 面) -> 贴纸槽位（贴纸身份就等于还原时所在的槽位）
_STICKER_SLOT_OF: dict[tuple[BlockKind, int, str], int] = {}
for _slot in STICKER_SLOTS:
    _kind, _index = _slot.owner
    _STICKER_SLOT_OF[(_kind, _index, _slot.face)] = _slot.index


# =============================================================================
# 坐标 -> 数组
# =============================================================================


def set_twist(value: int) -> list[int]:
    co = [0] * 8
    parity = 0
    for i in range(6, -1, -1):
        co[i] = value % 3
        parity += co[i]
        value //= 3
    co[7] = (3 - parity % 3) % 3
    return co


def set_flip(value: int) -> list[int]:
    eo = [0] * 12
    parity = 0
    for i in range(10, -1, -1):
        eo[i] = value % 2
        parity += eo[i]
        value //= 2
    eo[11] = (2 - parity % 2) % 2
    return eo


def set_slice(value: int) -> list[int]:
    ep = [-1] * 12
    slice_edges = [8, 9, 10, 11]
    other_edges = [0, 1, 2, 3, 4, 5, 6, 7]
    remaining = value
    count = 4
    for j in range(12):
        if remaining - comb(11 - j, count) >= 0:
            ep[j] = slice_edges[4 - count]
            remaining -= comb(11 - j, count)
            count -= 1
    index = 0
    for j in range(12):
        if ep[j] == -1:
            ep[j] = other_edges[index]
            index += 1
    return ep


def _rotate_right(values: list[int], start: int, end: int) -> None:
    last = values[end]
    for i in range(end, start, -1):
        values[i] = values[i - 1]
    values[start] = last


def set_corners(value: int) -> list[int]:
    cp = list(range(8))
    for j in range(1, 8):
        turns = value % (j + 1)
        value //= j + 1
        while turns > 0:
            _rotate_right(cp, 0, j)
            turns -= 1
    return cp


def set_ud_edges(value: int) -> list[int]:
    ep = list(range(12))
    for j in range(1, 8):
        turns = value % (j + 1)
        value //= j + 1
        while turns > 0:
            _rotate_right(ep, 0, j)
            turns -= 1
    return ep


def set_slice_sorted(value: int) -> list[int]:
    middle = [8, 9, 10, 11]
    remaining = value
    j = 1
    while j < 4:
        turns = remaining % (j + 1)
        remaining //= j + 1
        while turns > 0:
            _rotate_right(middle, 0, j)
            turns -= 1
        j += 1
    ep = list(range(12))
    ep[8:12] = middle
    return ep


def arrays_from_coordinate(kind: str, value: int) -> tuple[list[int], list[int], list[int], list[int]]:
    """坐标 -> 完整数组 (cp, co, ep, eo)；其他坐标取还原态。"""
    cp = list(range(8))
    co = [0] * 8
    ep = list(range(12))
    eo = [0] * 12
    if kind == "twist":
        co = set_twist(value)
    elif kind == "flip":
        eo = set_flip(value)
    elif kind == "slice":
        ep = set_slice(value)
    elif kind == "corners":
        cp = set_corners(value)
    elif kind == "ud_edges":
        ep = set_ud_edges(value)
    elif kind == "slice_sorted":
        ep = set_slice_sorted(value)
    else:
        raise ValueError(f"未知坐标类型：{kind}")
    return cp, co, ep, eo


def coordinate_to_array(kind: str, value: int) -> list[int]:
    """坐标 -> 面板上显示的数组（各坐标对应的那一段）。"""
    cp, co, ep, eo = arrays_from_coordinate(kind, value)
    if kind == "twist":
        return co
    if kind == "flip":
        return eo
    if kind == "slice":
        return ep
    if kind == "corners":
        return cp
    if kind == "ud_edges":
        return ep[:8]
    return [cubie - 8 for cubie in ep[8:12]]


# =============================================================================
# 数组 -> 坐标
# =============================================================================


def array_to_coordinate(kind: str, values: list[int]) -> int:
    if kind == "twist":
        return twist_coord(_check_values(values, 8, 0, 2))
    if kind == "flip":
        return flip_coord(_check_values(values, 12, 0, 1))
    if kind == "slice":
        return slice_coord(_check_permutation(values, 12))
    if kind == "corners":
        return permutation_rank(_check_permutation(values, 8))
    if kind == "ud_edges":
        return permutation_rank(_check_permutation(values, 8))
    if kind == "slice_sorted":
        return permutation_rank(_check_permutation(values, 4))
    raise ValueError(f"未知坐标类型：{kind}")


def _check_values(values, length: int, low: int, high: int) -> list[int]:
    if len(values) != length:
        raise ValueError(f"需要 {length} 个数")
    result = [int(v) for v in values]
    if any(v < low or v > high for v in result):
        raise ValueError(f"每个数必须在 {low}~{high} 之间")
    return result


def _check_permutation(values, length: int) -> list[int]:
    result = _check_values(values, length, 0, length - 1)
    if sorted(result) != list(range(length)):
        raise ValueError(f"需要 0~{length - 1} 的一个排列")
    return result


# =============================================================================
# 数组 <-> 贴纸身份
# =============================================================================


def identities_from_arrays(cp, co, ep, eo):
    """由块级数组还原出 (block_at_slot, sticker_ids)。

    贴纸编号约定等于还原时所在的贴纸槽位下标；角块朝向 co 表示
    U/D 贴纸在位置三张里的下标，棱块朝向 eo 表示两张贴纸是否对调。
    """
    blocks = list(range(26))
    stickers = list(range(54))

    for pos in range(8):
        cubie = cp[pos]
        blocks[18 + pos] = 18 + cubie
        position_faces = _CORNERS[pos].code
        cubie_faces = _CORNERS[cubie].code
        for k in range(3):
            face = position_faces[(co[pos] + k) % 3]
            home = cubie_faces[k]
            stickers[_STICKER_SLOT_OF[(BlockKind.CORNER, pos, face)]] = (
                _STICKER_SLOT_OF[(BlockKind.CORNER, cubie, home)]
            )

    for pos in range(12):
        cubie = ep[pos]
        blocks[6 + pos] = 6 + cubie
        position_faces = _EDGES[pos].code
        cubie_faces = _EDGES[cubie].code
        for k in range(2):
            face = position_faces[(eo[pos] + k) % 2]
            home = cubie_faces[k]
            stickers[_STICKER_SLOT_OF[(BlockKind.EDGE, pos, face)]] = (
                _STICKER_SLOT_OF[(BlockKind.EDGE, cubie, home)]
            )

    return blocks, stickers


def arrays_from_identities(block_at_slot, sticker_ids):
    """(block_at_slot, sticker_ids) -> (cp, co, ep, eo)。"""
    return (
        corner_positions(block_at_slot),
        corner_orientations(sticker_ids),
        edge_positions(block_at_slot),
        edge_orientations(sticker_ids, block_at_slot),
    )


# =============================================================================
# 16 个对称操作与压缩坐标
# =============================================================================


def _ud_preserving_symmetries():
    """保持 U/D 轴（中心块 U、D 仍在原位）的 16 个对称操作。"""
    result = []
    for symmetry in rotations() + mirrors():
        dest = block_destinations(symmetry)
        if {dest[0], dest[3]} == {0, 3}:
            result.append(symmetry)
    return result


_UD_SYMMETRIES = _ud_preserving_symmetries()

if len(_UD_SYMMETRIES) != 16:  # pragma: no cover - 自检
    raise RuntimeError(f"保持 U/D 轴的对称操作应为 16 个，实际 {len(_UD_SYMMETRIES)}")


def ud_symmetry_count() -> int:
    """压缩坐标用的对称操作个数（16）。"""
    return len(_UD_SYMMETRIES)


def equivalent_coordinates(kind: str, value: int) -> list[int]:
    """16 个对称操作下与原坐标等价的所有坐标，从小到大排序。"""
    cp, co, ep, eo = arrays_from_coordinate(kind, value)
    blocks, stickers = identities_from_arrays(cp, co, ep, eo)
    found = set()
    for symmetry in _UD_SYMMETRIES:
        moved_blocks = permute(blocks, block_destinations(symmetry))
        moved_stickers = permute(stickers, sticker_destinations(symmetry))
        cp2, co2, ep2, eo2 = arrays_from_identities(moved_blocks, moved_stickers)
        found.add(get_coordinate(kind, cp2, co2, ep2, eo2))
    return sorted(found)


def compressed_coordinate(kind: str, value: int) -> int:
    """压缩坐标：等价坐标里的最小值。"""
    return equivalent_coordinates(kind, value)[0]


def get_coordinate(kind: str, cp, co, ep, eo) -> int:
    if kind == "twist":
        return twist_coord(list(co))
    if kind == "flip":
        return flip_coord(list(eo))
    if kind == "slice":
        return slice_coord(list(ep))
    if kind == "corners":
        return permutation_rank(list(cp))
    if kind == "ud_edges":
        return permutation_rank(list(ep[:8]))
    if kind == "slice_sorted":
        return permutation_rank([cubie - 8 for cubie in ep[8:12]])
    raise ValueError(f"未知坐标类型：{kind}")


#: 坐标的取值范围（闭区间上界），查询面板校验用
COORDINATE_MAX = {
    "twist": 3**7 - 1,
    "flip": 2**11 - 1,
    "slice": 494,
    "corners": 40319,
    "ud_edges": 40319,
    "slice_sorted": 23,
}


def sanity_check() -> None:
    assert len(_UD_SYMMETRIES) == 16
    for kind, _label in KINDS:
        samples = [0, 1, COORDINATE_MAX[kind]]
        if kind in ("twist", "flip", "slice", "slice_sorted"):
            samples = list(range(0, min(COORDINATE_MAX[kind] + 1, 300)))
        for value in samples:
            arrays = arrays_from_coordinate(kind, value)
            assert get_coordinate(kind, *arrays) == value, (kind, value)
            array_view = coordinate_to_array(kind, value)
            assert array_to_coordinate(kind, array_view) == value, (kind, value)
            equivalents = equivalent_coordinates(kind, value)
            assert equivalents[0] <= value <= equivalents[-1]
            assert compressed_coordinate(kind, value) == equivalents[0]


if __name__ == "__main__":
    sanity_check()
    print("坐标与压缩坐标自检通过")
    print(f"保持 U/D 轴的对称操作：{len(_UD_SYMMETRIES)} 个")
    for kind, label in KINDS:
        print(f"  {label:<8} 范围 0~{COORDINATE_MAX[kind]}")
