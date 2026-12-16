"""Wall-clock budgets for tests.

Bounds are tuned on a fast workstation. CI runners are slower and noisier, so every
upper bound on elapsed time goes through :func:`budget`, scaled by the environment
variable ``BEHEMATH_TEST_TIME_FACTOR`` (a number >= 1; anything else means 1).
"""

from __future__ import annotations

import os


def _read_factor() -> float:
    try:
        value = float(os.environ.get("BEHEMATH_TEST_TIME_FACTOR", "1"))
    except ValueError:
        return 1.0
    return value if value >= 1.0 else 1.0  # also rejects NaN


FACTOR = _read_factor()


def budget(seconds: float) -> float:
    """Return an upper bound of ``seconds`` scaled for the machine running the tests."""
    return seconds * FACTOR
