"""动画脚本解析：宏定义 -> 逐行切分 -> 校验后的指令列表。

语法是「一行一条指令」，用 ``#`` 开始注释。支持无参数宏和带参数宏：

    def 亮白面 = select blocks U
    def 亮面(块) = select blocks {块}
    开场; 亮白面
    亮面 U

宏体可以用 ``;`` 分隔多条指令，也可以调用其他宏。带参数宏用 ``{参数}``
占位，调用时在宏名后用空格分隔实参。宏在调用行展开，执行时的高亮、断点
和视角跟随都定位到调用行。
"""

from __future__ import annotations

import re

from .commands import COMMAND_NAMES
from .model import Program, RawInstruction, ScriptError
from .validator import validate_instruction

#: 宏展开的最大嵌套深度，避免异常脚本造成过深递归
MAX_MACRO_DEPTH = 100

#: def 后面允许半角或全角空格
_DEF_PATTERN = re.compile(r"^def(?:\s|$)", re.IGNORECASE)

#: 宏定义左侧的「名称(参数, 参数)」，括号可用全角
_SIGNATURE_PATTERN = re.compile(r"^(.*?)\s*[（(]\s*(.*?)\s*[)）]\s*$")

#: 宏体里的参数占位，花括号可用全角
_PLACEHOLDER_PATTERN = re.compile(
    r"[{｛]\s*([^{}｛｝]+?)\s*[}｝]"
)

#: 参数列表的分隔符：半角 / 全角逗号、顿号或空白
_PARAM_SPLIT = re.compile(r"[,，、\s]+")

#: 宏定义：(参数元组, 原始宏体)
Macro = tuple[tuple[str, ...], str]


def _is_definition(content: str) -> bool:
    return bool(_DEF_PATTERN.match(content))


def _split_parts(content: str) -> list[str]:
    """按半角 / 全角分号拆分同一行的多条指令。"""
    return [
        part.strip()
        for part in content.replace("；", ";").split(";")
        if part.strip()
    ]


def _parse_signature(
    left: str,
    line: int,
    program: Program,
) -> tuple[str, tuple[str, ...]] | None:
    """解析宏定义左侧的名称与参数；出错时记录错误并返回 None。"""
    match = _SIGNATURE_PATTERN.match(left)
    if match is None:
        if any(char in left for char in "()（）"):
            program.errors.append(
                ScriptError(
                    line,
                    "宏参数格式应为：名称(参数1, 参数2) = 指令内容",
                )
            )
            return None
        return left.strip(), ()
    name = match.group(1).strip()
    params: list[str] = []
    for token in _PARAM_SPLIT.split(match.group(2).strip()):
        if not token:
            continue
        if "{" in token or "}" in token or "｛" in token or "｝" in token:
            program.errors.append(
                ScriptError(line, f"宏参数名不能包含花括号：{token!r}")
            )
            return None
        if token in params:
            program.errors.append(
                ScriptError(line, f"宏参数「{token}」重复定义")
            )
            return None
        params.append(token)
    return name, tuple(params)


def _check_placeholders(
    name: str,
    params: tuple[str, ...],
    body: str,
    line: int,
    program: Program,
) -> bool:
    """宏体里的 {占位} 必须都是已声明的参数。"""
    used = {match.group(1).strip() for match in _PLACEHOLDER_PATTERN.finditer(body)}
    unknown = used - set(params)
    if not unknown:
        return True
    if not params:
        program.errors.append(
            ScriptError(
                line,
                f"宏「{name}」没有参数，宏体不能使用"
                " "
                + " / ".join("{" + item + "}" for item in sorted(unknown)),
            )
        )
        return False
    program.errors.append(
        ScriptError(
            line,
            f"宏「{name}」使用了未定义的参数："
            + " / ".join("{" + item + "}" for item in sorted(unknown)),
        )
    )
    return False


def _define_macro(
    content: str,
    line: int,
    program: Program,
    macros: dict[str, Macro],
) -> None:
    rest = content[3:].strip()
    rest = rest.replace("＝", "=", 1)
    if "=" not in rest:
        program.errors.append(
            ScriptError(line, "宏定义格式应为：def 名称 = 指令内容")
        )
        return
    left, body = rest.split("=", 1)
    signature = _parse_signature(left.strip(), line, program)
    if signature is None:
        return
    name, params = signature
    body = body.strip()
    if not name:
        program.errors.append(ScriptError(line, "宏名称不能为空"))
        return
    if not body:
        program.errors.append(
            ScriptError(line, f"宏「{name}」的内容不能为空")
        )
        return
    if name.lower() in COMMAND_NAMES:
        program.errors.append(
            ScriptError(line, f"宏名「{name}」不能与内置指令同名")
        )
        return
    if name in macros:
        program.errors.append(ScriptError(line, f"宏「{name}」重复定义"))
        return
    if not _check_placeholders(name, params, body, line, program):
        return
    macros[name] = (params, body)
    program.macros[name] = body


def _match_macro(
    part: str,
    macros: dict[str, Macro],
) -> tuple[str, tuple[str, ...], Macro] | None:
    """把一段文本匹配成宏调用；优先完全同名，其次最长宏名前缀。"""
    if part in macros:
        return part, (), macros[part]
    first = part.split(None, 1)[0]
    for name in sorted(macros, key=len, reverse=True):
        if not (
            len(part) > len(name)
            and part.startswith(name)
            and part[len(name)].isspace()
        ):
            continue
        # 无参数宏只处理“宏名 + 参数”的误用；带参数宏正常读取实参。
        if not macros[name][0] and first != name:
            continue
        return name, tuple(part[len(name):].split()), macros[name]
    return None


def _substitute(
    body: str,
    params: tuple[str, ...],
    args: tuple[str, ...],
) -> str:
    def replace(match: re.Match[str]) -> str:
        return args[params.index(match.group(1).strip())]

    return _PLACEHOLDER_PATTERN.sub(replace, body)


def _expand_macro(
    name: str,
    args: tuple[str, ...],
    macro: Macro,
    macros: dict[str, Macro],
    stack: tuple[tuple[str, tuple[str, ...]], ...],
    line: int,
    program: Program,
) -> list[str]:
    params, body = macro
    if not params and args:
        program.errors.append(
            ScriptError(
                line,
                f"宏「{name}」不支持参数；请单独一行或用 ; 分隔后调用",
            )
        )
        return []
    if len(args) != len(params):
        program.errors.append(
            ScriptError(
                line,
                f"宏「{name}」需要 {len(params)} 个参数，实际 {len(args)} 个",
            )
        )
        return []
    chain_key = (name, args)
    if chain_key in stack:
        chain = " → ".join(item[0] for item in stack + (chain_key,))
        program.errors.append(ScriptError(line, f"宏循环引用：{chain}"))
        return []
    if len(stack) >= MAX_MACRO_DEPTH:
        program.errors.append(
            ScriptError(line, f"宏嵌套层数超过 {MAX_MACRO_DEPTH}")
        )
        return []
    text = _substitute(body, params, args) if params else body
    result: list[str] = []
    for part in text.replace("；", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        matched = _match_macro(part, macros)
        if matched is None:
            result.append(part)
            continue
        sub_name, sub_args, sub_macro = matched
        result.extend(
            _expand_macro(
                sub_name,
                sub_args,
                sub_macro,
                macros,
                stack + (chain_key,),
                line,
                program,
            )
        )
    return result


def _parse_command(
    content: str,
    line: int,
    program: Program,
    macros: dict[str, Macro],
) -> None:
    tokens = content.split()
    op = tokens[0].lower()
    if op not in COMMAND_NAMES:
        available = list(COMMAND_NAMES) + list(macros)
        program.errors.append(
            ScriptError(
                line,
                f"未知指令「{tokens[0]}」，可用：" + " / ".join(available),
            )
        )
        return
    raw = RawInstruction(op, tuple(tokens[1:]), line, content)
    instruction = validate_instruction(raw, program.errors)
    if instruction is not None:
        program.instructions.append(instruction)


def parse_program(text: str) -> Program:
    """解析并校验一整段脚本；错误会收集到 ``Program.errors``。"""
    if text.startswith("﻿"):
        text = text[1:]
    program = Program(source=text)
    macros: dict[str, Macro] = {}
    lines: dict[int, str] = {}
    definition_lines: set[int] = set()

    # 第一遍收集宏定义，允许宏体引用后面才定义的宏。
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        content = raw_line.split("#", 1)[0].strip()
        lines[line_number] = content
        if content and _is_definition(content):
            definition_lines.add(line_number)
            _define_macro(content, line_number, program, macros)

    # 第二遍解析普通指令和宏调用；一行可以用 ; 或 ；连写多条。
    for line_number in sorted(lines):
        content = lines[line_number]
        if not content or line_number in definition_lines:
            continue
        for part in _split_parts(content):
            matched = _match_macro(part, macros)
            if matched is None:
                _parse_command(part, line_number, program, macros)
                continue
            name, args, macro = matched
            for expanded in _expand_macro(
                name, args, macro, macros, (), line_number, program
            ):
                _parse_command(expanded, line_number, program, macros)
    _check_record_pairing(program)
    return program


def _check_record_pairing(program: Program) -> None:
    """检查 record start / record stop 是否成对；只产生警告，不阻止运行。"""
    open_line = None
    for instruction in program.instructions:
        if instruction.op != "record":
            continue
        action = instruction.args[0]
        if action == "start":
            if open_line is not None:
                program.warnings.append(
                    ScriptError(
                        instruction.line,
                        f"record start 重复：第 {open_line} 行的录制还没有 "
                        "record stop",
                    )
                )
            else:
                open_line = instruction.line
        elif action == "stop":
            if open_line is None:
                program.warnings.append(
                    ScriptError(
                        instruction.line,
                        "record stop 没有对应的 record start",
                    )
                )
            else:
                open_line = None
    if open_line is not None:
        program.warnings.append(
            ScriptError(open_line, "record start 缺少对应的 record stop")
        )
