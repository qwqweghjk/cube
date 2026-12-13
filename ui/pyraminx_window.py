"""金字塔魔方窗口：面转/尖端转、打乱/复原、双向 DFS 求解与播放。"""

from __future__ import annotations

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from pyraminx.core import (
    PyraminxMove,
    is_solved,
    random_scramble,
    solved_state,
)
from pyraminx.solver import SolveResultPyraminx, solve_state

from .pyraminx_view import PyraminxNet, PyraminxView


class _SolveWorker(QThread):
    solved = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, state, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            result = solve_state(
                self._state,
                progress=self.progress.emit,
                should_stop=lambda: self._stop,
            )
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.solved.emit(result)


class PyraminxWindow(QDialog):
    backRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("金字塔魔方 · 任意拓扑求解")
        self.resize(1120, 720)
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        self.result: SolveResultPyraminx | None = None
        self._worker: _SolveWorker | None = None
        self._solve_start_state = None
        self._playing_solution = False
        self._control_buttons: list[QPushButton] = []

        self.view = PyraminxView(self)
        self.net = PyraminxNet(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 8)
        outer.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._build_left_panel())
        row.addWidget(self.view, 1)
        row.addWidget(self._build_right_panel())
        outer.addLayout(row, 1)

        self.status = QLabel("就绪")
        self.status.setObjectName("status")
        outer.addWidget(self.status)

        self.view.stateChanged.connect(self._sync_state)
        self.view.queueFinished.connect(self._on_queue_finished)
        self._sync_state()

    # ------------------------------------------------------------------ 界面
    def _build_left_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("sidePanel")
        panel.setFixedWidth(300)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(7)

        top_row = QHBoxLayout()
        back = QPushButton("← 返回启动器")
        back.clicked.connect(self.backRequested.emit)
        top_row.addWidget(back)
        layout.addLayout(top_row)

        title = QLabel("金字塔魔方")
        title.setObjectName("title")
        layout.addWidget(title)

        subtitle = QLabel("4 尖端 · 4 中心 · 6 棱块 · 双向 DFS")
        subtitle.setObjectName("sub")
        layout.addWidget(subtitle)

        line = QFrame()
        line.setObjectName("hline")
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)

        face_title = QLabel("面转（转对应顶点的大角）")
        face_title.setObjectName("progress")
        layout.addWidget(face_title)
        layout.addLayout(self._build_move_grid("face", "ULRB"))

        tip_title = QLabel("尖端转（只转小尖端）")
        tip_title.setObjectName("progress")
        layout.addWidget(tip_title)
        layout.addLayout(self._build_move_grid("tip", "ULRB"))

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.scramble_btn = QPushButton("打乱")
        self.scramble_btn.clicked.connect(self._scramble)
        self.reset_btn = QPushButton("复原")
        self.reset_btn.clicked.connect(self._reset)
        action_row.addWidget(self.scramble_btn)
        action_row.addWidget(self.reset_btn)
        layout.addLayout(action_row)

        self.solve_btn = QPushButton("求解")
        self.solve_btn.setObjectName("primaryButton")
        self.solve_btn.clicked.connect(self._solve)
        layout.addWidget(self.solve_btn)
        self._control_buttons.extend(
            [self.scramble_btn, self.reset_btn, self.solve_btn]
        )

        line2 = QFrame()
        line2.setObjectName("hline")
        line2.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line2)

        self.progress_label = QLabel("点「求解」开始")
        self.progress_label.setObjectName("progress")
        self.progress_label.setWordWrap(True)
        layout.addWidget(self.progress_label)

        self.solution_view = QPlainTextEdit()
        self.solution_view.setReadOnly(True)
        self.solution_view.setFont(QFont("Consolas", 10))
        self.solution_view.setFixedHeight(72)
        self.solution_view.setPlaceholderText("解法会显示在这里")
        layout.addWidget(self.solution_view)

        self.stats_label = QLabel("解长：—    节点：—    用时：—")
        self.stats_label.setObjectName("message")
        layout.addWidget(self.stats_label)

        play_row = QHBoxLayout()
        play_row.setSpacing(6)
        self.play_btn = QPushButton("播放解法")
        self.play_btn.setEnabled(False)
        self.play_btn.clicked.connect(self._play_solution)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop)
        play_row.addWidget(self.play_btn)
        play_row.addWidget(self.stop_btn)
        layout.addLayout(play_row)

        layout.addStretch(1)
        return panel

    def _build_move_grid(self, kind: str, vertices: str) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        for row, vertex in enumerate(vertices):
            label = QLabel(vertex if kind == "face" else vertex.lower())
            label.setObjectName("progress")
            label.setFixedWidth(16)
            grid.addWidget(label, row, 0)
            for col, turns in enumerate((1, -1, 2)):
                move = PyraminxMove(kind, vertex, turns)
                button = QPushButton(move.notation)
                button.setFixedHeight(26)
                if kind == "face":
                    tip = f"{vertex} 顶点大角"
                else:
                    tip = f"{vertex} 顶点小尖端"
                turn_text = "顺时针 120°" if turns == 1 else (
                    "逆时针 120°" if turns == -1 else "240°（两步）"
                )
                button.setToolTip(f"{tip}：{turn_text}")
                button.clicked.connect(
                    lambda _checked=False, m=move: self._turn(m)
                )
                grid.addWidget(button, row, col + 1)
                self._control_buttons.append(button)
        return grid

    def _build_right_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("netPanel")
        panel.setFixedWidth(340)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 16)
        layout.setSpacing(8)

        title = QLabel("四面展开图")
        title.setObjectName("netTitle")
        layout.addWidget(title)
        layout.addWidget(self.net, 0, Qt.AlignmentFlag.AlignHCenter)

        self.state_label = QLabel("状态：标准还原态")
        self.state_label.setObjectName("order")
        layout.addWidget(self.state_label)

        hint = QLabel(
            "求解流程：\n"
            "1. 通用双向 DFS 解棱块 + 中心（933,120 状态）；\n"
            "2. 尖端用尖端转单独归位（3^4 = 81 种）；\n"
            "3. 面转只影响对应顶点的大角。\n\n"
            "大写 U/L/R/B 是大角面转，\n"
            "小写 u/l/r/b 是小尖端转；\n"
            "后缀 ' 逆时针，2 表示 240°。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return panel

    # ------------------------------------------------------------------ 状态
    def _sync_state(self) -> None:
        state = self.view.state
        self.net.set_state(state)
        if is_solved(state):
            text = "状态：标准还原态"
            color = "#7BCB8B"
        else:
            text = "状态：未还原"
            color = "#C7CEDA"
        self.state_label.setText(text)
        self.state_label.setStyleSheet(f"color: {color};")

    def _set_busy(self, busy: bool) -> None:
        for button in self._control_buttons:
            button.setEnabled(not busy)
        self.stop_btn.setEnabled(busy or self.view.busy)
        if busy:
            self.play_btn.setEnabled(False)
        elif self.result is not None and self.result.length > 0:
            self.play_btn.setEnabled(True)

    # ------------------------------------------------------------------ 操作
    def _turn(self, move: PyraminxMove) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.view.turn(move)
        self.status.setText(f"执行 {move.notation}")

    def _scramble(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        moves = random_scramble(20)
        self.view.play_moves(moves, duration=0.07)
        self.result = None
        self.play_btn.setEnabled(False)
        self.solution_view.clear()
        self.stats_label.setText("解长：—    节点：—    用时：—")
        self.status.setText(f"正在打乱 {len(moves)} 步…")

    def _reset(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.view.finish_all()
        self.view.set_state(solved_state())
        self.result = None
        self.play_btn.setEnabled(False)
        self.solution_view.clear()
        self.stats_label.setText("解长：—    节点：—    用时：—")
        self.progress_label.setText("点「求解」开始")
        self.status.setText("已复原")

    def _solve(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.view.finish_all()
        self.result = None
        self._solve_start_state = self.view.state
        self.solution_view.clear()
        self.play_btn.setEnabled(False)
        self.stats_label.setText("解长：—    节点：—    用时：—")
        self.progress_label.setText("准备求解…")
        self._set_busy(True)
        self.stop_btn.setEnabled(True)
        self.status.setText("正在求解…")

        self._worker = _SolveWorker(self.view.state, self)
        self._worker.progress.connect(self.progress_label.setText)
        self._worker.solved.connect(self._on_solved)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_solved(self, result: SolveResultPyraminx) -> None:
        self.result = result
        self.progress_label.setText("求解完成")
        self.solution_view.setPlainText(
            result.solution_text or "（已经是标准还原态）"
        )
        self.stats_label.setText(
            f"解长：{result.length} 步    "
            f"节点：{result.nodes}    "
            f"用时：{result.elapsed:.3f} 秒"
        )
        self.status.setText(
            "求解完成，点「播放解法」查看"
            if result.length
            else "已经是标准还原态"
        )
        self._set_busy(False)

    def _on_failed(self, message: str) -> None:
        self.progress_label.setText("求解失败")
        self.status.setText(message)
        self._set_busy(False)

    def _on_worker_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.stop_btn.setEnabled(self.view.busy)
        self._set_busy(False)

    def _play_solution(self) -> None:
        if self.result is None or not self.result.moves or self.view.busy:
            return
        if (
            self._solve_start_state is None
            or self.view.state != self._solve_start_state
        ):
            self.play_btn.setEnabled(False)
            self.status.setText("当前魔方状态已变化，请重新求解")
            return
        self._playing_solution = True
        self._set_busy(True)
        self.stop_btn.setEnabled(True)
        self.view.play_moves(self.result.moves, duration=0.26)
        self.status.setText("播放解法…")

    def _on_queue_finished(self) -> None:
        if self._playing_solution:
            self._playing_solution = False
            self._solve_start_state = None
            self._set_busy(False)
            self.play_btn.setEnabled(False)
            self.status.setText("已还原")
        elif self.status.text().startswith("正在打乱"):
            self.status.setText("打乱完成")

    def _stop(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
            self._worker.wait(3000)
            self.progress_label.setText("已停止")
        self.view.stop_animation()
        self._playing_solution = False
        self._set_busy(False)
        self.status.setText("已停止")

    def closeEvent(self, event) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.request_stop()
            self._worker.wait(3000)
        self.view.stop_animation()
        super().closeEvent(event)
