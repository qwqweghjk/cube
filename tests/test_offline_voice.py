"""离线神经网络语音的固定音色与模型文件检查。"""

from __future__ import annotations

import unittest

from ui.offline_voice import (
    MODEL_DIR,
    OFFLINE_VOICES,
    offline_available,
)


class TestOfflineVoices(unittest.TestCase):
    def test_ten_voice_entries(self) -> None:
        self.assertEqual(len(OFFLINE_VOICES), 10)
        speakers = [speaker for _label, speaker in OFFLINE_VOICES]
        self.assertEqual(speakers, list(range(10)))

    def test_model_files_present(self) -> None:
        self.assertTrue((MODEL_DIR / "vits-zh-hf-fanchen-C.onnx").exists())
        self.assertTrue((MODEL_DIR / "lexicon.txt").exists())
        self.assertTrue((MODEL_DIR / "tokens.txt").exists())
        self.assertTrue((MODEL_DIR / "dict").exists())

    def test_availability_flag(self) -> None:
        self.assertIsInstance(offline_available(), bool)


if __name__ == "__main__":
    unittest.main()
