"""具体谜题注册表。"""

from .pyraminx import PYRAMINX_SPEC
from .two_by_two import TWO_BY_TWO_SPEC, TWO_BY_TWO_URF_SPEC

__all__ = [
    "PYRAMINX_SPEC",
    "TWO_BY_TWO_SPEC",
    "TWO_BY_TWO_URF_SPEC",
]
