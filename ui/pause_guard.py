"""脚本暂停期间的视图快照：允许操作魔方，继续时恢复。"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer


class PauseGuard(QObject):
    """暂停时给所有空间拍快照并解锁输入，继续时恢复。"""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._views: list = []
        self._states: list[tuple[object, object]] = []
        self._locks: dict[object, bool] = {}
        self._pending = False
        #: 暂停时可能正播着旋转动画，等它播完再拍快照
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._try_capture)

    @property
    def armed(self) -> bool:
        return bool(self._views)

    @property
    def captured(self) -> bool:
        return bool(self._states)

    def arm(self, views) -> None:
        """进入暂停：记录视图，动画结束后拍快照并解锁输入。"""
        self._timer.stop()
        self._views = [
            view for view in dict.fromkeys(views) if view is not None
        ]
        self._states = []
        self._locks = {
            view: bool(getattr(view, "input_locked", False))
            for view in self._views
        }
        self._pending = bool(self._views)
        if not self._views:
            return
        self._try_capture()
        if self._pending:
            self._timer.start()

    def _view_idle(self, view) -> bool:
        try:
            return not bool(getattr(view, "animating", False))
        except RuntimeError:
            return True

    def _try_capture(self) -> None:
        """所有视图空闲后拍快照，并解锁键盘。"""
        if not self._pending:
            return
        if not all(self._view_idle(view) for view in self._views):
            return
        self._capture_states()
        self._unlock()
        self._pending = False
        self._timer.stop()

    def _capture_states(self) -> None:
        self._states = []
        for view in self._views:
            try:
                self._states.append((view, view.capture_state()))
            except RuntimeError:
                continue

    def _unlock(self) -> None:
        for view in self._views:
            try:
                view.set_input_locked(False)
            except RuntimeError:
                pass

    def release(self) -> None:
        """继续运行：恢复暂停瞬间的状态，并还原输入锁。"""
        self._timer.stop()
        if not self._pending:
            for view, state in self._states:
                try:
                    view.restore_state(state)
                except RuntimeError:
                    pass
        self._restore_locks()
        self._clear()

    def recapture(self) -> None:
        """单步回退后，用当前状态作为新的恢复基准。"""
        if not self._views:
            return
        if not all(self._view_idle(view) for view in self._views):
            return
        self._capture_states()

    def discard(self) -> None:
        """停止或结束：不恢复，只清理记录。"""
        self._timer.stop()
        self._clear()

    def _restore_locks(self) -> None:
        for view, locked in self._locks.items():
            try:
                view.set_input_locked(locked)
            except RuntimeError:
                pass

    def _clear(self) -> None:
        self._views = []
        self._states = []
        self._locks = {}
        self._pending = False
