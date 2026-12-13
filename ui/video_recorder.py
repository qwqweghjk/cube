"""脚本录屏：抓取空间 / 窗口 / 面板，合成带字幕和系统声音的 MP4。

抓帧在 Qt 主线程完成，编码和录音各用一个后台线程。停止时先结束视频
编码，再用 ffmpeg 把 WAV 音轨合成到 MP4 里。临时文件放在 ``cache/``。
"""

from __future__ import annotations

import math
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import warnings
import wave
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from ui.app_settings import APP_ROOT

#: 录制帧率
FPS = 20
#: 输出画布上限（录制优先清晰度）
MAX_WIDTH = 2560
MAX_HEIGHT = 1440
#: 画面之间的间隔和四周留白
GAP = 8
MARGIN = 12
#: 录音采样率
SAMPLE_RATE = 48000
AUDIO_CHUNK = SAMPLE_RATE // 20  # 50 ms

BACKGROUND = QColor("#10141b")
SUBTITLE_BG = QColor(8, 10, 14, 240)
SUBTITLE_FG = QColor("#f5f7fa")

#: Windows 文件名里不允许出现的字符
INVALID_FILENAME_CHARS = '<>:"/\\|?*'
#: Windows 保留设备名，不能直接作为文件名
RESERVED_FILENAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
#: 用户指定文件名主体的最大长度
MAX_FILENAME_STEM = 80


def safe_filename(name: str) -> str:
    """把用户写的文件名清洗成安全的 Windows 文件名主体（不含扩展名）。"""
    text = str(name or "").strip()
    if text.lower().endswith(".mp4"):
        text = text[:-4]
    cleaned = "".join(
        "_" if char in INVALID_FILENAME_CHARS or ord(char) < 32 else char
        for char in text
    )
    cleaned = cleaned.strip(" .")
    if not cleaned:
        return ""
    if cleaned.split(".")[0].upper() in RESERVED_FILENAMES:
        cleaned = f"_{cleaned}"
    return cleaned[:MAX_FILENAME_STEM].rstrip(" .")


def subtitle_font_px(width: int) -> int:
    """字幕基准字号：随画面宽度变化，限制在 16~30 像素。"""
    return max(16, min(30, int(width) // 50))

Crop = tuple[float, float, float, float]


@dataclass(frozen=True)
class GridLayout:
    cols: int
    rows: int
    col_widths: tuple[int, ...]
    row_heights: tuple[int, ...]
    width: int
    height: int
    subtitle_h: int


@dataclass
class CaptureTarget:
    name: str
    widget: object
    crop: Crop | None
    is_gl: bool
    #: 魔方空间按名称跟随；空间被删除后重建也能继续录
    space_name: str | None = None
    #: “当前空间”随主空间切换
    follow_current: bool = False


def grid_shape(count: int) -> tuple[int, int]:
    """目标数量 -> (列数, 行数)。"""
    count = max(1, int(count))
    cols = math.ceil(math.sqrt(count))
    rows = math.ceil(count / cols)
    return cols, rows


def crop_rect(width: int, height: int, crop: Crop | None) -> QRect:
    """百分比裁剪 -> 像素矩形；未指定时返回整幅画面。"""
    if crop is None:
        return QRect(0, 0, width, height)
    x, y, w, h = crop
    left = int(round(width * x / 100.0))
    top = int(round(height * y / 100.0))
    right = int(round(width * (x + w) / 100.0))
    bottom = int(round(height * (y + h) / 100.0))
    return QRect(
        left,
        top,
        max(1, right - left),
        max(1, bottom - top),
    )


def build_layout(images: list[QImage]) -> GridLayout:
    """按首帧尺寸计算网格：每列取最宽、每行取最高，空位自动压缩。"""
    cols, rows = grid_shape(len(images))
    col_widths = [64] * cols
    row_heights = [64] * rows
    for index, image in enumerate(images):
        row, col = divmod(index, cols)
        col_widths[col] = max(col_widths[col], image.width())
        row_heights[row] = max(row_heights[row], image.height())

    max_inner_w = MAX_WIDTH - 2 * MARGIN
    max_inner_h = MAX_HEIGHT - 2 * MARGIN
    inner_w = sum(col_widths) + (cols - 1) * GAP
    inner_h = sum(row_heights) + (rows - 1) * GAP
    scale = min(
        1.0,
        max_inner_w / max(1, inner_w),
        max_inner_h / max(1, inner_h),
    )
    col_widths = [max(64, int(width * scale)) for width in col_widths]
    row_heights = [max(64, int(height * scale)) for height in row_heights]
    width = 2 * MARGIN + sum(col_widths) + (cols - 1) * GAP
    font_px = subtitle_font_px(width)
    # 至少容纳两行字幕，避免上下两行被字幕条裁掉。
    subtitle_h = max(72, int(font_px * 1.35 * 2 + 16))
    height = (
        2 * MARGIN
        + sum(row_heights)
        + (rows - 1) * GAP
        + subtitle_h
    )
    # H.264 要求宽高为偶数
    width += width % 2
    height += height % 2
    return GridLayout(
        cols=cols,
        rows=rows,
        col_widths=tuple(col_widths),
        row_heights=tuple(row_heights),
        width=width,
        height=height,
        subtitle_h=subtitle_h,
    )


def image_bytes(image: QImage) -> bytes:
    """QImage -> 紧凑的 RGB888 字节流。"""
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    width, height = image.width(), image.height()
    stride = image.bytesPerLine()
    data = bytes(image.constBits()[: image.sizeInBytes()])
    if stride == width * 3:
        return data[: stride * height]
    return b"".join(
        data[row * stride : row * stride + width * 3]
        for row in range(height)
    )


class VideoRecorder(QObject):
    """录屏控制器；由主窗口注入目标解析和字幕来源。"""

    #: 最终合成画面（已缩放），供录制预览窗口显示
    previewFrame = Signal(QImage)
    #: 开始 / 结束录制
    recordingChanged = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._targets: list[tuple[str, Crop | None]] = []
        self._resolver = None
        self._subtitle_provider = None
        self._output_dir = APP_ROOT / "recordings"
        #: 是否录制系统声音；关闭后只生成无音轨的视频
        self._audio_enabled = True
        self._recording = False
        self._paused = False
        self._pause_started = 0.0
        self._audio_paused = threading.Event()
        #: 录制开始后固定的画布尺寸 (宽, 高, 字幕条高)
        self._canvas_size: tuple[int, int, int] | None = None
        self._resolved: list[CaptureTarget] = []
        self._layout: GridLayout | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._on_tick)
        self._t0 = 0.0
        self._written = 0
        self._last_preview = 0.0
        self._queue: queue.Queue = queue.Queue(maxsize=90)
        self._encoder_thread: threading.Thread | None = None
        self._encoder_ready = threading.Event()
        self._encoder_error: str | None = None
        self._proc: subprocess.Popen | None = None
        self._audio_thread: threading.Thread | None = None
        self._audio_stop = threading.Event()
        self._audio_error: str | None = None
        self._temp_dir: Path | None = None
        self._video_path: Path | None = None
        self._audio_path: Path | None = None
        self._log_path: Path | None = None

    # ------------------------------------------------------------------ 配置
    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def audio_enabled(self) -> bool:
        return self._audio_enabled

    def set_audio_enabled(self, enabled: bool) -> None:
        """设置是否录制系统声音；对下一次 record start 生效。"""
        self._audio_enabled = bool(enabled)

    def pause(self) -> None:
        """暂停抓帧和录音写入；暂停时长不计入视频。"""
        if not self._recording or self._paused:
            return
        self._paused = True
        self._pause_started = time.monotonic()
        self._timer.stop()
        self._audio_paused.set()

    def resume(self) -> None:
        """从暂停处继续，视频时间轴跳过暂停时长。"""
        if not self._recording or not self._paused:
            return
        paused_for = time.monotonic() - self._pause_started
        self._t0 += paused_for
        self._paused = False
        self._audio_paused.clear()
        self._timer.start()

    def set_target_resolver(self, resolver) -> None:
        """resolver(名称) -> (QWidget, 显示名称)；未知名称抛 ValueError。"""
        self._resolver = resolver

    def set_subtitle_provider(self, provider) -> None:
        """返回当前字幕文本的函数。"""
        self._subtitle_provider = provider

    def set_output_dir(self, path) -> None:
        self._output_dir = Path(path)

    def clear_targets(self) -> None:
        self._targets.clear()
        if self._recording:
            self._resolved.clear()
            self._recompute_layout()

    def add_target(
        self, name: str, crop: Crop | None = None
    ) -> tuple[bool, str]:
        """加入一个录制目标；返回 (是否成功, 提示文字)。"""
        if self._resolver is None:
            return False, "当前环境不支持选择录制画面"
        name = (name or "").strip()
        if not name:
            return False, "录制画面名称不能为空"
        try:
            widget, label = self._resolver(name)
        except ValueError as exc:
            return False, str(exc)
        key = (label, crop)
        if key in self._targets:
            return True, f"录制画面已在列表中：{label}"
        space_name, follow_current = self._space_selector(label)
        target = CaptureTarget(
            name=label,
            widget=widget,
            crop=crop,
            is_gl=hasattr(widget, "grabFramebuffer"),
            space_name=space_name,
            follow_current=follow_current,
        )
        if self._recording:
            # 录制中动态加入画面：先确认能抓到，再放进当前构图。
            if self._capture(target) is None:
                return False, f"「{label}」还没有可抓取的画面"
            self._targets.append(key)
            self._resolved.append(target)
            self._recompute_layout()
        else:
            self._targets.append(key)
        where = ""
        if crop is not None:
            x, y, w, h = crop
            where = f"（裁剪 {x:g}% {y:g}% {w:g}% {h:g}%）"
        return True, f"已选择录制画面：{label}{where}"

    @staticmethod
    def _space_selector(label: str) -> tuple[str | None, bool]:
        """录制目标的显示名 -> (空间名, 是否跟随当前空间)。"""
        text = (label or "").strip()
        if text in ("当前空间", "主空间"):
            return None, True
        if text.startswith("空间 "):
            return text[3:].strip(), False
        return None, False

    # ------------------------------------------------------------------ 开始 / 停止
    def start(self) -> tuple[bool, str]:
        if self._recording:
            return False, "已经在录制视频"
        if self._resolver is None:
            return False, "当前环境不支持录制视频"
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return False, "未找到 ffmpeg，请安装并加入 PATH 后再录制"
        if self._audio_enabled:
            ok, message = self._check_audio()
            if not ok:
                return False, message

        entries = list(self._targets)
        if not entries:
            entries = [("当前空间", None)]
        resolved: list[CaptureTarget] = []
        for name, crop in entries:
            try:
                widget, label = self._resolver(name)
            except ValueError as exc:
                return False, str(exc)
            if widget is None:
                return False, f"无法抓取录制画面：{name}"
            space_name, follow_current = self._space_selector(label)
            resolved.append(
                CaptureTarget(
                    name=label,
                    widget=widget,
                    crop=crop,
                    is_gl=hasattr(widget, "grabFramebuffer"),
                    space_name=space_name,
                    follow_current=follow_current,
                )
            )
        # 隐藏面板第一次抓取时才完成布局；先抓一次，让宽高变成真实值，
        # 后面的超采样和网格大小才准确。
        for target in resolved:
            if target.is_gl:
                continue
            try:
                target.widget.grab()
            except RuntimeError:
                pass

        images: list[QImage] = []
        for target in resolved:
            image = self._capture(target)
            if image is None:
                return False, f"「{target.name}」还没有可抓取的画面"
            if target.crop is not None:
                image = image.copy(
                    crop_rect(image.width(), image.height(), target.crop)
                )
            images.append(image)

        try:
            layout = build_layout(images)
        except Exception as exc:
            return False, f"无法计算录制画面大小：{exc}"
        self._resolved = resolved
        self._layout = layout
        self._canvas_size = (
            layout.width,
            layout.height,
            layout.subtitle_h,
        )

        try:
            base = APP_ROOT / "cache"
            base.mkdir(parents=True, exist_ok=True)
            self._temp_dir = Path(
                tempfile.mkdtemp(prefix="cube_video_", dir=str(base))
            )
        except OSError as exc:
            return False, f"无法创建临时目录：{exc}"
        self._video_path = self._temp_dir / "video.mp4"
        self._audio_path = self._temp_dir / "audio.wav"
        self._log_path = self._temp_dir / "ffmpeg.log"

        cmd = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{layout.width}x{layout.height}",
            "-r",
            str(FPS),
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(self._video_path),
        ]
        self._queue = queue.Queue(maxsize=90)
        self._encoder_error = None
        self._encoder_ready.clear()
        self._encoder_thread = threading.Thread(
            target=self._encoder_loop,
            args=(cmd,),
            daemon=True,
        )
        self._encoder_thread.start()
        if not self._encoder_ready.wait(5.0):
            self._stop_encoder()
            self._cleanup_temp()
            return False, "启动 ffmpeg 超时"
        if self._encoder_error:
            message = self._encoder_error
            self._stop_encoder()
            self._cleanup_temp()
            return False, message

        first = self._compose()
        if first is None:
            self._stop_encoder()
            self._cleanup_temp()
            return False, "无法抓取第一帧画面"
        self._t0 = time.monotonic()
        self._written = 0
        if not self._put_frame(image_bytes(first)):
            self._stop_encoder()
            self._cleanup_temp()
            return False, "视频编码队列启动失败"
        self._written = 1

        self._audio_stop = threading.Event()
        self._audio_paused.clear()
        self._audio_error = None
        self._paused = False
        self._pause_started = 0.0
        if self._audio_enabled:
            self._audio_thread = threading.Thread(
                target=self._audio_loop, daemon=True
            )
            self._audio_thread.start()

        self._recording = True
        self._last_preview = 0.0
        self._timer.start()
        self.recordingChanged.emit(True)
        self._emit_preview(first)
        return True, f"开始录制视频：{len(resolved)} 个画面"

    def stop(self, filename: str | None = None) -> tuple[bool, str]:
        if not self._recording:
            return False, "当前没有在录制视频"
        self._recording = False
        self._timer.stop()
        self.recordingChanged.emit(False)
        if self._paused:
            self._t0 += time.monotonic() - self._pause_started
            self._paused = False
            self._audio_paused.clear()
        self._finish_frames()
        self._stop_encoder()
        self._stop_audio()

        if self._encoder_error:
            message = self._encoder_error
            self._cleanup_temp()
            return False, message
        if self._written <= 0 or self._video_path is None:
            self._cleanup_temp()
            return False, "录制没有产生画面"

        try:
            path = self._mux_output(filename)
        except Exception as exc:
            self._cleanup_temp()
            return False, f"视频保存失败：{exc}"
        warning = ""
        if self._audio_enabled:
            if self._audio_error:
                warning = f"（音频录制失败：{self._audio_error}）"
            elif (
                not self._audio_path
                or self._audio_path.stat().st_size <= 44
            ):
                warning = "（没有录到声音）"
        self._cleanup_temp()
        return True, f"视频已保存：{path}{warning}"

    def cancel(self) -> tuple[bool, str]:
        """停止录制并丢弃结果：不合成、不生成视频文件。"""
        if not self._recording:
            return False, "当前没有在录制视频"
        self._recording = False
        self._timer.stop()
        self.recordingChanged.emit(False)
        if self._paused:
            self._paused = False
            self._audio_paused.clear()
        # 丢掉还没编码的帧，停止更快。
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        self._stop_encoder()
        self._stop_audio()
        self._cleanup_temp()
        return True, "已停止录制，未保存视频"

    # ------------------------------------------------------------------ 帧抓取
    def _on_tick(self) -> None:
        if not self._recording or self._paused:
            return
        elapsed = time.monotonic() - self._t0
        expected = int(elapsed * FPS) + 1
        if expected <= self._written:
            return
        image = self._compose()
        if image is None:
            return
        now = time.monotonic()
        if now - self._last_preview >= 0.1:
            self._last_preview = now
            self._emit_preview(image)
        data = image_bytes(image)
        count = min(expected - self._written, 60)
        for _ in range(count):
            if not self._put_frame(data):
                break
            self._written += 1

    def _emit_preview(self, image: QImage) -> None:
        """发送缩放后的预览帧；不参与编码，不影响录制。"""
        if image is None or image.isNull():
            return
        if image.width() > 720:
            image = image.scaled(
                720,
                720,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        self.previewFrame.emit(image)

    def _finish_frames(self) -> None:
        if self._layout is None:
            return
        elapsed = time.monotonic() - self._t0
        expected = max(1, int(elapsed * FPS) + 1)
        image = self._compose()
        if image is None:
            return
        data = image_bytes(image)
        while self._written < expected:
            if not self._put_frame(data):
                break
            self._written += 1

    def _put_frame(self, data: bytes) -> bool:
        try:
            self._queue.put(data, timeout=0.5)
            return True
        except queue.Full:
            return False

    def _recompute_layout(self) -> None:
        """录制中画面数量变化时，在固定画布内重新分配网格。"""
        if self._canvas_size is None:
            return
        width, height, subtitle_h = self._canvas_size
        count = max(1, len(self._resolved))
        cols, rows = grid_shape(count)
        inner_w = width - 2 * MARGIN - (cols - 1) * GAP
        inner_h = height - 2 * MARGIN - (rows - 1) * GAP - subtitle_h
        cell_w = max(1, inner_w // cols)
        cell_h = max(1, inner_h // rows)
        self._layout = GridLayout(
            cols=cols,
            rows=rows,
            col_widths=(cell_w,) * cols,
            row_heights=(cell_h,) * rows,
            width=width,
            height=height,
            subtitle_h=subtitle_h,
        )

    def _compose(self) -> QImage | None:
        layout = self._layout
        if layout is None:
            return None
        canvas = QImage(
            layout.width, layout.height, QImage.Format.Format_RGB888
        )
        canvas.fill(BACKGROUND)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for index, target in enumerate(self._resolved):
            image = self._capture(target)
            if image is None:
                continue
            if target.crop is not None:
                image = image.copy(
                    crop_rect(image.width(), image.height(), target.crop)
                )
            row, col = divmod(index, layout.cols)
            cell_w = layout.col_widths[col]
            cell_h = layout.row_heights[row]
            image = self._fit(image, cell_w, cell_h)
            x = (
                MARGIN
                + sum(layout.col_widths[:col])
                + col * GAP
                + (cell_w - image.width()) // 2
            )
            y = (
                MARGIN
                + sum(layout.row_heights[:row])
                + row * GAP
                + (cell_h - image.height()) // 2
            )
            painter.drawImage(x, y, image)
        self._draw_subtitle(painter, layout)
        painter.end()
        return canvas

    def _capture(self, target: CaptureTarget) -> QImage | None:
        widget = target.widget
        if self._resolver is not None and (
            target.space_name is not None or target.follow_current
        ):
            name = (
                "当前空间"
                if target.follow_current
                else f"空间 {target.space_name}"
            )
            try:
                widget, _label = self._resolver(name)
            except ValueError:
                return None
        is_gl = hasattr(widget, "grabFramebuffer")
        try:
            if is_gl:
                image = None
                grab_hires = getattr(
                    widget, "grab_hires_framebuffer", None
                )
                if grab_hires is not None:
                    image = grab_hires()
                if image is None or image.isNull():
                    # 有叠加文字 / 上下文未就绪时退回屏幕分辨率
                    image = widget.grabFramebuffer()
                if image is None or image.isNull():
                    # 离屏 / 上下文未就绪时退回普通 widget 抓取
                    image = widget.grab().toImage()
            else:
                image = self._grab_widget(widget)
        except (RuntimeError, AttributeError):
            return None
        if image is None or image.isNull():
            return None
        return image.convertToFormat(QImage.Format.Format_RGB888)

    @staticmethod
    def _grab_widget(widget) -> QImage:
        """普通控件用离屏重绘做 1.5~2 倍超采样，文字和线条更清晰。"""
        if widget.findChildren(QOpenGLWidget):
            # 容器里有 3D 子视图时，离屏重绘抓不到 GL 画面
            return widget.grab().toImage()
        width = max(1, widget.width())
        height = max(1, widget.height())
        area = width * height
        if area <= 500_000:
            scale = 2.0
        elif area <= 1_000_000:
            scale = 1.5
        else:
            scale = 1.0
        if scale <= 1.0:
            return widget.grab().toImage()
        image = QImage(
            int(width * scale),
            int(height * scale),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(BACKGROUND)
        painter = QPainter(image)
        painter.scale(scale, scale)
        widget.render(painter, QPoint(0, 0))
        painter.end()
        return image.convertToFormat(QImage.Format.Format_RGB888)

    @staticmethod
    def _fit(image: QImage, width: int, height: int) -> QImage:
        if image.width() <= width and image.height() <= height:
            return image
        return image.scaled(
            width,
            height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    def _draw_subtitle(self, painter: QPainter, layout: GridLayout) -> None:
        painter.fillRect(
            QRect(
                0,
                layout.height - layout.subtitle_h,
                layout.width,
                layout.subtitle_h,
            ),
            SUBTITLE_BG,
        )
        text = ""
        if self._subtitle_provider is not None:
            try:
                text = " ".join(
                    str(self._subtitle_provider() or "").split()
                )
            except Exception:
                text = ""
        if not text:
            return
        font = QFont("Microsoft YaHei")
        font.setBold(True)
        rect = QRect(
            MARGIN * 2,
            layout.height - layout.subtitle_h + 6,
            layout.width - MARGIN * 4,
            layout.subtitle_h - 12,
        )
        flags = (
            Qt.AlignmentFlag.AlignHCenter
            | Qt.AlignmentFlag.AlignVCenter
            | Qt.TextFlag.TextWordWrap
        )
        # 文本长、换行多时逐步缩小字号，保证上下都不被裁掉。
        font_px = subtitle_font_px(layout.width)
        while font_px > 12:
            font.setPixelSize(font_px)
            needed = QFontMetrics(font).boundingRect(rect, flags, text)
            if (
                needed.height() <= rect.height()
                and needed.width() <= rect.width()
            ):
                break
            font_px -= 1
        painter.setFont(font)
        painter.setPen(SUBTITLE_FG)
        painter.drawText(rect, flags, text)

    # ------------------------------------------------------------------ 编码 / 录音
    def _encoder_loop(self, cmd: list[str]) -> None:
        log = None
        try:
            if self._log_path is None:
                raise RuntimeError("临时日志路径无效")
            log = open(self._log_path, "wb")
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=log,
            )
            self._encoder_ready.set()
            while True:
                item = self._queue.get()
                if item is None:
                    break
                self._proc.stdin.write(item)
            self._proc.stdin.close()
            code = self._proc.wait()
            if code != 0:
                self._encoder_error = "ffmpeg 编码失败：" + self._log_tail()
        except Exception as exc:
            self._encoder_error = f"视频编码失败：{exc}"
            self._encoder_ready.set()
        finally:
            if log is not None:
                log.close()

    def _log_tail(self) -> str:
        if self._log_path is None:
            return "未知错误"
        try:
            text = self._log_path.read_text(
                encoding="utf-8", errors="replace"
            )
        except OSError:
            return "未知错误"
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return lines[-1] if lines else "未知错误"

    def _stop_encoder(self) -> None:
        thread = self._encoder_thread
        self._encoder_thread = None
        if thread is None:
            return
        while True:
            try:
                self._queue.put(None, timeout=0.2)
                break
            except queue.Full:
                if not thread.is_alive():
                    break
        thread.join(timeout=120)
        if thread.is_alive() and self._proc is not None:
            try:
                self._proc.kill()
            except OSError:
                pass
            thread.join(timeout=5)

    def _check_audio(self) -> tuple[bool, str]:
        try:
            import soundcard as sc
        except Exception as exc:
            return False, f"无法录制系统声音：缺少 soundcard（{exc}）"
        try:
            speaker = sc.default_speaker()
            if speaker is None:
                return False, "无法录制系统声音：没有默认扬声器"
            mic = sc.get_microphone(
                str(speaker.name), include_loopback=True
            )
            if mic is None:
                return False, "无法录制系统声音：没有扬声器回环设备"
            with mic.recorder(
                samplerate=SAMPLE_RATE, channels=2
            ):
                pass
        except Exception as exc:
            return False, f"无法录制系统声音：{exc}"
        return True, ""

    def _audio_loop(self) -> None:
        try:
            import soundcard as sc
            speaker = sc.default_speaker()
            mic = sc.get_microphone(
                str(speaker.name), include_loopback=True
            )
            if mic is None or self._audio_path is None:
                raise RuntimeError("没有扬声器回环设备")
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore", message="data discontinuity in recording"
                )
                with mic.recorder(
                    samplerate=SAMPLE_RATE, channels=2
                ) as recorder:
                    with wave.open(str(self._audio_path), "wb") as wav:
                        wav.setnchannels(2)
                        wav.setsampwidth(2)
                        wav.setframerate(SAMPLE_RATE)
                        while not self._audio_stop.is_set():
                            data = recorder.record(numframes=AUDIO_CHUNK)
                            if self._audio_paused.is_set():
                                continue
                            peak = float(np.abs(data).max()) if data.size else 0.0
                            if peak > 0.98:
                                # 防止系统音效增强造成的数字削波
                                data = data * (0.95 / peak)
                            pcm = np.clip(data, -1.0, 1.0)
                            wav.writeframes(
                                (pcm * 32767.0).astype("<i2").tobytes()
                            )
        except Exception as exc:
            self._audio_error = str(exc)

    def _stop_audio(self) -> None:
        self._audio_stop.set()
        thread = self._audio_thread
        self._audio_thread = None
        if thread is not None:
            thread.join(timeout=5)

    # ------------------------------------------------------------------ 合成
    def output_path(self, filename: str | None = None) -> Path:
        """计算保存路径：指定文件名时自动补扩展名，重名时加序号。"""
        stem = safe_filename(filename or "")
        if not stem:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            stem = f"脚本录制_{stamp}"
        path = self._output_dir / f"{stem}.mp4"
        index = 2
        while path.exists():
            path = self._output_dir / f"{stem}_{index}.mp4"
            index += 1
        return path

    def _mux_output(self, filename: str | None = None) -> Path:
        if self._video_path is None:
            raise RuntimeError("临时视频不存在")
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("未找到 ffmpeg")
        self._output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_path(filename)

        has_audio = (
            self._audio_path is not None
            and self._audio_path.exists()
            and self._audio_path.stat().st_size > 44
        )
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(self._video_path)]
        if has_audio:
            cmd += [
                "-i",
                str(self._audio_path),
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-af",
                "apad",
                "-shortest",
            ]
        else:
            cmd += ["-c:v", "copy"]
        cmd += ["-movflags", "+faststart", str(path)]
        self._log_path = self._temp_dir / "mux.log"
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=300,
        )
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or "ffmpeg 合成失败")
        return path

    def _cleanup_temp(self) -> None:
        self._timer.stop()
        self._paused = False
        self._audio_paused.clear()
        self._resolved = []
        self._layout = None
        self._canvas_size = None
        self._video_path = None
        self._audio_path = None
        self._log_path = None
        if self._temp_dir is not None:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            self._temp_dir = None
