import sys

from behemath import __version__
from behemath.config import Settings
from behemath.run import execute


def test_health() -> None:
    doc, code = execute("health", {}, Settings())
    assert code == 0 and doc["ok"] is True and doc["healthy"] is True
    assert doc["version"] == __version__
    assert doc["libraries"]["python"] == ".".join(map(str, sys.version_info[:3]))
    assert {"beheaxi", "pydantic", "sympy"} <= set(doc["libraries"])
    assert doc["selftest"] == [
        {"area": "A", "case": "620 × 24 × 30", "ok": True},
        {"area": "B", "case": "430 thousand (620 × 24 × 30)", "ok": True},
        {"area": "C", "case": "sum of 1.5 and 2.25 over rows", "ok": True},
        {"area": "D1", "case": "x^2 - 5x + 6 = 0", "ok": True},
        {"area": "D2", "case": "irr of -100, 110", "ok": True},
        {"area": "D3", "case": "1 bbl in l", "ok": True},
        {"area": "A", "case": "5! + log(8; 2) + sin(0)", "ok": True},
    ]


def test_selftest_covers_the_w1_grammar() -> None:
    from behemath.operations.health import SELFTEST

    assert ("A", "5! + log(8; 2) + sin(0)") in [(area, case) for area, case, _ in SELFTEST]


def test_health_does_not_import_sympy() -> None:
    import subprocess

    code = (
        "import sys\n"
        "from behemath.config import Settings\n"
        "from behemath.run import execute\n"
        "execute('health', {}, Settings()); execute('calculate', {'expression': '1+1'}, Settings())\n"
        "assert 'sympy' not in sys.modules and 'fastmcp' not in sys.modules\n"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
