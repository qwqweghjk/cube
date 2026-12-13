"""程序窗口控制器：启动器 ↔ 三阶 / 简易三阶 / 二阶 / 金字塔。"""

from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QDialog


class AppController(QObject):
    """管理“启动器 → 魔方窗口 → 启动器”的切换。"""

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.current = None
        # 由控制器决定何时退出：关闭当前窗口去开启动器时，不能因为
        # “最后一个窗口关闭”而自动退出。
        self.app.setQuitOnLastWindowClosed(False)

    # ------------------------------------------------------------------ 入口
    def start(self, initial_choice: str | None = None) -> None:
        if initial_choice:
            self.open_choice(initial_choice)
        else:
            self.show_launcher()

    # ------------------------------------------------------------------ 启动器
    def show_launcher(self) -> None:
        if not self._close_current():
            return
        from ui.launcher import LaunchDialog

        dialog = LaunchDialog()
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        choice = dialog.choice
        dialog.deleteLater()
        if accepted and choice:
            self.open_choice(choice)
        else:
            self.app.quit()

    # ------------------------------------------------------------------ 窗口
    def open_choice(self, choice: str) -> None:
        if not self._close_current():
            return

        window = None
        if choice == "cube3":
            from ui.main_window import MainWindow

            window = MainWindow()
            window.switchRequested.connect(self.open_choice)
        elif choice == "cube3-simple":
            from ui.cube3_simple_window import Cube3SimpleWindow

            window = Cube3SimpleWindow()
        elif choice == "cube2":
            from ui2.window import Cube2Window

            window = Cube2Window()
        elif choice == "pyraminx":
            from ui.pyraminx_window import PyraminxWindow

            window = PyraminxWindow()
        else:
            self.show_launcher()
            return

        window.controller = self
        window.backRequested.connect(self.show_launcher)
        if hasattr(window, "closed"):
            window.closed.connect(self._on_window_closed)
        if hasattr(window, "finished"):
            window.finished.connect(self._on_window_closed)
        self.current = window
        window.show()
        window.raise_()
        window.activateWindow()

    def _on_window_closed(self, *_args) -> None:
        """用户点窗口的 X 关闭（不是控制器主动切换）时退出。"""
        if self.current is None:
            return
        self.current = None
        self.app.quit()

    def _close_current(self) -> bool:
        window = self.current
        self.current = None
        if window is None:
            return True
        try:
            window.backRequested.disconnect(self.show_launcher)
        except (RuntimeError, TypeError):
            pass
        try:
            window.switchRequested.disconnect(self.open_choice)
        except (RuntimeError, TypeError, AttributeError):
            pass
        for signal_name in ("closed", "finished"):
            signal = getattr(window, signal_name, None)
            if signal is None:
                continue
            try:
                signal.disconnect(self._on_window_closed)
            except (RuntimeError, TypeError):
                pass
        try:
            closed = window.close()
        except RuntimeError:
            return True
        if not closed:
            # 例如三阶求解器正在运行，closeEvent 拒绝了关闭
            self.current = window
            return False
        try:
            window.deleteLater()
        except RuntimeError:
            pass
        return True
