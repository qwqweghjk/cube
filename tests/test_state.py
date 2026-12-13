"""逻辑状态：位置/方向数组、方向总和、坐标、状态分类。"""

from __future__ import annotations

import itertools
import pathlib
import random
import sys
import unittest

from core.enums import Color
from core.layout import BLOCK_SLOTS, STICKER_SLOTS, solved_sticker_colors
from core.moves import (
    Move,
    apply_move,
    block_destinations,
    parse_algorithm,
    permute,
    sticker_destinations,
)
from core.state import (
    compute,
    compute_colors,
    corner_orientations,
    corner_positions,
    edge_orientations,
    edge_positions,
    find_center_symmetry,
    permutation_rank,
    slice_coord,
)
from core.symmetry import mirrors, rotations, sticker_destinations as symmetry_sticker_destinations

_FACES = "URFDLB"
_REFERENCE_DIR = pathlib.Path(__file__).resolve().parents[1] / "参考资料" / "kociemba"


def _identity():
    return list(range(len(BLOCK_SLOTS))), list(range(len(STICKER_SLOTS)))


def _apply(sequence):
    blocks, stickers = _identity()
    for move in sequence:
        blocks = permute(blocks, block_destinations(move))
        stickers = permute(stickers, sticker_destinations(move))
    return blocks, stickers


def _random_sequence(rng, length=25):
    return [Move(rng.choice(_FACES), rng.choice((1, -1, 2))) for _ in range(length)]


class TestSolved(unittest.TestCase):
    def test_solved_state(self) -> None:
        state = compute(*_identity())
        self.assertEqual(state.cp, tuple(range(8)))
        self.assertEqual(state.ep, tuple(range(12)))
        self.assertEqual(state.co, (0,) * 8)
        self.assertEqual(state.eo, (0,) * 12)
        self.assertEqual(
            (state.corner_twist, state.edge_flip, state.slice), (0, 0, 0)
        )
        self.assertEqual(
            (state.corner_perm, state.edge_perm, state.slice_perm), (0, 0, 0)
        )
        self.assertEqual(
            (state.corner_orientation_sum, state.edge_orientation_sum), (0, 0)
        )
        self.assertTrue(state.solved)
        self.assertTrue(state.legal)
        self.assertTrue(state.g1)
        self.assertEqual(state.status, "还原态")

    def test_u_turn_is_g1(self) -> None:
        state = compute(*_apply([Move("U", 1)]))
        self.assertEqual(state.cp, (3, 0, 1, 2, 4, 5, 6, 7))
        self.assertEqual(state.ep, (3, 0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11))
        self.assertEqual(state.co, (0,) * 8)
        self.assertEqual(state.eo, (0,) * 12)
        self.assertEqual(state.slice, 0)
        self.assertEqual(state.status, "G1")
        self.assertFalse(state.solved)

    def test_r_turn_twists_corners(self) -> None:
        state = compute(*_apply([Move("R", 1)]))
        self.assertGreater(state.corner_twist, 0)
        self.assertGreater(state.corner_orientation_sum, 0)
        self.assertEqual(state.edge_flip, 0)
        self.assertEqual(state.status, "一般状态")


class TestOrientation(unittest.TestCase):
    def test_orientation_sums_are_invariant_under_turns(self) -> None:
        rng = random.Random(2024)
        for _ in range(20):
            state = compute(*_apply(_random_sequence(rng)))
            self.assertEqual(state.corner_orientation_sum % 3, 0)
            self.assertEqual(state.edge_orientation_sum % 2, 0)
            self.assertTrue(state.legal)

    def test_positions_and_orientations_direct(self) -> None:
        blocks, stickers = _apply([Move("F", 1)])
        self.assertEqual(corner_positions(blocks), [1, 5, 2, 3, 0, 4, 6, 7])
        # F 会把四个棱块的方向翻过来；角块方向增量总和是 6（3 的倍数）
        self.assertEqual(sum(edge_orientations(stickers, blocks)), 4)
        self.assertEqual(sum(corner_orientations(stickers)), 6)

    def test_mirror_and_rotation_are_legal(self) -> None:
        from core.symmetry import block_destinations as sym_blocks
        from core.symmetry import mirrors, rotations
        from core.symmetry import sticker_destinations as sym_stickers

        for sym in rotations() + mirrors():
            blocks = permute(list(range(26)), sym_blocks(sym))
            stickers = permute(list(range(54)), sym_stickers(sym))
            state = compute(blocks, stickers)
            self.assertTrue(state.legal, sym.name)
            self.assertEqual(state.corner_orientation_sum % 3, 0, sym.name)
            self.assertEqual(state.edge_orientation_sum % 2, 0, sym.name)


class TestCoordinates(unittest.TestCase):
    def test_permutation_rank_is_bijection_small(self) -> None:
        ranks = {permutation_rank(p) for p in itertools.permutations(range(4))}
        self.assertEqual(ranks, set(range(24)))
        self.assertEqual(permutation_rank(list(range(4))), 0)

    def test_permutation_rank_rejects_invalid_input(self) -> None:
        with self.assertRaises(ValueError):
            permutation_rank([0, 2, 3])

    def test_slice_coordinate_examples(self) -> None:
        self.assertEqual(slice_coord(list(range(12))), 0)
        # 把一个中层棱挪到最前面，坐标不再为 0
        moved = list(range(12))
        moved[0], moved[8] = moved[8], moved[0]
        self.assertNotEqual(slice_coord(moved), 0)

    def test_coordinate_ranges(self) -> None:
        rng = random.Random(99)
        for _ in range(10):
            state = compute(*_apply(_random_sequence(rng, 40)))
            self.assertTrue(0 <= state.corner_twist < 3**7)
            self.assertTrue(0 <= state.edge_flip < 2**11)
            self.assertTrue(0 <= state.slice < 495)
            self.assertTrue(0 <= state.corner_perm < 40320)
            if state.edge_perm is not None:
                self.assertTrue(0 <= state.edge_perm < 40320)
                self.assertTrue(0 <= state.slice_perm < 24)

    def test_undefined_coordinates_outside_slice_zero(self) -> None:
        # 随便找一个 slice 不为 0 的状态
        rng = random.Random(5)
        for _ in range(200):
            state = compute(*_apply(_random_sequence(rng, 6)))
            if state.slice != 0:
                self.assertIsNone(state.edge_perm)
                self.assertIsNone(state.slice_perm)
                return
        self.skipTest("没有找到 slice != 0 的状态")


class TestReference(unittest.TestCase):
    """与 参考资料/kociemba 的 CubieCube 对拍。"""

    @classmethod
    def setUpClass(cls) -> None:
        if not _REFERENCE_DIR.is_dir():
            raise unittest.SkipTest("参考实现不存在")
        if str(_REFERENCE_DIR) not in sys.path:
            sys.path.insert(0, str(_REFERENCE_DIR))
        try:
            from cubiecube import CubieCube, make_move_cube  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise unittest.SkipTest(f"无法导入参考实现：{exc}") from exc
        cls.cubie_cube = CubieCube
        cls.moves = make_move_cube()

    def _reference(self, sequence):
        cube = self.cubie_cube()
        for move in sequence:
            k = {1: 0, 2: 1, -1: 2}[move.turns]
            cube.multiply(self.moves[3 * _FACES.index(move.face) + k])
        return cube

    def test_arrays_match_reference(self) -> None:
        rng = random.Random(17)
        for _ in range(25):
            sequence = _random_sequence(rng, 30)
            state = compute(*_apply(sequence))
            cube = self._reference(sequence)
            self.assertEqual(list(state.cp), cube.cp)
            self.assertEqual(list(state.co), cube.co)
            self.assertEqual(list(state.ep), cube.ep)
            self.assertEqual(list(state.eo), cube.eo)

    def test_state_classification_matches_reference(self) -> None:
        rng = random.Random(23)
        for _ in range(15):
            sequence = _random_sequence(rng, 12)
            state = compute(*_apply(sequence))
            cube = self._reference(sequence)
            self.assertEqual(state.solved, cube.is_solved())


class TestComputeColors(unittest.TestCase):
    def test_solved(self) -> None:
        state = compute_colors(solved_sticker_colors())
        self.assertTrue(state.legal)
        self.assertTrue(state.solved)
        self.assertEqual(state.status, "还原态")

    def test_scramble_is_legal(self) -> None:
        colors = solved_sticker_colors()
        for move in parse_algorithm("R U R' U' F2 D L'"):
            colors = apply_move(colors, move)
        state = compute_colors(colors)
        self.assertTrue(state.legal)
        self.assertFalse(state.solved)
        self.assertEqual(state.status, "一般状态")

    def test_swapped_stickers_illegal(self) -> None:
        colors = solved_sticker_colors()
        colors[5], colors[10] = colors[10], colors[5]
        state = compute_colors(colors)
        self.assertFalse(state.legal)
        self.assertEqual(state.status, "非法状态")

    def test_wrong_color_count_illegal(self) -> None:
        colors = solved_sticker_colors()
        colors[0] = Color.R
        self.assertFalse(compute_colors(colors).legal)

    def test_incomplete_illegal(self) -> None:
        colors = solved_sticker_colors()
        colors[0] = None
        self.assertFalse(compute_colors(colors).legal)

    def test_bad_centers_illegal(self) -> None:
        colors = solved_sticker_colors()
        colors[4], colors[13] = colors[13], colors[4]
        self.assertFalse(compute_colors(colors).legal)

    def test_matches_identity_state(self) -> None:
        sequence = parse_algorithm("R U R' U' F2 D L'")
        blocks, stickers = _apply(sequence)
        identity = compute(blocks, stickers)
        colors = solved_sticker_colors()
        for move in sequence:
            colors = apply_move(colors, move)
        color_state = compute_colors(colors)
        self.assertEqual(identity.cp, color_state.cp)
        self.assertEqual(identity.co, color_state.co)
        self.assertEqual(identity.ep, color_state.ep)
        self.assertEqual(identity.eo, color_state.eo)
        self.assertEqual(identity.corner_twist, color_state.corner_twist)
        self.assertEqual(identity.edge_flip, color_state.edge_flip)
        self.assertEqual(identity.slice, color_state.slice)
        self.assertEqual(identity.legal, color_state.legal)


class TestSymmetricStates(unittest.TestCase):
    def test_rotation_of_solved(self) -> None:
        symmetry = next(sym for sym in rotations() if sym.angle != 0)
        colors = permute(
            solved_sticker_colors(), symmetry_sticker_destinations(symmetry)
        )
        state = compute_colors(colors)
        self.assertEqual(state.status, "对称状态")
        self.assertTrue(state.legal)
        self.assertEqual(state.symmetry_kind, "rotation")
        self.assertTrue(state.symmetry_name)
        info = find_center_symmetry(colors)
        self.assertIsNotNone(info)
        self.assertEqual(info.kind, "rotation")
        self.assertEqual(compute_colors(list(info.facelets)).status, "还原态")

    def test_mirror_of_solved_is_illegal(self) -> None:
        symmetry = mirrors()[0]
        colors = permute(
            solved_sticker_colors(), symmetry_sticker_destinations(symmetry)
        )
        state = compute_colors(colors)
        self.assertEqual(state.status, "对称状态")
        self.assertFalse(state.legal)
        self.assertEqual(state.symmetry_kind, "mirror")
        info = find_center_symmetry(colors)
        self.assertIsNotNone(info)
        self.assertEqual(info.kind, "mirror")

    def test_rotation_of_scramble_is_legal(self) -> None:
        colors = solved_sticker_colors()
        for move in parse_algorithm("R U F'"):
            colors = apply_move(colors, move)
        symmetry = next(sym for sym in rotations() if sym.angle != 0)
        rotated = permute(colors, symmetry_sticker_destinations(symmetry))
        state = compute_colors(rotated)
        self.assertEqual(state.status, "对称状态")
        self.assertTrue(state.legal)
        self.assertEqual(state.cp, compute_colors(colors).cp)
        self.assertEqual(state.ep, compute_colors(colors).ep)

    def test_mirror_of_scramble_is_illegal(self) -> None:
        colors = solved_sticker_colors()
        for move in parse_algorithm("R U F'"):
            colors = apply_move(colors, move)
        symmetry = mirrors()[0]
        mirrored = permute(colors, symmetry_sticker_destinations(symmetry))
        state = compute_colors(mirrored)
        self.assertEqual(state.status, "对称状态")
        self.assertFalse(state.legal)
        self.assertEqual(state.symmetry_kind, "mirror")


if __name__ == "__main__":
    unittest.main()
