"""二阶魔方求解器：固定一个角 + 双向深度优先搜索（DFS）。

思路
====
二阶没有固定的中心块，所以“还原”允许整体旋转。求解前先做一次**整体旋转**，
把 DBL 角（下标 6）转到 DBL 位置且朝向为 0。之后只用 ``U / R / F`` 三类
共 9 个动作，DBL 角始终不动，状态空间从 8! × 3^7 = 8817 万降到

    7! × 3^6 = 3,674,160

在这个约化空间里，2x2 的最远距离是 11 步。采用双向深度优先搜索：

- 正向从当前状态搜 ``d // 2`` 步；
- 反向从还原态搜 ``d - d // 2`` 步；
- 两边都是 DFS 枚举，状态表求交；从小 d 到大 d 逐层尝试。

找到的解在“固定角坐标系”里，最后用对称共轭换回用户原来的坐标系，
再找一个整体旋转把配色转回标准方案（因为 2x2 没有中心块）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from core.moves import Move
from core.symmetry import Symmetry, rotations
from puzzle.search import (
    SearchCancelled,
    SearchError,
    SearchMove,
    SearchProblem,
    bidirectional_solve,
)

from .core import (
    Cube2State,
    apply_algorithm,
    apply_symmetry,
    cp_co,
    is_solved,
    is_uniform,
    move_permutations,
)

#: 固定角坐标系里使用的 9 个动作
URF_MOVES: tuple[Move, ...] = tuple(
    Move(face, turns) for face in "URF" for turns in (1, 2, -1)
)

#: 对面关系，用于去掉等价的相邻动作顺序
_OPPOSITE = {"U": "D", "R": "L", "F": "B", "D": "U", "L": "R", "B": "F"}
_FACE_INDEX = {face: index for index, face in enumerate("URFDLB")}

#: 固定角 DBL 的位置下标
_ANCHOR = 6

#: 还原态的位置/朝向数组
_SOLVED_CP = tuple(range(8))
_SOLVED_CO = (0,) * 8

#: 反向搜索表缓存：深度 -> (状态表, 构建节点数)
_BACKWARD_CACHE: dict[int, tuple[dict[int, tuple[int, ...]], int]] = {}


class Solver2Error(ValueError):
    """二阶求解失败。"""


@dataclass(frozen=True)
class SolveResult2:
    """一次二阶求解的结果。"""

    moves: tuple[Move, ...]
    length: int
    nodes: int
    elapsed: float
    #: 解完后把魔方整体转到标准配色所需的对称操作；已是标准配色时为 None
    final_symmetry: Symmetry | None = None

    @property
    def solution_text(self) -> str:
        return " ".join(move.notation for move in self.moves)


# ---------------------------------------------------------------------------
# 动作表与编码
# ---------------------------------------------------------------------------


def _build_move_tables():
    tables = []
    for move in URF_MOVES:
        block_perm, sticker_perm = move_permutations(move)
        # 角块朝向：U/D 贴纸从 (位置 p, 朝向 o) 出发，
        # 落到目标位置 bp[p] 的三张贴纸里的第几张
        orientation = tuple(
            tuple(
                sticker_perm[3 * position + old_orientation]
                - 3 * block_perm[position]
                for old_orientation in range(3)
            )
            for position in range(8)
        )
        for position in range(8):
            for old_orientation in range(3):
                value = orientation[position][old_orientation]
                if not 0 <= value <= 2:
                    raise AssertionError(
                        f"{move.notation} 的朝向映射异常：{value}"
                    )
        tables.append((move, block_perm, orientation))
    return tuple(tables)


_URF_TABLES = _build_move_tables()


def _apply(cp, co, block_perm, orientation):
    """在位置/朝向数组上执行一次动作。"""
    new_cp = [0] * 8
    new_co = [0] * 8
    for position in range(8):
        destination = block_perm[position]
        new_cp[destination] = cp[position]
        new_co[destination] = orientation[position][co[position]]
    return tuple(new_cp), tuple(new_co)


def _encode(cp, co) -> int:
    """固定 DBL 角后的紧凑编码。

    - 7 个可动角块的排列：7! = 5040
    - 7 个朝向（第 8 个由“朝向和 ≡ 0 mod 3”确定）：3^6 = 729
    """
    if cp[_ANCHOR] != _ANCHOR or co[_ANCHOR] != 0:
        raise AssertionError(f"固定角没有固定住：cp={cp} co={co}")
    perm = tuple(
        cp[position] if cp[position] < _ANCHOR else cp[position] - 1
        for position in (0, 1, 2, 3, 4, 5, 7)
    )
    rank = 0
    for i in range(7):
        smaller = sum(1 for j in range(i + 1, 7) if perm[j] < perm[i])
        rank = rank * (7 - i) + smaller

    code = 0
    for position in (0, 1, 2, 3, 4, 5):
        code = code * 3 + co[position]
    return rank * 729 + code


# ---------------------------------------------------------------------------
# 双向 DFS（复用 puzzle.search）
# ---------------------------------------------------------------------------


def _inverse_index(index: int) -> int:
    move = _URF_TABLES[index][0]
    turns = move.turns if move.turns == 2 else -move.turns
    for other, (candidate, _block, _orientation) in enumerate(_URF_TABLES):
        if candidate.face == move.face and candidate.turns == turns:
            return other
    raise AssertionError(f"{move.notation} 没有逆动作")


_SEARCH_MOVES = tuple(
    SearchMove(
        name=move.notation,
        apply=lambda state, block=block, orientation=orientation: _apply(
            state[0], state[1], block, orientation
        ),
        group=move.face,
        inverse=_inverse_index(index),
    )
    for index, (move, block, orientation) in enumerate(_URF_TABLES)
)


def _can_follow(previous: int | None, current: int) -> bool:
    if previous is None:
        return True
    previous_face = _URF_TABLES[previous][0].face
    current_face = _URF_TABLES[current][0].face
    if current_face == previous_face:
        return False
    # 对面动作可交换：只保留一种先后顺序
    if (
        current_face == _OPPOSITE[previous_face]
        and _FACE_INDEX[previous_face] < _FACE_INDEX[current_face]
    ):
        return False
    return True


def _search_problem(cp, co) -> SearchProblem:
    return SearchProblem(
        start=(cp, co),
        goal=(_SOLVED_CP, _SOLVED_CO),
        moves=_SEARCH_MOVES,
        key=lambda state: _encode(state[0], state[1]),
        can_follow=_can_follow,
    )


# ---------------------------------------------------------------------------
# 归一化与坐标换算
# ---------------------------------------------------------------------------


def normalize(state: Cube2State) -> tuple[Cube2State, Symmetry]:
    """整体旋转，使 DBL 角回到 DBL 位置且朝向为 0。"""
    for symmetry in rotations():
        candidate = apply_symmetry(state, symmetry)
        cp, co = cp_co(candidate)
        if cp[_ANCHOR] == _ANCHOR and co[_ANCHOR] == 0:
            return candidate, symmetry
    raise Solver2Error("找不到把 DBL 角归一化的整体旋转")


def _face_map(symmetry: Symmetry) -> dict[str, str]:
    """整体旋转把每个面映射到哪个面。"""
    from core.layout import FACE_ORDER, face_normal

    result: dict[str, str] = {}
    for face in FACE_ORDER:
        vector = face_normal(face)
        rotated = tuple(
            sum(symmetry.matrix[i][j] * vector[j] for j in range(3))
            for i in range(3)
        )
        target = next(
            other for other in FACE_ORDER if face_normal(other) == rotated
        )
        result[face] = target
    return result


def _conjugate(moves, symmetry: Symmetry) -> list[Move]:
    """把固定角坐标系里的解法换回用户原来的坐标系。

    整体旋转 g 把原坐标的面 f 变成面 g(f)。固定角坐标系里的一个动作
    作用在面 h 上，回到原坐标就是作用在面 g⁻¹(h) 上。旋转保持手性，
    所以顺时针/逆时针不变。
    """
    mapping = _face_map(symmetry)
    inverse = {target: source for source, target in mapping.items()}
    return [Move(inverse[move.face], move.turns) for move in moves]


def _find_final_symmetry(state: Cube2State) -> Symmetry | None:
    """找一个整体旋转，把“每面同色”的状态转成标准配色。"""
    if is_solved(state):
        return None
    for symmetry in rotations():
        if is_solved(apply_symmetry(state, symmetry)):
            return symmetry
    return None


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------


def solve_state(
    state: Cube2State,
    max_depth: int = 12,
    progress=None,
    should_stop=None,
) -> SolveResult2:
    """求二阶魔方的解。

    - 搜索只使用深度优先枚举（双向 DFS），不引入 Kociemba / 模式库。
    - ``progress``：可选回调，接收一句中文进度。
    - ``should_stop``：可选回调，返回 True 时尽快停止。
    """
    started = time.monotonic()

    if is_uniform(state):
        return SolveResult2(
            moves=(),
            length=0,
            nodes=0,
            elapsed=time.monotonic() - started,
            final_symmetry=_find_final_symmetry(state),
        )

    normalized, symmetry = normalize(state)
    start_cp, start_co = cp_co(normalized)

    try:
        search = bidirectional_solve(
            _search_problem(start_cp, start_co),
            max_depth=max_depth,
            progress=progress,
            should_stop=should_stop,
            backward_cache=_BACKWARD_CACHE,
        )
    except SearchCancelled as exc:
        raise Solver2Error("求解已停止") from exc
    except SearchError as exc:
        raise Solver2Error(str(exc)) from exc

    normalized_moves = tuple(
        _URF_TABLES[index][0] for index in search.path
    )
    solution = _conjugate(normalized_moves, symmetry)

    final_state = apply_algorithm(state, solution)
    if not is_uniform(final_state):
        raise Solver2Error("解法校验失败：执行后不是每面同色")

    return SolveResult2(
        moves=tuple(solution),
        length=len(solution),
        nodes=search.nodes,
        elapsed=time.monotonic() - started,
        final_symmetry=_find_final_symmetry(final_state),
    )


__all__ = [
    "SolveResult2",
    "Solver2Error",
    "URF_MOVES",
    "normalize",
    "solve_state",
]
