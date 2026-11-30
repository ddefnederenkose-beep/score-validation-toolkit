"""Retry flaky data fetches a few times before giving up."""

from __future__ import annotations

import time
from collections.abc import Callable

from score_validation.data.bars import PriceFetchError


def with_retries[T](
    fn: Callable[[], T],
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call ``fn``; on ``PriceFetchError`` wait ``base_delay * 2**i`` seconds and try again.

    Re-raises the last error after ``attempts`` tries. Other exceptions are not retried: they are
    bugs, not network hiccups.
    """
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    for i in range(attempts):
        try:
            return fn()
        except PriceFetchError:
            if i == attempts - 1:
                raise
            sleep(base_delay * 2**i)
    raise AssertionError("unreachable")
