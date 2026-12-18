import time
from fractions import Fraction as F

import pytest

from behemath.kernel.errors import InvalidInput, MathError
from behemath.kernel.expr.evaluate import (
    calls_in,
    evaluate,
    evaluate_sheet,
    names_in,
)
from behemath.kernel.expr.parser import parse_expression
from behemath.kernel.expr.sheet import order
from behemath.kernel.limits import Limits
from behemath.kernel.numbers import Num
from behemath.kernel.trace import Trace
from tests.timing import budget

L = Limits()


def test_order_puts_dependencies_first_and_keeps_written_order() -> None:
    assert order({"c": ["a", "b"], "a": [], "b": ["a"]}) == ["a", "b", "c"]
    assert order({"x": [], "y": [], "z": []}) == ["x", "y", "z"]
    assert order({"tax": ["margin"], "margin_pct": ["margin"], "margin": []}) == [
        "margin", "tax", "margin_pct"]  # fmt: skip


@pytest.mark.parametrize(
    ("uses", "cycle"),
    [({"a": ["a"]}, "a → a"), ({"a": ["b"], "b": ["a"]}, "a → b → a"),
     ({"k": [], "a": ["b"], "b": ["c"], "c": ["a"]}, "a → b → c → a")],
)  # fmt: skip
def test_a_cycle_is_named(uses: dict[str, list[str]], cycle: str) -> None:
    with pytest.raises(InvalidInput) as info:
        order(uses)
    assert info.value.hint == cycle


def test_a_long_chain_does_not_recurse() -> None:
    uses = {f"d{i}": [f"d{i - 1}"] if i else [] for i in range(200)}
    assert order(dict(reversed(uses.items()))) == [f"d{i}" for i in range(200)]


def sheet(defs: dict[str, str], final: str | None = None, variables: dict[str, F] | None = None,
          trace: Trace | None = None, notes: list[str] | None = None,
          ) -> tuple[dict[str, Num], Num | None]:  # fmt: skip
    vs = {k: Num(v) for k, v in (variables or {}).items()}
    declared = set(vs) | set(defs)
    trees = {n: parse_expression(t, "en", L, declared=declared) for n, t in defs.items()}
    names = order(
        {n: [u for u in names_in(t) + calls_in(t) if u in defs] for n, t in trees.items()}
    )
    last = None if final is None else (parse_expression(final, "en", L, declared=declared), final)
    return evaluate_sheet(
        [(n, trees[n], defs[n]) for n in names], last, vs, L, "half_up", trace, notes
    )


def test_the_spec_example() -> None:
    values, headline = sheet(
        {"margin": "revenue - cost", "margin_pct": "margin / revenue * 100", "tax": "margin * 20%"},
        variables={"revenue": F("1250.5"), "cost": F(830)},
    )
    assert headline is None
    assert list(values) == ["margin", "margin_pct", "tax"]
    assert values["margin"] == Num(F("420.5")) and values["tax"] == Num(F("84.1"))
    assert values["margin_pct"] == Num(F("420.5") / F("1250.5") * 100, True)


def test_values_pass_unrounded() -> None:
    values, headline = sheet({"a": "sqrt(2)", "b": "a * a"}, "b - 2")
    direct = evaluate(parse_expression("sqrt(2) * sqrt(2) - 2", "en", L), "", {}, L)
    assert headline == direct  # the same as one expression: nothing was rounded between
    assert values["a"].exact is False
    third, _ = sheet({"t": "1 / 3", "one": "t * 3"})
    assert third["one"] == Num(F(1), True)


def test_one_trace_with_a_note_per_definition() -> None:
    trace = Trace()
    sheet({"b": "a + 1", "a": "2 * 3", "c": "7"}, "b * 2", trace=trace)
    assert [(s.op, s.note) for s in trace.steps] == [
        ("multiply", "= a"), ("add", "= b"), ("value", "= c"), ("multiply", None)]  # fmt: skip


def test_an_error_names_its_definition() -> None:
    with pytest.raises(MathError) as info:
        sheet({"a": "5", "bad": "1 / (a - a)"})
    assert info.value.message.startswith("`bad`: division by zero")
    assert info.value.hint is not None and "a - a" in info.value.hint


def test_a_definition_used_as_a_function_is_invalid_input_naming_the_user() -> None:
    assert names_in(parse_expression("a(3)", "en", L, declared={"a"})) == []
    assert calls_in(parse_expression("a(3) + b(a(1))", "en", L, declared={"a"})) == ["a", "b"]
    with pytest.raises(InvalidInput) as info:
        sheet({"a": "2", "b": "a(3)"})
    assert info.value.message.startswith("`b`: `a` is a variable, not a function")
    assert info.value.hint is not None


def test_a_definition_that_only_depends_on_vars() -> None:
    values, _ = sheet({"d": "x * 2"}, variables={"x": F(4)})
    assert values == {"d": Num(F(8))}


def test_a_definition_shadowing_nothing_and_a_variable_name_in_the_final() -> None:
    values, headline = sheet({"d": "2 + 2"}, "d * 10")
    assert values == {"d": Num(F(4))} and headline == Num(F(40))


def test_two_hundred_chained_definitions() -> None:
    defs = {f"d{i}": (f"d{i - 1} + 1" if i else "1") for i in range(200)}
    start = time.monotonic()
    values, _ = sheet(dict(reversed(defs.items())))
    assert time.monotonic() - start < budget(1.0)
    assert values["d199"] == Num(F(200)) and len(values) == 200


def test_a_trace_longer_than_the_cap_is_truncated_not_broken() -> None:
    defs = {f"d{i}": (f"d{i - 1} + 1" if i else "1 + 1") for i in range(250)}
    trace = Trace()
    values, headline = sheet(defs, "d249 * 2", trace=trace)
    assert trace.truncated and len(trace.steps) == Trace.MAX_STEPS
    assert values["d249"] == Num(F(251)) and headline == Num(F(502))
    for i, step in enumerate(trace.steps):
        assert step.note == f"= d{i}"


def test_notes_from_the_evaluator_arrive() -> None:
    notes: list[str] = []
    values, _ = sheet({"r": "(-8)^(1/3)", "s": "r * 2"}, notes=notes)
    assert values["r"] == Num(F(-2)) and values["s"] == Num(F(-4))
    assert notes == ["odd roots of negative numbers are taken as real"]


def test_a_sheet_stops_between_definitions_and_names_the_one_it_stopped_in() -> None:
    from behemath.kernel.errors import LimitExceeded

    asked = 0

    def expired() -> bool:
        nonlocal asked
        asked += 1
        return asked > 2

    texts = {"a": "1", "b": "2", "c": "3", "d": "4"}
    definitions = [(n, parse_expression(t, "en", Limits()), t) for n, t in texts.items()]
    with pytest.raises(LimitExceeded) as caught:
        evaluate_sheet(definitions, None, {}, Limits(), expired=expired)
    assert caught.value.message == "`c`: the calculation did not finish in time"
