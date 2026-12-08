from __future__ import annotations

import os

import pytest

from scripts.check_memory_integration import smoke


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("RENTALMIND_RUN_INTEGRATION") != "1",
    reason="set RENTALMIND_RUN_INTEGRATION=1 to use the existing Docker services",
)
def test_memory_integration_against_existing_containers() -> None:
    """Run the same isolated 5D smoke path under pytest when explicitly enabled."""

    import asyncio

    asyncio.run(smoke())
