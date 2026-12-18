"""A flag given twice never drops a value (final review C1), and the manifest and `--help` say
how to write list and structured arguments (I4, minors 1 to 3)."""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from behemath.catalogue import OPERATION, OPERATIONS
from behemath.cli import app


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in [n for n in os.environ if n.startswith("BEHEMATH_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = app.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def manifest(capsys: pytest.CaptureFixture[str]) -> dict[str, dict[str, Any]]:
    code, out, _ = run(capsys, "describe", "--json")
    assert code == 0
    return {verb["name"]: verb for verb in json.loads(out)["verbs"]}


def _all_args() -> list[tuple[str, str, str]]:
    """(verb, flag, type) for every option of every verb, read from `describe --json`."""
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        assert app.main(["describe", "--json"]) == 0
    verbs = json.loads(buffer.getvalue())["verbs"]
    return [(v["name"], a["name"], a["type"]) for v in verbs for a in v["args"]]


ALL_ARGS = _all_args()
SCALARS = [(verb, flag, kind) for verb, flag, kind in ALL_ARGS if kind != "array"]
LISTS = [(verb, flag) for verb, flag, kind in ALL_ARGS if kind == "array"]

DIFF_ROWS = {
    "rows_a": [{"item": "bread", "sales": 120, "qty": 3}, {"item": "cake", "sales": 80, "qty": 1}],
    "rows_b": [{"item": "bread", "sales": 150, "qty": 4}, {"item": "cake", "sales": 70, "qty": 2}],
    "key_field": "item",
}
RECONCILE_ROWS = {
    "rows": [
        {"day": "mon", "cash_a": 100, "cash_b": 100, "card_a": 50, "card_b": 60},
        {"day": "tue", "cash_a": 90, "cash_b": 95, "card_a": 20, "card_b": 20},
    ]
}

# (verb, flag) -> (other arguments as a document, the items, the separator form or None)
LIST_CASES: dict[tuple[str, str], tuple[dict[str, Any], list[str], str | None]] = {
    ("solve", "--equations"): ({"for": "x, y"}, ["a*x + y = 1", "x + a*y = 1"], "; "),
    ("solve", "--for"): ({"equations": "a*x + y = 1; x + a*y = 1"}, ["x", "y"], ", "),
    ("substitute", "--values"): ({"expression": "x + y"}, ["x=1", "y=2"], "; "),
    ("shares", "--values"): ({}, ["1", "3"], None),
    ("shares", "--labels"): ({"values": ["1", "3"]}, ["a", "b"], None),
    ("diff", "--value-fields"): (DIFF_ROWS, ["sales", "qty"], None),
    ("reconcile", "--fields"): (RECONCILE_ROWS, ["cash", "card"], None),
    ("npv", "--cashflows"): ({"rate": "10"}, ["-1000", "500", "700"], None),
    ("irr", "--cashflows"): ({}, ["-1000", "300", "400", "500"], None),
}


def test_every_list_option_has_a_case() -> None:
    assert set(LISTS) == set(LIST_CASES)


@pytest.mark.parametrize(("verb", "flag", "kind"), SCALARS)
def test_a_repeated_scalar_option_is_a_usage_error(
    capsys: pytest.CaptureFixture[str], verb: str, flag: str, kind: str
) -> None:
    twice = [flag, flag] if kind == "boolean" else [flag, "1", flag, "2"]
    code, out, err = run(capsys, verb, *twice, "--json")
    assert code == 2 and out == ""
    envelope = json.loads(err)["error"]
    assert envelope["type"] == "usage"
    text = envelope["title"] + " " + envelope.get("detail", "")
    assert flag in text and "more than once" in text


def _doc_file(tmp_path: Path, name: str, doc: dict[str, Any]) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(doc))
    return str(path)


@pytest.mark.parametrize(("verb", "flag"), sorted(LIST_CASES))
def test_a_repeated_list_option_collects_every_value(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, verb: str, flag: str
) -> None:
    base, items, separator = LIST_CASES[(verb, flag)]
    wire = flag[2:].replace("-", "_")
    rest = _doc_file(tmp_path, "rest.json", base)
    repeated = [part for item in items for part in (flag, item)]
    code, out, err = run(capsys, verb, "--input", rest, *repeated, "--json")
    assert err == ""
    whole = items if verb != "substitute" else dict(item.split("=") for item in items)
    by_json = _doc_file(tmp_path, "whole.json", {**base, wire: whole})
    expected = run(capsys, verb, "--input", by_json, "--json")
    assert (code, out) == expected[:2]
    assert json.loads(out)["ok"] is True
    if separator is not None:
        joined = run(capsys, verb, "--input", rest, flag, separator.join(items), "--json")
        assert (code, out) == joined[:2]


def test_the_review_system_is_solved_whole(capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["--equations", "a*x+y=1", "--equations", "x+a*y=1", "--for", "x", "--for", "y"]
    code, out, _ = run(capsys, "solve", *argv, "--json")
    doc = json.loads(out)
    assert code == 0 and doc["symbols"] == ["x", "y"]
    assert doc["solutions"][0]["x"]["expression"] == "1/(a + 1)"


def _structured(verb: str, flags: set[str]) -> list[str]:
    """Fields of the verb's model that have no option: they come only through --input."""
    model = OPERATION[verb].input_model
    names = model.model_json_schema(by_alias=True)["properties"]
    return [name for name in names if "--" + name.replace("_", "-") not in flags]


@pytest.mark.parametrize("op", OPERATIONS, ids=lambda op: op.name)
def test_the_manifest_says_how_to_write_lists_and_structures(
    capsys: pytest.CaptureFixture[str], op: Any
) -> None:
    verb = manifest(capsys)[op.name]
    summary = verb["summary"]
    assert "\n" not in summary
    flags = {a["name"] for a in verb["args"]}
    for arg in verb["args"]:
        if arg["type"] == "array":
            assert arg["name"] in summary and "repeat" in summary
    structured = _structured(op.name, flags)
    if structured:
        assert "--input" in summary
        for name in structured:
            assert f"`{name}`" in summary
    code, out, _ = run(capsys, op.name, "--help")
    assert code == 0
    for arg in verb["args"]:
        if arg["type"] == "array":
            assert "repeat" in out.split(arg["name"], 1)[1].split("--", 1)[0]
    if structured:
        assert "--input" in out and "{" in out


def test_comma_between_equations_or_pairs_says_to_use_semicolons(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(capsys, "solve", "--equations", "x+y=3, x-y=1", "--json")
    assert code == 11 and "separate" in json.loads(out)["error"]["hint"]
    assert "`;`" in json.loads(out)["error"]["hint"]
    code, out, _ = run(
        capsys, "substitute", "--expression", "x+y", "--values", "x=1, y=2", "--json"
    )
    assert code == 11 and "separate" in json.loads(out)["error"]["hint"]
    assert "`;`" in json.loads(out)["error"]["hint"]


def test_a_semicolon_inside_parentheses_separates_arguments(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(capsys, "solve", "--equations", "max(x; 1) = 2", "--for", "x", "--json")
    doc = json.loads(out)
    assert code == 0 and [row["x"]["expression"] for row in doc["solutions"]] == ["2"]
    code, out, _ = run(
        capsys, "substitute", "--expression", "x+y", "--values", "x=1; y=max(2; 3)", "--json"
    )
    assert code == 0 and json.loads(out)["expression"] == "4"


@pytest.mark.parametrize(
    ("text", "value"), [("1e3", "1000"), ("2.5e-3", "0.0025"), ("1E3", "1000")]
)
def test_e_notation_is_read(capsys: pytest.CaptureFixture[str], text: str, value: str) -> None:
    code, out, _ = run(capsys, "calculate", "--expression", text, "--json")
    doc = json.loads(out)
    assert code == 0 and (doc["value"], doc["exact"]) == (value, True)


def test_typer_reads_the_collecting_types_from_hints_and_signature() -> None:
    """Typer up to 0.29.3 takes a parameter's type from the signature, 0.29.5 from the type hints:
    both must give the collecting (list or count) types, or a scalar option arrives as a string
    and `len(value) > 1` reports any value longer than one character as given twice."""
    import inspect
    from typing import get_type_hints

    commands = [c for c in app._typer.registered_commands if c.name != "describe"]
    assert len(commands) == len(OPERATIONS)
    for command in commands:
        callback = command.callback
        assert callback is not None
        hints = get_type_hints(callback, include_extras=True)
        for name, param in inspect.signature(callback).parameters.items():
            assert hints[name] == param.annotation, f"{command.name} {name}"
