"""Kociemba 求解器的断言（需要先有 cache/kociemba_tables.pkl）。"""

from __future__ import annotations

import unittest

from core.enums import Color
from core.layout import solved_sticker_colors
from core.moves import apply_move, parse_algorithm
from core.solver import (
    DEFAULT_CACHE_FILE,
    PRUNING_TABLES,
    SolverError,
    pruning_value,
    solve_between,
    solve_colors,
)


def scramble(text: str):
    colors = solved_sticker_colors()
    for move in parse_algorithm(text):
        colors = apply_move(colors, move)
    return colors


class TestValidation(unittest.TestCase):
    def test_unfilled_sticker(self) -> None:
        colors = solved_sticker_colors()
        colors[0] = None
        with self.assertRaises(SolverError):
            solve_colors(colors, time_limit=0)

    def test_wrong_color_counts(self) -> None:
        colors = solved_sticker_colors()
        colors[0] = Color.R
        with self.assertRaises(SolverError):
            solve_colors(colors, time_limit=0)

    def test_non_standard_centers(self) -> None:
        colors = solved_sticker_colors()
        colors[4], colors[13] = colors[13], colors[4]
        with self.assertRaises(SolverError):
            solve_colors(colors, time_limit=0)

    def test_illegal_state(self) -> None:
        # 交换两张不同颜色的贴纸：数量仍合法，但块结构非法
        colors = solved_sticker_colors()
        colors[5], colors[10] = colors[10], colors[5]
        with self.assertRaises(SolverError):
            solve_colors(colors, time_limit=0)


@unittest.skipUnless(
    DEFAULT_CACHE_FILE.exists(), "求解表缓存不存在，跳过求解集成测试"
)
class TestSolve(unittest.TestCase):
    def test_solved_state(self) -> None:
        result = solve_colors(solved_sticker_colors(), time_limit=0)
        self.assertEqual(result.length, 0)
        self.assertEqual(result.solution_text, "")

    def test_solution_restores_cube(self) -> None:
        for text in ("R U R' U' F2 D L'", "R U", "F R U' B D2 L2"):
            colors = scramble(text)
            result = solve_colors(colors, time_limit=0)
            state = colors
            for move in result.moves:
                state = apply_move(state, move)
            self.assertEqual(state, solved_sticker_colors(), text)

    def test_short_scramble_is_optimal(self) -> None:
        result = solve_colors(scramble("R U"), time_limit=2.0)
        self.assertEqual(result.length, 2)
        self.assertTrue(result.optimal)

    def test_solve_to_target_state(self) -> None:
        current = scramble("R U R' U' F2")
        target = scramble("L D' B2 U")
        result = solve_between(current, target, time_limit=0)
        state = current
        for move in result.moves:
            state = apply_move(state, move)
        self.assertEqual(state, target)

    def test_target_same_as_current(self) -> None:
        colors = scramble("R U")
        result = solve_between(colors, colors, time_limit=0)
        self.assertEqual(result.length, 0)

    def test_invalid_target(self) -> None:
        target = solved_sticker_colors()
        target[5], target[10] = target[10], target[5]
        with self.assertRaises(SolverError):
            solve_between(solved_sticker_colors(), target, time_limit=0)


@unittest.skipUnless(
    DEFAULT_CACHE_FILE.exists(), "求解表缓存不存在，跳过剪枝表测试"
)
class TestPruning(unittest.TestCase):
    def test_solved_coordinates_are_zero(self) -> None:
        for spec in PRUNING_TABLES:
            self.assertEqual(pruning_value(spec["key"], 0, 0), 0, spec["key"])

    def test_nonzero_distance(self) -> None:
        value = pruning_value("ts", 1, 0)
        self.assertIsNotNone(value)
        self.assertGreaterEqual(value, 1)

    def test_range_errors(self) -> None:
        with self.assertRaises(ValueError):
            pruning_value("ts", 2187, 0)
        with self.assertRaises(ValueError):
            pruning_value("ts", 0, 495)
        with self.assertRaises(ValueError):
            pruning_value("unknown", 0, 0)


if __name__ == "__main__":
    unittest.main()
