"""棱块 / 角块置换面板：显示一次旋转的 4 个块如何换位。"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.enums import BlockKind
from core.layout import BLOCK_SLOTS
from core.moves import blocks_in_layer
from core.permutation import (
    KINDS,
    PermutationInfo,
    build_permutation_from_snapshots,
    build_preview_curves,
    preview_outward,
)
from render.gl_widget import CubeGLWidget
from ui.theme import current as current_theme

#: 四个角落的布局顺序：左上、右上、右下、左下
_CORNERS = 4
#: 方框宽高占绘图区边长的比例
_BOX_W_RATIO = 0.38
_BOX_H_RATIO = 0.24


class PermutationDiagram(QWidget):
    """画某一类块（棱块或角块）的置换图。"""

    def __init__(self, kind: BlockKind, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._info: PermutationInfo | None = None
        self._empty_text = "选中一次旋转后显示置换"
        self.setMinimumSize(420, 420)

    def set_info(
        self, info: PermutationInfo | None, empty_text: str = ""
    ) -> None:
        self._info = info
        if empty_text:
            self._empty_text = empty_text
        self.update()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = current_theme()
        painter.fillRect(self.rect(), QColor(theme.input_bg))

        info = self._info
        if info is None or not info.entries:
            painter.setPen(QColor(theme.dim))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                self._empty_text,
            )
            return

        rects, _centers, box_center, side = self._geometry()
        self._draw_slots(painter, theme, info, rects)
        self._draw_connections(painter, theme, info, rects, box_center)
        self._draw_center(painter, theme, info, box_center, side)
        painter.end()

    def _geometry(self):
        """方框、槽位中心、中心点和绘图区边长。"""
        width = float(self.width())
        height = float(self.height())
        side = max(240.0, min(width, height) - 120.0)
        left = (width - side) / 2.0
        top = (height - side) / 2.0
        box_w = side * _BOX_W_RATIO
        box_h = side * _BOX_H_RATIO
        offset = side * 0.24
        centers = [
            QPointF(left + offset, top + offset),
            QPointF(left + side - offset, top + offset),
            QPointF(left + side - offset, top + side - offset),
            QPointF(left + offset, top + side - offset),
        ]
        rects = [
            QRectF(
                center.x() - box_w / 2.0,
                center.y() - box_h / 2.0,
                box_w,
                box_h,
            )
            for center in centers
        ]
        return rects, centers, QPointF(left + side / 2, top + side / 2), side

    def _draw_slots(self, painter, theme, info, rects) -> None:
        for slot, rect in zip(info.affected_slots, rects):
            entry = info.entry_at(slot)
            painter.setPen(QPen(QColor(theme.border_soft), 1.5))
            painter.setBrush(QColor(theme.panel_bg))
            painter.drawRoundedRect(rect, 10, 10)

            code_font = QFont(painter.font())
            code_font.setBold(True)
            code_font.setPointSize(14)
            painter.setFont(code_font)
            painter.setPen(QColor(theme.title))
            painter.drawText(
                QRectF(rect.left(), rect.top() + 8, rect.width(), 26),
                Qt.AlignmentFlag.AlignCenter,
                info.slot_code_of(slot),
            )

            if entry is None:
                continue
            text_font = QFont(painter.font())
            text_font.setBold(False)
            text_font.setPointSize(9)
            painter.setFont(text_font)
            painter.setPen(QColor(theme.label))
            painter.drawText(
                QRectF(
                    rect.left(),
                    rect.top() + rect.height() * 0.48,
                    rect.width(),
                    20,
                ),
                Qt.AlignmentFlag.AlignCenter,
                f"方向 {entry.before} → {entry.after}",
            )

            delta_text = f"Δ+{entry.delta}" if entry.delta else "Δ0"
            delta_font = QFont(painter.font())
            delta_font.setPointSize(8)
            delta_font.setBold(True)
            painter.setFont(delta_font)
            metrics = painter.fontMetrics()
            badge_w = metrics.horizontalAdvance(delta_text) + 12
            badge_h = metrics.height() + 4
            badge = QRectF(
                rect.right() - badge_w - 8,
                rect.bottom() - badge_h - 7,
                badge_w,
                badge_h,
            )
            badge_color = (
                QColor(theme.accent_strong)
                if entry.delta
                else QColor(theme.dim)
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.input_bg))
            painter.drawRoundedRect(badge, 6, 6)
            painter.setPen(badge_color)
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, delta_text)

    # ------------------------------------------------------------------ 连线
    def _draw_connections(
        self, painter, theme, info, rects, box_center
    ) -> None:
        positions = {
            slot: index for index, slot in enumerate(info.affected_slots)
        }
        color = QColor(theme.accent_strong)
        for cycle in info.cycles:
            if len(cycle) == 2:
                # 180°：两个槽位互换，画一条双向箭头即可。
                first, second = cycle
                self._draw_connection(
                    painter,
                    theme,
                    info,
                    rects,
                    positions,
                    first,
                    second,
                    box_center,
                    color,
                    two_way=True,
                )
                continue
            for index, slot in enumerate(cycle):
                other = cycle[(index + 1) % len(cycle)]
                self._draw_connection(
                    painter,
                    theme,
                    info,
                    rects,
                    positions,
                    slot,
                    other,
                    box_center,
                    color,
                    two_way=False,
                )

    def _draw_connection(
        self,
        painter,
        theme,
        info,
        rects,
        positions,
        slot,
        other,
        box_center,
        color,
        two_way: bool,
    ) -> None:
        pos_a, pos_b = positions[slot], positions[other]
        straight = abs(pos_a - pos_b) != 2
        path = self._connection_path(rects, pos_a, pos_b)

        pen = QPen(color, 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        if two_way:
            self._arrow_from_path(painter, color, path, at_start=True)
            self._arrow_from_path(painter, color, path, at_start=False)
            for entry, t in ((info.entry_at(slot), 0.28), (info.entry_at(other), 0.72)):
                point = path.pointAtPercent(t)
                outward = point - box_center if straight else None
                self._draw_piece_label(
                    painter, theme, info, entry, point, outward
                )
            return
        self._arrow_from_path(painter, color, path, at_start=False)
        point = path.pointAtPercent(0.5)
        outward = point - box_center if straight else None
        self._draw_piece_label(
            painter, theme, info, info.entry_at(slot), point, outward
        )

    def _connection_path(self, rects, pos_a: int, pos_b: int) -> QPainterPath:
        """相邻槽位走直线；对角线绕到方框外侧，避免交叉。"""
        pair = {pos_a, pos_b}
        if pair == {0, 1}:
            start, end = _right_mid(rects[0]), _left_mid(rects[1])
            if pos_a == 1:
                start, end = end, start
            return _straight_path(start, end)
        if pair == {1, 2}:
            start, end = _bottom_mid(rects[1]), _top_mid(rects[2])
            if pos_a == 2:
                start, end = end, start
            return _straight_path(start, end)
        if pair == {2, 3}:
            start, end = _left_mid(rects[2]), _right_mid(rects[3])
            if pos_a == 3:
                start, end = end, start
            return _straight_path(start, end)
        if pair == {0, 3}:
            start, end = _bottom_mid(rects[0]), _top_mid(rects[3])
            if pos_a == 3:
                start, end = end, start
            return _straight_path(start, end)

        # 对角线沿方框外侧绕行：{0,2} 走左侧+下侧，{1,3} 走右侧+下侧。
        if pair == {0, 2}:
            points = _route_left_bottom(rects)
            canonical_first = 0
        else:
            points = _route_right_bottom(rects)
            canonical_first = 1
        if pos_a != canonical_first:
            points.reverse()
        return _rounded_route(points)

    @staticmethod
    def _arrow_from_path(
        painter, color, path: QPainterPath, at_start: bool
    ) -> None:
        tip = path.pointAtPercent(0.0 if at_start else 1.0)
        near = path.pointAtPercent(0.02 if at_start else 0.98)
        PermutationDiagram._arrow_head(painter, color, tip, tip - near)

    @staticmethod
    def _arrow_head(painter, color, tip: QPointF, direction: QPointF) -> None:
        length = math.hypot(direction.x(), direction.y())
        if length < 1e-6:
            return
        dx = direction.x() / length
        dy = direction.y() / length
        size, half = 9.0, 4.5
        base = QPointF(tip.x() - dx * size, tip.y() - dy * size)
        polygon = QPolygonF(
            [
                tip,
                QPointF(base.x() - dy * half, base.y() + dx * half),
                QPointF(base.x() + dy * half, base.y() - dx * half),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(polygon)

    def _draw_piece_label(
        self,
        painter,
        theme,
        info,
        entry,
        point: QPointF,
        outward: QPointF | None,
    ) -> None:
        if entry is None:
            return
        text = info.piece_code_of(entry)
        font = QFont(painter.font())
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        label_w = metrics.horizontalAdvance(text) + 12
        label_h = metrics.height() + 2
        offset_x = offset_y = 0.0
        if outward is not None:
            length = math.hypot(outward.x(), outward.y())
            if length > 1e-6:
                offset = 12.0
                offset_x = outward.x() / length * offset
                offset_y = outward.y() / length * offset
        rect = QRectF(
            point.x() + offset_x - label_w / 2,
            point.y() + offset_y - label_h / 2,
            label_w,
            label_h,
        )
        background = QColor(theme.panel_bg)
        background.setAlpha(235)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 5, 5)
        painter.setPen(QColor(theme.accent_strong))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_center(self, painter, theme, info, center, side) -> None:
        radius = min(30.0, side * 0.075)
        painter.setPen(QPen(QColor(theme.accent_strong), 2))
        painter.setBrush(QColor(theme.panel_bg))
        painter.drawEllipse(center, radius, radius)
        font = QFont(painter.font())
        font.setBold(True)
        font.setPointSize(16)
        painter.setFont(font)
        painter.setPen(QColor(theme.title))
        painter.drawText(
            QRectF(
                center.x() - radius,
                center.y() - radius,
                radius * 2,
                radius * 2,
            ),
            Qt.AlignmentFlag.AlignCenter,
            info.notation,
        )


class PermutationPage(QWidget):
    """一个标签页：目前只显示示意图。

    3D 图入口暂时隐藏，``cube_view`` 和预览接口保留，方便以后继续修改。
    """

    def __init__(self, kind: BlockKind, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.diagram = PermutationDiagram(kind)
        self.cube_view = CubeGLWidget(self)
        self._configure_cube_view()
        self.cube_view.hide()
        layout.addWidget(self.diagram, 1)

    def _configure_cube_view(self) -> None:
        view = self.cube_view
        view.set_input_locked(True)
        view.selection_enabled = False
        # 预览里块会移到面槽位外侧，相机拉远一些才能看全。
        view.camera.distance = 12.0
        view.visible_layers["block_slots"] = True
        view.visible_layers["axes"] = False
        view.visible_layers["sticker_slots"] = False
        view.visible_layers["face_slots"] = False
        view.set_background(current_theme().canvas_bg)
        view.setMinimumSize(420, 420)
        view.clear_permutation_preview()

    def sync_theme(self) -> None:
        self.cube_view.set_background(current_theme().canvas_bg)

    def show_info(self, info, move, before) -> None:
        empty = "选中一次旋转、记录节点或序列节点后显示置换"
        self.diagram.set_info(info, empty)
        if info is None or move is None or before is None:
            self.cube_view.clear_permutation_preview()
            return
        outward = preview_outward(self.kind)
        curves = build_preview_curves(
            self.kind, move, info, outward=outward
        )
        # 隐藏同一层里另一类参与旋转的块，避免挡住视线。
        hidden_kind = (
            BlockKind.CORNER
            if self.kind is BlockKind.EDGE
            else BlockKind.EDGE
        )
        layer_blocks = blocks_in_layer(move)
        hidden = {
            before.block_at_slot[index]
            for index in layer_blocks
            if BLOCK_SLOTS[index].kind is hidden_kind
        }
        # 只保留发生置换的 4 个同类槽位线框。
        slot_indices = {
            index
            for index in layer_blocks
            if BLOCK_SLOTS[index].kind is self.kind
        }
        self.cube_view.set_permutation_preview(
            before,
            move,
            info.cubie_ids(before.block_at_slot),
            [curve.points for curve in curves],
            outward=outward,
            slot_indices=slot_indices,
            hidden_cubies=hidden,
        )

    def clear(self) -> None:
        self.show_info(None, None, None)


class PermutationPanel(QDialog):
    """棱块 / 角块置换面板（非模态）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("置换面板")
        self.setModal(False)
        self.resize(640, 700)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        self.header = QLabel("最近旋转：—")
        self.header.setObjectName("order")
        layout.addWidget(self.header)

        self.tabs = QTabWidget()
        self.edge_page = PermutationPage(BlockKind.EDGE)
        self.corner_page = PermutationPage(BlockKind.CORNER)
        self.edge_diagram = self.edge_page.diagram
        self.corner_diagram = self.corner_page.diagram
        self.tabs.addTab(self.edge_page, "棱块置换")
        self.tabs.addTab(self.corner_page, "角块置换")
        layout.addWidget(self.tabs, 1)

        hint = QLabel(
            "示意图：四个槽位按块槽位下标从小到大排列，箭头旁是块代号，"
            "框内显示块代号、方向值和方向增量。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def show_move(self, move, before, after, source: str = "") -> None:
        """显示一次旋转对棱块和角块的影响。"""
        try:
            infos = {
                kind: build_permutation_from_snapshots(
                    kind, move, before, after
                )
                for kind in KINDS
            }
        except (IndexError, ValueError) as exc:
            self.clear(f"无法计算置换：{exc}")
            return
        prefix = source or "最近旋转"
        self.header.setText(f"{prefix}：{move.notation}")
        self.edge_page.sync_theme()
        self.corner_page.sync_theme()
        self.edge_page.show_info(infos[BlockKind.EDGE], move, before)
        self.corner_page.show_info(infos[BlockKind.CORNER], move, before)

    def clear(self, message: str = "当前没有可显示的旋转") -> None:
        self.header.setText(message)
        self.edge_page.clear()
        self.corner_page.clear()


def _straight_path(start: QPointF, end: QPointF) -> QPainterPath:
    path = QPainterPath(start)
    path.lineTo(end)
    return path


def _rounded_route(points: list[QPointF], radius: float = 18.0) -> QPainterPath:
    """把折线拐角变成圆角，得到一条平滑的绕行曲线。"""
    path = QPainterPath(points[0])
    for index in range(1, len(points) - 1):
        previous = points[index - 1]
        corner = points[index]
        following = points[index + 1]
        length_in = _distance(previous, corner)
        length_out = _distance(corner, following)
        if length_in < 1e-6 or length_out < 1e-6:
            path.lineTo(corner)
            continue
        cut = min(radius, length_in / 2.0, length_out / 2.0)
        enter = QPointF(
            corner.x() + (previous.x() - corner.x()) / length_in * cut,
            corner.y() + (previous.y() - corner.y()) / length_in * cut,
        )
        leave = QPointF(
            corner.x() + (following.x() - corner.x()) / length_out * cut,
            corner.y() + (following.y() - corner.y()) / length_out * cut,
        )
        path.lineTo(enter)
        path.quadTo(corner, leave)
    path.lineTo(points[-1])
    return path


def _route_left_bottom(rects) -> list[QPointF]:
    """对角线 {左上, 右下}：从左下外侧绕行。"""
    start = _left_mid(rects[0])
    end = _bottom_mid(rects[2])
    lane_x = rects[0].left() - 14.0
    lane_y = rects[2].bottom() + 14.0
    return [
        start,
        QPointF(lane_x, start.y()),
        QPointF(lane_x, lane_y),
        QPointF(end.x(), lane_y),
        end,
    ]


def _route_right_bottom(rects) -> list[QPointF]:
    """对角线 {右上, 左下}：从右下外侧绕行，比另一条低一层。"""
    start = _right_mid(rects[1])
    end = _bottom_mid(rects[3])
    lane_x = rects[1].right() + 32.0
    lane_y = rects[3].bottom() + 32.0
    return [
        start,
        QPointF(lane_x, start.y()),
        QPointF(lane_x, lane_y),
        QPointF(end.x(), lane_y),
        end,
    ]


def _distance(first: QPointF, second: QPointF) -> float:
    return math.hypot(second.x() - first.x(), second.y() - first.y())


def _left_mid(rect: QRectF) -> QPointF:
    return QPointF(rect.left(), rect.center().y())


def _right_mid(rect: QRectF) -> QPointF:
    return QPointF(rect.right(), rect.center().y())


def _top_mid(rect: QRectF) -> QPointF:
    return QPointF(rect.center().x(), rect.top())


def _bottom_mid(rect: QRectF) -> QPointF:
    return QPointF(rect.center().x(), rect.bottom())
