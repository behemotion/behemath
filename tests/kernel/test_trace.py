from fractions import Fraction as F

from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace


def test_add_and_truncate() -> None:
    trace = Trace()
    for i in range(205):
        trace.add("add", [Num(F(i)), Num(F(1))], Num(F(i + 1)))
    assert len(trace.steps) == Trace.MAX_STEPS == 200
    assert trace.truncated
    assert trace.steps[0].op == "add" and trace.steps[0].result == Num(F(1))
    assert trace.steps[0].note is None


def test_note_and_text_values() -> None:
    trace = Trace()
    trace.add("rows", ["12"], "9", note="3 rows skipped: `volume` is null")
    assert trace.steps[0].note == "3 rows skipped: `volume` is null"
    assert not trace.truncated
