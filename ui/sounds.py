"""可开关的界面音效。

音效在首次运行时用正弦波合成到 cache/sounds/*.wav，不需要外部素材。
"""

from __future__ import annotations

import math
import struct
import time
import wave
from pathlib import Path

from PySide6.QtCore import QObject, QUrl

from core.paths import app_root

try:
    from PySide6.QtMultimedia import QSoundEffect
except ImportError:  # 没有多媒体模块时静默降级
    QSoundEffect = None

try:  # Windows 自带的系统播放接口，比 Qt 多媒体更可靠
    import winsound
except ImportError:
    winsound = None

SAMPLE_RATE = 22050
SOUND_DIR = app_root() / "cache" / "sounds"
#: 音效文件版本。修改合成参数后递增，旧缓存会自动重新生成。
SOUND_VERSION = "2"
_VERSION_FILE = SOUND_DIR / "version.txt"


def _write_wav(path: Path, samples: list[float]) -> None:
    with wave.open(str(path), "w") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes(
            b"".join(
                struct.pack("<h", int(max(-1.0, min(1.0, value)) * 32767))
                for value in samples
            )
        )


def _tone(start_hz: float, end_hz: float, seconds: float, volume=0.4):
    count = int(SAMPLE_RATE * seconds)
    samples = []
    phase = 0.0
    for index in range(count):
        progress = index / max(count - 1, 1)
        freq = start_hz + (end_hz - start_hz) * progress
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        envelope = (1.0 - progress) ** 2
        samples.append(math.sin(phase) * envelope * volume)
    return samples


def _silence(seconds: float):
    return [0.0] * int(SAMPLE_RATE * seconds)


def _turn_sound():
    return _tone(1200.0, 760.0, 0.09, 0.55)


def _scramble_sound():
    samples = []
    for _ in range(7):
        samples += _tone(880.0, 620.0, 0.04, 0.5)
        samples += _silence(0.018)
    return samples


def _reset_sound():
    return _tone(523.25, 523.25, 0.14, 0.55) + _tone(
        783.99, 783.99, 0.22, 0.55
    )


def _symmetry_sound():
    return _tone(430.0, 150.0, 0.3, 0.45)


_SOUND_BUILDERS = {
    "turn": _turn_sound,
    "scramble": _scramble_sound,
    "reset": _reset_sound,
    "symmetry": _symmetry_sound,
}


def _ensure_sound_files() -> None:
    SOUND_DIR.mkdir(parents=True, exist_ok=True)
    try:
        current_version = _VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        current_version = ""
    rebuild = current_version != SOUND_VERSION
    for name, builder in _SOUND_BUILDERS.items():
        path = SOUND_DIR / f"{name}.wav"
        if rebuild or not path.exists():
            _write_wav(path, builder())
    if rebuild:
        try:
            _VERSION_FILE.write_text(SOUND_VERSION, encoding="utf-8")
        except OSError:
            pass


class SoundPlayer(QObject):
    """管理音效开关与播放；音频设备不可用时静默降级。"""

    #: 每种音效的播放器数量，允许同时发声（多空间同时转动时不会互相打断）
    POOL_SIZE = 3

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._enabled = True
        self._effects: dict[str, list[QSoundEffect]] = {}
        self._next_index: dict[str, int] = {}
        self._last_played: dict[str, float] = {}
        #: 音效文件还在加载时的待播次数，加载完成后补播
        self._pending: dict[str, int] = {}
        #: Windows 上优先使用系统接口，Qt 多媒体只作为兜底
        self._use_winsound = winsound is not None
        if QSoundEffect is None and not self._use_winsound:
            return
        try:
            _ensure_sound_files()
            if QSoundEffect is None:
                return
            for name in _SOUND_BUILDERS:
                effects = []
                for _ in range(self.POOL_SIZE):
                    effect = QSoundEffect(self)
                    effect.setSource(
                        QUrl.fromLocalFile(str(SOUND_DIR / f"{name}.wav"))
                    )
                    effect.setVolume(0.5)
                    effect.statusChanged.connect(
                        lambda n=name: self._flush_pending(n)
                    )
                    effects.append(effect)
                self._effects[name] = effects
        except Exception:
            self._effects = {}

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def play(self, name: str) -> None:
        if not self._enabled:
            return
        if name not in _SOUND_BUILDERS:
            return
        now = time.monotonic()
        interval = 0.02 if name == "turn" else 0.0
        if now - self._last_played.get(name, 0.0) < interval:
            return
        self._last_played[name] = now
        if self._use_winsound:
            try:
                winsound.PlaySound(
                    str(SOUND_DIR / f"{name}.wav"),
                    winsound.SND_FILENAME
                    | winsound.SND_ASYNC
                    | winsound.SND_NODEFAULT,
                )
                return
            except RuntimeError:
                self._use_winsound = False
        effects = self._effects.get(name)
        if not effects:
            return
        index = self._next_index.get(name, 0) % len(effects)
        self._next_index[name] = index + 1
        effect = effects[index]
        if effect.status() == QSoundEffect.Status.Ready:
            effect.play()
        else:
            self._pending[name] = min(
                self._pending.get(name, 0) + 1, self.POOL_SIZE
            )

    def _flush_pending(self, name: str) -> None:
        """音效加载完成后，把期间积压的播放请求补上。"""
        count = self._pending.get(name, 0)
        if count <= 0:
            return
        for effect in self._effects.get(name, []):
            if count <= 0:
                break
            if effect.status() == QSoundEffect.Status.Ready:
                effect.play()
                count -= 1
        self._pending[name] = count
