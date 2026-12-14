"""gdtf.py — GDTF-fixturetypes (.gdtf, DIN SPEC 15800) inlezen als showtools-Fixture.

Een .gdtf is een zip met description.xml. Bron voor de regels hieronder: de GDTF 1.2-spec
(github.com/mvrdevelopment/spec) en hoe de referentie-library libMVRgdtf de footprint telt.

Footprint per DMXMode en per DMXBreak:
  * een DMXChannel bezet de slots uit `Offset` ("1" = 8-bit, "1,2" = 16-bit coarse/fine);
    zonder Offset, of met "None" of "", is hij virtueel en bezet hij niets;
  * loop de geometrieboom af vanaf `DMXMode@Geometry`; een `GeometryReference` telt de
    kanalen van de hele gerefereerde boom opnieuw, op `Offset + Break@DMXOffset − 1`;
    `DMXBreak="Overwrite"` neemt de laatste `Break` van de reference;
  * footprint = het hoogste bezette slot; gaten tellen mee als None (zoals OFL-null-slots).
Een mode met meer dan één break wordt één showtools-mode per break ("<mode> (break n)"):
elke break krijgt een eigen DMX-adres.

Kanaalnamen: het `Attribute` van de eerste LogicalChannel ("Dimmer", "Pan"); via een
reference met de instantienaam ervoor ("Pixel 2 ColorAdd_G"); extra slots krijgen
" fine", " ultra", " uber".

Fysiek: GDTF-defaults (25°, 10.000 lm, 1000 W) zijn geen meetwaarden. Alleen expliciete
attributen worden overgenomen; wat ontbreekt blijft weg.

Veiligheid: XML met DOCTYPE of ENTITY wordt geweigerd (entity-expansie), en de uitgepakte
grootte wordt begrensd vóór het lezen (zipbommen).
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .library import Fixture, Mode

MAX_XML_BYTES = 20 * 1024 * 1024
GEOMETRIE = {"Geometry", "Axis", "FilterBeam", "FilterColor", "FilterGobo", "FilterShaper", "Beam",
             "MediaServerLayer", "MediaServerCamera", "MediaServerMaster", "Display",
             "GeometryReference", "Laser", "WiringObject", "Inventory", "Structure", "Support", "Magnet"}
_EXTRA_SLOT = ["", " fine", " ultra", " uber"]
# Terugvallers voor een GDTF zonder fabrikant of met een naam zonder letters of cijfers. Vóór 0.4.0
# waren ze Nederlands ("Onbekend", slug "onbekend"); de key van toen blijft een oude key van de fixture
# (Fixture.oude_keys), zodat een plan of een geïnstalleerd bestand met die key hem nog vindt.
ONBEKEND, ONBEKEND_OUD = "Unknown", "Onbekend"


def slug(tekst: str, reserve: str = ONBEKEND.lower()) -> str:
    return re.sub(r"[^a-z0-9]+", "-", tekst.lower()).strip("-") or reserve


def gdtf_key(fabrikant: str | None, naam: str) -> str:
    """De key van een GDTF-fixture: "<fabrikant>/<naam>.gdtf", als slug."""
    return f"{slug(fabrikant or ONBEKEND)}/{slug(naam)}.gdtf"


def oude_gdtf_key(fabrikant: str | None, naam: str) -> str:
    """De key die dezelfde fixture vóór 0.4.0 kreeg, met de Nederlandse terugvallers."""
    oud = ONBEKEND_OUD.lower()
    return f"{slug(fabrikant or ONBEKEND_OUD, oud)}/{slug(naam, oud)}.gdtf"


def lees_zip_xml(bron: Path | bytes, lid: str, max_bytes: int = MAX_XML_BYTES,
                 naam: str | None = None) -> ET.Element:
    """Lees en parse één XML-bestand uit een zip, veilig begrensd."""
    label = naam or (Path(bron).name if not isinstance(bron, bytes) else "archive")
    try:
        with zipfile.ZipFile(io.BytesIO(bron) if isinstance(bron, bytes) else bron) as z:
            try:
                info = z.getinfo(lid)
            except KeyError:
                raise ValueError(f"{label}: no {lid} in the archive") from None
            if info.file_size > max_bytes:
                raise ValueError(f"{label}: {lid} is {info.file_size} bytes unpacked (max {max_bytes})")
            with z.open(info) as f:
                data = f.read(max_bytes + 1)
    except zipfile.BadZipFile:
        raise ValueError(f"{label}: not a valid zip archive") from None
    if len(data) > max_bytes:
        raise ValueError(f"{label}: {lid} is larger than {max_bytes} bytes")
    if re.search(rb"<!\s*(doctype|entity)", data, re.IGNORECASE):
        raise ValueError(f"{label}: {lid} contains a DOCTYPE or ENTITY; refused")
    try:
        return ET.fromstring(data)
    except ET.ParseError as e:
        raise ValueError(f"{label}: {lid} is not valid XML ({e})") from None


def _offsets(kanaal: ET.Element) -> list[int]:
    waarde = (kanaal.get("Offset") or "").strip()
    if waarde in ("", "None"):
        return []
    return [int(x) for x in waarde.split(",")]


def _dmx_offset(brk: ET.Element) -> int:
    """DMXAddress: een absoluut getal of "universe.adres"."""
    waarde = (brk.get("DMXOffset") or "1").strip()
    if "." in waarde:
        universe, adres = waarde.split(".", 1)
        return (int(universe) - 1) * 512 + int(adres)
    return int(waarde)


def _getal(waarde: str | None) -> float | None:
    try:
        return float(waarde) if waarde not in (None, "") else None
    except ValueError:
        return None


def mode_slots(tops: dict[str, ET.Element], dmx_mode: ET.Element) -> dict[int, dict[int, str]]:
    """{break: {slot: kanaalnaam}} voor één DMXMode (zie de moduledoc)."""
    mode_naam = dmx_mode.get("Name", "?")
    root_naam = dmx_mode.get("Geometry")
    root = tops.get(root_naam)
    if root is None:
        if len(tops) != 1:
            raise ValueError(f"mode {mode_naam}: geometry '{root_naam}' does not exist")
        root = next(iter(tops.values()))  # zoals pygdtf: de enige top-geometrie
        root_naam = root.get("Name")
    kanalen = []
    blok = dmx_mode.find("DMXChannels")
    for kanaal in (blok if blok is not None else []):
        if kanaal.tag != "DMXChannel":
            continue
        offs = _offsets(kanaal)
        if not offs:
            continue  # virtueel kanaal: geen DMX-slot
        logisch = kanaal.find("LogicalChannel")
        attribuut = (logisch.get("Attribute") if logisch is not None else None) or "NoFeature"
        kanalen.append((kanaal.get("Geometry") or root_naam, kanaal.get("DMXBreak", "1"), offs, attribuut))

    uit: dict[int, dict[int, str]] = {}

    def zet(brk, offs, verschuiving, label):
        slots = uit.setdefault(int(brk), {})
        for i, o in enumerate(offs):
            slot = o + verschuiving
            if slot in slots:
                raise ValueError(f"mode {mode_naam}: channel clash on slot {slot} (break {brk}): "
                                 f"{slots[slot]} and {label}")
            slots[slot] = label + (_EXTRA_SLOT[i] if i < len(_EXTRA_SLOT) else f" {i}")

    def loop(node):
        naam = node.get("Name")
        for geo, brk, offs, attribuut in kanalen:
            if geo == naam and brk != "Overwrite":
                zet(brk, offs, 0, attribuut)
        if node.tag == "GeometryReference":
            doel = tops.get(node.get("Geometry"))
            if doel is None:
                raise ValueError(f"GeometryReference {naam}: geometry '{node.get('Geometry')}' does not exist")
            subboom = {x.get("Name") for x in doel.iter() if x.tag in GEOMETRIE}
            breaks = [b for b in node if b.tag == "Break"]
            for geo, brk, offs, attribuut in kanalen:
                if geo not in subboom:
                    continue
                if brk == "Overwrite":
                    if not breaks:
                        raise ValueError(f"GeometryReference {naam}: no Break for an Overwrite channel")
                    b, effectief = breaks[-1], breaks[-1].get("DMXBreak", "1")
                else:
                    b = next((x for x in breaks if int(x.get("DMXBreak", "1")) == int(brk)), None)
                    effectief = brk
                    if b is None:  # nooit gokken: een ontbrekende Break is een fout in het bestand
                        raise ValueError(f"GeometryReference {naam}: no Break for DMXBreak {brk}")
                zet(effectief, offs, _dmx_offset(b) - 1, f"{naam} {attribuut}")
        for kind in node:
            if kind.tag in GEOMETRIE:
                loop(kind)

    loop(root)
    return uit


def _fysiek(ft: ET.Element) -> dict:
    physical: dict = {}
    gewicht = ft.find("PhysicalDescriptions/Properties/Weight")
    if gewicht is not None and _getal(gewicht.get("Value")):
        physical["weight"] = _getal(gewicht.get("Value"))
    verbruik = [_getal(w.get("ElectricalPayLoad")) for w in ft.iter("WiringObject")
                if w.get("ComponentType") == "Consumer"]
    verbruik = [v for v in verbruik if v]
    beams = list(ft.iter("Beam"))
    beam = beams[0] if beams else None
    if verbruik:
        physical["power"] = sum(verbruik)
    elif beam is not None and _getal(beam.get("PowerConsumption")):
        physical["power"] = _getal(beam.get("PowerConsumption"))
    # PhysicalFrom 0 en PhysicalTo 1 zijn de standaardwaarden van GDTF: een zoom die niet is ingevuld.
    # Die werd een bundel van 0–1°, ook in de throw-tabel.
    zoom = next((f for f in ft.iter("ChannelFunction") if f.get("Attribute") == "Zoom"
                 and _getal(f.get("PhysicalFrom")) is not None and _getal(f.get("PhysicalTo")) is not None
                 and (_getal(f.get("PhysicalFrom")), _getal(f.get("PhysicalTo"))) != (0, 1)), None)
    if zoom is not None:
        physical["lens"] = {"degreesMinMax": sorted([_getal(zoom.get("PhysicalFrom")), _getal(zoom.get("PhysicalTo"))])}
    elif beam is not None and _getal(beam.get("BeamAngle")):
        hoek = _getal(beam.get("BeamAngle"))
        physical["lens"] = {"degreesMinMax": [hoek, hoek]}
    if beam is not None and _getal(beam.get("LuminousFlux")):
        physical.setdefault("bulb", {})["lumens"] = _getal(beam.get("LuminousFlux"))
    if beam is not None and _getal(beam.get("ColorTemperature")):
        physical.setdefault("bulb", {})["colorTemperature"] = _getal(beam.get("ColorTemperature"))
    return physical


def lees_gdtf(bron: Path | bytes, naam: str | None = None, max_bytes: int = MAX_XML_BYTES) -> Fixture:
    """Een .gdtf-bestand (pad of bytes) als Fixture; ValueError bij een ongeldig of onveilig bestand."""
    root = lees_zip_xml(bron, "description.xml", max_bytes, naam)
    ft = root.find("FixtureType")
    if ft is None:
        raise ValueError(f"{naam or bron}: no FixtureType in description.xml")
    fixture_naam = ft.get("Name") or ft.get("LongName") or "?"
    fabrikant = ft.get("Manufacturer") or ONBEKEND
    geometrieen = ft.find("Geometries")
    tops = {g.get("Name"): g for g in (geometrieen if geometrieen is not None else []) if g.tag in GEOMETRIE}
    modes = []
    blok = ft.find("DMXModes")
    for dmx_mode in (blok if blok is not None else []):
        if dmx_mode.tag != "DMXMode":
            continue
        mode_naam = dmx_mode.get("Name", "?")
        per_break = mode_slots(tops, dmx_mode)
        for brk in sorted(per_break):
            slots = per_break[brk]
            naam_mode = mode_naam if len(per_break) == 1 else f"{mode_naam} (break {brk})"
            modes.append(Mode(name=naam_mode, short_name=naam_mode,
                              channels=[slots.get(s) for s in range(1, max(slots) + 1)]))
    beweegt = geometrieen is not None and any(g.tag == "Axis" for g in geometrieen.iter())
    key = gdtf_key(ft.get("Manufacturer"), fixture_naam)
    oud = oude_gdtf_key(ft.get("Manufacturer"), fixture_naam)
    return Fixture(
        key=key,
        manufacturer=fabrikant,
        name=fixture_naam,
        categories=(["Moving Head"] if beweegt else []) + ["GDTF"],
        modes=modes,
        physical=_fysiek(ft),
        source_file=Path(naam) if naam else (Path(bron) if not isinstance(bron, bytes) else Path("archief.gdtf")),
        oude_keys=[oud] if oud != key else [],
    )
