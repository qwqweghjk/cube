"""通用置换群与 Schreier–Sims 的断言。"""

from __future__ import annotations

import unittest

from puzzle.catalog.two_by_two import TWO_BY_TWO_SPEC, TWO_BY_TWO_URF_SPEC
from puzzle.group import PermutationGroup
from puzzle.permutation import cycle, identity
from pyraminx.core import puzzle_spec


def transposition(n: int, i: int, j: int):
    values = list(range(n))
    values[i], values[j] = values[j], values[i]
    return tuple(values)


class TestPermutationGroup(unittest.TestCase):
    def test_small_groups(self) -> None:
        s3 = PermutationGroup(
            [transposition(3, 0, 1), transposition(3, 1, 2)]
        )
        self.assertEqual(s3.order(), 6)
        self.assertTrue(s3.is_transitive())

        s4 = PermutationGroup(
            [
                transposition(4, 0, 1),
                transposition(4, 1, 2),
                transposition(4, 2, 3),
            ]
        )
        self.assertEqual(s4.order(), 24)

        a4 = PermutationGroup([cycle(4, [0, 1, 2]), cycle(4, [0, 1, 3])])
        self.assertEqual(a4.order(), 12)

    def test_contains(self) -> None:
        s3 = PermutationGroup(
            [transposition(3, 0, 1), transposition(3, 1, 2)]
        )
        self.assertTrue(s3.contains(identity(3)))
        self.assertTrue(s3.contains(transposition(3, 0, 1)))
        self.assertFalse(s3.contains((0, 1, 3)))  # 不是 3 个点的排列

    def test_two_by_two_orders(self) -> None:
        self.assertEqual(TWO_BY_TWO_URF_SPEC.group().order(), 3_674_160)
        self.assertEqual(TWO_BY_TWO_SPEC.group().order(), 88_179_840)

    def test_two_by_two_membership(self) -> None:
        group = TWO_BY_TWO_URF_SPEC.group()
        self.assertTrue(group.contains(identity(24)))
        self.assertTrue(
            group.contains(TWO_BY_TWO_URF_SPEC.moves[0].permutation)
        )
        # 同一角块上只交换两张贴纸，会破坏角块朝向和，不是合法状态
        illegal = list(identity(24))
        illegal[0], illegal[1] = illegal[1], illegal[0]
        self.assertFalse(group.contains(tuple(illegal)))

    def test_pyraminx_group_order(self) -> None:
        self.assertEqual(puzzle_spec().group().order(), 75_582_720)

    def test_orbits(self) -> None:
        # 前 3 个点一个轨道，后 2 个点各自固定
        group = PermutationGroup(
            [transposition(5, 0, 1), transposition(5, 1, 2)]
        )
        orbits = group.orbits()
        self.assertIn({0, 1, 2}, orbits)
        self.assertIn({3}, orbits)
        self.assertIn({4}, orbits)


if __name__ == "__main__":
    unittest.main()
