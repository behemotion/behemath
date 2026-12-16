from pathlib import Path

import pytest

from behemath.config import ConfigError, Settings, load_settings


def test_defaults(tmp_path: Path) -> None:
    assert load_settings(env={}, config_path=tmp_path / "none.toml") == Settings()
    assert Settings().locale == "en"


def test_file_then_env(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('locale = "ru"\nmax_exponent = 50\nmax_rows = 7\n')
    settings = load_settings(env={"BEHEMATH_MAX_EXPONENT": "60"}, config_path=path)
    assert settings.locale == "ru"
    assert settings.limits.max_exponent == 60
    assert settings.limits.max_rows == 7


def test_env_names_the_config_file(tmp_path: Path) -> None:
    path = tmp_path / "elsewhere.toml"
    path.write_text('locale = "kk"\n')
    assert load_settings(env={"BEHEMATH_CONFIG": str(path)}).locale == "kk"


def test_xdg_config_home(tmp_path: Path) -> None:
    (tmp_path / "behemath").mkdir()
    (tmp_path / "behemath" / "config.toml").write_text("time_limit_s = 2.5\n")
    assert load_settings(env={"XDG_CONFIG_HOME": str(tmp_path)}).limits.time_limit_s == 2.5


@pytest.mark.parametrize(
    ("env", "word"),
    [
        ({"BEHEMATH_LOCALE": "de"}, "locale"),
        ({"BEHEMATH_MAX_DIGITS": "many"}, "max_digits"),
        ({"BEHEMATH_MAX_ROWS": "0"}, "max_rows"),
        ({"BEHEMATH_TIME_LIMIT_S": "-1"}, "time_limit_s"),
    ],
)
def test_bad_env_names_the_key(env: dict[str, str], word: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=word):
        load_settings(env=env, config_path=tmp_path / "none.toml")


def test_unknown_file_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("max_expresion_chars = 5\n")
    with pytest.raises(ConfigError, match="max_expresion_chars"):
        load_settings(env={}, config_path=path)


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("max_exponent = 1e4\n", "max_exponent"),
        ("max_exponent = 50.9\n", "max_exponent"),
        ("max_exponent = true\n", "max_exponent"),
        ('max_rows = "7"\n', "max_rows"),
        ("max_rows = 0\n", "max_rows"),
        ("max_rows = -3\n", "max_rows"),
        ("time_limit_s = nan\n", "time_limit_s"),
        ("time_limit_s = inf\n", "time_limit_s"),
        ('locale = "de"\n', "locale"),
        ("locale = = \n", "invalid TOML"),
    ],
)
def test_bad_file_values(text: str, word: str, tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=word):
        load_settings(env={}, config_path=path)


@pytest.mark.parametrize(
    ("env", "word"),
    [
        ({"BEHEMATH_TIME_LIMIT_S": "inf"}, "time_limit_s"),
        ({"BEHEMATH_TIME_LIMIT_S": "nan"}, "time_limit_s"),
        ({"BEHEMATH_MAX_ROWS": "1.5"}, "max_rows"),
        ({"BEHEMATH_MAX_ROWS": "1e3"}, "max_rows"),
    ],
)
def test_bad_env_numbers(env: dict[str, str], word: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=word):
        load_settings(env=env, config_path=tmp_path / "none.toml")


def test_env_integer_allows_whitespace(tmp_path: Path) -> None:
    settings = load_settings(env={"BEHEMATH_MAX_ROWS": " 12 "}, config_path=tmp_path / "n.toml")
    assert settings.limits.max_rows == 12


def test_env_overrides_file_locale(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('locale = "ru"\n')
    assert load_settings(env={"BEHEMATH_LOCALE": "kk"}, config_path=path).locale == "kk"


def test_non_utf8_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ConfigError, match=r"config\.toml"):
        load_settings(env={}, config_path=path)


def test_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("max_rows = 3\n")
    path.chmod(0)
    try:
        with pytest.raises(ConfigError, match=r"config\.toml"):
            load_settings(env={}, config_path=path)
    finally:
        path.chmod(0o600)
