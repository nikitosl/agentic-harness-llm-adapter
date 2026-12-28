"""Failing test that demonstrates cancellation doesn't work on blocking sync code.

A task blocked inside a
synchronous call (futex / blocking I/O / C-level lock) cannot be cancelled by
asyncio, because ``CancelledError`` can only be delivered at an ``await`` point.
The cleanup code knows this and *tries* to cancel, but gives up after a tiny
timeout, leaving zombie threads that accumulate until the process is killed.

``AsyncExecutor.close()`` hangs forever on a task blocked in a worker thread
(the bug addressed by PR #4548).
"""

import threading
import time

import pytest

from openhands.sdk.utils.async_executor import AsyncExecutor


# ── AsyncExecutor.close() hangs forever ───────────────────────────────────


@pytest.mark.xfail(
    strict=False,
    reason="AsyncExecutor cannot cancel synchronous work blocked in a worker thread",
)
def test_async_executor_close_hangs_on_blocking_task():
    """AsyncExecutor.close() must not hang when a task is blocked in a worker
    thread that ignores cancellation.

    Without the fix (PR #4548): ``close()`` calls
    ``portal_cm.__exit__(None, None, None)`` which takes anyio's graceful path
    (``cancel_remaining=False``) and waits forever for the task to finish on
    its own.

    With the fix: ``close()`` cancels remaining tasks and bounds the thread
    join with a timeout, so it returns even when the task ignores cancellation.
    """
    from anyio.to_thread import run_sync

    thread_alive = threading.Event()

    async def blocked_in_worker_thread():
        thread_alive.set()
        # anyio cannot deliver cancellation until the worker thread returns.
        await run_sync(lambda: time.sleep(300))

    executor = AsyncExecutor()
    executor.portal.start_task_soon(blocked_in_worker_thread)
    time.sleep(0.2)  # let the task start

    done = threading.Event()

    def _close():
        try:
            # Try with timeout (available if PR #4548 is applied); fall back
            # to the unpatched close() signature.
            executor.close()
        finally:
            done.set()

    threading.Thread(target=_close, daemon=True).start()

    # Without the fix, close() hangs forever — fail after 5s rather than hang.
    assert done.wait(timeout=5), (
        "AsyncExecutor.close() hung >5s on a task blocked in a worker thread. "
        "The task ignores cancellation (blocked in sync code), and close() "
        "does not bound the wait."
    )
    assert thread_alive.is_set(), "Task thread should have started"
