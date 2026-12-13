"""谜题规格：贴纸槽 + 动作置换 + 目标态 + 对称操作。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Hashable, Iterable

from .group import PermutationGroup
from .permutation import inverse, permute
from .search import SearchMove, SearchProblem


@dataclass(frozen=True)
class PuzzleMove:
    name: str
    permutation: tuple[int, ...]
    group: Hashable | None = None
    inverse: int | None = None


@dataclass(frozen=True)
class PuzzleSpec:
    name: str
    sticker_count: int
    solved: tuple[int, ...]
    moves: tuple[PuzzleMove, ...]
    symmetries: tuple[tuple[int, ...], ...] = ()

    def __post_init__(self) -> None:
        if len(self.solved) != self.sticker_count:
            raise ValueError("solved 长度与 sticker_count 不一致")
        for move in self.moves:
            if len(move.permutation) != self.sticker_count:
                raise ValueError(f"动作 {move.name} 的置换长度不一致")
        for symmetry in self.symmetries:
            if len(symmetry) != self.sticker_count:
                raise ValueError("对称操作的长度不一致")

    # ------------------------------------------------------------------ 动作
    def apply(self, state: Iterable[int], move_index: int):
        return tuple(permute(tuple(state), self.moves[move_index].permutation))

    def move_index(self, name: str) -> int:
        for index, move in enumerate(self.moves):
            if move.name == name:
                return index
        raise KeyError(name)

    def inverse_moves(self) -> tuple[int | None, ...]:
        lookup = {
            inverse(move.permutation): index
            for index, move in enumerate(self.moves)
        }
        result = []
        for index, move in enumerate(self.moves):
            if move.inverse is not None:
                result.append(move.inverse)
            else:
                result.append(lookup.get(inverse(move.permutation)))
        return tuple(result)

    # ------------------------------------------------------------------ 校验
    def validate(self, state: Iterable[int]) -> bool:
        values = tuple(state)
        return (
            len(values) == self.sticker_count
            and sorted(values) == list(range(self.sticker_count))
        )

    def canonical(self, state: Iterable[int]) -> tuple[int, ...]:
        values = tuple(state)
        if not self.symmetries:
            return values
        return min(
            tuple(permute(values, symmetry)) for symmetry in self.symmetries
        )

    # ------------------------------------------------------------------ 群
    def group(self, max_generators: int = 200_000) -> PermutationGroup:
        return PermutationGroup(
            (move.permutation for move in self.moves),
            degree=self.sticker_count,
            max_generators=max_generators,
        )

    # ------------------------------------------------------------------ 搜索
    def to_search_problem(
        self,
        start: Iterable[int],
        goal: Iterable[int] | None = None,
        key: Callable[[tuple[int, ...]], Hashable] | None = None,
        can_follow: Callable[[int | None, int], bool] | None = None,
    ) -> SearchProblem:
        inverses = self.inverse_moves()
        moves = []
        for index, move in enumerate(self.moves):
            if inverses[index] is None:
                raise ValueError(
                    f"动作 {move.name} 的逆动作不在动作集合里，无法做双向搜索"
                )
            moves.append(
                SearchMove(
                    name=move.name,
                    apply=lambda state, i=index: self.apply(state, i),
                    group=move.group,
                    inverse=inverses[index],
                )
            )
        return SearchProblem(
            start=tuple(start),
            goal=self.solved if goal is None else tuple(goal),
            moves=tuple(moves),
            key=key or (lambda state: state),
            can_follow=can_follow,
        )
