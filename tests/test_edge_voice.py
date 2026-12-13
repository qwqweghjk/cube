"""网络语音音色表的基本约束。"""

from __future__ import annotations

import unittest

from ui.edge_voice import EDGE_VOICES


class TestEdgeVoices(unittest.TestCase):
    def test_ten_unique_chinese_voices(self) -> None:
        self.assertEqual(len(EDGE_VOICES), 10)
        labels = [label for label, _voice_id in EDGE_VOICES]
        voice_ids = [voice_id for _label, voice_id in EDGE_VOICES]
        self.assertEqual(len(set(labels)), 10)
        self.assertEqual(len(set(voice_ids)), 10)
        for voice_id in voice_ids:
            self.assertTrue(voice_id.startswith("zh-"), voice_id)


if __name__ == "__main__":
    unittest.main()
