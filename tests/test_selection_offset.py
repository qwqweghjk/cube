"""停止动画时，选中块要保持在最终偏移位置。"""

from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from render.gl_widget import CubeGLWidget

_APP = QApplication.instance() or QApplication([])


class TestSelectionOffset(unittest.TestCase):
    def test_selected_blocks_stay_out_after_stop(self) -> None:
        view = CubeGLWidget()
        view.selected_cubies = {0}
        view._select_progress = 0.0
        view.stop_animations()
        self.assertEqual(view._select_progress, 1.0)

    def test_selected_stickers_stay_out_after_stop(self) -> None:
        view = CubeGLWidget()
        view.selected_sticker_ids = {0}
        view._select_progress = 0.0
        view.stop_animations()
        self.assertEqual(view._select_progress, 1.0)

    def test_no_selection_returns_to_slot(self) -> None:
        view = CubeGLWidget()
        view._select_progress = 1.0
        view.stop_animations()
        self.assertEqual(view._select_progress, 0.0)

    def test_script_select_snaps_immediately(self) -> None:
        view = CubeGLWidget()
        view.set_selected_cubies([18])
        self.assertEqual(view._select_progress, 1.0)
        self.assertFalse(view._select_timer.isActive())
        view.clear_selection(snap=True)
        self.assertEqual(view._select_progress, 0.0)


if __name__ == "__main__":
    unittest.main()
