"""空间记录窗口：旋转时间线、节点传送与分支选择。"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.history import CubeTimeline, HistoryNode
from ui.theme import current as current_theme

#: 时间线布局参数
ROW_HEIGHT = 34
LANE_WIDTH = 26
GRAPH_LEFT = 18
TOP_MARGIN = 20
BOTTOM_MARGIN = 20
NODE_RADIUS = 7


@dataclass
class _Row:
    node: HistoryNode
    lane: int
    row: int
    depth: int


class TimelineView(QWidget):
    """自绘的时间线：节点、分支车道、当前路径高亮。"""

    nodeClicked = Signal(object)
    nodeRightClicked = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self._timeline: CubeTimeline | None = None
        self._rows: list[_Row] = []
        self._row_by_node: dict[HistoryNode, _Row] = {}
        self._graph_width = GRAPH_LEFT
        self._hover_row = -1
        self._height = 160
        self.setMinimumSize(self._graph_width + 300, self._height)

    # ------------------------------------------------------------------ 数据
    def set_timeline(self, timeline: CubeTimeline | None) -> None:
        self._timeline = timeline
        self._rebuild_layout()
        self.update()

    def _rebuild_layout(self) -> None:
        self._rows = []
        self._row_by_node = {}
        max_lane = 0
        if self._timeline is not None:
            stack: list[tuple[HistoryNode, int, int]] = [
                (self._timeline.root, 0, 0)
            ]
            while stack:
                node, lane, depth = stack.pop()
                row = _Row(node, lane, len(self._rows), depth)
                self._rows.append(row)
                self._row_by_node[node] = row
                child_lanes = []
                for index, _child in enumerate(node.children):
                    if index == 0:
                        child_lanes.append(lane)
                    else:
                        max_lane += 1
                        child_lanes.append(max_lane)
                for child, child_lane in reversed(
                    list(zip(node.children, child_lanes))
                ):
                    stack.append((child, child_lane, depth + 1))

        count = len(self._rows)
        self._graph_width = GRAPH_LEFT + (max_lane + 1) * LANE_WIDTH + 10
        self._height = TOP_MARGIN + max(1, count - 1) * ROW_HEIGHT + BOTTOM_MARGIN
        self.setMinimumSize(self._graph_width + 300, self._height)
        self.updateGeometry()

    def current_y(self) -> int:
        row = self._row_by_node.get(self._timeline.current) if self._timeline else None
        if row is None:
            return 0
        return TOP_MARGIN + row.row * ROW_HEIGHT

    def _node_xy(self, row: _Row) -> tuple[float, float]:
        return GRAPH_LEFT + row.lane * LANE_WIDTH, TOP_MARGIN + row.row * ROW_HEIGHT

    def _row_at(self, y: float) -> int | None:
        if not self._rows:
            return None
        index = int((y - TOP_MARGIN + ROW_HEIGHT / 2) // ROW_HEIGHT)
        if 0 <= index < len(self._rows):
            return index
        return None

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = current_theme()
        painter.fillRect(self.rect(), QColor(theme.input_bg))

        if not self._rows or self._timeline is None:
            painter.setPen(QColor(theme.dim))
            painter.drawText(
                QRectF(0, 0, self.width(), self._height),
                Qt.AlignmentFlag.AlignCenter,
                "还没有记录",
            )
            return

        current_path = set(self._timeline.current.path())

        # 悬停行底色
        if 0 <= self._hover_row < len(self._rows):
            highlight = QColor(theme.selected_bg)
            highlight.setAlpha(90)
            y = TOP_MARGIN + self._hover_row * ROW_HEIGHT
            painter.fillRect(
                0, int(y - ROW_HEIGHT / 2), self.width(), ROW_HEIGHT, highlight
            )

        # 连线
        for row in self._rows:
            if row.node.parent is None:
                continue
            parent_row = self._row_by_node.get(row.node.parent)
            if parent_row is None:
                continue
            px, py = self._node_xy(parent_row)
            cx, cy = self._node_xy(row)
            on_path = row.node in current_path and row.node.parent in current_path
            edge = QColor(theme.accent_strong if on_path else theme.dim)
            if not on_path:
                edge.setAlpha(150)
            pen = QPen(edge)
            pen.setWidth(3 if on_path else 1)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            if parent_row.lane == row.lane:
                painter.drawLine(QPointF(px, py), QPointF(cx, cy))
            else:
                elbow_y = py + ROW_HEIGHT * 0.45
                path = QPainterPath(QPointF(px, py))
                path.lineTo(px, elbow_y)
                path.lineTo(cx, elbow_y)
                path.lineTo(cx, cy)
                painter.drawPath(path)

        # 节点与文字
        notation_font = QFont(painter.font())
        notation_font.setBold(True)
        detail_font = QFont(painter.font())
        if notation_font.pointSize() > 8:
            detail_font.setPointSize(notation_font.pointSize() - 1)

        for row in self._rows:
            node = row.node
            x, y = self._node_xy(row)
            is_current = node is self._timeline.current
            on_path = node in current_path
            if is_current:
                fill = QColor(theme.accent_strong)
                border = QColor(theme.title)
            elif on_path:
                fill = QColor(theme.accent)
                border = QColor(theme.accent_strong)
            else:
                fill = QColor(theme.panel_bg)
                border = QColor(theme.border_soft)
            pen = QPen(border)
            pen.setWidth(2 if is_current else 1)
            painter.setPen(pen)
            painter.setBrush(fill)
            radius = NODE_RADIUS + 1 if is_current else NODE_RADIUS
            painter.drawEllipse(QPointF(x, y), radius, radius)

            has_breakpoint = node.index in self._timeline.breakpoints
            if has_breakpoint:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(theme.error))
                painter.drawEllipse(QPointF(x + radius + 3, y - radius + 1), 3.0, 3.0)

            text_x = self._graph_width + 12
            painter.setFont(notation_font)
            metrics = painter.fontMetrics()
            baseline = int(y + (metrics.ascent() - metrics.descent()) / 2)
            painter.setPen(
                QColor(theme.accent if is_current or on_path else theme.label)
            )
            painter.drawText(text_x, baseline, node.notation)

            painter.setFont(detail_font)
            painter.setPen(QColor(theme.dim))
            detail_x = text_x + 56
            painter.drawText(detail_x, baseline, f"第 {row.depth} 步")

            if len(node.children) > 1:
                painter.setPen(QColor(theme.accent_strong))
                painter.drawText(
                    detail_x + 78,
                    baseline,
                    f"分叉 ×{len(node.children)}",
                )
            if is_current:
                painter.setPen(QColor(theme.accent))
                painter.drawText(detail_x + 158, baseline, "当前位置")
            if has_breakpoint:
                painter.setPen(QColor(theme.error))
                painter.drawText(detail_x + 238, baseline, "断点")

    # ------------------------------------------------------------------ 交互
    def mouseMoveEvent(self, event) -> None:
        index = self._row_at(event.position().y())
        if index != self._hover_row:
            self._hover_row = -1 if index is None else index
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if index is not None
                else Qt.CursorShape.ArrowCursor
            )
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_row != -1:
            self._hover_row = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        index = self._row_at(event.position().y())
        if index is not None:
            if event.button() == Qt.MouseButton.LeftButton:
                self.nodeClicked.emit(self._rows[index].node)
                return
            if event.button() == Qt.MouseButton.RightButton:
                self.nodeRightClicked.emit(self._rows[index].node)
                return
        super().mousePressEvent(event)


class TimelinePanel(QDialog):
    """一个空间的时间线窗口（非模态）。"""

    teleportRequested = Signal(object)
    clearRequested = Signal()
    saveRequested = Signal()
    deleteRequested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("记录")
        self.resize(440, 680)
        self.setModal(False)
        self._view = None
        self._space_name = ""
        self._autoplay = QTimer(self)
        self._autoplay.setInterval(700)
        self._autoplay.timeout.connect(self._autoplay_tick)
        self._autoplay_on = False
        self._hit_breakpoints: set[int] = set()
        self._paused_at_breakpoint = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        self.header = QLabel("记录（0 步）")
        self.header.setObjectName("order")
        layout.addWidget(self.header)

        branch_row = QHBoxLayout()
        branch_row.setSpacing(6)
        branch_row.addWidget(QLabel("当前分支"))
        self.branch_combo = QComboBox()
        self.branch_combo.activated.connect(self._on_branch_selected)
        branch_row.addWidget(self.branch_combo, 1)
        layout.addLayout(branch_row)

        step_row = QHBoxLayout()
        step_row.setSpacing(6)
        self.prev_btn = QPushButton("上一步")
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.next_btn = QPushButton("下一步")
        self.next_btn.clicked.connect(lambda: self._step(1))
        self.breakpoint_btn = QPushButton("断点")
        self.breakpoint_btn.setCheckable(True)
        self.breakpoint_btn.setToolTip("给当前节点设置 / 取消断点")
        self.breakpoint_btn.clicked.connect(self._toggle_breakpoint)
        self.play_btn = QPushButton("自动播放")
        self.play_btn.setToolTip("沿当前分支逐节点前进，遇到断点暂停")
        self.play_btn.clicked.connect(self._toggle_autoplay)
        for button in (
            self.prev_btn,
            self.next_btn,
            self.breakpoint_btn,
            self.play_btn,
        ):
            step_row.addWidget(button)
        layout.addLayout(step_row)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(TimelineView())
        layout.addWidget(self.scroll, 1)
        self.timeline_view = self.scroll.widget()
        self.timeline_view.nodeClicked.connect(self._on_node_clicked)
        self.timeline_view.nodeRightClicked.connect(self._confirm_delete)

        hint = QLabel(
            "左键节点传送；右键节点删除该分支；回到旧节点后继续转动会自动新建"
            "分支。断点会在自动播放时暂停。下拉框列出所有分支末端。"
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        self.message = QLabel("")
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        button_row = QHBoxLayout()
        button_row.setSpacing(6)
        self.clear_btn = QPushButton("清空记录")
        self.clear_btn.clicked.connect(lambda: self.clearRequested.emit())
        self.save_btn = QPushButton("保存记录到列表")
        self.save_btn.clicked.connect(lambda: self.saveRequested.emit())
        button_row.addWidget(self.clear_btn)
        button_row.addWidget(self.save_btn)
        layout.addLayout(button_row)

    # ------------------------------------------------------------------ 绑定
    @property
    def view(self):
        return self._view

    @property
    def space_name(self) -> str:
        return self._space_name

    def set_view(self, view, space_name: str = "") -> None:
        """切换到指定空间的时间线；view 为 None 时清空显示。"""
        if self._view is view:
            self._space_name = space_name
            self.refresh()
            return
        self._stop_autoplay()
        self._hit_breakpoints.clear()
        self._paused_at_breakpoint = False
        if self._view is not None:
            try:
                self._view.historyChanged.disconnect(self.refresh)
            except (RuntimeError, TypeError):
                pass
        self._view = view
        self._space_name = space_name
        if view is not None:
            view.historyChanged.connect(self.refresh)
        self.set_message("")
        self.refresh()

    def refresh(self) -> None:
        """按空间当前的时间线刷新标题、下拉框和画布。"""
        if self._view is None:
            self._stop_autoplay()
            self.setWindowTitle("记录")
            self.header.setText("记录（0 步）")
            self.branch_combo.clear()
            self.branch_combo.setEnabled(False)
            self.timeline_view.set_timeline(None)
            self._refresh_step_buttons()
            return

        timeline = self._view.timeline()
        leaves = [leaf for leaf in timeline.leaves() if leaf is not timeline.root]
        steps = timeline.node_count - 1
        branch_count = max(1, len(leaves)) if steps else 0
        name = self._space_name or "空间"
        self.setWindowTitle(f"记录 · 空间 {name}")
        stopped = not getattr(self._view, "record_enabled", True)
        header = f"记录（{steps} 步 · {branch_count} 条分支）"
        if stopped:
            header += " · 已停止记录"
        self.header.setText(header)
        self.timeline_view.set_timeline(timeline)
        self._refresh_branches(timeline, leaves)
        self._refresh_step_buttons()
        QTimer.singleShot(0, self._scroll_to_current)

    def _refresh_branches(
        self, timeline: CubeTimeline, leaves: list[HistoryNode]
    ) -> None:
        current = timeline.current
        self.branch_combo.blockSignals(True)
        self.branch_combo.clear()
        if not leaves:
            self.branch_combo.addItem("（还没有记录）", None)
            self.branch_combo.setEnabled(False)
            self.branch_combo.blockSignals(False)
            return
        self.branch_combo.setEnabled(True)

        containing = [
            leaf for leaf in leaves if current in set(leaf.path())
        ]
        placeholder = len(containing) != 1
        if placeholder:
            self.branch_combo.addItem("（当前位置是分叉点，请选择分支）", None)
        offset = 1 if placeholder else 0
        selected = 0
        for index, leaf in enumerate(leaves):
            label = self._branch_label(index, leaf)
            self.branch_combo.addItem(label, leaf)
            if not placeholder and leaf is containing[0]:
                selected = index + offset
        self.branch_combo.setCurrentIndex(selected)
        self.branch_combo.blockSignals(False)

    # ------------------------------------------------------------------ 步进
    def _on_node_clicked(self, node: HistoryNode) -> None:
        self._stop_autoplay()
        self._paused_at_breakpoint = False
        self.teleportRequested.emit(node)

    def _selected_leaf(self) -> HistoryNode | None:
        data = self.branch_combo.currentData()
        return data if isinstance(data, HistoryNode) else None

    def _next_node(self) -> HistoryNode | None:
        if self._view is None:
            return None
        timeline = self._view.timeline()
        current = timeline.current
        leaf = self._selected_leaf()
        if leaf is not None and current in leaf.path():
            path = leaf.path()
            index = path.index(current)
            if index + 1 < len(path):
                return path[index + 1]
            return None
        if current.children:
            return current.children[0]
        return None

    def _prev_node(self) -> HistoryNode | None:
        if self._view is None:
            return None
        return self._view.timeline().current.parent

    def _step(self, delta: int) -> None:
        self._stop_autoplay()
        self._paused_at_breakpoint = False
        node = self._prev_node() if delta < 0 else self._next_node()
        if node is not None:
            self.teleportRequested.emit(node)
        else:
            self.set_message("已经到达分支端点", error=True)

    def _refresh_step_buttons(self) -> None:
        has_view = self._view is not None
        self.prev_btn.setEnabled(has_view and self._prev_node() is not None)
        self.next_btn.setEnabled(has_view and self._next_node() is not None)
        self.play_btn.setEnabled(has_view and self._next_node() is not None)
        self.play_btn.setText("暂停播放" if self._autoplay_on else "自动播放")
        if not has_view:
            self.breakpoint_btn.setEnabled(False)
            self.breakpoint_btn.setChecked(False)
            return
        timeline = self._view.timeline()
        current = timeline.current
        can_break = current.parent is not None
        self.breakpoint_btn.setEnabled(can_break)
        self.breakpoint_btn.setChecked(
            can_break and current.index in timeline.breakpoints
        )

    def _toggle_breakpoint(self) -> None:
        if self._view is None:
            return
        timeline = self._view.timeline()
        node = timeline.current
        if node.parent is None:
            self.set_message("起点不能设置断点", error=True)
            return
        if node.index in timeline.breakpoints:
            timeline.breakpoints.discard(node.index)
            self.set_message(f"已取消断点：第 {node.depth} 步")
        else:
            timeline.breakpoints.add(node.index)
            self.set_message(f"已设置断点：第 {node.depth} 步")
        self.refresh()

    # ------------------------------------------------------------------ 自动播放
    def _toggle_autoplay(self) -> None:
        if self._autoplay_on:
            self._stop_autoplay()
            return
        if self._view is None:
            return
        if not self._paused_at_breakpoint:
            self._hit_breakpoints.clear()
        self._paused_at_breakpoint = False
        if self._next_node() is None:
            self.set_message("已经在当前分支末端", error=True)
            return
        self._autoplay_on = True
        self._autoplay.start()
        self._refresh_step_buttons()
        self._autoplay_tick()

    def _stop_autoplay(self) -> None:
        self._autoplay.stop()
        if self._autoplay_on:
            self._autoplay_on = False
        if hasattr(self, "play_btn"):
            self.play_btn.setText("自动播放")
            self.play_btn.setEnabled(
                self._view is not None and self._next_node() is not None
            )

    def _autoplay_tick(self) -> None:
        if self._view is None or not self._autoplay_on:
            self._stop_autoplay()
            return
        node = self._next_node()
        if node is None:
            self._stop_autoplay()
            self.set_message("自动播放完成")
            return
        self.teleportRequested.emit(node)
        timeline = self._view.timeline()
        if (
            node.index in timeline.breakpoints
            and node.index not in self._hit_breakpoints
        ):
            self._hit_breakpoints.add(node.index)
            self._paused_at_breakpoint = True
            self._stop_autoplay()
            self.set_message(f"已到达断点（第 {node.depth} 步）")

    # ------------------------------------------------------------------ 删除
    def _confirm_delete(self, node: HistoryNode) -> None:
        if self._view is None:
            return
        if node.parent is None:
            self.set_message("起点不能删除", error=True)
            return
        count = self._view.timeline().subtree_size(node)
        answer = QMessageBox.question(
            self,
            "删除分支",
            f"删除从「{node.notation}」开始的 {count} 个节点及其后续分支？",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._stop_autoplay()
            self.deleteRequested.emit(node)

    @staticmethod
    def _branch_label(index: int, leaf: HistoryNode) -> str:
        moves = leaf.moves()
        text = " ".join(move.notation for move in moves)
        if len(moves) > 7:
            head = " ".join(move.notation for move in moves[:4])
            tail = " ".join(move.notation for move in moves[-2:])
            text = f"{head} … {tail}"
        return f"分支 {index + 1} · {len(moves)} 步 · {text}"

    def _scroll_to_current(self) -> None:
        y = self.timeline_view.current_y()
        self.scroll.ensureVisible(0, y, 0, ROW_HEIGHT)

    def _on_branch_selected(self, index: int) -> None:
        node = self.branch_combo.itemData(index)
        if node is not None:
            self._stop_autoplay()
            self._paused_at_breakpoint = False
            self.teleportRequested.emit(node)

    def set_message(self, text: str, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("error", "true" if error else "false")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
