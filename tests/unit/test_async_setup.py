"""Smoke test: pytest-asyncio runs `async def` tests on a real event loop (asyncio_mode=auto)."""

import asyncio


async def test_async_tests_run_on_an_event_loop() -> None:
    await asyncio.sleep(0)  # yields to the loop; fails outside a running event loop

    assert asyncio.get_running_loop().is_running()
