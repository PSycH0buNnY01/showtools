"""search.py — zoeken, filteren en vergelijken van fixtures."""
from __future__ import annotations

import unicodedata

from .library import Fixture


def _plat(tekst: str) -> str:
    """Kleine letters zonder accenten, alleen letters en cijfers: 'Clay Paky', 'clay-paky' en
    'CLAY PAKY' worden 'claypaky', 'DMG Lumière' wordt 'dmglumiere'."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", tekst.lower()) if ch.isalnum())


def _merken(fx: Fixture) -> list[str]:
    """De fabrikant als mapnaam en als OFL-naam, plat ('Clay Paky' vond niets, 'clay-paky' wel)."""
    return [_plat(m) for m in (fx.manufacturer, fx.merknaam) if m]


def search(
    library: list[Fixture],
    query: str = "",
    category: str | None = None,
    manufacturer: str | None = None,
    max_weight: float | None = None,
    max_power: float | None = None,
    max_channels: int | None = None,
    min_beam: float | None = None,
    max_beam: float | None = None,
) -> list[Fixture]:
    """Filter de bibliotheek; elk filter dat niet None is moet kloppen.

    max_beam: de kleinste beamhoek is ≤ max_beam (kan zo smal);
    min_beam: de grootste beamhoek is ≥ min_beam (kan zo breed).
    Zonder lensdata valt een fixture af zodra er op beam gefilterd wordt.
    """
    q = query.lower()
    q_plat = _plat(query)
    merk_plat = _plat(manufacturer or "")
    out = []
    for fx in library:
        # Ook fabrikant en naam samen ('Clay Paky Sharpy'), met de OFL-naam van de fabrikant.
        if q and q not in fx.name.lower() and q not in fx.manufacturer.lower() and not any(
            q in c.lower() for c in fx.categories
        ) and not (q_plat and any(q_plat in m + _plat(fx.name) for m in _merken(fx))):
            continue
        if category and not any(category.lower() in c.lower() for c in fx.categories):
            continue
        if manufacturer and not any(merk_plat in m for m in _merken(fx)):
            continue
        if max_weight is not None and (fx.weight_kg is None or fx.weight_kg > max_weight):
            continue
        if max_power is not None and (fx.power_w is None or fx.power_w > max_power):
            continue
        if max_channels is not None:
            smallest = min((m.footprint for m in fx.modes), default=None)
            if smallest is None or smallest > max_channels:
                continue
        if min_beam is not None or max_beam is not None:
            beam = fx.beam_degrees
            if beam is None:
                continue
            if max_beam is not None and beam[0] > max_beam:
                continue
            if min_beam is not None and beam[1] < min_beam:
                continue
        out.append(fx)
    return sorted(out, key=lambda f: (f.manufacturer.lower(), f.name.lower()))


def fixture_row(fx: Fixture) -> dict:
    """Compacte weergave voor tabellen/JSON-API."""
    beam = fx.beam_degrees
    return {
        "key": fx.key,
        "manufacturer": fx.manufacturer,
        "name": fx.name,
        "categories": fx.categories,
        "modes": [
            {"name": m.name, "shortName": m.short_name, "footprint": m.footprint}
            for m in fx.modes
        ],
        "weight_kg": fx.weight_kg,
        "power_w": fx.power_w,
        "beam_degrees": list(beam) if beam else None,
    }


def compare(fixtures: list[Fixture]) -> list[dict]:
    return [fixture_row(fx) for fx in fixtures]
