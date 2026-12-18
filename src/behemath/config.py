"""Settings: defaults < config file < environment."""

from __future__ import annotations

import math
import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Literal, cast, get_args

from .kernel.limits import MAX_WORKERS, Limits

Locale = Literal["ru", "kk", "az", "en"]
_LOCALES: tuple[str, ...] = get_args(Locale)
_LIMIT_FIELDS = {f.name: f.type for f in fields(Limits)}


class ConfigError(ValueError):
    """A setting is unknown, malformed or out of range."""


@dataclass(frozen=True)
class Settings:
    locale: Locale = "en"
    limits: Limits = field(default_factory=Limits)
    # symbolic worker processes the MCP server keeps (each with the limits above)
    workers: int = 2


def _config_path(env: Mapping[str, str]) -> Path:
    if env.get("BEHEMATH_CONFIG"):
        return Path(env["BEHEMATH_CONFIG"])
    if env.get("XDG_CONFIG_HOME"):
        return Path(env["XDG_CONFIG_HOME"]) / "behemath" / "config.toml"
    return Path.home() / ".config" / "behemath" / "config.toml"


def _parse_limit(key: str, raw: Any, *, from_env: bool) -> int | float:
    is_float = _LIMIT_FIELDS[key] in (float, "float")
    value: int | float
    if from_env:
        try:
            value = float(raw) if is_float else int(raw)
        except ValueError:
            raise ConfigError(f"{key}: expected a number, got {raw!r}") from None
    else:
        ok = isinstance(raw, int | float) and not isinstance(raw, bool)
        if ok and not is_float:
            ok = isinstance(raw, int)
        if not ok:
            kind = "a number" if is_float else "an integer"
            raise ConfigError(f"{key}: expected {kind}, got {raw!r}")
        value = float(raw) if is_float else raw
    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{key}: must be a finite positive number, got {raw!r}")
    return value


def _parse_workers(raw: object, *, from_env: bool) -> int:
    value: object = raw
    if from_env and isinstance(raw, str):
        try:
            value = int(raw)
        except ValueError:
            raise ConfigError(f"workers: expected an integer, got {raw!r}") from None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"workers: expected an integer, got {raw!r}")
    if not 1 <= value <= MAX_WORKERS:
        raise ConfigError(f"workers: must be 1 to {MAX_WORKERS}, got {raw!r}")
    return value


def _parse_locale(raw: object) -> Locale:
    if raw not in _LOCALES:
        raise ConfigError(f"locale: expected one of {', '.join(_LOCALES)}, got {raw!r}")
    return cast(Locale, raw)


def load_settings(
    env: Mapping[str, str] | None = None, config_path: Path | None = None
) -> Settings:
    if env is None:
        env = os.environ
    path = config_path if config_path is not None else _config_path(env)
    values: dict[str, Any] = {}
    env_keys: set[str] = set()
    if path.is_file():
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"{path}: cannot read config file: {exc}") from None
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: invalid TOML: {exc}") from None
        for key, raw in data.items():
            if key not in ("locale", "workers") and key not in _LIMIT_FIELDS:
                raise ConfigError(f"{path}: unknown key {key!r}")
            values[key] = raw
    if "BEHEMATH_LOCALE" in env:
        values["locale"] = env["BEHEMATH_LOCALE"]
    if "BEHEMATH_WORKERS" in env:
        values["workers"] = env["BEHEMATH_WORKERS"]
        env_keys.add("workers")
    for key in _LIMIT_FIELDS:
        name = f"BEHEMATH_{key.upper()}"
        if name in env:
            values[key] = env[name]
            env_keys.add(key)

    settings = Settings()
    if "locale" in values:
        settings = replace(settings, locale=_parse_locale(values["locale"]))
    if "workers" in values:
        workers = _parse_workers(values["workers"], from_env="workers" in env_keys)
        settings = replace(settings, workers=workers)
    limits: dict[str, Any] = {
        key: _parse_limit(key, raw, from_env=key in env_keys)
        for key, raw in values.items()
        if key in _LIMIT_FIELDS
    }
    return replace(settings, limits=replace(settings.limits, **limits))
