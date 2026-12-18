"""Formula sheets: the order in which definitions are computed (expansion spec 5.2)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from behemath.kernel.errors import InvalidInput


def order(uses: Mapping[str, Sequence[str]]) -> list[str]:
    """Every name, dependencies first; among the ready ones, the order written. Iterative."""
    done: list[str] = []
    placed: set[str] = set()
    remaining = list(uses)
    while remaining:
        ready = [n for n in remaining if all(u in placed for u in uses[n])]
        if not ready:
            raise InvalidInput(
                "definitions refer to each other in a circle", hint=_cycle(uses, remaining)
            )
        done.append(ready[0])
        placed.add(ready[0])
        remaining.remove(ready[0])
    return done


def _cycle(uses: Mapping[str, Sequence[str]], remaining: Sequence[str]) -> str:
    """One cycle among the stuck names, as `a → b → a`, starting at the first written."""
    stuck = set(remaining)
    for start in remaining:
        path = [start]
        while True:
            following = next((u for u in uses[path[-1]] if u in stuck), None)
            if following is None:
                break
            if following in path:
                if following == start:
                    return " → ".join([*path, start])
                break
            path.append(following)
    return " → ".join(remaining)
