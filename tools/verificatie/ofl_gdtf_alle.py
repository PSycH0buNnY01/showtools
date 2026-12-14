#!/usr/bin/env python3
"""Toets het GDTF dat showtools maakt (lib/ofl_gdtf.py) voor elke OFL-fixture in de library.

Per fixture: het GDTF maken (twee keer: dezelfde bytes), teruglezen met lib/gdtf.py (elke OFL-mode
met dezelfde footprint), de regels die het XSD niet ziet (Geometry_Attribute uniek per mode, elk
MainAttribute gedefinieerd, ChannelSets oplopend, DMX-waarden die in de resolutie passen) en het
officiële gdtf.xsd (mvrdevelopment/tools @e199c6e, via haal-bronnen.sh; nodig: xmllint). Daarna
nog een keer alles in een tweede proces met een andere PYTHONHASHSEED: dezelfde bytes.

Nodig: de volledige OFL-set (python3 showtools.py fetch) en .bronnen/ (haal-bronnen.sh).
Laatst groen: 13 okt 2026, 647 fixtures (641 uit de OFL-set en 6 voorbeelden), 2867 modes.

    python3 tools/verificatie/ofl_gdtf_alle.py
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
XSD = Path(os.environ.get("SHOWTOOLS_BRONNEN") or REPO / ".bronnen") / "gdtf-spec" / "gdtf.xsd"
sys.path.insert(0, str(REPO))

from lib import gdtf as gdtflib  # noqa: E402
from lib import ofl_gdtf  # noqa: E402
from lib.library import load_library  # noqa: E402


def ofl_fixtures() -> list:
    """Elke fixture uit een OFL-bestand: de volledige set plus de voorbeeldfixtures."""
    return [fx for fx in load_library() if fx.source_file.suffix == ".json"]


def vingerafdrukken() -> dict:
    """key → sha256 van het gemaakte GDTF (of de fout)."""
    uit = {}
    for fx in ofl_fixtures():
        try:
            uit[fx.key] = hashlib.sha256(ofl_gdtf.maak_gdtf(fx).data).hexdigest()
        except ValueError as e:
            uit[fx.key] = f"ValueError: {e}"
    return uit


def semantiek(fx, root: ET.Element) -> list:
    """De regels uit de spec die het XSD niet controleert."""
    fouten = []
    ft = root.find("FixtureType")
    attrs = {a.get("Name") for a in ft.iter("Attribute")}
    for a in ft.iter("Attribute"):
        if a.get("MainAttribute") and a.get("MainAttribute") not in attrs:
            fouten.append(f"{fx.key}: MainAttribute {a.get('MainAttribute')} is missing")
    for mode in ft.iter("DMXMode"):
        gezien = Counter()
        for ch in mode.iter("DMXChannel"):
            lc = ch.find("LogicalChannel")
            gezien[(ch.get("Geometry"), lc.get("Attribute"))] += 1
            if lc.get("Attribute") not in attrs:
                fouten.append(f"{fx.key}/{mode.get('Name')}: attribute {lc.get('Attribute')} is not defined")
            bytes_ = len(ch.get("Offset").split(","))
            for cf in lc.findall("ChannelFunction"):
                vanaf = [int(s.get("DMXFrom").split("/")[0]) for s in cf.findall("ChannelSet")]
                if vanaf != sorted(vanaf):
                    fouten.append(f"{fx.key}/{mode.get('Name')}/{cf.get('Name')}: ChannelSets not ascending")
                waarden = [cf.get("Default"), cf.get("DMXFrom")] + [s.get("DMXFrom") for s in cf.findall("ChannelSet")]
                for w in waarden:
                    getal, n = w.split("/")
                    if int(n) != bytes_ or int(getal) > 256 ** bytes_ - 1:
                        fouten.append(f"{fx.key}/{mode.get('Name')}/{cf.get('Name')}: {w} does not fit in {bytes_} byte(s)")
        fouten += [f"{fx.key}/{mode.get('Name')}: {geo}_{attr} {n}x" for (geo, attr), n in gezien.items() if n > 1]
    return fouten


def main() -> int:
    if "--fingerprints" in sys.argv or "--vingerafdrukken" in sys.argv:   # het tweede proces (oude naam werkt nog)
        print(json.dumps(vingerafdrukken()))
        return 0
    if not XSD.is_file():
        print(f"no {XSD}: run tools/verificatie/haal-bronnen.sh first", file=sys.stderr)
        return 2
    if shutil.which("xmllint") is None:
        print("xmllint is missing", file=sys.stderr)
        return 2
    t0 = time.time()
    fixtures = ofl_fixtures()
    if len(fixtures) < 100:
        print(f"only {len(fixtures)} OFL fixtures: fetch the full set first (python3 showtools.py fetch)",
              file=sys.stderr)
        return 2
    fouten: list = []
    xml_map = Path(tempfile.mkdtemp(prefix="st-ofl-gdtf-"))
    paden, modes = [], 0
    for fx in fixtures:
        try:
            g = ofl_gdtf.maak_gdtf(fx)
        except ValueError as e:
            fouten.append(f"MAKE {fx.key}: {e}")
            continue
        if g.data != ofl_gdtf.maak_gdtf(fx).data:
            fouten.append(f"NOT DETERMINISTIC {fx.key}")
        try:
            terug = gdtflib.lees_gdtf(g.data, naam=g.bestandsnaam)
        except ValueError as e:
            fouten.append(f"READ {fx.key}: {e}")
            continue
        per_naam = {m.name: m.footprint for m in terug.modes}
        for m in fx.modes:
            modes += 1
            if per_naam.get(g.modes[m.name]) != m.footprint:
                fouten.append(f"FOOTPRINT {fx.key} / {m.name}: OFL {m.footprint}, GDTF {per_naam.get(g.modes[m.name])}")
        with zipfile.ZipFile(io.BytesIO(g.data)) as z:
            xml = z.read("description.xml")
        fouten += semantiek(fx, ET.fromstring(xml))   # eigen bytes, net gemaakt: geen DTD of entiteiten
        pad = xml_map / (fx.key.replace("/", "@") + ".xml")
        pad.write_bytes(xml)
        paden.append(pad)

    xsd_fouten = []
    for i in range(0, len(paden), 100):
        r = subprocess.run(["xmllint", "--noout", "--schema", str(XSD), *map(str, paden[i:i + 100])],
                           capture_output=True, encoding="utf-8", errors="replace")
        xsd_fouten += [regel for regel in r.stderr.splitlines() if not regel.endswith(" validates")]
        geldig = sum(regel.endswith(" validates") for regel in r.stderr.splitlines())
        if geldig != len(paden[i:i + 100]):
            xsd_fouten.append(f"block {i // 100 + 1}: {geldig} of {len(paden[i:i + 100])} valid")
    shutil.rmtree(xml_map)

    hier = vingerafdrukken()
    r = subprocess.run([sys.executable, __file__, "--fingerprints"], capture_output=True, encoding="utf-8",
                       env={**os.environ, "PYTHONHASHSEED": "4242" if os.environ.get("PYTHONHASHSEED") != "4242" else "7"})
    daar = json.loads(r.stdout) if r.returncode == 0 else {}
    anders = sorted(k for k in hier if hier[k] != daar.get(k))
    fouten += [f"OTHER BYTES IN SECOND PROCESS {k}" for k in anders[:20]]

    for regel in (fouten + xsd_fouten)[:40]:
        print(" ", regel)
    print(json.dumps({"fixtures": len(fixtures), "modes": modes, "gdtf_created": len(paden), "xsd_valid": len(paden) - len(
        [r for r in xsd_fouten if not r.startswith("block ")]), "errors": len(fouten), "xsd_errors": len(xsd_fouten),
        "second_process_equal": len(hier) - len(anders), "seconds": round(time.time() - t0, 1)}))
    return 0 if not fouten and not xsd_fouten else 1


if __name__ == "__main__":
    sys.exit(main())
