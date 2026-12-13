"""动画脚本的数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..moves import Move


@dataclass(frozen=True)
class ScriptError:
    """一条带行号的脚本错误。"""

    line: int
    message: str

    def __str__(self) -> str:
        return f"第 {self.line} 行：{self.message}"


@dataclass(frozen=True)
class RawInstruction:
    """解析器产出的原始指令：操作名 + 尚未转换的参数字符串。"""

    op: str
    tokens: tuple[str, ...]
    line: int
    raw: str


@dataclass(frozen=True)
class Instruction:
    """校验通过、参数已经转换好的可执行指令。"""

    op: str
    args: tuple
    line: int
    moves: tuple[Move, ...] = ()
    raw: str = ""


@dataclass
class Program:
    """一份脚本的解析结果：指令列表 + 宏定义 + 全部错误。"""

    instructions: list[Instruction] = field(default_factory=list)
    errors: list[ScriptError] = field(default_factory=list)
    #: 不影响运行、但需要提醒的问题（例如 record start / stop 不成对）
    warnings: list[ScriptError] = field(default_factory=list)
    source: str = ""
    #: 宏名 -> 宏体（未展开的原始文本）
    macros: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors
