"""Call ``operator.run`` whether it is a plain or an ``async`` method."""
from __future__ import annotations

import asyncio
import inspect
from concurrent.futures import ThreadPoolExecutor
from typing import Any


def call_operator_run(operator: Any, **run_params: Any) -> Any:
    """Run the operator and wait for it if ``run`` is a coroutine function.

    Some DataFlow operators (e.g. ``RetrievalGenerator``) declare
    ``async def run``; calling them without awaiting returns an un-run
    coroutine and the node would be reported as successful with no output.
    """
    result = operator.run(**run_params)
    if not inspect.isawaitable(result):
        return result
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_await(result))
    # Already inside an event loop (e.g. called from async code): use a thread.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, _await(result)).result()


async def _await(awaitable: Any) -> Any:
    return await awaitable
