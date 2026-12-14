"""patch.py — DMX-patchplanner.

Een plan is een JSON-bestand:
{
  "name": "Zaal A vrijdag",
  "universes": {
    "1": [ {"label": "Spot 1", "fixture": "samples/generic-spot",
            "mode": "16ch", "address": 1, "footprint": 16,
            "position": [0, -2.5, 6]}, ... ]
  }
}

Functionaliteit: automatische adrestoewijzing (eerste vrije gat),
overlapdetectie, universe-overzicht en export naar CSV-patchsheet.

`position` (meter, [x, y, z]) en `orientation` (drie assen) zijn optioneel: waar de fixture hangt,
voor de MVR-export (lib/positie.py). Een fixture met meer DMX-breaks staat als losse regels in
het plan; die regels delen één positie.
"""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path

from . import positie as positielib
from .library import Fixture, lijkt_op, load_library, matches, op_key

DMX_SIZE = 512


def new_plan(name: str) -> dict:
    return {"name": name, "universes": {}}


def load_plan(path: Path) -> dict:
    try:
        tekst = Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # `patch show rig.mvr` gaf "'utf-8' codec can't decode byte 0x87 in position 10".
        mvr = Path(path).read_bytes()[:2] == b"PK"
        raise ValueError(f"{Path(path).name}: not a patch plan, and not a text file"
                         + (" (an MVR becomes a plan with: showtools.py import mvr)" if mvr else "")) from None
    if not tekst.strip():
        raise ValueError(f"{Path(path).name}: the file is empty, not a patch plan")
    try:
        plan = json.loads(tekst)
    except json.JSONDecodeError as e:
        # Een kapot bestand gaf alleen "Expecting value: line 1 column 1 (char 0)", zonder het bestand.
        raise ValueError(f"{Path(path).name}: not a patch plan (not valid JSON: {e.msg},"
                         f" line {e.lineno} column {e.colno})") from None
    if not isinstance(plan, dict):
        raise ValueError(f"{Path(path).name}: not a patch plan (expected a JSON object)")
    if "universes" not in plan and "cues" in plan:
        # `patch add` op een cue-sequence schreef er een patch bij; de web-UI bood hem aan als leeg plan.
        raise ValueError(f"{Path(path).name}: this is a cue sequence, not a patch plan")
    plan.setdefault("universes", {})
    return controleer_plan(plan, Path(path).name)


_UNIVERSE = re.compile(r"[1-9][0-9]*")
# Sleutels van een regel die een plan van voor de Engelse namen nog kan hebben → de huidige.
OUDE_SLEUTELS = {"positie": "position", "orientatie": "orientation"}


def controleer_plan(plan: dict, bron: str = "plan") -> dict:
    """Het plan zelf als de vorm klopt; anders ValueError met de plek.

    Alleen wat de rest van showtools aanneemt: `universes` is een object met universenummers
    (vanaf 1) als sleutel, per universe een lijst regels, en elke regel heeft `fixture` en `mode`
    als tekst en `address` en `footprint` als geheel getal 1–512, samen niet voorbij kanaal 512; een
    `label` is tekst, en zonder label (of met null) wordt de key het label. Andere
    velden mogen: `position` en `orientation` (een ongeldige positie meldt de MVR-export zelf) en
    wat een latere versie toevoegt. Een plan met de Nederlandse sleutels van vroeger (`positie`,
    `orientatie`) krijgt hier de Engelse; bij het opslaan staan dan alleen die erin. Zonder deze toets viel één kapot plan pas diep in de code
    om, met een traceback in de CLI, geen antwoord in de web-UI en een interne fout in de
    MCP-server.
    """
    def kapot(reden: str) -> ValueError:
        return ValueError(f"{bron}: invalid patch plan — {reden}")

    universes = plan.get("universes")
    if not isinstance(universes, dict):
        raise kapot(f"'universes' must be an object, not {_json_soort(universes)}")
    for uni, regels in universes.items():
        if not _UNIVERSE.fullmatch(uni):
            raise kapot(f"universe {uni!r} is not a number from 1 up")
        if not isinstance(regels, list):
            raise kapot(f"universe {uni}: expected a list of entries, not {_json_soort(regels)}")
        for i, e in enumerate(regels, start=1):
            plek = f"universe {uni}, entry {i}"
            if not isinstance(e, dict):
                raise kapot(f"{plek}: expected an object, not {_json_soort(e)}")
            for veld in ("fixture", "mode"):
                if not isinstance(e.get(veld), str):
                    raise kapot(f"{plek}: {veld} must be text, not {_json_waarde(e, veld)}")
            for veld in ("address", "footprint"):
                w = e.get(veld)
                if isinstance(w, bool) or not isinstance(w, int) or not 1 <= w <= DMX_SIZE:
                    raise kapot(f"{plek}: {veld} must be a whole number 1–{DMX_SIZE}, not {_json_waarde(e, veld)}")
            eind = e["address"] + e["footprint"] - 1
            if eind > DMX_SIZE:   # patch add, verplaatsen en import mvr weigeren dit al
                raise kapot(f"{plek}: address {e['address']} with {e['footprint']} channels runs to {eind},"
                            f" past channel {DMX_SIZE}")
            for oud, nieuw in OUDE_SLEUTELS.items():
                if oud in e:
                    waarde = e.pop(oud)
                    e.setdefault(nieuw, waarde)   # staan beide er, dan wint de nieuwe
            if e.get("label") is None:
                e["label"] = e["fixture"]   # de rest van showtools rekent op een label
            elif not isinstance(e["label"], str):
                raise kapot(f"{plek}: label must be text, not {_json_waarde(e, 'label')}")
    return plan


def _json_soort(w) -> str:
    """Hoe een waarde in het JSON-bestand heet, voor een foutmelding."""
    if isinstance(w, bool):
        return "true/false"
    return {dict: "an object", list: "a list", str: "text", int: "a number", float: "a number",
            type(None): "null"}.get(type(w), type(w).__name__)


def _json_waarde(regel: dict, veld: str) -> str:
    """Een waarde zoals ze in het JSON-bestand staat, of 'nothing' als het veld ontbreekt."""
    return json.dumps(regel[veld], ensure_ascii=False)[:60] if veld in regel else "nothing (the field is missing)"


def save_plan(plan: dict, path: Path) -> None:
    Path(path).write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")


def _occupied(entries: list[dict]) -> list[tuple[int, int, str]]:
    """(start, einde, label) per entry, gesorteerd op startadres."""
    spans = [
        (e["address"], e["address"] + e["footprint"] - 1, e.get("label", e["fixture"]))
        for e in entries
    ]
    return sorted(spans)


def first_free_address(entries: list[dict], footprint: int) -> int | None:
    """Eerste vrije aaneengesloten blok van `footprint` kanalen, of None."""
    cursor = 1
    for start, end, _ in _occupied(entries):
        if start - cursor >= footprint:
            return cursor
        cursor = max(cursor, end + 1)
    if DMX_SIZE - cursor + 1 >= footprint:
        return cursor
    return None


def overlaps(entries: list[dict]) -> list[tuple[str, str]]:
    """Paren labels waarvan de adresruimtes botsen."""
    spans = _occupied(entries)
    out = []
    for i, (s1, e1, l1) in enumerate(spans):
        for s2, e2, l2 in spans[i + 1:]:
            if s2 <= e1:
                out.append((l1, l2))
    return out


def add_fixture(
    plan: dict,
    fixture_key: str,
    mode_name: str,
    count: int = 1,
    universe: int = 1,
    label: str | None = None,
    address: int | None = None,
    library: list[Fixture] | None = None,
    positie: list[float] | None = None,
    stap: list[float] | None = None,
) -> list[dict]:
    """Voeg `count` fixtures toe; adressen automatisch tenzij `address` is gegeven.

    Met `positie` (meter) krijgt de eerste fixture die plek en elke volgende `stap` verder.
    """
    if label is not None and any(ord(teken) < 32 or ord(teken) == 127 for teken in label):
        # Een regeleinde in een label brak de tabel van `patch show` en de regels van de patchsheets.
        raise ValueError("a label cannot contain a line break or another control character")
    if int(count) < 1:
        raise ValueError(f"count must be 1 or higher, not {count}")
    if stap is not None and positie is None:
        raise ValueError("a step without a position: also give the position of the first fixture")
    positie = positielib.controleer_xyz(positie) if positie is not None else None
    stap = positielib.controleer_xyz(stap) if stap is not None else [0.0, 0.0, 0.0]
    library = library if library is not None else load_library()
    hits = matches(library, fixture_key)
    if not hits:
        bijna = lijkt_op(library, fixture_key)
        raise ValueError(f"fixture not found: {fixture_key}" + (f" ({bijna})" if bijna else ""))
    if len(hits) > 1:
        # Nooit gokken: twee fixtures met dezelfde naam kunnen een andere footprint hebben.
        keys = ", ".join(fx.key for fx in hits[:10]) + (", …" if len(hits) > 10 else "")
        raise ValueError(f"several fixtures match '{fixture_key}' ({len(hits)}): {keys}; use the key")
    fx = hits[0]
    mode = fx.mode(mode_name)
    if mode is None:
        raise ValueError(f"unknown mode '{mode_name}' for {fx.name}. Options: {mode_opties(fx)}")

    if int(universe) < 1:
        raise ValueError(f"universe must be 1 or higher, not {universe}")
    weiger_verouderd(plan, library, {str(universe)})
    # Atomair: werk op een kopie en schrijf pas terug als alles past. Voorheen stonden de
    # entries al in het plan als daarna een overlap of een volle universe de fout gaf.
    uni_key = str(universe)
    uni = list(plan["universes"].get(uni_key, []))
    labels = {e["label"] for entries in plan["universes"].values() for e in entries}
    added = []
    for i in range(count):
        if address is not None:
            addr = address + i * mode.footprint
            if addr < 1 or addr + mode.footprint - 1 > DMX_SIZE:
                welke = f"fixture {i + 1} of {count}: " if count > 1 else ""
                raise ValueError(welke + _past_niet(addr, mode.footprint, universe))
        else:
            addr = first_free_address(uni, mode.footprint)
            if addr is None:
                if i:   # een deel paste wel: zeg hoeveel, want de universe is dan niet "vol"
                    raise ValueError(f"universe {universe} has room for only {i} of the {count} fixtures"
                                     f" ({mode.footprint} channels each); nothing was added")
                raise ValueError(f"universe {universe} has no free block of {mode.footprint} channels")
        entry = {
            "label": _vrij_label(label or fx.name, labels),
            "fixture": fx.key,
            "mode": mode.name,
            "address": addr,
            "footprint": mode.footprint,
        }
        if positie is not None:
            entry["position"] = [positielib.afronden(p + i * s) for p, s in zip(positie, stap)]
        labels.add(entry["label"])
        uni.append(entry)
        added.append(entry)

    clashes = overlaps(uni)
    if clashes:
        raise ValueError(f"address overlap in universe {universe}: {_overlap_tekst(clashes)}")
    plan["universes"][uni_key] = uni
    return added


def mode_opties(fx: Fixture) -> str:
    """De modes van een fixture voor een melding, met de korte naam erbij als die anders is: '16-channel (16ch)'."""
    return ", ".join(m.name if m.short_name == m.name else f"{m.name} ({m.short_name})" for m in fx.modes)


def _past_niet(adres: int, footprint: int, universe) -> str:
    """Waarom een startadres niet kan, met de grens van de universe.

    De grens, geen advies: het hoogste startadres kan bezet zijn (een lezer probeerde het en kreeg
    dan een overlap).
    """
    laatste = DMX_SIZE - footprint + 1
    if adres < 1:
        return f"address must be 1 to {laatste} for {footprint} channels, not {adres}"
    return (f"address {adres} + {footprint} channels runs past channel {DMX_SIZE} of universe {universe}"
            f" ({footprint} channels start at {laatste} at the latest)")


def _overlap_tekst(clashes: list[tuple[str, str]]) -> str:
    """'A ↔ B; C ↔ D' in plaats van de Python-weergave van een lijst tuples."""
    return "; ".join(f"{a} ↔ {b}" for a, b in clashes)


def _vrij_label(basis: str, bezet: set[str]) -> str:
    """'<basis> <n>' met het kleinste n dat nog niet in het plan voorkomt.

    Tellen ('aantal + 1') gaf dubbele labels zodra er een fixture verwijderd was.
    """
    n = 1
    while f"{basis} {n}" in bezet:
        n += 1
    return f"{basis} {n}"


def _zoek(plan: dict, universe: int, address: int) -> tuple[list[dict], int]:
    entries = plan["universes"].get(str(universe), [])
    for i, e in enumerate(entries):
        if e["address"] == address:
            return entries, i
    raise ValueError(f"no fixture at universe {universe}, address {address}")


def remove_entry(plan: dict, universe: int, address: int) -> dict:
    """Haal de fixture op (universe, startadres) uit het plan en geef hem terug."""
    entries, i = _zoek(plan, universe, address)
    weg = entries.pop(i)
    if not entries:
        del plan["universes"][str(universe)]
    return weg


def move_entry(plan: dict, universe: int, address: int, nieuw_adres: int,
               nieuwe_universe: int | None = None, library: list[Fixture] | None = None) -> dict:
    """Verplaats de fixture op (universe, adres) naar een nieuw startadres en/of universe.

    Atomair: bij een overlap of een adres buiten 1-512 blijft het plan ongewijzigd.
    """
    entries, i = _zoek(plan, universe, address)
    doel = int(nieuwe_universe if nieuwe_universe is not None else universe)
    e = entries[i]
    if doel < 1:
        raise ValueError(f"universe must be 1 or higher, not {doel}")
    weiger_verouderd(plan, library if library is not None else load_library(), {str(universe), str(doel)})
    if nieuw_adres < 1 or nieuw_adres + e["footprint"] - 1 > DMX_SIZE:
        raise ValueError(_past_niet(nieuw_adres, e["footprint"], doel))
    nieuw = dict(e, address=nieuw_adres)
    bron_rest = entries[:i] + entries[i + 1:]
    doel_lijst = (bron_rest if doel == int(universe) else list(plan["universes"].get(str(doel), []))) + [nieuw]
    clashes = overlaps(doel_lijst)
    if clashes:
        raise ValueError(f"address overlap in universe {doel}: {_overlap_tekst(clashes)}")
    if doel != int(universe):
        if bron_rest:
            plan["universes"][str(universe)] = bron_rest
        else:
            del plan["universes"][str(universe)]
    plan["universes"][str(doel)] = doel_lijst
    return nieuw


# Zoals export._groepeer de regels van één fixture met meer breaks herkent.
_LABEL_BREAK = re.compile(r"^(?P<basis>.*) · break \d+$")
_MODE_BREAK = re.compile(r"^(?P<basis>.*) \(break \d+\)$")


def _breakgroep(e: dict) -> tuple | None:
    lm, mm = _LABEL_BREAK.match(e["label"]), _MODE_BREAK.match(e["mode"])
    if lm and mm and e["fixture"].endswith(".gdtf"):
        return e["fixture"], mm["basis"], lm["basis"]
    return None


def zet_positie(plan: dict, universe: int, address: int, positie: list[float] | None) -> list[dict]:
    """Zet (of wis, met None) de positie van de fixture op (universe, adres), in meter.

    Een fixture met meer breaks is één fixture: alle regels krijgen dezelfde positie. Bij wissen
    gaat ook de stand weg; zonder plek zegt die niets.
    """
    entries, i = _zoek(plan, universe, address)
    nieuw = positielib.controleer_xyz(positie) if positie is not None else None
    groep = _breakgroep(entries[i])
    if groep is None:
        regels = [entries[i]]
    else:
        regels = [e for lijst in plan["universes"].values() for e in lijst if _breakgroep(e) == groep]
    for e in regels:
        if nieuw is None:
            e.pop("position", None)
            e.pop("orientation", None)
        else:
            e["position"] = list(nieuw)
    return regels


def _verouderd(uni: str, e: dict, library: list[Fixture]) -> str | None:
    """Waarom de footprint van deze regel niet meer klopt met de bibliotheek, of None."""
    fx = op_key(library, e["fixture"])
    mode = fx.mode(e["mode"]) if fx is not None else None
    if mode is None or mode.footprint == e["footprint"]:
        return None
    return (f"{e.get('label') or e['fixture']} (universe {uni}, address {e['address']}) reserves"
            f" {e['footprint']} channels, but mode '{e['mode']}' of {fx.key} now has {mode.footprint}")


def verouderde_footprints(plan: dict, library: list[Fixture], universes: set | None = None) -> list[str]:
    """De regels waarvan de footprint niet meer klopt met hun mode in de bibliotheek.

    De footprint in een plan is een momentopname van `patch add`. Verandert de bibliotheek daarna
    (OFL bijgewerkt, een nieuwer GDTF, een plan van een andere machine), dan rekent de
    overlapcontrole met het oude getal, en stuurt een export de mode zoals hij nu is naar adressen
    die daarmee berekend zijn. Een fixture of mode die de bibliotheek niet kent, valt buiten deze
    toets (de export meldt die zelf). Met `universes` alleen die universes.
    """
    uit = []
    for uni in sorted(plan["universes"], key=int):
        if universes is not None and uni not in universes:
            continue
        for e in sorted(plan["universes"][uni], key=lambda x: x["address"]):
            reden = _verouderd(uni, e, library)
            if reden:
                uit.append(reden)
    return uit


def weiger_verouderd(plan: dict, library: list[Fixture], universes: set | None = None) -> None:
    """ValueError als een regel (in `universes`, of in het hele plan) een verouderde footprint heeft.

    Wat adressen rekent (patch add en move) of het plan naar buiten brengt (export, patch csv, cue
    gen) weigert dan: met het oude getal komt er iets op de echte kanalen van die fixture, of gaat
    er een verkeerd bereik de deur uit. Een positie zetten of de regel
    verwijderen mag wel: zo repareer je het plan.
    """
    verouderd = verouderde_footprints(plan, library, universes)
    if verouderd:
        raise ValueError("stale footprint: " + "; ".join(verouderd)
                         + ". Patch that fixture again, or correct the footprint in the plan"
                         " (and check that the addresses are still free)")


def plan_summary(plan: dict, library: list[Fixture] | None = None) -> str:
    """Het overzicht van `patch show`; met `library` ook de regels met een verouderde footprint."""
    lines = [f"Patch plan: {plan.get('name', '(unnamed)')}"]
    for uni in sorted(plan["universes"], key=int):
        entries = plan["universes"][uni]
        used = sum(e["footprint"] for e in entries)
        soort = "fixture" if len(entries) == 1 else "fixtures"
        lines.append(f"\nUniverse {uni} — {len(entries)} {soort}, {used}/{DMX_SIZE} channels")
        for e in sorted(entries, key=lambda x: x["address"]):
            end = e["address"] + e["footprint"] - 1
            plek = ""
            if e.get("position") is not None:
                try:
                    plek = f"  @ {positielib.tekst_m(positielib.controleer_xyz(e['position']))}"
                except ValueError:
                    plek = "  @ ⚠ invalid position in the plan"
            lines.append(
                f"  {e['address']:>3}-{end:<3}  {e['label']:<28} {e['fixture']} [{e['mode']}]{plek}"
            )
        for l1, l2 in overlaps(entries):
            lines.append(f"  ⚠ OVERLAP: {l1} ↔ {l2}")
        if library is not None:
            for e in sorted(entries, key=lambda x: x["address"]):
                reden = _verouderd(uni, e, library)
                if reden:
                    lines.append(f"  ⚠ STALE FOOTPRINT: {reden}")
    return "\n".join(lines)


def csv_cel(waarde):
    """Tekst die een spreadsheet als formule leest (=, +, -, @) krijgt een ' ervoor.

    Labels kunnen uit een MVR van een ander komen; zo wordt een label nooit een formule.
    """
    if isinstance(waarde, str) and waarde[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + waarde
    return waarde


def to_csv(plan: dict, library: list[Fixture] | None = None) -> str:
    """Het plan als CSV (`patch csv`); ValueError bij een verouderde footprint."""
    weiger_verouderd(plan, library if library is not None else load_library())
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["universe", "address", "end", "label", "fixture", "mode", "footprint"])
    for uni in sorted(plan["universes"], key=int):
        for e in sorted(plan["universes"][uni], key=lambda x: x["address"]):
            w.writerow(
                [uni, e["address"], e["address"] + e["footprint"] - 1,
                 csv_cel(e["label"]), csv_cel(e["fixture"]), csv_cel(e["mode"]), e["footprint"]]
            )
    return buf.getvalue()
