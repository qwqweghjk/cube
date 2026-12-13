"""启动选择窗口：三阶 / 简易三阶 / 二阶 / 金字塔。"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from core.enums import COLOR_HEX, Color
from pyraminx.core import FACE_COLORS, FACE_NORMALS, FACE_TRIANGLES
from ui.theme import current


class _CubePreview(QWidget):
    """启动卡片里的等轴测小魔方（只看 U / F / R 三个面）。"""

    def __init__(self, size: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.size = int(size)
        self.setFixedSize(170, 160)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        width, height = self.width(), self.height()
        cx, cy = width / 2.0, height * 0.50
        scale = min(width, height) * 0.28
        n = self.size

        def project(x: float, y: float, z: float) -> QPointF:
            sx = (x - y) * 0.8660254
            sy = (x + y) * 0.5 - z
            return QPointF(cx + sx * scale, cy + sy * scale)

        def draw_face(corners, color: QColor) -> None:
            painter.setPen(QPen(QColor("#0B0E13"), 1.0))
            painter.setBrush(color)
            painter.drawPolygon(QPolygonF(corners))

        for i in range(n):
            for j in range(n):
                x0, x1 = i / n, (i + 1) / n
                y0, y1 = j / n, (j + 1) / n
                draw_face(
                    [
                        project(x0, y0, 1.0),
                        project(x1, y0, 1.0),
                        project(x1, y1, 1.0),
                        project(x0, y1, 1.0),
                    ],
                    QColor(COLOR_HEX[Color.U]),
                )
        for i in range(n):
            for k in range(n):
                x0, x1 = i / n, (i + 1) / n
                z0, z1 = k / n, (k + 1) / n
                draw_face(
                    [
                        project(x0, 1.0, z0),
                        project(x1, 1.0, z0),
                        project(x1, 1.0, z1),
                        project(x0, 1.0, z1),
                    ],
                    QColor(COLOR_HEX[Color.F]),
                )
        for j in range(n):
            for k in range(n):
                y0, y1 = j / n, (j + 1) / n
                z0, z1 = k / n, (k + 1) / n
                draw_face(
                    [
                        project(1.0, y0, z0),
                        project(1.0, y1, z0),
                        project(1.0, y1, z1),
                        project(1.0, y0, z1),
                    ],
                    QColor(COLOR_HEX[Color.R]),
                )

        painter.end()


class _PyramidPreview(QWidget):
    """启动卡片里的等轴测小金字塔（三个可见面）。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(170, 160)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        width, height = self.width(), self.height()
        yaw = math.radians(20.0)
        pitch = math.radians(70.0)
        eye = (
            math.cos(pitch) * math.sin(yaw),
            math.cos(pitch) * math.cos(yaw),
            math.sin(pitch),
        )
        scale = min(width, height) * 0.38

        def dot(a, b):
            return sum(x * y for x, y in zip(a, b))

        def project(point):
            x, y, z = point
            x1 = x * math.cos(yaw) - y * math.sin(yaw)
            y1 = x * math.sin(yaw) + y * math.cos(yaw)
            screen_y = z * math.cos(pitch) - y1 * math.sin(pitch)
            return QPointF(
                width / 2.0 + x1 * scale,
                height * 0.52 - screen_y * scale,
            )

        items = []
        for face in range(4):
            normal = FACE_NORMALS[face]
            if dot(normal, eye) <= 1e-6:
                continue
            for triangle in FACE_TRIANGLES[face]:
                points = list(triangle.points)
                center = (
                    sum(point[0] for point in points) / 3.0,
                    sum(point[1] for point in points) / 3.0,
                    sum(point[2] for point in points) / 3.0,
                )
                inset = [
                    (
                        center[0] + (point[0] - center[0]) * 0.86,
                        center[1] + (point[1] - center[1]) * 0.86,
                        center[2] + (point[2] - center[2]) * 0.86,
                    )
                    for point in points
                ]
                depth = sum(dot(point, eye) for point in points) / 3.0
                color = QColor(COLOR_HEX[FACE_COLORS[face]])
                items.append(
                    (
                        depth,
                        QPolygonF([project(point) for point in inset]),
                        color,
                    )
                )

        items.sort(key=lambda item: item[0])
        painter.setPen(QPen(QColor("#090B0F"), 1.0))
        for _depth, polygon, color in items:
            painter.setBrush(color)
            painter.drawPolygon(polygon)

        painter.end()


class _LaunchCard(QFrame):
    """一张可点击的启动卡片。"""

    clicked = Signal()

    def __init__(
        self,
        key: str,
        preview: QWidget,
        title: str,
        subtitle: str,
        description: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("launchCard")
        self.key = key
        self.setFixedSize(280, 370)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._hover = False
        self._focused = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(6)
        layout.addWidget(preview, 0, Qt.AlignmentFlag.AlignHCenter)

        title_label = QLabel(title)
        title_label.setObjectName("launchTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(title_label)

        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("launchSub")
        subtitle_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(subtitle_label)

        description_label = QLabel(description)
        description_label.setObjectName("launchDesc")
        description_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        description_label.setWordWrap(True)
        layout.addWidget(description_label)

        layout.addStretch(1)
        self._apply_style()

    def enterEvent(self, event) -> None:
        self._hover = True
        self._apply_style()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._apply_style()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        self._focused = True
        self._apply_style()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._focused = False
        self._apply_style()
        super().focusOutEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def _apply_style(self) -> None:
        theme = current()
        if self._hover:
            background = theme.card_active_bg
            border = theme.accent_strong
        elif self._focused:
            background = theme.card_bg
            border = theme.accent
        else:
            background = theme.card_bg
            border = theme.border_soft
        self.setStyleSheet(
            f"QFrame#launchCard {{ background: {background};"
            f" border: 2px solid {border}; border-radius: 14px; }}"
            f"QLabel#launchTitle {{ color: {theme.title}; font-size: 20px;"
            f" font-weight: 700; }}"
            f"QLabel#launchSub {{ color: {theme.accent}; font-size: 12px;"
            f" font-weight: 600; }}"
            f"QLabel#launchDesc {{ color: {theme.dim}; font-size: 11px; }}"
        )


class LaunchDialog(QDialog):
    """程序启动时的魔方选择窗口。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.choice: str | None = None
        self.setWindowTitle("魔方空间 · 选择魔方")
        self.setModal(True)
        self.setFixedSize(1260, 560)

        theme = current()
        self.setStyleSheet(f"QDialog {{ background: {theme.window_bg}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 26, 30, 20)
        layout.setSpacing(6)

        title = QLabel("选择魔方")
        title.setStyleSheet(
            f"color: {theme.title}; font-size: 26px; font-weight: 700;"
        )
        layout.addWidget(title)

        subtitle = QLabel(
            "三阶完整功能 · 简易三阶 · 二阶双向 DFS · 金字塔任意拓扑求解"
        )
        subtitle.setStyleSheet(f"color: {theme.dim}; font-size: 12px;")
        layout.addWidget(subtitle)

        layout.addSpacing(14)

        cards = QHBoxLayout()
        cards.setSpacing(20)
        card3 = _LaunchCard(
            "cube3",
            _CubePreview(3, self),
            "三阶魔方",
            "3×3×3 · 54 张贴纸",
            "求解器 / 多空间 / 旋转序列 / 动画脚本\n完整功能",
            self,
        )
        simple3 = _LaunchCard(
            "cube3-simple",
            _CubePreview(3, self),
            "简易三阶",
            "3×3×3 · 54 张贴纸",
            "打乱 / 手动转 / 求解 / 播放\n核心功能精简版",
            self,
        )
        card2 = _LaunchCard(
            "cube2",
            _CubePreview(2, self),
            "二阶魔方",
            "2×2×2 · 24 张贴纸",
            "固定 DBL 角 + 双向 DFS\n轻量实验模块",
            self,
        )
        pyramid = _LaunchCard(
            "pyraminx",
            _PyramidPreview(self),
            "金字塔魔方",
            "4 面 · 36 张贴纸",
            "4 尖端 + 4 中心 + 6 棱块\n任意拓扑框架 · 双向 DFS",
            self,
        )
        cards.addWidget(card3)
        cards.addWidget(simple3)
        cards.addWidget(card2)
        cards.addWidget(pyramid)
        layout.addLayout(cards)

        layout.addStretch(1)
        hint = QLabel("点击卡片进入 · 回车打开 · 按 Esc 退出")
        hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        hint.setStyleSheet(f"color: {theme.dim}; font-size: 11px;")
        layout.addWidget(hint)

        card3.clicked.connect(lambda: self._choose("cube3"))
        simple3.clicked.connect(lambda: self._choose("cube3-simple"))
        card2.clicked.connect(lambda: self._choose("cube2"))
        pyramid.clicked.connect(lambda: self._choose("pyraminx"))

        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.move(
                available.center().x() - self.width() // 2,
                available.center().y() - self.height() // 2,
            )

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()
