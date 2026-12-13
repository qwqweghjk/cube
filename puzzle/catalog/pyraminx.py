"""把金字塔魔方注册成 PuzzleSpec。"""

from __future__ import annotations

from pyraminx.core import puzzle_spec

#: 36 张贴纸、24 个动作的金字塔规格；群阶 75,582,720
PYRAMINX_SPEC = puzzle_spec()

__all__ = ["PYRAMINX_SPEC", "puzzle_spec"]
