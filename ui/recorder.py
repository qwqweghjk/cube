"""把指定空间的魔方画面录成循环播放的 GIF。

用固定帧率抓取 QOpenGLWidget 的画面，停止时用 Pillow 合成 GIF。
只录魔方视图本身，不含侧栏、展开图和状态面板。
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

#: 录制帧率
FRAME_FPS = 20
#: 单次录制上限（秒），避免帧越攒越多占用内存
MAX_SECONDS = 60


class GifRecorder(QObject):
    """录制一个 CubeGLWidget 的动画并保存为 GIF。"""

    #: 达到时长上限时发出，界面据此自动停止并保存
    limitReached = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._view = None
        self._frames: list[QImage] = []
        self._timer = QTimer(self)
        self._timer.setInterval(1000 // FRAME_FPS)
        self._timer.timeout.connect(self._grab_frame)
        self._max_frames = FRAME_FPS * MAX_SECONDS

    @property
    def recording(self) -> bool:
        return self._timer.isActive()

    def start(self, view) -> None:
        """开始录制指定视图。"""
        self._view = view
        self._frames.clear()
        self._timer.start()

    def stop(self, path) -> Path | None:
        """停止录制并把已抓取的帧保存成 GIF；没有画面时返回 None。"""
        self._timer.stop()
        view = self._view
        self._view = None  # 先断开，避免补帧时再次触发 limitReached
        if view is None:
            return None
        image = self._capture(view)  # 补一帧停止瞬间的画面
        if image is not None:
            self._frames.append(image)
        if not self._frames:
            return None

        frames = self._normalized_frames()
        self._frames.clear()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        frames[0].save(
            path,
            save_all=True,
            append_images=frames[1:],
            duration=1000 // FRAME_FPS,
            loop=0,
            optimize=True,
        )
        return path

    def _grab_frame(self) -> None:
        if self._view is None:
            return
        image = self._capture(self._view)
        if image is None:
            return
        self._frames.append(image)
        if len(self._frames) >= self._max_frames:
            self._timer.stop()
            self.limitReached.emit()

    @staticmethod
    def _capture(view) -> QImage | None:
        """抓一帧（统一成 RGB888）；视图还没准备好时返回 None。"""
        image = view.grabFramebuffer()
        if image.isNull():
            return None
        return image.convertToFormat(QImage.Format.Format_RGB888).copy()

    def _normalized_frames(self) -> list[Image.Image]:
        """QImage -> Pillow 图片；尺寸不一致的帧统一缩放到第一帧大小。"""
        first_size = (self._frames[0].width(), self._frames[0].height())
        images = []
        for frame in self._frames:
            image = _to_pil(frame)
            if (image.width, image.height) != first_size:
                image = image.resize(first_size, Image.Resampling.LANCZOS)
            images.append(image)
        return images


def _to_pil(image: QImage) -> Image.Image:
    """QImage（RGB888）-> Pillow Image。"""
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    width, height = image.width(), image.height()
    stride = image.bytesPerLine()
    data = bytes(image.constBits()[: image.sizeInBytes()])
    if stride != width * 3:
        data = b"".join(
            data[row * stride : row * stride + width * 3] for row in range(height)
        )
        stride = width * 3
    return Image.frombytes("RGB", (width, height), data[: stride * height])
