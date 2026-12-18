"""The command line: one beheaxi verb per catalogue entry (spec 8.2)."""

from __future__ import annotations

import inspect
import json
import keyword
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Optional

import typer
from beheaxi import BeheaxiApp, Status, UsageError
from pydantic import BaseModel

from behemath import __version__
from behemath.catalogue import OPERATIONS, Operation
from behemath.config import ConfigError, Settings, load_settings
from behemath.kernel.errors import LimitExceeded
from behemath.operations.common import marked
from behemath.run import SchemaError, error_document, execute

app = BeheaxiApp(
    name="behemath",
    version=__version__,
    summary="Exact math for agents: arithmetic, percentages and rounding that never guess.",
)

_SCALAR_TYPES: dict[str, type] = {"string": str, "number": str, "integer": int, "boolean": bool}


@dataclass(frozen=True)
class CliOption:
    """One command-line option of a verb, derived from a field of its input model.

    `many`: the field takes a list (or name=value pairs), so the flag may be repeated and every
    value is kept. A field that also has a string form names its `separator` in the schema
    (`x-separator`); repeated values are joined with it, which is exactly the separator form.
    Every other option is a scalar: given twice, it is a usage error.
    """

    wire: str
    kind: type
    many: bool = False
    separator: str | None = None
    example: Any = None

    @property
    def flag(self) -> str:
        return "--" + self.wire.replace("_", "-")


def _scalar_kind(prop: dict[str, Any]) -> type | None:
    for member in prop.get("anyOf", [prop]):
        kind = _SCALAR_TYPES.get(member.get("type", ""))
        if kind is not None:
            return kind
    return None


def _list_kind(prop: dict[str, Any]) -> type | None:
    """The item type of the field's array-of-scalars form, if it has one."""
    for member in prop.get("anyOf", [prop]):
        if member.get("type") == "array":
            return _scalar_kind(member.get("items", {}))
    return None


def _has_pairs(prop: dict[str, Any]) -> bool:
    """Whether the field has an object form whose values are scalars (name -> value)."""
    for member in prop.get("anyOf", [prop]):
        values = member.get("additionalProperties")
        if member.get("type") == "object" and isinstance(values, dict):
            return _scalar_kind(values) is not None
    return False


def cli_options(
    model: type[BaseModel], example: Mapping[str, Any] | None = None
) -> list[CliOption]:
    """Every field that can be written on the command line, in field order. A field with no
    scalar, list-of-scalars or separated-string form (rows, vars, factors) comes only through
    `--input`."""
    properties = model.model_json_schema(by_alias=True).get("properties", {})
    options: list[CliOption] = []
    for name, prop in properties.items():
        scalar, items, separator = _scalar_kind(prop), _list_kind(prop), prop.get("x-separator")
        sample = (prop.get("examples") or [None])[0]
        if sample is None and example is not None:
            sample = example.get(name)
        if items is not None:
            joined = separator if scalar is not None else None
            options.append(CliOption(name, items, True, joined, sample))
        elif scalar is str and separator is not None and _has_pairs(prop):
            options.append(CliOption(name, str, True, separator, sample))
        elif scalar is not None:
            options.append(CliOption(name, scalar, example=sample))
    return options


def structured_fields(model: type[BaseModel]) -> list[str]:
    """The fields that have no command-line option: they come only through `--input`."""
    names = {option.wire for option in cli_options(model)}
    properties = model.model_json_schema(by_alias=True).get("properties", {})
    return [name for name in properties if name not in names]


def _py_name(wire: str) -> str:
    name = wire.replace("-", "_")
    return name + "_" if keyword.iskeyword(name) else name


def _read_document(path: str, settings: Settings) -> dict[str, Any] | tuple[dict[str, Any], int]:
    limit = settings.limits.max_input_bytes
    try:
        if path == "-":
            if sys.stdin.isatty():
                raise UsageError(
                    "--input - needs piped input",
                    detail="stdin is a terminal; pipe a JSON document or pass a file",
                )
            data = sys.stdin.buffer.read(limit + 1)
        else:
            with open(path, "rb") as handle:
                data = handle.read(limit + 1)
    except OSError as exc:
        raise UsageError("cannot read the input file", detail=f"{path}: {exc.strerror}") from None
    if len(data) > limit:
        error = LimitExceeded(
            f"the input document is larger than {limit} bytes",
            hint="send a smaller document or raise `max_input_bytes`",
        )
        return error_document(error), error.exit_code
    try:
        doc = json.loads(data.decode("utf-8"), parse_float=Decimal)
    except RecursionError:
        raise UsageError("invalid input document", detail="the JSON is nested too deeply") from None
    except (UnicodeDecodeError, ValueError) as exc:
        raise UsageError("the input is not valid JSON", detail=f"{path}: {exc}") from None
    if not isinstance(doc, dict):
        raise UsageError(
            "the input must be a JSON object", detail=f"{path}: got {type(doc).__name__}"
        )
    return doc


def _complex_text(part: dict[str, Any]) -> str:
    """`a + b*i` or `a - b*i` from the plain real and imaginary parts."""
    re, im = str(part.get("re")), str(part.get("im"))
    if im.startswith("-"):
        return f"{re} - {im[1:]}*i"
    return f"{re} + {im}*i"


def _solution_text(name: str, cell: dict[str, Any]) -> str:
    if cell.get("expression") is not None:
        return f"{name} = {cell['expression']}"
    if "formatted" in cell:
        return f"{name} ≈ {cell['formatted']}"
    return f"{name} ≈ {_complex_text(cell.get('complex', {}))}"


def _when(conditions: list[str] | None) -> str:
    return f"  (when {', '.join(conditions)})" if conditions else ""


def _every(names: list[str]) -> str:
    return "every " + ", ".join(names) if names else "every value of the unknowns"


def solve_lines(doc: dict[str, Any]) -> list[str]:
    """A `solve` document as text: solutions with their conditions, families, the special
    parameter values (`when a = 1: every x`), then the notes."""
    kind = doc["kind"]
    names = doc["symbols"]
    lines: list[str] = []
    notes: list[str] = []
    if kind == "numeric":
        lines.append("numeric, possibly incomplete")
    if kind == "none":
        lines.append("no solution")
    elif kind == "all":
        lines.append(_every(names))
    elif kind == "set":
        lines.append(str(doc["description"]))
    for row in doc["solutions"]:
        text = "; ".join(_solution_text(n, row[n]) for n in names)
        lines.append(text + _when(row[names[0]].get("conditions") if names else None))
        for n in names:
            note = row[n].get("note")
            if note and note not in notes:
                notes.append(note)
    if kind == "family":
        lead = names[0] if names else "x"
        for family in doc["families"]:
            lines.append(f"{lead} = {family}")
        lines.append(f"{doc['parameter']} is an integer" + _when(doc.get("conditions")))
    elif doc.get("conditions"):
        lines.append(f"when {', '.join(doc['conditions'])}")
    for case in doc.get("special_cases") or []:
        inner = [line for line in solve_lines(case["result"]) if not line.startswith("note: ")]
        if len(inner) == 1:
            lines.append(f"when {case['when']}: {inner[0]}")
        else:
            lines.append(f"when {case['when']}:")
            lines += [f"  {line}" for line in inner]
    if doc.get("note"):
        notes.append(doc["note"])
    return [*lines, *(f"note: {note}" for note in notes)]


def _expression_lines(doc: dict[str, Any]) -> list[str]:
    """An expression result as text; a result valid under conditions says so, and a result
    in several cases lists each with its conditions."""
    lines: list[str] = []
    if doc.get("expression") is not None:
        lines.append(doc["expression"] + _when(doc.get("conditions")))
    for case in doc.get("cases") or []:
        lines.append(case["expression"] + _when(case.get("conditions")))
    if "formatted" in doc:
        lines.append(f"{'=' if doc['exact'] else '≈'} {doc['formatted']}")
    if doc.get("outside_grammar"):
        lines.append("outside the input grammar: " + ", ".join(doc["outside_grammar"]))
    if doc.get("note"):
        lines.append(f"note: {doc['note']}")
    return lines


def _show(op: Operation, doc: dict[str, Any], given: dict[str, Any]) -> None:
    if not doc.get("ok"):
        error = doc.get("error", {})
        print(f"error: {error.get('message', 'failed')}", file=sys.stderr)
        if error.get("hint"):
            print(f"hint: {error['hint']}", file=sys.stderr)
        return
    steps = doc.get("steps")
    body = {k: v for k, v in doc.items() if k != "steps"} if steps is not None else doc
    if op.human_args is not None:
        print("\n".join(op.human_args(doc, given)))
    elif op.human is not None:
        print("\n".join(op.human(doc)))
    elif "kind" in doc and "solutions" in doc:
        print("\n".join(solve_lines(doc)))
    elif "expression" in doc and "latex" in doc:
        print("\n".join(_expression_lines(doc)))
    elif "formatted" in doc:
        print(marked(doc))
        if doc.get("note"):
            print(f"note: {doc['note']}")
    else:
        print(json.dumps(body, indent=2, ensure_ascii=False))
    for step in steps or []:
        shown = ", ".join(str(i) for i in step["inputs"])
        # `=` only before a number; a rewritten expression or an equation follows `->`
        joint = "=" if _NUMBER.fullmatch(str(step["result"])) else "->"
        line = f"{step['n']}. {step['op']} {shown} {joint} {step['result']}"
        if "note" in step:
            line += f" ({step['note']})"
        print(line)


def _run(op: Operation, given: dict[str, Any], input_path: str | None) -> None:
    try:
        settings = load_settings()
    except ConfigError as exc:
        raise UsageError("invalid configuration", detail=str(exc)) from None
    raw: dict[str, Any] = {}
    outcome: tuple[dict[str, Any], int] | None = None
    if input_path is not None:
        loaded = _read_document(input_path, settings)
        if isinstance(loaded, tuple):
            outcome = loaded
        else:
            raw = loaded
    if outcome is None:
        raw.update(given)
        try:
            outcome = execute(op.name, raw, settings)
        except SchemaError as exc:
            raise UsageError("invalid arguments", detail=exc.detail) from None
        except RecursionError:
            raise UsageError(
                "invalid input document", detail="the JSON is nested too deeply"
            ) from None
    doc, code = outcome
    if app.ctx.json:
        app.emit(doc)
    else:
        _show(op, doc, raw)
    if code != 0:
        raise SystemExit(code)


_INPUT = CliOption("input", str)
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_INPUT_HELP = (
    "a JSON document with any of the arguments: a file, or - for stdin; options on the "
    "command line override its keys"
)


def _shown(value: Any) -> str:
    text = str(value)
    return f'"{text}"' if not text or any(c in text for c in " ;,=()*") else text


def _option_help(option: CliOption) -> str | None:
    """How to write a list option on the command line, with an example."""
    if not option.many:
        return None
    flag, sample = option.flag, option.example
    if option.separator is not None:
        if isinstance(sample, Mapping):
            sample = option.separator.join(f"{k}={v}" for k, v in sample.items())
        elif isinstance(sample, list):
            sample = option.separator.join(str(item) for item in sample)
        mark = option.separator.strip()
        return (
            f"a list: separate items with `{mark}` or repeat the flag, e.g. {flag} {_shown(sample)}"
        )
    items = sample if isinstance(sample, list) and sample else ["A", "B"]
    shown = " ".join(f"{flag} {_shown(item)}" for item in items[:3])
    return f"a list: repeat the flag once per item, e.g. {shown}"


def cli_summary(op: Operation) -> str:
    """The verb's one-line description for `describe --json` and `--help`: the catalogue
    summary, then how to write its list options and which arguments need `--input`."""
    notes: list[str] = []
    pure_list = False
    for option in cli_options(op.input_model, op.example):
        if option.many:
            notes.append(f"{option.flag} is {_option_help(option)}")
            pure_list = pure_list or option.separator is None
    structured = structured_fields(op.input_model)
    example = json.dumps(op.example, ensure_ascii=False)
    if structured:
        names = ", ".join(f"`{name}`" for name in structured)
        notes.append(f"pass {names} as JSON with --input <file|-> (- reads stdin), e.g. {example}")
    elif pure_list:
        notes.append(f"or pass the arguments as JSON with --input <file|->, e.g. {example}")
    if not notes:
        return op.summary
    return f"{op.summary} CLI: {'; '.join(notes)}."


def _repeated(option: CliOption) -> UsageError:
    return UsageError(
        f"{option.flag} is given more than once",
        detail=f"{option.flag} takes one value; give it once (only list options may repeat)",
    )


def _verb(op: Operation) -> Callable[..., None]:
    options = cli_options(op.input_model, op.example)
    assert "input" not in {o.wire for o in options}, f"{op.name}: a field named `input`"
    every = [*options, _INPUT]
    by_py = {_py_name(o.wire): o for o in every}

    def verb(**given: Any) -> None:
        values: dict[str, Any] = {}
        for py, option in by_py.items():
            value = given.get(py)
            if not value:  # None, an empty list, a flag count of 0
                continue
            if option.kind is bool and not option.many:
                if value > 1:
                    raise _repeated(option)
                values[option.wire] = True
            elif option.many:
                items = list(value)
                values[option.wire] = (
                    option.separator.join(items) if option.separator is not None else items
                )
            elif len(value) > 1:
                raise _repeated(option)
            else:
                values[option.wire] = value[0]
        input_path = values.pop("input", None)
        _run(op, values, input_path)

    # Typer reads the signature: every option collects its occurrences (a flag counts them),
    # so a repeat is seen, never silently dropped. beheaxi's manifest reads the annotations:
    # a scalar option is a scalar there, a list option an array.
    params = []
    manifest: dict[str, Any] = {}
    for py, option in by_py.items():
        help_text = _INPUT_HELP if option is _INPUT else _option_help(option)
        metavar = f"<{option.kind.__name__}>"
        declared = typer.Option(option.flag, help=help_text, metavar=metavar)
        if option.kind is bool and not option.many:
            parsed: Any = Annotated[
                Optional[int],  # noqa: UP045
                typer.Option(option.flag, count=True, help=help_text),
            ]
            shown: Any = Annotated[Optional[bool], declared]  # noqa: UP045
        else:
            parsed = Annotated[Optional[list[option.kind]], declared]  # type: ignore[name-defined]  # noqa: UP045
            shown = (
                parsed if option.many else Annotated[Optional[option.kind], declared]  # noqa: UP045
            )
        params.append(
            inspect.Parameter(py, inspect.Parameter.KEYWORD_ONLY, default=None, annotation=parsed)
        )
        manifest[py] = shown
    verb.__signature__ = inspect.Signature(params)  # type: ignore[attr-defined]
    verb.__annotations__ = manifest
    verb.__name__ = op.name.replace("-", "_")
    verb.__doc__ = cli_summary(op)
    return verb


def _register(op: Operation) -> None:
    """Register the verb: beheaxi builds the manifest from its type hints now, Typer builds the
    command from them later (0.29.5 prefers them to the signature). So once beheaxi has read
    them, the hints become the collecting types of the signature. The dict is changed in place:
    the callback beheaxi registers with Typer (functools.wraps) shares it."""
    verb = _verb(op)
    app.command(name=op.name, pinned=op.pinned)(verb)
    hints = verb.__annotations__
    hints.clear()
    hints.update({n: p.annotation for n, p in inspect.signature(verb).parameters.items()})


for _op in OPERATIONS:
    _register(_op)


@app.status()
def _status() -> Status:
    try:
        locale: str = load_settings().locale
    except ConfigError:
        locale = "invalid configuration"
    return Status(
        state={"version": __version__, "operations": len(OPERATIONS), "locale": locale},
        suggest=[
            'behemath calculate --expression "620 × 24 × 30" --steps',
            "behemath describe --json",
        ],
    )


def main(argv: list[str] | None = None) -> None:
    raise SystemExit(app.main(argv))
