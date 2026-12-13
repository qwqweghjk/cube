"""置换工具（纯 Python）。

约定
====
- 置换 `p` 是长度 `n` 的元组，表示位置映射 `i -> p[i]`。
- `compose(a, b)`：先做 `a`，再做 `b`，结果是 `b[a[i]]`。
- `permute(values, p)`：按“搬运”语义，`result[p[i]] = values[i]`。

这两个方向不同，写新谜题时最容易混。`compose` 用于群论运算，
`permute` 用于把一个状态按动作搬到新槽位。
"""

from __future__ import annotations

import math
from typing import Iterable

Permutation = tuple[int, ...]


def _validate(perm: Iterable[int]) -> Permutation:
    values = tuple(perm)
    n = len(values)
    if sorted(values) != list(range(n)):
        raise ValueError(f"不是 0..{n - 1} 的排列：{values}")
    return values


def identity(n: int) -> Permutation:
    return tuple(range(n))


def compose(first: Iterable[int], second: Iterable[int]) -> Permutation:
    """先做 first，再做 second：`result[i] = second[first[i]]`。"""
    a = tuple(first)
    b = tuple(second)
    if len(a) != len(b):
        raise ValueError(f"置换长度不同：{len(a)} != {len(b)}")
    return tuple(b[a[i]] for i in range(len(a)))


def inverse(perm: Iterable[int]) -> Permutation:
    values = _validate(perm)
    result = [0] * len(values)
    for source, destination in enumerate(values):
        result[destination] = source
    return tuple(result)


def permute(values: Iterable, perm: Iterable[int]) -> list:
    """搬运：`result[perm[i]] = values[i]`。"""
    source = list(values)
    destination = tuple(perm)
    if len(source) != len(destination):
        raise ValueError(f"值数量与置换长度不同：{len(source)} != {len(destination)}")
    result = [None] * len(source)
    for i, target in enumerate(destination):
        result[target] = source[i]
    return result


def cycles(perm: Iterable[int]) -> list[tuple[int, ...]]:
    """循环分解，不包含长度 1 的循环。"""
    values = _validate(perm)
    seen = [False] * len(values)
    result: list[tuple[int, ...]] = []
    for start in range(len(values)):
        if seen[start] or values[start] == start:
            seen[start] = True
            continue
        cycle: list[int] = []
        current = start
        while not seen[current]:
            seen[current] = True
            cycle.append(current)
            current = values[current]
        if len(cycle) > 1:
            result.append(tuple(cycle))
    return result


def order(perm: Iterable[int]) -> int:
    """置换的阶：各循环长度的最小公倍数。"""
    values = _validate(perm)
    seen = [False] * len(values)
    result = 1
    for start in range(len(values)):
        if seen[start]:
            continue
        length = 0
        current = start
        while not seen[current]:
            seen[current] = True
            current = values[current]
            length += 1
        result = math.lcm(result, length)
    return result


def parity(perm: Iterable[int]) -> int:
    """0 偶置换，1 奇置换。"""
    values = _validate(perm)
    seen = [False] * len(values)
    transpositions = 0
    for start in range(len(values)):
        if seen[start]:
            continue
        length = 0
        current = start
        while not seen[current]:
            seen[current] = True
            current = values[current]
            length += 1
        transpositions += length - 1
    return transpositions % 2


def cycle(n: int, points: Iterable[int]) -> Permutation:
    """构造一个循环置换，例如 cycle(4, [0,1,2]) = (1,2,0,3)。"""
    values = list(points)
    if not values:
        return identity(n)
    result = list(range(n))
    for source, target in zip(values, values[1:] + values[:1]):
        result[source] = target
    return tuple(result)


def power(perm: Iterable[int], exponent: int) -> Permutation:
    values = _validate(perm)
    if exponent == 0:
        return identity(len(values))
    if exponent < 0:
        return power(inverse(values), -exponent)
    result = identity(len(values))
    for _ in range(exponent):
        result = compose(result, values)
    return result


def rank(perm: Iterable[int]) -> int:
    """字典序 Lehmer 编码，范围 0..n!-1。"""
    values = _validate(perm)
    n = len(values)
    result = 0
    for i in range(n):
        smaller = sum(1 for j in range(i + 1, n) if values[j] < values[i])
        result += smaller * math.factorial(n - 1 - i)
    return result


def unrank(code: int, n: int) -> Permutation:
    """rank 的逆运算。"""
    if n < 0:
        raise ValueError("n 不能为负")
    total = math.factorial(n)
    if not 0 <= code < total:
        raise ValueError(f"编码 {code} 超出 0..{total - 1}")
    pool = list(range(n))
    result: list[int] = []
    for i in range(n):
        factorial = math.factorial(n - 1 - i)
        index, code = divmod(code, factorial)
        result.append(pool.pop(index))
    return tuple(result)


def is_identity(perm: Iterable[int]) -> bool:
    values = tuple(perm)
    return all(index == value for index, value in enumerate(values))
