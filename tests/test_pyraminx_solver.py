"""金字塔求解器的断言。"""

from __future__ import annotations

import random
import unittest

from pyraminx.core import (
    PyraminxMove,
    apply_algorithm,
    apply_move,
    is_solved,
    random_scramble,
    solved_state,
)
from pyraminx.solver import solve_state


class TestPyraminxSolver(unittest.TestCase):
    def test_solved_returns_empty(self) -> None:
        result = solve_state(solved_state())
        self.assertEqual(result.length, 0)
        self.assertEqual(result.moves, ())
        self.assertEqual(result.nodes, 0)

    def test_random_scrambles(self) -> None:
        rng = random.Random(31)
        for index in range(8):
            state = apply_algorithm(
                solved_state(), random_scramble(20, rng)
            )
            result = solve_state(state)
            final = apply_algorithm(state, result.moves)
            self.assertTrue(is_solved(final), index)
            self.assertGreater(result.length, 0, index)

    def test_tip_only(self) -> None:
        state = solved_state()
        state = apply_move(state, PyraminxMove("tip", "U", 1))
        state = apply_move(state, PyraminxMove("tip", "L", -1))
        state = apply_move(state, PyraminxMove("tip", "B", 2))
        result = solve_state(state)
        self.assertTrue(all(move.kind == "tip" for move in result.moves))
        self.assertTrue(is_solved(apply_algorithm(state, result.moves)))


if __name__ == "__main__":
    unittest.main()
