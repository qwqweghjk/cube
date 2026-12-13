"""魔方状态（54 张贴纸）生成与文本序列化的断言。"""

from __future__ import annotations

import unittest

from core.cube_states import colors_from_text, colors_to_text, state_after_sequence
from core.enums import Color
from core.layout import solved_sticker_colors
from core.moves import apply_move, parse_algorithm, sequence_order


class TestCubeStates(unittest.TestCase):
    def test_empty_sequence_is_solved(self) -> None:
        self.assertEqual(state_after_sequence([]), solved_sticker_colors())

    def test_sequence_keeps_color_counts(self) -> None:
        colors = state_after_sequence(parse_algorithm("R U R' U'"))
        self.assertNotEqual(colors, solved_sticker_colors())
        self.assertEqual(len(colors), 54)
        for color in Color:
            self.assertEqual(colors.count(color), 9, color.name)

    def test_order_times_sequence_returns_to_solved(self) -> None:
        moves = parse_algorithm("R U")
        state = solved_sticker_colors()
        for _ in range(sequence_order(moves)):
            for move in moves:
                state = apply_move(state, move)
        self.assertEqual(state, solved_sticker_colors())

    def test_text_roundtrip(self) -> None:
        colors = state_after_sequence(parse_algorithm("F2 D L'"))
        text = colors_to_text(colors)
        self.assertEqual(len(text), 54)
        self.assertTrue(set(text) <= set("URFDLB"))
        self.assertEqual(colors_from_text(text), colors)

    def test_unfilled_stickers(self) -> None:
        colors = [None] * 54
        text = colors_to_text(colors)
        self.assertEqual(text, "." * 54)
        self.assertEqual(colors_from_text(text), colors)

    def test_bad_input(self) -> None:
        with self.assertRaises(ValueError):
            colors_to_text([Color.U] * 53)
        with self.assertRaises(ValueError):
            colors_from_text("U" * 53)
        with self.assertRaises(ValueError):
            colors_from_text("X" * 54)


if __name__ == "__main__":
    unittest.main()
