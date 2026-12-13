"""二阶魔方状态模型（纯 Python，不依赖 Qt）。

二阶魔方只有 8 个角块、24 张贴纸，恰好是三阶模型的“角块子集”：

- 8 个角块槽位：直接复用 ``core.layout`` 的 ``CORNER_SLOTS``（URF…DRB）
- 24 张贴纸槽位：每个角块 3 张，按代号字母顺序排列（URF → U, R, F）
- 18 种基本旋转：复用 ``core.moves.block_destinations / sticker_destinations``，
  只取角块部分，预计算成 8 和 24 的置换表

状态沿用三阶的“身份模型”：

- ``blocks[槽位] = 块编号``，块编号 = 还原时所在的角块槽位下标
- ``stickers[槽位] = 贴纸编号``，贴纸编号 = 还原时所在的贴纸槽位下标

因此“颜色”不是状态的一部分，颜色只是贴纸编号的派生属性。这和
``core.state`` / ``render.gl_widget`` 的做法一致。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from core.enums import BlockKind, Color
from core.layout import BLOCK_SLOTS_BY_KIND, FACE_ORDER, STICKER_SLOTS
from core.layout import kociemba_stickers_of_block
from core.moves import (
    Move,
    block_destinations,
    permute,
    random_moves,
    sticker_destinations,
)

# ---------------------------------------------------------------------------
# 槽位/贴纸表
# ---------------------------------------------------------------------------

#: 8 个角块槽位，下标 0~7，代号 URF UFL ULB UBR DFR DLF DBL DRB
CORNER_SLOTS = BLOCK_SLOTS_BY_KIND[BlockKind.CORNER]

#: 角块在 BLOCK_SLOTS 里的起始下标（中心 0~5、棱 6~17、角 18~25）
CORNER_BASE = 18

#: 每个角块位置上的 3 张贴纸（全局贴纸下标，按代号字母顺序）
CORNER_STICKERS: tuple[tuple[int, int, int], ...] = tuple(
    kociemba_stickers_of_block(BlockKind.CORNER, p) for p in range(8)
)

#: 24 张角块贴纸的本地顺序：按位置分组，组内按代号字母顺序
LOCAL_STICKERS: tuple[int, ...] = tuple(
    sticker for group in CORNER_STICKERS for sticker in group
)

#: 全局贴纸下标 -> 本地下标
_LOCAL_INDEX: dict[int, int] = {
    sticker: index for index, sticker in enumerate(LOCAL_STICKERS)
}

#: (位置, 面) -> 本地贴纸下标。渲染时用来找“某个位置某个外表面上的贴纸”
STICKER_AT: tuple[dict[str, int], ...] = tuple(
    {
        STICKER_SLOTS[sticker].face: 3 * position + k
        for k, sticker in enumerate(CORNER_STICKERS[position])
    }
    for position in range(8)
)

#: 六个面各自的 2x2 展开图：face -> [[本地贴纸下标 x4], ...]
FACE_GRIDS: dict[str, list[list[int]]] = {face: [[-1, -1], [-1, -1]] for face in FACE_ORDER}
for _local, _sticker in enumerate(LOCAL_STICKERS):
    _slot = STICKER_SLOTS[_sticker]
    _row, _col = _slot.row_col
    FACE_GRIDS[_slot.face][_row // 2][_col // 2] = _local
for _face, _grid in FACE_GRIDS.items():
    if any(index < 0 for row in _grid for index in row):
        raise AssertionError(f"{_face} 面的 2x2 展开图不完整：{_grid}")


# ---------------------------------------------------------------------------
# 18 种旋转的置换表
# ---------------------------------------------------------------------------


def _build_move_tables():
    block_perms: dict[tuple[str, int], tuple[int, ...]] = {}
    sticker_perms: dict[tuple[str, int], tuple[int, ...]] = {}
    for face in FACE_ORDER:
        for turns in (1, 2, -1):
            move = Move(face, turns)
            block_dest = block_destinations(move)
            block_perm = tuple(
                block_dest[CORNER_BASE + position] - CORNER_BASE
                for position in range(8)
            )
            sticker_dest = sticker_destinations(move)
            sticker_perm = tuple(
                _LOCAL_INDEX[sticker_dest[sticker]] for sticker in LOCAL_STICKERS
            )
            block_perms[(face, turns)] = block_perm
            sticker_perms[(face, turns)] = sticker_perm
    return block_perms, sticker_perms


_BLOCK_PERMS, _STICKER_PERMS = _build_move_tables()


def move_permutations(move: Move) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """一次旋转的 (8 个块置换, 24 张贴纸置换)，供求解器复用。"""
    key = (move.face, move.turns)
    return _BLOCK_PERMS[key], _STICKER_PERMS[key]


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Cube2State:
    """二阶魔方状态：8 个块身份 + 24 张贴纸身份。"""

    blocks: tuple[int, ...]
    stickers: tuple[int, ...]

    def __post_init__(self) -> None:
        if len(self.blocks) != 8:
            raise ValueError(f"需要 8 个块，实际 {len(self.blocks)} 个")
        if len(self.stickers) != 24:
            raise ValueError(f"需要 24 张贴纸，实际 {len(self.stickers)} 个")
        if sorted(self.blocks) != list(range(8)):
            raise ValueError("块身份必须是 0~7 的一个排列")
        if sorted(self.stickers) != sorted(LOCAL_STICKERS):
            raise ValueError("贴纸身份必须是 24 个角块贴纸的一个排列")


def solved_state() -> Cube2State:
    """还原态。"""
    return Cube2State(tuple(range(8)), LOCAL_STICKERS)


def apply_move(state: Cube2State, move: Move) -> Cube2State:
    """返回旋转一次后的状态（不修改入参）。"""
    block_perm, sticker_perm = move_permutations(move)
    return Cube2State(
        tuple(permute(list(state.blocks), block_perm)),
        tuple(permute(list(state.stickers), sticker_perm)),
    )


def apply_algorithm(state: Cube2State, moves) -> Cube2State:
    """依次执行一串旋转。"""
    for move in moves:
        state = apply_move(state, move)
    return state


def apply_symmetry(state: Cube2State, symmetry) -> Cube2State:
    """整体旋转 / 镜像：只改变观察视角，不改变魔方本身。"""
    from core.symmetry import block_destinations as symmetry_blocks
    from core.symmetry import sticker_destinations as symmetry_stickers

    block_dest = symmetry_blocks(symmetry)
    sticker_dest = symmetry_stickers(symmetry)
    blocks = [0] * 8
    for position in range(8):
        destination = block_dest[CORNER_BASE + position] - CORNER_BASE
        blocks[destination] = state.blocks[position]
    stickers = [0] * 24
    for source, sticker in enumerate(LOCAL_STICKERS):
        stickers[_LOCAL_INDEX[sticker_dest[sticker]]] = state.stickers[source]
    return Cube2State(tuple(blocks), tuple(stickers))


def symmetry_sticker_permutation(symmetry) -> tuple[int, ...]:
    """整体对称操作在 24 张角块贴纸上的置换（本地下标）。"""
    from core.symmetry import sticker_destinations as symmetry_stickers

    destinations = symmetry_stickers(symmetry)
    return tuple(
        _LOCAL_INDEX[destinations[sticker]] for sticker in LOCAL_STICKERS
    )


def cp_co(state: Cube2State) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """角块位置数组与朝向数组，约定与三阶 ``core.state`` 一致。

    ``cp[位置] = 角块编号``；``co[位置]`` = U/D 贴纸在该位置三张贴纸里的
    顺时针序号（0/1/2）。
    """
    co = []
    for position in range(8):
        orientation = 0
        for k in range(3):
            sticker = state.stickers[3 * position + k]
            if STICKER_SLOTS[sticker].face in ("U", "D"):
                orientation = k
                break
        co.append(orientation)
    return tuple(state.blocks), tuple(co)


def sticker_color(state: Cube2State, local_index: int) -> Color:
    """本地贴纸的颜色 = 它还原时所在面的颜色。"""
    face = STICKER_SLOTS[state.stickers[local_index]].face
    return Color(FACE_ORDER.index(face))


def sticker_colors(state: Cube2State) -> list[Color]:
    """24 张贴纸按本地顺序的颜色。"""
    return [sticker_color(state, index) for index in range(24)]


def face_colors(state: Cube2State) -> dict[str, list[list[Color]]]:
    """六个面的 2x2 颜色（按展开图阅读顺序）。"""
    return {
        face: [
            [sticker_color(state, index) for index in row]
            for row in FACE_GRIDS[face]
        ]
        for face in FACE_ORDER
    }


# 别名：界面层用“展开图颜色”这个名字更直观
face_net_colors = face_colors


def is_solved(state: Cube2State) -> bool:
    """是否回到标准还原态（块归位且朝向正确）。"""
    if state.blocks != tuple(range(8)):
        return False
    _, co = cp_co(state)
    return co == (0,) * 8


def is_uniform(state: Cube2State) -> bool:
    """是否每面同色（允许整体旋转后的还原态）。"""
    for face in FACE_ORDER:
        colors = {
            sticker_color(state, index)
            for row in FACE_GRIDS[face]
            for index in row
        }
        if len(colors) != 1:
            return False
    return True


def random_scramble(
    count: int = 20, rng: random.Random | None = None
) -> list[Move]:
    """随机打乱序列（相邻两步不转同一个面）。"""
    return random_moves(count, rng)


def sanity_check() -> None:
    """结构性自检，失败抛 AssertionError。"""
    solved = solved_state()
    assert is_solved(solved)
    assert is_uniform(solved)

    # 每个动作都是置换，且 U4 / R4 / F4 / D4 / L4 / B4 回到原状态
    for face in FACE_ORDER:
        state = solved
        for _ in range(4):
            state = apply_move(state, Move(face, 1))
        assert state == solved, face

    # 逆动作成对抵消
    for face in FACE_ORDER:
        state = apply_move(apply_move(solved, Move(face, 1)), Move(face, -1))
        assert state == solved, face

    # 朝向和守恒
    state = solved
    for move in random_scramble(30, random.Random(7)):
        state = apply_move(state, move)
        _, co = cp_co(state)
        assert sum(co) % 3 == 0, (move.notation, co, state)


if __name__ == "__main__":
    sanity_check()
    print("二阶模型自检通过")
    print(f"角块 {len(CORNER_SLOTS)} 个，贴纸 {len(LOCAL_STICKERS)} 张")
    print("展开图：")
    for face in FACE_ORDER:
        print(f"  {face}: {FACE_GRIDS[face]}")
