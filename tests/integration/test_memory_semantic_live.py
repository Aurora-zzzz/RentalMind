from __future__ import annotations

import os

import pytest

from scripts.check_memory_semantic import smoke


@pytest.mark.integration
@pytest.mark.skipif(
    os.getenv("RENTALMIND_RUN_INTEGRATION") != "1",
    reason="set RENTALMIND_RUN_INTEGRATION=1 to use the existing Docker services",
)
def test_semantic_memory_integration_against_existing_containers() -> None:
    import asyncio

    asyncio.run(smoke())
