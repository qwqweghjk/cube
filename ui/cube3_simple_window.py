"""三阶魔方简易窗口：手动转动、打乱、求解与解法播放。

和二阶、金字塔窗口保持同一套布局：左侧动作按钮，中间 3D 魔方，
右侧六面展开图，底部状态栏。3D 视图直接复用三阶的 OpenGL 控件，
求解继续使用 Kociemba，不引入新的核心逻辑。
"""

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

from core.layout import solved_sticker_colors
from core.moves import Move, random_moves
from core.solver import SolveResult, solve_colors
from render.gl_widget import CubeGLWidget
from ui.face_net import FaceNetWidget
from ui.theme import current


class _SolveWorker(QThread):
    """后台跑 Kociemba，避免建表和搜索卡住界面。"""

    solved = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, colors, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._colors = list(colors)

    def run(self) -> None:
        try:
            result = solve_colors(
                self._colors,
                time_limit=3.0,
                progress=self.progress.emit,
            )
        except Exception as exc:  # 求解失败也要反馈到界面
            self.failed.emit(str(exc))
        else:
            self.solved.emit(result)


class Cube3SimpleWindow(QDialog):
    """三阶魔方核心功能窗口。"""

    backRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("三阶魔方 · 简易版")
        self.resize(1200, 760)
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        self.result: SolveResult | None = None
        self._worker: _SolveWorker | None = None
        self._solve_start_colors: tuple = ()
        self._playing_solution = False
        self._scrambling = False
        self._move_buttons: list[QPushButton] = []
        self._control_buttons: list[QPushButton] = []

        self.view = CubeGLWidget(self)
        self.view.setMinimumSize(380, 380)
        self.view.set_input_locked(True)  # 简易版只用按钮转动
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 让 Esc、Tab 交给窗口
        self.view.set_background(current().canvas_bg)
        self.net = FaceNetWidget(self)
        self.net.setFixedSize(300, 225)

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

        self.view.cubeChanged.connect(self._sync_state)
        self.view.turnFinished.connect(self._on_turn_finished)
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

        title = QLabel("简易三阶")
        title.setObjectName("title")
        layout.addWidget(title)

        subtitle = QLabel("3×3×3 · 54 张贴纸 · Kociemba")
        subtitle.setObjectName("sub")
        layout.addWidget(subtitle)

        line = QFrame()
        line.setObjectName("hline")
        line.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(line)

        move_title = QLabel("基本转动")
        move_title.setObjectName("progress")
        layout.addWidget(move_title)
        layout.addLayout(self._build_move_grid())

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
            [self.scramble_btn, self.reset_btn, self.solve_btn, *self._move_buttons]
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
        self.solution_view.setFixedHeight(76)
        self.solution_view.setPlaceholderText("解法会显示在这里")
        layout.addWidget(self.solution_view)

        self.stats_label = QLabel("解长：—    用时：—")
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

    def _build_move_grid(self) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(5)
        for row, face in enumerate("URFDLB"):
            label = QLabel(face)
            label.setObjectName("progress")
            label.setFixedWidth(16)
            grid.addWidget(label, row, 0)
            for col, turns in enumerate((1, -1, 2)):
                move = Move(face, turns)
                button = QPushButton(move.notation)
                button.setFixedHeight(29)
                button.setToolTip(
                    f"{face} 面"
                    f"{'顺时针' if turns == 1 else '逆时针' if turns == -1 else '180°'}"
                )
                button.clicked.connect(
                    lambda _checked=False, m=move: self._turn(m)
                )
                grid.addWidget(button, row, col + 1)
                self._move_buttons.append(button)
        return grid

    def _build_right_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("netPanel")
        panel.setFixedWidth(330)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 16)
        layout.setSpacing(8)

        title = QLabel("六面展开图")
        title.setObjectName("netTitle")
        layout.addWidget(title)
        layout.addWidget(self.net, 0, Qt.AlignmentFlag.AlignHCenter)

        self.state_label = QLabel("状态：标准还原态")
        self.state_label.setObjectName("order")
        layout.addWidget(self.state_label)

        hint = QLabel(
            "简易版只保留核心操作：\n"
            "1. 用左侧 18 个按钮手动转动；\n"
            "2. 「打乱」生成 20 步随机序列；\n"
            "3. 「求解」调用 Kociemba 计算解法；\n"
            "4. 「播放解法」自动还原。\n\n"
            "拖拽中间画面可以旋转视角，滚轮缩放，\n"
            "双击恢复默认视角。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return panel

    # ------------------------------------------------------------------ 状态
    def _sync_state(self) -> None:
        colors = self.view.sticker_colors()
        self.net.set_colors(colors)
        if self._is_solved(colors):
            self.state_label.setText("状态：标准还原态")
            self.state_label.setStyleSheet("color: #7BCB8B;")
        else:
            self.state_label.setText("状态：未还原")
            self.state_label.setStyleSheet("color: #C7CEDA;")

    @staticmethod
    def _is_solved(colors) -> bool:
        return list(colors) == solved_sticker_colors()

    def _set_busy(self, busy: bool, stoppable: bool = False) -> None:
        for button in self._control_buttons:
            button.setEnabled(not busy)
        self.stop_btn.setEnabled(busy and stoppable)
        if busy:
            self.play_btn.setEnabled(False)
        elif self.result is not None and self.result.length > 0:
            self.play_btn.setEnabled(True)
        else:
            self.play_btn.setEnabled(False)

    def _clear_solution(self) -> None:
        self.result = None
        self._solve_start_colors = ()
        self.play_btn.setEnabled(False)
        self.solution_view.clear()
        self.stats_label.setText("解长：—    用时：—")

    # ------------------------------------------------------------------ 操作
    def _turn(self, move: Move) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._clear_solution()
        self.progress_label.setText("点「求解」开始")
        self.view.turn(move, 0.22)
        self.status.setText(f"执行 {move.notation}")

    def _scramble(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.view.stop_animations()
        self._clear_solution()
        self.progress_label.setText("打乱中…")
        self._scrambling = True
        self._set_busy(True, stoppable=True)
        for move in random_moves(20):
            self.view.turn(move, 0.07)
        self.status.setText("正在打乱 20 步…")

    def _reset(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._scrambling = False
        self._playing_solution = False
        self.view.reset_cube()
        self._clear_solution()
        self.progress_label.setText("点「求解」开始")
        self._set_busy(False)
        self.status.setText("已复原")

    def _solve(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.view.stop_animations()
        self._scrambling = False
        self._clear_solution()

        colors = self.view.sticker_colors()
        if self._is_solved(colors):
            self.progress_label.setText("已经是还原态")
            self.status.setText("已经是标准还原态")
            return

        self._solve_start_colors = tuple(colors)
        self.progress_label.setText("准备求解…")
        self._set_busy(True)
        self.status.setText("正在求解…")

        self._worker = _SolveWorker(colors, self)
        self._worker.progress.connect(self.progress_label.setText)
        self._worker.solved.connect(self._on_solved)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_solved(self, result: SolveResult) -> None:
        self.result = result
        self.progress_label.setText("求解完成")
        self.solution_view.setPlainText(
            result.solution_text or "（已经是还原态）"
        )
        self.stats_label.setText(
            f"解长：{result.length} 步    用时：{result.elapsed:.3f} 秒"
        )
        if result.length == 0:
            self.status.setText("已经是标准还原态")
        else:
            self.status.setText("求解完成，点「播放解法」查看")
        self._set_busy(False)

    def _on_failed(self, message: str) -> None:
        self.progress_label.setText("求解失败")
        self.status.setText(message)
        self._set_busy(False)

    def _on_worker_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        if not self._playing_solution:
            self._set_busy(False)

    def _play_solution(self) -> None:
        if self.result is None or not self.result.moves or self.view.busy:
            return
        if tuple(self.view.sticker_colors()) != self._solve_start_colors:
            self.play_btn.setEnabled(False)
            self.status.setText("当前魔方状态已变化，请重新求解")
            return
        self._playing_solution = True
        self._set_busy(True, stoppable=True)
        for move in self.result.moves:
            self.view.turn(move, 0.28)
        self.status.setText("播放解法…")

    def _on_turn_finished(self) -> None:
        if self._scrambling and not self.view.busy:
            self._scrambling = False
            self._set_busy(False)
            self.progress_label.setText("打乱完成，点「求解」")
            self.status.setText("打乱完成")
        elif self._playing_solution and not self.view.busy:
            self._playing_solution = False
            self._solve_start_colors = ()
            self._set_busy(False)
            self.play_btn.setEnabled(False)
            self.status.setText("已还原")

    def _stop(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.view.stop_animations()
        self._scrambling = False
        self._playing_solution = False
        self._set_busy(False)
        self.progress_label.setText("已停止")
        self.status.setText("已停止")

    def closeEvent(self, event) -> None:
        # 与完整版求解器窗口一致：求解线程结束前不销毁窗口，避免线程
        # 还在运行时窗口被删除。
        if self._worker is not None and self._worker.isRunning():
            self.status.setText("求解进行中，请稍候再关闭")
            event.ignore()
            return
        self.view.stop_animations()
        super().closeEvent(event)
