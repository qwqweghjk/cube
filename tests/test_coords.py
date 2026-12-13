"""坐标换算与压缩坐标（16 个对称操作）的断言。"""

from __future__ import annotations

import random
import unittest

from core.coords import (
    COORDINATE_MAX,
    KINDS,
    array_to_coordinate,
    arrays_from_coordinate,
    arrays_from_identities,
    compressed_coordinate,
    coordinate_to_array,
    equivalent_coordinates,
    get_coordinate,
    identities_from_arrays,
    ud_symmetry_count,
)


def _samples(kind: str, count: int = 40):
    rng = random.Random(hash(kind) & 0xFFFF)
    max_value = COORDINATE_MAX[kind]
    yield 0
    yield max_value
    for _ in range(count):
        yield rng.randint(0, max_value)


class TestCoordinateRoundTrip(unittest.TestCase):
    def test_coordinate_to_array_and_back(self) -> None:
        for kind, _label in KINDS:
            for value in _samples(kind):
                arrays = arrays_from_coordinate(kind, value)
                self.assertEqual(get_coordinate(kind, *arrays), value, (kind, value))
                array_view = coordinate_to_array(kind, value)
                self.assertEqual(
                    array_to_coordinate(kind, array_view), value, (kind, value)
                )

    def test_full_ranges_for_small_coordinates(self) -> None:
        for kind in ("twist", "flip", "slice", "slice_sorted"):
            for value in range(COORDINATE_MAX[kind] + 1):
                arrays = arrays_from_coordinate(kind, value)
                self.assertEqual(get_coordinate(kind, *arrays), value)

    def test_array_input_validation(self) -> None:
        with self.assertRaises(ValueError):
            array_to_coordinate("corners", [0, 1, 2])
        with self.assertRaises(ValueError):
            array_to_coordinate("twist", [0] * 7 + [3])
        with self.assertRaises(ValueError):
            array_to_coordinate("corners", [0, 0, 2, 3, 4, 5, 6, 7])


class TestIdentities(unittest.TestCase):
    def test_arrays_to_identities_and_back(self) -> None:
        for kind, _label in KINDS:
            for value in _samples(kind, 10):
                arrays = arrays_from_coordinate(kind, value)
                blocks, stickers = identities_from_arrays(*arrays)
                again = arrays_from_identities(blocks, stickers)
                self.assertEqual(tuple(again), tuple(arrays), (kind, value))

    def test_identity_state_is_solved(self) -> None:
        blocks, stickers = identities_from_arrays(
            list(range(8)), [0] * 8, list(range(12)), [0] * 12
        )
        self.assertEqual(blocks, list(range(26)))
        self.assertEqual(stickers, list(range(54)))


class TestCompression(unittest.TestCase):
    def test_sixteen_symmetries(self) -> None:
        self.assertEqual(ud_symmetry_count(), 16)

    def test_equivalents_are_sorted_and_contain_original(self) -> None:
        for kind, _label in KINDS:
            for value in _samples(kind, 15):
                equivalents = equivalent_coordinates(kind, value)
                self.assertTrue(equivalents)
                self.assertEqual(equivalents, sorted(equivalents), (kind, value))
                self.assertIn(value, equivalents, (kind, value))
                self.assertLessEqual(len(equivalents), 16, (kind, value))
                for other in equivalents:
                    self.assertTrue(0 <= other <= COORDINATE_MAX[kind])

    def test_compressed_value_is_stable(self) -> None:
        for kind, _label in KINDS:
            for value in _samples(kind, 10):
                compressed = compressed_coordinate(kind, value)
                self.assertEqual(compressed, equivalent_coordinates(kind, value)[0])
                # 压缩值自身的等价类最小值仍然是它
                self.assertEqual(
                    compressed_coordinate(kind, compressed), compressed, (kind, value)
                )

    def test_solved_coordinate_orbits(self) -> None:
        # 还原态 twist / slice 在 16 个对称操作下只有它自己；
        # flip 与 slice_sorted 的等价类会更大（对称操作会换朝向 / 换排列）
        self.assertEqual(equivalent_coordinates("twist", 0), [0])
        self.assertEqual(equivalent_coordinates("slice", 0), [0])
        self.assertEqual(equivalent_coordinates("flip", 0), [0, 7])
        self.assertGreater(len(equivalent_coordinates("slice_sorted", 0)), 1)
        self.assertEqual(len(equivalent_coordinates("corners", 0)), 16)


if __name__ == "__main__":
    unittest.main()
