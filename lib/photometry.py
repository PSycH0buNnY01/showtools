"""photometry.py — throw- en lux-rekenwerk op OFL-fotometrie.

OFL geeft per fixture (als het bekend is) een zoombereik `lens.degreesMinMax` en een
lichtstroom `bulb.lumens`. In de volledige OFL-set (1 okt 2026): 412 van de 647 fixtures
met een beamhoek, 145 met lumen, 117 met allebei.

Rekenregels:
  diameter op afstand d bij beamhoek θ   D = 2·d·tan(θ/2)
  ruimtehoek van de bundel               Ω = 2π·(1 − cos(θ/2))   [sr]
  lichtsterkte bij gelijkmatige bundel   I = Φ / Ω                [cd]
  verlichtingssterkte in het midden      E = I / d²               [lux]

Het lux-getal is een schatting: het neemt aan dat alle lumen gelijkmatig over de bundel
verdeeld zijn. Echte bundels hebben een piek in het midden en strooilicht buiten de
beamhoek, en `bulb.lumens` kan de bron zijn in plaats van de uitgang van de fixture. Gebruik
het om fixtures te vergelijken, niet als vervanging van de fotometrie van de fabrikant.
"""
from __future__ import annotations

import math

from .library import Fixture


def _controleer(afstand: float, hoek: float) -> None:
    if not (afstand > 0 and math.isfinite(afstand)):
        raise ValueError(f"distance must be a finite number greater than 0 m, not {afstand}")
    if not 0 < hoek < 180:
        raise ValueError(f"beam angle must be between 0 and 180 degrees, not {hoek}")


def _positief(waarde: float, wat: str) -> None:
    if not (waarde > 0 and math.isfinite(waarde)):
        raise ValueError(f"{wat} must be a finite number greater than 0, not {waarde}")


def _uitkomst(wat: str, bereken) -> float:
    """De uitkomst van `bereken()` als eindig getal, of een ValueError.

    Bij afstanden of hoeken die geen zaal kent loopt een float over (inf, of OverflowError bij
    `**`) of onder (0, en dan een deling door 0). Dat wordt één leesbare fout in plaats van inf
    in de CLI, Infinity in de web-API (geen geldige JSON) of een interne fout in de MCP-server.
    """
    try:
        waarde = bereken()
    except (OverflowError, ZeroDivisionError):
        waarde = math.inf
    if not math.isfinite(waarde):
        raise ValueError(f"{wat} is outside the range that can be computed; check distance, angle and diameter")
    return waarde


def diameter(afstand: float, hoek: float) -> float:
    """Bundeldiameter in meter op `afstand` meter bij een beamhoek van `hoek` graden."""
    _controleer(afstand, hoek)
    return _uitkomst("diameter", lambda: 2 * afstand * math.tan(math.radians(hoek) / 2))


def hoek_voor_diameter(afstand: float, diameter_m: float) -> float:
    """De beamhoek in graden die op `afstand` meter een bundel van `diameter_m` geeft."""
    _positief(afstand, "distance")
    _positief(diameter_m, "diameter")
    return _uitkomst("angle", lambda: math.degrees(2 * math.atan(diameter_m / (2 * afstand))))


def afstand_voor_diameter(diameter_m: float, hoek: float) -> float:
    """De afstand in meter waarop een bundel van `hoek` graden `diameter_m` breed is."""
    _controleer(1, hoek)
    _positief(diameter_m, "diameter")
    return _uitkomst("distance", lambda: diameter_m / (2 * math.tan(math.radians(hoek) / 2)))


def lux(lumen: float, hoek: float, afstand: float) -> float:
    """Geschatte verlichtingssterkte in het midden van de bundel (zie de moduledoc)."""
    _controleer(afstand, hoek)
    _positief(lumen, "luminous flux (lumens)")
    ruimtehoek = 2 * math.pi * (1 - math.cos(math.radians(hoek) / 2))
    return _uitkomst("lux", lambda: lumen / ruimtehoek / afstand ** 2)


def throw_tabel(fx: Fixture, afstand: float, hoeken: list[float] | None = None,
                lumen: float | None = None, gewenste_diameter: float | None = None) -> dict:
    """Diameter, oppervlak en lux per hoek op `afstand`, voor één fixture.

    Zonder `hoeken`: de smalste en breedste stand uit `lens.degreesMinMax` (één rij bij een
    vaste bundel). Een grens waarmee de rekenregel niet kan (0°, of 180° en meer: zo staan er 10
    in de OFL-set) wordt overgeslagen en staat in `skipped`. `lumen` overschrijft of vult
    `bulb.lumens` aan. Met `gewenste_diameter`: welke hoek daarvoor nodig is en of die binnen het
    zoombereik past.
    """
    beam = fx.beam_degrees
    if beam is None:
        raise ValueError(f"{fx.key} has no beam angle in the data (lens.degreesMinMax)")
    if lumen is not None:
        _positief(lumen, "luminous flux (lumens)")
    overgeslagen: list[float] = []
    if hoeken is None:
        grenzen = sorted({beam[0], beam[1]})
        hoeken = [h for h in grenzen if 0 < h < 180]
        overgeslagen = [h for h in grenzen if not 0 < h < 180]
        if not hoeken:
            raise ValueError(f"{fx.key}: the formula cannot use the beam angle in the data ({beam[0]:g}–{beam[1]:g}°)"
                             " (it needs more than 0 and less than 180°); give an angle with --angle")
    lm = lumen if lumen is not None else (fx.physical.get("bulb") or {}).get("lumens")
    rijen = []
    for h in hoeken:
        d = diameter(afstand, h)
        rijen.append({
            "angle": float(h),
            "diameter_m": d,
            "area_m2": _uitkomst("area", lambda: math.pi * (d / 2) ** 2),
            "lux": lux(float(lm), h, afstand) if lm else None,
        })
    uit = {
        "fixture": fx.key,
        "name": fx.name,
        "distance_m": float(afstand),
        "zoom": [float(beam[0]), float(beam[1])],
        "lumen": float(lm) if lm else None,
        "lumen_source": "given" if lumen is not None else ("OFL" if lm else None),
        "lux_reason": None if lm else "no lumens in the data",
        "rows": rijen,
        "skipped": overgeslagen,
    }
    if gewenste_diameter is not None:
        nodig = hoek_voor_diameter(afstand, gewenste_diameter)
        uit["for_diameter"] = {
            "diameter_m": float(gewenste_diameter),
            "angle": nodig,
            "fits": beam[0] <= nodig <= beam[1],
        }
    return uit
