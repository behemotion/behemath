"""The unit table as data (spec 6 D3, 10). Every factor is exact BY DEFINITION; units whose size
is measured or differs between conventions are either left out or listed in AMBIGUOUS, which
refuses them with the spellings to use instead.

A factor is the unit's size in the coherent SI unit of its dimension (kg, m, s, K, J, W, Pa,
m2, m3). `offset` is for the affine temperature scales: kelvin = (value + offset) * factor.
`prefixes` lists the SI prefixes the unit accepts (none for most).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction as F

Dims = tuple[tuple[str, int], ...]  # sorted (base, exponent) pairs; () is a pure number

MASS: Dims = (("mass", 1),)
LENGTH: Dims = (("length", 1),)
AREA: Dims = (("length", 2),)
VOLUME: Dims = (("length", 3),)
TIME: Dims = (("time", 1),)
TEMPERATURE: Dims = (("temperature", 1),)
ENERGY: Dims = (("length", 2), ("mass", 1), ("time", -2))
POWER: Dims = (("length", 2), ("mass", 1), ("time", -3))
PRESSURE: Dims = (("length", -1), ("mass", 1), ("time", -2))
NUMBER: Dims = ()


@dataclass(frozen=True)
class UnitDef:
    factor: F
    dims: Dims
    offset: F = F(0)
    prefixes: str = ""  # one-letter SI prefixes it accepts
    deca: bool = False  # accepts the two-letter prefix `da`


PREFIXES: Mapping[str, F] = {
    "T": F(10**12),
    "G": F(10**9),
    "M": F(10**6),
    "k": F(10**3),
    "da": F(10),
    "h": F(10**2),
    "d": F(1, 10),
    "c": F(1, 100),
    "m": F(1, 10**3),
    "u": F(1, 10**6),
    "µ": F(1, 10**6),  # U+00B5 micro sign
    "μ": F(1, 10**6),  # U+03BC Greek mu
    "n": F(1, 10**9),
}
_ALL = "TGMkhdcmuµμn"

_LB = F("0.45359237")  # international pound, 1959: exact
_IN = F("0.0254")  # international inch, 1959: exact
_FT = F("0.3048")  # 12 in
_G0 = F("9.80665")  # standard gravity, CGPM 1901: exact
_GAL = 231 * _IN**3  # US gallon = 231 cubic inches = 3.785411784 L

UNITS: Mapping[str, UnitDef] = {
    # mass (kg)
    "g": UnitDef(F(1, 1000), MASS, prefixes=_ALL, deca=True),
    "г": UnitDef(F(1, 1000), MASS),
    "кг": UnitDef(F(1), MASS),
    "мг": UnitDef(F(1, 10**6), MASS),
    "мкг": UnitDef(F(1, 10**9), MASS),
    "t": UnitDef(F(1000), MASS, prefixes="kMG"),  # tonne
    "tonne": UnitDef(F(1000), MASS),
    "т": UnitDef(F(1000), MASS),
    "ц": UnitDef(F(100), MASS),  # centner
    "lb": UnitDef(_LB, MASS),
    "ton_short": UnitDef(2000 * _LB, MASS),  # 907.18474 kg
    "ton_long": UnitDef(2240 * _LB, MASS),  # 1016.0469088 kg
    # length (m)
    "m": UnitDef(F(1), LENGTH, prefixes=_ALL, deca=True),
    "м": UnitDef(F(1), LENGTH),
    "км": UnitDef(F(1000), LENGTH),
    "дм": UnitDef(F(1, 10), LENGTH),
    "см": UnitDef(F(1, 100), LENGTH),
    "мм": UnitDef(F(1, 1000), LENGTH),
    "мкм": UnitDef(F(1, 10**6), LENGTH),
    "in": UnitDef(_IN, LENGTH),
    "ft": UnitDef(_FT, LENGTH),
    "yd": UnitDef(3 * _FT, LENGTH),  # 0.9144 m
    "mi": UnitDef(5280 * _FT, LENGTH),  # 1609.344 m
    "mile": UnitDef(5280 * _FT, LENGTH),
    "nmi": UnitDef(F(1852), LENGTH),  # international nautical mile
    # area (m2)
    "ha": UnitDef(F(10_000), AREA),
    "га": UnitDef(F(10_000), AREA),
    "acre": UnitDef(43_560 * _FT**2, AREA),  # 4046.8564224 m2
    # volume (m3)
    "l": UnitDef(F(1, 1000), VOLUME, prefixes="Mkhdcmuµμ", deca=True),
    "L": UnitDef(F(1, 1000), VOLUME, prefixes="Mkhdcmuµμ", deca=True),
    "л": UnitDef(F(1, 1000), VOLUME),
    "дал": UnitDef(F(1, 100), VOLUME),  # decalitre
    "мкл": UnitDef(F(1, 10**9), VOLUME),
    "мл": UnitDef(F(1, 10**6), VOLUME),
    "gal": UnitDef(_GAL, VOLUME),  # US gallon, as the oil trade uses
    "gal_imp": UnitDef(F("0.00454609"), VOLUME),  # imperial gallon, 4.54609 L
    "bbl": UnitDef(42 * _GAL, VOLUME),  # oil barrel = 42 US gal = 158.987294928 L
    # time (s)
    "s": UnitDef(F(1), TIME, prefixes="kmuµμn"),
    "с": UnitDef(F(1), TIME),
    "сек": UnitDef(F(1), TIME),
    "мкс": UnitDef(F(1, 10**6), TIME),
    "min": UnitDef(F(60), TIME),
    "мин": UnitDef(F(60), TIME),
    "dəq": UnitDef(F(60), TIME),
    "h": UnitDef(F(3600), TIME),
    "ч": UnitDef(F(3600), TIME),
    "сағ": UnitDef(F(3600), TIME),
    "saat": UnitDef(F(3600), TIME),
    "d": UnitDef(F(86_400), TIME),
    "сут": UnitDef(F(86_400), TIME),
    "тәулік": UnitDef(F(86_400), TIME),
    "gün": UnitDef(F(86_400), TIME),
    "week": UnitDef(F(604_800), TIME),
    "нед": UnitDef(F(604_800), TIME),
    # temperature (K); Celsius and Fahrenheit are affine
    "K": UnitDef(F(1), TEMPERATURE),
    "К": UnitDef(F(1), TEMPERATURE),  # Cyrillic
    "°C": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),
    "°С": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),  # with a Cyrillic С
    "℃": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),
    "degC": UnitDef(F(1), TEMPERATURE, offset=F("273.15")),
    "°F": UnitDef(F(5, 9), TEMPERATURE, offset=F("459.67")),
    "℉": UnitDef(F(5, 9), TEMPERATURE, offset=F("459.67")),
    "degF": UnitDef(F(5, 9), TEMPERATURE, offset=F("459.67")),
    # energy (J)
    "J": UnitDef(F(1), ENERGY, prefixes=_ALL),
    "Дж": UnitDef(F(1), ENERGY),
    "кДж": UnitDef(F(10**3), ENERGY),
    "МДж": UnitDef(F(10**6), ENERGY),
    "ГДж": UnitDef(F(10**9), ENERGY),
    "Wh": UnitDef(F(3600), ENERGY, prefixes="kMGT"),
    "cal_th": UnitDef(F("4.184"), ENERGY, prefixes="kMG"),  # thermochemical calorie
    "cal_IT": UnitDef(F("4.1868"), ENERGY, prefixes="kMG"),  # International Table calorie
    # power (W)
    "W": UnitDef(F(1), POWER, prefixes=_ALL),
    "Вт": UnitDef(F(1), POWER),
    "кВт": UnitDef(F(10**3), POWER),
    "МВт": UnitDef(F(10**6), POWER),
    "ГВт": UnitDef(F(10**9), POWER),
    "hp_metric": UnitDef(75 * _G0, POWER),  # 735.49875 W
    "hp_mech": UnitDef(550 * _FT * _LB * _G0, POWER),  # 745.69987158227022 W
    # pressure (Pa)
    "Pa": UnitDef(F(1), PRESSURE, prefixes=_ALL),
    "Па": UnitDef(F(1), PRESSURE),
    "гПа": UnitDef(F(100), PRESSURE),
    "кПа": UnitDef(F(10**3), PRESSURE),
    "МПа": UnitDef(F(10**6), PRESSURE),
    "bar": UnitDef(F(100_000), PRESSURE, prefixes="mk"),
    "бар": UnitDef(F(100_000), PRESSURE),
    "atm": UnitDef(F(101_325), PRESSURE),
    "атм": UnitDef(F(101_325), PRESSURE),
    "psi": UnitDef(_LB * _G0 / _IN**2, PRESSURE),  # lbf/in2, about 6894.757 Pa
    "mmHg": UnitDef(F("133.322387415"), PRESSURE),  # conventional millimetre of mercury
    "torr": UnitDef(F(101_325, 760), PRESSURE),
    "Torr": UnitDef(F(101_325, 760), PRESSURE),
    # count scales (spec 5.2): pure numbers
    "тыс": UnitDef(F(10**3), NUMBER),
    "мың": UnitDef(F(10**3), NUMBER),
    "thousand": UnitDef(F(10**3), NUMBER),
    "k": UnitDef(F(10**3), NUMBER),
    "млн": UnitDef(F(10**6), NUMBER),
    "million": UnitDef(F(10**6), NUMBER),
    "mln": UnitDef(F(10**6), NUMBER),
    "milyon": UnitDef(F(10**6), NUMBER),
    "млрд": UnitDef(F(10**9), NUMBER),
    "billion": UnitDef(F(10**9), NUMBER),
    "bn": UnitDef(F(10**9), NUMBER),
    "mlrd": UnitDef(F(10**9), NUMBER),
    "milyard": UnitDef(F(10**9), NUMBER),
}

# name -> (the spellings to use instead, why); a prefix carries over: Gcal -> Gcal_th, Gcal_IT
AMBIGUOUS: Mapping[str, tuple[tuple[str, ...], str]] = {
    "cal": (("cal_th", "cal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "кал": (("cal_th", "cal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "ккал": (("kcal_th", "kcal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "Мкал": (("Mcal_th", "Mcal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "Гкал": (("Gcal_th", "Gcal_IT"), "a calorie is 4.184 J (thermochemical) or 4.1868 J (IT)"),
    "ton": (("t", "ton_short", "ton_long"), "a ton is 1000 kg, 907.18474 kg or 1016.0469088 kg"),
    "hp": (("hp_metric", "hp_mech"), "a horsepower is 735.49875 W or 745.69987158227022 W"),
    "oz": (("g", "lb"), "an ounce is avoirdupois, troy or fluid; there is no single one"),
    "Btu": (("J", "kWh"), "a Btu has several definitions (IT, thermochemical, 59 °F)"),
    "BTU": (("J", "kWh"), "a Btu has several definitions (IT, thermochemical, 59 °F)"),
    "year": (("d",), "a year is 365, 365.25 or 365.2425 days"),
    "yr": (("d",), "a year is 365, 365.25 or 365.2425 days"),
    "a": (("d",), "a year is 365, 365.25 or 365.2425 days"),
    "month": (("d",), "a month is 28 to 31 days"),
    "mo": (("d",), "a month is 28 to 31 days"),
}

# long and plural English names people write; the error proposes the symbol (lower case keys)
LONG_NAMES: Mapping[str, str] = {
    **{n: "m" for n in ("meter", "meters", "metre", "metres")},
    **{n: "km" for n in ("kilometer", "kilometers", "kilometre", "kilometres")},
    **{n: "cm" for n in ("centimeter", "centimeters", "centimetre", "centimetres")},
    **{n: "mm" for n in ("millimeter", "millimeters", "millimetre", "millimetres")},
    **{n: "kg" for n in ("kilogram", "kilograms", "kilogramme", "kilogrammes")},
    **{n: "g" for n in ("gram", "grams", "gramme", "grammes")},
    **{n: "t" for n in ("tonnes", "metric ton", "metric tons")},
    **{n: "l" for n in ("liter", "liters", "litre", "litres")},
    **{n: "h" for n in ("hour", "hours", "hr", "hrs")},
    **{n: "min" for n in ("minute", "minutes", "mins")},
    **{n: "s" for n in ("second", "seconds", "sec", "secs")},
    **{n: "d" for n in ("day", "days")},
    **{n: "week" for n in ("weeks",)},
    **{n: "bbl" for n in ("barrel", "barrels", "bbls")},
    **{n: "mi" for n in ("miles",)},
    **{n: "in" for n in ("inch", "inches")},
    **{n: "ft" for n in ("foot", "feet")},
    **{n: "yd" for n in ("yard", "yards")},
    **{n: "lb" for n in ("pound", "pounds", "lbs")},
    **{n: "gal" for n in ("gallon", "gallons")},
    **{n: "ha" for n in ("hectare", "hectares")},
    **{n: "acre" for n in ("acres",)},
    **{n: "J" for n in ("joule", "joules")},
    **{n: "W" for n in ("watt", "watts")},
    **{n: "Pa" for n in ("pascal", "pascals")},
    **{n: "K" for n in ("kelvin", "kelvins")},
    **{n: "°C" for n in ("celsius", "centigrade")},
    **{n: "°F" for n in ("fahrenheit",)},
}
