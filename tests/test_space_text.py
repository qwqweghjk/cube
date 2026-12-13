"""脚本 text 指令：在空间画面叠加多条文本。"""

from __future__ import annotations

import unittest

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from core.script import parse_program
from render.gl_widget import CubeGLWidget
from ui.script_runner import ScriptRunner

_APP = QApplication.instance() or QApplication([])


class _FakeGL:
    """只实现 add_space_text / clear_space_texts 需要的最小接口。"""

    def __init__(self) -> None:
        self._texts = []
        self.updates = 0

    def width(self) -> int:
        return 800

    def height(self) -> int:
        return 600

    def update(self) -> None:
        self.updates += 1

    def _text_font(self, size):
        return CubeGLWidget._text_font(self, size)

    def _layout_space_texts(self, width, height):
        return CubeGLWidget._layout_space_texts(self, width, height)

    def _text_overflow_message(self, item) -> str:
        return CubeGLWidget._text_overflow_message(self, item)


class TestSpaceTextStore(unittest.TestCase):
    def test_add_multiple_texts_with_newline(self) -> None:
        view = _FakeGL()
        CubeGLWidget.add_space_text(
            view, "第一行\n第二行", 10, 20, 24, "#FFFFFF"
        )
        CubeGLWidget.add_space_text(
            view, "第二条", 50, 60, 30, "#FF0000"
        )
        self.assertEqual(len(view._texts), 2)
        first = view._texts[0]
        self.assertEqual(first.text, "第一行\n第二行")
        self.assertEqual(
            (first.x, first.y, first.size, first.color),
            (10.0, 20.0, 24, "#FFFFFF"),
        )
        self.assertEqual(view.updates, 2)

    def test_long_text_wraps_instead_of_overflowing(self) -> None:
        view = _FakeGL()
        message = CubeGLWidget.add_space_text(
            view, "很长的文本" * 20, 0, 0, 40, "#FFFFFF"
        )
        blocks = CubeGLWidget._layout_space_texts(view, 800, 600)
        self.assertGreater(len(blocks[0].lines), 1)
        self.assertEqual(message, "")

    def test_too_much_text_returns_warning(self) -> None:
        view = _FakeGL()
        message = CubeGLWidget.add_space_text(
            view, "很长的文本" * 20, 0, 80, 120, "#FFFFFF"
        )
        self.assertIn("超出", message)

    def test_auto_texts_do_not_overlap(self) -> None:
        view = _FakeGL()
        CubeGLWidget.add_space_text(
            view, "第一段自动文本", None, None, 24, "#FFFFFF"
        )
        CubeGLWidget.add_space_text(
            view, "第二段自动文本", None, None, 24, "#FFFFFF"
        )
        blocks = CubeGLWidget._layout_space_texts(view, 800, 600)
        self.assertEqual(len(blocks), 2)
        self.assertGreater(
            blocks[1].y,
            blocks[0].y + blocks[0].height - 0.1,
        )

    def test_clear_removes_all_texts(self) -> None:
        view = _FakeGL()
        CubeGLWidget.add_space_text(view, "文本", 0, 0, 20, "#FFFFFF")
        CubeGLWidget.clear_space_texts(view)
        self.assertEqual(view._texts, [])
        self.assertEqual(view.updates, 2)


class _FakeView(QObject):
    turnFinished = Signal()
    symmetryFinished = Signal()
    cameraFinished = Signal()
    blockTwistFinished = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.added = []
        self.cleared = 0

    def stop_animations(self) -> None:
        pass

    def capture_state(self):
        return None

    def restore_state(self, state) -> None:
        pass

    def add_space_text(self, text, x, y, size, color) -> None:
        self.added.append((text, x, y, size, color))

    def clear_space_texts(self) -> None:
        self.cleared += 1


class TestTextScriptRunner(unittest.TestCase):
    def _run(self, source: str):
        program = parse_program(source)
        self.assertTrue(program.ok, program.errors)
        view = _FakeView()
        runner = ScriptRunner()
        calls = []
        runner.finished.connect(lambda: calls.append(True))
        runner.start([view], program)
        return view, calls

    def test_runner_uses_default_style(self) -> None:
        view, calls = self._run("text 5 80 第一行\\n第二行")
        self.assertEqual(
            view.added, [("第一行\n第二行", 5.0, 80.0, 24, "#F4F4F0")]
        )
        self.assertEqual(calls, [True])

    def test_runner_applies_style_and_override(self) -> None:
        view, _calls = self._run(
            "text style 32 黄\n"
            "text 5 80 第一条\n"
            "text 10 20 18 红 第二条"
        )
        self.assertEqual(view.added[0][3:], (32, "#F2C400"))
        self.assertEqual(view.added[1][3:], (18, "#CE2618"))

    def test_runner_passes_auto_position(self) -> None:
        view, _calls = self._run("text 自动位置")
        self.assertEqual(
            view.added[0], ("自动位置", None, None, 24, "#F4F4F0")
        )

    def test_runner_clears_text(self) -> None:
        view, _calls = self._run("text clear")
        self.assertEqual(view.cleared, 1)
        self.assertEqual(view.added, [])


if __name__ == "__main__":
    unittest.main()
