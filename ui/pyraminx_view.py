"""金字塔魔方的伪 3D 视图与四面展开图（QPainter）。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QBrush, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from core.enums import COLOR_HEX
from pyraminx.core import (
    EDGES,
    FACE_NAMES,
    FACE_NORMALS,
    FACE_TRIANGLES,
    VERTEX_COORDS,
    VERTEX_NAMES,
    PyraminxMove,
    PyraminxState,
    apply_move,
    face_colors,
    random_scramble,
    solved_state,
    sticker_color_at,
)

_BODY_COLOR = QColor("#151A21")
_BACKGROUND = QColor("#0A0D12")
_LIGHT = (0.35, 0.48, 0.80)
_STICKER_INSET = 0.86


def _normalize(vector):
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return tuple(value / length for value in vector)


_LIGHT = _normalize(_LIGHT)


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _rotate(vector, axis, angle):
    c, s = math.cos(angle), math.sin(angle)
    x, y, z = vector
    ax, ay, az = axis
    d = ax * x + ay * y + az * z
    cross = (ay * z - az * y, az * x - ax * z, ax * y - ay * x)
    return (
        x * c + cross[0] * s + ax * d * (1 - c),
        y * c + cross[1] * s + ay * d * (1 - c),
        z * c + cross[2] * s + az * d * (1 - c),
    )


def _shade(color: QColor, factor: float) -> QColor:
    factor = max(0.55, min(1.18, factor))
    return QColor(
        min(255, int(color.red() * factor)),
        min(255, int(color.green() * factor)),
        min(255, int(color.blue() * factor)),
    )


@dataclass
class _Turn:
    move: PyraminxMove
    duration: float
    elapsed: float = 0.0


class PyraminxView(QWidget):
    """金字塔拖拽旋转 / 缩放 / 转层动画。"""

    stateChanged = Signal()
    turnFinished = Signal()
    queueFinished = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = solved_state()
        self._yaw = 20.0
        self._pitch = 70.0
        self._zoom = 1.0
        self._anim: _Turn | None = None
        self._queue: list[tuple[PyraminxMove, float]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._drag = None
        self.setMinimumSize(340, 340)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------------------ 状态
    @property
    def busy(self) -> bool:
        return self._anim is not None or bool(self._queue)

    def set_state(self, state: PyraminxState) -> None:
        self._anim = None
        self._queue.clear()
        self._timer.stop()
        self.state = state
        self.update()
        self.stateChanged.emit()

    def reset_state(self) -> None:
        self.set_state(solved_state())

    # ------------------------------------------------------------------ 动作
    def turn(self, move: PyraminxMove, duration: float = 0.24) -> None:
        self._queue.append((move, max(0.02, duration)))
        if self._anim is None:
            self._start_next()

    def play_moves(self, moves, duration: float = 0.24) -> None:
        for move in moves:
            self.turn(move, duration)

    def scramble(self, count: int = 20, duration: float = 0.07):
        moves = random_scramble(count)
        self.play_moves(moves, duration)
        return moves

    def finish_all(self) -> bool:
        was_busy = self.busy
        if self._anim is not None:
            self.state = apply_move(self.state, self._anim.move)
            self._anim = None
        while self._queue:
            move, _duration = self._queue.pop(0)
            self.state = apply_move(self.state, move)
        self._timer.stop()
        if was_busy:
            self.update()
            self.stateChanged.emit()
        return was_busy

    def stop_animation(self) -> None:
        if self._anim is not None:
            self.state = apply_move(self.state, self._anim.move)
            self._anim = None
        self._queue.clear()
        self._timer.stop()
        self.update()
        self.stateChanged.emit()

    def reset_view(self) -> None:
        self._yaw = 20.0
        self._pitch = 70.0
        self._zoom = 1.0
        self.update()

    def _start_next(self) -> None:
        if self._anim is not None or not self._queue:
            return
        move, duration = self._queue.pop(0)
        self._anim = _Turn(move, duration)
        self._timer.start()

    def _tick(self) -> None:
        if self._anim is None:
            self._timer.stop()
            return
        self._anim.elapsed += 0.016
        if self._anim.elapsed < self._anim.duration:
            self.update()
            return
        move = self._anim.move
        self.state = apply_move(self.state, move)
        self._anim = None
        self.update()
        self.stateChanged.emit()
        self.turnFinished.emit()
        if self._queue:
            self._start_next()
        else:
            self._timer.stop()
            self.queueFinished.emit()

    # ------------------------------------------------------------------ 动画
    def _moving_owners(self) -> set[tuple[str, str | int]]:
        if self._anim is None:
            return set()
        move = self._anim.move
        vertex = move.vertex
        if move.kind == "tip":
            return {("tip", vertex)}
        owners: set[tuple[str, str | int]] = {
            ("tip", vertex),
            ("center", vertex),
        }
        for index, edge in enumerate(EDGES):
            if vertex in edge:
                owners.add(("edge", index))
        return owners

    def _current_angle(self) -> float:
        if self._anim is None:
            return 0.0
        move = self._anim.move
        steps = 2 if move.turns == 2 else 1
        sign = -1 if move.turns == -1 else 1
        total = steps * sign * 2 * math.pi / 3
        t = min(1.0, self._anim.elapsed / self._anim.duration)
        t = t * t * (3.0 - 2.0 * t)
        return total * t

    # ------------------------------------------------------------------ 投影
    def _eye(self):
        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        cp = math.cos(pitch)
        return (cp * math.sin(yaw), cp * math.cos(yaw), math.sin(pitch))

    def _project(self, point):
        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        cy, sy = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)
        x, y, z = point
        x1 = x * cy - y * sy
        y1 = x * sy + y * cy
        screen_x = x1
        screen_y = z * cp - y1 * sp
        depth = y1 * cp + z * sp
        scale = min(self.width(), self.height()) * 0.38 * self._zoom
        return (
            QPointF(
                self.width() / 2.0 + screen_x * scale,
                self.height() * 0.52 - screen_y * scale,
            ),
            depth,
        )

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), _BACKGROUND)

        eye = self._eye()
        moving = self._moving_owners()
        axis = (
            _normalize(VERTEX_COORDS[self._anim.move.vertex])
            if self._anim is not None
            else (0.0, 0.0, 1.0)
        )
        angle = self._current_angle()

        body_items = []
        for face in range(4):
            normal = FACE_NORMALS[face]
            if _dot(normal, eye) <= 1e-6:
                continue
            names = (name for name in VERTEX_NAMES if name != FACE_NAMES[face])
            points = [VERTEX_COORDS[name] for name in names]
            projected = [self._project(point)[0] for point in points]
            depth = sum(_dot(point, eye) for point in points) / 3.0
            factor = 0.65 + 0.35 * max(0.0, _dot(normal, _LIGHT))
            body_items.append(
                (depth, QPolygonF(projected), _shade(_BODY_COLOR, factor))
            )
        body_items.sort(key=lambda item: item[0])
        painter.setPen(QPen(QColor("#07090C"), 1.2))
        for _depth, polygon, color in body_items:
            painter.setBrush(QBrush(color))
            painter.drawPolygon(polygon)

        sticker_items = []
        for face in range(4):
            for triangle in FACE_TRIANGLES[face]:
                owner_key = (triangle.kind, triangle.owner)
                is_moving = owner_key in moving
                normal = FACE_NORMALS[face]
                points = list(triangle.points)
                if is_moving:
                    points = [
                        _rotate(point, axis, angle) for point in points
                    ]
                    normal = _rotate(normal, axis, angle)
                if _dot(normal, eye) <= 1e-6:
                    continue

                center = (
                    sum(point[0] for point in points) / 3.0,
                    sum(point[1] for point in points) / 3.0,
                    sum(point[2] for point in points) / 3.0,
                )
                inset_points = [
                    (
                        center[0] + (point[0] - center[0]) * _STICKER_INSET,
                        center[1] + (point[1] - center[1]) * _STICKER_INSET,
                        center[2] + (point[2] - center[2]) * _STICKER_INSET,
                    )
                    for point in points
                ]
                projected = [
                    self._project(point)[0] for point in inset_points
                ]
                depth = sum(_dot(point, eye) for point in points) / 3.0
                color = QColor(
                    COLOR_HEX[sticker_color_at(self.state, face, triangle.slot)]
                )
                factor = 0.78 + 0.22 * max(0.0, _dot(normal, _LIGHT))
                sticker_items.append(
                    (depth, QPolygonF(projected), _shade(color, factor))
                )

        sticker_items.sort(key=lambda item: item[0])
        painter.setPen(QPen(QColor("#090B0F"), 1.0))
        for _depth, polygon, color in sticker_items:
            painter.setBrush(QBrush(color))
            painter.drawPolygon(polygon)

        painter.end()

    def sizeHint(self) -> QSize:
        return QSize(520, 560)

    # ------------------------------------------------------------------ 鼠标
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (
                event.position().x(),
                event.position().y(),
                self._yaw,
                self._pitch,
            )
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            x0, y0, yaw0, pitch0 = self._drag
            dx = event.position().x() - x0
            dy = event.position().y() - y0
            self._yaw = (yaw0 - dx * 0.4) % 360.0
            self._pitch = max(-85.0, min(85.0, pitch0 + dy * 0.4))
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.unsetCursor()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.reset_view()
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        steps = event.angleDelta().y() / 120.0
        self._zoom = max(0.5, min(2.5, self._zoom * (1.1 ** steps)))
        self.update()
        event.accept()


class PyraminxNet(QWidget):
    """四面展开图：2x2 排列的四个三角形面。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = solved_state()
        self.setMinimumSize(280, 260)

    def set_state(self, state: PyraminxState) -> None:
        self.state = state
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0F1319"))

        colors = face_colors(self.state)
        width, height = self.width(), self.height()
        cell_w = width / 2.0
        cell_h = height / 2.0
        triangle_h = min(cell_h - 30, cell_w * 0.866)
        triangle_w = triangle_h / 0.866
        font = QFont()
        font.setPointSize(9)
        painter.setFont(font)
        painter.setPen(QPen(QColor("#8C97A8")))

        for face in range(4):
            col = face % 2
            row = face // 2
            ox = col * cell_w + (cell_w - triangle_w) / 2.0
            oy = row * cell_h + (cell_h - triangle_h) / 2.0 + 8
            vertices = (
                (ox + triangle_w / 2.0, oy),
                (ox, oy + triangle_h),
                (ox + triangle_w, oy + triangle_h),
            )
            painter.drawText(
                QRectF(ox, oy - 14, triangle_w, 12),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                FACE_NAMES[face],
            )
            for triangle in FACE_TRIANGLES[face]:
                points = []
                for triple in triangle.bary:
                    i, j, k = triple
                    x = (
                        i * vertices[0][0]
                        + j * vertices[1][0]
                        + k * vertices[2][0]
                    ) / 3.0
                    y = (
                        i * vertices[0][1]
                        + j * vertices[1][1]
                        + k * vertices[2][1]
                    ) / 3.0
                    points.append(QPointF(x, y))
                painter.setPen(QPen(QColor("#252B36"), 0.9))
                painter.setBrush(
                    QBrush(QColor(COLOR_HEX[colors[face][triangle.slot]]))
                )
                painter.drawPolygon(QPolygonF(points))

        painter.end()

    def sizeHint(self) -> QSize:
        return QSize(320, 300)
