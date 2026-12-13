"""脚本执行器的朗读串行、下一步跳过等待和空间清理。"""

from __future__ import annotations

import unittest

from PySide6.QtWidgets import QApplication

from core.script import parse_program
from ui.script_runner import STATE_PAUSED, STATE_RUNNING, ScriptRunner

_APP = QApplication.instance() or QApplication([])


class _FakeCanvas:
    def __init__(self) -> None:
        self.cards = []
        self.removed = []

    def remove_card(self, card) -> bool:
        if card not in self.cards:
            return False
        self.cards.remove(card)
        self.removed.append(card)
        return True


class TestScriptRunnerSpeech(unittest.TestCase):
    def _runner(self, source: str):
        program = parse_program(source)
        self.assertTrue(program.ok, program.errors)
        runner = ScriptRunner()
        events = []
        runner.outputRequested.connect(
            lambda text: (
                events.append(text),
                runner._on_output_started(),
            )
        )
        return runner, program, events

    def test_say_waits_for_previous_say(self) -> None:
        runner, program, events = self._runner("say 第一句\nsay 第二句")
        runner.start([], program)
        self.assertEqual(events, ["第一句"])
        self.assertEqual(runner.state, STATE_RUNNING)
        self.assertEqual(runner.next_instruction.raw, "say 第二句")
        self.assertTrue(runner.can_skip_wait)

        runner._on_output_finished()
        self.assertEqual(events, ["第一句", "第二句"])
        self.assertEqual(runner._waiting_prev_output, 0)
        # say 不等待自己读完，最后一句可以继续播放。
        runner.stop()

    def test_read_waits_for_previous_say(self) -> None:
        runner, program, events = self._runner("say 第一句\nread 第二句")
        runner.start([], program)
        self.assertEqual(events, ["第一句"])
        self.assertEqual(runner.next_instruction.raw, "read 第二句")

        runner._on_output_finished()
        self.assertEqual(events, ["第一句", "第二句"])
        self.assertEqual(runner.state, STATE_RUNNING)

        runner._on_output_finished()
        self.assertFalse(runner.busy)

    def test_skip_wait_stops_waiting_and_single_steps(self) -> None:
        runner, program, events = self._runner("wait 5\nsay 下一句")
        stopped = []
        runner.skipOutputRequested.connect(lambda: stopped.append(True))
        runner.start([], program)
        self.assertTrue(runner.can_skip_wait)
        self.assertEqual(runner.state, STATE_RUNNING)

        self.assertTrue(runner.skip_wait())
        self.assertEqual(runner.state, STATE_PAUSED)
        self.assertEqual(events, ["下一句"])
        self.assertEqual(stopped, [])
        self.assertFalse(runner.can_skip_wait)
        runner.stop()

    def test_step_forward_after_pause_skips_timer(self) -> None:
        runner, program, events = self._runner("wait 5\nsay 下一句")
        runner.start([], program)
        runner.pause()
        self.assertEqual(runner.state, STATE_PAUSED)

        runner.step_forward()
        self.assertEqual(events, ["下一句"])
        self.assertEqual(runner.state, STATE_PAUSED)
        runner.stop()

    def test_skip_read_stops_output_and_moves_on(self) -> None:
        runner, program, events = self._runner("read 第一句\nsay 第二句")
        stopped = []
        runner.skipOutputRequested.connect(lambda: stopped.append(True))
        runner.start([], program)
        self.assertEqual(events, ["第一句"])
        self.assertTrue(runner.can_skip_wait)

        self.assertTrue(runner.skip_wait())
        self.assertEqual(stopped, [True])
        self.assertEqual(events, ["第一句", "第二句"])
        runner.stop()

    def test_pause_during_read_allows_step_back(self) -> None:
        runner, program, _events = self._runner("read 第一句\nwait 1")
        runner.start([], program)
        runner.pause()
        self.assertTrue(runner.can_step_back())
        self.assertTrue(runner.step_backward())
        self.assertEqual(runner._waiting_output, 0)
        runner.stop()

    def test_pause_during_wait_allows_step_back(self) -> None:
        runner, program, _events = self._runner("wait 5\nwait 1")
        runner.start([], program)
        runner.pause()
        self.assertTrue(runner.can_step_back())
        self.assertTrue(runner.step_backward())
        self.assertFalse(runner._wait_timer.isActive())
        runner.stop()


class TestScriptRunnerSkipWaits(unittest.TestCase):
    def _runner(self, source: str):
        program = parse_program(source)
        self.assertTrue(program.ok, program.errors)
        runner = ScriptRunner()
        events = []
        runner.outputRequested.connect(
            lambda text: (
                events.append(text),
                runner._on_output_started(),
            )
        )
        return runner, program, events

    def test_skip_waits_runs_to_next_instruction(self) -> None:
        runner, program, events = self._runner("wait 5\nsay 结束")
        runner.set_skip_waits(True)
        runner.start([], program)
        self.assertFalse(runner._wait_timer.isActive())
        self.assertEqual(events, ["结束"])
        runner.stop()

    def test_closing_output_stops_current_wait(self) -> None:
        runner, program, events = self._runner("wait 5\nsay 结束")
        runner.start([], program)
        self.assertTrue(runner._wait_timer.isActive())

        runner.set_skip_waits(True)
        self.assertFalse(runner._wait_timer.isActive())
        self.assertEqual(events, ["结束"])
        runner.stop()

    def test_resume_does_not_wait_when_output_closed(self) -> None:
        runner, program, events = self._runner("wait 5\nwait 5")
        finished = []
        runner.finished.connect(lambda: finished.append(True))
        runner.start([], program)
        runner.pause()
        runner.set_skip_waits(True)
        runner.resume()
        self.assertEqual(finished, [True])
        self.assertFalse(runner.busy)
        self.assertEqual(events, [])


class TestScriptRunnerPausedEdit(unittest.TestCase):
    def _runner(self, source: str):
        program = parse_program(source)
        self.assertTrue(program.ok, program.errors)
        runner = ScriptRunner()
        runner.outputRequested.connect(
            lambda text: runner._on_output_started()
        )
        return runner, program

    def _paused_runner(self, source: str):
        runner, program = self._runner(source)
        runner.start([], program)
        runner.pause()
        self.assertEqual(runner.state, STATE_PAUSED)
        return runner

    def test_continue_after_inserting_line_above(self) -> None:
        runner = self._paused_runner("say 一\nsay 二\nsay 三")
        next_instruction = runner.next_instruction
        self.assertEqual(next_instruction.raw, "say 二")
        program = parse_program("say 零\nsay 一\nsay 二\nsay 三")
        self.assertTrue(program.ok, program.errors)

        self.assertTrue(
            runner.replace_program(
                program, next_instruction.line, next_instruction.op
            )
        )
        self.assertEqual(runner.next_instruction.raw, "say 二")
        runner.stop()

    def test_continue_after_deleting_line_above(self) -> None:
        runner = self._paused_runner("say 一\nsay 二\nsay 三")
        next_instruction = runner.next_instruction
        program = parse_program("say 二\nsay 三")
        self.assertTrue(program.ok, program.errors)

        self.assertTrue(
            runner.replace_program(
                program, next_instruction.line, next_instruction.op
            )
        )
        self.assertEqual(runner.next_instruction.raw, "say 二")
        runner.stop()

    def test_continue_after_editing_current_line(self) -> None:
        runner = self._paused_runner("say 一\nsay 二\nsay 三")
        next_instruction = runner.next_instruction
        program = parse_program("say 一\nsay 二改\nsay 三")
        self.assertTrue(program.ok, program.errors)

        self.assertTrue(
            runner.replace_program(
                program, next_instruction.line, next_instruction.op
            )
        )
        self.assertEqual(runner.next_instruction.raw, "say 二改")
        runner.stop()

    def test_continue_mid_wait_after_edit(self) -> None:
        runner = self._paused_runner("wait 5\nwait 1")
        next_instruction = runner.next_instruction
        self.assertEqual(next_instruction.raw, "wait 1")
        program = parse_program("wait 5\nwait 2")
        self.assertTrue(program.ok, program.errors)

        self.assertTrue(
            runner.replace_program(
                program, next_instruction.line, next_instruction.op
            )
        )
        self.assertEqual(runner.next_instruction.raw, "wait 2")
        runner.stop()


class TestScriptRunnerLeftoverSpaces(unittest.TestCase):
    def test_unfinished_run_spaces_are_removed_on_next_start(self) -> None:
        canvas = _FakeCanvas()
        card = object()
        canvas.cards.append(card)
        runner = ScriptRunner()
        runner.set_canvas(canvas)
        runner._run_cards = [card]
        runner.stop()
        self.assertEqual(runner._leftover_cards, [card])

        program = parse_program("wait 0")
        self.assertTrue(program.ok, program.errors)
        runner.start([], program)
        self.assertEqual(canvas.cards, [])
        self.assertEqual(canvas.removed, [card])
        self.assertEqual(runner._leftover_cards, [])
        runner.stop()

    def test_finished_run_keeps_spaces(self) -> None:
        canvas = _FakeCanvas()
        card = object()
        canvas.cards.append(card)
        runner = ScriptRunner()
        runner.set_canvas(canvas)
        runner._run_cards = [card]
        runner._finish()
        self.assertEqual(canvas.cards, [card])
        self.assertEqual(runner._leftover_cards, [])
        self.assertEqual(runner._run_cards, [])


class _FakeVideoRecorder:
    def __init__(self) -> None:
        self.calls = []

    def add_target(self, name, crop=None):
        self.calls.append(("select", name, crop))
        return True, ""

    def clear_targets(self) -> None:
        self.calls.append(("clear",))

    def start(self):
        self.calls.append(("start",))
        return True, ""

    def stop(self, filename=None):
        self.calls.append(("stop", filename))
        return True, "已保存"


class TestRecordFilename(unittest.TestCase):
    def _run(self, source: str):
        program = parse_program(source)
        self.assertTrue(program.ok, program.errors)
        recorder = _FakeVideoRecorder()
        runner = ScriptRunner()
        runner.set_video_recorder(recorder)
        runner.start([], program)
        return recorder, runner

    def test_stop_passes_filename(self) -> None:
        recorder, runner = self._run(
            "record start\nrecord stop 第03课"
        )
        self.assertEqual(
            recorder.calls, [("start",), ("stop", "第03课")]
        )
        runner.stop()

    def test_stop_without_filename_passes_none(self) -> None:
        recorder, runner = self._run("record start\nrecord stop")
        self.assertEqual(recorder.calls, [("start",), ("stop", None)])
        runner.stop()


if __name__ == "__main__":
    unittest.main()
