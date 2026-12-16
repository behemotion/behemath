"""Owner decision D: the unit verbs accept as a currency only an active ISO 4217 code; `check`
reads any currency token in a text as before."""

from typing import Any

import pytest

from behemath.config import Settings
from behemath.kernel import units
from behemath.kernel.currencies import ISO_4217
from behemath.run import execute

S = Settings()

# ISO 4217 List One, published 2026-09-17 (SIX), read independently of the kernel table.
ACTIVE = [
    "AED",
    "AFN",
    "ALL",
    "AMD",
    "AOA",
    "ARS",
    "AUD",
    "AWG",
    "AZN",
    "BAM",
    "BBD",
    "BDT",
    "BHD",
    "BIF",
    "BMD",
    "BND",
    "BOB",
    "BOV",
    "BRL",
    "BSD",
    "BTN",
    "BWP",
    "BYN",
    "BZD",
    "CAD",
    "CDF",
    "CHE",
    "CHF",
    "CHW",
    "CLF",
    "CLP",
    "CNY",
    "COP",
    "COU",
    "CRC",
    "CUP",
    "CVE",
    "CZK",
    "DJF",
    "DKK",
    "DOP",
    "DZD",
    "EGP",
    "ERN",
    "ETB",
    "EUR",
    "FJD",
    "FKP",
    "GBP",
    "GEL",
    "GHS",
    "GIP",
    "GMD",
    "GNF",
    "GTQ",
    "GYD",
    "HKD",
    "HNL",
    "HTG",
    "HUF",
    "IDR",
    "ILS",
    "INR",
    "IQD",
    "IRR",
    "ISK",
    "JMD",
    "JOD",
    "JPY",
    "KES",
    "KGS",
    "KHR",
    "KMF",
    "KPW",
    "KRW",
    "KWD",
    "KYD",
    "KZT",
    "LAK",
    "LBP",
    "LKR",
    "LRD",
    "LSL",
    "LYD",
    "MAD",
    "MDL",
    "MGA",
    "MKD",
    "MMK",
    "MNT",
    "MOP",
    "MRU",
    "MUR",
    "MVR",
    "MWK",
    "MXN",
    "MXV",
    "MYR",
    "MZN",
    "NAD",
    "NGN",
    "NIO",
    "NOK",
    "NPR",
    "NZD",
    "OMR",
    "PAB",
    "PEN",
    "PGK",
    "PHP",
    "PKR",
    "PLN",
    "PYG",
    "QAR",
    "RON",
    "RSD",
    "RUB",
    "RWF",
    "SAR",
    "SBD",
    "SCR",
    "SDG",
    "SEK",
    "SGD",
    "SHP",
    "SLE",
    "SOS",
    "SRD",
    "SSP",
    "STN",
    "SVC",
    "SYP",
    "SZL",
    "THB",
    "TJS",
    "TMT",
    "TND",
    "TOP",
    "TRY",
    "TTD",
    "TWD",
    "TZS",
    "UAH",
    "UGX",
    "USD",
    "USN",
    "UYI",
    "UYU",
    "UYW",
    "UZS",
    "VED",
    "VES",
    "VND",
    "VUV",
    "WST",
    "XAD",
    "XAF",
    "XAG",
    "XAU",
    "XBA",
    "XBB",
    "XBC",
    "XBD",
    "XCD",
    "XCG",
    "XDR",
    "XOF",
    "XPD",
    "XPF",
    "XPT",
    "XSU",
    "XTS",
    "XUA",
    "XXX",
    "YER",
    "ZAR",
    "ZMW",
    "ZWG",
]

NOT_CODES = [
    "XYZ",
    "ABC",
    "QQQ",
    "AAA",
    "ZZZ",
    "USS",
    "RUR",
    "BYR",
    "HRK",
    "BGN",
    "ANG",
    "CUC",
    "ZWL",
    "SLL",
    "LTL",
    "DEM",
    "FRF",
    "ITL",
    "MRO",
    "STD",
    "VEF",
    "ZMK",
    "TMM",
    "EEK",
    "LVL",
    "SKK",
    "CYP",
    "MTL",
    "GHC",
    "CNH",
]


def run(name: str, **args: Any) -> tuple[dict[str, Any], int]:
    return execute(name, args, S)


def test_the_table_is_the_active_list() -> None:
    assert len(ACTIVE) == 178
    assert frozenset(ACTIVE) == ISO_4217


@pytest.mark.parametrize("code", ACTIVE)
def test_every_iso_code_is_a_currency(code: str) -> None:
    doc, status = run("calculate-units", expression=f"5 {code} + 3 {code}")
    assert status == 0, doc
    assert (doc["value"], doc["unit"]) == ("8", code)
    other = "USD" if code != "USD" else "EUR"
    doc, status = run(
        "convert", value=2, factors={"rate": f"3 {other}/{code}"}, **{"from": code, "to": other}
    )
    assert status == 0, doc
    assert doc["value"] == "6"


def test_no_iso_code_collides_with_a_unit_spelling() -> None:
    # every code resolves as a currency: none is a unit, a prefixed unit or a unit look-alike
    for code in ACTIVE:
        definition = units.lookup(code)
        assert definition.dims == (("¤" + code, 1),), code
        assert units._suggest(code) == [], code


@pytest.mark.parametrize("token", NOT_CODES)
def test_other_three_capital_tokens_are_refused(token: str) -> None:
    assert len(NOT_CODES) == 30
    assert token not in ISO_4217
    doc, status = run("calculate-units", expression=f"5 {token} + 3 {token}")
    assert status == 11 and doc["error"]["code"] == "invalid_input"
    assert doc["error"]["message"] == f"`{token}` is not an ISO 4217 currency code or a known unit"
    assert "ISO 4217" in doc["error"]["hint"]
    doc, status = run(
        "convert", value=1, factors={"rate": f"3 USD/{token}"}, **{"from": token, "to": "USD"}
    )
    assert status == 11 and doc["error"]["code"] == "invalid_input"


def test_unit_look_alikes_keep_their_spelling_hint() -> None:
    doc, status = run("calculate-units", expression="2 KWH + 3 KWH")
    assert status == 11
    assert "`kWh`" in doc["error"]["hint"]


@pytest.mark.parametrize("symbol", ["₸", "$", "€", "₽"])
def test_currency_symbols_behave_as_before(symbol: str) -> None:
    # the unit verbs never read a currency sign; that stays so
    doc, status = run("calculate-units", expression=f"5 {symbol} + 3 {symbol}")
    assert status == 11 and doc["error"]["code"] == "invalid_input"


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("Итого 5 XYZ + 3 XYZ = 8 XYZ", True),
        ("Цена 100 тг + 50 тг = 150 тг", True),
        ("Total 5 USD + 3 USD = 9 USD", False),
        ("Итого 5 RUR + 3 RUR = 8 RUR", True),
        ("Итого $5 + $3 = $8", True),
    ],
)
def test_check_reads_any_currency_token(text: str, right: bool) -> None:
    doc, _ = run("check", text=text, locale="ru" if "Итого" in text or "Цена" in text else "en")
    assert doc["unchecked"] == []
    [item] = doc["calculations"]
    assert (item["right"], item["correct"]) == (right, "150" if "тг" in text else "8")


def test_descriptions_name_iso_4217() -> None:
    from behemath.catalogue import OPERATION

    assert "ISO 4217" in OPERATION["convert"].summary
    assert "ISO 4217" in OPERATION["calculate-units"].summary
