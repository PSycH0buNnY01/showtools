"""plannen.py — patchplannen als <naam>.json in één map, voor de web-UI.

De web-UI schrijft plannen vanuit de browser, dus een naam mag nooit uit de map
ontsnappen: alleen letters, cijfers, spatie, '_', '.' en '-', beginnend met een letter of
cijfer, hooguit 60 tekens. Schrijven gaat atomair (tijdelijk bestand, dan vervangen), zodat
een afgebroken schrijfactie nooit een half plan achterlaat.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from . import export as exportlib
from . import patch as patchlib

_NAAM = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.\-]{0,59}")


def standaard_planmap(basis: Path | None = None) -> Path:
    """De plannenmap als er geen --plans is: `plans` in `basis` (standaard de werkmap).

    Bestaat `plans` niet en `plannen` (de oude standaardnaam) wel, dan `plannen`, zodat een
    bestaande opstelling blijft werken. `serve` en `mcp` gebruiken allebei deze functie.
    """
    basis = Path.cwd() if basis is None else Path(basis)
    nieuw, oud = basis / "plans", basis / "plannen"
    if not nieuw.exists() and oud.is_dir():
        return oud
    return nieuw


def weergave(naam: str, plan: dict) -> dict:
    """Een plan zoals de web-UI en de MCP-server het tonen: per universe de entries op adres, met einde en overlaps."""
    universes = []
    for uni in sorted(plan["universes"], key=int):
        entries = sorted(plan["universes"][uni], key=lambda e: e["address"])
        universes.append({
            "universe": int(uni),
            "used": sum(e["footprint"] for e in entries),
            "entries": [dict(e, end=e["address"] + e["footprint"] - 1) for e in entries],
            "overlaps": [list(paar) for paar in patchlib.overlaps(entries)],
        })
    # OFL-fixtures krijgen in de MVR een GDTF dat showtools uit de OFL-data maakt; de UI zegt dat bij de export.
    ofl_gdtf = sum(1 for entries in plan["universes"].values() for e in entries
                   if not e["fixture"].endswith(".gdtf"))
    # Wat de MVR-export zou melden (een vergeten positie, een ontbrekende break), vóór de download.
    try:
        meldingen = exportlib.controleer(plan) if plan["universes"] else []
    except ValueError as e:
        meldingen = [f"MVR export would fail: {e}"]
    return {"name": naam, "universes": universes, "ofl_gdtf": ofl_gdtf, "warnings": meldingen}


class PlanNietGevonden(ValueError):
    """Het plan bestaat niet (de web-API maakt hier een 404 van)."""


class PlanBestaatAl(ValueError):
    """Er is al een plan met die naam (de web-API maakt hier een 409 van)."""


class PlanMap:
    def __init__(self, map: Path):
        self.map = Path(map)

    def pad(self, naam: str) -> Path:
        """Het bestand voor `naam`, of ValueError bij een naam die niet mag."""
        if not isinstance(naam, str) or not _NAAM.fullmatch(naam):
            raise ValueError(
                f"invalid plan name {naam!r}: letters, digits, space, _ . - (max 60 characters)")
        pad = self.map / f"{naam}.json"
        if pad.resolve().parent != self.map.resolve():
            raise ValueError(f"invalid plan name {naam!r}")
        return pad

    def lijst(self) -> list[dict]:
        """Alle leesbare plannen in de map: naam, aantal fixtures en universes."""
        if not self.map.is_dir():
            return []
        uit = []
        for pad in sorted(self.map.glob("*.json"), key=lambda p: p.stem.lower()):
            if not _NAAM.fullmatch(pad.stem):
                continue
            try:
                plan = patchlib.load_plan(pad)
            except (OSError, ValueError):
                continue
            uit.append({
                "name": pad.stem,
                "fixtures": sum(len(v) for v in plan["universes"].values()),
                "universes": len(plan["universes"]),
            })
        return uit

    def nieuw(self, naam: str) -> dict:
        if isinstance(naam, str) and naam.lower().endswith(".json") and naam[:-5]:
            # 'nieuw.json' werd het bestand nieuw.json.json.
            raise ValueError(f"a plan name has no extension: use '{naam[:-5]}' (the file becomes {naam[:-5]}.json)")
        pad = self.pad(naam)
        if pad.exists():
            raise PlanBestaatAl(f"plan '{naam}' already exists")
        plan = patchlib.new_plan(naam)
        self.schrijf(naam, plan)
        return plan

    def lees(self, naam: str) -> dict:
        pad = self.pad(naam)
        if not pad.is_file():
            zonder = naam[:-5] if naam.lower().endswith(".json") else ""
            tip = f" (a plan goes by its name without .json: '{zonder}')" if zonder and self.pad(zonder).is_file() else ""
            raise PlanNietGevonden(f"plan '{naam}' does not exist{tip}")
        return patchlib.load_plan(pad)

    def schrijf(self, naam: str, plan: dict) -> None:
        pad = self.pad(naam)
        self.map.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.map, prefix=".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(plan, f, indent=2, ensure_ascii=False)
            os.replace(tmp, pad)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
