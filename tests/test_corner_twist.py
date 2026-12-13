"""角块 120° 原地旋转：轴、贴纸三循环与状态提交。"""

from __future__ import annotations

import math
import unittest

from core.corner_twist import (
    CLEAR_DISTANCE,
    CORNER_BASE,
    apply_twist,
    corner_axis,
    sticker_cycle,
)
from core.enums import BlockKind
from core.layout import (
    BLOCK_SIZE,
    BLOCK_SLOTS,
    BLOCK_SLOT_SIZE,
    CORNER_SLOTS,
    STICKER_SLOTS,
    stickers_of_block,
)
from core.state import compute


class TestCornerTwist(unittest.TestCase):
    def test_corner_axes_are_unit_outward(self) -> None:
        for slot, entry in enumerate(CORNER_SLOTS):
            axis = corner_axis(slot)
            length = math.sqrt(sum(value * value for value in axis))
            self.assertAlmostEqual(length, 1.0)
            for got, expected in zip(axis, entry.coord):
                self.assertAlmostEqual(got, expected / math.sqrt(3.0))
        self.assertEqual(CORNER_BASE, 18)

    def test_sticker_cycle_is_three_cycle(self) -> None:
        for slot in range(len(CORNER_SLOTS)):
            slots = set(stickers_of_block(BlockKind.CORNER, slot))
            mapping = sticker_cycle(slot, 1)
            self.assertEqual(set(mapping), slots)
            self.assertEqual(set(mapping.values()), slots)
            self.assertEqual(len(set(mapping.values())), 3)
            # 不是恒等映射
            self.assertTrue(any(src != dst for src, dst in mapping.items()))

    def test_three_turns_restore_state(self) -> None:
        colors = list(range(54))
        ids = list(range(54))
        for slot in range(len(CORNER_SLOTS)):
            c, i = colors, ids
            for _ in range(3):
                c, i = apply_twist(c, i, slot, 1)
            self.assertEqual(c, colors)
            self.assertEqual(i, ids)

    def test_clockwise_and_counterclockwise_are_inverse(self) -> None:
        colors = list(range(54))
        ids = list(range(54))
        for slot in range(len(CORNER_SLOTS)):
            c, i = apply_twist(colors, ids, slot, 1)
            c, i = apply_twist(c, i, slot, -1)
            self.assertEqual(c, colors)
            self.assertEqual(i, ids)

    def test_apply_twist_only_touches_the_corner(self) -> None:
        colors = list(range(54))
        ids = list(range(54))
        slot = 0
        new_colors, new_ids = apply_twist(colors, ids, slot, 1)
        touched = set(stickers_of_block(BlockKind.CORNER, slot))
        for index in range(54):
            if index in touched:
                continue
            self.assertEqual(new_colors[index], colors[index])
            self.assertEqual(new_ids[index], ids[index])

    def test_urf_clockwise_cycles_u_r_f(self) -> None:
        mapping = sticker_cycle(0, 1)
        faces = {
            STICKER_SLOTS[source].face: STICKER_SLOTS[target].face
            for source, target in mapping.items()
        }
        self.assertEqual(faces, {"U": "R", "R": "F", "F": "U"})

    def test_reverse_cycles_the_other_way(self) -> None:
        mapping = sticker_cycle(0, -1)
        faces = {
            STICKER_SLOTS[source].face: STICKER_SLOTS[target].face
            for source, target in mapping.items()
        }
        self.assertEqual(faces, {"U": "F", "R": "U", "F": "R"})

    def test_clear_distance_clears_slot(self) -> None:
        minimum = (
            (BLOCK_SIZE + BLOCK_SLOT_SIZE) / 2.0 * math.sqrt(3.0)
        )
        self.assertGreater(CLEAR_DISTANCE, minimum)

    def test_legality_after_twisting_back(self) -> None:
        blocks = list(range(len(BLOCK_SLOTS)))
        colors = list(range(54))
        ids = list(range(54))
        self.assertTrue(compute(blocks, ids).legal)
        colors, ids = apply_twist(colors, ids, 0, 1)
        self.assertFalse(compute(blocks, ids).legal)
        colors, ids = apply_twist(colors, ids, 0, -1)
        self.assertTrue(compute(blocks, ids).legal)
        # 同方向扭两次仍然不合法
        colors, ids = apply_twist(list(range(54)), list(range(54)), 0, 1)
        colors, ids = apply_twist(colors, ids, 0, 1)
        self.assertFalse(compute(blocks, ids).legal)

    def test_invalid_slot(self) -> None:
        with self.assertRaises(ValueError):
            sticker_cycle(-1, 1)
        with self.assertRaises(ValueError):
            sticker_cycle(8, 1)


if __name__ == "__main__":
    unittest.main()
