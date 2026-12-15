"""Shared pytest configuration for the phase 1 runtime tests."""

import pytest


@pytest.fixture(autouse=True)
def offline_embedding_default(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
