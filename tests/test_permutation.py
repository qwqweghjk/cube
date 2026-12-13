"""棱块 / 角块置换计算的断言。"""

from __future__ import annotations

import math
import unittest

from core.enums import BlockKind
from core.history import CubeSnapshot
from core.layout import (
    BLOCK_SIZE,
    BLOCK_SLOTS,
    CORNER_SLOTS,
    EDGE_SLOTS,
    FACE_PLANE,
    STICKER_SLOTS,
)
from core.moves import (
    Move,
    block_destinations,
    permute,
    sticker_destinations,
)
from core.permutation import (
    build_permutation,
    build_permutation_from_snapshots,
    build_preview_curves,
    piece_code,
    preview_outward,
    slot_code,
    slots_of,
)


def rotate_point(point, axis: int, angle: float):
    p, q = (axis + 1) % 3, (axis + 2) % 3
    values = [float(value) for value in point]
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    u, v = values[p], values[q]
    values[p] = u * cos_a - v * sin_a
    values[q] = u * sin_a + v * cos_a
    return tuple(values)


def solved_state():
    return (
        list(range(len(BLOCK_SLOTS))),
        list(range(len(STICKER_SLOTS))),
    )


def apply_move(move, blocks, stickers):
    return (
        permute(blocks, block_destinations(move)),
        permute(stickers, sticker_destinations(move)),
    )


def permutation_after(move, kind=BlockKind.EDGE, before=None):
    if before is None:
        before = solved_state()
    after = apply_move(move, *before)
    return build_permutation(kind, move, *before, *after)


class TestPermutation(unittest.TestCase):
    def test_codes(self) -> None:
        self.assertEqual(slot_code(BlockKind.EDGE, 0), "UR")
        self.assertEqual(slot_code(BlockKind.CORNER, 0), "URF")
        self.assertEqual(piece_code(BlockKind.EDGE, 8), "FR")
        self.assertEqual(piece_code(BlockKind.CORNER, 7), "DRB")

    def test_u_edge_cycle(self) -> None:
        info = permutation_after(Move("U"))
        self.assertEqual(info.affected_slots, (0, 1, 2, 3))
        self.assertEqual(info.cycles, ((0, 1, 2, 3),))
        self.assertEqual(
            [entry.dst for entry in info.entries], [1, 2, 3, 0]
        )
        self.assertEqual(
            [info.piece_code_of(entry) for entry in info.entries],
            ["UR", "UF", "UL", "UB"],
        )
        self.assertEqual([entry.delta for entry in info.entries], [0, 0, 0, 0])

    def test_r_edge_permutation(self) -> None:
        info = permutation_after(Move("R"))
        self.assertEqual(info.affected_slots, (0, 4, 8, 11))
        self.assertEqual(info.cycles, ((0, 11, 4, 8),))
        self.assertEqual(
            [entry.dst for entry in info.entries], [11, 8, 0, 4]
        )
        self.assertEqual(
            [info.piece_code_of(entry) for entry in info.entries],
            ["UR", "DR", "FR", "BR"],
        )

    def test_f_edge_flip(self) -> None:
        info = permutation_after(Move("F"))
        self.assertEqual(info.affected_slots, (1, 5, 8, 9))
        self.assertEqual([entry.before for entry in info.entries], [0, 0, 0, 0])
        self.assertEqual([entry.after for entry in info.entries], [1, 1, 1, 1])
        self.assertEqual([entry.delta for entry in info.entries], [1, 1, 1, 1])

    def test_corner_twist_on_r(self) -> None:
        info = permutation_after(Move("R"), BlockKind.CORNER)
        self.assertEqual(info.affected_slots, (0, 3, 4, 7))
        self.assertEqual(
            [entry.before for entry in info.entries], [0, 0, 0, 0]
        )
        self.assertEqual(
            [entry.after for entry in info.entries], [1, 2, 2, 1]
        )
        self.assertEqual([entry.delta for entry in info.entries], [1, 2, 2, 1])

    def test_u2_has_two_swaps(self) -> None:
        info = permutation_after(Move("U", 2))
        self.assertEqual(info.cycles, ((0, 2), (1, 3)))
        entries = {entry.src: entry for entry in info.entries}
        self.assertEqual(entries[0].dst, 2)
        self.assertEqual(entries[2].dst, 0)
        self.assertEqual(entries[1].dst, 3)
        self.assertEqual(entries[3].dst, 1)

    def test_r2_adjacent_swaps(self) -> None:
        info = permutation_after(Move("R", 2))
        self.assertEqual(info.cycles, ((0, 4), (8, 11)))
        corner = permutation_after(Move("R", 2), BlockKind.CORNER)
        self.assertEqual(corner.cycles, ((0, 7), (3, 4)))

    def test_delta_matches_orientation_difference(self) -> None:
        for kind, mod in ((BlockKind.EDGE, 2), (BlockKind.CORNER, 3)):
            for move in (Move("U"), Move("R", -1), Move("F", 2)):
                info = permutation_after(move, kind)
                for entry in info.entries:
                    self.assertEqual(entry.delta, (entry.after - entry.before) % mod)

    def test_scrambled_state_keeps_piece_identity(self) -> None:
        before = apply_move(Move("U"), *solved_state())
        info = permutation_after(Move("R"), before=before)
        blocks_before, _ = before
        after = apply_move(Move("R"), *before)
        blocks_after, _ = after
        edge_base = next(
            index
            for index, slot in enumerate(BLOCK_SLOTS)
            if slot.kind is BlockKind.EDGE
        )
        for entry in info.entries:
            self.assertEqual(
                blocks_before[edge_base + entry.src] - edge_base, entry.piece
            )
            self.assertEqual(
                blocks_after[edge_base + entry.dst] - edge_base, entry.piece
            )

    def test_from_snapshots(self) -> None:
        before = CubeSnapshot(
            colors=tuple(range(len(STICKER_SLOTS))),
            block_at_slot=tuple(range(len(BLOCK_SLOTS))),
            sticker_ids=tuple(range(len(STICKER_SLOTS))),
        )
        blocks, stickers = apply_move(Move("F"), *solved_state())
        after = CubeSnapshot(
            colors=tuple(range(len(STICKER_SLOTS))),
            block_at_slot=tuple(blocks),
            sticker_ids=tuple(stickers),
        )
        info = build_permutation_from_snapshots(
            BlockKind.EDGE, Move("F"), before, after
        )
        self.assertEqual(len(info.entries), 4)
        self.assertEqual(info.notation, "F")

    def test_cubie_ids_use_global_indices(self) -> None:
        blocks = list(range(len(BLOCK_SLOTS)))
        edge_info = permutation_after(Move("U"), BlockKind.EDGE)
        self.assertEqual(edge_info.cubie_ids(blocks), {6, 7, 8, 9})
        corner_info = permutation_after(Move("U"), BlockKind.CORNER)
        self.assertEqual(
            corner_info.cubie_ids(blocks), {18, 19, 20, 21}
        )

    def test_preview_curves_90_degrees(self) -> None:
        move = Move("U")
        info = permutation_after(move)
        curves = build_preview_curves(
            BlockKind.EDGE, move, info, outward=0.0, samples=8
        )
        self.assertEqual(len(curves), 4)
        self.assertEqual(
            [curve.piece for curve in curves],
            [entry.piece for entry in info.entries],
        )
        entry = info.entries[0]
        start = tuple(float(v) for v in EDGE_SLOTS[entry.src].coord)
        end = tuple(float(v) for v in EDGE_SLOTS[entry.dst].coord)
        middle = rotate_point(start, move.axis, math.pi / 4.0)
        self.assertEqual(curves[0].start, start)
        self.assertEqual(curves[0].end, end)
        for got, expected in zip(curves[0].middle, middle):
            self.assertAlmostEqual(got, expected)
        # 曲线在中途绕到块的外侧，不经过块中心。
        self.assertGreater(
            math.dist((0, 0, 0), curves[0].curve_middle),
            math.dist((0, 0, 0), middle) + BLOCK_SIZE / 2.0,
        )
        # samples=8 时 t=0.5 正好是第 4 个采样点
        for got, expected in zip(
            curves[0].points[4], curves[0].curve_middle
        ):
            self.assertAlmostEqual(got, expected)

    def test_preview_curves_180_degrees(self) -> None:
        move = Move("U", 2)
        info = permutation_after(move, BlockKind.CORNER)
        curves = build_preview_curves(
            BlockKind.CORNER, move, info, outward=0.0, samples=4
        )
        entry = info.entries[0]
        start = tuple(float(v) for v in CORNER_SLOTS[entry.src].coord)
        middle = rotate_point(start, move.axis, math.pi / 2.0)
        for got, expected in zip(curves[0].middle, middle):
            self.assertAlmostEqual(got, expected)
        self.assertGreater(
            math.dist((0, 0, 0), curves[0].curve_middle),
            math.dist((0, 0, 0), middle) + BLOCK_SIZE / 2.0,
        )

    def test_preview_curves_include_outward_offset(self) -> None:
        move = Move("R")
        info = permutation_after(move)
        outward = 0.26
        curves = build_preview_curves(
            BlockKind.EDGE, move, info, outward=outward, samples=4
        )
        entry = info.entries[0]
        start = tuple(float(v) for v in EDGE_SLOTS[entry.src].coord)
        length = math.sqrt(sum(value * value for value in start))
        shifted = tuple(value + value / length * outward for value in start)
        middle = rotate_point(shifted, move.axis, math.pi / 4.0)
        for got, expected in zip(curves[0].middle, middle):
            self.assertAlmostEqual(got, expected)
        self.assertGreater(
            math.dist((0, 0, 0), curves[0].curve_middle),
            math.dist((0, 0, 0), middle) + BLOCK_SIZE / 2.0,
        )

    def test_preview_curve_endpoints(self) -> None:
        move = Move("F")
        info = permutation_after(move, BlockKind.CORNER)
        curves = build_preview_curves(
            BlockKind.CORNER, move, info, samples=6
        )
        for curve, entry in zip(curves, info.entries):
            self.assertEqual(
                curve.start,
                tuple(float(v) for v in CORNER_SLOTS[entry.src].coord),
            )
            self.assertEqual(
                curve.end,
                tuple(float(v) for v in CORNER_SLOTS[entry.dst].coord),
            )
            self.assertEqual(len(curve.points), 7)

    def test_preview_outward_clears_face_slots(self) -> None:
        for kind in (BlockKind.EDGE, BlockKind.CORNER):
            distance = preview_outward(kind)
            for slot in slots_of(kind):
                coord = tuple(float(v) for v in slot.coord)
                length = math.sqrt(sum(value * value for value in coord))
                center = tuple(
                    value + value / length * distance for value in coord
                )
                for value in center:
                    if abs(value) < 1e-9:
                        continue
                    self.assertGreaterEqual(
                        abs(value) - BLOCK_SIZE / 2.0,
                        FACE_PLANE,
                        (kind, slot.code),
                    )

    def test_invalid_kind(self) -> None:
        with self.assertRaises(ValueError):
            build_permutation(
                BlockKind.CENTER,
                Move("U"),
                *solved_state(),
                *solved_state(),
            )

    def test_mismatched_state_is_rejected(self) -> None:
        blocks, stickers = solved_state()
        with self.assertRaises(ValueError):
            build_permutation(
                BlockKind.EDGE, Move("U"), blocks, stickers, blocks, stickers
            )


if __name__ == "__main__":
    unittest.main()
