"""脚本 flip 指令：按身份块翻转 / 旋转。"""

from __future__ import annotations

import unittest

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from core.script import parse_program
from render.gl_widget import CubeGLWidget
from ui.script_runner import STATE_RUNNING, ScriptRunner

_APP = QApplication.instance() or QApplication([])


class _FakeGL:
    """只实现 flip_block 需要的最小接口。"""

    def __init__(self, block_at_slot) -> None:
        self._block_at_slot = list(block_at_slot)
        self.calls = []

    def flip_edge(self, slot: int) -> bool:
        self.calls.append(("edge", slot))
        return True

    def twist_corner(self, slot: int, turns: int) -> bool:
        self.calls.append(("corner", slot, turns))
        return True


class TestFlipBlockLookup(unittest.TestCase):
    def test_solved_corner_uses_its_home_slot(self) -> None:
        view = _FakeGL(range(26))
        self.assertTrue(CubeGLWidget.flip_block(view, 18, 1))
        self.assertEqual(view.calls, [("corner", 0, 1)])

    def test_corner_is_found_after_moving(self) -> None:
        slots = list(range(26))
        slots[18], slots[21] = slots[21], slots[18]
        view = _FakeGL(slots)
        self.assertTrue(CubeGLWidget.flip_block(view, 18, -1))
        self.assertEqual(view.calls, [("corner", 3, -1)])

    def test_edge_is_found_after_moving(self) -> None:
        slots = list(range(26))
        slots[7], slots[10] = slots[10], slots[7]
        view = _FakeGL(slots)
        self.assertTrue(CubeGLWidget.flip_block(view, 7))
        self.assertEqual(view.calls, [("edge", 4)])

    def test_center_cannot_flip(self) -> None:
        view = _FakeGL(range(26))
        self.assertFalse(CubeGLWidget.flip_block(view, 0))
        self.assertEqual(view.calls, [])


class _FakeView(QObject):
    turnFinished = Signal()
    symmetryFinished = Signal()
    cameraFinished = Signal()
    blockTwistFinished = Signal()

    def __init__(self, animated: bool) -> None:
        super().__init__()
        self.animated = animated
        self.calls = []

    def stop_animations(self) -> None:
        pass

    def capture_state(self):
        return None

    def restore_state(self, state) -> None:
        pass

    def flip_block(self, block_index: int, turns: int = 1) -> bool:
        self.calls.append((block_index, turns))
        return self.animated


class TestFlipScriptRunner(unittest.TestCase):
    def test_runner_passes_identity_and_waits_for_animation(self) -> None:
        program = parse_program("flip URF -\nwait 1")
        self.assertTrue(program.ok, program.errors)
        view = _FakeView(animated=True)
        runner = ScriptRunner()
        runner.start([view], program)

        self.assertEqual(view.calls, [(18, -1)])
        self.assertEqual(runner.state, STATE_RUNNING)
        self.assertEqual(runner._waiting_twists, 1)

        view.blockTwistFinished.emit()
        self.assertEqual(runner._waiting_twists, 0)
        self.assertTrue(runner._wait_timer.isActive())
        runner.stop()

    def test_runner_continues_when_animation_cannot_start(self) -> None:
        program = parse_program("flip UF")
        self.assertTrue(program.ok, program.errors)
        view = _FakeView(animated=False)
        runner = ScriptRunner()
        finished = []
        runner.finished.connect(lambda: finished.append(True))
        runner.start([view], program)

        self.assertEqual(view.calls, [(7, 1)])
        self.assertEqual(finished, [True])
        self.assertFalse(runner.busy)


if __name__ == "__main__":
    unittest.main()
