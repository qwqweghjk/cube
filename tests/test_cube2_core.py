"""二阶魔方状态模型的断言。"""

from __future__ import annotations

import random
import unittest

from core.enums import Color
from core.layout import FACE_ORDER
from core.moves import Move
from cube2.core import (
    FACE_GRIDS,
    LOCAL_STICKERS,
    apply_algorithm,
    apply_move,
    cp_co,
    face_colors,
    is_solved,
    is_uniform,
    random_scramble,
    sanity_check,
    solved_state,
    sticker_colors,
)


class TestCube2State(unittest.TestCase):
    def test_solved_state(self) -> None:
        state = solved_state()
        self.assertTrue(is_solved(state))
        self.assertTrue(is_uniform(state))
        colors = sticker_colors(state)
        self.assertEqual(len(colors), 24)
        for color in Color:
            self.assertEqual(colors.count(color), 4)

    def test_face_net_covers_all_stickers(self) -> None:
        covered = [
            index
            for face in FACE_ORDER
            for row in FACE_GRIDS[face]
            for index in row
        ]
        self.assertEqual(sorted(covered), list(range(24)))
        for face in FACE_ORDER:
            grid = FACE_GRIDS[face]
            self.assertEqual(len(grid), 2)
            self.assertTrue(all(len(row) == 2 for row in grid))

    def test_face_colors(self) -> None:
        colors = face_colors(solved_state())
        for face in FACE_ORDER:
            expected = Color(FACE_ORDER.index(face))
            self.assertEqual(
                colors[face], [[expected, expected], [expected, expected]]
            )

    def test_quarter_turn_orders(self) -> None:
        solved = solved_state()
        for face in FACE_ORDER:
            state = solved
            for _ in range(4):
                state = apply_move(state, Move(face, 1))
            self.assertEqual(state, solved, face)

    def test_inverse_moves(self) -> None:
        solved = solved_state()
        for face in FACE_ORDER:
            state = apply_move(
                apply_move(solved, Move(face, 1)), Move(face, -1)
            )
            self.assertEqual(state, solved, face)

    def test_orientation_sum(self) -> None:
        rng = random.Random(11)
        state = solved_state()
        for move in random_scramble(60, rng):
            state = apply_move(state, move)
            _, co = cp_co(state)
            self.assertEqual(sum(co) % 3, 0, (move.notation, co))

    def test_scramble_changes_state(self) -> None:
        rng = random.Random(12)
        state = apply_algorithm(solved_state(), random_scramble(20, rng))
        self.assertFalse(is_solved(state))
        self.assertEqual(sorted(state.stickers), sorted(LOCAL_STICKERS))

    def test_sanity_check(self) -> None:
        sanity_check()


if __name__ == "__main__":
    unittest.main()
