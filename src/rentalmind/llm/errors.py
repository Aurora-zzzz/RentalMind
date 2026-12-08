"""Errors raised while adapting a model provider to the runtime protocol."""

from __future__ import annotations


class LLMAdapterError(Exception):
    """Base class for expected provider-adapter failures."""


class LLMConfigurationError(LLMAdapterError):
    """Required provider configuration is missing or invalid."""


class ProviderRequestError(LLMAdapterError):
    """The provider request could not be sent or was rejected."""


class ProviderResponseError(LLMAdapterError):
    """The provider response cannot be converted to a canonical action."""
