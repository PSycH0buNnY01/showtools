"""export.py — een showtools-patchplan naar een lichttafel.

Uitgezocht met bronnen:
  * grandMA3 heeft één officiële externe patch-import: MVR (sinds 1.0; vanaf 2.4 via
    Show Creator → Partial Show Read → MVR). Die schrijven we: MVR 1.6, adressen als geheel
    getal (U−1)·512+A (de XSD kent geen "2.1"), stabiele uuid5's (MA3 matcht op fixture-ID,
    dan GUID, dan naam), FixtureID + UnitNumber. Geïmporteerde GDTF's gaan mee in de zip (de
    spec eist dat). Een OFL-fixture heeft geen GDTF; daarvoor maakt lib/ofl_gdtf.py er een uit
    de OFL-data, dat ook meegaat. Getoetst in grandMA3 onPC 2.5.1.0 (8 en 11 okt 2026,
    tools/tafeltoets.py): zonder GDTF komt zo'n fixture binnen als "1 MISSING", met positie maar
    zonder patch, en moest hij in de Prepare-stap een type krijgen. Met `gdtf_maken=False` gaan
    OFL-fixtures weer zonder GDTFSpec mee (de spec staat dat toe); de export noemt ze dan apart.
  * grandMA2 kent een layer-XML, maar MA heeft het schema nooit gepubliceerd en het
    fixturetype moet al in de show staan, met een nummer dat per show verschilt. Hog OS 5
    heeft geen gedocumenteerde patch-import. Voor beide schrijven we daarom geen XML, maar
    een patchsheet met de commandoregel uit hun eigen handleiding:
      grandMA2: `Assign Dmx 2.101 At Fixture 5`
      Hog:      `Fixture 1 @ 4/17`
    De fixtures moeten op de tafel al bestaan, met het juiste type en ID.

Fixtures met meer DMX-breaks (GDTF): in het plan één regel per break. In de MVR wordt dat
weer één fixture met een adres per break; lezers koppelen die adressen op volgorde aan de
breaks (BlenderDMX, onze import), dus een plan waarin een break ontbreekt wordt gemeld.
grandMA2 nummert breaks vanaf 1 (`/break=1` is "the first break of fixture 2"), dus elke
regel van zo'n fixture krijgt `/break=n`. Hog maakt bij een tweede `Fixture 1 @ …` een extra
patchpunt met dezelfde data, niet het tweede deel; de Hog-sheet geeft voor zulke fixtures
daarom geen commandoregel maar een aanwijzing.

Fixture-ID's: een patchregel mag een eigen `fid` hebben; de rest wordt doorlopend genummerd
vanaf `eerste_id`, in volgorde van universe en adres. Een dubbel ID is een fout.

Posities: een regel met `position` (meter) krijgt een <Matrix> in de MVR, met de stand
uit `orientation` (lib/positie.py, MVR 1.6 "Node Definition: Matrix"). Zonder positie geen
Matrix; staan er in één plan fixtures met en zonder positie, dan meldt de export dat.
"""
from __future__ import annotations

import csv
import io
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from . import ofl_gdtf
from . import positie as positielib
from .library import Fixture, load_library, op_key
from .patch import csv_cel, weiger_verouderd

VERSIE = "0.4.0"
# Vaste namespace, zodat dezelfde fixture in hetzelfde plan bij elke export dezelfde uuid krijgt.
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/PSycH0buNnY01/showtools")
_MODE_BREAK = re.compile(r"^(?P<basis>.*) \(break (?P<n>\d+)\)$")
_LABEL_BREAK = re.compile(r"^(?P<basis>.*) · break \d+$")
TAFELS = ("ma2", "hog")
HOG_MEERDELIG = ("fixture with more than one DMX break: patch each part in the Fixture Patch window;"
                 " another 'Fixture {fid} @ …' makes an extra patch point with the same data")


@dataclass
class MvrExport:
    pad: Path | None          # None als er naar een bestandsobject is geschreven
    fixtures: int
    gdtf: list[str] = field(default_factory=list)          # ingebedde GDTF-bestanden (ook de gemaakte)
    gemaakt: list[str] = field(default_factory=list)       # GDTF's die showtools uit OFL-data maakte
    zonder_gdtf: list[str] = field(default_factory=list)   # "label (key, mode)" zonder GDTF
    meldingen: list[str] = field(default_factory=list)


def _groepeer(plan: dict, library: list[Fixture]) -> list[dict]:
    """Patchregels als tafelfixtures, in volgorde van universe en adres.

    Een GDTF-fixture met meer breaks staat in het plan als losse regels ("<label> · break n",
    mode "<mode> (break n)"), zoals de MVR-import ze maakt. Op de tafel is dat één fixture met
    meer adressen, dus die regels worden weer samengevoegd.

    Een regel waarvan de footprint niet meer klopt met de bibliotheek, gaat nooit naar de tafel: de
    tafel patcht de mode zoals hij nu is, en de adressen zijn met het oude getal berekend.
    """
    weiger_verouderd(plan, library)
    regels = sorted(((int(u), e["address"], e) for u, entries in plan["universes"].items() for e in entries),
                    key=lambda r: (r[0], r[1]))
    groepen: dict = {}
    volgorde: list[dict] = []
    for universe, adres, e in regels:
        m = _MODE_BREAK.match(e["mode"])
        meerdelig = bool(m) and e["fixture"].endswith(".gdtf")
        if meerdelig:
            lm = _LABEL_BREAK.match(e["label"])
            basis_label = lm["basis"] if lm else e["label"]
            sleutel, mode, brk = (e["fixture"], m["basis"], basis_label), m["basis"], int(m["n"])
        else:
            sleutel, mode, brk, basis_label = ("regel", id(e)), e["mode"], 1, e["label"]
        groep = groepen.get(sleutel)
        if groep is None:
            groep = {"label": basis_label, "fixture": e["fixture"], "mode": mode, "fid": None,
                     "meerdelig": meerdelig, "breaks": [], "ontbreekt": []}
            groepen[sleutel] = groep
            volgorde.append(groep)
        if any(b[0] == brk for b in groep["breaks"]):
            raise ValueError(f"{basis_label}: break {brk} of '{mode}' is in the plan twice")
        if e.get("fid") is not None:
            if groep["fid"] not in (None, e["fid"]):
                raise ValueError(f"{basis_label}: two fixture IDs ({groep['fid']} and {e['fid']}) for one fixture")
            groep["fid"] = e["fid"]
        groep["breaks"].append((brk, universe, adres, e))
    for groep in volgorde:
        groep["breaks"].sort(key=lambda b: b[0])
        if groep["meerdelig"]:
            fx = op_key(library, groep["fixture"])
            totaal = sum(1 for md in fx.modes if md.name.startswith(f"{groep['mode']} (break ")) if fx else 0
            aanwezig = {b[0] for b in groep["breaks"]}
            groep["ontbreekt"] = [n for n in range(1, totaal + 1) if n not in aanwezig]
    return volgorde


def _ontbreekt_tekst(groep: dict) -> str:
    breaks = ", ".join(f"break {n}" for n in groep["ontbreekt"])
    return f"{breaks} of '{groep['mode']}' is not in the plan"


def _nummer(groepen: list[dict], eerste_id: int) -> None:
    if isinstance(eerste_id, bool) or not isinstance(eerste_id, int) or eerste_id < 1:
        raise ValueError(f"first fixture ID must be a whole number ≥ 1, not {eerste_id!r}")
    bezet: set[int] = set()
    for groep in groepen:
        fid = groep["fid"]
        if fid is None:
            continue
        if isinstance(fid, bool) or not isinstance(fid, int) or fid < 1:
            raise ValueError(f"fixture ID of {groep['label']} must be a whole number ≥ 1, not {fid!r}")
        if fid in bezet:
            raise ValueError(f"fixture ID {fid} occurs twice")
        bezet.add(fid)
    volgende = eerste_id
    for groep in groepen:
        if groep["fid"] is None:
            while volgende in bezet:
                volgende += 1
            groep["fid"] = volgende
            bezet.add(volgende)


def _plek(groep: dict) -> tuple | None:
    """(position, orientation) van een tafelfixture, of None; de regels van één fixture moeten het eens zijn."""
    gezien = set()
    for _, _, _, e in groep["breaks"]:
        if e.get("position") is None:
            continue
        try:
            p = tuple(positielib.controleer_xyz(e["position"]))
            o = e.get("orientation")
            o = tuple(tuple(as_) for as_ in positielib.controleer_orientatie(o)) if o is not None else None
        except ValueError as fout:
            raise ValueError(f"{groep['label']}: {fout}") from None
        gezien.add((p, o))
    if len(gezien) > 1:
        raise ValueError(f"{groep['label']}: the breaks of this fixture are at different positions")
    return next(iter(gezien)) if gezien else None


def _scene(plan: dict, library: list[Fixture], eerste_id: int,
           gdtf_maken: bool = True) -> tuple[ET.Element, dict, MvrExport]:
    """De GeneralSceneDescription, de GDTF's die mee moeten (naam → pad of bytes) en de meldingen."""
    groepen = _groepeer(plan, library)
    _nummer(groepen, eerste_id)
    plan_naam = plan.get("name") or "showtools"
    labels = [g["label"] for g in groepen]

    root = ET.Element("GeneralSceneDescription", verMajor="1", verMinor="6",
                      provider="showtools", providerVersion=VERSIE)
    lagen = ET.SubElement(ET.SubElement(root, "Scene"), "Layers")
    laag = ET.SubElement(lagen, "Layer", uuid=str(uuid.uuid5(NAMESPACE, f"{plan_naam}/layer")), name=plan_naam)
    childlist = ET.SubElement(laag, "ChildList")

    uit = MvrExport(pad=None, fixtures=len(groepen))
    bronnen: dict = {}
    gemaakt: dict = {}            # fixture-key → GemaaktGdtf, of de fout als het niet kon
    meegestuurd: set = set()      # fixture-keys waarvan het gemaakte GDTF al in de zip zit
    # De namen van de bestaande GDTF's in dit plan: een gemaakt GDTF mag er geen vervangen.
    vast = {fx.source_file.name for fx in (op_key(library, g["fixture"]) for g in groepen)
            if fx is not None and fx.source_file.suffix == ".gdtf"}
    zonder_positie: list[str] = []
    for groep in groepen:
        # Uniek per plan; bij een dubbel label telt het fixture-ID mee.
        sleutel = groep["label"] if labels.count(groep["label"]) == 1 else f"{groep['label']}#{groep['fid']}"
        el = ET.SubElement(childlist, "Fixture", uuid=str(uuid.uuid5(NAMESPACE, f"{plan_naam}/{sleutel}")),
                           name=groep["label"])
        plek = _plek(groep)
        if plek is None:
            zonder_positie.append(groep["label"])
        else:
            ET.SubElement(el, "Matrix").text = positielib.matrix_tekst(positielib.uit_plan(*plek))
        fx = op_key(library, groep["fixture"])
        if fx is None:   # nooit een andere fixture kiezen die er op lijkt
            uit.meldingen.append(f"{groep['label']}: fixture '{groep['fixture']}' is not in the library;"
                                 " sent without a GDTF")
        if fx is not None and fx.source_file.suffix == ".gdtf" and fx.source_file.is_file():
            bronnen[fx.source_file.name] = fx.source_file
            ET.SubElement(el, "GDTFSpec").text = fx.source_file.name
            ET.SubElement(el, "GDTFMode").text = groep["mode"]
        elif fx is not None and gdtf_maken and fx.source_file.suffix == ".json":
            if fx.key not in gemaakt:
                try:
                    gemaakt[fx.key] = ofl_gdtf.maak_gdtf(fx)
                except (ValueError, OSError) as fout:
                    gemaakt[fx.key] = fout
                    uit.meldingen.append(f"{fx.key}: cannot make a GDTF ({fout}); sent without a GDTF")
            g = gemaakt[fx.key]
            if isinstance(g, ofl_gdtf.GemaaktGdtf) and groep["mode"] in g.modes:
                if fx.key not in meegestuurd:   # de eerste fixture van dit type: naam vastleggen, in de zip
                    if g.bestandsnaam in bronnen or g.bestandsnaam in vast:   # zelfde naam, ander type
                        extra = re.sub(r'[\\/:*?"<>|]', "-", ofl_gdtf.naam(fx.key))
                        g.bestandsnaam = g.bestandsnaam[:-5] + f"@{extra}.gdtf"
                    bronnen[g.bestandsnaam] = g.data
                    uit.gemaakt.append(g.bestandsnaam)
                    meegestuurd.add(fx.key)
                ET.SubElement(el, "GDTFSpec").text = g.bestandsnaam
                ET.SubElement(el, "GDTFMode").text = g.modes[groep["mode"]]
            else:   # geen GDTF, of een mode die de fixture niet (meer) heeft: niet gokken
                uit.zonder_gdtf.append(f"{groep['label']} ({groep['fixture']}, {groep['mode']})")
        else:
            uit.zonder_gdtf.append(f"{groep['label']} ({groep['fixture']}, {groep['mode']})")
        ET.SubElement(el, "FixtureID").text = str(groep["fid"])
        ET.SubElement(el, "FixtureIDNumeric").text = str(groep["fid"])
        ET.SubElement(el, "UnitNumber").text = "0"
        adressen = ET.SubElement(el, "Addresses")
        for brk, universe, adres, _ in groep["breaks"]:
            ET.SubElement(adressen, "Address", {"break": str(brk - 1)}).text = str((universe - 1) * 512 + adres)
        if groep["ontbreekt"]:
            uit.meldingen.append(f"{groep['label']}: {_ontbreekt_tekst(groep)}; readers link the addresses"
                                 " to the breaks in order, so this fixture comes in wrong")
    if zonder_positie and len(zonder_positie) < len(groepen):
        # Allemaal zonder positie is een gewone patch; een mix is bijna altijd een vergeten fixture.
        namen = ", ".join(zonder_positie[:5]) + (", …" if len(zonder_positie) > 5 else "")
        uit.meldingen.append(f"{len(zonder_positie)} of the {len(groepen)} fixtures have no position ({namen}):"
                             " they go into the MVR without a Matrix, and the MVR specification does not say"
                             " where a console places them")
    return root, bronnen, uit


def controleer(plan: dict, library: list[Fixture] | None = None, eerste_id: int = 1,
               gdtf_maken: bool = True) -> list[str]:
    """De meldingen die plan_naar_mvr zou geven, zonder iets te schrijven (ValueError als het niet kan)."""
    library = library if library is not None else load_library()
    return _scene(plan, library, eerste_id, gdtf_maken)[2].meldingen


def plan_naar_mvr(plan: dict, doel: Path | BinaryIO, library: list[Fixture] | None = None,
                  eerste_id: int = 1, gdtf_maken: bool = True) -> MvrExport:
    """Schrijf `plan` als MVR 1.6 naar `doel`, een pad of binair bestandsobject (zie de moduledoc)."""
    library = library if library is not None else load_library()
    root, bronnen, uit = _scene(plan, library, eerste_id, gdtf_maken)
    uit.pad = Path(doel) if isinstance(doel, (str, Path)) else None
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with zipfile.ZipFile(doel, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("GeneralSceneDescription.xml", xml)
        for naam in sorted(bronnen):
            bron = bronnen[naam]
            z.writestr(naam, bron if isinstance(bron, bytes) else bron.read_bytes())
    uit.gdtf = sorted(bronnen)
    return uit


def patchsheet(plan: dict, tafel: str, library: list[Fixture] | None = None, eerste_id: int = 1) -> str:
    """CSV met per adres het fixture-ID, de fixture en de commandoregel voor `tafel` (ma2 of hog)."""
    if tafel not in TAFELS:
        raise ValueError(f"unknown console '{tafel}': choose from {', '.join(TAFELS)}")
    library = library if library is not None else load_library()
    groepen = _groepeer(plan, library)
    _nummer(groepen, eerste_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["fixture_id", "label", "manufacturer", "model", "mode", "channels", "universe", "address",
                "command", "note"])
    for groep in groepen:
        fx = op_key(library, groep["fixture"])
        fid = groep["fid"]
        for brk, universe, adres, e in groep["breaks"]:
            let_op = [_ontbreekt_tekst(groep)] if groep["ontbreekt"] else []
            if fx is None:
                let_op.append("not in the library")
            if tafel == "ma2":
                commando = f"Assign Dmx {universe}.{adres} At Fixture {fid}" + (f" /break={brk}" if groep["meerdelig"] else "")
            elif groep["meerdelig"]:
                commando = ""
                let_op.insert(0, HOG_MEERDELIG.format(fid=fid))
            else:
                commando = f"Fixture {fid} @ {universe}/{adres}"
            w.writerow([fid, csv_cel(groep["label"]), csv_cel(fx.manufacturer if fx else ""),
                        csv_cel(fx.name if fx else groep["fixture"]), csv_cel(e["mode"]), e["footprint"],
                        universe, adres, commando, "; ".join(let_op)])
    return buf.getvalue()
