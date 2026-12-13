"""任意拓扑置换谜题框架：置换、群论、规格与搜索。"""

from .group import PermutationGroup, GroupTooLarge
from .permutation import (
    compose,
    cycle,
    cycles,
    identity,
    inverse,
    order,
    parity,
    permute,
    rank,
    unrank,
)
from .search import (
    SearchMove,
    SearchProblem,
    SearchResult,
    bidirectional_solve,
    bfs,
    collect,
)
from .spec import PuzzleMove, PuzzleSpec

__all__ = [
    "GroupTooLarge",
    "PermutationGroup",
    "PuzzleMove",
    "PuzzleSpec",
    "SearchMove",
    "SearchProblem",
    "SearchResult",
    "bfs",
    "bidirectional_solve",
    "collect",
    "compose",
    "cycle",
    "cycles",
    "identity",
    "inverse",
    "order",
    "parity",
    "permute",
    "rank",
    "unrank",
]
