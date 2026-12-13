"""搜索树窗口：可视化 Kociemba Phase 1 / Phase 2 的 DFS 搜索过程。

后台线程运行带追踪的快速首解搜索，节点分批推送后用定时器逐帧「生长」，
可以暂停 / 继续；超节点上限的搜索只累计统计，不绘制。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from core.moves import apply_move
from core.solver import (
    INDEX_TO_MOVE,
    STATUS_DEAD,
    STATUS_EXPANDED,
    STATUS_GOAL,
    STATUS_PRUNED,
    STATUS_ROOT,
    SolverError,
    TraceBatch,
    TraceGroupSnapshot,
    TraceNode,
    TraceResult,
    TraceSolution,
    TraceStats,
    init_tables,
    node_move_path,
    relative_cube,
    trace_solve,
    transition_moves,
)
from ui.theme import current as current_theme

#: 节点状态的中文名
_STATUS_NAMES = {
    STATUS_ROOT: "起点",
    STATUS_EXPANDED: "已展开",
    STATUS_DEAD: "死路（深度用完仍未达标）",
    STATUS_PRUNED: "被剪枝（启发值 ≥ 剩余深度）",
    STATUS_GOAL: "达标",
}

#: 画布配色（部分跟随主题，部分用固定色保证结构清晰）
_NODE_COLOR = "#6FA8F5"
_GOAL_COLOR = "#6FCF97"


class _GroupModel:
    """界面层保存的一棵搜索树：只装已经「生长」出来的节点。"""

    def __init__(self, snapshot: TraceGroupSnapshot) -> None:
        self.index = snapshot.index
        self.phase = snapshot.phase
        self.depth = snapshot.depth
        self.nodes: list[TraceNode] = []
        self.visited = snapshot.visited
        self.pruned = snapshot.pruned
        self.recorded_total = snapshot.recorded
        self.truncated = snapshot.truncated
        self.solved = False

    def update(self, snapshot: TraceGroupSnapshot) -> None:
        self.visited = snapshot.visited
        self.pruned = snapshot.pruned
        self.recorded_total = snapshot.recorded
        self.truncated = snapshot.truncated

    @property
    def title(self) -> str:
        return f"Phase {self.phase} · 深度 {self.depth}"

    def combo_text(self) -> str:
        return self.title + ("（成功）" if self.solved else "")


@dataclass(frozen=True)
class _PlayStep:
    """播放列表中的一步：某个组里的节点 + 从搜索起点开始的完整走法。"""

    group_index: int
    node: TraceNode
    path: tuple[int, ...]


class SearchTreeCanvas(QWidget):
    """自绘搜索树：拖拽平移、滚轮缩放、悬停提示、点击选中。"""

    nodeSelected = Signal(object)

    ROW_HEIGHT = 44.0
    LEAF_WIDTH = 14.0
    PRUNE_WIDTH = 5.0
    NODE_RADIUS = 3.4
    ROOT_RADIUS = 6.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(480, 340)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._group: _GroupModel | None = None
        self._solution: TraceSolution | None = None
        self._positions: dict[int, QPointF] = {}
        self._bbox = QRectF()
        self._scale = 1.0
        self._origin = QPointF(-40.0, -100.0)
        self._selected: TraceNode | None = None
        self._hover: TraceNode | None = None
        #: 播放/单步时的当前节点（青色高亮）
        self._current_node: TraceNode | None = None
        #: 设置了断点的节点下标（在当前迭代树内）
        self._breakpoints: set[int] = set()
        self._press: QPointF | None = None
        self._last_mouse: QPointF | None = None
        self._panning = False
        #: 树还在生长时把根节点固定在屏幕左上角，避免树长大跑出视野
        self.follow_root = False
        #: 是否绘制剪枝候选（红色小点）
        self.show_pruned = True

    # ------------------------------------------------------------------ 数据
    @property
    def group(self) -> _GroupModel | None:
        return self._group

    def set_group(self, group: _GroupModel | None, fit: bool = False) -> None:
        self._group = group
        self._selected = None
        self._hover = None
        self._current_node = None
        self._breakpoints = set()
        self._recompute()
        if fit and group is not None:
            self.auto_view()
        else:
            self.reset_view()
        self.update()
        self.nodeSelected.emit(None)

    def set_solution(self, solution: TraceSolution | None) -> None:
        self._solution = solution
        self.update()

    def refresh(self) -> None:
        self._recompute()
        if self.follow_root and self._positions:
            root = self._root_scene()
            self._origin = QPointF(
                root.x() - 90.0 / self._scale,
                root.y() - 110.0 / self._scale,
            )
        self.update()

    def set_breakpoints(self, indices: set[int]) -> None:
        """设置当前树里需要标红点的节点下标。"""
        if indices != self._breakpoints:
            self._breakpoints = set(indices)
            self.update()

    def set_show_pruned(self, show: bool) -> None:
        self.show_pruned = bool(show)
        self._recompute()
        self.update()

    def set_current_node(
        self, node: TraceNode | None, center: bool = False
    ) -> None:
        """设置播放/单步的当前节点；center=True 时把它滚动到视野中央。"""
        previous = self._current_node
        self._current_node = node
        if not self.show_pruned and (
            (node is not None and node.status == STATUS_PRUNED)
            or (previous is not None and previous.status == STATUS_PRUNED)
        ):
            self._recompute()
        if node is not None and center:
            position = self._positions.get(node.index)
            if position is not None:
                screen = self._to_screen(position)
                margin = 60
                if not (
                    margin < screen.x() < self.width() - margin
                    and margin < screen.y() < self.height() - margin
                ):
                    self._origin = QPointF(
                        position.x() - self.width() / 2.0 / self._scale,
                        position.y() - self.height() / 2.0 / self._scale,
                    )
        self.update()

    def _visible_nodes(self) -> list[TraceNode]:
        group = self._group
        if group is None:
            return []
        if self.show_pruned:
            return group.nodes
        return [
            node
            for node in group.nodes
            if node.status != STATUS_PRUNED or node is self._current_node
        ]

    # ------------------------------------------------------------------ 布局
    def _recompute(self) -> None:
        self._positions = {}
        self._bbox = QRectF()
        group = self._group
        visible = self._visible_nodes()
        if group is None or not visible:
            return

        children: dict[int, list[int]] = {}
        for node in visible:
            if node.parent is not None:
                children.setdefault(node.parent, []).append(node.index)

        nodes = {node.index: node for node in visible}
        xs: dict[int, float] = {}
        next_slot = [0.0]

        def walk(index: int) -> float:
            kids = children.get(index, [])
            if not kids:
                node = nodes[index]
                x = next_slot[0]
                next_slot[0] += (
                    self.PRUNE_WIDTH
                    if node.status == STATUS_PRUNED
                    else self.LEAF_WIDTH
                )
            else:
                # 父节点对齐到第一个子节点：避免被巨大的子树撑到中间，
                # 解法路径也不会出现横跨整棵树的超长边。
                x = walk(kids[0])
                for kid in kids[1:]:
                    walk(kid)
            xs[index] = x
            return x

        walk(visible[0].index)
        for node in visible:  # 兜底：理论上不会出现孤立节点
            if node.index not in xs:
                xs[node.index] = next_slot[0]
                next_slot[0] += self.LEAF_WIDTH

        self._positions = {
            node.index: QPointF(
                xs[node.index], node.depth * self.ROW_HEIGHT
            )
            for node in visible
        }
        x_values = [p.x() for p in self._positions.values()]
        y_values = [p.y() for p in self._positions.values()]
        self._bbox = QRectF(
            min(x_values),
            min(y_values),
            max(max(x_values) - min(x_values), 1.0),
            max(max(y_values) - min(y_values), 1.0),
        )

    def _root_scene(self) -> QPointF:
        if self._group is not None and self._group.nodes:
            root = self._group.nodes[0]
            point = self._positions.get(root.index)
            if point is not None:
                return point
        return QPointF(0.0, 0.0)

    def reset_view(self) -> None:
        """把根节点放到左上角附近，保持 1:1 缩放。"""
        self.follow_root = False
        self._scale = 1.0
        root = self._root_scene()
        self._origin = QPointF(root.x() - 90.0, root.y() - 110.0)
        self.update()

    def auto_view(self) -> None:
        """树比窗口小就整个铺满，否则从根节点开始浏览。"""
        if not self._positions:
            self.reset_view()
            return
        if (
            self._bbox.width() <= self.width() * 0.85
            and self._bbox.height() <= max(self.height() - 110, 60) * 0.85
        ):
            self.fit_to_view()
        else:
            self.reset_view()

    def fit_to_view(self) -> None:
        if not self._positions:
            return
        self.follow_root = False
        bbox = self._bbox
        width = max(bbox.width(), 1.0)
        height = max(bbox.height(), 1.0)
        avail_w = max(self.width() - 120, 80)
        avail_h = max(self.height() - 140, 80)
        scale = min(avail_w / width, avail_h / height, 2.0)
        scale = max(scale, 0.01)
        self._scale = scale
        screen_w = width * scale
        screen_h = height * scale
        self._origin = QPointF(
            bbox.left() - (self.width() - screen_w) / 2.0 / scale,
            bbox.top() - (self.height() - screen_h) / 2.0 / scale,
        )
        self.update()

    def zoom_by(self, factor: float, center: QPointF | None = None) -> None:
        self.follow_root = False
        if center is None:
            center = QPointF(self.width() / 2.0, self.height() / 2.0)
        scene = self._to_scene(center)
        scale = min(max(self._scale * factor, 0.01), 4.0)
        self._origin = QPointF(
            scene.x() - center.x() / scale,
            scene.y() - center.y() / scale,
        )
        self._scale = scale
        self.update()

    def _to_screen(self, point: QPointF) -> QPointF:
        return QPointF(
            (point.x() - self._origin.x()) * self._scale,
            (point.y() - self._origin.y()) * self._scale,
        )

    def _to_scene(self, point: QPointF) -> QPointF:
        return QPointF(
            self._origin.x() + point.x() / self._scale,
            self._origin.y() + point.y() / self._scale,
        )

    # ------------------------------------------------------------------ 路径
    def _path_info(self) -> tuple[set[int], set[int]]:
        """返回当前树里属于解法的节点集合和边（子节点下标）集合。"""
        solution = self._solution
        group = self._group
        if solution is None or group is None:
            return set(), set()
        if group.index == solution.p1_group:
            ids = solution.p1_nodes
        elif group.index == solution.p2_group:
            ids = solution.p2_nodes
        else:
            return set(), set()
        path_ids = set(ids)
        by_index = {node.index: node for node in group.nodes}
        edges = {
            index
            for index in path_ids
            if by_index.get(index) is not None
            and by_index[index].parent is not None
        }
        return path_ids, edges

    def path_moves(self, node: TraceNode | None) -> list[str]:
        if node is None or self._group is None:
            return []
        by_index = {item.index: item for item in self._group.nodes}
        moves: list[str] = []
        current: TraceNode | None = node
        guard = 0
        while current is not None and guard < 64:
            if current.move is not None:
                moves.append(INDEX_TO_MOVE[current.move].notation)
            current = by_index.get(current.parent) if current.parent is not None else None
            guard += 1
        moves.reverse()
        return moves

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        theme = current_theme()
        painter.fillRect(self.rect(), QColor(theme.input_bg))

        group = self._group
        visible = self._visible_nodes()
        if group is None or not visible:
            painter.setPen(QColor(theme.dim))
            painter.setFont(QFont("", 11))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "点「搜索当前魔方」开始",
            )
            self._draw_header(painter, theme)
            return

        screen = {
            index: self._to_screen(point)
            for index, point in self._positions.items()
        }
        path_ids, path_edges = self._path_info()

        # --- 边 ---
        for node in visible:
            if node.parent is None:
                continue
            start = screen.get(node.parent)
            end = screen.get(node.index)
            if start is None or end is None:
                continue
            if node.index in path_edges:
                pen = QPen(QColor(theme.accent))
                pen.setWidthF(2.2)
            elif node.status == STATUS_PRUNED:
                color = QColor(theme.error)
                color.setAlpha(110)
                pen = QPen(color)
                pen.setWidthF(1.0)
            else:
                pen = QPen(QColor(theme.border_soft))
                pen.setWidthF(1.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLine(start, end)

        # --- 边上的走法文字 ---
        if self._scale >= 0.75 and len(visible) <= 900:
            self._draw_edge_labels(
                painter, visible, screen, path_edges, theme
            )

        # --- 节点 ---
        for node in visible:
            point = screen.get(node.index)
            if point is None:
                continue
            self._draw_node(
                painter,
                node,
                point,
                node.index in path_ids,
                node is self._selected,
                node is self._hover,
                node is self._current_node,
                theme,
            )

        self._draw_header(painter, theme)
        self._draw_legend(painter, theme)

    def _node_radius(self, node: TraceNode) -> float:
        factor = min(max(self._scale * 1.2, 0.45), 1.0)
        if node.status == STATUS_PRUNED:
            return max(2.2 * factor, 1.1)
        if node.status in (STATUS_ROOT, STATUS_GOAL):
            return max(self.ROOT_RADIUS * factor, 2.2)
        return max(self.NODE_RADIUS * factor, 1.8)

    def _draw_node(
        self, painter, node, point, on_path, selected, hovered, current, theme
    ) -> None:
        radius = self._node_radius(node)
        if node.status == STATUS_PRUNED:
            color = QColor(theme.error)
            color.setAlpha(160)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(point, radius, radius)
        elif node.status == STATUS_DEAD:
            pen = QPen(QColor(theme.disabled))
            pen.setWidthF(1.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(point, radius, radius)
        else:
            if node.status == STATUS_GOAL:
                color = QColor(_GOAL_COLOR)
            elif node.status == STATUS_ROOT:
                color = QColor(theme.accent)
            else:
                color = QColor(_NODE_COLOR)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(point, radius, radius)

        if on_path:
            pen = QPen(QColor(theme.accent))
            pen.setWidthF(1.8)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(point, radius + 2.2, radius + 2.2)
        if hovered and not selected:
            pen = QPen(QColor(theme.title))
            pen.setWidthF(1.0)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(point, radius + 3.0, radius + 3.0)
        if selected:
            pen = QPen(QColor("#FFFFFF"))
            pen.setWidthF(1.8)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(point, radius + 3.0, radius + 3.0)
        if current:
            pen = QPen(QColor("#4CC9F0"))
            pen.setWidthF(2.4)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(point, radius + 4.4, radius + 4.4)
        if node.index in self._breakpoints:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.error))
            painter.drawEllipse(
                QPointF(point.x() + radius + 3.0, point.y() - radius - 3.0),
                2.8,
                2.8,
            )

    def _draw_edge_labels(self, painter, nodes, screen, path_edges, theme) -> None:
        painter.setFont(QFont("", 7))
        for node in nodes:
            if node.parent is None or node.move is None:
                continue
            if node.status == STATUS_PRUNED:
                continue
            is_path = node.index in path_edges
            if not is_path and not (
                self._scale >= 0.9 and len(nodes) <= 420
            ):
                continue
            start = screen.get(node.parent)
            end = screen.get(node.index)
            if start is None or end is None:
                continue
            text = INDEX_TO_MOVE[node.move].notation
            point = QPointF(
                (start.x() + end.x()) / 2.0,
                (start.y() + end.y()) / 2.0 - 3.0,
            )
            painter.setPen(QColor(theme.accent) if is_path else QColor(theme.dim))
            painter.drawText(point, text)

    def _draw_header(self, painter, theme) -> None:
        strip = QColor(theme.panel_bg)
        strip.setAlpha(215)
        painter.fillRect(0, 0, self.width(), 50, strip)
        title_font = QFont("", 10)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(theme.title))
        group = self._group
        if group is None:
            text = "搜索树"
        else:
            visible = len(self._visible_nodes())
            text = (
                f"{group.title} · 访问 {group.visited:,} · "
                f"剪枝 {group.pruned:,} · 绘制 "
                f"{len(group.nodes):,}/{group.recorded_total:,}"
            )
            if visible != len(group.nodes):
                text += f" · 当前显示 {visible:,}"
            if group.truncated:
                text += " · 已达节点上限（后续只统计）"
        painter.drawText(14, 20, text)

        painter.setFont(QFont("", 8))
        painter.setPen(QColor(theme.dim))
        painter.drawText(
            14,
            38,
            "快速首解搜索：红色小点是剪枝候选，灰色空心是死路，金色是最终解法路径",
        )

    def _draw_legend(self, painter, theme) -> None:
        items = (
            (theme.accent, "起点"),
            (_NODE_COLOR, "普通"),
            (theme.disabled, "死路"),
            (theme.error, "剪枝"),
            (_GOAL_COLOR, "目标"),
            (theme.accent, "解法路径"),
            (theme.error, "断点"),
        )
        painter.setFont(QFont("", 8))
        metrics = QFontMetrics(painter.font())
        width = 30 + sum(metrics.horizontalAdvance(label) + 30 for _, label in items)
        height = 22
        bar = QColor(theme.panel_bg)
        bar.setAlpha(205)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bar)
        painter.drawRoundedRect(8, self.height() - height - 6, width, height, 4, 4)

        x = 18
        y = self.height() - 12
        for color, label in items:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(x, y - 3), 3.2, 3.2)
            painter.setPen(QColor(theme.dim))
            painter.drawText(x + 7, y, label)
            x += metrics.horizontalAdvance(label) + 30

    # ------------------------------------------------------------------ 交互
    def _hit(self, position: QPointF) -> TraceNode | None:
        group = self._group
        if group is None:
            return None
        best: TraceNode | None = None
        best_distance = 14.0 ** 2
        for node in reversed(self._visible_nodes()):
            point = self._positions.get(node.index)
            if point is None:
                continue
            screen = self._to_screen(point)
            dx = screen.x() - position.x()
            dy = screen.y() - position.y()
            distance = dx * dx + dy * dy
            if distance <= best_distance:
                best = node
                best_distance = distance
        return best

    def _tooltip(self, node: TraceNode) -> str:
        group = self._group
        phase = group.phase if group is not None else 1
        path = self.path_moves(node)
        status = _STATUS_NAMES.get(node.status, node.status)
        lines = [
            f"走法：{' '.join(path) if path else '起点'}",
            f"深度 {node.depth} · {status}",
            f"启发值 {node.heuristic}",
            _coords_text(phase, node.coords),
        ]
        return "\n".join(lines)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position()
            self._last_mouse = self._press
            self._panning = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        position = event.position()
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if not self._panning:
                dx = abs(position.x() - self._press.x())
                dy = abs(position.y() - self._press.y())
                if dx + dy > 3:
                    self._panning = True
                    self.follow_root = False
            if self._panning and self._last_mouse is not None:
                dx = position.x() - self._last_mouse.x()
                dy = position.y() - self._last_mouse.y()
                self._origin = QPointF(
                    self._origin.x() - dx / self._scale,
                    self._origin.y() - dy / self._scale,
                )
                self._last_mouse = position
                self.update()
        else:
            self._update_hover(position)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._panning:
                node = self._hit(event.position())
                self._selected = node
                self.nodeSelected.emit(node)
                self.update()
            self._press = None
            self._last_mouse = None
            self._panning = False
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.zoom_by(1.15 ** (delta / 120.0), event.position())
        event.accept()

    def leaveEvent(self, event) -> None:
        self._hover = None
        QToolTip.hideText()
        self.update()
        super().leaveEvent(event)

    def _update_hover(self, position: QPointF) -> None:
        node = self._hit(position)
        if node is self._hover:
            return
        self._hover = node
        if node is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(
                self.mapToGlobal(position.toPoint()), self._tooltip(node), self
            )
        self.update()


def _coords_text(phase: int, coords: tuple[int, ...]) -> str:
    if phase == 1:
        twist, flip, slice_ = coords
        return f"坐标 twist={twist} flip={flip} slice={slice_}"
    corners, ud_edges, slice_sorted = coords
    return (
        f"坐标 corners={corners} ud_edges={ud_edges} "
        f"slice_sorted={slice_sorted}"
    )


class _TraceWorker(QThread):
    """后台运行带追踪的快速搜索，节点分批推送到界面。"""

    batch = Signal(object)
    completed = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, colors, node_limit: int, parent=None) -> None:
        super().__init__(parent)
        self._colors = list(colors)
        self._node_limit = int(node_limit)

    def run(self) -> None:
        try:
            cube = relative_cube(self._colors)
            init_tables(progress=self.progress.emit)
            result = trace_solve(
                cube,
                node_limit=self._node_limit,
                emit=self.batch.emit,
            )
        except SolverError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # 追踪内部错误也要反馈到界面
            self.failed.emit(f"搜索失败：{exc}")
        else:
            self.completed.emit(result)


class SearchTreePanel(QDialog):
    """非模态搜索树窗口；搜索动作交给主窗口提供当前魔方颜色。"""

    searchRequested = Signal()
    #: 让主窗口把被搜索的空间设为主空间
    activateSpaceRequested = Signal(object)
    #: 把某个节点对应的 54 个贴纸颜色展示到主空间
    stateRequested = Signal(object)
    #: 按顺序播放一组旋转（原始移动下标 0~17）
    movesRequested = Signal(object)

    #: (显示名, 每帧揭示的节点数)
    SPEEDS = (("慢", 25), ("中", 100), ("快", 400), ("立即", 100000))
    #: (显示名, 每步间隔毫秒)
    PLAY_SPEEDS = (("慢", 1000), ("中", 600), ("快", 300))

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("搜索树")
        self.setModal(False)
        self.resize(1160, 850)

        self._groups: dict[int, _GroupModel] = {}
        self._queue: deque[tuple[int, TraceNode]] = deque()
        self._worker: _TraceWorker | None = None
        self._search_done = False
        self._paused = False
        self._solution: TraceSolution | None = None
        self._result: TraceResult | None = None
        self._stats = TraceStats()
        self._updating_combo = False
        self._space_name = ""
        self._playback_done = True
        self._search_colors: list = []
        self._search_card = None
        self._playlist: list[_PlayStep] = []
        self._play_index = -1
        self._playing = False
        #: 断点：播放列表下标集合
        self._breakpoints: set[int] = set()
        self._hit_breakpoints: set[int] = set()
        #: 只有刚刚点「暂停」时才允许从当前位置继续；单步/点节点后从根开始
        self._play_resumable = False

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._play_tick)

        self._play_timer = QTimer(self)
        self._play_timer.setInterval(600)
        self._play_timer.timeout.connect(self._on_play_tick)

        self._build_ui()
        self._clear_results()

    # ------------------------------------------------------------------ 界面
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.state_label = QLabel("主空间：—")
        self.state_label.setObjectName("hint")
        top.addWidget(self.state_label, 1)
        self.search_btn = QPushButton("搜索当前魔方")
        self.search_btn.setObjectName("primaryButton")
        self.search_btn.clicked.connect(self.searchRequested.emit)
        top.addWidget(self.search_btn)
        layout.addLayout(top)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(QLabel("搜索树"))
        self.group_combo = QComboBox()
        self.group_combo.setMinimumWidth(220)
        self.group_combo.currentIndexChanged.connect(self._on_group_changed)
        controls.addWidget(self.group_combo, 1)
        controls.addWidget(QLabel("节点上限"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(200, 10000)
        self.limit_spin.setSingleStep(200)
        self.limit_spin.setValue(2000)
        self.limit_spin.setToolTip("每棵迭代树的节点上限，超出后只统计不绘制")
        controls.addWidget(self.limit_spin)
        controls.addWidget(QLabel("生长速度"))
        self.speed_combo = QComboBox()
        for text, value in self.SPEEDS:
            self.speed_combo.addItem(text, value)
        self.speed_combo.setCurrentIndex(1)
        controls.addWidget(self.speed_combo)
        layout.addLayout(controls)

        play_row = QHBoxLayout()
        play_row.setSpacing(6)
        self.play_btn = QPushButton("播放")
        self.play_btn.clicked.connect(
            lambda _checked=False: self._toggle_play()
        )
        self.play_btn.setEnabled(False)
        play_row.addWidget(self.play_btn)
        self.prev_btn = QPushButton("上一步")
        self.prev_btn.clicked.connect(
            lambda _checked=False: self._step_backward()
        )
        self.prev_btn.setEnabled(False)
        play_row.addWidget(self.prev_btn)
        self.next_btn = QPushButton("下一步")
        self.next_btn.clicked.connect(
            lambda _checked=False: self._step_forward()
        )
        self.next_btn.setEnabled(False)
        play_row.addWidget(self.next_btn)
        self.breakpoint_btn = QPushButton("断点")
        self.breakpoint_btn.setToolTip("给当前播放节点设置 / 取消断点")
        self.breakpoint_btn.clicked.connect(self._toggle_breakpoint)
        self.breakpoint_btn.setEnabled(False)
        play_row.addWidget(self.breakpoint_btn)
        play_row.addWidget(QLabel("模式"))
        self.play_mode_combo = QComboBox()
        self.play_mode_combo.blockSignals(True)
        self.play_mode_combo.addItem("解法路径", "solution")
        self.play_mode_combo.addItem("本树搜索顺序", "dfs")
        self.play_mode_combo.setCurrentIndex(0)
        self.play_mode_combo.blockSignals(False)
        self.play_mode_combo.currentIndexChanged.connect(
            self._on_play_mode_changed
        )
        self.play_mode_combo.setEnabled(False)
        play_row.addWidget(self.play_mode_combo)
        play_row.addWidget(QLabel("播放速度"))
        self.play_speed_combo = QComboBox()
        self.play_speed_combo.blockSignals(True)
        for text, interval in self.PLAY_SPEEDS:
            self.play_speed_combo.addItem(text, interval)
        self.play_speed_combo.setCurrentIndex(1)
        self.play_speed_combo.blockSignals(False)
        self.play_speed_combo.currentIndexChanged.connect(
            self._on_play_speed_changed
        )
        self.play_speed_combo.setEnabled(False)
        play_row.addWidget(self.play_speed_combo)
        self.follow_node_check = QCheckBox("跟随节点")
        self.follow_node_check.setChecked(True)
        self.follow_node_check.setToolTip(
            "播放/单步时自动切换迭代树，并把当前节点滚动到视野中央"
        )
        self.follow_node_check.setEnabled(False)
        play_row.addWidget(self.follow_node_check)
        play_row.addStretch(1)
        self.break_label = QLabel("断点：—")
        self.break_label.setObjectName("hint")
        play_row.addWidget(self.break_label)
        self.step_label = QLabel("节点 — / —")
        self.step_label.setObjectName("hint")
        play_row.addWidget(self.step_label)
        layout.addLayout(play_row)

        self.canvas = SearchTreeCanvas(self)
        self.canvas.nodeSelected.connect(self._on_node_selected)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.pause_btn = QPushButton("暂停生长")
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.pause_btn.setEnabled(False)
        actions.addWidget(self.pause_btn)
        fit_btn = QPushButton("适应窗口")
        fit_btn.clicked.connect(self._fit_canvas)
        actions.addWidget(fit_btn)
        zoom_out_btn = QPushButton("缩小")
        zoom_out_btn.clicked.connect(lambda: self.canvas.zoom_by(0.8))
        actions.addWidget(zoom_out_btn)
        zoom_in_btn = QPushButton("放大")
        zoom_in_btn.clicked.connect(lambda: self.canvas.zoom_by(1.25))
        actions.addWidget(zoom_in_btn)
        self.follow_check = QCheckBox("跟随搜索")
        self.follow_check.setChecked(True)
        self.follow_check.setToolTip("播放时自动按搜索顺序切换迭代树")
        actions.addWidget(self.follow_check)
        self.pruned_check = QCheckBox("剪枝点")
        self.pruned_check.setChecked(True)
        self.pruned_check.setToolTip("显示 / 隐藏被剪枝的候选节点")
        self.pruned_check.toggled.connect(self.canvas.set_show_pruned)
        actions.addWidget(self.pruned_check)
        actions.addStretch(1)
        self.status_label = QLabel("点「搜索当前魔方」开始")
        self.status_label.setObjectName("status")
        actions.addWidget(self.status_label)
        layout.addLayout(actions)

        layout.addWidget(self.canvas, 1)

        self.detail_label = QLabel("点击树上的节点查看走法、深度和坐标。")
        self.detail_label.setObjectName("hint")
        self.detail_label.setWordWrap(True)
        self.detail_label.setMinimumHeight(50)
        layout.addWidget(self.detail_label)

        self.stats_label = QLabel("访问 — · 剪枝 — · 记录 — · 用时 — · 解法 —")
        self.stats_label.setObjectName("hint")
        layout.addWidget(self.stats_label)

        self.message = QLabel("")
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        hint = QLabel(
            "本窗口展示求解器的快速首解搜索（不是 3 秒最优搜索）。"
            "红色小点为剪枝候选，灰色空心为死路，金色为最终解法路径。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    # ------------------------------------------------------------------ 状态
    @property
    def busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def start_search(self, colors, name: str = "", card=None) -> None:
        """由主窗口传入当前魔方的 54 张贴纸颜色和所在空间卡片。"""
        if self.busy:
            return
        self._space_name = name
        self._search_colors = list(colors)
        self._search_card = card
        self.state_label.setText(f"主空间：{name or '—'}")
        self._clear_results()
        self._playback_done = False
        self.status_label.setText("准备搜索…")
        self.search_btn.setEnabled(False)
        self.limit_spin.setEnabled(False)
        self.pause_btn.setEnabled(True)

        self._worker = _TraceWorker(colors, self.limit_spin.value(), self)
        self._worker.batch.connect(self._on_batch)
        self._worker.completed.connect(self._on_completed)
        self._worker.failed.connect(self._on_failed)
        self._worker.progress.connect(self.status_label.setText)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _clear_results(self) -> None:
        self._timer.stop()
        self._play_timer.stop()
        self._playing = False
        self._play_resumable = False
        self._groups.clear()
        self._queue.clear()
        self._solution = None
        self._result = None
        self._playlist = []
        self._play_index = -1
        self._breakpoints.clear()
        self._hit_breakpoints.clear()
        self._refresh_break_label()
        self._stats = TraceStats()
        self._search_done = False
        self._paused = False
        self._playback_done = True
        self._updating_combo = True
        self.group_combo.clear()
        self._updating_combo = False
        self.canvas.set_group(None)
        self.canvas.set_solution(None)
        self.canvas.set_current_node(None)
        self.detail_label.setText("点击树上的节点查看走法、深度和坐标。")
        self.stats_label.setText("访问 — · 剪枝 — · 记录 — · 用时 — · 解法 —")
        self.stats_label.setToolTip("")
        self.pause_btn.setText("暂停生长")
        self.pause_btn.setEnabled(False)
        self.play_btn.setText("播放")
        self.step_label.setText("节点 — / —")
        self._set_play_controls_enabled(False)
        self.message.setText("")
        self._set_message_error(False)

    def _set_message_error(self, error: bool) -> None:
        self.message.setProperty("error", "true" if error else "false")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    # ------------------------------------------------------------------ 搜索回调
    def _on_batch(self, batch: TraceBatch) -> None:
        model = self._groups.get(batch.group.index)
        if model is None:
            model = _GroupModel(batch.group)
            self._groups[model.index] = model
            self._updating_combo = True
            self.group_combo.addItem(model.combo_text(), model.index)
            self._updating_combo = False
        else:
            model.update(batch.group)

        for node in batch.nodes:
            self._queue.append((model.index, node))
        self._playback_done = False
        self._stats = batch.stats
        self._update_stats()

        if self.group_combo.currentIndex() < 0:
            self._select_group(model.index, follow_root=True)
        self.pause_btn.setEnabled(True)
        self.pause_btn.setText(
            "继续生长" if self._paused else "暂停生长"
        )
        if not self._paused and not self._timer.isActive():
            self._timer.start()

    def _on_completed(self, result: TraceResult) -> None:
        self._search_done = True
        self._result = result
        self._solution = result.solution
        self._stats = result.stats
        solution = result.solution
        for group in result.groups:
            model = self._groups.get(group.index)
            if model is None:
                continue
            model.visited = group.visited
            model.pruned = group.pruned
            model.recorded_total = len(group.nodes)
            model.truncated = group.truncated
            if solution is not None and group.index in (
                solution.p1_group,
                solution.p2_group,
            ):
                model.solved = True
        self._refresh_combo_texts()
        self.canvas.set_solution(self._solution)
        self._update_stats()
        if self._queue:
            self.status_label.setText("搜索完成，正在播放…")
            if not self._paused:
                self._timer.start()
        else:
            self._finish_playback()

    def _on_failed(self, message: str) -> None:
        self._timer.stop()
        self._play_timer.stop()
        self._playing = False
        self._queue.clear()
        self._playlist = []
        self._play_index = -1
        self._breakpoints.clear()
        self._hit_breakpoints.clear()
        self._refresh_break_label()
        self.status_label.setText("无法搜索")
        self.detail_label.setText(message)
        self.pause_btn.setEnabled(False)
        self.play_btn.setText("播放")
        self.step_label.setText("节点 — / —")
        self._set_play_controls_enabled(False)
        self._set_message_error(True)
        self.message.setText(message)

    def _on_worker_finished(self) -> None:
        if self._worker is not None:
            self._worker.deleteLater()
            self._worker = None
        self.search_btn.setEnabled(True)
        self.limit_spin.setEnabled(True)

    def _refresh_combo_texts(self) -> None:
        self._updating_combo = True
        for index in range(self.group_combo.count()):
            group_index = self.group_combo.itemData(index)
            model = self._groups.get(group_index)
            if model is not None:
                self.group_combo.setItemText(index, model.combo_text())
        self._updating_combo = False

    # ------------------------------------------------------------------ 播放
    def _play_tick(self) -> None:
        if self._paused or not self._queue:
            if not self._queue:
                self._timer.stop()
                if self._search_done:
                    self._finish_playback()
            return

        speed = int(self.speed_combo.currentData() or 100)
        current = self.group_combo.currentData()
        changed_groups: set[int] = set()
        follow = self.follow_check.isChecked()
        for _ in range(min(speed, len(self._queue))):
            group_index, node = self._queue.popleft()
            model = self._groups.get(group_index)
            if model is None:
                continue
            if len(model.nodes) == node.index:
                model.nodes.append(node)
                changed_groups.add(group_index)
                if follow and group_index != current:
                    self._select_group(group_index, follow_root=True)
                    current = group_index
        if current in changed_groups:
            self.canvas.refresh()
        if not self._queue:
            self._timer.stop()
            if self._search_done:
                self._finish_playback()

    def _finish_playback(self) -> None:
        if self._playback_done:
            return
        self._playback_done = True
        self._paused = False
        self.pause_btn.setText("暂停生长")
        self.pause_btn.setEnabled(False)
        self.status_label.setText("搜索完成")
        self.canvas.follow_root = False
        if self.follow_check.isChecked() and self._solution is not None:
            # 播放结束默认聚焦 Phase 1 成功树（通常最紧凑、最适合看结构）
            self._select_group(self._solution.p1_group, fit=True)
        else:
            self.canvas.refresh()
        self._update_stats()
        self._rebuild_playlist()

    def _toggle_pause(self) -> None:
        if not self._queue and self._search_done:
            return
        self._paused = not self._paused
        self.pause_btn.setText(
            "继续生长" if self._paused else "暂停生长"
        )
        if self._paused:
            self._timer.stop()
            self.status_label.setText("已暂停生长")
        else:
            self._playback_done = False
            if self._queue and not self._timer.isActive():
                self._timer.start()
            self.status_label.setText(
                "继续生长…" if self._queue else "正在搜索…"
            )

    # ------------------------------------------------------------------ 节点播放
    def pause_playback(self) -> None:
        """供主窗口在开始旋转序列时调用。"""
        self._pause_play()

    def _set_play_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.play_btn,
            self.prev_btn,
            self.next_btn,
            self.breakpoint_btn,
            self.play_mode_combo,
            self.play_speed_combo,
            self.follow_node_check,
        ):
            widget.setEnabled(bool(enabled))

    def _play_interval(self) -> int:
        return int(self.play_speed_combo.currentData() or 600)

    def _rebuild_playlist(self) -> None:
        self._pause_play()
        self._playlist = []
        self._play_index = -1
        self._breakpoints.clear()
        self._hit_breakpoints.clear()
        self._refresh_break_label()
        self.canvas.set_current_node(None)
        if self._result is not None and self._playback_done:
            if self.play_mode_combo.currentData() == "dfs":
                self._playlist = self._build_dfs_playlist()
            else:
                self._playlist = self._build_solution_playlist()
        if self._playlist:
            self.step_label.setText(f"节点 — / {len(self._playlist)}")
        else:
            self.step_label.setText("节点 — / —")
        self._set_play_controls_enabled(
            self._playback_done and bool(self._playlist)
        )

    def _build_solution_playlist(self) -> list[_PlayStep]:
        if self._result is None or self._solution is None:
            return []
        solution = self._solution
        steps: list[_PlayStep] = []
        group = self._result.groups[solution.p1_group]
        path: list[int] = []
        for node_index in solution.p1_nodes:
            node = group.nodes[node_index]
            if node.move is not None:
                path.append(node.move)
            steps.append(_PlayStep(group.index, node, tuple(path)))
        group = self._result.groups[solution.p2_group]
        path = list(solution.p1_moves)
        for node_index in solution.p2_nodes:
            node = group.nodes[node_index]
            if node.move is not None:
                path.append(node.move)
            steps.append(_PlayStep(group.index, node, tuple(path)))
        return steps

    def _build_dfs_playlist(self) -> list[_PlayStep]:
        model = self.canvas.group
        if self._result is None or model is None:
            return []
        group = self._result.groups[model.index]
        prefix: tuple[int, ...] = ()
        if group.phase == 2 and self._solution is not None:
            prefix = tuple(self._solution.p1_moves)
        return [
            _PlayStep(group.index, node, prefix + node_move_path(group, node))
            for node in group.nodes
        ]

    def _node_full_path(
        self, group_index: int, node: TraceNode
    ) -> tuple[int, ...]:
        if self._result is None:
            return ()
        group = self._result.groups[group_index]
        path = node_move_path(group, node)
        if group.phase == 2 and self._solution is not None:
            return tuple(self._solution.p1_moves) + path
        return path

    def _colors_for_path(self, path: tuple[int, ...]):
        colors = list(self._search_colors)
        for index in path:
            colors = apply_move(colors, INDEX_TO_MOVE[index])
        return colors

    def _activate_and_show(self, path: tuple[int, ...]) -> None:
        if not self._search_colors:
            return
        if self._search_card is not None:
            self.activateSpaceRequested.emit(self._search_card)
        self.stateRequested.emit(self._colors_for_path(path))

    def _refresh_break_label(self) -> None:
        if not self._breakpoints:
            self.break_label.setText("断点：—")
        else:
            text = "、".join(
                str(index + 1) for index in sorted(self._breakpoints)
            )
            self.break_label.setText(f"断点：{text}")
        self._refresh_breakpoint_marks()

    def _refresh_breakpoint_marks(self) -> None:
        """把播放列表里的断点映射成当前树上的节点标记。"""
        model = self.canvas.group
        marks: set[int] = set()
        if model is not None:
            for index in self._breakpoints:
                if 0 <= index < len(self._playlist):
                    step = self._playlist[index]
                    if step.group_index == model.index:
                        marks.add(step.node.index)
        self.canvas.set_breakpoints(marks)

    def _toggle_breakpoint(self) -> None:
        total = len(self._playlist)
        if total <= 0:
            return
        index = max(0, min(self._play_index, total - 1))
        if index in self._breakpoints:
            self._breakpoints.discard(index)
            self.status_label.setText(f"已取消断点：节点 {index + 1}")
        else:
            self._breakpoints.add(index)
            self.status_label.setText(f"已设置断点：节点 {index + 1}")
        self._refresh_break_label()
        if index == self._play_index:
            self._update_step_label()

    def _update_step_label(self) -> None:
        if self._play_index < 0 or self._play_index >= len(self._playlist):
            return
        suffix = " · 断点" if self._play_index in self._breakpoints else ""
        self.step_label.setText(
            f"节点 {self._play_index + 1} / {len(self._playlist)}{suffix}"
        )

    def _toggle_play(self) -> None:
        if self._playing:
            self._pause_play(resumable=True)
            return
        if not self._playlist:
            self._rebuild_playlist()
        if not self._playlist:
            return
        # 先变灰让界面有机会重绘，再执行可能耗时的节点跳转
        self.play_btn.setEnabled(False)
        QTimer.singleShot(0, self._start_play)

    def _start_play(self) -> None:
        try:
            if not self._playlist:
                self._rebuild_playlist()
            if not self._playlist:
                return
            resuming = (
                self._play_resumable
                and 0 <= self._play_index < len(self._playlist) - 1
            )
            if not resuming:
                self._play_index = 0
                self._hit_breakpoints.clear()
            self._play_resumable = False
            step = self._playlist[self._play_index]
            self._show_step(step)
            self._activate_and_show(step.path)
            self._update_step_label()
            if (
                self._play_index in self._breakpoints
                and self._play_index not in self._hit_breakpoints
            ):
                self._hit_breakpoints.add(self._play_index)
                self._pause_play(resumable=True)
                self.status_label.setText("已到断点，点播放跳过")
                return
            self._playing = True
            self.play_btn.setText("暂停")
            self._play_timer.setInterval(self._play_interval())
            self._play_timer.start()
            self.status_label.setText("节点播放中…")
        finally:
            self.play_btn.setEnabled(bool(self._playlist))

    def _pause_play(self, resumable: bool = False) -> None:
        self._play_timer.stop()
        self._playing = False
        self._play_resumable = bool(resumable)
        if hasattr(self, "play_btn"):
            self.play_btn.setText("播放")

    def _on_play_tick(self) -> None:
        # 推进节点可能较慢：先把播放按钮变灰，处理完再恢复
        self.play_btn.setEnabled(False)
        QTimer.singleShot(0, self._play_tick_work)

    def _play_tick_work(self) -> None:
        try:
            if not self._playlist:
                self._pause_play()
                return
            if self._play_index + 1 >= len(self._playlist):
                self._pause_play()
                self.status_label.setText("节点播放完成")
                return
            next_index = self._play_index + 1
            self._apply_step(next_index)
            if (
                next_index in self._breakpoints
                and next_index not in self._hit_breakpoints
            ):
                self._hit_breakpoints.add(next_index)
                self._pause_play(resumable=True)
                self.status_label.setText("已到断点，点播放跳过")
        finally:
            self.play_btn.setEnabled(bool(self._playlist))

    def _step_forward(self) -> None:
        if self._playing:
            self._pause_play()
        self._hit_breakpoints.clear()
        if not self._playlist:
            return
        if self._play_index < 0:
            self._play_index = 0
            step = self._playlist[0]
            self._show_step(step)
            self._activate_and_show(step.path)
            self._update_step_label()
            return
        if self._play_index + 1 < len(self._playlist):
            self._apply_step(self._play_index + 1)

    def _step_backward(self) -> None:
        if self._playing:
            self._pause_play()
        self._hit_breakpoints.clear()
        if not self._playlist or self._play_index < 0:
            return
        if self._play_index > 0:
            self._apply_step(self._play_index - 1)

    def _apply_step(self, target: int) -> None:
        old = self._playlist[self._play_index]
        new = self._playlist[target]
        if self._search_card is not None:
            self.activateSpaceRequested.emit(self._search_card)
        moves = transition_moves(old.path, new.path)
        if moves:
            self.movesRequested.emit(moves)
        self._play_index = target
        self._show_step(new)
        self._update_step_label()

    def _show_step(self, step: _PlayStep) -> None:
        follow = self.follow_node_check.isChecked()
        if (
            self.canvas.group is None
            or self.canvas.group.index != step.group_index
        ):
            if follow:
                self._select_group(step.group_index)
        self.canvas.set_current_node(step.node, center=follow)

    def _on_play_mode_changed(self, index: int) -> None:
        self._pause_play()
        self._play_index = -1
        self.canvas.set_current_node(None)
        self._rebuild_playlist()

    def _on_play_speed_changed(self, index: int) -> None:
        if self._playing:
            self._play_timer.setInterval(self._play_interval())

    # ------------------------------------------------------------------ 选择
    def _select_group(
        self, index: int, fit: bool = False, follow_root: bool = False
    ) -> None:
        model = self._groups.get(index)
        if model is None:
            return
        position = self.group_combo.findData(index)
        self._updating_combo = True
        if position >= 0 and position != self.group_combo.currentIndex():
            self.group_combo.setCurrentIndex(position)
        self._updating_combo = False
        if self.canvas.group is not model:
            self.canvas.set_group(model, fit=fit)
            self.canvas.set_solution(self._solution)
        if follow_root:
            self.canvas.follow_root = True
        self._update_stats()
        self._refresh_breakpoint_marks()

    def _on_group_changed(self, index: int) -> None:
        if self._updating_combo:
            return
        group_index = self.group_combo.itemData(index)
        if group_index is None:
            return
        self._pause_play()
        self.follow_check.setChecked(False)
        self._select_group(group_index, fit=True)
        if self.play_mode_combo.currentData() == "dfs":
            self._play_index = -1
            self._rebuild_playlist()

    def _on_node_selected(self, node: TraceNode | None) -> None:
        model = self.canvas.group
        if node is None or model is None:
            self.detail_label.setText("点击树上的节点查看走法、深度和坐标。")
            return
        full_path = self._node_full_path(model.index, node)
        path_text = (
            " ".join(INDEX_TO_MOVE[index].notation for index in full_path)
            or "起点"
        )
        status = _STATUS_NAMES.get(node.status, node.status)
        move = INDEX_TO_MOVE[node.move].notation if node.move is not None else "起点"
        self.detail_label.setText(
            f"走法：{move}　路径：{path_text}\n"
            f"深度 {node.depth} · {status} · 启发值 {node.heuristic}\n"
            f"{_coords_text(model.phase, node.coords)}"
        )

        self._pause_play()
        self.canvas.set_current_node(
            node, center=self.follow_node_check.isChecked()
        )
        if self._playlist:
            for index, step in enumerate(self._playlist):
                if step.node is node and step.group_index == model.index:
                    self._play_index = index
                    self.step_label.setText(
                        f"节点 {index + 1} / {len(self._playlist)}"
                    )
                    break
            else:
                self._play_index = -1
                self.step_label.setText(
                    f"节点 — / {len(self._playlist)}"
                )
        self._activate_and_show(full_path)

    def _update_stats(self) -> None:
        if not self._groups:
            return
        stats = self._stats
        solution = self._solution
        if solution is None:
            length_text = "—"
        else:
            length_text = (
                f"{solution.length} 步"
                f"（{len(solution.p1_moves)} + {len(solution.p2_moves)}）"
            )
        self.stats_label.setText(
            f"访问 {stats.visited:,} · 剪枝 {stats.pruned:,} · "
            f"记录 {stats.recorded:,} · 用时 {stats.elapsed:.2f} 秒 · "
            f"解法 {length_text}"
        )
        if solution is not None:
            self.stats_label.setToolTip(
                " ".join(INDEX_TO_MOVE[m].notation for m in solution.moves)
            )
        else:
            self.stats_label.setToolTip("")

    def _fit_canvas(self) -> None:
        self.canvas.fit_to_view()

    # ------------------------------------------------------------------ 关闭
    def closeEvent(self, event) -> None:
        if self.busy:
            self.message.setText("搜索进行中，请稍候再关闭")
            self._set_message_error(True)
            event.ignore()
            return
        self._timer.stop()
        self._play_timer.stop()
        super().closeEvent(event)
