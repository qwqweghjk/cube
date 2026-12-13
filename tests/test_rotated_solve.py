"""整体旋转后的合法状态：内部归一化求解，再把解法共轭回当前视角。"""

from __future__ import annotations

import unittest

from core.layout import solved_sticker_colors
from core.moves import apply_move, parse_algorithm, permute
from core.solver import solve_colors
from core.state import find_center_symmetry
from core.symmetry import (
    conjugate_algorithm,
    rotations,
    sticker_destinations,
)


class TestRotatedSolve(unittest.TestCase):
    def test_rotated_state_solves_in_place(self) -> None:
        state = solved_sticker_colors()
        for move in parse_algorithm("R U F' D2 L"):
            state = apply_move(state, move)

        symmetry = next(
            s for s in rotations() if s.name == "绕直线 X=Y=Z 旋转 120°"
        )
        dest = sticker_destinations(symmetry)
        inverse = [0] * len(dest)
        for source, target in enumerate(dest):
            inverse[target] = source

        # 当前画面是解好的状态整体转了一下
        current = permute(state, inverse)
        info = find_center_symmetry(current)
        self.assertIsNotNone(info)
        self.assertEqual(info.kind, "rotation")

        # 内部归一化后仍然得到标准配色，可以直接交给 Kociemba
        normalized = permute(current, sticker_destinations(info.symmetry))
        self.assertEqual(normalized, state)

        result = solve_colors(normalized, time_limit=0)
        solution = conjugate_algorithm(result.moves, info.symmetry)

        solved = list(current)
        for move in solution:
            solved = apply_move(solved, move)
        for face in range(6):
            self.assertEqual(
                len(set(solved[face * 9:(face + 1) * 9])),
                1,
                f"第 {face} 面没有还原",
            )


if __name__ == "__main__":
    unittest.main()
