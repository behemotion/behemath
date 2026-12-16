"""Resource limits every computation runs under."""

from dataclasses import dataclass

MAX_WORKERS = 8  # the most symbolic worker processes one server keeps (`workers` setting)


@dataclass(frozen=True)
class Limits:
    max_expression_chars: int = 2000
    max_text_chars: int = 200_000
    max_exponent: int = 10_000
    max_digits: int = 100_000
    max_rows: int = 50_000
    max_input_bytes: int = 10_000_000
    time_limit_s: float = 10.0
    worker_memory_mb: int = 1024
    max_depth: int = 200
    max_output_chars: int = 2_000_000
