"""搜索追踪的断言：路径与快速搜索一致、节点上限、批次推送。"""

from __future__ import annotations

import unittest

from core.layout import solved_sticker_colors
from core.moves import apply_move, parse_algorithm
from core.solver import INDEX_TO_MOVE, DEFAULT_CACHE_FILE, relative_cube, trace_solve
from core.solver.model import make_move_cube
from core.solver.search import phase1_search_fast, phase2_search_fast
from core.solver.trace import (
    INVERSE_MOVE_INDEX,
    STATUS_GOAL,
    TraceGroup,
    TraceNode,
    node_move_path,
    transition_moves,
)


def scramble(text: str):
    colors = solved_sticker_colors()
    for move in parse_algorithm(text):
        colors = apply_move(colors, move)
    return colors


@unittest.skipUnless(
    DEFAULT_CACHE_FILE.exists(), "求解表缓存不存在，跳过搜索树测试"
)
class TestTrace(unittest.TestCase):
    def test_paths_match_fast_search(self) -> None:
        for text in ("R U R' U' F2 D L'", "F R U' B D2 L2", "U2 R2 F2"):
            cube = relative_cube(scramble(text))
            fast_p1 = phase1_search_fast(cube)
            self.assertIsNotNone(fast_p1, text)
            g1 = cube.copy()
            move_cube = make_move_cube()
            for move in fast_p1:
                g1.multiply(move_cube[move])
            fast_p2 = phase2_search_fast(g1)

            result = trace_solve(cube, node_limit=300)
            self.assertIsNotNone(result.solution, text)
            self.assertEqual(list(result.solution.p1_moves), fast_p1, text)
            self.assertEqual(list(result.solution.p2_moves), fast_p2, text)

    def test_solution_restores_cube(self) -> None:
        colors = scramble("R U R' U' F2 D L'")
        result = trace_solve(relative_cube(colors), node_limit=500)
        state = colors
        for index in result.solution.moves:
            state = apply_move(state, INDEX_TO_MOVE[index])
        self.assertEqual(state, solved_sticker_colors())

    def test_node_limit(self) -> None:
        result = trace_solve(
            relative_cube(scramble("F R U' B D2 L2")), node_limit=50
        )
        self.assertTrue(result.stats.truncated)
        for group in result.groups:
            # 解法路径上的节点不受上限限制（最多额外 18 个）
            self.assertLessEqual(len(group.nodes), 50 + 18)

    def test_solution_path_is_connected(self) -> None:
        result = trace_solve(
            relative_cube(scramble("R U R' U' F2 D L'")), node_limit=2000
        )
        solution = result.solution
        p1 = result.groups[solution.p1_group]
        p2 = result.groups[solution.p2_group]
        self.assertEqual(p1.phase, 1)
        self.assertEqual(p2.phase, 2)
        for ids, group in (
            (solution.p1_nodes, p1),
            (solution.p2_nodes, p2),
        ):
            self.assertTrue(ids)
            for previous, current in zip(ids, ids[1:]):
                self.assertEqual(group.nodes[current].parent, previous)
            self.assertEqual(group.nodes[ids[-1]].status, STATUS_GOAL)

    def test_batches_stream(self) -> None:
        batches = []
        result = trace_solve(
            relative_cube(scramble("R U R' U' F2 D L'")),
            node_limit=200,
            emit=batches.append,
        )
        self.assertTrue(batches)
        streamed = sum(len(batch.nodes) for batch in batches)
        recorded = sum(len(group.nodes) for group in result.groups)
        self.assertEqual(streamed, recorded)
        self.assertEqual(result.stats.recorded, recorded)

    def test_solved_cube(self) -> None:
        result = trace_solve(
            relative_cube(solved_sticker_colors()), node_limit=200
        )
        self.assertEqual(result.solution.length, 0)
        self.assertEqual(len(result.groups), 2)
        self.assertEqual(result.groups[0].nodes[0].status, STATUS_GOAL)


class TestMovePaths(unittest.TestCase):
    def test_inverse_table(self) -> None:
        for index, inverse in enumerate(INVERSE_MOVE_INDEX):
            self.assertEqual(INVERSE_MOVE_INDEX[inverse], index)

    def test_transition(self) -> None:
        self.assertEqual(transition_moves((), (0,)), (0,))
        self.assertEqual(transition_moves((0,), ()), (2,))
        # 0 和 4 的共同前缀长度为 1：撤销 4，执行 7
        self.assertEqual(transition_moves((0, 4), (0, 7)), (4, 7))
        self.assertEqual(transition_moves((0, 4), (0, 4)), ())

    def test_node_move_path(self) -> None:
        group = TraceGroup(index=0, phase=1, depth=2)
        root = TraceNode(0, None, 0, None, (0, 0, 0), 0, "root")
        child = TraceNode(1, 0, 1, 0, (0, 0, 0), 0, "expanded")
        goal = TraceNode(2, 1, 2, 4, (0, 0, 0), 0, "goal")
        group.nodes = [root, child, goal]
        self.assertEqual(node_move_path(group, root), ())
        self.assertEqual(node_move_path(group, child), (0,))
        self.assertEqual(node_move_path(group, goal), (0, 4))


if __name__ == "__main__":
    unittest.main()
