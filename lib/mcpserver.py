"""mcpserver.py — showtools als MCP-server (Model Context Protocol), alleen stdlib, via stdio.

Een LLM-client (Claude Code, Claude Desktop, …) start `python3 showtools.py mcp` en krijgt de
tools van showtools: fixtures zoeken en bekijken, bundel en lux op afstand, en patchplannen
maken, bewerken en exporteren. Een vraag in gewone taal ("welke wash onder 10 kg met zoom tot
50°?") loopt zo door dezelfde code als de CLI en de web-UI.

Protocol (modelcontextprotocol.io). Deze server bedient beide tijdperken op één proces
("dual-era", basic/versioning):
  * 2026-07-28 (modern, staatloos): elk verzoek draagt in params._meta de protocolversie en de
    capabilities van de client. `server/discover` geeft de versies, capabilities en
    instructies. Een onbekende versie geeft -32022 (UnsupportedProtocolVersion) met de versies
    die wel kunnen; een ontbrekend verplicht _meta-veld geeft -32602. Elk resultaat heeft
    `resultType: "complete"` en serverInfo in _meta; lijsten hebben ttlMs en cacheScope.
  * 2025-11-25 en 2025-06-18 (legacy): eerst `initialize`, daarna verzoeken zonder versie in
    _meta. `ping` bestaat alleen hier; 2026-07-28 schrapte het.
Bronnen: basic/index, basic/versioning, basic/transports/stdio, server/discover, server/tools
en schema.ts van 2026-07-28; basic/lifecycle, basic/utilities/ping en schema.ts van 2025-11-25.

Grenzen: plannen alleen in de plannenmap (lib/plannen.py), elk argument gecontroleerd tegen het
inputSchema van de tool, een maximale regellengte, en stdout alleen voor protocolberichten
(een print elders gaat naar stderr). Een fout in de invoer van een tool komt terug als
toolresultaat met isError, zodat het model kan bijsturen; een kapot verzoek als JSON-RPC-fout.
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import sys
import tempfile
import traceback
from pathlib import Path
from typing import BinaryIO

from . import export as exportlib
from . import patch as patchlib
from . import photometry
from .export import VERSIE
from .library import lijkt_op, load_library, matches
from .plannen import PlanBestaatAl, PlanMap, weergave
from .search import fixture_row, search

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18")  # nieuwste eerst: initialize valt terug op LEGACY[0]
ONDERSTEUND = (MODERN, *LEGACY)

# _meta-sleutels van 2026-07-28 (basic/index, "Per-request protocol fields").
PV = "io.modelcontextprotocol/protocolVersion"
CAPS = "io.modelcontextprotocol/clientCapabilities"
SERVER_INFO = "io.modelcontextprotocol/serverInfo"

# JSON-RPC 2.0 en MCP (schema.ts).
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
UNSUPPORTED_PROTOCOL_VERSION = -32022

MAX_REGEL = 1024 * 1024   # bytes per bericht; een patchplan-aanroep is een paar honderd
MAX_INHOUD = 100_000      # tekens CSV die ook als tekst terugkomen; groter alleen als bestand
TTL_MS = 300_000          # de toollijst verandert niet zolang het proces draait
STANDAARD_LIMIT = 25

INFO = {"name": "showtools", "title": "showtools", "version": VERSIE}

INSTRUCTIES = (
    "showtools: search and inspect lighting fixtures from the Open Fixture Library (and imported "
    "GDTF files), calculate beam size and lux at a distance, and create, edit and export DMX patch "
    "plans for grandMA3 (MVR), grandMA2 and Hog (patch sheet). Search first with search; when a "
    "name matches several fixtures, use the key (manufacturer/fixture). Every patch edit saves the "
    "plan immediately and refuses an overlap or an address outside 1–512; the plan then stays as it "
    "was. Lux is an estimate for an even beam, not a measurement. Positions are in meters: "
    "[x, y, z], z is the height."
)


class _Fout(Exception):
    """Een JSON-RPC-fout voor het hele verzoek (geen toolresultaat)."""

    def __init__(self, code: int, bericht: str, data=None):
        super().__init__(bericht)
        self.code, self.bericht, self.data = code, bericht, data


class _ToolFout(ValueError):
    """Een fout van een tool met extra gegevens voor het model (zoals kandidaten)."""

    def __init__(self, bericht: str, gegevens: dict):
        super().__init__(bericht)
        self.gegevens = gegevens


# --------------------------------------------------------------------------- #
# Argumenten controleren: het deel van JSON Schema 2020-12 dat de tools gebruiken
# --------------------------------------------------------------------------- #
_SOORTEN = {
    "object": lambda w: isinstance(w, dict),
    "array": lambda w: isinstance(w, list),
    "string": lambda w: isinstance(w, str),
    "boolean": lambda w: isinstance(w, bool),
    "null": lambda w: w is None,
    "number": lambda w: isinstance(w, (int, float)) and not isinstance(w, bool),
    # 2020-12: een integer is elk getal zonder breukdeel, dus ook 1.0.
    "integer": lambda w: (isinstance(w, int) and not isinstance(w, bool))
    or (isinstance(w, float) and w.is_integer()),
}
# Elk sleutelwoord in een inputSchema hieronder moet de controle kennen (zie de test).
BEKENDE_SLEUTELS = {"type", "properties", "required", "additionalProperties", "items", "minItems",
                    "maxItems", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
                    "minLength", "maxLength", "enum", "default", "description"}


def _controleer(schema: dict, waarde, pad: str):
    """`waarde` als ze aan `schema` voldoet (een geheel getal als int), anders ValueError met een reden."""
    soorten = schema.get("type")
    if soorten is not None:
        soorten = [soorten] if isinstance(soorten, str) else soorten
        soort = next((s for s in soorten if _SOORTEN[s](waarde)), None)
        if soort is None:
            raise ValueError(f"{pad}: expected {' or '.join(soorten)}, not {waarde!r}")
        if soort in ("number", "integer"):
            if not math.isfinite(waarde):
                raise ValueError(f"{pad}: expected a finite number, not {waarde!r}")
            if soort == "integer":
                waarde = int(waarde)
    if "enum" in schema and waarde not in schema["enum"]:
        raise ValueError(f"{pad}: choose from {', '.join(map(str, schema['enum']))}, not {waarde!r}")
    if isinstance(waarde, (int, float)) and not isinstance(waarde, bool):
        for sleutel, klopt, tekst in (("minimum", lambda w, g: w >= g, "at least"),
                                      ("maximum", lambda w, g: w <= g, "at most"),
                                      ("exclusiveMinimum", lambda w, g: w > g, "greater than"),
                                      ("exclusiveMaximum", lambda w, g: w < g, "less than")):
            if sleutel in schema and not klopt(waarde, schema[sleutel]):
                raise ValueError(f"{pad}: must be {tekst} {schema[sleutel]:g}, not {waarde:g}")
    if isinstance(waarde, str):
        if len(waarde) < schema.get("minLength", 0):
            raise ValueError(f"{pad}: must not be empty" if schema["minLength"] == 1
                             else f"{pad}: at least {schema['minLength']} characters")
        if "maxLength" in schema and len(waarde) > schema["maxLength"]:
            raise ValueError(f"{pad}: at most {schema['maxLength']} characters, not {len(waarde)}")
    if isinstance(waarde, list):
        if not schema.get("minItems", 0) <= len(waarde) <= schema.get("maxItems", len(waarde)):
            aantal = (schema["minItems"] if schema.get("minItems") == schema.get("maxItems")
                      else f"{schema.get('minItems', 0)}–{schema.get('maxItems', '…')}")
            raise ValueError(f"{pad}: expected {aantal} values, not {len(waarde)}")
        if "items" in schema:
            waarde = [_controleer(schema["items"], w, f"{pad}[{i}]") for i, w in enumerate(waarde)]
    if isinstance(waarde, dict):
        eigenschappen = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            vreemd = sorted(k for k in waarde if k not in eigenschappen)
            if vreemd:
                raise ValueError(f"unknown argument: {', '.join(vreemd)} "
                                 f"(allowed: {', '.join(eigenschappen) or 'none'})")
        for k in schema.get("required", []):
            if k not in waarde:
                raise ValueError(f"{k} is missing")
        waarde = {k: _controleer(eigenschappen[k], w, k) if k in eigenschappen else w
                  for k, w in waarde.items()}
    return waarde


# --------------------------------------------------------------------------- #
# De tools
# --------------------------------------------------------------------------- #
def _tekst(beschrijving: str, **extra) -> dict:
    return {"type": "string", "description": beschrijving, **extra}


def _getal(beschrijving: str, **extra) -> dict:
    return {"type": "number", "description": beschrijving, **extra}


def _geheel(beschrijving: str, **extra) -> dict:
    return {"type": "integer", "description": beschrijving, **extra}


def _xyz(beschrijving: str, wissen: bool = False) -> dict:
    return {"type": ["array", "null"] if wissen else "array", "description": beschrijving,
            "items": {"type": "number"}, "minItems": 3, "maxItems": 3}


_PLAN = _tekst("Name of the patch plan: letters, digits, space, _ . - (at most 60 characters).",
               minLength=1, maxLength=60)
_FIXTURE = _tekst("Key (manufacturer/fixture, as returned by search) or name of the fixture.", minLength=1)
_UNIVERSE = _geheel("DMX universe, from 1.", minimum=1)
_ADRES = _geheel("Start address of the fixture in that universe (1–512).", minimum=1, maximum=512)

# De categorieën uit het OFL-fixtureschema (schemas/fixture.json @1424c7a), plus GDTF voor
# geïmporteerde fixtures (lib/gdtf.py). "Wash", "Spot" of "PAR" staan er niet in: een model dat
# daarop filterde, vond 1 wash in plaats van 22. Die zoek je met query.
CATEGORIEEN = ["Barrel Scanner", "Blinder", "Color Changer", "Dimmer", "Effect", "Fan", "Flower",
               "Hazer", "Laser", "Matrix", "Moving Head", "Pixel Bar", "Scanner", "Smoke", "Stand",
               "Strobe", "Other", "GDTF"]


def _schema(eigenschappen: dict, verplicht: tuple = ()) -> dict:
    schema = {"type": "object", "properties": eigenschappen, "additionalProperties": False}
    if verplicht:
        schema["required"] = list(verplicht)
    return schema


def _annotaties(lezen: bool, wissen: bool = False, herhaalbaar: bool = False) -> dict:
    if lezen:
        return {"readOnlyHint": True, "openWorldHint": False}
    return {"readOnlyHint": False, "destructiveHint": wissen, "idempotentHint": herhaalbaar,
            "openWorldHint": False}


TOOLS = [
    {
        "name": "search",
        "title": "Search fixtures",
        "description": (
            "Search fixtures in the library. Every filter given must match. max_beam: the fixture "
            "can go at least this narrow (smallest beam angle ≤ X°); min_beam: it can go at least "
            "this wide (largest beam angle ≥ X°), so 'zoom up to 50°' is min_beam 50. A fixture "
            "without that data is left out as soon as you filter on it (weight, power, beam). Returns "
            "the total and the first `limit` hits: key, name, categories, modes with channel count, "
            "weight, power and beam angles."),
        "inputSchema": _schema({
            "query": _tekst("Word in the name, manufacturer or category, such as 'wash', 'spot' or 'par'."),
            "category": _tekst("Category from the OFL. A wash, spot or par is not a category there: search "
                               "for those with query.", enum=CATEGORIEEN),
            "manufacturer": _tekst("Manufacturer, or part of its name."),
            "max_weight": _getal("At most this many kilograms.", minimum=0),
            "max_power": _getal("At most this many watts.", minimum=0),
            "max_channels": _geheel("The smallest mode has at most this many DMX channels.", minimum=1),
            "min_beam": _getal("The largest beam angle is at least this many degrees.", minimum=0),
            "max_beam": _getal("The smallest beam angle is at most this many degrees.", minimum=0),
            "limit": _geheel(f"How many hits to return (default {STANDAARD_LIMIT}).",
                             minimum=1, maximum=500, default=STANDAARD_LIMIT),
        }),
        "annotations": _annotaties(lezen=True),
    },
    {
        "name": "show",
        "title": "Show fixture",
        "description": (
            "Details of one fixture: categories, weight, power, beam angles and, per mode, the "
            "channels in order. When a name matches several fixtures, the result is an error with "
            "the candidates; then use a key."),
        "inputSchema": _schema({"fixture": _FIXTURE}, ("fixture",)),
        "annotations": _annotaties(lezen=True),
    },
    {
        "name": "throw",
        "title": "Beam and lux at a distance",
        "description": (
            "Beam diameter, area and estimated lux at `distance` meters, for the narrowest and "
            "widest zoom setting, or for one `angle`. With `diameter`: which angle that takes and "
            "whether it fits the zoom range. Lux is an estimate (all lumens spread evenly over the "
            "beam); when the luminous flux is not in the data, give `lumen`."),
        "inputSchema": _schema({
            "fixture": _FIXTURE,
            "distance": _getal("Throw distance in meters.", exclusiveMinimum=0),
            "angle": _getal("One beam angle in degrees, instead of the zoom range.",
                            exclusiveMinimum=0, exclusiveMaximum=180),
            "lumen": _getal("Luminous flux in lumens, when it is not in the data.", exclusiveMinimum=0),
            "diameter": _getal("Wanted beam diameter in meters.", exclusiveMinimum=0),
        }, ("fixture", "distance")),
        "annotations": _annotaties(lezen=True),
    },
    {
        "name": "plans",
        "title": "Patch plans",
        "description": "All patch plans in the plans directory, with the number of fixtures and universes per plan.",
        "inputSchema": _schema({}),
        "annotations": _annotaties(lezen=True),
    },
    {
        "name": "patch_show",
        "title": "Show patch plan",
        "description": (
            "One patch plan: per universe the fixtures by address (with end, position and "
            "overlaps), and the warnings the MVR export would give, such as a fixture without a "
            "position."),
        "inputSchema": _schema({"plan": _PLAN}, ("plan",)),
        "annotations": _annotaties(lezen=True),
    },
    {
        "name": "patch_new",
        "title": "Create patch plan",
        "description": "Create an empty patch plan. When a plan with that name already exists, the result is an error.",
        "inputSchema": _schema({"plan": _PLAN}, ("plan",)),
        "annotations": _annotaties(lezen=False),
    },
    {
        "name": "patch_add",
        "title": "Patch fixtures",
        "description": (
            "Add `count` fixtures of one type and mode. Without `address` each fixture gets the "
            "first free address; with `address` they follow each other from there. An overlap, a "
            "full universe or an address outside 1–512 is refused and the plan stays as it was. "
            "`position` is the place of the first fixture, `step` the distance to the next one."),
        "inputSchema": _schema({
            "plan": _PLAN,
            "fixture": _FIXTURE,
            "mode": _tekst("Name or short name of the mode, as returned by show (for example '16ch').",
                           minLength=1),
            "count": _geheel("How many fixtures (default 1).", minimum=1, maximum=512, default=1),
            "universe": _geheel("DMX universe, from 1 (default 1).", minimum=1, default=1),
            "address": _ADRES,
            "label": _tekst("Label; showtools adds a sequence number to it (default the fixture name).",
                            minLength=1),
            "position": _xyz("Place of the first fixture in meters: [x, y, z], z is the height."),
            "step": _xyz("Distance to the next fixture in meters: [dx, dy, dz]. Only with position."),
        }, ("plan", "fixture", "mode")),
        "annotations": _annotaties(lezen=False),
    },
    {
        "name": "patch_pos",
        "title": "Set position",
        "description": (
            "Set the position of the fixture at (universe, address) in meters, or clear it with "
            "null. A fixture with several DMX breaks gets the same position as a whole."),
        "inputSchema": _schema({
            "plan": _PLAN, "universe": _UNIVERSE, "address": _ADRES,
            "position": _xyz("[x, y, z] in meters (z is the height), or null to clear the position.",
                             wissen=True),
        }, ("plan", "universe", "address", "position")),
        "annotations": _annotaties(lezen=False, wissen=True, herhaalbaar=True),
    },
    {
        "name": "patch_move",
        "title": "Move fixture",
        "description": (
            "Move the fixture at (universe, address) to `new_address`, and to `new_universe` when "
            "given. An overlap is refused."),
        "inputSchema": _schema({
            "plan": _PLAN, "universe": _UNIVERSE, "address": _ADRES,
            "new_address": _geheel("New start address (1–512).", minimum=1, maximum=512),
            "new_universe": _geheel("New universe (default the same one).", minimum=1),
        }, ("plan", "universe", "address", "new_address")),
        "annotations": _annotaties(lezen=False, wissen=True),
    },
    {
        "name": "patch_remove",
        "title": "Remove fixture",
        "description": "Remove the fixture at (universe, address) from the plan.",
        "inputSchema": _schema({"plan": _PLAN, "universe": _UNIVERSE, "address": _ADRES},
                               ("plan", "universe", "address")),
        "annotations": _annotaties(lezen=False, wissen=True),
    },
    {
        "name": "export",
        "title": "Export patch plan",
        "description": (
            "Write a plan as a file in the plans directory: mvr (MVR 1.6, for grandMA3 via Partial "
            "Show Read), ma2 or hog (patch sheet: one command line per fixture), or csv (the patch "
            "as a table). A CSV also comes back as text. In the MVR an OFL fixture gets a GDTF that "
            "showtools makes from the OFL data (created), so grandMA3 patches it right away on Partial "
            "Show Read; without_gdtf names the fixtures for which that did not work. An existing "
            "export file is overwritten."),
        "inputSchema": _schema({
            "plan": _PLAN,
            "console": _tekst("mvr, ma2, hog or csv.", enum=["mvr", "ma2", "hog", "csv"]),
            "first_id": _geheel("Fixture ID of the first fixture (default 1).", minimum=1, default=1),
        }, ("plan", "console")),
        "annotations": _annotaties(lezen=False, herhaalbaar=True),
    },
]
_TOOLS = {t["name"]: t for t in TOOLS}


def _een_fixture(naam: str):
    """De ene fixture voor `naam`; anders een fout, met de kandidaten als het er meer zijn."""
    library = load_library()
    hits = matches(library, naam)
    if not hits:
        raise ValueError(f"fixture not found: {naam} ({lijkt_op(library, naam) or 'find it with search first'})")
    if len(hits) > 1:
        raise _ToolFout(f"several fixtures match '{naam}' ({len(hits)}); use the key", {
            "candidates": [{"key": f.key, "name": f.name, "manufacturer": f.manufacturer} for f in hits[:50]],
            "count": len(hits),
        })
    return hits[0]


def _schrijf_bestand(pad: Path, data: bytes) -> None:
    """Atomair: een afgebroken export laat nooit een half bestand achter."""
    pad.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=pad.parent, prefix=".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, pad)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class McpServer:
    def __init__(self, plannen: PlanMap):
        self.plannen = plannen
        self.legacy: str | None = None  # de versie uit initialize, als een oude client die deed

    # ---- tools ------------------------------------------------------------ #
    def _tool(self, naam: str, a: dict) -> dict:
        if naam == "search":
            hits = search(load_library(), query=a.get("query", ""), category=a.get("category"),
                          manufacturer=a.get("manufacturer"), max_weight=a.get("max_weight"),
                          max_power=a.get("max_power"), max_channels=a.get("max_channels"),
                          min_beam=a.get("min_beam"), max_beam=a.get("max_beam"))
            limit = a.get("limit", STANDAARD_LIMIT)
            return {"total": len(hits), "shown": min(limit, len(hits)),
                    "fixtures": [fixture_row(f) for f in hits[:limit]]}
        if naam == "show":
            fx = _een_fixture(a["fixture"])
            rij = fixture_row(fx)
            rij["modes"] = [{"name": m.name, "shortName": m.short_name, "channels": m.channel_labels()}
                            for m in fx.modes]
            return rij
        if naam == "throw":
            fx = _een_fixture(a["fixture"])
            return photometry.throw_tabel(fx, a["distance"],
                                          hoeken=[a["angle"]] if "angle" in a else None,
                                          lumen=a.get("lumen"), gewenste_diameter=a.get("diameter"))
        if naam == "plans":
            return {"plans": self.plannen.lijst(), "directory": str(self.plannen.map.resolve())}
        if naam == "patch_new":
            plan = self.plannen.nieuw(a["plan"])
            return weergave(a["plan"], plan)

        plan = self.plannen.lees(a["plan"])
        if naam == "patch_show":
            return weergave(a["plan"], plan)
        if naam == "export":
            return self._export(a["plan"], plan, a["console"], a.get("first_id", 1))
        if naam == "patch_add":
            uit = {"added": patchlib.add_fixture(
                plan, a["fixture"], a["mode"], count=a.get("count", 1), universe=a.get("universe", 1),
                label=a.get("label"), address=a.get("address"), positie=a.get("position"),
                stap=a.get("step"))}
        elif naam == "patch_pos":
            uit = {"set": patchlib.zet_positie(plan, a["universe"], a["address"], a["position"])}
        elif naam == "patch_move":
            uit = {"moved": patchlib.move_entry(plan, a["universe"], a["address"], a["new_address"],
                                                a.get("new_universe"))}
        else:  # patch_remove
            uit = {"removed": patchlib.remove_entry(plan, a["universe"], a["address"])}
        self.plannen.schrijf(a["plan"], plan)
        uit["plan"] = weergave(a["plan"], plan)
        return uit

    def _export(self, naam: str, plan: dict, tafel: str, eerste_id: int) -> dict:
        # De naam is door PlanMap gecontroleerd, dus ook als bestandsnaam veilig.
        if tafel == "mvr":
            buf = io.BytesIO()
            uit = exportlib.plan_naar_mvr(plan, buf, eerste_id=eerste_id)
            pad = self.plannen.map / f"{naam}.mvr"
            _schrijf_bestand(pad, buf.getvalue())
            return {"file": str(pad.resolve()), "fixtures": uit.fixtures, "gdtf": uit.gdtf,
                    "created": uit.gemaakt, "without_gdtf": uit.zonder_gdtf, "warnings": uit.meldingen}
        if tafel == "csv":
            tekst, pad = patchlib.to_csv(plan), self.plannen.map / f"{naam}.csv"
        else:
            tekst, pad = exportlib.patchsheet(plan, tafel, eerste_id=eerste_id), self.plannen.map / f"{naam}-{tafel}.csv"
        _schrijf_bestand(pad, tekst.encode("utf-8"))
        uit = {"file": str(pad.resolve())}
        if len(tekst) <= MAX_INHOUD:
            uit["content"] = tekst
        return uit

    def _roep(self, params: dict) -> dict:
        naam = params.get("name")
        if not isinstance(naam, str) or naam not in _TOOLS:
            raise _Fout(INVALID_PARAMS, f"unknown tool: {naam!r}")
        args = params.get("arguments", {})
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise _Fout(INVALID_PARAMS, "arguments must be an object")
        try:
            gegevens = self._tool(naam, _controleer(_TOOLS[naam]["inputSchema"], args, "arguments"))
        except _ToolFout as e:
            gegevens = {"error": str(e), **e.gegevens}
            return {"content": [{"type": "text", "text": _json(gegevens)}],
                    "structuredContent": gegevens, "isError": True}
        except PlanBestaatAl as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        except (ValueError, OSError) as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        # Gestructureerd, en voor oudere clients dezelfde JSON als tekst (server/tools).
        return {"content": [{"type": "text", "text": _json(gegevens)}], "structuredContent": gegevens}

    # ---- protocol --------------------------------------------------------- #
    def verwerk_regel(self, regel: bytes) -> bytes | None:
        """Eén regel van stdin naar het antwoord (zonder regeleinde), of None als er geen hoort."""
        if not regel.strip():
            return None
        try:
            bericht = json.loads(regel.decode("utf-8"), parse_constant=_geen_constante)
        except (UnicodeDecodeError, ValueError, RecursionError):
            return _json({"jsonrpc": "2.0", "error": {"code": PARSE_ERROR, "message": "not valid JSON"}}).encode("utf-8")
        antwoord = self.verwerk(bericht)
        if antwoord is None:
            return None
        try:
            return _json(antwoord).encode("utf-8")
        except ValueError:  # bijvoorbeeld een oneindig getal in een resultaat
            traceback.print_exc(file=sys.stderr)
            return _json(_foutbericht(antwoord.get("id"), INTERNAL_ERROR, "the result cannot be written as JSON")).encode("utf-8")

    def verwerk(self, bericht) -> dict | None:
        """Een JSON-RPC-bericht naar het antwoord, of None (notificatie of antwoord van de client)."""
        if not isinstance(bericht, dict):
            # Ook een batch: die bestaat sinds 2025-06-18 niet meer.
            return _foutbericht(None, INVALID_REQUEST, "expected one JSON-RPC object")
        if "method" not in bericht:
            if "id" in bericht and ("result" in bericht or "error" in bericht):
                return None  # een antwoord; deze server stuurt zelf geen verzoeken
            return _foutbericht(_geldig_id(bericht), INVALID_REQUEST, "method is missing")
        if "id" not in bericht:
            return None  # notificatie: initialized, cancelled; verwerking is synchroon, dus niets te doen
        id_ = _geldig_id(bericht)
        if id_ is None:
            return _foutbericht(None, INVALID_REQUEST, "id must be a string or an integer")
        methode = bericht["method"]
        if bericht.get("jsonrpc") != "2.0" or not isinstance(methode, str):
            return _foutbericht(id_, INVALID_REQUEST, "not a JSON-RPC 2.0 request")
        params = bericht.get("params", {})
        if params is None:
            params = {}
        try:
            if not isinstance(params, dict):
                raise _Fout(INVALID_PARAMS, "params must be an object")
            return {"jsonrpc": "2.0", "id": id_, "result": self._methode(methode, params)}
        except _Fout as e:
            return _foutbericht(id_, e.code, e.bericht, e.data)
        except Exception:  # noqa: BLE001 — een onverwachte fout mag de server niet stoppen
            traceback.print_exc(file=sys.stderr)
            return _foutbericht(id_, INTERNAL_ERROR, "internal error (see the stderr of the server)")

    def _methode(self, methode: str, params: dict) -> dict:
        if methode == "initialize":
            return self._initialize(params)
        meta = params.get("_meta")
        if meta is not None and not isinstance(meta, dict):
            raise _Fout(INVALID_PARAMS, "_meta must be an object")
        if meta is not None and PV in meta:
            return self._modern(methode, params, meta)
        if self.legacy or methode == "ping":
            # Na initialize de oude vormen; ping mag in het oude protocol ook vóór initialize.
            return self._legacy(methode, params)
        raise _Fout(INVALID_PARAMS, f"{PV} is missing in _meta (2026-07-28), and there was no initialize")

    def _initialize(self, params: dict) -> dict:
        gevraagd = params.get("protocolVersion")
        if not isinstance(gevraagd, str):
            raise _Fout(INVALID_PARAMS, "protocolVersion is missing")
        # Lifecycle 2025-11-25: dezelfde versie als de server die kent, anders de nieuwste die hij heeft.
        self.legacy = gevraagd if gevraagd in LEGACY else LEGACY[0]
        return {"protocolVersion": self.legacy, "capabilities": {"tools": {}},
                "serverInfo": dict(INFO), "instructions": INSTRUCTIES}

    def _legacy(self, methode: str, params: dict) -> dict:
        if methode == "ping":
            return {}
        if methode == "tools/list":
            if params.get("cursor") is not None:
                raise _Fout(INVALID_PARAMS, "unknown cursor: the tool list is one page")
            return {"tools": TOOLS}
        if methode == "tools/call":
            return self._roep(params)
        raise _Fout(METHOD_NOT_FOUND, f"unknown method: {methode}")

    def _modern(self, methode: str, params: dict, meta: dict) -> dict:
        versie = meta[PV]
        if not isinstance(versie, str):
            raise _Fout(INVALID_PARAMS, f"{PV} must be a string")
        if versie != MODERN:
            raise _Fout(UNSUPPORTED_PROTOCOL_VERSION, "protocol version not supported",
                        {"supported": list(ONDERSTEUND), "requested": versie})
        if not isinstance(meta.get(CAPS), dict):
            raise _Fout(INVALID_PARAMS, f"{CAPS} is missing in _meta")
        if methode == "server/discover":
            uit = {"supportedVersions": list(ONDERSTEUND), "capabilities": {"tools": {}},
                   "instructions": INSTRUCTIES, "ttlMs": TTL_MS, "cacheScope": "public"}
        elif methode == "tools/list":
            if params.get("cursor") is not None:
                raise _Fout(INVALID_PARAMS, "unknown cursor: the tool list is one page")
            uit = {"tools": TOOLS, "ttlMs": TTL_MS, "cacheScope": "public"}
        elif methode == "tools/call":
            uit = self._roep(params)
        else:
            raise _Fout(METHOD_NOT_FOUND, f"unknown method: {methode}")
        return {"resultType": "complete", **uit, "_meta": {SERVER_INFO: dict(INFO)}}


def _geldig_id(bericht: dict):
    """Het id als het een tekst of geheel getal is (niet null, geen bool), anders None."""
    id_ = bericht.get("id")
    if isinstance(id_, str) or (isinstance(id_, int) and not isinstance(id_, bool)):
        return id_
    if isinstance(id_, float) and id_.is_integer():
        return id_
    return None


def _foutbericht(id_, code: int, bericht: str, data=None) -> dict:
    fout = {"code": code, "message": bericht}
    if data is not None:
        fout["data"] = data
    uit = {"jsonrpc": "2.0"}
    if id_ is not None:  # een id dat niet te lezen was, blijft weg (null mag niet in MCP)
        uit["id"] = id_
    uit["error"] = fout
    return uit


def _geen_constante(naam: str):
    raise ValueError(f"{naam} is not JSON")


def _json(obj) -> str:
    # Eén regel (stdio: geen regeleinden in een bericht), en nooit NaN of Infinity.
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def serve_stdio(plannen: Path, invoer: BinaryIO | None = None, uitvoer: BinaryIO | None = None) -> int:
    """Lees berichten van stdin tot die sluit; elk antwoord is één regel op stdout."""
    invoer = invoer if invoer is not None else sys.stdin.buffer
    uitvoer = uitvoer if uitvoer is not None else sys.stdout.buffer
    server = McpServer(PlanMap(plannen))
    # Alleen protocolberichten op stdout: een print ergens in de code gaat naar stderr.
    with contextlib.redirect_stdout(sys.stderr):
        while True:
            regel = invoer.readline(MAX_REGEL + 1)
            if not regel:
                break  # de client sloot stdin: netjes stoppen (transports/stdio, Shutdown)
            if len(regel) > MAX_REGEL and not regel.endswith(b"\n"):
                while True:  # de rest van het te lange bericht overslaan
                    rest = invoer.readline(MAX_REGEL + 1)
                    if not rest or rest.endswith(b"\n"):
                        break
                antwoord = _json(_foutbericht(None, INVALID_REQUEST,
                                              f"message too large (max {MAX_REGEL} bytes)")).encode("utf-8")
            else:
                antwoord = server.verwerk_regel(regel)
            if antwoord is not None:
                uitvoer.write(antwoord + b"\n")
                uitvoer.flush()
    return 0
