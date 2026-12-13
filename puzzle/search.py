"""通用状态图搜索：BFS / 双向 DFS。

搜索器不关心谜题是什么，只依赖：
- 起始状态、目标状态；
- 每个动作的应用函数；
- 状态编码；
- 动作剪枝规则。

双向搜索要求动作集合对逆封闭，并且每个动作标记逆动作下标。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Hashable


class SearchError(RuntimeError):
    """搜索失败。"""


class SearchCancelled(RuntimeError):
    """搜索被外部停止。"""


@dataclass(frozen=True)
class SearchMove:
    name: str
    apply: Callable[[Any], Any]
    group: Hashable | None = None
    inverse: int | None = None


@dataclass
class SearchProblem:
    start: Any
    goal: Any
    moves: tuple[SearchMove, ...]
    key: Callable[[Any], Hashable] = lambda state: state
    can_follow: Callable[[int | None, int], bool] | None = None

    def allowed(self, previous: int | None, current: int) -> bool:
        if self.can_follow is not None:
            return self.can_follow(previous, current)
        if previous is None:
            return True
        previous_group = self.moves[previous].group
        current_group = self.moves[current].group
        if previous_group is None or current_group is None:
            return True
        return previous_group != current_group


@dataclass(frozen=True)
class SearchResult:
    path: tuple[int, ...]
    nodes: int
    depth: int

    @property
    def length(self) -> int:
        return len(self.path)


def collect(
    problem: SearchProblem,
    start: Any,
    depth: int,
    should_stop: Callable[[], bool] | None = None,
) -> tuple[dict[Hashable, tuple[int, ...]], int]:
    """从 start 深度优先枚举 depth 步内所有状态。

    返回 ``(状态编码 -> 动作下标路径, 访问节点数)``。
    """
    table: dict[Hashable, tuple[int, ...]] = {}
    nodes = 0

    def visit(state, remaining, previous, path):
        nonlocal nodes
        nodes += 1
        key = problem.key(state)
        if key not in table:
            table[key] = path
        if remaining == 0:
            return
        for move_index, move in enumerate(problem.moves):
            if not problem.allowed(previous, move_index):
                continue
            if should_stop is not None and should_stop():
                raise SearchCancelled("搜索已停止")
            visit(
                move.apply(state),
                remaining - 1,
                move_index,
                path + (move_index,),
            )

    visit(start, depth, None, ())
    return table, nodes


def bidirectional_solve(
    problem: SearchProblem,
    max_depth: int = 12,
    progress: Callable[[str], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    backward_cache: dict[int, tuple[dict[Hashable, tuple[int, ...]], int]] | None = None,
) -> SearchResult:
    """双向 DFS：正向 d//2 步，反向 d-d//2 步，从小到大尝试。"""
    for index, move in enumerate(problem.moves):
        if move.inverse is None:
            raise ValueError(f"动作 {index}（{move.name}）没有逆动作下标")
        if not 0 <= move.inverse < len(problem.moves):
            raise ValueError(f"动作 {index} 的逆动作下标越界")

    forward_cache: dict[
        int, tuple[dict[Hashable, tuple[int, ...]], int]
    ] = {}
    if backward_cache is None:
        backward_cache = {}

    for total_depth in range(max_depth + 1):
        if should_stop is not None and should_stop():
            raise SearchCancelled("搜索已停止")
        forward_depth = total_depth // 2
        backward_depth = total_depth - forward_depth
        if progress is not None:
            progress(
                f"双向 DFS：正向 {forward_depth} 步 / 反向 {backward_depth} 步"
            )

        if forward_depth not in forward_cache:
            forward_cache[forward_depth] = collect(
                problem, problem.start, forward_depth, should_stop
            )
        if backward_depth not in backward_cache:
            backward_cache[backward_depth] = collect(
                problem, problem.goal, backward_depth, should_stop
            )

        forward_table = forward_cache[forward_depth][0]
        backward_table = backward_cache[backward_depth][0]

        for key, forward_path in forward_table.items():
            backward_path = backward_table.get(key)
            if backward_path is None:
                continue
            inverted = tuple(
                problem.moves[move_index].inverse
                for move_index in reversed(backward_path)
            )
            path = forward_path + inverted
            return SearchResult(
                path=path,
                nodes=len(forward_table) + len(backward_table),
                depth=total_depth,
            )

    raise SearchError(f"在 {max_depth} 步内没有找到解")


def bfs(
    problem: SearchProblem,
    max_nodes: int = 1_000_000,
    should_stop: Callable[[], bool] | None = None,
) -> SearchResult:
    """单向 BFS，适合状态空间很小的谜题或测试。"""
    start_key = problem.key(problem.start)
    goal_key = problem.key(problem.goal)
    if start_key == goal_key:
        return SearchResult((), 1, 0)

    queue = deque([problem.start])
    parents: dict[Hashable, tuple[Hashable, int] | None] = {start_key: None}
    nodes = 1
    while queue:
        if should_stop is not None and should_stop():
            raise SearchCancelled("搜索已停止")
        state = queue.popleft()
        state_key = problem.key(state)
        for move_index, move in enumerate(problem.moves):
            next_state = move.apply(state)
            next_key = problem.key(next_state)
            if next_key in parents:
                continue
            parents[next_key] = (state_key, move_index)
            nodes += 1
            if next_key == goal_key:
                path = []
                cursor = next_key
                while parents[cursor] is not None:
                    previous, move = parents[cursor]
                    path.append(move)
                    cursor = previous
                path.reverse()
                return SearchResult(tuple(path), nodes, len(path))
            if nodes >= max_nodes:
                raise SearchError(f"BFS 超过节点上限 {max_nodes}")
            queue.append(next_state)

    raise SearchError("BFS 没有找到解")
