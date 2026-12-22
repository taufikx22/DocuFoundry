"""Bounded exponential backoff retry policy respecting retryability (Section 22)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from docufoundry.extraction.base import ProviderBackendError

T = TypeVar("T")


def call_with_retry(
    fn: Callable[[int], T],
    max_attempts: int = 3,
    base_backoff_seconds: float = 0.1,
    on_retry: Callable[[int, Exception], None] | None = None,
) -> tuple[T, int]:
    """Invoke ``fn(attempt_number)`` with bounded retries for retryable errors only.

    Returns ``(result, attempts_used)``.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn(attempt), attempt
        except ProviderBackendError as exc:
            last_exc = exc
            if not exc.retryable or attempt >= max_attempts:
                raise
            if on_retry is not None:
                on_retry(attempt, exc)
            time.sleep(base_backoff_seconds * (2 ** (attempt - 1)))
        except TimeoutError as exc:
            last_exc = exc
            if attempt >= max_attempts:
                raise
            if on_retry is not None:
                on_retry(attempt, exc)
            time.sleep(base_backoff_seconds * (2 ** (attempt - 1)))

    assert last_exc is not None
    raise last_exc
