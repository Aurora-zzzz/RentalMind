"""Compatibility entry point for the unified capability registry."""

from ..capabilities.registry import CapabilityRegistry

ToolRegistry = CapabilityRegistry

__all__ = ["ToolRegistry"]

