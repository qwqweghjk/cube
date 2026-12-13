"""二阶魔方双向 DFS 求解器的断言。"""

from __future__ import annotations

import random
import unittest

from cube2.core import (
    apply_algorithm,
    apply_symmetry,
    cp_co,
    is_solved,
    is_uniform,
    random_scramble,
    solved_state,
)
from cube2.solver import normalize, solve_state


class TestCube2Solver(unittest.TestCase):
    def test_solved_returns_empty(self) -> None:
        result = solve_state(solved_state())
        self.assertEqual(result.length, 0)
        self.assertEqual(result.moves, ())
        self.assertIsNone(result.final_symmetry)

    def test_normalize_fixes_anchor(self) -> None:
        rng = random.Random(21)
        for _ in range(20):
            state = apply_algorithm(solved_state(), random_scramble(20, rng))
            normalized, _symmetry = normalize(state)
            cp, co = cp_co(normalized)
            self.assertEqual(cp[6], 6)
            self.assertEqual(co[6], 0)

    def test_random_scrambles_are_solved(self) -> None:
        rng = random.Random(22)
        for index in range(8):
            state = apply_algorithm(solved_state(), random_scramble(20, rng))
            result = solve_state(state)
            self.assertLessEqual(result.length, 11, index)
            final = apply_algorithm(state, result.moves)
            self.assertTrue(is_uniform(final), index)
            if result.final_symmetry is None:
                self.assertTrue(is_solved(final), index)
            else:
                self.assertTrue(
                    is_solved(apply_symmetry(final, result.final_symmetry)),
                    index,
                )

    def test_hand_scramble(self) -> None:
        # 经典“性感动人”序列重复两次不等于还原，求解器应能处理
        from core.moves import parse_algorithm

        state = apply_algorithm(
            solved_state(), parse_algorithm("R U R' U' R U R' U'")
        )
        result = solve_state(state)
        final = apply_algorithm(state, result.moves)
        self.assertTrue(is_uniform(final))
        self.assertLessEqual(result.length, 11)


if __name__ == "__main__":
    unittest.main()
