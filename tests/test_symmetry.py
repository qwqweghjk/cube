"""24 个纯空间旋转 + 24 个镜像操作的断言。"""

from __future__ import annotations

import unittest

from core.layout import BLOCK_SLOTS, STICKER_SLOTS, solved_sticker_colors
from core.moves import (
    Move,
    apply_move,
    permute,
    sticker_destinations as move_destinations,
)
from core.symmetry import (
    block_destinations,
    conjugate_algorithm,
    conjugate_move,
    mirror_groups,
    mirrors,
    rotate_coord,
    rotation_groups,
    rotations,
    sanity_check,
    sticker_destinations,
    transform_matrix_at,
)


def _det(m):
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


class TestCounts(unittest.TestCase):
    def test_24_and_24(self) -> None:
        rots = rotations()
        mirs = mirrors()
        self.assertEqual(len(rots), 24)
        self.assertEqual(len(mirs), 24)
        self.assertEqual(len({s.matrix for s in rots}), 24)
        self.assertEqual(len({s.matrix for s in mirs}), 24)
        self.assertFalse({s.matrix for s in rots} & {s.matrix for s in mirs})

    def test_determinants(self) -> None:
        for sym in rotations():
            self.assertEqual(_det(sym.matrix), 1, sym.name)
        for sym in mirrors():
            self.assertEqual(_det(sym.matrix), -1, sym.name)

    def test_diagonal_names_use_line_equations(self) -> None:
        rot_names = {s.name for s in rotations()}
        self.assertIn("绕直线 X=Y=Z 旋转 120°", rot_names)
        self.assertIn("绕直线 -X=Y=Z 旋转 240°", rot_names)
        self.assertIn("绕直线 X=Y 且 Z=0 旋转 180°", rot_names)
        self.assertIn("绕直线 Y=-Z 且 X=0 旋转 180°", rot_names)
        mirror_names = {s.name for s in mirrors()}
        self.assertIn(
            "绕直线 X=Y=Z 旋转 60°，再关于 X+Y+Z=0 平面镜像",
            mirror_names,
        )
        self.assertIn(
            "绕 X 轴 90°，再关于 X=0 平面镜像", mirror_names
        )
        self.assertFalse(
            any("垂直平面" in name for name in mirror_names)
        )

    def test_groups_cover_everything(self) -> None:
        self.assertEqual(sum(len(ops) for _, ops in rotation_groups()), 24)
        self.assertEqual(sum(len(ops) for _, ops in mirror_groups()), 24)
        self.assertEqual(len({s.name for s in rotations()}), 24)
        self.assertEqual(len({s.name for s in mirrors()}), 24)


class TestAnimationPhases(unittest.TestCase):
    def test_rotoreflection_rotates_then_mirrors(self) -> None:
        sym = next(s for s in mirrors() if s.group == "轴转 + 镜像")
        axis = sym.axis

        def apply(matrix):
            return tuple(
                sum(matrix[i][j] * axis[j] for j in range(3))
                for i in range(3)
            )

        # 前半段只旋转：轴方向上的法向保持不变。
        for progress in (0.1, 0.25, 0.5):
            mapped = apply(transform_matrix_at(sym, progress))
            for index in range(3):
                self.assertAlmostEqual(
                    mapped[index], axis[index], places=6
                )

        # 后半段开始压扁：进度 0.75 时法向正好变为 0。
        mapped = apply(transform_matrix_at(sym, 0.75))
        for value in mapped:
            self.assertAlmostEqual(value, 0.0, places=6)

        end = transform_matrix_at(sym, 1.0)
        rounded = tuple(
            tuple(int(round(value)) for value in row) for row in end
        )
        self.assertEqual(rounded, sym.matrix)


class TestPermutations(unittest.TestCase):
    def test_block_and_sticker_destinations(self) -> None:
        for sym in rotations() + mirrors():
            self.assertEqual(sorted(block_destinations(sym)), list(range(26)), sym.name)
            self.assertEqual(sorted(sticker_destinations(sym)), list(range(54)), sym.name)
            # 中心块仍然落在中心块槽位
            for i, slot in enumerate(BLOCK_SLOTS):
                target = BLOCK_SLOTS[block_destinations(sym)[i]]
                self.assertEqual(target.kind, slot.kind, sym.name)

    def test_normals_follow(self) -> None:
        for sym in rotations() + mirrors():
            dest = sticker_destinations(sym)
            for slot in STICKER_SLOTS:
                self.assertEqual(
                    rotate_coord(slot.normal, sym.matrix),
                    STICKER_SLOTS[dest[slot.index]].normal,
                    sym.name,
                )

    def test_identity_changes_nothing(self) -> None:
        identity = next(s for s in rotations() if s.angle == 0)
        self.assertEqual(block_destinations(identity), list(range(26)))
        self.assertEqual(sticker_destinations(identity), list(range(54)))

    def test_rot_z_90_cycles_centers(self) -> None:
        rot_z = next(s for s in rotations() if s.name == "绕 Z 轴 90°")
        dest = block_destinations(rot_z)
        by_code = {slot.code: i for i, slot in enumerate(BLOCK_SLOTS)}
        # (x,y) -> (-y,x)：R 中心 -> F 中心
        self.assertEqual(dest[by_code["R"]], by_code["F"])

    def test_x0_mirror_swaps_lr(self) -> None:
        mirror = next(s for s in mirrors() if s.name == "关于 X=0 平面镜像")
        dest = block_destinations(mirror)
        by_code = {slot.code: i for i, slot in enumerate(BLOCK_SLOTS)}
        self.assertEqual(dest[by_code["R"]], by_code["L"])
        self.assertEqual(dest[by_code["URF"]], by_code["UFL"])
        self.assertEqual(dest[by_code["U"]], by_code["U"])
        self.assertEqual(dest[by_code["D"]], by_code["D"])


class TestAnimationMatrix(unittest.TestCase):
    def test_end_matrix_equals_target(self) -> None:
        for sym in rotations() + mirrors():
            end = transform_matrix_at(sym, 1.0)
            rounded = tuple(tuple(int(round(x)) for x in row) for row in end)
            self.assertEqual(rounded, sym.matrix, sym.name)

    def test_start_matrix_is_identity(self) -> None:
        for sym in rotations() + mirrors():
            start = transform_matrix_at(sym, 0.0)
            expected = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
            for row_a, row_b in zip(start, expected):
                for a, b in zip(row_a, row_b):
                    self.assertAlmostEqual(a, b, places=9)


class TestState(unittest.TestCase):
    def test_mirror_then_mirror_is_a_rotation(self) -> None:
        color = solved_sticker_colors()
        mirror = next(s for s in mirrors() if s.name == "关于 Z=0 平面镜像")
        dest = sticker_destinations(mirror)
        state = permute(permute(color, dest), dest)
        self.assertEqual(state, color)  # 镜像两次回到原状态

    def test_rotation_and_inverse_restore(self) -> None:
        # 旋转 + 逆旋转 = 原状态
        colors = solved_sticker_colors()
        rot = next(s for s in rotations() if s.name == "绕直线 X=Y=Z 旋转 120°")
        inverse = next(s for s in rotations() if s.name == "绕直线 X=Y=Z 旋转 240°")
        state = permute(permute(colors, sticker_destinations(rot)),
                        sticker_destinations(inverse))
        self.assertEqual(state, colors)

    def test_symmetry_and_face_turn_share_permutation_style(self) -> None:
        # 纯空间旋转和基本旋转都能用 permute 搬运，结果长度与颜色守恒
        colors = solved_sticker_colors()
        rot = next(s for s in rotations() if s.name == "绕 Y 轴 180°")
        state = permute(colors, sticker_destinations(rot))
        self.assertEqual(len(state), 54)
        for value in set(colors):
            self.assertEqual(state.count(value), colors.count(value))
        # 基本旋转的 4 次复合不影响这套逻辑
        state = permute(state, sticker_destinations(rot))
        self.assertEqual(state, colors)

    def test_move_and_symmetry_are_independent_apis(self) -> None:
        # 轮换一次单层旋转之后再做对称操作，仍然是合法置换
        colors = solved_sticker_colors()
        from core.moves import sticker_destinations as move_dest
        colors = permute(colors, move_dest(Move("R", 1)))
        mirror = next(s for s in mirrors() if s.name == "关于原点反演")
        colors = permute(colors, sticker_destinations(mirror))
        for value in set(colors):
            self.assertEqual(colors.count(value), 9)

    def test_conjugate_move_matches_rotated_state(self) -> None:
        """24 个整体旋转 × 18 个基本旋转：共轭结果与整体坐标变换一致。"""
        colors = solved_sticker_colors()
        for move in (Move("R"), Move("U"), Move("F", -1), Move("D", 2)):
            colors = apply_move(colors, move)

        for symmetry in rotations():
            dest = sticker_destinations(symmetry)
            inverse = [0] * len(dest)
            for source, target in enumerate(dest):
                inverse[target] = source
            rotated = permute(colors, dest)
            for face in "URFDLB":
                for turns in (1, -1, 2):
                    move = Move(face, turns)
                    expected = permute(
                        apply_move(rotated, move), inverse
                    )
                    actual = apply_move(
                        colors, conjugate_move(move, symmetry)
                    )
                    self.assertEqual(
                        actual, expected, f"{symmetry.name} / {move.notation}"
                    )

    def test_conjugate_algorithm_keeps_order(self) -> None:
        symmetry = next(
            s for s in rotations() if s.name == "绕直线 X=Y=Z 旋转 120°"
        )
        moves = (Move("R"), Move("U"), Move("F", -1), Move("D", 2))
        conjugated = conjugate_algorithm(moves, symmetry)
        self.assertEqual(len(conjugated), len(moves))
        for original, result in zip(moves, conjugated):
            self.assertEqual(result.turns, original.turns)
            self.assertEqual(
                result, conjugate_move(original, symmetry)
            )

    def test_sanity_check(self) -> None:
        sanity_check()


if __name__ == "__main__":
    unittest.main()
