"""把二阶魔方注册成 PuzzleSpec。"""

from __future__ import annotations

from core.moves import FACES, Move
from core.symmetry import rotations
from cube2.core import move_permutations, symmetry_sticker_permutation

from ..spec import PuzzleMove, PuzzleSpec


def _move(face: str, turns: int) -> PuzzleMove:
    move = Move(face, turns)
    _block_perm, sticker_perm = move_permutations(move)
    return PuzzleMove(
        name=move.notation,
        permutation=sticker_perm,
        group=face,
    )


#: 24 张角块贴纸的还原态（本地下标）
SOLVED = tuple(range(24))

#: 18 个基本动作
MOVES = tuple(
    _move(face, turns)
    for face in FACES
    for turns in (1, 2, -1)
)

#: 24 个整体旋转在贴纸槽上的置换
SYMMETRIES = tuple(
    symmetry_sticker_permutation(symmetry) for symmetry in rotations()
)

#: 全部 18 动作的二阶规格；群阶 88,179,840
TWO_BY_TWO_SPEC = PuzzleSpec(
    name="二阶魔方",
    sticker_count=24,
    solved=SOLVED,
    moves=MOVES,
    symmetries=SYMMETRIES,
)

#: 只允许 U/R/F 的规格；群阶 3,674,160
URF_MOVES = tuple(
    _move(face, turns)
    for face in "URF"
    for turns in (1, 2, -1)
)

TWO_BY_TWO_URF_SPEC = PuzzleSpec(
    name="二阶魔方（固定 DBL 角）",
    sticker_count=24,
    solved=SOLVED,
    moves=URF_MOVES,
    symmetries=SYMMETRIES,
)
