"""自定义动画脚本：解析、校验与指令模型（纯 Python，不依赖 Qt）。"""

from .commands import COMMAND_HELP, COMMAND_NAMES, command_help_text
from .model import Instruction, Program, RawInstruction, ScriptError
from .parser import parse_program

__all__ = [
    "COMMAND_HELP",
    "COMMAND_NAMES",
    "Instruction",
    "Program",
    "RawInstruction",
    "ScriptError",
    "command_help_text",
    "parse_program",
]
