import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from behemath.catalogue import OPERATION, OPERATIONS
from behemath.cli import app, cli_options


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in [n for n in os.environ if n.startswith("BEHEMATH_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("BEHEMATH_CONFIG", str(tmp_path / "none.toml"))


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = app.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_calculate_json(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(capsys, "calculate", "--expression", "620 × 24 × 30", "--json")
    assert code == 0 and err == ""
    assert json.loads(out) == {"ok": True, "value": "446400", "exact": True, "formatted": "446,400"}


def test_global_flag_position_and_steps(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "--json", "calculate", "--expression", "0.1 + 0.2", "--steps")
    doc = json.loads(out)
    assert code == 0 and doc["value"] == "0.3" and doc["steps"][0]["op"] == "add"


def test_an_expression_starting_with_minus(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "calculate", "--expression", "-3 + 5", "--json")
    assert code == 0 and json.loads(out)["value"] == "2"


def test_negative_option_values(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "percent-apply", "--base", "-200", "--percent", "-10", "--json")
    assert code == 0 and json.loads(out)["value"] == "-180"


def test_integer_and_enum_options(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys,
        "calculate",
        "--expression",
        "2 / 3",
        "--places",
        "2",
        "--rounding",
        "half_even",
        "--locale",
        "ru",
        "--json",
    )
    assert code == 0 and json.loads(out) == {
        "ok": True,
        "value": "0.67",
        "exact": False,
        "formatted": "0,67",
    }


def test_locale_from_env(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BEHEMATH_LOCALE", "ru")
    _, out, _ = run(capsys, "calculate", "--expression", "1 385,1 * 2", "--json")
    assert json.loads(out)["formatted"] == "2 770,2"


@pytest.mark.parametrize(
    ("argv", "exit_code", "code"),
    [
        (["calculate", "--expression", "1 / 0"], 12, "math_error"),
        (["calculate", "--expression", "1 +"], 11, "invalid_input"),
        (["calculate", "--expression", "2 ^ 100000"], 13, "limit_exceeded"),
    ],
)
def test_domain_failures_go_to_stdout(
    capsys: pytest.CaptureFixture[str], argv: list[str], exit_code: int, code: str
) -> None:
    got, out, err = run(capsys, *argv, "--json")
    assert got == exit_code and err == ""
    doc = json.loads(out)
    assert doc["ok"] is False and doc["error"]["code"] == code


@pytest.mark.parametrize(
    "argv",
    [
        ["calculate"],  # the required argument is missing
        ["calculate", "--expression", "1", "--places", "-1"],
        ["calculate", "--expression", "1", "--places", "two"],
        ["calculate", "--expression", "1", "--rounding", "up"],
        ["calculate", "--expression", "1", "--bogus", "1"],
        ["calculate", "1 + 1"],  # no positional arguments
        ["nope"],
    ],
)
def test_usage_errors(capsys: pytest.CaptureFixture[str], argv: list[str]) -> None:
    code, out, err = run(capsys, *argv, "--json")
    assert code == 2 and out == ""
    envelope = json.loads(err)["error"]
    assert envelope["type"] == "usage" and envelope["code"] == 2


def test_missing_argument_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    _, _, err = run(capsys, "percent-of", "--part", "1", "--json")
    assert "whole" in json.loads(err)["error"]["detail"]


def test_input_file_and_option_override(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    doc = tmp_path / "in.json"
    doc.write_text(
        json.dumps(
            {"expression": "a + b", "vars": {"a": 0.1, "b": 0.2}, "locale": "ru", "places": 1}
        )
    )
    code, out, _ = run(capsys, "calculate", "--input", str(doc), "--json")
    assert code == 0 and json.loads(out)["value"] == "0.3" and json.loads(out)["exact"] is True
    code, out, _ = run(
        capsys, "calculate", "--input", str(doc), "--expression", "a * 10 + b", "--json"
    )
    assert json.loads(out)["value"] == "1.2"


def test_input_keeps_json_numbers_exact(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    doc = tmp_path / "in.json"
    doc.write_text('{"values": [0.1, 0.2, 12345678901234567890.123], "balance": true}')
    code, out, _ = run(capsys, "shares", "--input", str(doc), "--json")
    assert code == 0 and json.loads(out)["total"]["value"] == "12345678901234567890.423"


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '"text"'])
def test_bad_input_documents(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, content: str
) -> None:
    doc = tmp_path / "in.json"
    doc.write_text(content)
    code, out, err = run(capsys, "calculate", "--input", str(doc), "--json")
    assert code == 2 and out == "" and json.loads(err)["error"]["type"] == "usage"


def test_missing_input_file(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code, _, err = run(capsys, "calculate", "--input", str(tmp_path / "absent.json"), "--json")
    assert code == 2 and "absent.json" in json.loads(err)["error"]["detail"]


def test_input_over_the_size_limit(
    capsys: pytest.CaptureFixture[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BEHEMATH_MAX_INPUT_BYTES", "20")
    doc = tmp_path / "in.json"
    doc.write_text(json.dumps({"expression": "1 + 1 + 1 + 1 + 1"}))
    code, out, _ = run(capsys, "calculate", "--input", str(doc), "--json")
    assert code == 13 and json.loads(out)["error"]["code"] == "limit_exceeded"


def test_bad_configuration_is_a_usage_error(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BEHEMATH_LOCALE", "de")
    code, _, err = run(capsys, "calculate", "--expression", "1", "--json")
    assert code == 2 and "locale" in json.loads(err)["error"]["detail"]
    code, out, _ = run(capsys, "describe", "--json")
    assert code == 0 and json.loads(out)["tool"] == "behemath"
    code, out, _ = run(capsys, "--json")
    assert code == 0 and json.loads(out)["state"]["locale"] == "invalid configuration"


def test_human_output(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys, "calculate", "--expression", "620 × 24 × 30", "--steps", "--locale", "ru"
    )
    assert code == 0
    assert out.splitlines() == [
        "446 400",
        "1. multiply 620, 24 = 14880",
        "2. multiply 14880, 30 = 446400",
    ]
    code, out, err = run(capsys, "calculate", "--expression", "1 / 0")
    assert code == 12 and out == ""
    assert "error: division by zero" in err and "hint: the divisor `0` is 0" in err
    code, out, _ = run(capsys, "shares", "--input", "/dev/null")
    assert code == 2


def test_describe_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "describe", "--json")
    manifest = json.loads(out)
    assert code == 0 and manifest["tool"] == "behemath"
    verbs = {v["name"]: v for v in manifest["verbs"]}
    assert list(verbs) == [op.name for op in OPERATIONS]
    assert [name for name, v in verbs.items() if v["pinned"]] == [
        "calculate",
        "check",
        "aggregate",
        "convert",
        "health",
    ]
    assert not any(v["mutating"] for v in verbs.values())
    assert not any(
        a["required"] for v in verbs.values() for a in v["args"]
    )  # every argument is an option
    args = {a["name"]: a["type"] for a in verbs["calculate"]["args"]}
    assert args == {
        "--expression": "string",
        "--steps": "boolean",
        "--locale": "string",
        "--places": "integer",
        "--rounding": "string",
        "--numbers": "string",
        "--input": "string",
    }
    shares = {a["name"]: a["type"] for a in verbs["shares"]["args"]}
    assert shares["--values"] == "array" and shares["--balance"] == "boolean"
    assert "--rows" not in {a["name"] for a in verbs["aggregate"]["args"]}


def test_cli_options() -> None:
    options = {o.wire: o for o in cli_options(OPERATION["round"].input_model)}
    assert options["value"].kind is str and options["significant"].kind is int
    assert options["steps"].kind is bool and not any(o.many for o in options.values())
    assert "vars" not in {o.wire for o in cli_options(OPERATION["calculate"].input_model)}
    solve = {o.wire: o for o in cli_options(OPERATION["solve"].input_model)}
    assert solve["equations"].many and solve["equations"].separator == "; "
    assert solve["for"].many and solve["for"].separator == ", "


def test_dashboard(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "--json")
    doc = json.loads(out)
    assert code == 0 and doc["state"]["operations"] == len(OPERATIONS) and doc["suggest"]


def binary(*argv: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("BEHEMATH_")}
    return subprocess.run(
        [sys.executable, "-m", "behemath", *argv],
        capture_output=True,
        text=True,
        check=False,
        env=env,
        input=stdin,
        stdin=None if stdin is not None else subprocess.DEVNULL,
    )


def test_real_process_exit_codes_and_stdin() -> None:
    done = binary(
        "calculate", "--input", "-", "--json", stdin='{"expression": "a * 2", "vars": {"a": 21}}'
    )
    assert done.returncode == 0 and json.loads(done.stdout)["value"] == "42"
    assert binary("calculate", "--expression", "1 / 0", "--json").returncode == 12
    assert binary("calculate", "--json").returncode == 2


def test_cold_calculate_does_not_import_sympy() -> None:
    code = (
        "import sys\n"
        "from behemath.cli import app\n"
        "assert app.main(['calculate', '--expression', '1+1', '--json']) == 0\n"
        "assert 'sympy' not in sys.modules and 'fastmcp' not in sys.modules\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def test_conformance() -> None:
    from beheaxi.conformance.runner import run_conformance

    report = run_conformance([sys.executable, "-m", "behemath"])
    assert report.ok, [(c.name, c.detail) for c in report.failures]


def test_deeply_nested_input_is_a_usage_error(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    deep = tmp_path / "deep.json"
    deep.write_text("[" * 100000)
    code, out, err = run(capsys, "calculate", "--input", str(deep), "--json")
    assert code == 2 and out == ""
    assert "nested too deeply" in json.loads(err)["error"]["detail"]
    nested = tmp_path / "nested.json"
    nested.write_text('{"expression": "a", "vars": {"a": ' + "[" * 50000 + "]" * 50000 + "}}")
    code, out, err = run(capsys, "calculate", "--input", str(nested), "--json")
    assert code == 2 and out == ""
    assert json.loads(err)["error"]["type"] == "usage"


def test_directory_and_binary_input(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code, out, err = run(capsys, "calculate", "--input", str(tmp_path), "--json")
    assert code == 2 and out == "" and json.loads(err)["error"]["type"] == "usage"
    blob = tmp_path / "blob.bin"
    blob.write_bytes(b"\xff\xfe\x00\x80")
    code, out, err = run(capsys, "calculate", "--input", str(blob), "--json")
    assert code == 2 and out == "" and json.loads(err)["error"]["type"] == "usage"


def _lines(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str]]:
    code, out, _ = run(capsys, *argv)
    return code, out.splitlines()


def test_human_units(capsys: pytest.CaptureFixture[str]) -> None:
    assert _lines(capsys, "convert", "--value", "1", "--from", "mi", "--to", "km") == (
        0,
        ["1 mi = 1.609344 km"],
    )
    assert _lines(capsys, "convert", "--value", "1", "--from", "psi", "--to", "Pa") == (
        0,
        ["1 psi ≈ 6,894.757293 Pa"],
    )
    assert _lines(capsys, "calculate-units", "--expression", "120 t + 500 kg") == (
        0,
        ["120.5 t"],
    )


def test_human_finance(capsys: pytest.CaptureFixture[str]) -> None:
    code, lines = _lines(
        capsys, "loan-schedule", "--principal", "1000", "--rate", "12", "--periods", "3"
    )
    assert code == 0
    assert lines[0] == "payment ≈ 340.02; rate per period 1 %"
    assert lines[1].split() == ["period", "payment", "interest", "principal", "balance"]
    assert lines[2].split() == ["1", "340.02", "10", "330.02", "669.98"]
    assert lines[4].split() == ["3", "340.03", "3.37", "336.66", "0"]
    assert lines[-1] == "total: payment 1020.07, interest 20.07, principal 1000"
    code, lines = _lines(
        capsys, "loan-schedule", "--principal", "1000", "--rate", "12", "--periods", "12"
    )
    assert len(lines) == 1 + 1 + 3 + 1 + 1 + 1 and lines[5] == "..."
    assert lines[6].split()[0] == "12"


def test_human_scalar_finance(capsys: pytest.CaptureFixture[str]) -> None:
    assert _lines(capsys, "cagr", "--start", "100", "--end", "121", "--periods", "2") == (
        0,
        ["10 %"],
    )
    assert _lines(capsys, "cagr", "--start", "100", "--end", "200", "--periods", "3") == (
        0,
        ["≈ 25.992105 %"],
    )
    assert _lines(
        capsys, "simple-interest", "--principal", "1000", "--rate", "12", "--periods", "1.5"
    ) == (0, ["interest 180; total 1,180"])
    assert _lines(capsys, "calculate-units", "--expression", "1 km / 1 h", "--to", "m/s") == (
        0,
        ["≈ 0.277778 m/s"],
    )


def test_human_irr(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    doc = tmp_path / "flows.json"
    doc.write_text('{"cashflows": [-100, 110]}')
    assert _lines(capsys, "irr", "--input", str(doc)) == (0, ["10 %"])
    doc.write_text('{"cashflows": [-1000, 300, 400, 500]}')
    assert _lines(capsys, "irr", "--input", str(doc)) == (0, ["≈ 8.896339 %"])


def test_human_steps_never_join_two_equations_with_equals(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _ = run(capsys, "solve", "--equations", "x^2 + 1 = 0", "--steps")
    assert code == 0
    assert out.splitlines()[1:] == [
        "1. parse x^2 + 1 = 0 -> x^2 + 1 = 0",
        "2. solve x^2 + 1 = 0 -> no solution (for x)",
    ]
    code, out, _ = run(capsys, "calculate", "--expression", "2 * 3", "--steps")
    assert out.splitlines() == ["6", "1. multiply 2, 3 = 6"]
