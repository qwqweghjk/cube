"""六面展开图。

布局按需求文档：白色面在上、黄色面在下，中间一行从左到右是
橙 L、绿 F、红 R、蓝 B；每个面 3×3 共 9 张贴纸，全部 54 张。

- 显示模式：只反映魔方状态
- 选择模式：点击贴纸发 `stickerClicked`，右键发 `stickerRightClicked`
- 填色模式：见 `set_fill_color`
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from core.enums import COLOR_HEX, Color
from core.layout import FACE_ORDER, solved_sticker_colors
from ui.theme import Theme, current

#: 面在展开图里的 (列, 行)，整体是 4 列 × 3 行
FACE_POS = {
    "U": (1, 0),
    "L": (0, 1),
    "F": (1, 1),
    "R": (2, 1),
    "B": (3, 1),
    "D": (1, 2),
}

MODE_DISPLAY = "display"
MODE_SELECT = "select"
MODE_FILL = "fill"

#: 未填色贴纸的底色
UNFILLED_HEX = "#EFF1F4"


class FaceNetWidget(QWidget):
    """六面展开图控件（54 格）。"""

    stickerClicked = Signal(int)
    stickerRightClicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._colors: list[Color | None] = [None] * 54
        #: 填色模式自己的一份配色，不随魔方变化
        self._fill_colors: list[Color | None] = [None] * 54
        self._selected: set[int] = set()
        self._mode = MODE_DISPLAY
        self._theme: Theme = current()
        self.setMinimumSize(200, 160)

    # ------------------------------------------------------------------ 接口
    def set_colors(self, colors) -> None:
        self._colors = list(colors)
        self.update()

    def set_selected(self, indices) -> None:
        new = set(indices)
        if new != self._selected:
            self._selected = new
            self.update()

    def set_mode(self, mode: str) -> None:
        if mode not in (MODE_DISPLAY, MODE_SELECT, MODE_FILL):
            mode = MODE_DISPLAY
        if mode == self._mode:
            return
        self._mode = mode
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if mode != MODE_DISPLAY
            else Qt.CursorShape.ArrowCursor
        )
        self.update()

    @property
    def mode(self) -> str:
        return self._mode

    def color_at(self, index: int):
        if 0 <= index < len(self._colors):
            return self._colors[index]
        return None

    # -------------------------------------------------------------- 填色
    def begin_fill(self) -> None:
        """进入填色模式：从当前魔方状态复制一份配色。"""
        self._fill_colors = list(self._colors)
        self.update()

    def fill_colors(self) -> list[Color | None]:
        return list(self._fill_colors)

    def set_fill_color(self, index: int, color: Color | None) -> None:
        if 0 <= index < len(self._fill_colors):
            self._fill_colors[index] = color
            self.update()

    def clear_fill(self) -> None:
        self._fill_colors = [None] * 54
        self.update()

    def restore_standard(self) -> None:
        self._fill_colors = solved_sticker_colors()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(240, 180)

    # ------------------------------------------------------------------ 布局
    def _layout(self) -> tuple[float, float, float]:
        cell = min(self.width() / 4.0, self.height() / 3.0)
        ox = (self.width() - 4.0 * cell) / 2.0
        oy = (self.height() - 3.0 * cell) / 2.0
        return cell, ox, oy

    def _sticker_rects(self) -> list[QRectF]:
        cell, ox, oy = self._layout()
        pad = cell * 0.07
        gap = cell * 0.03
        size = (cell - 2.0 * pad - 2.0 * gap) / 3.0
        rects: list[QRectF] = [QRectF()] * 54
        for face in FACE_ORDER:
            col, row = FACE_POS[face]
            fx = ox + col * cell + pad
            fy = oy + row * cell + pad
            base = FACE_ORDER.index(face) * 9
            for r in range(3):
                for c in range(3):
                    rects[base + r * 3 + c] = QRectF(
                        fx + c * (size + gap), fy + r * (size + gap), size, size
                    )
        return rects

    def _index_at(self, pos) -> int | None:
        for index, rect in enumerate(self._sticker_rects()):
            if rect.contains(pos):
                return index
        return None

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.update()

    # ------------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        theme = self._theme
        painter.fillRect(self.rect(), QColor(theme.window_bg))

        cell, ox, oy = self._layout()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.input_bg))
        for face in FACE_ORDER:
            col, row = FACE_POS[face]
            painter.drawRoundedRect(
                QRectF(
                    ox + col * cell + 1.0,
                    oy + row * cell + 1.0,
                    cell - 2.0,
                    cell - 2.0,
                ),
                cell * 0.08,
                cell * 0.08,
            )

        filling = self._mode == MODE_FILL
        colors = self._fill_colors if filling else self._colors
        rects = self._sticker_rects()
        for index, rect in enumerate(rects):
            selected = self._mode == MODE_SELECT and index in self._selected
            self._paint_sticker(
                painter,
                rect,
                colors[index] if index < len(colors) else None,
                selected,
            )

        painter.end()

    def _paint_sticker(self, painter, rect: QRectF, color, selected: bool) -> None:
        if rect.width() <= 1.0:
            return
        radius = rect.width() * 0.18
        if color is None:
            painter.setBrush(QColor(UNFILLED_HEX))
            painter.setPen(QPen(QColor(0, 0, 0, 70), 1.0))
        else:
            painter.setBrush(QColor(COLOR_HEX[color]))
            painter.setPen(QPen(QColor(0, 0, 0, 60), 1.0))
        painter.drawRoundedRect(rect, radius, radius)

        if color is None:
            pen = QPen(QColor(self._theme.dim), max(1.3, rect.width() * 0.09))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            margin = rect.width() * 0.28
            painter.drawLine(
                rect.left() + margin,
                rect.center().y(),
                rect.right() - margin,
                rect.center().y(),
            )
            painter.drawLine(
                rect.center().x(),
                rect.top() + margin,
                rect.center().x(),
                rect.bottom() - margin,
            )

        if selected:
            pen = QPen(QColor(self._theme.accent_strong), max(1.6, rect.width() * 0.10))
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-2.0, -2.0, 2.0, 2.0), radius + 2.0, radius + 2.0)

    # ------------------------------------------------------------------ 事件
    def mousePressEvent(self, event) -> None:
        if self._mode == MODE_DISPLAY:
            super().mousePressEvent(event)
            return
        index = self._index_at(event.position())
        if index is None:
            super().mousePressEvent(event)
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.stickerClicked.emit(index)
        elif event.button() == Qt.MouseButton.RightButton:
            self.stickerRightClicked.emit(index)
