"""通用搜索器的断言：用一个 6 元环谜题验证。"""

from __future__ import annotations

import random
import unittest

from puzzle.permutation import cycle
from puzzle.search import bfs, bidirectional_solve, collect
from puzzle.spec import PuzzleMove, PuzzleSpec


def _ring_spec() -> PuzzleSpec:
    triples = ((0, 1, 2), (2, 3, 4), (4, 5, 0))
    moves = []
    for index, points in enumerate(triples):
        moves.append(
            PuzzleMove(
                name=f"r{index}",
                permutation=cycle(6, points),
                group=f"r{index}",
                inverse=index + 3,
            )
        )
    for index, points in enumerate(triples):
        moves.append(
            PuzzleMove(
                name=f"r{index}'",
                permutation=cycle(6, tuple(reversed(points))),
                group=f"r{index}",
                inverse=index,
            )
        )
    return PuzzleSpec(
        name="6 元环",
        sticker_count=6,
        solved=tuple(range(6)),
        moves=tuple(moves),
    )


class TestPuzzleSearch(unittest.TestCase):
    def setUp(self) -> None:
        self.spec = _ring_spec()

    def _scramble(self, count: int = 8):
        rng = random.Random(3)
        state = self.spec.solved
        for _ in range(count):
            state = self.spec.apply(state, rng.randrange(len(self.spec.moves)))
        return state

    def test_collect_zero_depth(self) -> None:
        problem = self.spec.to_search_problem(self.spec.solved)
        table, nodes = collect(problem, problem.start, 0)
        self.assertEqual(nodes, 1)
        self.assertEqual(len(table), 1)

    def test_bidirectional_solve(self) -> None:
        start = self._scramble(8)
        problem = self.spec.to_search_problem(start)
        result = bidirectional_solve(problem, max_depth=12)
        state = start
        for index in result.path:
            state = self.spec.apply(state, index)
        self.assertEqual(state, self.spec.solved)

    def test_bfs(self) -> None:
        start = self._scramble(5)
        problem = self.spec.to_search_problem(start)
        result = bfs(problem, max_nodes=100_000)
        state = start
        for index in result.path:
            state = self.spec.apply(state, index)
        self.assertEqual(state, self.spec.solved)


if __name__ == "__main__":
    unittest.main()
