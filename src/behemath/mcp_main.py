"""The ``behemath-mcp`` console script: the MCP server, or, when the ``mcp`` extra is not
installed, a beheaxi ``unavailable`` envelope saying so (exit 6) instead of a traceback."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence

from beheaxi import Unavailable

EXTRA = frozenset({"fastmcp", "mcp", "mcp_types", "anyio"})


def main(argv: Sequence[str] | None = None) -> None:
    try:
        from behemath.mcp_surface import main as serve
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] not in EXTRA:
            raise
        error = Unavailable(
            "behemath-mcp needs the mcp extra",
            detail=f"install behemath[mcp]; {exc.name} is missing",
        )
        print(json.dumps(error.envelope(), ensure_ascii=False), file=sys.stderr)
        raise SystemExit(int(error.code)) from None
    serve(argv)


if __name__ == "__main__":
    main()
