"""求解器窗口：后台加载/构建求解表，求最短解。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.solver import SolveResult, SolverError, solve_between
from core.symmetry import conjugate_algorithm
from ui.group_tree import display_name

#: 尝试求最短解的时间上限（秒）
OPTIMAL_TIME_LIMIT = 3.0


class _SolveWorker(QThread):
    """在后台线程建表并求解，避免卡住界面。"""

    progress = Signal(str)
    solved = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        colors,
        target_colors,
        time_limit: float,
        parent=None,
        symmetry=None,
    ) -> None:
        super().__init__(parent)
        self._colors = list(colors)
        self._target_colors = None if target_colors is None else list(target_colors)
        self._time_limit = time_limit
        self._symmetry = symmetry

    def run(self) -> None:
        try:
            result = solve_between(
                self._colors,
                self._target_colors,
                time_limit=self._time_limit,
                progress=self.progress.emit,
            )
            if self._symmetry is not None:
                moves = conjugate_algorithm(result.moves, self._symmetry)
                result = SolveResult(
                    moves=moves,
                    length=len(moves),
                    optimal=result.optimal,
                    elapsed=result.elapsed,
                )
        except SolverError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # 求解器内部错误也要反馈到界面
            self.failed.emit(f"求解失败：{exc}")
        else:
            self.solved.emit(result)


class SolverPanel(QDialog):
    """非模态求解器窗口。"""

    solveRequested = Signal()
    resultReady = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("求解器")
        self.resize(560, 460)
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("目标状态"))
        self.target_combo = QComboBox()
        target_row.addWidget(self.target_combo, 1)
        layout.addLayout(target_row)

        self.status = QLabel("点「求解当前魔方」开始")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        info_row = QHBoxLayout()
        self.length_label = QLabel("解法：—")
        self.time_label = QLabel("用时：—")
        info_row.addWidget(self.length_label)
        info_row.addStretch(1)
        info_row.addWidget(self.time_label)
        layout.addLayout(info_row)

        self.solution_view = QPlainTextEdit()
        self.solution_view.setReadOnly(True)
        self.solution_view.setFont(QFont("Consolas", 10))
        self.solution_view.setFixedHeight(90)
        self.solution_view.setPlaceholderText("解法会显示在这里")
        solution_row = QHBoxLayout()
        solution_row.setSpacing(6)
        solution_row.addWidget(self.solution_view, 1)
        copy_col = QVBoxLayout()
        copy_col.setSpacing(0)
        self.copy_btn = QPushButton("复制解法")
        self.copy_btn.clicked.connect(self._copy_solution)
        copy_col.addWidget(self.copy_btn)
        copy_col.addStretch(1)
        solution_row.addLayout(copy_col)
        layout.addLayout(solution_row)

        self.solve_btn = QPushButton("求解当前魔方")
        self.solve_btn.clicked.connect(lambda: self.solveRequested.emit())
        layout.addWidget(self.solve_btn)

        self.message = QLabel("")
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addStretch(1)

        self.result: SolveResult | None = None
        self._worker: _SolveWorker | None = None
        self._target_entries: list[dict] = []
        self.set_targets([])
        self._set_result_buttons(False)
        self.solve_btn.setEnabled(True)

    # ------------------------------------------------------------------ 目标状态
    def set_targets(self, entries: list[dict]) -> None:
        """刷新可选目标状态（还原态 + 魔方状态列表）。"""
        previous = self.selected_target_key()
        self._target_entries = [dict(entry) for entry in entries]
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        self.target_combo.addItem("还原态（默认）", -1)
        for index, entry in enumerate(self._target_entries):
            label = (
                f"{display_name(entry.get('group', ''))} / "
                f"{display_name(entry.get('name', ''))}"
            )
            self.target_combo.addItem(label, index)
        selected = 0
        if previous is not None:
            for index, entry in enumerate(self._target_entries):
                if tuple(entry["colors"]) == previous:
                    selected = index + 1
                    break
        self.target_combo.setCurrentIndex(selected)
        self.target_combo.blockSignals(False)

    def selected_target_colors(self):
        index = self.target_combo.currentData()
        if index is None or index < 0:
            return None
        return list(self._target_entries[index]["colors"])

    def selected_target_key(self) -> tuple | None:
        colors = self.selected_target_colors()
        return None if colors is None else tuple(colors)

    def selected_target_label(self) -> str:
        return self.target_combo.currentText()

    # ------------------------------------------------------------------ 求解
    def start_solve(self, colors, target_colors=None, symmetry=None) -> None:
        """由主窗口传入当前魔方颜色、可选目标状态和归一化对称操作。"""
        if self._worker is not None and self._worker.isRunning():
            return
        self.result = None
        self.solution_view.clear()
        self.length_label.setText("解法：—")
        self.time_label.setText("用时：—")
        self.set_message("")
        self.solve_btn.setEnabled(False)
        self._set_result_buttons(False)
        self.status.setText("准备求解…")

        self._worker = _SolveWorker(
            colors, target_colors, OPTIMAL_TIME_LIMIT, self, symmetry
        )
        self._worker.progress.connect(self.status.setText)
        self._worker.solved.connect(self._on_solved)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    @property
    def busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _on_solved(self, result: SolveResult) -> None:
        self.result = result
        self.status.setText("求解完成")
        text = result.solution_text or "（当前已经是还原态）"
        self.solution_view.setPlainText(text)
        suffix = "（最优）" if result.optimal else ""
        self.length_label.setText(f"解法：{result.length} 步{suffix}")
        self.time_label.setText(f"用时：{result.elapsed:.2f} 秒")
        self._set_result_buttons(True)
        self.resultReady.emit(result)

    def _on_failed(self, message: str) -> None:
        self.show_error(message)

    def show_error(self, message: str) -> None:
        """外部校验失败时清空结果并显示错误（例如镜像状态）。"""
        self.result = None
        self.status.setText("无法求解")
        self.solution_view.clear()
        self.length_label.setText("解法：—")
        self.time_label.setText("用时：—")
        self.set_message(message, error=True)
        self._set_result_buttons(False)

    def _on_worker_finished(self) -> None:
        self.solve_btn.setEnabled(True)
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self._set_result_buttons(self.result is not None)

    def _set_result_buttons(self, enabled: bool) -> None:
        self.copy_btn.setEnabled(enabled)

    # ------------------------------------------------------------------ 动作
    def _copy_solution(self) -> None:
        if self.result is not None:
            QGuiApplication.clipboard().setText(self.result.solution_text)
            self.set_message("解法已复制到剪贴板")

    def set_message(self, text: str, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("error", "true" if error else "false")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    def closeEvent(self, event) -> None:
        if self.busy:
            self.set_message("求解进行中，请稍候再关闭", error=True)
            event.ignore()
            return
        super().closeEvent(event)
