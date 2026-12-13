"""默认公式库的断言。"""

from __future__ import annotations

import unittest

from core.formulas import DEFAULT_FORMULA_GROUP, DEFAULT_FORMULAS
from core.moves import parse_algorithm


class TestDefaultFormulas(unittest.TestCase):
    def test_all_formulas_parse(self) -> None:
        self.assertTrue(DEFAULT_FORMULAS)
        for name, sequence in DEFAULT_FORMULAS:
            moves = parse_algorithm(sequence)
            self.assertTrue(moves, name)
            self.assertEqual(
                " ".join(move.notation for move in moves),
                sequence,
                name,
            )

    def test_group_name(self) -> None:
        self.assertEqual(DEFAULT_FORMULA_GROUP, "默认公式库")


if __name__ == "__main__":
    unittest.main()
