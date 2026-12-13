"""设置读写、路径解析与色盲配色切换的断言。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.bindings import default_bindings
from core.enums import (
    COLOR_HEX,
    COLORBLIND_COLOR_HEX,
    STANDARD_COLOR_HEX,
    Color,
    colorblind_friendly,
    set_colorblind_friendly,
)
from ui.app_settings import (
    APP_ROOT,
    DEFAULT_SETTINGS,
    load_settings,
    resolve_dir,
    save_settings,
)


class TestPalette(unittest.TestCase):
    def tearDown(self) -> None:
        set_colorblind_friendly(False)

    def test_switch_palette(self) -> None:
        set_colorblind_friendly(False)
        self.assertFalse(colorblind_friendly())
        self.assertEqual(COLOR_HEX[Color.R], STANDARD_COLOR_HEX[Color.R])

        set_colorblind_friendly(True)
        self.assertTrue(colorblind_friendly())
        for color in Color:
            self.assertEqual(COLOR_HEX[color], COLORBLIND_COLOR_HEX[color])

        set_colorblind_friendly(False)
        for color in Color:
            self.assertEqual(COLOR_HEX[color], STANDARD_COLOR_HEX[color])

    def test_palette_keeps_red_green_distinct(self) -> None:
        set_colorblind_friendly(True)
        self.assertNotEqual(
            COLORBLIND_COLOR_HEX[Color.R], COLORBLIND_COLOR_HEX[Color.F]
        )


class TestSettingsFile(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "settings.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_missing_file_uses_defaults(self) -> None:
        self.assertEqual(load_settings(self.path), DEFAULT_SETTINGS)

    def test_round_trip(self) -> None:
        data = {
            "colorblind_friendly": True,
            "sound_enabled": False,
            "script_print_output": False,
            "recording_audio": False,
            "screenshot_dir": "D:/shots",
            "recording_dir": "D:/recs",
            "script_dir": "D:/scripts",
            "theme": "forest",
            "material": "matte",
            "bindings": default_bindings(),
        }
        save_settings(data, self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(load_settings(self.path), data)

    def test_bindings_round_trip(self) -> None:
        data = dict(DEFAULT_SETTINGS)
        bindings = default_bindings()
        bindings["keyboard"]["turn_U"] = "Q"
        bindings["sequences"] = [
            {
                "name": "测试序列",
                "moves": "R U",
                "key": "F2",
            }
        ]
        data["bindings"] = bindings
        save_settings(data, self.path)
        loaded = load_settings(self.path)
        self.assertEqual(loaded["bindings"]["keyboard"]["turn_U"], "Q")
        self.assertEqual(
            loaded["bindings"]["sequences"][0]["moves"], "R U"
        )
        self.assertEqual(
            loaded["bindings"]["sequences"][0]["key"], "F2"
        )

    def test_bad_values_fall_back(self) -> None:
        self.path.write_text(
            '{"colorblind_friendly": "yes", "sound_enabled": 1,'
            ' "script_print_output": "no", "recording_audio": "yes",'
            ' "screenshot_dir": "", "recording_dir": 123, "script_dir": 456}',
            encoding="utf-8",
        )
        loaded = load_settings(self.path)
        self.assertEqual(
            loaded["colorblind_friendly"],
            DEFAULT_SETTINGS["colorblind_friendly"],
        )
        self.assertEqual(
            loaded["sound_enabled"], DEFAULT_SETTINGS["sound_enabled"]
        )
        self.assertEqual(
            loaded["script_print_output"],
            DEFAULT_SETTINGS["script_print_output"],
        )
        self.assertEqual(
            loaded["recording_audio"],
            DEFAULT_SETTINGS["recording_audio"],
        )
        self.assertEqual(
            loaded["screenshot_dir"], DEFAULT_SETTINGS["screenshot_dir"]
        )
        self.assertEqual(
            loaded["recording_dir"], DEFAULT_SETTINGS["recording_dir"]
        )
        self.assertEqual(
            loaded["script_dir"], DEFAULT_SETTINGS["script_dir"]
        )

    def test_broken_json_uses_defaults(self) -> None:
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(load_settings(self.path), DEFAULT_SETTINGS)

    def test_resolve_dir(self) -> None:
        self.assertEqual(
            resolve_dir("", "screenshot_dir"),
            Path(DEFAULT_SETTINGS["screenshot_dir"]),
        )
        self.assertEqual(
            resolve_dir("D:/shots", "screenshot_dir"), Path("D:/shots")
        )
        self.assertEqual(
            resolve_dir("shots", "screenshot_dir"), APP_ROOT / "shots"
        )


if __name__ == "__main__":
    unittest.main()
