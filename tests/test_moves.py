"""18 种基本旋转的断言。"""

from __future__ import annotations

import unittest

from core.enums import Color
from core.layout import BLOCK_SLOTS, solved_sticker_colors
from core.moves import (
    FACES,
    Move,
    apply_move,
    block_destinations,
    blocks_in_layer,
    inverse_algorithm,
    inverse_move,
    parse_algorithm,
    parse_move,
    permute,
    random_moves,
    rotate_vector,
    sanity_check,
    sequence_order,
    sticker_destinations,
    stickers_in_layer,
)
from core.layout import STICKER_SLOTS


class TestRotationRule(unittest.TestCase):
    def test_reference_corner_cycles(self) -> None:
        # 与 kociemba 的 cpU / cpR / cpF 一致
        self.assertEqual(rotate_vector((1, 1, 1), 2, +1), (-1, 1, 1))  # U: URF→UFL
        self.assertEqual(rotate_vector((1, 1, 1), 0, +1), (1, -1, 1))  # R: URF→UBR
        self.assertEqual(rotate_vector((1, 1, 1), 1, +1), (1, 1, -1))  # F: URF→DRB

    def test_four_quarter_turns_are_identity(self) -> None:
        for axis in range(3):
            for coord in ((1, 1, 1), (-1, 0, 1), (-1.5, 0.0, 1.5)):
                self.assertEqual(rotate_vector(coord, axis, 4), coord)


class TestNotation(unittest.TestCase):
    def test_parse(self) -> None:
        self.assertEqual(parse_move("U"), Move("U", 1))
        self.assertEqual(parse_move("r'"), Move("R", -1))
        self.assertEqual(parse_move("F2"), Move("F", 2))
        self.assertEqual([m.notation for m in parse_algorithm("R U R' U'")],
                         ["R", "U", "R'", "U'"])

    def test_bad_input(self) -> None:
        with self.assertRaises(ValueError):
            parse_move("X")
        with self.assertRaises(ValueError):
            parse_move("R3")


class TestPermutations(unittest.TestCase):
    def test_every_move_is_a_permutation_of_the_layer(self) -> None:
        for face in FACES:
            for turns in (1, -1, 2):
                move = Move(face, turns)
                dest = sticker_destinations(move)
                self.assertEqual(sorted(dest), list(range(54)), move.notation)

                layer = stickers_in_layer(move)
                self.assertEqual(len(layer), 21, move.notation)
                self.assertEqual(len(blocks_in_layer(move)), 9, move.notation)

                # 层外的贴纸不动，层内的贴纸不会跑出层外
                for index in range(54):
                    if index not in layer:
                        self.assertEqual(dest[index], index)

    def test_normals_follow_the_stickers(self) -> None:
        for face in FACES:
            for turns in (1, -1, 2):
                move = Move(face, turns)
                dest = sticker_destinations(move)
                for index in stickers_in_layer(move):
                    slot = STICKER_SLOTS[index]
                    new_normal = rotate_vector(slot.normal, move.axis, move.quarter_turns)
                    self.assertEqual(new_normal, STICKER_SLOTS[dest[index]].normal,
                                     move.notation)

    def test_block_identity_follows_the_turn(self) -> None:
        # 块的身份跟着旋转走：U 把 URF 槽位上的块搬到 UFL 槽位
        urf = next(i for i, s in enumerate(BLOCK_SLOTS) if s.code == "URF")
        ufl = next(i for i, s in enumerate(BLOCK_SLOTS) if s.code == "UFL")
        dest = block_destinations(Move("U", 1))
        self.assertEqual(sorted(dest), list(range(26)))
        self.assertEqual(dest[urf], ufl)
        # 不在层里的块原地不动
        dfr = next(i for i, s in enumerate(BLOCK_SLOTS) if s.code == "DFR")
        self.assertEqual(dest[dfr], dfr)

    def test_permute_moves_identities(self) -> None:
        dest = block_destinations(Move("U", 1))
        state = list(range(26))  # 初始：槽位 i 上放块 i
        moved = permute(state, dest)
        for slot in range(26):
            self.assertEqual(moved[dest[slot]], slot)

    def test_u_turn_cycles_face_rows(self) -> None:
        # U 把 F 面上排转到 L 面：找 F 面第一行的 3 张贴纸，检查它们都落到 L 面
        u = Move("U", 1)
        dest = sticker_destinations(u)
        f_row0 = [s.index for s in STICKER_SLOTS if s.face == "F" and s.row_col[0] == 0]
        self.assertEqual(len(f_row0), 3)
        for index in f_row0:
            self.assertEqual(STICKER_SLOTS[dest[index]].face, "L")


class TestSequenceTools(unittest.TestCase):
    def test_inverse(self) -> None:
        self.assertEqual(inverse_move(Move("R", 1)), Move("R", -1))
        self.assertEqual(inverse_move(Move("R", -1)), Move("R", 1))
        self.assertEqual(inverse_move(Move("R", 2)), Move("R", 2))
        self.assertEqual(
            [m.notation for m in inverse_algorithm(parse_algorithm("R U R'"))],
            ["R", "U'", "R'"],
        )

    def test_order(self) -> None:
        self.assertEqual(sequence_order([]), 1)
        self.assertEqual(sequence_order(parse_algorithm("U")), 4)
        self.assertEqual(sequence_order(parse_algorithm("R2")), 2)
        # 经典 sexy move：重复 6 次回到原状态
        self.assertEqual(sequence_order(parse_algorithm("R U R' U'")), 6)

    def test_order_times_sequence_returns_to_solved(self) -> None:
        colors = solved_sticker_colors()
        for text in ("R U", "F R U' B", "R U R' U'"):
            moves = parse_algorithm(text)
            order = sequence_order(moves)
            state = colors
            for _ in range(order):
                for move in moves:
                    state = apply_move(state, move)
            self.assertEqual(state, colors, text)


class TestState(unittest.TestCase):
    def test_solved_cube_is_a_fixed_point_after_four_turns(self) -> None:
        colors = solved_sticker_colors()
        for face in FACES:
            state = colors
            for _ in range(4):
                state = apply_move(state, Move(face, 1))
            self.assertEqual(state, colors, face)

    def test_move_then_inverse_restores(self) -> None:
        colors = solved_sticker_colors()
        for face in FACES:
            state = apply_move(apply_move(colors, Move(face, 1)), Move(face, -1))
            self.assertEqual(state, colors, face)

    def test_turn_two_equals_two_quarter_turns(self) -> None:
        colors = solved_sticker_colors()
        for face in FACES:
            twice = apply_move(apply_move(colors, Move(face, 1)), Move(face, 1))
            self.assertEqual(apply_move(colors, Move(face, 2)), twice, face)

    def test_scramble_changes_the_cube(self) -> None:
        colors = solved_sticker_colors()
        state = colors
        for move in random_moves(20):
            state = apply_move(state, move)
        self.assertNotEqual(state, colors)
        # 颜色数量守恒：每种颜色仍然 9 张
        for color in Color:
            self.assertEqual(state.count(color), 9)

    def test_sanity_check(self) -> None:
        sanity_check()


if __name__ == "__main__":
    unittest.main()
