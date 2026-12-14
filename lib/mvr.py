"""mvr.py — een MVR-scène (.mvr, DIN SPEC 15801) omzetten naar een showtools-patchplan.

Een .mvr is een zip met GeneralSceneDescription.xml en de gebruikte .gdtf-bestanden in de
root. Regels (MVR 1.6 en de referentie-libs):
  * alles met <Addresses> kan gepatcht zijn: Fixture, SceneObject, Truss, Support,
    VideoScreen en Projector, ook genest in een ChildList (GroupObject en verder);
  * <Address break="n">waarde</Address>: een absoluut 1-based adres
    ((universe − 1) · 512 + adres) of "universe.adres"; break is standaard 0;
  * adres 0 = niet gepatcht (Vectorworks schrijft dat voor ongepatchte fixtures);
  * GDTFSpec hoort de extensie te hebben, maar de spec-voorbeelden laten die weg: eerst
    exact zoeken, dan met .gdtf erachter;
  * MVR-breaks (vanaf 0) horen op volgorde bij de GDTF-breaks (vanaf 1); de spec legt dat
    niet vast, de referentie-implementaties doen het zo.
Zonder GDTF in het archief is de footprint onbekend: zo'n object wordt gemeld, niet
gepatcht. Overlap in de bron wordt ook gemeld; het plan geeft de MVR weer zoals hij is.

Posities: de Matrix van een fixture en die van zijn ouders (groep, truss, laag)
samen geven de plek in de zaal; die komt in het plan als `position` in meter, met de stand als
`orientation` (lib/positie.py).

Een GDTF dat showtools zelf uit OFL-data maakte (lib/ofl_gdtf.py, herkenbaar aan zijn Revision),
gaat terug naar die OFL-fixture als die in de library staat met dezelfde footprints: dan komt
er geen kopie als GDTF-type bij, en geeft export → import hetzelfde plan.
"""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from . import gdtf as gdtflib
from . import ofl_gdtf
from . import patch as patchlib
from . import positie as positielib
from .library import Fixture, load_library

MAX_SCENE_BYTES = 50 * 1024 * 1024
MAX_GDTF_BYTES = 100 * 1024 * 1024
PATCHBAAR = {"Fixture", "SceneObject", "Truss", "Support", "VideoScreen", "Projector"}
_VAN_SHOWTOOLS = re.compile(r"^showtools-ofl-gdtf \d+: generated from OFL (?P<key>\S+)$")


@dataclass
class MvrImport:
    plan: dict
    meldingen: list[str] = field(default_factory=list)
    gdtf: dict[str, bytes] = field(default_factory=dict)       # archiefnaam → bytes (alleen gebruikte)
    fixtures: dict[str, Fixture] = field(default_factory=dict)  # archiefnaam → Fixture
    ofl: dict[str, str] = field(default_factory=dict)          # archiefnaam → OFL-key (GDTF van showtools)


def _ofl_terug(data: bytes, fx: Fixture, library_van) -> tuple[Fixture, dict] | None:
    """(OFL-fixture, {GDTF-mode: OFL-mode}) voor een GDTF van showtools, of None (zie de moduledoc)."""
    root = gdtflib.lees_zip_xml(data, "description.xml", naam=str(fx.source_file))
    sleutels = [m["key"] for r in root.iter("Revision") if (m := _VAN_SHOWTOOLS.match(r.get("Text") or ""))]
    if not sleutels:
        return None
    ofl = next((f for f in library_van() if f.key == sleutels[-1] and f.source_file.suffix == ".json"), None)
    if ofl is None:
        return None
    try:
        terug = {g: o for o, g in ofl_gdtf.maak_gdtf(ofl).modes.items()}
    except (ValueError, OSError):
        return None
    ofl_modes = {m.name: m for m in ofl.modes}
    for m in fx.modes:   # andere OFL-data dan bij de export: dan het GDTF zelf houden
        o = ofl_modes.get(terug.get(m.name, ""))
        if o is None or o.footprint != m.footprint:
            return None
    return ofl, terug


def adres(waarde: str) -> tuple[int, int] | None:
    """(universe, adres) uit een MVR-adres, of None bij 0 (niet gepatcht)."""
    tekst = (waarde or "").strip()
    try:
        if "." in tekst:
            universe, slot = (int(x) for x in tekst.split(".", 1))
        else:
            absoluut = int(tekst)
            if absoluut == 0:
                return None
            universe, slot = (absoluut - 1) // 512 + 1, (absoluut - 1) % 512 + 1
    except ValueError:
        raise ValueError(f"invalid MVR address '{tekst}'") from None
    if universe < 1 or not 1 <= slot <= 512:
        raise ValueError(f"invalid MVR address '{tekst}'")
    return universe, slot


def _adressen(obj) -> list[tuple[int, tuple[int, int]]]:
    """De gepatchte adressen van een MVR-fixture, [(break, (universe, adres))], zonder adres 0.

    ValueError bij een adres of break die er niet een kan zijn; mvr_naar_plan meldt die fixture dan
    en slaat hem over (één ongeldig adres brak de hele import af).
    """
    ruw = []
    for a in obj.iterfind("Addresses/Address"):
        try:
            brk = int(a.get("break", "0"))
        except ValueError:
            raise ValueError(f"invalid break '{a.get('break')}'") from None
        ruw.append((brk, a.text or ""))
    gepatcht = [(brk, adres(waarde)) for brk, waarde in sorted(ruw, key=lambda x: x[0])]
    return [(brk, ua) for brk, ua in gepatcht if ua is not None]


def _objecten(childlist, uit: list, ouder, meldingen: list[str]) -> None:
    """Patchbare objecten met hun matrix in de zaal (of None), ook genest.

    `ouder` is het stelsel van de ouder in de zaal, of None als dat onbekend is (een kapotte
    Matrix hogerop). Een ouder zonder Matrix telt als identiteit, zoals libMVRgdtf en pymvr
    rekenen; alleen een eigen Matrix geeft een fixture een positie, zodat import en export
    elkaar heen en terug gelijk laten.
    """
    for kind in childlist:
        eigen, stelsel = _matrix(kind, ouder, meldingen)
        if kind.tag in PATCHBAAR and kind.find("Addresses") is not None:
            uit.append((kind, eigen))
        genest = kind.find("ChildList")
        if genest is not None:
            _objecten(genest, uit, stelsel, meldingen)


def _matrix(el, ouder, meldingen: list[str]) -> tuple:
    """(eigen matrix in de zaal of None, stelsel voor de kinderen) van een scène-object of laag."""
    m_el = el.find("Matrix")
    if m_el is None:
        return None, ouder
    lokaal = positielib.lees_matrix(m_el.text)
    if lokaal is None:
        wie = (el.get("name") or "").strip() or el.get("uuid") or el.tag
        meldingen.append(f"{wie}: Matrix '{(m_el.text or '').strip()[:60]}' is not an MVR matrix;"
                         " positions inside it are unknown")
        return None, None
    if ouder is None:
        return None, None
    wereld = positielib.samenstellen(ouder, lokaal)
    return wereld, wereld


def mvr_naar_plan(pad: Path, plan_naam: str, library: list[Fixture] | None = None) -> MvrImport:
    root = gdtflib.lees_zip_xml(pad, "GeneralSceneDescription.xml", MAX_SCENE_BYTES)
    if root.tag != "GeneralSceneDescription":
        raise ValueError(f"{Path(pad).name}: root is <{root.tag}>, not GeneralSceneDescription")
    objecten: list = []
    meldingen: list[str] = []
    zaal = positielib.IDENTITEIT + ((0.0, 0.0, 0.0),)
    for laag in root.iter("Layer"):
        _, stelsel = _matrix(laag, zaal, meldingen)
        childlist = laag.find("ChildList")
        if childlist is not None:
            _objecten(childlist, objecten, stelsel, meldingen)

    uit = MvrImport(plan=patchlib.new_plan(plan_naam), meldingen=meldingen)
    terug_naar: dict = {}         # archiefnaam → (OFL-fixture, {GDTF-mode: OFL-mode})

    def library_van() -> list[Fixture]:   # pas laden als er een GDTF van showtools in zit
        nonlocal library
        if library is None:
            library = load_library()
        return library

    with zipfile.ZipFile(pad) as z:
        leden = {info.filename: info for info in z.infolist()}

        def gdtf_voor(spec: str) -> tuple[str, Fixture] | None:
            for kandidaat in (spec, f"{spec}.gdtf"):
                if kandidaat in uit.fixtures:
                    return kandidaat, uit.fixtures[kandidaat]
                info = leden.get(kandidaat)
                if info is None:
                    continue
                if info.file_size > MAX_GDTF_BYTES:
                    raise ValueError(f"{kandidaat}: {info.file_size} bytes unpacked (max {MAX_GDTF_BYTES})")
                data = z.read(info)
                uit.fixtures[kandidaat] = gdtflib.lees_gdtf(data, naam=kandidaat)
                terug = _ofl_terug(data, uit.fixtures[kandidaat], library_van)
                if terug is not None:
                    terug_naar[kandidaat] = terug
                    uit.ofl[kandidaat] = terug[0].key
                else:
                    uit.gdtf[kandidaat] = data
                return kandidaat, uit.fixtures[kandidaat]
            return None

        for obj, wereld in objecten:
            fid = (obj.findtext("FixtureID") or "").strip()
            naam = (obj.get("name") or "").strip()
            label = fid or naam or obj.get("uuid") or "?"
            # In meldingen beide, want het label (FixtureID) zegt een mens weinig zonder naam.
            wie = f"{fid} ({naam})" if fid and naam and naam != fid else label
            spec = (obj.findtext("GDTFSpec") or "").strip()
            mode_naam = (obj.findtext("GDTFMode") or "").strip()
            try:
                gepatcht = _adressen(obj)
            except ValueError as fout:
                uit.meldingen.append(f"{wie}: {fout}; not patched")
                continue
            if not gepatcht:
                uit.meldingen.append(f"{wie}: not patched in the MVR (no address, or address 0)")
                continue
            if not spec:
                uit.meldingen.append(f"{wie}: no GDTFSpec; not patched (footprint unknown)")
                continue
            gevonden = gdtf_voor(spec)
            if gevonden is None:
                uit.meldingen.append(f"{wie}: GDTF '{spec}' is not in the archive; not patched (footprint unknown)")
                continue
            kandidaat, fx = gevonden
            modes = [m for m in fx.modes if m.name == mode_naam]
            if not modes:
                modes = sorted((m for m in fx.modes if m.name.startswith(f"{mode_naam} (break ")),
                               key=lambda m: int(m.name.rsplit(" ", 1)[1].rstrip(")")))
            if not modes:
                uit.meldingen.append(f"{wie}: mode '{mode_naam}' does not exist in {fx.name}; not patched")
                continue
            if len(gepatcht) > len(modes):
                uit.meldingen.append(f"{wie}: {len(gepatcht)} addresses for {len(modes)} break(s); the rest is ignored")
            ofl, ofl_mode = terug_naar.get(kandidaat, (None, {}))
            for i, ((_, (universe, slot)), m) in enumerate(zip(gepatcht, modes), start=1):
                if slot + m.footprint - 1 > patchlib.DMX_SIZE:
                    uit.meldingen.append(f"{wie}: address {universe}.{slot} + {m.footprint} channels does not fit in the universe")
                    continue
                entry = {
                    "label": label if len(modes) == 1 else f"{label} · break {i}",
                    "fixture": ofl.key if ofl else fx.key,
                    "mode": ofl_mode[m.name] if ofl else m.name,
                    "address": slot,
                    "footprint": m.footprint,
                }
                if wereld is not None:
                    entry.update(positielib.naar_plan(wereld))
                uit.plan["universes"].setdefault(str(universe), []).append(entry)

    for universe, entries in sorted(uit.plan["universes"].items(), key=lambda x: int(x[0])):
        for a, b in patchlib.overlaps(entries):
            uit.meldingen.append(f"overlap in universe {universe}: {a} ↔ {b} (as it is in the MVR)")
    return uit
