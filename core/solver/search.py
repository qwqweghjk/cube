"""Phase 1 / Phase 2 坐标搜索（移植自 参考资料/kociemba）。"""

from __future__ import annotations

import time

from .coords import (
    P2_MOVES,
    get_corners,
    get_flip,
    get_slice,
    get_slice_sorted,
    get_tables,
    get_twist,
    get_ud_edges,
)
from .model import CubieCube

OPPOSITE = [3, 4, 5, 0, 1, 2]


class _SearchTimeout(Exception):
    pass


# =============================================================================
# 快速解（只找第一个解，毫秒级）
# =============================================================================


def phase1_search_fast(start: CubieCube, max_depth: int = 12) -> list[int] | None:
    tables = get_tables()
    tm, fm, sm = tables[0], tables[1], tables[2]
    ts_prun, fs_prun = tables[6], tables[7]
    tw0, fl0, sl0 = get_twist(start), get_flip(start), get_slice(start)
    path: list[int] = []
    for depth in range(max_depth + 1):
        h0 = max(ts_prun[tw0 * 495 + sl0], fs_prun[fl0 * 495 + sl0])
        if h0 > depth:
            continue
        if _dfs_fast(
            tw0, fl0, sl0, depth, -1, path, tm, fm, sm, ts_prun, fs_prun
        ):
            return path
    return None


def _dfs_fast(tw, fl, sl, remaining, prev_face, path, tm, fm, sm, ts_prun, fs_prun):
    if remaining == 0:
        return tw == 0 and fl == 0 and sl == 0
    for m in range(18):
        face = m // 3
        if face == prev_face:
            continue
        if prev_face != -1 and face == OPPOSITE[prev_face] and prev_face < face:
            continue
        n_tw, n_fl, n_sl = tm[tw][m], fm[fl][m], sm[sl][m]
        h = max(ts_prun[n_tw * 495 + n_sl], fs_prun[n_fl * 495 + n_sl])
        if h >= remaining:
            continue
        path.append(m)
        if _dfs_fast(
            n_tw, n_fl, n_sl, remaining - 1, face, path, tm, fm, sm, ts_prun, fs_prun
        ):
            return True
        path.pop()
    return False


def phase2_search_fast(start: CubieCube, max_depth: int = 18) -> list[int] | None:
    if max_depth < 0:
        return None
    tables = get_tables()
    cm, um, ssm = tables[3], tables[4], tables[5]
    cs_prun, us_prun = tables[8], tables[9]
    co0, ud0, ss0 = get_corners(start), get_ud_edges(start), get_slice_sorted(start)
    path: list[int] = []
    for depth in range(max_depth + 1):
        h0 = max(cs_prun[co0 * 24 + ss0], us_prun[ud0 * 24 + ss0])
        if h0 > depth:
            continue
        if _dfs_p2(co0, ud0, ss0, depth, -1, path, cm, um, ssm, cs_prun, us_prun):
            return path
    return None


def _dfs_p2(co, ud, ss, remaining, prev_face, path, cm, um, ssm, cs_prun, us_prun):
    if remaining == 0:
        return co == 0 and ud == 0 and ss == 0
    for m in P2_MOVES:
        face = m // 3
        if face == prev_face:
            continue
        if prev_face != -1 and face == OPPOSITE[prev_face] and prev_face < face:
            continue
        n_co, n_ud, n_ss = cm[co][m], um[ud][m], ssm[ss][m]
        h = max(cs_prun[n_co * 24 + n_ss], us_prun[n_ud * 24 + n_ss])
        if h >= remaining:
            continue
        path.append(m)
        if _dfs_p2(n_co, n_ud, n_ss, remaining - 1, face, path, cm, um, ssm, cs_prun, us_prun):
            return True
        path.pop()
    return False


# =============================================================================
# 最短解搜索（带时间上限）
# =============================================================================


def phase1_search_best(
    start: CubieCube, move_cube: list[CubieCube], time_limit: float = 3.0
):
    """在时间上限内寻找最短解。

    返回 (p1, p2, optimal)：optimal 为 True 表示已证明该解就是最短解。
    超时时返回目前找到的最好解。
    """
    tables = get_tables()
    tm, fm, sm = tables[0], tables[1], tables[2]
    ts_prun, fs_prun = tables[6], tables[7]
    tw0, fl0, sl0 = get_twist(start), get_flip(start), get_slice(start)

    best_length = [30]
    best_p1 = [None]
    best_p2 = [None]
    ctx = {
        "deadline": time.monotonic() + max(0.0, time_limit),
        "nodes": 0,
        "timed_out": False,
    }

    try:
        for depth in range(13):
            if depth >= best_length[0]:
                break
            path: list[int] = []
            _dfs_best(
                tw0, fl0, sl0, depth, -1, path, start, move_cube,
                tm, fm, sm, ts_prun, fs_prun, best_length, best_p1, best_p2, ctx,
            )
    except _SearchTimeout:
        ctx["timed_out"] = True

    optimal = best_p1[0] is not None and not ctx["timed_out"]
    return best_p1[0], best_p2[0], optimal


def _dfs_best(
    tw, fl, sl, remaining, prev_face, path, original_start, move_cube,
    tm, fm, sm, ts_prun, fs_prun, best_length, best_p1, best_p2, ctx,
):
    ctx["nodes"] += 1
    if ctx["nodes"] & 0x3FF == 0 and time.monotonic() > ctx["deadline"]:
        raise _SearchTimeout

    if remaining == 0:
        if tw == 0 and fl == 0 and sl == 0:
            g1_state = original_start.copy()
            for m in path:
                g1_state.multiply(move_cube[m])
            p2 = phase2_search_fast(
                g1_state, max_depth=best_length[0] - len(path) - 1
            )
            if p2 is not None:
                total = len(path) + len(p2)
                if total < best_length[0]:
                    best_length[0] = total
                    best_p1[0] = list(path)
                    best_p2[0] = p2
        return

    for m in range(18):
        face = m // 3
        if face == prev_face:
            continue
        if prev_face != -1 and face == OPPOSITE[prev_face] and prev_face < face:
            continue

        n_tw, n_fl, n_sl = tm[tw][m], fm[fl][m], sm[sl][m]
        h = max(ts_prun[n_tw * 495 + n_sl], fs_prun[n_fl * 495 + n_sl])
        if h >= remaining:
            continue
        if len(path) + 1 + h >= best_length[0]:
            continue

        path.append(m)
        _dfs_best(
            n_tw, n_fl, n_sl, remaining - 1, face, path, original_start, move_cube,
            tm, fm, sm, ts_prun, fs_prun, best_length, best_p1, best_p2, ctx,
        )
        path.pop()
