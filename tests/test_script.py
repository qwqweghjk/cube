"""动画脚本解析与校验的断言。"""

from __future__ import annotations

import unittest

from core.enums import Color
from core.script import command_help_text, parse_program
from core.symmetry import mirrors, rotations


class TestParse(unittest.TestCase):
    def test_empty_and_comments(self) -> None:
        program = parse_program("# 只有注释\n\n   \n")
        self.assertTrue(program.ok)
        self.assertEqual(program.instructions, [])

    def test_turn(self) -> None:
        program = parse_program("turn R U R' U2")
        self.assertTrue(program.ok)
        instruction = program.instructions[0]
        self.assertEqual(instruction.op, "turn")
        self.assertEqual(
            [move.notation for move in instruction.moves],
            ["R", "U", "R'", "U2"],
        )
        self.assertEqual(instruction.line, 1)

    def test_all_commands(self) -> None:
        text = "\n".join(
            [
                "reset",
                "wait 0.5",
                "speed 1.5",
                "layer axes on",
                "showcube off",
                "opacity 0.4",
            ]
        )
        program = parse_program(text)
        self.assertTrue(program.ok)
        self.assertEqual(
            [item.op for item in program.instructions],
            ["reset", "wait", "speed", "layer", "showcube", "opacity"],
        )
        self.assertEqual(program.instructions[1].args, (0.5,))
        self.assertEqual(program.instructions[3].args, ("axes", True))
        self.assertEqual(program.instructions[4].args, (False,))
        self.assertAlmostEqual(program.instructions[5].args[0], 0.4)

    def test_macro(self) -> None:
        program = parse_program(
            "def 亮白面 = select blocks U\n"
            "亮白面\n"
            "def 连招 = turn R; wait 0.1\n"
            "连招"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.op for item in program.instructions],
            ["select", "turn", "wait"],
        )
        self.assertEqual(program.instructions[0].line, 2)
        self.assertEqual(program.instructions[1].line, 4)
        self.assertEqual(program.macros["亮白面"], "select blocks U")

    def test_nested_macro(self) -> None:
        program = parse_program(
            "def 单步 = turn R\n"
            "def 两次 = 单步; 单步\n"
            "两次"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.moves[0].notation for item in program.instructions],
            ["R", "R"],
        )
        self.assertEqual(
            {item.line for item in program.instructions}, {3}
        )

    def test_macro_and_command_on_shared_line(self) -> None:
        program = parse_program(
            "def 亮白面 = select blocks U\n"
            "def 转身 = turn R\n"
            "亮白面; 转身; 亮白面\n"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.op for item in program.instructions],
            ["select", "turn", "select"],
        )
        self.assertEqual(
            {item.line for item in program.instructions}, {3}
        )

    def test_macro_fullwidth_syntax(self) -> None:
        program = parse_program(
            "def　亮白面 ＝ select blocks U\n亮白面"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(program.instructions[0].op, "select")
        self.assertEqual(program.macros["亮白面"], "select blocks U")

    def test_macro_with_arguments_is_reported(self) -> None:
        program = parse_program(
            "def 亮白面 = select blocks U\n亮白面 U"
        )
        self.assertFalse(program.ok)
        self.assertIn("宏「亮白面」不支持参数", str(program.errors[0]))

    def test_macro_with_parameters(self) -> None:
        program = parse_program(
            "def 亮面(块) = select blocks {块}\n"
            "def 说(词) = say 现在看{词}\n"
            "亮面 URF\n"
            "说 白色中心块"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.raw for item in program.instructions],
            ["select blocks URF", "say 现在看白色中心块"],
        )
        self.assertEqual(program.instructions[1].args, ("现在看白色中心块",))
        self.assertEqual(program.macros["亮面"], "select blocks {块}")

    def test_parameter_macro_nested_and_multiple(self) -> None:
        program = parse_program(
            "def 单步(面) = turn {面}\n"
            "def 两次(面) = 单步 {面}; 单步 {面}\n"
            "def 两面(甲, 乙) = turn {甲}; turn {乙}\n"
            "两次 R\n"
            "两面 R U"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.moves[0].notation for item in program.instructions],
            ["R", "R", "R", "U"],
        )

    def test_multiword_macro_does_not_hide_commands(self) -> None:
        program = parse_program(
            "def 转身 R = turn R\nturn R U"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [
                move.notation
                for item in program.instructions
                for move in item.moves
            ],
            ["R", "U"],
        )

    def test_parameter_macro_fullwidth(self) -> None:
        program = parse_program(
            "def　亮面（块）＝ select blocks ｛块｝\n亮面 U"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(program.instructions[0].raw, "select blocks U")

    def test_parameter_macro_errors(self) -> None:
        cases = (
            ("def A(x) = turn {x}\nA", "需要 1 个参数"),
            ("def A(x) = turn {x}\nA R U", "需要 1 个参数，实际 2 个"),
            ("def A(x) = turn {y}", "使用了未定义的参数"),
            ("def A = turn {y}", "没有参数"),
            ("def A(x, x) = turn {x}", "宏参数「x」重复定义"),
            ("def A(x) = A {x}\nA R", "宏循环引用"),
            ("def A(x = turn R", "宏参数格式应为"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_macro_errors(self) -> None:
        cases = (
            ("def = turn R", "宏名称不能为空"),
            ("def 空 =", "内容不能为空"),
            ("def turn = turn R", "不能与内置指令同名"),
            ("def A = turn R\ndef A = turn U", "重复定义"),
            ("def A = B\ndef B = A\nA", "循环引用"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_space_commands(self) -> None:
        program = parse_program(
            "space create 空间A\n"
            "space select 空间 B\n"
            "space deselect 空间A\n"
            "space delete 空间 B\n"
            "space clear\n"
            "space clearall"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.args for item in program.instructions],
            [
                ("create", "空间A"),
                ("select", "空间 B"),
                ("deselect", "空间A"),
                ("delete", "空间 B"),
                ("clear",),
                ("clearall",),
            ],
        )

    def test_space_errors(self) -> None:
        cases = (
            ("space", "需要子指令"),
            ("space fly 空间A", "未知的空间操作"),
            ("space create", "需要空间名称"),
            ("space clear 多余", "不能有参数"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_record_commands(self) -> None:
        program = parse_program(
            "record select 空间 042\n"
            "record select 动画脚本 10 20 80 60\n"
            "record select clear\n"
            "record clear\n"
            "record start\n"
            "record stop\n"
            "record start\n"
            "record stop 第03课\n"
            "record start\n"
            "record stop 第04课.mp4"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.args for item in program.instructions],
            [
                ("select", "空间 042", None),
                ("select", "动画脚本", (10.0, 20.0, 80.0, 60.0)),
                ("clear",),
                ("clear",),
                ("start",),
                ("stop",),
                ("start",),
                ("stop", "第03课"),
                ("start",),
                ("stop", "第04课.mp4"),
            ],
        )

    def test_record_stop_filename_keeps_spaces(self) -> None:
        program = parse_program("record stop 第 3 课 旋转")
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.args for item in program.instructions],
            [("stop", "第 3 课 旋转")],
        )

    def test_record_errors(self) -> None:
        cases = (
            ("record", "需要子指令"),
            ("record fly", "未知的录制操作"),
            ("record select", "需要画面名称"),
            ("record select 动画脚本 10 20 95 60", "裁剪区域"),
            ("record select 动画脚本 -1 0 50 50", "裁剪区域"),
            ("record start 1", "不能有参数"),
            ("record clear 1", "不能有参数"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_say(self) -> None:
        program = parse_program(
            "say 你好，欢迎观看\nSAY  两个  空格\nsay 你好; say 再见"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.args[0] for item in program.instructions],
            ["你好，欢迎观看", "两个  空格", "你好", "再见"],
        )

    def test_read_waits_but_keeps_say(self) -> None:
        program = parse_program(
            "say 先说这一句\nread 这一句读完才继续\nREAD 全角也可以"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.op for item in program.instructions],
            ["say", "read", "read"],
        )
        self.assertEqual(
            [item.args[0] for item in program.instructions],
            ["先说这一句", "这一句读完才继续", "全角也可以"],
        )

    def test_read_errors(self) -> None:
        for text in ("read", "read   ", "read # 只有注释"):
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertIn("需要朗读的文本", str(program.errors[0]))

    def test_waitread_and_voice(self) -> None:
        program = parse_program(
            "waitread\n"
            "voice list\n"
            "voice 2\n"
            "voice Microsoft Huihui\n"
            "voice default\n"
            "VOICE 0"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.args for item in program.instructions],
            [
                (),
                ("list",),
                ("index", 2),
                ("name", "Microsoft Huihui"),
                ("default",),
                ("index", 0),
            ],
        )

    def test_waitread_and_voice_errors(self) -> None:
        cases = (
            ("waitread 1", "需要 0 个参数"),
            ("voice", "需要 list"),
            ("voice -1", "不能小于 0"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_waitword(self) -> None:
        program = parse_program(
            "say 接下来看白色中心块\n"
            "waitword 白色\n"
            "WAITWORD 白色 中心"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.op for item in program.instructions],
            ["say", "waitword", "waitword"],
        )
        self.assertEqual(
            [item.args for item in program.instructions[1:]],
            [("白色",), ("白色 中心",)],
        )

    def test_waitword_errors(self) -> None:
        program = parse_program("waitword")
        self.assertFalse(program.ok)
        self.assertIn("需要等待的词或字", str(program.errors[0]))

    def test_say_errors(self) -> None:
        for text in ("say", "say   ", "say # 只有注释"):
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertIn("需要朗读的文本", str(program.errors[0]))

    def test_scramble(self) -> None:
        program = parse_program("scramble\nscramble 30")
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(program.instructions[0].args, (20,))
        self.assertEqual(program.instructions[1].args, (30,))

    def test_scramble_errors(self) -> None:
        cases = (
            ("scramble 0", "1~1000"),
            ("scramble 1001", "1~1000"),
            ("scramble abc", "1~1000"),
            ("scramble 10 20", "最多 1 个"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_inline_comment(self) -> None:
        program = parse_program("turn R U  # 注释\nreset")
        self.assertTrue(program.ok)
        self.assertEqual(len(program.instructions), 2)

    def test_case_insensitive_keywords(self) -> None:
        program = parse_program(
            "TURN R U\nSHOWCUBE OFF\nLAYER AXES ON"
        )
        self.assertTrue(program.ok)
        self.assertEqual(program.instructions[0].moves[0].notation, "R")
        self.assertEqual(program.instructions[2].args, ("axes", True))

    def test_unknown_command(self) -> None:
        program = parse_program("fly 10")
        self.assertFalse(program.ok)
        self.assertIn("未知指令", str(program.errors[0]))
        self.assertEqual(program.errors[0].line, 1)

    def test_invalid_turn(self) -> None:
        program = parse_program("turn X Y")
        self.assertFalse(program.ok)
        self.assertIn("旋转记号", str(program.errors[0]))

    def test_invalid_arguments(self) -> None:
        cases = (
            ("wait", "需要 1 个参数"),
            ("wait -1", "等待秒数"),
            ("wait abc", "必须是数字"),
            ("speed 9", "速度倍率"),
            ("opacity 2", "不透明度"),
            ("layer axis on", "未知图层"),
            ("layer axes maybe", "on 或 off"),
            ("showcube yes", "on 或 off"),
            ("reset 1", "reset"),
            ("turn", "至少一个旋转记号"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_line_numbers_and_multiple_errors(self) -> None:
        program = parse_program("reset\nfly\nwait -1\nturn X")
        self.assertFalse(program.ok)
        self.assertEqual(
            [error.line for error in program.errors], [2, 3, 4]
        )

    def test_quoted_comment_text(self) -> None:
        program = parse_program('turn R U # "注释"')
        self.assertTrue(program.ok)
        self.assertEqual(len(program.instructions), 1)

    def test_bom(self) -> None:
        program = parse_program("﻿reset")
        self.assertTrue(program.ok)
        self.assertEqual(program.instructions[0].op, "reset")

    def test_example_script(self) -> None:
        text = """# 示例：T-Perm
reset
wait 0.4
turn R U R' U' R' F R2 U' R' U' R U R' F'
wait 0.6
"""
        program = parse_program(text)
        self.assertTrue(program.ok)
        self.assertEqual([item.op for item in program.instructions],
                         ["reset", "wait", "turn", "wait"])
        self.assertEqual(len(program.instructions[2].moves), 14)


class TestRecordWarnings(unittest.TestCase):
    def test_unclosed_start_warns(self) -> None:
        program = parse_program("record start\nwait 1")
        self.assertTrue(program.ok)
        self.assertEqual(len(program.warnings), 1)
        self.assertIn("缺少", str(program.warnings[0]))

    def test_stop_without_start_warns(self) -> None:
        program = parse_program("record stop")
        self.assertTrue(program.ok)
        self.assertEqual(len(program.warnings), 1)
        self.assertIn("没有对应", str(program.warnings[0]))

    def test_duplicate_start_warns(self) -> None:
        program = parse_program(
            "record start\nrecord start\nrecord stop"
        )
        self.assertTrue(program.ok)
        self.assertEqual(len(program.warnings), 1)
        self.assertIn("重复", str(program.warnings[0]))

    def test_paired_recording_has_no_warning(self) -> None:
        program = parse_program("record start\nwait 1\nrecord stop")
        self.assertEqual(program.warnings, [])


class TestAnimationCommands(unittest.TestCase):
    def test_symmetry_by_index_and_name(self) -> None:
        program = parse_program(
            "rotation 3\nrotation 恒等\nmirror 12\nmirror 关于 X=0 平面镜像"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertIs(program.instructions[0].args[0], rotations()[2])
        self.assertIs(program.instructions[1].args[0], rotations()[0])
        self.assertIs(program.instructions[2].args[0], mirrors()[11])
        self.assertIs(program.instructions[3].args[0], mirrors()[0])

    def test_flip_identity_block(self) -> None:
        program = parse_program(
            "flip URF\nflip URF 逆\nflip urf +\nflip UF"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(
            [item.args for item in program.instructions],
            [(18, 1), (18, -1), (18, 1), (7, 1)],
        )

    def test_text_command(self) -> None:
        program = parse_program(
            "text style 28 黄\n"
            "text 5 80 第一行\\n第二行\n"
            "text 50 20 36 FFD700 黄色\n"
            "text 10 10 20 红 单独样式\n"
            "text clear"
        )
        self.assertTrue(program.ok, program.errors)
        args = [item.args for item in program.instructions]
        self.assertEqual(args[0], ("style", 28, "#F2C400"))
        self.assertEqual(
            args[1], ("add", 5.0, 80.0, None, None, "第一行\n第二行")
        )
        self.assertEqual(
            args[2], ("add", 50.0, 20.0, 36, "#FFD700", "黄色")
        )
        self.assertEqual(
            args[3], ("add", 10.0, 10.0, 20, "#CE2618", "单独样式")
        )
        self.assertEqual(args[4], ("clear",))

    def test_text_without_coordinates(self) -> None:
        program = parse_program(
            "text 自动排版的文本\n"
            "text 5 80 明确坐标\n"
            "text 5 80"
        )
        self.assertTrue(program.ok, program.errors)
        args = [item.args for item in program.instructions]
        self.assertEqual(
            args[0],
            ("add", None, None, None, None, "自动排版的文本"),
        )
        self.assertEqual(
            args[1], ("add", 5.0, 80.0, None, None, "明确坐标")
        )
        self.assertEqual(
            args[2], ("add", None, None, None, None, "5 80")
        )

    def test_text_style_errors(self) -> None:
        program = parse_program(
            "text style 3 白\n"
            "text style 24 紫色\n"
            "text style 24"
        )
        self.assertEqual(len(program.errors), 3)

    def test_text_errors(self) -> None:
        program = parse_program(
            "text 101 0 24 白 超范围\n"
            "text 0 0 3 白 字号太小\n"
            "text 0 0 24 紫色 颜色未知\n"
            "text"
        )
        self.assertEqual(len(program.errors), 4)
        self.assertEqual(
            [error.line for error in program.errors], [1, 2, 3, 4]
        )

    def test_flip_errors(self) -> None:
        program = parse_program(
            "flip U\nflip UF -\nflip URF 斜\nflip XYZ"
        )
        self.assertEqual(len(program.errors), 4)
        self.assertEqual(
            [error.line for error in program.errors], [1, 2, 3, 4]
        )

    def test_camera_commands(self) -> None:
        program = parse_program(
            "camera 45 35 9 0.8\norbit 30 10\nzoom 1.5 0.5\nresetview"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(program.instructions[0].args, (45.0, 35.0, 9.0, 0.8))
        self.assertEqual(program.instructions[1].args, (30.0, 10.0, 0.6))
        self.assertEqual(program.instructions[2].args, (1.5, 0.5))
        self.assertEqual(program.instructions[3].args, (0.6,))

    def test_visibility_and_selection(self) -> None:
        program = parse_program(
            "\n".join(
                [
                    "centers off",
                    "centers on",
                    "edges off",
                    "corners on",
                    "blocks off UR URF",
                    "blocks on all",
                    "stickers off 0 1 53",
                    "stickers on all",
                    "select blocks URF U",
                    "select stickers 0 5",
                    "select clear",
                ]
            )
        )
        self.assertTrue(program.ok, program.errors)
        args = [item.args for item in program.instructions]
        self.assertEqual(args[0], (False,))
        self.assertEqual(args[1], (True,))
        self.assertEqual(args[2], (False,))
        self.assertEqual(args[3], (True,))
        self.assertEqual(args[4][0], False)
        self.assertEqual(args[4][1], (6, 18))
        self.assertEqual(args[5], (True, None))
        self.assertEqual(args[6], (False, (0, 1, 53)))
        self.assertEqual(args[7], (True, None))
        self.assertEqual(args[8], ("blocks", (18, 0)))
        self.assertEqual(args[9], ("stickers", (0, 5)))
        self.assertEqual(args[10], ("clear", ()))

    def test_symmetry_errors(self) -> None:
        for text in ("rotation 0", "rotation 25", "mirror 30", "rotation abc", "rotation"):
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any("编号" in str(error) or "未知" in str(error) or "需要" in str(error)
                    for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_camera_errors(self) -> None:
        cases = (
            ("camera 1 2", "3 或 4"),
            ("camera 1 100 9", "pitch"),
            ("camera 1 2 1", "距离"),
            ("camera 1 2 9 -1", "过渡秒数"),
            ("orbit 1", "2 或 3"),
            ("zoom 9", "倍率"),
            ("resetview 1 2", "最多 1 个参数"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_visibility_errors(self) -> None:
        cases = (
            ("centers", "需要 1 个参数"),
            ("centers maybe", "on 或 off"),
            ("edges", "需要 1 个参数"),
            ("corners maybe", "on 或 off"),
            ("blocks off", "至少一个"),
            ("blocks maybe all", "on 或 off"),
            ("blocks off ZZ", "未知的块代号"),
            ("stickers off 54", "0~53"),
            ("stickers on -1", "0~53"),
            ("select fly", "blocks / stickers / clear"),
            ("select clear 1", "不能有参数"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_fill_and_instant_view(self) -> None:
        program = parse_program(
            "fill R 0 1 2\nfill 白 3\nfill none all\n"
            "setview 45 35 9\nsetzoom 1.5"
        )
        self.assertTrue(program.ok, program.errors)
        self.assertEqual(program.instructions[0].args, (Color.R, (0, 1, 2)))
        self.assertEqual(program.instructions[1].args, (Color.U, (3,)))
        self.assertEqual(program.instructions[2].args, (None, None))
        self.assertEqual(
            program.instructions[3].args, (45.0, 35.0, 9.0)
        )
        self.assertEqual(program.instructions[4].args, (1.5,))

    def test_fill_and_instant_view_errors(self) -> None:
        cases = (
            ("fill", "颜色"),
            ("fill X 0", "未知的填色颜色"),
            ("fill R 54", "0~53"),
            ("setview 45 35", "需要 3 个参数"),
            ("setview 1 100 9", "pitch"),
            ("setzoom 9", "倍率"),
            ("setzoom", "需要 1 个参数"),
        )
        for text, expected in cases:
            program = parse_program(text)
            self.assertFalse(program.ok, text)
            self.assertTrue(
                any(expected in str(error) for error in program.errors),
                f"{text}: {program.errors}",
            )

    def test_help_text_lists_all_symmetries(self) -> None:
        text = command_help_text()
        for symmetry in rotations() + mirrors():
            self.assertIn(symmetry.name, text)
        self.assertIn("rotation", text)
        self.assertIn("scramble", text)
        self.assertIn("say", text)
        self.assertIn("space create", text)
        self.assertIn("space delete", text)
        self.assertIn("space clear", text)
        self.assertIn("space clearall", text)
        self.assertIn("centers", text)
        self.assertIn("edges", text)
        self.assertIn("corners", text)
        self.assertIn("blocks", text)
        self.assertIn("record start", text)
        self.assertIn("record stop", text)
        self.assertIn("record select", text)
        self.assertIn("read", text)


if __name__ == "__main__":
    unittest.main()
