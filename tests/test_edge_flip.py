"""棱块 180° 原地翻转：轴、贴纸交换与状态提交。"""

from __future__ import annotations

import math
import unittest

from core.corner_twist import CLEAR_DISTANCE
from core.edge_flip import (
    EDGE_BASE,
    FLIP_ANGLE,
    apply_flip,
    edge_axis,
    sticker_cycle,
)
from core.enums import BlockKind
from core.layout import (
    BLOCK_SIZE,
    BLOCK_SLOTS,
    BLOCK_SLOT_SIZE,
    EDGE_SLOTS,
    STICKER_SLOTS,
    stickers_of_block,
)
from core.state import compute


class TestEdgeFlip(unittest.TestCase):
    def test_edge_axes_are_unit_outward(self) -> None:
        for slot, entry in enumerate(EDGE_SLOTS):
            axis = edge_axis(slot)
            length = math.sqrt(sum(value * value for value in axis))
            self.assertAlmostEqual(length, 1.0)
            for got, expected in zip(axis, entry.coord):
                self.assertAlmostEqual(got, expected / math.sqrt(2.0))
        self.assertEqual(EDGE_BASE, 6)
        self.assertAlmostEqual(FLIP_ANGLE, math.pi)

    def test_sticker_cycle_swaps_two_stickers(self) -> None:
        for slot in range(len(EDGE_SLOTS)):
            slots = set(stickers_of_block(BlockKind.EDGE, slot))
            mapping = sticker_cycle(slot)
            self.assertEqual(set(mapping), slots)
            self.assertEqual(set(mapping.values()), slots)
            self.assertTrue(
                all(source != target for source, target in mapping.items())
            )

    def test_ur_flip_swaps_u_and_r(self) -> None:
        mapping = sticker_cycle(0)
        faces = {
            STICKER_SLOTS[source].face: STICKER_SLOTS[target].face
            for source, target in mapping.items()
        }
        self.assertEqual(faces, {"U": "R", "R": "U"})

    def test_two_flips_restore_state(self) -> None:
        colors = list(range(54))
        ids = list(range(54))
        for slot in range(len(EDGE_SLOTS)):
            c, i = apply_flip(colors, ids, slot)
            c, i = apply_flip(c, i, slot)
            self.assertEqual(c, colors)
            self.assertEqual(i, ids)

    def test_apply_flip_only_touches_the_edge(self) -> None:
        colors = list(range(54))
        ids = list(range(54))
        slot = 0
        new_colors, new_ids = apply_flip(colors, ids, slot)
        touched = set(stickers_of_block(BlockKind.EDGE, slot))
        for index in range(54):
            if index in touched:
                continue
            self.assertEqual(new_colors[index], colors[index])
            self.assertEqual(new_ids[index], ids[index])

    def test_one_flip_makes_solved_state_illegal(self) -> None:
        blocks = list(range(len(BLOCK_SLOTS)))
        colors = list(range(54))
        ids = list(range(54))
        self.assertTrue(compute(blocks, ids).legal)
        colors, ids = apply_flip(colors, ids, 0)
        self.assertFalse(compute(blocks, ids).legal)
        colors, ids = apply_flip(colors, ids, 0)
        self.assertTrue(compute(blocks, ids).legal)

    def test_clear_distance_clears_slot(self) -> None:
        minimum = (
            (BLOCK_SIZE + BLOCK_SLOT_SIZE) / 2.0 * math.sqrt(3.0)
        )
        self.assertGreater(CLEAR_DISTANCE, minimum)

    def test_invalid_slot(self) -> None:
        with self.assertRaises(ValueError):
            sticker_cycle(-1)
        with self.assertRaises(ValueError):
            sticker_cycle(12)


if __name__ == "__main__":
    unittest.main()
