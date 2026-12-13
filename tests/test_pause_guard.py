"""暂停快照：允许操作魔方，继续时恢复暂停瞬间的状态。"""

from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from ui.pause_guard import PauseGuard

_APP = QApplication.instance() or QApplication([])


class _FakeView:
    def __init__(self, state: str = "初始", locked: bool = True) -> None:
        self.animating = False
        self.input_locked = locked
        self.state = state
        self.restored: list[str] = []

    def capture_state(self):
        return self.state

    def restore_state(self, state) -> None:
        self.restored.append(state)
        self.state = state

    def set_input_locked(self, locked: bool) -> None:
        self.input_locked = bool(locked)


class TestPauseGuard(unittest.TestCase):
    def test_capture_unlock_and_restore(self) -> None:
        view = _FakeView("暂停时", locked=True)
        guard = PauseGuard()
        guard.arm([view])
        self.assertTrue(guard.captured)
        self.assertFalse(view.input_locked)

        view.state = "手动改过"
        guard.release()
        self.assertEqual(view.state, "暂停时")
        self.assertEqual(view.restored, ["暂停时"])
        self.assertTrue(view.input_locked)
        self.assertFalse(guard.armed)

    def test_waits_for_animation_before_capturing(self) -> None:
        view = _FakeView("动画后", locked=True)
        view.animating = True
        guard = PauseGuard()
        guard.arm([view])
        self.assertFalse(guard.captured)
        self.assertTrue(view.input_locked)

        view.animating = False
        guard._try_capture()
        self.assertTrue(guard.captured)
        self.assertFalse(view.input_locked)

        view.state = "手动改过"
        guard.release()
        self.assertEqual(view.state, "动画后")
        self.assertTrue(view.input_locked)

    def test_recapture_uses_current_state(self) -> None:
        view = _FakeView("A")
        guard = PauseGuard()
        guard.arm([view])
        view.state = "B"
        guard.recapture()
        view.state = "C"
        guard.release()
        self.assertEqual(view.state, "B")

    def test_discard_does_not_restore(self) -> None:
        view = _FakeView("A")
        guard = PauseGuard()
        guard.arm([view])
        view.state = "B"
        guard.discard()
        self.assertEqual(view.state, "B")
        self.assertFalse(guard.armed)


if __name__ == "__main__":
    unittest.main()
