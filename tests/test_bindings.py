"""自定义按键绑定的断言：默认值、归一化、序列解析与冲突校验。"""

from __future__ import annotations

import unittest

from core.bindings import (
    action_for_key,
    action_spec,
    binding_text,
    default_bindings,
    get_bindings,
    is_modifier_only,
    normalize_bindings,
    sequence_moves,
    set_bindings,
    validate_bindings,
)


class TestBindings(unittest.TestCase):
    def tearDown(self) -> None:
        set_bindings(default_bindings())

    def test_defaults(self) -> None:
        set_bindings(default_bindings())
        self.assertEqual(action_for_key("U"), "turn_U")
        self.assertEqual(action_for_key("Shift+U"), "turn_U_prime")
        self.assertEqual(action_for_key("Space"), "scramble")
        self.assertEqual(action_for_key("Shift+Space"), "scramble_instant")
        self.assertEqual(action_for_key("Esc"), "reset")
        self.assertEqual(action_for_key("Home"), "reset_view")
        self.assertEqual(action_for_key("1"), "axes")
        self.assertEqual(action_for_key("5"), "toggle_centers")
        self.assertEqual(action_for_key("6"), "toggle_edges")
        self.assertEqual(action_for_key("7"), "toggle_corners")
        self.assertEqual(action_for_key("Ctrl+Z"), "undo")
        self.assertEqual(action_for_key("Ctrl+Y"), "redo")
        self.assertIsNone(action_for_key("Q"))
        self.assertEqual(action_spec("turn_U").face, "U")

    def test_defaults_are_independent(self) -> None:
        first = default_bindings()
        first["keyboard"]["turn_U"] = "Q"
        second = default_bindings()
        self.assertEqual(second["keyboard"]["turn_U"], "U")

    def test_custom_sequence(self) -> None:
        raw = default_bindings()
        raw["sequences"] = [
            {
                "name": "Sune",
                "moves": "R U R' U R U2 R'",
                "key": "F2",
            }
        ]
        set_bindings(raw)
        self.assertEqual(action_for_key("F2"), "seq:0")
        moves = sequence_moves(0)
        self.assertEqual(len(moves), 7)
        self.assertEqual(moves[0].notation, "R")
        self.assertEqual(binding_text("turn_U"), "U")

    def test_normalize_drops_bad_sequence(self) -> None:
        raw = {
            "keyboard": {"turn_U": "Q"},
            "mouse": {"reset": "Wheel"},
            "sequences": [
                {"name": "坏序列", "moves": "X Y", "key": "F3"},
                {"name": "好序列", "moves": "R U", "key": "F4"},
            ],
        }
        normalized = normalize_bindings(raw)
        self.assertEqual(normalized["keyboard"]["turn_U"], "Q")
        self.assertNotIn("mouse", normalized)
        self.assertEqual(len(normalized["sequences"]), 1)
        self.assertEqual(normalized["sequences"][0]["name"], "好序列")
        self.assertNotIn("mouse", normalized["sequences"][0])
        # 未提供的内置项保留默认
        self.assertEqual(normalized["keyboard"]["turn_R"], "R")

    def test_modifier_only_rules(self) -> None:
        self.assertTrue(is_modifier_only("Shift"))
        self.assertTrue(is_modifier_only("Shift+Shift"))
        self.assertTrue(is_modifier_only("Ctrl+Alt"))
        self.assertFalse(is_modifier_only("Shift+U"))
        self.assertFalse(is_modifier_only("U"))

    def test_modifier_only_bindings_fall_back(self) -> None:
        raw = default_bindings()
        raw["keyboard"]["turn_U_prime"] = "Shift+Shift"
        raw["keyboard"]["turn_R"] = "Shift"
        raw["sequences"] = [
            {"name": "测试", "moves": "R U", "key": "Ctrl+Ctrl"}
        ]
        normalized = normalize_bindings(raw)
        self.assertEqual(normalized["keyboard"]["turn_U_prime"], "Shift+U")
        self.assertEqual(normalized["keyboard"]["turn_R"], "R")
        self.assertEqual(normalized["sequences"][0]["key"], "")
        errors = validate_bindings(raw)
        self.assertTrue(
            any("修饰键" in error for error in errors), errors
        )

    def test_validate_duplicate_key(self) -> None:
        raw = default_bindings()
        raw["keyboard"]["turn_R"] = "U"
        errors = validate_bindings(raw)
        self.assertTrue(any("重复绑定" in error for error in errors))

    def test_validate_bad_sequence(self) -> None:
        raw = default_bindings()
        raw["sequences"] = [
            {"name": "坏", "moves": "X", "key": ""},
            {"name": "空", "moves": "", "key": ""},
        ]
        errors = validate_bindings(raw)
        self.assertTrue(any("无法解析" in error for error in errors))
        self.assertTrue(any("为空" in error for error in errors))

    def test_get_bindings_is_copy(self) -> None:
        set_bindings(default_bindings())
        snapshot = get_bindings()
        snapshot["keyboard"]["turn_U"] = "Q"
        self.assertEqual(get_bindings()["keyboard"]["turn_U"], "U")


if __name__ == "__main__":
    unittest.main()
