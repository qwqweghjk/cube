"""二阶魔方的伪 3D 视图与六面展开图（QPainter）。

视图不依赖 OpenGL：把 8 个角块和 24 张贴纸投影成多边形，按深度从远到近
绘制。第一版先把界面和交互跑通，后续可以替换成与三阶一致的 OpenGL 视图。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QBrush, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from core.enums import COLOR_HEX
from core.moves import Move, blocks_in_layer
from cube2.core import (
    CORNER_SLOTS,
    STICKER_AT,
    Cube2State,
    apply_move,
    apply_symmetry,
    face_net_colors,
    random_scramble,
    solved_state,
    sticker_color,
)

#: 块中心到原点的距离（二阶块中心在 ±0.5）
BLOCK_CENTER = 0.5
#: 块半边长
BLOCK_HALF = 0.48
#: 贴纸半边长（比三阶更贴近块边缘，视觉上贴纸更大、缝隙更小）
STICKER_HALF = 0.45
#: 贴纸比块表面略向外抬一点，避免和块面共面
STICKER_LIFT = 0.004

#: 六个面：(法向, u, v)，与 render/mesh.py 一致
_FACES = (
    ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
    ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
)

_NORMAL_TO_FACE = {
    (1.0, 0.0, 0.0): "R",
    (-1.0, 0.0, 0.0): "L",
    (0.0, 1.0, 0.0): "F",
    (0.0, -1.0, 0.0): "B",
    (0.0, 0.0, 1.0): "U",
    (0.0, 0.0, -1.0): "D",
}

_BODY_COLOR = QColor("#151A21")
_BACKGROUND = QColor("#0A0D12")
_LIGHT = (0.38, 0.50, 0.82)


def _normalize(vector):
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return tuple(value / length for value in vector)


_LIGHT = _normalize(_LIGHT)


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _rotate(vector, axis: int, angle: float):
    """绕 +axis 旋转 angle 弧度，规则与 core.moves.rotate_vector 一致。"""
    p, q = (axis + 1) % 3, (axis + 2) % 3
    values = list(vector)
    c, s = math.cos(angle), math.sin(angle)
    u, v = values[p], values[q]
    values[p] = u * c - v * s
    values[q] = u * s + v * c
    return tuple(values)


def _shade(color: QColor, factor: float) -> QColor:
    factor = max(0.55, min(1.15, factor))
    return QColor(
        min(255, int(color.red() * factor)),
        min(255, int(color.green() * factor)),
        min(255, int(color.blue() * factor)),
    )


@dataclass
class _Turn:
    move: Move
    duration: float
    elapsed: float = 0.0


class Cube2View(QWidget):
    """二阶魔方的拖拽旋转 / 缩放 / 转层动画视图。"""

    stateChanged = Signal()
    turnFinished = Signal()
    queueFinished = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = solved_state()
        self._yaw = 45.0
        self._pitch = math.degrees(math.atan(1.0 / math.sqrt(2.0)))
        self._zoom = 1.0
        self._anim: _Turn | None = None
        self._queue: list[tuple[Move, float]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._drag = None
        self.setMinimumSize(320, 320)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(False)

    # ------------------------------------------------------------------ 状态
    @property
    def busy(self) -> bool:
        return self._anim is not None or bool(self._queue)

    def set_state(self, state: Cube2State) -> None:
        self._anim = None
        self._queue.clear()
        self._timer.stop()
        self.state = state
        self.update()
        self.stateChanged.emit()

    def reset_state(self) -> None:
        self.set_state(solved_state())

    def apply_symmetry_instant(self, symmetry) -> None:
        self.set_state(apply_symmetry(self.state, symmetry))

    # ------------------------------------------------------------------ 动作
    def turn(self, move: Move, duration: float = 0.22) -> None:
        self._queue.append((move, max(0.02, duration)))
        if self._anim is None:
            self._start_next()

    def play_moves(self, moves, duration: float = 0.22) -> None:
        for move in moves:
            self.turn(move, duration)

    def scramble(self, count: int = 20, duration: float = 0.06):
        moves = random_scramble(count)
        self.play_moves(moves, duration)
        return moves

    def finish_all(self) -> bool:
        """立即完成当前动画和队列里的所有动作。"""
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
        """完成当前一步，丢弃队列。"""
        if self._anim is not None:
            self.state = apply_move(self.state, self._anim.move)
            self._anim = None
        self._queue.clear()
        self._timer.stop()
        self.update()
        self.stateChanged.emit()

    def reset_view(self) -> None:
        self._yaw = 45.0
        self._pitch = math.degrees(math.atan(1.0 / math.sqrt(2.0)))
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

    # ------------------------------------------------------------------ 绘制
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
        scale = min(self.width(), self.height()) * 0.30 * self._zoom
        return (
            QPointF(
                self.width() / 2.0 + screen_x * scale,
                self.height() / 2.0 - screen_y * scale,
            ),
            depth,
        )

    def _moving_positions(self) -> set[int]:
        if self._anim is None:
            return set()
        return {
            index - 18
            for index in blocks_in_layer(self._anim.move)
            if 18 <= index < 26
        }

    def _current_angle(self) -> float:
        if self._anim is None:
            return 0.0
        t = min(1.0, self._anim.elapsed / self._anim.duration)
        t = t * t * (3.0 - 2.0 * t)  # smoothstep
        return self._anim.move.angle * t

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), _BACKGROUND)

        eye = self._eye()
        moving = self._moving_positions()
        axis = self._anim.move.axis if self._anim is not None else 0
        angle = self._current_angle()

        items = []
        for position in range(8):
            slot = CORNER_SLOTS[position]
            center = tuple(value * BLOCK_CENTER for value in slot.coord)
            outer = set(slot.code)
            rotate_block = position in moving

            for normal, u, v in _FACES:
                n = _rotate(normal, axis, angle) if rotate_block else normal
                uu = _rotate(u, axis, angle) if rotate_block else u
                vv = _rotate(v, axis, angle) if rotate_block else v
                c = _rotate(center, axis, angle) if rotate_block else center

                if _dot(n, eye) <= 1e-6:
                    continue

                corners = []
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    point = (
                        c[0] + n[0] * BLOCK_HALF + (uu[0] * su + vv[0] * sv) * BLOCK_HALF,
                        c[1] + n[1] * BLOCK_HALF + (uu[1] * su + vv[1] * sv) * BLOCK_HALF,
                        c[2] + n[2] * BLOCK_HALF + (uu[2] * su + vv[2] * sv) * BLOCK_HALF,
                    )
                    corners.append(point)

                projected = [self._project(point)[0] for point in corners]
                depth = sum(_dot(point, eye) for point in corners) / 4.0
                factor = 0.72 + 0.28 * max(0.0, _dot(n, _LIGHT)) + 0.08 * max(
                    0.0, _dot(n, eye)
                )
                items.append(
                    (depth, QPolygonF(projected), _shade(_BODY_COLOR, factor), 1)
                )

                face = _NORMAL_TO_FACE.get(normal)
                if face not in outer:
                    continue
                local = STICKER_AT[position][face]
                color = QColor(COLOR_HEX[sticker_color(self.state, local)])
                sticker_center = (
                    c[0] + n[0] * (BLOCK_HALF + STICKER_LIFT),
                    c[1] + n[1] * (BLOCK_HALF + STICKER_LIFT),
                    c[2] + n[2] * (BLOCK_HALF + STICKER_LIFT),
                )
                sticker_corners = []
                for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    point = (
                        sticker_center[0] + (uu[0] * su + vv[0] * sv) * STICKER_HALF,
                        sticker_center[1] + (uu[1] * su + vv[1] * sv) * STICKER_HALF,
                        sticker_center[2] + (uu[2] * su + vv[2] * sv) * STICKER_HALF,
                    )
                    sticker_corners.append(point)
                sticker_projected = [
                    self._project(point)[0] for point in sticker_corners
                ]
                sticker_depth = sum(
                    _dot(point, eye) for point in sticker_corners
                ) / 4.0
                sticker_factor = 0.80 + 0.20 * max(0.0, _dot(n, _LIGHT))
                items.append(
                    (
                        sticker_depth + 0.001,
                        QPolygonF(sticker_projected),
                        _shade(color, sticker_factor),
                        2,
                    )
                )

        items.sort(key=lambda item: item[0])
        for _depth, polygon, color, kind in items:
            if kind == 2:
                painter.setPen(QPen(QColor("#090B0F"), 1.1))
            else:
                painter.setPen(QPen(QColor("#0B0E13"), 0.9))
            painter.setBrush(QBrush(color))
            painter.drawPolygon(polygon)

        painter.end()

    def sizeHint(self) -> QSize:
        return QSize(520, 520)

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


class Cube2Net(QWidget):
    """六面 2x2 展开图。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = solved_state()
        self.setMinimumSize(260, 210)

    def set_state(self, state: Cube2State) -> None:
        self.state = state
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0F1319"))

        colors = face_net_colors(self.state)
        width = self.width()
        height = self.height()
        cell = min((width - 48) / 8.0, (height - 54) / 6.0)
        face_gap = max(4.0, cell * 0.15)
        face_size = cell * 2.0
        total_w = face_size * 4.0 + face_gap * 3.0
        total_h = face_size * 3.0 + face_gap * 2.0
        ox = (width - total_w) / 2.0
        oy = (height - total_h) / 2.0

        positions = {
            "U": (1, 0),
            "L": (0, 1),
            "F": (1, 1),
            "R": (2, 1),
            "B": (3, 1),
            "D": (1, 2),
        }
        label_font = QFont()
        label_font.setPointSize(8)
        painter.setFont(label_font)
        painter.setPen(QPen(QColor("#8C97A8")))
        for face, (col, row) in positions.items():
            fx = ox + col * (face_size + face_gap)
            fy = oy + row * (face_size + face_gap)
            painter.drawText(
                QRectF(fx, fy - 13, face_size, 12),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                face,
            )
            for r in range(2):
                for c in range(2):
                    rect = QRectF(
                        fx + c * cell + 1,
                        fy + r * cell + 1,
                        cell - 2,
                        cell - 2,
                    )
                    painter.setPen(QPen(QColor("#252B36"), 1.0))
                    painter.setBrush(QBrush(QColor(COLOR_HEX[colors[face][r][c]])))
                    painter.drawRoundedRect(rect, 3.0, 3.0)

        painter.end()

    def sizeHint(self) -> QSize:
        return QSize(300, 240)
