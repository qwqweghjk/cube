"""对外接口：54 个贴纸颜色 -> 最短解法。"""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..enums import Color
from ..moves import Move
from .coords import init_tables
from .model import (
    CubieCube,
    inverse_cube,
    make_move_cube,
    verify_cubie_cube,
)
from .search import phase1_search_best, phase1_search_fast, phase2_search_fast

#: 移动表下标 -> 项目里的 Move（面顺序 URFDLB，k=0/1/2 = 顺时针/180°/逆时针）
INDEX_TO_MOVE = tuple(
    Move(face, turns) for face in "URFDLB" for turns in (1, 2, -1)
)

#: 中心块贴纸下标 -> 标准颜色
CENTER_COLORS = {
    4: Color.U,
    13: Color.R,
    22: Color.F,
    31: Color.D,
    40: Color.L,
    49: Color.B,
}


class SolverError(ValueError):
    """求解失败（状态不合法、未填色等）。"""


@dataclass(frozen=True)
class SolveResult:
    moves: tuple[Move, ...]
    length: int
    optimal: bool
    elapsed: float

    @property
    def solution_text(self) -> str:
        return " ".join(move.notation for move in self.moves)


def _validate(colors) -> list[Color]:
    values = []
    for color in colors:
        if color is None:
            raise SolverError("有贴纸未填色，无法求解")
        try:
            values.append(Color(int(color)))
        except (TypeError, ValueError):
            raise SolverError(f"无法识别的颜色：{color!r}") from None

    if len(values) != 54:
        raise SolverError(f"需要 54 张贴纸颜色，实际 {len(values)} 个")

    for color in Color:
        count = values.count(color)
        if count != 9:
            raise SolverError(f"颜色 {color.name} 有 {count} 张，标准配色应为 9 张")

    for index, expected in CENTER_COLORS.items():
        if values[index] != expected:
            raise SolverError("中心块不是标准配色（URFDLB），无法求解")
    return values


def _cube_from_colors(colors) -> CubieCube:
    values = _validate(colors)
    cube = CubieCube.from_facelets(values)
    if not verify_cubie_cube(cube):
        raise SolverError("这是一个非法的魔方状态，物理上无法还原")
    return cube


def relative_cube(current_colors, target_colors=None) -> CubieCube:
    """54 个贴纸颜色 -> 求解用的相对状态。

    target_colors 为 None 时目标就是还原态，返回当前状态本身；
    否则返回「目标状态的逆 · 当前状态」，搜索该状态的解法即可从当前到达目标。
    """
    current = _cube_from_colors(current_colors)
    if target_colors is None:
        return current
    target = _cube_from_colors(target_colors)
    cube = inverse_cube(target)
    cube.multiply(current)
    return cube


def solve_colors(
    colors,
    time_limit: float = 3.0,
    progress=None,
    cache_path=None,
) -> SolveResult:
    """求解当前魔方状态（到还原态）。

    colors      : 54 个 Color（或 None，None 会报错）
    time_limit  : 尝试求最短解的时间上限（秒）；0 表示只求快速解
    progress    : 进度回调（字符串）
    cache_path  : 求解表缓存路径，默认项目 cache/kociemba_tables.pkl
    """
    return solve_between(
        colors,
        None,
        time_limit=time_limit,
        progress=progress,
        cache_path=cache_path,
    )


def solve_between(
    current_colors,
    target_colors=None,
    time_limit: float = 3.0,
    progress=None,
    cache_path=None,
) -> SolveResult:
    """求「当前状态 → 目标状态」的旋转序列；target 为 None 时目标为还原态。

    相对状态 = 目标状态的逆 · 当前状态；求解相对状态得到路径 P，
    把 P 作用到当前状态后就是目标状态。
    """
    started = time.monotonic()
    cube = relative_cube(current_colors, target_colors)

    init_tables(cache_path=cache_path, progress=progress)

    if progress is not None:
        progress("搜索解法…")
    move_cube = make_move_cube()

    p1 = phase1_search_fast(cube)
    if p1 is None:
        raise SolverError("搜索失败：没有找到解法")
    g1_state = cube.copy()
    for m in p1:
        g1_state.multiply(move_cube[m])
    p2 = phase2_search_fast(g1_state)
    if p2 is None:
        raise SolverError("搜索失败：没有找到解法")

    best_path = p1 + p2
    optimal = False

    if time_limit > 0:
        if progress is not None:
            progress(f"尝试求最短解（最多 {time_limit:g} 秒）…")
        best_p1, best_p2, proven = phase1_search_best(cube, move_cube, time_limit)
        if best_p1 is not None:
            candidate = best_p1 + best_p2
            if len(candidate) <= len(best_path):
                best_path = candidate
                optimal = proven

    moves = tuple(INDEX_TO_MOVE[index] for index in best_path)
    return SolveResult(
        moves=moves,
        length=len(moves),
        optimal=optimal,
        elapsed=time.monotonic() - started,
    )
