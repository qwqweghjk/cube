"""录屏网格、裁剪和帧字节的纯函数断言。"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from ui.video_recorder import (
    GridLayout,
    VideoRecorder,
    build_layout,
    crop_rect,
    grid_shape,
    image_bytes,
    safe_filename,
    subtitle_font_px,
)

_APP = QApplication.instance() or QApplication([])


class TestVideoRecorderMath(unittest.TestCase):
    def test_grid_shape(self) -> None:
        expected = {
            1: (1, 1),
            2: (2, 1),
            3: (2, 2),
            4: (2, 2),
            5: (3, 2),
            6: (3, 2),
            7: (3, 3),
            8: (3, 3),
            9: (3, 3),
            10: (4, 3),
        }
        for count, shape in expected.items():
            self.assertEqual(grid_shape(count), shape)

    def test_crop_rect(self) -> None:
        full = crop_rect(100, 200, None)
        self.assertEqual((full.x(), full.y(), full.width(), full.height()),
                         (0, 0, 100, 200))
        rect = crop_rect(100, 200, (10.0, 20.0, 50.0, 60.0))
        self.assertEqual(
            (rect.x(), rect.y(), rect.width(), rect.height()),
            (10, 40, 50, 120),
        )

    def test_build_layout_single(self) -> None:
        image = QImage(700, 700, QImage.Format.Format_RGB888)
        layout = build_layout([image])
        self.assertIsInstance(layout, GridLayout)
        self.assertEqual((layout.cols, layout.rows), (1, 1))
        self.assertEqual(layout.col_widths, (700,))
        self.assertEqual(layout.row_heights, (700,))
        self.assertEqual(layout.width % 2, 0)
        self.assertEqual(layout.height % 2, 0)
        self.assertGreater(layout.subtitle_h, 0)
        font_px = subtitle_font_px(layout.width)
        self.assertGreaterEqual(
            layout.subtitle_h, int(font_px * 1.35 * 2)
        )

    def test_build_layout_two_screens(self) -> None:
        images = [
            QImage(1320, 840, QImage.Format.Format_RGB888),
            QImage(440, 680, QImage.Format.Format_RGB888),
        ]
        layout = build_layout(images)
        self.assertEqual((layout.cols, layout.rows), (2, 1))
        self.assertLessEqual(layout.width, 1920)
        self.assertEqual(layout.width % 2, 0)
        self.assertEqual(layout.height % 2, 0)
        self.assertEqual(len(layout.col_widths), 2)
        self.assertTrue(all(width >= 64 for width in layout.col_widths))
        self.assertTrue(all(height >= 64 for height in layout.row_heights))

    def test_image_bytes_is_rgb888(self) -> None:
        image = QImage(13, 7, QImage.Format.Format_RGB888)
        image.fill(0x336699)
        data = image_bytes(image)
        self.assertEqual(len(data), 13 * 7 * 3)

    def test_audio_can_be_disabled(self) -> None:
        recorder = VideoRecorder()
        self.assertTrue(recorder.audio_enabled)
        recorder.set_audio_enabled(False)
        self.assertFalse(recorder.audio_enabled)
        recorder.set_audio_enabled(True)
        self.assertTrue(recorder.audio_enabled)

    def test_preview_frame_is_scaled(self) -> None:
        recorder = VideoRecorder()
        frames = []
        recorder.previewFrame.connect(frames.append)
        recorder._emit_preview(
            QImage(1440, 900, QImage.Format.Format_RGB888)
        )
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0].width(), 720)
        self.assertEqual(frames[0].height(), 450)


class TestOutputFilename(unittest.TestCase):
    def test_safe_filename_strips_extension_and_bad_chars(self) -> None:
        self.assertEqual(safe_filename("第03课"), "第03课")
        self.assertEqual(safe_filename("第03课.mp4"), "第03课")
        self.assertEqual(safe_filename("a/b:c?d"), "a_b_c_d")
        self.assertEqual(safe_filename("  ..名称..  "), "名称")
        self.assertEqual(safe_filename("   "), "")

    def test_safe_filename_handles_reserved_names(self) -> None:
        self.assertEqual(safe_filename("CON"), "_CON")
        self.assertEqual(safe_filename("com1.txt"), "_com1.txt")

    def test_output_path_uses_given_name(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            recorder = VideoRecorder()
            recorder.set_output_dir(folder)
            path = recorder.output_path("第03课")
            self.assertEqual(path, Path(folder) / "第03课.mp4")

    def test_output_path_default_name_has_timestamp(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            recorder = VideoRecorder()
            recorder.set_output_dir(folder)
            path = recorder.output_path()
            self.assertRegex(
                path.name, r"^脚本录制_\d{8}_\d{6}\.mp4$"
            )

    def test_output_path_avoids_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            recorder = VideoRecorder()
            recorder.set_output_dir(folder)
            first = recorder.output_path("素材")
            first.write_bytes(b"x")
            second = recorder.output_path("素材")
            self.assertEqual(second.name, "素材_2.mp4")
            second.write_bytes(b"x")
            self.assertEqual(recorder.output_path("素材").name, "素材_3.mp4")


if __name__ == "__main__":
    unittest.main()
