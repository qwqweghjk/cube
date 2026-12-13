"""金字塔核心模型的断言。"""

from __future__ import annotations

import unittest
from collections import deque

from pyraminx.core import (
    ALL_MOVES,
    FACE_COLORS,
    SOLVER_FACE_MOVES,
    PyraminxMove,
    PyraminxState,
    apply_move,
    face_colors,
    inverse_move,
    is_solved,
    parse_move,
    sanity_check,
    solve_tips,
    solved_state,
    sticker_permutation,
)


class TestPyraminxCore(unittest.TestCase):
    def test_sanity_check(self) -> None:
        sanity_check()

    def test_move_orders_and_inverse(self) -> None:
        solved = solved_state()
        for move in ALL_MOVES:
            state = solved
            for _ in range(3):
                state = apply_move(state, move)
            self.assertEqual(state, solved, move.notation)
            self.assertEqual(
                apply_move(apply_move(solved, move), inverse_move(move)),
                solved,
                move.notation,
            )

    def test_parse_move(self) -> None:
        self.assertEqual(parse_move("U").notation, "U")
        self.assertEqual(parse_move("u'").notation, "u'")
        self.assertEqual(parse_move("R2").notation, "R2")
        self.assertEqual(parse_move("r").kind, "tip")

    def test_face_colors_solved(self) -> None:
        colors = face_colors(solved_state())
        self.assertEqual(len(colors), 4)
        for face in range(4):
            self.assertEqual(len(colors[face]), 9)
            self.assertTrue(
                all(color == FACE_COLORS[face] for color in colors[face])
            )

    def test_sticker_permutations(self) -> None:
        for move in ALL_MOVES:
            self.assertEqual(
                sorted(sticker_permutation(move)), list(range(36))
            )

    def test_edge_group_has_11520_states(self) -> None:
        start = (tuple(range(6)), (0,) * 6)
        seen = {start}
        queue = deque([start])
        while queue:
            ep, eo = queue.popleft()
            state = PyraminxState(ep, eo, (0,) * 4, (0,) * 4)
            for move in SOLVER_FACE_MOVES:
                next_state = apply_move(state, move)
                key = (next_state.ep, next_state.eo)
                if key not in seen:
                    seen.add(key)
                    queue.append(key)
        self.assertEqual(len(seen), 11_520)

    def test_solve_tips(self) -> None:
        state = solved_state()
        state = apply_move(state, PyraminxMove("tip", "U", 1))
        state = apply_move(state, PyraminxMove("tip", "R", -1))
        self.assertFalse(is_solved(state))
        moves, final = solve_tips(state)
        self.assertTrue(moves)
        self.assertTrue(is_solved(final))


if __name__ == "__main__":
    unittest.main()
