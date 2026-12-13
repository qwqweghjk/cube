"""可复用的旋转序列器：输入框、旋转序列线、9 个操作按钮。

放在求解器里；执行控制交给宿主窗口，控件只负责输入、
显示进度、断点和发出请求。
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core.moves import (
    inverse_algorithm,
    optimize_algorithm,
    parse_algorithm,
    sequence_order,
)
from ui.theme import current as current_theme


class SequenceLineView(QWidget):
    """横向的旋转序列线：起点 + 每一步一个节点。"""

    nodeClicked = Signal(int)

    SPACING = 54
    MARGIN = 16
    LINE_Y = 24
    HEIGHT = 74

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._labels: list[str] = []
        self._current = 0
        self._breakpoints: set[int] = set()
        self._hover = -1
        self.setMouseTracking(True)
        self.setFixedHeight(self.HEIGHT)
        self._update_size()

    # ------------------------------------------------------------------ 数据
    def set_labels(self, labels: list[str]) -> None:
        self._labels = list(labels)
        self._current = min(self._current, max(0, len(self._labels) - 1))
        self._update_size()
        self.update()

    def set_current(self, index: int) -> None:
        index = max(0, min(index, max(0, len(self._labels) - 1)))
        if index != self._current:
            self._current = index
            self.update()

    def set_breakpoints(self, breakpoints: set[int]) -> None:
        self._breakpoints = set(breakpoints)
        self.update()

    def _update_size(self) -> None:
        count = len(self._labels)
        width = self.MARGIN * 2
        if count:
            width += (count - 1) * self.SPACING + 30
        self.setMinimumWidth(max(140, width))

    def _node_x(self, index: int) -> float:
        return self.MARGIN + index * self.SPACING

    def _node_at(self, x: float, y: float) -> int | None:
        if not self._labels:
            return None
        if not (self.LINE_Y - 22 <= y <= self.LINE_Y + 30):
            return None
        index = int(round((x - self.MARGIN) / self.SPACING))
        if 0 <= index < len(self._labels):
            if abs(x - self._node_x(index)) <= self.SPACING / 2:
                return index
        return None

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = current_theme()
        painter.fillRect(self.rect(), QColor(theme.input_bg))

        if not self._labels:
            painter.setPen(QColor(theme.dim))
            painter.drawText(
                QRectF(0, 0, self.width(), self.height()),
                Qt.AlignmentFlag.AlignCenter,
                "输入旋转序列后显示步骤",
            )
            return

        line_color = QColor(theme.border_soft)
        painter.setPen(QPen(line_color, 2))
        painter.drawLine(
            QPointF(self._node_x(0), self.LINE_Y),
            QPointF(self._node_x(len(self._labels) - 1), self.LINE_Y),
        )

        index_font = QFont(painter.font())
        index_font.setPointSize(max(7, index_font.pointSize() - 2))
        label_font = QFont(painter.font())
        label_font.setBold(True)

        for index, label in enumerate(self._labels):
            x = self._node_x(index)
            is_current = index == self._current
            is_hover = index == self._hover
            if is_current:
                fill = QColor(theme.accent_strong)
                border = QColor(theme.title)
            elif is_hover:
                fill = QColor(theme.accent)
                border = QColor(theme.accent_strong)
            else:
                fill = QColor(theme.panel_bg)
                border = QColor(theme.border_soft)
            painter.setPen(QPen(border, 2 if is_current else 1))
            painter.setBrush(fill)
            radius = 6.5 if is_current else 5.5
            painter.drawEllipse(QPointF(x, self.LINE_Y), radius, radius)

            if index in self._breakpoints:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(theme.error))
                painter.drawEllipse(
                    QPointF(x + radius + 3, self.LINE_Y - radius), 2.8, 2.8
                )

            painter.setFont(index_font)
            painter.setPen(QColor(theme.dim))
            painter.drawText(
                QRectF(x - 14, 2, 28, 14),
                Qt.AlignmentFlag.AlignCenter,
                str(index),
            )
            painter.setFont(label_font)
            painter.setPen(
                QColor(theme.accent if is_current else theme.label)
            )
            painter.drawText(
                QRectF(x - 26, self.LINE_Y + 10, 52, 20),
                Qt.AlignmentFlag.AlignCenter,
                label,
            )

    # ------------------------------------------------------------------ 交互
    def mouseMoveEvent(self, event) -> None:
        index = self._node_at(event.position().x(), event.position().y())
        if index != self._hover:
            self._hover = -1 if index is None else index
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if index is not None
                else Qt.CursorShape.ArrowCursor
            )
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover != -1:
            self._hover = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._node_at(event.position().x(), event.position().y())
            if index is not None:
                self.nodeClicked.emit(index)
                return
        super().mousePressEvent(event)


class SequenceRunnerWidget(QWidget):
    """输入 + 旋转序列线 + 9 个按钮。"""

    executeRequested = Signal(list)
    pauseRequested = Signal()
    stepForwardRequested = Signal()
    stepBackwardRequested = Signal()
    saveRequested = Signal(list)
    finishRequested = Signal()
    sequenceEdited = Signal()
    nodeClicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self._moves = None
        self._breakpoints: set[int] = set()
        self._running = False
        self._paused = False
        self._index = 0
        self._total = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        input_row = QHBoxLayout()
        input_row.setSpacing(5)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("旋转序列，如 R U R' U'")
        self.input_edit.textChanged.connect(self._update_order)
        self.input_edit.returnPressed.connect(self._on_execute)
        input_row.addWidget(self.input_edit, 1)
        self.clear_btn = QPushButton("清空")
        self.clear_btn.setToolTip("清空旋转序列")
        self.clear_btn.clicked.connect(self.input_edit.clear)
        input_row.addWidget(self.clear_btn)
        self.copy_btn = QPushButton("复制")
        self.copy_btn.setToolTip("复制旋转序列到剪贴板")
        self.copy_btn.clicked.connect(self._copy_sequence)
        input_row.addWidget(self.copy_btn)
        layout.addLayout(input_row)

        self.line_scroll = QScrollArea()
        self.line_scroll.setWidgetResizable(True)
        self.line_scroll.setFixedHeight(92)
        self.line_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.line_view = SequenceLineView()
        self.line_scroll.setWidget(self.line_view)
        self.line_view.nodeClicked.connect(self._on_line_clicked)
        layout.addWidget(self.line_scroll)

        info_row = QHBoxLayout()
        info_row.setSpacing(4)
        self.order_label = QLabel("阶：—")
        self.order_label.setObjectName("order")
        self.progress_label = QLabel("进度：—")
        self.progress_label.setObjectName("progress")
        self.progress_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        info_row.addWidget(self.order_label)
        info_row.addStretch(1)
        info_row.addWidget(self.progress_label)
        layout.addLayout(info_row)

        self.break_label = QLabel("断点：—")
        self.break_label.setObjectName("progress")
        layout.addWidget(self.break_label)

        self.message = QLabel("")
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        buttons = QGridLayout()
        buttons.setSpacing(5)
        self.execute_btn = QPushButton("执行")
        self.execute_btn.clicked.connect(self._on_execute)
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.clicked.connect(lambda: self.pauseRequested.emit())
        self.prev_btn = QPushButton("上一步")
        self.prev_btn.clicked.connect(
            lambda: self.stepBackwardRequested.emit()
        )
        self.next_btn = QPushButton("下一步")
        self.next_btn.clicked.connect(lambda: self.stepForwardRequested.emit())
        self.breakpoint_btn = QPushButton("断点")
        self.breakpoint_btn.setToolTip("给当前步骤设置 / 取消断点")
        self.breakpoint_btn.clicked.connect(self._toggle_breakpoint)
        self.optimize_btn = QPushButton("优化")
        self.optimize_btn.setToolTip("把输入序列化简成等价的更短序列")
        self.optimize_btn.clicked.connect(self._apply_optimize)
        self.inverse_btn = QPushButton("逆序列")
        self.inverse_btn.clicked.connect(self._apply_inverse)
        self.save_btn = QPushButton("保存到列表")
        self.save_btn.clicked.connect(self._save)
        self.finish_btn = QPushButton("立即完成")
        self.finish_btn.setToolTip("跳过动画，直接到达序列执行完成的状态")
        self.finish_btn.clicked.connect(lambda: self.finishRequested.emit())
        for column, button in enumerate(
            (
                self.execute_btn,
                self.pause_btn,
                self.prev_btn,
                self.next_btn,
                self.breakpoint_btn,
                self.optimize_btn,
                self.inverse_btn,
                self.save_btn,
                self.finish_btn,
            )
        ):
            buttons.addWidget(button, column // 3, column % 3)
        for column in range(3):
            buttons.setColumnStretch(column, 1)
        layout.addLayout(buttons)

        self._refresh_buttons()

    # ------------------------------------------------------------------ 查询
    def current_moves(self):
        return list(self._moves) if self._moves else None

    def is_breakpoint(self, index: int) -> bool:
        return index in self._breakpoints

    def set_text(self, text: str) -> None:
        self.input_edit.setText(text)

    def _copy_sequence(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            self.set_message("没有可复制的旋转序列", error=True)
            return
        QGuiApplication.clipboard().setText(text)
        self.set_message("旋转序列已复制到剪贴板")

    # ------------------------------------------------------------------ 状态
    def set_state(
        self, running: bool, paused: bool, index: int, total: int
    ) -> None:
        self._running = bool(running)
        self._paused = bool(paused)
        self._index = int(index)
        self._total = int(total)
        self.input_edit.setReadOnly(self._running)
        if total:
            if running and paused:
                state = "已暂停"
            elif running:
                state = "执行中"
            elif index >= total:
                state = "已完成"
            else:
                state = "已停止"
            self.progress_label.setText(f"进度：{index}/{total} · {state}")
        else:
            self.progress_label.setText("进度：—")
        if total:
            self.line_view.set_current(index)
        else:
            self.line_view.set_current(0)
        self.line_view.set_breakpoints(self._breakpoints)
        self._refresh_break_label()
        self._refresh_buttons()

    def reset_execution(self) -> None:
        self.set_state(False, False, 0, 0)

    def preview(self, index: int) -> None:
        """点击序列线节点后，把进度显示换成该节点。"""
        if not self._moves:
            return
        total = len(self._moves)
        index = max(0, min(index, total))
        self.set_state(False, False, index, total)

    def _on_line_clicked(self, index: int) -> None:
        self.preview(index)
        self.nodeClicked.emit(index)

    def set_message(self, text: str, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("error", "true" if error else "false")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    # ------------------------------------------------------------------ 输入
    def _parse_input(self):
        text = self.input_edit.text().strip()
        if not text:
            self.set_message("请输入旋转序列", error=True)
            return None
        try:
            return parse_algorithm(text)
        except ValueError as exc:
            self.set_message(f"无法解析：{exc}", error=True)
            return None

    def _update_order(self) -> None:
        self._breakpoints.clear()
        self._refresh_break_label()
        text = self.input_edit.text().strip()
        if not text:
            self._moves = None
            self._index = 0
            self._total = 0
            self.order_label.setText("阶：—")
            self.progress_label.setText("进度：—")
            self.line_view.set_labels([])
            self.line_view.set_breakpoints(set())
            self.set_message("")
            self._refresh_buttons()
            self.sequenceEdited.emit()
            return
        try:
            moves = parse_algorithm(text)
        except ValueError as exc:
            self._moves = None
            self._index = 0
            self._total = 0
            self.order_label.setText("阶：—")
            self.progress_label.setText("进度：—")
            self.line_view.set_labels([])
            self.line_view.set_breakpoints(set())
            self.set_message(f"无法解析：{exc}", error=True)
            self._refresh_buttons()
            self.sequenceEdited.emit()
            return
        self._moves = moves
        self._index = 0
        self._total = 0
        self.order_label.setText(f"阶：{sequence_order(moves)}")
        labels = ["起点"] + [move.notation for move in moves]
        self.line_view.set_labels(labels)
        self.line_view.set_breakpoints(set())
        self.line_view.set_current(0)
        self.progress_label.setText("进度：—")
        self.set_message("")
        self._refresh_buttons()
        self.sequenceEdited.emit()

    def _step_total(self) -> int:
        if self._total:
            return self._total
        return len(self._moves) if self._moves else 0

    def _current_step(self) -> int | None:
        total = self._step_total()
        if total <= 0:
            return None
        return max(0, min(self._index, total - 1))

    def _refresh_buttons(self) -> None:
        moves = self._moves or []
        total = self._total or len(moves)
        self.execute_btn.setEnabled(not self._running and bool(moves))
        self.pause_btn.setEnabled(self._running)
        self.pause_btn.setText("继续" if self._paused else "暂停")
        idle = not self._running or self._paused
        self.prev_btn.setEnabled(idle and self._index > 0)
        self.next_btn.setEnabled(idle and 0 <= self._index < total)
        self.breakpoint_btn.setEnabled(total > 0)
        self.finish_btn.setEnabled(total > 0)
        self.clear_btn.setEnabled(not self._running)

    def _refresh_break_label(self) -> None:
        if not self._breakpoints:
            self.break_label.setText("断点：—")
            return
        text = "、".join(str(index + 1) for index in sorted(self._breakpoints))
        self.break_label.setText(f"断点：{text}")

    def _toggle_breakpoint(self) -> None:
        index = self._current_step()
        if index is None:
            self.set_message("先输入或执行一段旋转序列", error=True)
            return
        if index in self._breakpoints:
            self._breakpoints.discard(index)
            self.set_message(f"已取消断点：第 {index + 1} 步")
        else:
            self._breakpoints.add(index)
            self.set_message(f"已设置断点：第 {index + 1} 步")
        self._refresh_break_label()
        self.line_view.set_breakpoints(self._breakpoints)

    def _apply_optimize(self) -> None:
        moves = self._parse_input()
        if moves is None:
            return
        optimized = optimize_algorithm(moves)
        text = " ".join(move.notation for move in optimized)
        self.input_edit.setText(text)
        if len(optimized) < len(moves):
            self.set_message(f"已优化：{len(moves)} 步 → {len(optimized)} 步")
        else:
            self.set_message(f"已是最短形式（{len(moves)} 步）")

    def _apply_inverse(self) -> None:
        moves = self._parse_input()
        if moves is None:
            return
        inverse = inverse_algorithm(moves)
        self.input_edit.setText(" ".join(move.notation for move in inverse))
        self.set_message(f"已生成逆序列（{len(inverse)} 步）")

    def _on_execute(self) -> None:
        moves = self._parse_input()
        if moves is not None:
            self.executeRequested.emit(moves)

    def _save(self) -> None:
        moves = self._parse_input()
        if moves is None:
            return
        self.saveRequested.emit(moves)
