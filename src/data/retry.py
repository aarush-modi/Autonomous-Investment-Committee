import functools
import random
import time
from collections.abc import Callable


def retry_transient(
    is_transient: Callable[[Exception], bool],
    attempts: int = 3,
    base_delay: float = 2.0,
    max_delay: float = 30.0,
):
    """Retry a sync provider call on transient failures (rate limits, dropped connections),
    with exponential backoff and jitter. Any other exception is raised immediately.

    Put it below @cached so a cache hit never waits on a retry.
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            for attempt in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except Exception as e:
                    if attempt == attempts or not is_transient(e):
                        raise
                    # Jitter between 50% and 100% of the backoff, so agents running in parallel
                    # don't retry in lockstep but every wait is still a real pause
                    backoff = min(max_delay, base_delay * 2 ** (attempt - 1))
                    delay = random.uniform(backoff / 2, backoff)
                    print(f"  {func.__qualname__} failed ({type(e).__name__}), retrying in {delay:.1f}s "
                          f"(attempt {attempt + 1}/{attempts})")
                    time.sleep(delay)
        return wrapper
    return decorator
