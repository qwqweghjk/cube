"""脚本窗口：自动保存原文件与重启恢复。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from core.script import parse_program
from ui.edge_voice import EDGE_VOICES
from ui.script_panel import ScriptPanel, collect_speech_texts

_APP = QApplication.instance() or QApplication([])


class TestSpeechPreparation(unittest.TestCase):
    def test_collect_speech_texts_deduplicates(self) -> None:
        program = parse_program(
            "say 第一句\nread 第二句\nsay 第一句\nwait 1"
        )
        self.assertTrue(program.ok, program.errors)
        texts, has_voice = collect_speech_texts(program)
        self.assertEqual(texts, ["第一句", "第二句"])
        self.assertFalse(has_voice)

    def test_collect_speech_texts_detects_voice(self) -> None:
        program = parse_program("voice 1\nsay 你好")
        self.assertTrue(program.ok, program.errors)
        texts, has_voice = collect_speech_texts(program)
        self.assertEqual(texts, ["你好"])
        self.assertTrue(has_voice)

    def test_local_voice_skips_prepare(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            program = parse_program("say 你好\nread 再见")
            self.assertTrue(program.ok, program.errors)
            calls = []
            panel.prepare_program(
                program, lambda ok, message: calls.append((ok, message))
            )
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][0])
            self.assertIn("本地", calls[0][1])
            panel.shutdown()


class TestScriptCompletion(unittest.TestCase):
    def test_candidates_use_space_and_macro_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel.set_space_name_provider(lambda: ["空间A"])
            panel.editor.setPlainText("def 亮白面 = select blocks U\n")

            self.assertIn(
                "空间A ", panel._completion_candidates("space select ")
            )
            self.assertIn("亮白面 ", panel._completion_candidates("亮"))
            self.assertIn("create ", panel._completion_candidates("space "))
            self.assertEqual(panel._completion_candidates("say 你好"), [])
            panel.shutdown()

    def test_insert_completion_replaces_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel.editor.setPlainText("tu")
            cursor = panel.editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            panel.editor.setTextCursor(cursor)

            panel.editor._insert_completion("turn ")
            self.assertEqual(panel.editor.toPlainText(), "turn ")
            panel.shutdown()


class TestTextOverflowWarning(unittest.TestCase):
    def test_long_text_warns_with_space_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel.set_space_size_provider(lambda: [(300, 200)])
            panel.editor.setPlainText(
                "text 50 50 40 白 " + "这是一段很长的文本" * 5
            )
            program = panel._validate()
            self.assertIsNotNone(program)
            self.assertIn("超出", panel.error_view.toPlainText())
            panel.shutdown()

    def test_runtime_warning_is_appended(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel.show_warning("第 3 行：文本超出空间画面范围")
            self.assertIn("警告", panel.error_view.toPlainText())
            self.assertIn("超出", panel.error_view.toPlainText())
            panel.shutdown()


class TestRecordWarnings(unittest.TestCase):
    def test_warning_is_shown_but_does_not_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel.editor.setPlainText("record start\nwait 1")

            program = panel._validate()
            self.assertIsNotNone(program)
            self.assertIn("警告", panel.error_view.toPlainText())
            self.assertIn("警告", panel.status_label.text())

            emitted = []
            panel.runRequested.connect(emitted.append)
            panel._play()
            self.assertEqual(len(emitted), 1)
            self.assertIn("警告", panel.error_view.toPlainText())
            panel.shutdown()


class TestPauseResumeSpeech(unittest.TestCase):
    def test_resume_speaks_full_text_again(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            calls = []
            panel._speak_local = lambda text: calls.append(text)

            text = "第一段很长很长的文本，用来确认暂停以后会从头重读。"
            panel.speak_output(text)
            panel.pause_output()
            panel.resume_output()
            self.assertEqual(calls, [text, text])
            panel.shutdown()

    def test_resume_keeps_new_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            calls = []
            panel._speak_local = lambda text: calls.append(text)

            panel.speak_output("旧内容")
            panel.pause_output()
            panel.speak_output("新内容")
            panel.resume_output()
            self.assertEqual(calls, ["旧内容", "新内容"])
            panel.shutdown()


class TestLiveValidation(unittest.TestCase):
    def test_typing_schedules_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            self.assertFalse(hasattr(panel, "validate_btn"))

            panel.editor.setPlainText("turn X")
            self.assertTrue(panel._validate_timer.isActive())
            panel._validate_timer.timeout.emit()
            self.assertIn("第 1 行", panel.error_view.toPlainText())
            self.assertIn("校验失败", panel.status_label.text())
            panel.shutdown()

    def test_fixing_script_clears_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)

            panel.editor.setPlainText("turn X")
            panel._validate()
            self.assertTrue(panel.error_view.toPlainText())

            panel.editor.setPlainText("turn R")
            panel._validate()
            self.assertEqual(panel.error_view.toPlainText(), "")
            self.assertIn("校验通过", panel.status_label.text())
            panel.shutdown()


class TestOutputVisibility(unittest.TestCase):
    def test_toggle_emits_visibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            values = []
            panel.outputVisibilityChanged.connect(values.append)

            panel.set_output_visible(False)
            self.assertFalse(panel.output_visible)
            panel.set_output_visible(True)
            self.assertTrue(panel.output_visible)
            self.assertEqual(values, [False, True])
            panel.shutdown()


class TestPrintOutput(unittest.TestCase):
    def _panel(self, folder: Path) -> ScriptPanel:
        panel = ScriptPanel(default_dir=folder)
        panel.set_default_dir(folder)
        return panel

    def test_prints_and_speaks_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            panel = self._panel(Path(tmp))
            spoke = []
            panel._speak_local = spoke.append

            panel.speak_output("第一句")
            self.assertTrue(panel.print_output_enabled)
            self.assertEqual(panel.output_view.toPlainText(), "第一句")
            self.assertEqual(panel.subtitle_text(), "第一句")
            self.assertEqual(spoke, ["第一句"])
            panel.shutdown()

    def test_disable_keeps_speech_without_printing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            panel = self._panel(Path(tmp))
            spoke = []
            panel._speak_local = spoke.append

            panel.set_print_output(False)
            panel.speak_output("第一句")
            self.assertFalse(panel.print_output_enabled)
            self.assertEqual(panel.output_view.toPlainText(), "")
            self.assertEqual(panel.subtitle_text(), "")
            self.assertEqual(spoke, ["第一句"])
            panel.shutdown()

    def test_toggle_clears_text_and_emits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            panel = self._panel(Path(tmp))
            panel._speak_local = lambda text: None
            panel.speak_output("旧文字")

            values = []
            panel.printOutputChanged.connect(values.append)
            panel.print_check.setChecked(False)
            self.assertEqual(panel.output_view.toPlainText(), "")
            self.assertEqual(values, [False])

            panel.print_check.setChecked(True)
            self.assertEqual(panel.output_view.toPlainText(), "旧文字")
            self.assertEqual(values, [False, True])
            panel.shutdown()


class TestVoiceChoice(unittest.TestCase):
    def test_selected_voice_is_restored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            ok, message = panel.select_voice("index", 2)
            self.assertTrue(ok, message)
            panel._save_voice_choice()
            self.assertTrue((folder / "语音包.json").is_file())
            panel.shutdown()

            reopened = ScriptPanel(default_dir=folder)
            reopened.set_default_dir(folder)
            self.assertEqual(reopened._voice_mode, "edge")
            self.assertEqual(
                reopened._online_voice[1], EDGE_VOICES[2][1]
            )
            reopened.shutdown()

    def test_voice_button_selection_is_restored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            labels = panel._voice_labels(panel._voice_entries())
            target = labels[4]
            with patch(
                "ui.script_panel.QInputDialog.getItem",
                return_value=(target, True),
            ):
                panel._choose_voice()
            self.assertTrue((folder / "语音包.json").is_file())
            panel.shutdown()

            reopened = ScriptPanel(default_dir=folder)
            reopened.set_default_dir(folder)
            self.assertEqual(reopened._voice_mode, "edge")
            self.assertEqual(
                reopened._online_voice[1], EDGE_VOICES[4][1]
            )
            reopened.shutdown()

    def test_missing_voice_file_keeps_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            self.assertEqual(panel._voice_mode, "local")
            self.assertIsNone(panel._online_voice)
            panel.shutdown()


class TestScriptPanelAutoSave(unittest.TestCase):
    def test_named_file_is_saved_and_restored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = folder / "教程.cube"
            original.write_text("旧的", encoding="utf-8")

            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel._path = original
            panel.editor.setPlainText("say 新内容")
            self.assertTrue(panel.save_auto())
            panel.shutdown()

            self.assertEqual(
                original.read_text(encoding="utf-8"), "say 新内容"
            )
            self.assertFalse((folder / "自动保存.cube").exists())

            reopened = ScriptPanel(default_dir=folder)
            reopened.set_default_dir(folder)
            self.assertEqual(reopened._path, original)
            self.assertEqual(reopened.editor.toPlainText(), "say 新内容")
            reopened.shutdown()

    def test_new_file_uses_auto_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            panel = ScriptPanel(default_dir=folder)
            panel.set_default_dir(folder)
            panel._path = None
            panel.editor.setPlainText("say 新建")
            self.assertTrue(panel.save_auto())
            panel.shutdown()

            self.assertEqual(
                (folder / "自动保存.cube").read_text(encoding="utf-8"),
                "say 新建",
            )
            self.assertFalse((folder / "上次脚本.txt").exists())

            reopened = ScriptPanel(default_dir=folder)
            reopened.set_default_dir(folder)
            self.assertIsNone(reopened._path)
            self.assertEqual(reopened.editor.toPlainText(), "say 新建")
            reopened.shutdown()


if __name__ == "__main__":
    unittest.main()
