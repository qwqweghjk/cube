"""带追踪的搜索：记录 Kociemba Phase 1 / Phase 2 的 DFS 搜索树。

与 ``search.py`` 的快速搜索使用同一套坐标、移动表、剪枝表和移动顺序，
保证追踪得到的解法与 ``phase1_search_fast`` / ``phase2_search_fast`` 一致。

核心层不依赖 Qt：节点通过 ``TraceBatch`` 回调流式返回，界面自行播放。
每棵按迭代深度划分的树各自有节点上限，超出后只统计、不再记录节点；
最终解法路径上的节点例外，始终保留，保证高亮路径完整。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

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
from .model import CubieCube, make_move_cube
from .search import phase1_search_fast, phase2_search_fast

#: 与 search.py 相同的对面表
OPPOSITE = [3, 4, 5, 0, 1, 2]

#: 节点状态
STATUS_ROOT = "root"
STATUS_EXPANDED = "expanded"
STATUS_DEAD = "dead"
STATUS_PRUNED = "pruned"
STATUS_GOAL = "goal"

#: 每批最多推送多少个节点事件
BATCH_SIZE = 128


@dataclass
class TraceNode:
    """搜索树上的一个节点（组内下标从 0 开始）。"""

    index: int
    parent: int | None
    depth: int
    move: int | None
    coords: tuple[int, ...]
    heuristic: int
    status: str


@dataclass
class TraceGroup:
    """同一阶段、同一次迭代深度的一棵搜索树。"""

    index: int
    phase: int
    depth: int
    nodes: list[TraceNode] = field(default_factory=list)
    visited: int = 0
    pruned: int = 0
    truncated: bool = False


@dataclass(frozen=True)
class TraceGroupSnapshot:
    """某一时刻的树统计（跨线程安全传递）。"""

    index: int
    phase: int
    depth: int
    visited: int
    pruned: int
    recorded: int
    truncated: bool


@dataclass(frozen=True)
class TraceStats:
    """整次搜索的累计统计。"""

    visited: int = 0
    pruned: int = 0
    recorded: int = 0
    truncated: bool = False
    elapsed: float = 0.0


@dataclass(frozen=True)
class TraceBatch:
    """流式推送的一批节点。"""

    group: TraceGroupSnapshot
    nodes: tuple[TraceNode, ...]
    stats: TraceStats


@dataclass(frozen=True)
class TraceSolution:
    """追踪搜索得到的解法及路径上的节点。"""

    p1_group: int
    p1_nodes: tuple[int, ...]
    p1_moves: tuple[int, ...]
    p2_group: int
    p2_nodes: tuple[int, ...]
    p2_moves: tuple[int, ...]
    elapsed: float

    @property
    def moves(self) -> tuple[int, ...]:
        return self.p1_moves + self.p2_moves

    @property
    def length(self) -> int:
        return len(self.p1_moves) + len(self.p2_moves)


@dataclass(frozen=True)
class TraceResult:
    groups: tuple[TraceGroup, ...]
    solution: TraceSolution | None
    stats: TraceStats


class _Recorder:
    """收集节点并按批回调，同时维护全局统计和每个组的统计。"""

    def __init__(self, node_limit: int, emit=None, batch_size: int = BATCH_SIZE):
        self.node_limit = max(1, int(node_limit))
        self.emit = emit
        self.batch_size = max(1, int(batch_size))
        self.groups: list[TraceGroup] = []
        self.started = time.monotonic()
        self._visited = 0
        self._pruned = 0
        self._recorded = 0
        self._truncated = False
        self._pending: list[TraceNode] = []
        self._pending_group: TraceGroup | None = None

    # ------------------------------------------------------------------ 统计
    def snapshot(self, group: TraceGroup) -> TraceGroupSnapshot:
        return TraceGroupSnapshot(
            index=group.index,
            phase=group.phase,
            depth=group.depth,
            visited=group.visited,
            pruned=group.pruned,
            recorded=len(group.nodes),
            truncated=group.truncated,
        )

    def stats_snapshot(self) -> TraceStats:
        return TraceStats(
            visited=self._visited,
            pruned=self._pruned,
            recorded=self._recorded,
            truncated=self._truncated,
            elapsed=time.monotonic() - self.started,
        )

    # ------------------------------------------------------------------ 节点
    def new_group(self, phase: int, depth: int) -> TraceGroup:
        self.flush()
        group = TraceGroup(index=len(self.groups), phase=phase, depth=depth)
        self.groups.append(group)
        return group

    def add(
        self,
        group: TraceGroup,
        parent: int | None,
        depth: int,
        move: int | None,
        coords: tuple[int, ...],
        heuristic: int,
        status: str,
        *,
        pruned: bool = False,
        root: bool = False,
        force: bool = False,
    ) -> int | None:
        """记录一个节点；返回组内下标，节点未记录时返回 None。

        force=True 用于最终解法路径上的节点：即使达到节点上限也保留，
        这样高亮路径始终完整；其余节点仍按上限截断。
        """
        if pruned:
            self._pruned += 1
            group.pruned += 1
        else:
            self._visited += 1
            group.visited += 1

        recordable = root or parent is not None
        if not recordable or (len(group.nodes) >= self.node_limit and not force):
            group.truncated = True
            self._truncated = True
            return None

        node = TraceNode(
            index=len(group.nodes),
            parent=parent,
            depth=depth,
            move=move,
            coords=coords,
            heuristic=heuristic,
            status=status,
        )
        group.nodes.append(node)
        self._recorded += 1
        self._queue(group, node)
        return node.index

    def _queue(self, group: TraceGroup, node: TraceNode) -> None:
        if self.emit is None:
            return
        if self._pending_group is not group:
            self.flush()
            self._pending_group = group
        self._pending.append(node)
        if len(self._pending) >= self.batch_size:
            self.flush()

    def flush(self) -> None:
        if self.emit is None or not self._pending:
            return
        group = self._pending_group
        if group is None:
            return
        batch = TraceBatch(
            group=self.snapshot(group),
            nodes=tuple(self._pending),
            stats=self.stats_snapshot(),
        )
        self._pending = []
        self.emit(batch)


# =============================================================================
# Phase 1
# =============================================================================


def _trace_phase1(cube: CubieCube, recorder: _Recorder, solution_moves=None):
    tables = get_tables()
    tm, fm, sm = tables[0], tables[1], tables[2]
    ts_prun, fs_prun = tables[6], tables[7]
    tw0, fl0, sl0 = get_twist(cube), get_flip(cube), get_slice(cube)
    hint = solution_moves if solution_moves is not None else None

    for limit in range(13):
        h0 = max(ts_prun[tw0 * 495 + sl0], fs_prun[fl0 * 495 + sl0])
        if h0 > limit:
            continue

        group = recorder.new_group(1, limit)
        if limit == 0:
            goal = tw0 == 0 and fl0 == 0 and sl0 == 0
            status = STATUS_GOAL if goal else STATUS_DEAD
            root = recorder.add(
                group, None, 0, None, (tw0, fl0, sl0), h0, status, root=True
            )
            if goal:
                return group, (), () if root is None else (root,)
            continue

        root = recorder.add(
            group, None, 0, None, (tw0, fl0, sl0), h0, STATUS_ROOT, root=True
        )
        moves: list[int] = []
        path_nodes: list[int | None] = [root]
        path_hint = hint if hint is not None and limit == len(hint) else None
        found = _dfs1(
            tw0, fl0, sl0, limit, -1, moves, path_nodes,
            group, root, recorder, tm, fm, sm, ts_prun, fs_prun,
            path_hint, True,
        )
        if found:
            return group, tuple(moves), _valid_nodes(path_nodes)

    return None, None, None


def _dfs1(
    tw, fl, sl, remaining, prev_face, path, path_nodes,
    group, parent, recorder, tm, fm, sm, ts_prun, fs_prun,
    solution_moves, on_path,
) -> bool:
    path_index = len(path)
    for m in range(18):
        face = m // 3
        if face == prev_face:
            continue
        if prev_face != -1 and face == OPPOSITE[prev_face] and prev_face < face:
            continue

        is_path = (
            on_path
            and solution_moves is not None
            and path_index < len(solution_moves)
            and solution_moves[path_index] == m
        )
        n_tw, n_fl, n_sl = tm[tw][m], fm[fl][m], sm[sl][m]
        h = max(ts_prun[n_tw * 495 + n_sl], fs_prun[n_fl * 495 + n_sl])
        depth = len(path) + 1

        if h >= remaining:
            recorder.add(
                group, parent, depth, m, (n_tw, n_fl, n_sl), h,
                STATUS_PRUNED, pruned=True,
            )
            continue

        if remaining - 1 == 0:
            status = (
                STATUS_GOAL
                if n_tw == 0 and n_fl == 0 and n_sl == 0
                else STATUS_DEAD
            )
        else:
            status = STATUS_EXPANDED

        child = recorder.add(
            group, parent, depth, m, (n_tw, n_fl, n_sl), h, status,
            force=is_path,
        )
        path.append(m)
        path_nodes.append(child)

        if status == STATUS_GOAL:
            return True
        if status == STATUS_EXPANDED and _dfs1(
            n_tw, n_fl, n_sl, remaining - 1, face, path, path_nodes,
            group, child, recorder, tm, fm, sm, ts_prun, fs_prun,
            solution_moves, is_path,
        ):
            return True

        path.pop()
        path_nodes.pop()
    return False


# =============================================================================
# Phase 2
# =============================================================================


def _trace_phase2(cube: CubieCube, recorder: _Recorder, solution_moves=None):
    tables = get_tables()
    cm, um, ssm = tables[3], tables[4], tables[5]
    cs_prun, us_prun = tables[8], tables[9]
    co0, ud0, ss0 = get_corners(cube), get_ud_edges(cube), get_slice_sorted(cube)
    hint = solution_moves if solution_moves is not None else None

    for limit in range(19):
        h0 = max(cs_prun[co0 * 24 + ss0], us_prun[ud0 * 24 + ss0])
        if h0 > limit:
            continue

        group = recorder.new_group(2, limit)
        if limit == 0:
            goal = co0 == 0 and ud0 == 0 and ss0 == 0
            status = STATUS_GOAL if goal else STATUS_DEAD
            root = recorder.add(
                group, None, 0, None, (co0, ud0, ss0), h0, status, root=True
            )
            if goal:
                return group, (), () if root is None else (root,)
            continue

        root = recorder.add(
            group, None, 0, None, (co0, ud0, ss0), h0, STATUS_ROOT, root=True
        )
        moves: list[int] = []
        path_nodes: list[int | None] = [root]
        path_hint = hint if hint is not None and limit == len(hint) else None
        found = _dfs2(
            co0, ud0, ss0, limit, -1, moves, path_nodes,
            group, root, recorder, cm, um, ssm, cs_prun, us_prun,
            path_hint, True,
        )
        if found:
            return group, tuple(moves), _valid_nodes(path_nodes)

    return None, None, None


def _dfs2(
    co, ud, ss, remaining, prev_face, path, path_nodes,
    group, parent, recorder, cm, um, ssm, cs_prun, us_prun,
    solution_moves, on_path,
) -> bool:
    path_index = len(path)
    for m in P2_MOVES:
        face = m // 3
        if face == prev_face:
            continue
        if prev_face != -1 and face == OPPOSITE[prev_face] and prev_face < face:
            continue

        is_path = (
            on_path
            and solution_moves is not None
            and path_index < len(solution_moves)
            and solution_moves[path_index] == m
        )
        n_co, n_ud, n_ss = cm[co][m], um[ud][m], ssm[ss][m]
        h = max(cs_prun[n_co * 24 + n_ss], us_prun[n_ud * 24 + n_ss])
        depth = len(path) + 1

        if h >= remaining:
            recorder.add(
                group, parent, depth, m, (n_co, n_ud, n_ss), h,
                STATUS_PRUNED, pruned=True,
            )
            continue

        if remaining - 1 == 0:
            status = (
                STATUS_GOAL
                if n_co == 0 and n_ud == 0 and n_ss == 0
                else STATUS_DEAD
            )
        else:
            status = STATUS_EXPANDED

        child = recorder.add(
            group, parent, depth, m, (n_co, n_ud, n_ss), h, status,
            force=is_path,
        )
        path.append(m)
        path_nodes.append(child)

        if status == STATUS_GOAL:
            return True
        if status == STATUS_EXPANDED and _dfs2(
            n_co, n_ud, n_ss, remaining - 1, face, path, path_nodes,
            group, child, recorder, cm, um, ssm, cs_prun, us_prun,
            solution_moves, is_path,
        ):
            return True

        path.pop()
        path_nodes.pop()
    return False


def _valid_nodes(path_nodes) -> tuple[int, ...]:
    return tuple(index for index in path_nodes if index is not None)


#: 18 种移动下标 -> 逆操作下标（顺时针 ↔ 逆时针，180° 是自身）
INVERSE_MOVE_INDEX = tuple(
    3 * (index // 3) + (2 - index % 3) for index in range(18)
)


def node_move_path(group: TraceGroup, node: TraceNode) -> tuple[int, ...]:
    """从树的根节点走到该节点的移动下标序列（包含该节点自己的移动）。"""
    moves: list[int] = []
    current: TraceNode | None = node
    while current is not None:
        if current.move is not None:
            moves.append(current.move)
        if current.parent is None:
            break
        if not 0 <= current.parent < len(group.nodes):
            break
        current = group.nodes[current.parent]
    moves.reverse()
    return tuple(moves)


def transition_moves(
    old_path: tuple[int, ...], new_path: tuple[int, ...]
) -> tuple[int, ...]:
    """从一条走法路径切到另一条：先撤销旧后缀，再执行新后缀。"""
    common = 0
    limit = min(len(old_path), len(new_path))
    while common < limit and old_path[common] == new_path[common]:
        common += 1
    moves = [
        INVERSE_MOVE_INDEX[index]
        for index in reversed(old_path[common:])
    ]
    moves.extend(new_path[common:])
    return tuple(moves)


# =============================================================================
# 对外入口
# =============================================================================


def trace_solve(
    cube: CubieCube,
    node_limit: int = 2000,
    emit=None,
) -> TraceResult:
    """追踪求解（到还原态）。

    cube       : 相对状态（目标状态的逆 · 当前状态）
    node_limit : 每棵迭代树的节点上限，超出后只统计不记录
    emit       : 可选的批次回调，签名为 ``emit(TraceBatch)``；在核心线程中调用
    """
    # 先跑一次不带追踪的快速搜索，拿到解法路径；追踪时把路径节点强制保留，
    # 这样即使达到节点上限，高亮路径也始终完整。
    move_cube = make_move_cube()
    fast_p1 = phase1_search_fast(cube)
    if fast_p1 is None:
        raise RuntimeError("Phase 1 搜索没有找到解")
    g1_state = cube.copy()
    for m in fast_p1:
        g1_state.multiply(move_cube[m])
    fast_p2 = phase2_search_fast(g1_state)
    if fast_p2 is None:
        raise RuntimeError("Phase 2 搜索没有找到解")

    recorder = _Recorder(node_limit, emit)
    p1_group, p1_moves, p1_nodes = _trace_phase1(cube, recorder, fast_p1)
    recorder.flush()
    if p1_group is None:
        raise RuntimeError("Phase 1 搜索没有找到解")

    g1_state = cube.copy()
    for m in p1_moves:
        g1_state.multiply(move_cube[m])

    p2_group, p2_moves, p2_nodes = _trace_phase2(g1_state, recorder, fast_p2)
    recorder.flush()
    if p2_group is None:
        raise RuntimeError("Phase 2 搜索没有找到解")

    solution = TraceSolution(
        p1_group=p1_group.index,
        p1_nodes=p1_nodes,
        p1_moves=p1_moves,
        p2_group=p2_group.index,
        p2_nodes=p2_nodes,
        p2_moves=p2_moves,
        elapsed=time.monotonic() - recorder.started,
    )
    return TraceResult(
        groups=tuple(recorder.groups),
        solution=solution,
        stats=recorder.stats_snapshot(),
    )
