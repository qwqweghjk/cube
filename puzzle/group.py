"""有限置换群与简化版 Schreier–Sims。

提供：
- 轨道；
- Schreier 树 / 横截；
- 稳定子链；
- 群阶；
- 成员判定。

它回答的是“群有多大、状态是否可达”，不负责找最短动作序列；
最短解仍然交给 `puzzle.search`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .permutation import (
    compose,
    identity,
    inverse,
    is_identity,
)


class GroupTooLarge(RuntimeError):
    """稳定子链的生成元数量超过上限。"""


@dataclass(frozen=True)
class GroupLevel:
    base: int
    orbit_size: int
    transversal: dict[int, tuple[int, ...]]


class PermutationGroup:
    """由若干置换生成的有限群。"""

    def __init__(
        self,
        generators: Iterable[Iterable[int]],
        degree: int | None = None,
        max_generators: int = 200_000,
    ) -> None:
        gens = []
        for gen in generators:
            values = tuple(gen)
            if not values:
                continue
            if degree is None:
                degree = len(values)
            if len(values) != degree:
                raise ValueError(
                    f"生成元长度不一致：{len(values)} != {degree}"
                )
            if sorted(values) != list(range(degree)):
                raise ValueError(f"生成元不是置换：{values}")
            if not is_identity(values):
                gens.append(values)
        if degree is None:
            degree = 0
        self.degree = degree
        self.generators = self._reduce(gens)
        self.max_generators = max_generators
        self._chain: list[GroupLevel] | None = None

    # ------------------------------------------------------------------ 基础
    @staticmethod
    def _reduce(generators: Iterable[tuple[int, ...]]) -> tuple[tuple[int, ...], ...]:
        seen = set()
        result = []
        for gen in generators:
            if gen in seen or is_identity(gen):
                continue
            seen.add(gen)
            result.append(gen)
        return tuple(result)

    def _check(self) -> None:
        if self.degree == 0:
            raise ValueError("没有生成元，无法确定群的阶")

    # ------------------------------------------------------------------ 轨道
    def orbit(self, point: int, gens=None) -> set[int]:
        self._check()
        generators = self.generators if gens is None else tuple(gens)
        seen = {point}
        queue = [point]
        while queue:
            current = queue.pop()
            for gen in generators:
                target = gen[current]
                if target not in seen:
                    seen.add(target)
                    queue.append(target)
        return seen

    def _schreier_tree(self, base: int, gens) -> dict[int, tuple[int, ...]]:
        """返回把 base 送到轨道上每个点的置换。"""
        start = identity(self.degree)
        transversal = {base: start}
        queue = [base]
        while queue:
            point = queue.pop(0)
            prefix = transversal[point]
            for gen in gens:
                target = gen[point]
                if target not in transversal:
                    transversal[target] = compose(prefix, gen)
                    queue.append(target)
        return transversal

    # ------------------------------------------------------------------ 稳定子链
    def stabilizer_chain(self) -> list[GroupLevel]:
        if self._chain is not None:
            return self._chain
        if not self.generators:
            self._chain = []
            return self._chain

        current = self.generators
        chain: list[GroupLevel] = []
        for _ in range(self.degree + 1):
            base = next(
                (
                    point
                    for point in range(self.degree)
                    if any(gen[point] != point for gen in current)
                ),
                None,
            )
            if base is None:
                break
            transversal = self._schreier_tree(base, current)
            chain.append(GroupLevel(base, len(transversal), transversal))

            new_generators = []
            for point, prefix in transversal.items():
                for gen in current:
                    target = gen[point]
                    suffix = transversal[target]
                    # prefix: base -> point; gen: point -> target;
                    # inverse(suffix): target -> base
                    stabilizer = compose(
                        compose(prefix, gen), inverse(suffix)
                    )
                    if (
                        stabilizer[base] == base
                        and not is_identity(stabilizer)
                    ):
                        new_generators.append(stabilizer)
            current = self._reduce(new_generators)
            if len(current) > self.max_generators:
                raise GroupTooLarge(
                    f"稳定子生成元超过 {self.max_generators} 个"
                )
        self._chain = chain
        return chain

    def order(self) -> int:
        if not self.generators:
            return 1
        result = 1
        for level in self.stabilizer_chain():
            result *= level.orbit_size
        return result

    def contains(self, perm: Iterable[int]) -> bool:
        values = tuple(perm)
        if len(values) != self.degree or sorted(values) != list(range(self.degree)):
            return False
        if not self.generators:
            return is_identity(values)
        current = values
        for level in self.stabilizer_chain():
            if current[level.base] == level.base:
                continue
            prefix = level.transversal.get(current[level.base])
            if prefix is None:
                return False
            current = compose(current, inverse(prefix))
        return is_identity(current)

    # ------------------------------------------------------------------ 便捷
    def is_transitive(self) -> bool:
        self._check()
        return len(self.orbit(0)) == self.degree

    def orbits(self) -> list[set[int]]:
        self._check()
        remaining = set(range(self.degree))
        result = []
        while remaining:
            point = next(iter(remaining))
            orbit = self.orbit(point)
            result.append(orbit)
            remaining -= orbit
        return result

    def __len__(self) -> int:
        return self.order()
