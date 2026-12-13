"""通用置换工具的断言。"""

from __future__ import annotations

import math
import unittest

from puzzle.permutation import (
    compose,
    cycles,
    identity,
    inverse,
    order,
    parity,
    permute,
    power,
    rank,
    unrank,
)


class TestPermutation(unittest.TestCase):
    def test_identity_compose_inverse(self) -> None:
        p = (1, 2, 0, 3)
        q = (0, 1, 3, 2)
        self.assertEqual(compose(identity(4), p), p)
        self.assertEqual(compose(p, identity(4)), p)
        self.assertEqual(compose(p, inverse(p)), identity(4))
        self.assertEqual(compose(inverse(p), p), identity(4))
        self.assertEqual(compose(p, q), tuple(q[p[i]] for i in range(4)))

    def test_cycles_order_parity(self) -> None:
        p = (1, 2, 0, 4, 3)
        self.assertEqual(cycles(p), [(0, 1, 2), (3, 4)])
        self.assertEqual(order(p), 6)
        self.assertEqual(parity(p), 1)  # 3-cycle 偶 + 2-cycle 奇 = 奇

    def test_power(self) -> None:
        p = (1, 2, 0)
        self.assertEqual(power(p, 0), identity(3))
        self.assertEqual(power(p, 3), identity(3))
        self.assertEqual(power(p, -1), inverse(p))

    def test_permute_semantics(self) -> None:
        # result[perm[i]] = values[i]
        self.assertEqual(permute(["a", "b", "c"], (1, 2, 0)), ["c", "a", "b"])

    def test_rank_unrank(self) -> None:
        for n in (3, 4):
            for code in range(math.factorial(n)):
                self.assertEqual(rank(unrank(code, n)), code)
        seen = {unrank(code, 4) for code in range(24)}
        self.assertEqual(len(seen), 24)


if __name__ == "__main__":
    unittest.main()
