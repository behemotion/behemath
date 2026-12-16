"""Syntax tree nodes. `pos` and `end` are offsets into the source text."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Number:
    value: Fraction
    pos: int
    end: int


@dataclass(frozen=True)
class Name:
    name: str
    pos: int
    end: int


@dataclass(frozen=True)
class Unary:
    op: str
    operand: Node
    pos: int
    end: int


@dataclass(frozen=True)
class Binary:
    op: str
    left: Node
    right: Node
    pos: int
    end: int


@dataclass(frozen=True)
class Call:
    name: str
    args: tuple[Node, ...]
    pos: int
    end: int


@dataclass(frozen=True)
class Equation:
    left: Node
    right: Node
    pos: int
    end: int


Node = Number | Name | Unary | Binary | Call
