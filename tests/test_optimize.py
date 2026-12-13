"""公式优化器：等价性与化简规则的断言。"""

from __future__ import annotations

import random
import unittest

from core.layout import solved_sticker_colors
from core.moves import (
    apply_move,
    optimize_algorithm,
    parse_algorithm,
    random_moves,
)


def optimized(text: str) -> list[str]:
    """把序列优化后转成记号列表。"""
    return [
        move.notation for move in optimize_algorithm(parse_algorithm(text))
    ]


def state_after(moves) -> list:
    colors = solved_sticker_colors()
    for move in moves:
        colors = apply_move(colors, move)
    return colors


class TestOptimizeAlgorithm(unittest.TestCase):
    def test_same_face_merge(self) -> None:
        self.assertEqual(optimized("U U"), ["U2"])
        self.assertEqual(optimized("U U U"), ["U'"])
        self.assertEqual(optimized("U U U U"), [])
        self.assertEqual(optimized("U2 U2"), [])
        self.assertEqual(optimized("U2 U"), ["U'"])

    def test_inverse_pair_cancels(self) -> None:
        self.assertEqual(optimized("R R'"), [])
        self.assertEqual(optimized("F2 F2"), [])
        self.assertEqual(optimized("D' D"), [])

    def test_opposite_face_commute(self) -> None:
        self.assertEqual(optimized("R L R'"), ["L"])
        self.assertEqual(optimized("R L R' L'"), [])
        self.assertEqual(optimized("U D U'"), ["D"])
        self.assertEqual(optimized("F B F' B'"), [])

    def test_no_reduction(self) -> None:
        self.assertEqual(optimized("R U R' U'"), ["R", "U", "R'", "U'"])
        self.assertEqual(optimized(""), [])

    def test_input_is_not_modified(self) -> None:
        moves = parse_algorithm("U U R")
        optimize_algorithm(moves)
        self.assertEqual([move.notation for move in moves], ["U", "U", "R"])

    def test_random_sequences_are_equivalent(self) -> None:
        rng = random.Random(20261113)
        for _ in range(200):
            moves = random_moves(rng.randint(0, 50), rng)
            result = optimize_algorithm(moves)
            self.assertEqual(state_after(moves), state_after(result))
            self.assertLessEqual(len(result), len(moves))

    def test_optimizing_twice_is_stable(self) -> None:
        for text in ("U U R L R' L' F F'", "R U R' U' U' R", "F B F' B' U2 U2"):
            once = optimize_algorithm(parse_algorithm(text))
            twice = optimize_algorithm(once)
            self.assertEqual(once, twice)


if __name__ == "__main__":
    unittest.main()
