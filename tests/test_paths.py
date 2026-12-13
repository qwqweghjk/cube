"""运行时路径：源码模式与模拟 PyInstaller 打包模式。"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import paths


class TestPaths(unittest.TestCase):
    def test_source_mode(self) -> None:
        root = paths.app_root()
        self.assertTrue((root / "app.py").is_file())
        self.assertEqual(paths.bundle_root(), root)
        self.assertEqual(
            paths.resource_path("app.py"),
            root / "app.py",
        )

    def test_frozen_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            exe_dir = base / "程序"
            bundle_dir = base / "bundle"
            exe_dir.mkdir()
            bundle_dir.mkdir()
            exe_path = exe_dir / "魔方空间.exe"

            with (
                patch.object(sys, "frozen", True, create=True),
                patch.object(sys, "executable", str(exe_path)),
                patch.object(sys, "_MEIPASS", str(bundle_dir), create=True),
            ):
                self.assertEqual(paths.app_root(), exe_dir)
                self.assertEqual(paths.bundle_root(), bundle_dir)
                self.assertEqual(
                    paths.resource_path("missing.ico"),
                    bundle_dir / "missing.ico",
                )

                (exe_dir / "local.ico").write_text("x", encoding="utf-8")
                self.assertEqual(
                    paths.resource_path("local.ico"),
                    exe_dir / "local.ico",
                )


if __name__ == "__main__":
    unittest.main()
