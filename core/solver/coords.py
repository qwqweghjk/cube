"""六种坐标、移动表与剪枝表（移植自 参考资料/kociemba/coordcube.py）。

表结构
======
- 移动表 tm/fm/sm（Phase 1，18 种移动）与 cm/um/ssm（Phase 2，10 种安全移动）
- 剪枝表 ts/fs（twist/flip + slice）与 cs/us（corners/ud_edges + slice_sorted）
首次建表约 30~60 秒，之后从 cache/kociemba_tables.pkl 加载（约 0.05 秒）。
"""

from __future__ import annotations

import pickle
import shutil
import time
from collections import deque
from pathlib import Path

from ..paths import app_root, bundle_root
from .model import CubieCube, make_move_cube

#: Phase 2 允许的 10 种安全移动（U/U2/U' D/D2/D' R2 F2 L2 B2）
P2_MOVES = [0, 1, 2, 9, 10, 11, 4, 7, 13, 16]

#: 默认缓存文件（可写目录）
DEFAULT_CACHE_FILE = app_root() / "cache" / "kociemba_tables.pkl"
#: 打包时内置的只读缓存
BUNDLED_CACHE_FILE = bundle_root() / "cache" / "kociemba_tables.pkl"

_tables = None


def _ensure_default_cache() -> None:
    """首次运行时把内置求解表复制到可写目录。"""
    if DEFAULT_CACHE_FILE.exists() or BUNDLED_CACHE_FILE == DEFAULT_CACHE_FILE:
        return
    if not BUNDLED_CACHE_FILE.exists():
        return
    try:
        DEFAULT_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(BUNDLED_CACHE_FILE, DEFAULT_CACHE_FILE)
    except OSError:
        pass


def _report(progress, text: str) -> None:
    if progress is not None:
        progress(text)


def c_nk(n: int, k: int) -> int:
    """组合数 C(n, k)。"""
    if k < 0 or k > n:
        return 0
    if k == 0 or k == n:
        return 1
    k = min(k, n - k)
    result = 1
    for i in range(k):
        result = result * (n - i) // (i + 1)
    return result


# =============================================================================
# Phase 1 坐标
# =============================================================================


def get_twist(cube: CubieCube) -> int:
    result = 0
    for i in range(7):
        result = 3 * result + cube.co[i]
    return result


def set_twist(cube: CubieCube, twist: int) -> None:
    parity = 0
    for i in range(6, -1, -1):
        cube.co[i] = twist % 3
        parity += cube.co[i]
        twist //= 3
    cube.co[7] = (3 - parity % 3) % 3


def get_flip(cube: CubieCube) -> int:
    result = 0
    for i in range(11):
        result = 2 * result + cube.eo[i]
    return result


def set_flip(cube: CubieCube, flip: int) -> None:
    parity = 0
    for i in range(10, -1, -1):
        cube.eo[i] = flip % 2
        parity += cube.eo[i]
        flip //= 2
    cube.eo[11] = (2 - parity % 2) % 2


def get_slice(cube: CubieCube) -> int:
    a = x = 0
    for j in range(11, -1, -1):
        if 8 <= cube.ep[j] <= 11:
            a += c_nk(11 - j, x + 1)
            x += 1
    return a


def set_slice(cube: CubieCube, index: int) -> None:
    slice_edges = [8, 9, 10, 11]
    other_edges = [0, 1, 2, 3, 4, 5, 6, 7]
    a = index
    for i in range(12):
        cube.ep[i] = -1
    count = 4
    for j in range(12):
        if a - c_nk(11 - j, count) >= 0:
            cube.ep[j] = slice_edges[4 - count]
            a -= c_nk(11 - j, count)
            count -= 1
    index = 0
    for j in range(12):
        if cube.ep[j] == -1:
            cube.ep[j] = other_edges[index]
            index += 1


# =============================================================================
# Phase 2 坐标
# =============================================================================


def _rotate_left(values: list[int], start: int, end: int) -> None:
    tmp = values[start]
    for i in range(start, end):
        values[i] = values[i + 1]
    values[end] = tmp


def _rotate_right(values: list[int], start: int, end: int) -> None:
    tmp = values[end]
    for i in range(end, start, -1):
        values[i] = values[i - 1]
    values[start] = tmp


def get_corners(cube: CubieCube) -> int:
    perm = list(cube.cp)
    result = 0
    for j in range(7, 0, -1):
        turns = 0
        while perm[j] != j:
            _rotate_left(perm, 0, j)
            turns += 1
        result = (j + 1) * result + turns
    return result


def set_corners(cube: CubieCube, index: int) -> None:
    cube.cp = list(range(8))
    for j in range(1, 8):
        turns = index % (j + 1)
        index //= j + 1
        while turns > 0:
            _rotate_right(cube.cp, 0, j)
            turns -= 1


def get_ud_edges(cube: CubieCube) -> int:
    perm = cube.ep[0:8]
    result = 0
    for j in range(7, 0, -1):
        turns = 0
        while perm[j] != j:
            _rotate_left(perm, 0, j)
            turns += 1
        result = (j + 1) * result + turns
    return result


def set_ud_edges(cube: CubieCube, index: int) -> None:
    for i in range(8):
        cube.ep[i] = i
    for j in range(1, 8):
        turns = index % (j + 1)
        index //= j + 1
        while turns > 0:
            _rotate_right(cube.ep, 0, j)
            turns -= 1


def get_slice_sorted(cube: CubieCube) -> int:
    edge4 = [cube.ep[j] for j in range(8, 12)]
    result = 0
    for j in range(3, 0, -1):
        turns = 0
        while edge4[j] != j + 8:
            _rotate_left(edge4, 0, j)
            turns += 1
        result = (j + 1) * result + turns
    return result


def set_slice_sorted(cube: CubieCube, index: int) -> None:
    slice_edges = [8, 9, 10, 11]
    value = index
    j = 1
    while j < 4:
        turns = value % (j + 1)
        value //= j + 1
        while turns > 0:
            _rotate_right(slice_edges, 0, j)
            turns -= 1
        j += 1
    for i in range(4):
        cube.ep[i + 8] = slice_edges[i]


# =============================================================================
# 建表与缓存
# =============================================================================


def _build_tables(progress) -> tuple:
    t0 = time.time()
    move_cube = make_move_cube()

    _report(progress, "构建移动表 1/10：角块方向…")
    tm = [[0] * 18 for _ in range(2187)]
    for tw in range(2187):
        cube = CubieCube()
        set_twist(cube, tw)
        for m in range(18):
            nxt = cube.copy()
            nxt.multiply(move_cube[m])
            tm[tw][m] = get_twist(nxt)

    _report(progress, "构建移动表 2/10：棱块方向…")
    fm = [[0] * 18 for _ in range(2048)]
    for fl in range(2048):
        cube = CubieCube()
        set_flip(cube, fl)
        for m in range(18):
            nxt = cube.copy()
            nxt.multiply(move_cube[m])
            fm[fl][m] = get_flip(nxt)

    _report(progress, "构建移动表 3/10：中层棱位置…")
    sm = [[0] * 18 for _ in range(495)]
    for sl in range(495):
        cube = CubieCube()
        set_slice(cube, sl)
        for m in range(18):
            nxt = cube.copy()
            nxt.multiply(move_cube[m])
            sm[sl][m] = get_slice(nxt)

    _report(progress, "构建移动表 4/10：角块排列…")
    cm = [[0] * 18 for _ in range(40320)]
    for co in range(40320):
        cube = CubieCube()
        set_corners(cube, co)
        for m in P2_MOVES:
            nxt = cube.copy()
            nxt.multiply(move_cube[m])
            cm[co][m] = get_corners(nxt)

    _report(progress, "构建移动表 5/10：U/D 棱排列…")
    um = [[0] * 18 for _ in range(40320)]
    for ud in range(40320):
        cube = CubieCube()
        set_ud_edges(cube, ud)
        for m in P2_MOVES:
            nxt = cube.copy()
            nxt.multiply(move_cube[m])
            um[ud][m] = get_ud_edges(nxt)

    _report(progress, "构建移动表 6/10：中层棱排列…")
    ssm = [[0] * 18 for _ in range(24)]
    for ss in range(24):
        cube = CubieCube()
        set_slice_sorted(cube, ss)
        for m in P2_MOVES:
            nxt = cube.copy()
            nxt.multiply(move_cube[m])
            ssm[ss][m] = get_slice_sorted(nxt)

    _report(progress, "构建剪枝表 7/10：角方向 + 中层棱位置…")
    ts_prun = bytearray([255] * (2187 * 495))
    ts_prun[0] = 0
    queue = deque([(0, 0)])
    while queue:
        tw, sl = queue.popleft()
        dist = ts_prun[tw * 495 + sl]
        for m in range(18):
            n_tw, n_sl = tm[tw][m], sm[sl][m]
            idx = n_tw * 495 + n_sl
            if ts_prun[idx] == 255:
                ts_prun[idx] = dist + 1
                queue.append((n_tw, n_sl))

    _report(progress, "构建剪枝表 8/10：棱方向 + 中层棱位置…")
    fs_prun = bytearray([255] * (2048 * 495))
    fs_prun[0] = 0
    queue = deque([(0, 0)])
    while queue:
        fl, sl = queue.popleft()
        dist = fs_prun[fl * 495 + sl]
        for m in range(18):
            n_fl, n_sl = fm[fl][m], sm[sl][m]
            idx = n_fl * 495 + n_sl
            if fs_prun[idx] == 255:
                fs_prun[idx] = dist + 1
                queue.append((n_fl, n_sl))

    _report(progress, "构建剪枝表 9/10：角排列 + 中层棱排列…")
    cs_prun = bytearray([255] * (40320 * 24))
    cs_prun[0] = 0
    queue = deque([(0, 0)])
    while queue:
        co, ss = queue.popleft()
        dist = cs_prun[co * 24 + ss]
        for m in P2_MOVES:
            n_co, n_ss = cm[co][m], ssm[ss][m]
            idx = n_co * 24 + n_ss
            if cs_prun[idx] == 255:
                cs_prun[idx] = dist + 1
                queue.append((n_co, n_ss))

    _report(progress, "构建剪枝表 10/10：U/D 棱排列 + 中层棱排列…")
    us_prun = bytearray([255] * (40320 * 24))
    us_prun[0] = 0
    queue = deque([(0, 0)])
    while queue:
        ud, ss = queue.popleft()
        dist = us_prun[ud * 24 + ss]
        for m in P2_MOVES:
            n_ud, n_ss = um[ud][m], ssm[ss][m]
            idx = n_ud * 24 + n_ss
            if us_prun[idx] == 255:
                us_prun[idx] = dist + 1
                queue.append((n_ud, n_ss))

    _report(progress, f"建表完成（{time.time() - t0:.1f} 秒），正在缓存…")
    return (tm, fm, sm, cm, um, ssm, ts_prun, fs_prun, cs_prun, us_prun)


def init_tables(cache_path=None, progress=None) -> tuple:
    """加载或构建全部表（同一进程内只做一次）。"""
    global _tables
    if _tables is not None:
        return _tables

    if cache_path is None:
        _ensure_default_cache()
    path = Path(cache_path) if cache_path is not None else DEFAULT_CACHE_FILE
    if path.exists():
        _report(progress, "加载求解表缓存…")
        try:
            with open(path, "rb") as file:
                loaded = pickle.load(file)
            if isinstance(loaded, tuple) and len(loaded) == 10:
                _tables = loaded
                _report(progress, "求解表已加载")
                return _tables
        except (OSError, pickle.PickleError, EOFError, ValueError):
            pass

    _tables = _build_tables(progress)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as file:
            pickle.dump(_tables, file, protocol=pickle.HIGHEST_PROTOCOL)
    except OSError:
        pass
    return _tables


def get_tables() -> tuple:
    return init_tables()


# =============================================================================
# 剪枝表查询
# =============================================================================


class TablesNotReady(RuntimeError):
    """缓存文件不存在时，查询剪枝表前的提示。"""


#: 可查询的剪枝表：key、说明、第一个坐标、第二个坐标、各自上界、表下标、第二维宽度
PRUNING_TABLES = (
    {
        "key": "ts",
        "label": "角方向 + 中层棱位置（到 G1）",
        "first": "twist",
        "second": "slice",
        "first_max": 2186,
        "second_max": 494,
        "table": 6,
        "width": 495,
    },
    {
        "key": "fs",
        "label": "棱方向 + 中层棱位置（到 G1）",
        "first": "flip",
        "second": "slice",
        "first_max": 2047,
        "second_max": 494,
        "table": 7,
        "width": 495,
    },
    {
        "key": "cs",
        "label": "角排列 + 中层棱排列（到还原）",
        "first": "corners",
        "second": "slice_sorted",
        "first_max": 40319,
        "second_max": 23,
        "table": 8,
        "width": 24,
    },
    {
        "key": "us",
        "label": "U/D 棱排列 + 中层棱排列（到还原）",
        "first": "ud_edges",
        "second": "slice_sorted",
        "first_max": 40319,
        "second_max": 23,
        "table": 9,
        "width": 24,
    },
)


def _load_cached_tables(cache_path=None) -> tuple:
    """只从缓存加载（不现场建表），供剪枝表查询使用。"""
    global _tables
    if _tables is not None:
        return _tables
    if cache_path is None:
        _ensure_default_cache()
    path = Path(cache_path) if cache_path is not None else DEFAULT_CACHE_FILE
    if not path.exists():
        raise TablesNotReady(
            "求解表缓存还没有生成，请先打开一次求解器完成求解"
        )
    try:
        with open(path, "rb") as file:
            loaded = pickle.load(file)
    except (OSError, pickle.PickleError, EOFError, ValueError) as exc:
        raise TablesNotReady(f"读取求解表缓存失败：{exc}") from None
    if not isinstance(loaded, tuple) or len(loaded) != 10:
        raise TablesNotReady("求解表缓存内容不完整，请重新生成")
    _tables = loaded
    return _tables


def pruning_value(key: str, first: int, second: int) -> int | None:
    """查询剪枝表；返回 None 表示该坐标组合不可达。"""
    spec = next((item for item in PRUNING_TABLES if item["key"] == key), None)
    if spec is None:
        raise ValueError(f"未知的剪枝表：{key!r}")
    if not 0 <= first <= spec["first_max"]:
        raise ValueError(f"{spec['first']} 必须在 0~{spec['first_max']} 之间")
    if not 0 <= second <= spec["second_max"]:
        raise ValueError(f"{spec['second']} 必须在 0~{spec['second_max']} 之间")
    table = _load_cached_tables()[spec["table"]]
    value = table[first * spec["width"] + second]
    return None if value == 255 else int(value)
