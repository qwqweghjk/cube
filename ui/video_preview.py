"""录制预览窗口：实时显示最终合成画面（含网格与字幕）。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout


class VideoPreviewWindow(QDialog):
    """置顶小窗口，只负责显示录制器发来的合成帧。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("录制预览")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.resize(720, 420)
        self.setMinimumSize(320, 200)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        self.label = QLabel("等待录制画面…")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setMinimumSize(1, 1)
        self.label.setStyleSheet(
            "background:#10141b; color:#aab3c0;"
        )
        layout.addWidget(self.label, 1)

        self._image: QImage | None = None

    def set_frame(self, image: QImage) -> None:
        """接收一帧最终合成画面。"""
        self._image = image
        self._refresh_pixmap()

    def _refresh_pixmap(self) -> None:
        if self._image is None or self._image.isNull():
            return
        pixmap = QPixmap.fromImage(self._image)
        target = self.label.size()
        if target.width() <= 1 or target.height() <= 1:
            return
        self.label.setPixmap(
            pixmap.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_pixmap()
