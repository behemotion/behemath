"""The step trace: what was computed, in order (spec 7)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar

from behemath.kernel.numbers import Num


@dataclass(frozen=True)
class Step:
    op: str
    inputs: tuple[Num | str, ...]
    result: Num | str
    note: str | None = None


@dataclass
class Trace:
    MAX_STEPS: ClassVar[int] = 200

    steps: list[Step] = field(default_factory=list)
    truncated: bool = False

    def add(
        self,
        op: str,
        inputs: Sequence[Num | str],
        result: Num | str,
        note: str | None = None,
    ) -> None:
        if len(self.steps) >= self.MAX_STEPS:
            self.truncated = True
            return
        self.steps.append(Step(op, tuple(inputs), result, note))
