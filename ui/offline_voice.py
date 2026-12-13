"""离线神经网络语音：本地模型、缓存与后台合成线程。

模型来自 sherpa-onnx 的中文 Fanchen VITS 多说话人模型，完全离线运行。
首次合成时才加载模型，之后复用。
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import wave
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Signal, Slot

from core.paths import app_root, resource_path

#: 模型目录（源码 / 打包资源）
MODEL_DIR = resource_path("assets", "voice_models", "fanchen")

#: 音频缓存目录
OFFLINE_CACHE = app_root() / "cache" / "voice_offline"

#: 对外提供的 10 个离线神经音色：(名称, 说话人编号)
OFFLINE_VOICES: tuple[tuple[str, int], ...] = tuple(
    (f"离线音色 {index + 1:02d}", index) for index in range(10)
)


def offline_available() -> bool:
    """离线语音是否可用：安装了 sherpa-onnx 且模型文件存在。"""
    if importlib.util.find_spec("sherpa_onnx") is None:
        return False
    return (MODEL_DIR / "vits-zh-hf-fanchen-C.onnx").exists()


def offline_text_supported(text: str) -> bool:
    """模型是中文词表：至少要有汉字或数字，纯英文/表情会生成空音频。"""
    for char in text:
        if "一" <= char <= "鿿":
            return True
        if "㐀" <= char <= "䶿":
            return True
        if char.isdigit():
            return True
    return False


def offline_cache_path(speaker: int, text: str) -> Path:
    """同音色同文本共用一份缓存。"""
    digest = hashlib.sha1(
        f"offline\n{speaker}\n{text}".encode("utf-8")
    ).hexdigest()
    return OFFLINE_CACHE / f"{digest}.wav"


class OfflineTtsWorker(QObject):
    """在独立线程里加载模型并合成 WAV。"""

    done = Signal(int, str)
    failed = Signal(int, str)
    #: 预合成完成 / 失败（token）
    prefetchDone = Signal(int)
    prefetchFailed = Signal(int, str)

    def __init__(self) -> None:
        super().__init__()
        self._tts = None

    @Slot(int, str, int, str)
    def synthesize(self, token: int, text: str, speaker: int, out_path: str) -> None:
        try:
            if self._tts is None:
                self._tts = self._build()
            audio = self._tts.generate(text, sid=speaker, speed=1.0)
            if not audio.samples:
                raise RuntimeError("没有生成音频")
            _write_wav(out_path, audio.samples, audio.sample_rate)
        except Exception as exc:
            self.failed.emit(token, str(exc))
        else:
            self.done.emit(token, out_path)

    @Slot(int, str, int, str, str)
    def prefetch(
        self,
        token: int,
        text: str,
        speaker: int,
        tmp_path: str,
        final_path: str,
    ) -> None:
        """预合成到缓存文件；成功后再替换正式文件。"""
        try:
            if self._tts is None:
                self._tts = self._build()
            audio = self._tts.generate(text, sid=speaker, speed=1.0)
            if not audio.samples:
                raise RuntimeError("没有生成音频")
            _write_wav(tmp_path, audio.samples, audio.sample_rate)
            os.replace(tmp_path, final_path)
        except Exception as exc:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            self.prefetchFailed.emit(token, str(exc))
        else:
            self.prefetchDone.emit(token)

    @staticmethod
    def _build():
        import sherpa_onnx

        base = str(MODEL_DIR)
        config = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=f"{base}/vits-zh-hf-fanchen-C.onnx",
                    lexicon=f"{base}/lexicon.txt",
                    tokens=f"{base}/tokens.txt",
                    dict_dir=f"{base}/dict",
                ),
                num_threads=2,
                provider="cpu",
                debug=False,
            ),
            rule_fsts=",".join(
                f"{base}/{name}.fst"
                for name in (
                    "date",
                    "number",
                    "phone",
                    "new_heteronym",
                )
            ),
            max_num_sentences=1,
        )
        return sherpa_onnx.OfflineTts(config)


def _write_wav(path: str, samples, sample_rate: int) -> None:
    data = np.asarray(samples, dtype=np.float32)
    np.clip(data, -1.0, 1.0, out=data)
    pcm = (data * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())
