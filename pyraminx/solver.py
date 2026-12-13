"""金字塔求解器：通用双向 DFS 解棱块+中心，尖端单独归位。

为什么拆成两部分
================
- 棱块 + 中心的状态空间是 11,520 × 81 = 933,120，双向 DFS 很快。
- 4 个尖端各自有 3 种朝向，共 3^4 = 81 种；尖端转只影响自己。
- 如果连尖端一起做一次双向 DFS，状态空间是 75,582,720，实测最坏约 72 秒；
  拆开后主搜索通常 < 0.1 秒，再追加 0～4 步尖端转即可。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from puzzle.permutation import rank
from puzzle.search import (
    SearchCancelled,
    SearchError,
    SearchMove,
    SearchProblem,
    bidirectional_solve,
)

from .core import (
    SOLVER_FACE_MOVES,
    PyraminxMove,
    PyraminxState,
    apply_algorithm,
    apply_ec_move,
    edge_center_state,
    inverse_face_index,
    is_solved,
    solve_tips,
)

SOLVED_EC = (
    tuple(range(6)),
    (0,) * 6,
    (0,) * 4,
)

_BACKWARD_CACHE: dict = {}


class SolverPyraminxError(ValueError):
    """金字塔求解失败。"""


@dataclass(frozen=True)
class SolveResultPyraminx:
    moves: tuple[PyraminxMove, ...]
    length: int
    nodes: int
    elapsed: float

    @property
    def solution_text(self) -> str:
        return " ".join(move.notation for move in self.moves)


def encode_ec(state_ec) -> int:
    ep, eo, co = state_ec
    eo_code = 0
    for bit in eo:
        eo_code = eo_code * 2 + bit
    co_code = 0
    for value in co:
        co_code = co_code * 3 + value
    return (rank(ep) * 64 + eo_code) * 81 + co_code


_SEARCH_MOVES = tuple(
    SearchMove(
        name=move.notation,
        apply=lambda state_ec, move=move: apply_ec_move(state_ec, move),
        group=move.vertex,
        inverse=inverse_face_index(index),
    )
    for index, move in enumerate(SOLVER_FACE_MOVES)
)


def _problem(state_ec) -> SearchProblem:
    return SearchProblem(
        start=state_ec,
        goal=SOLVED_EC,
        moves=_SEARCH_MOVES,
        key=encode_ec,
    )


def solve_state(
    state: PyraminxState,
    max_depth: int = 12,
    progress=None,
    should_stop=None,
) -> SolveResultPyraminx:
    """求金字塔的解（棱块+中心用通用双向 DFS，尖端单独归位）。"""
    started = time.monotonic()
    nodes = 0

    face_moves: list[PyraminxMove] = []
    current = state
    if edge_center_state(state) != SOLVED_EC:
        try:
            search = bidirectional_solve(
                _problem(edge_center_state(state)),
                max_depth=max_depth,
                progress=progress,
                should_stop=should_stop,
                backward_cache=_BACKWARD_CACHE,
            )
        except SearchCancelled as exc:
            raise SolverPyraminxError("求解已停止") from exc
        except SearchError as exc:
            raise SolverPyraminxError(str(exc)) from exc
        face_moves = [
            SOLVER_FACE_MOVES[index] for index in search.path
        ]
        current = apply_algorithm(state, face_moves)
        nodes = search.nodes

    tip_moves, current = solve_tips(current)
    moves = tuple(face_moves + tip_moves)
    if not is_solved(current):
        raise SolverPyraminxError("解法校验失败：执行后不是标准还原态")

    return SolveResultPyraminx(
        moves=moves,
        length=len(moves),
        nodes=nodes,
        elapsed=time.monotonic() - started,
    )


__all__ = [
    "SOLVED_EC",
    "SolveResultPyraminx",
    "SolverPyraminxError",
    "encode_ec",
    "solve_state",
]
