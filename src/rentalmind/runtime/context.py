"""Compatibility exports for the phase 2 Context Provider implementation."""

from ..context.assembler import ContextAssembler
from ..context.models import ContextSnapshot


class MinimalContextAssembler(ContextAssembler):
    """Backward-compatible name for the unified ContextAssembler."""

