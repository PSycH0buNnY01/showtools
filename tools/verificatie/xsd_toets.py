#!/usr/bin/env python3
"""XSD-toets: showtools-export tegen de officiële mvr.xsd en gdtf.xsd (mvrdevelopment/tools @e199c6e).

De XSD's hebben geen licentie, dus ze gaan niet de repo in: haal-bronnen.sh zet ze in .bronnen/.
Vormen: OFL zonder positie, OFL met positie, GDTF met stand, meerdelige GDTF (twee breaks), een
Capture-stand en alle voorbeeldfixtures. Sinds 13 okt 2026 gaat bij een OFL-fixture een GDTF mee
dat showtools uit de OFL-data maakt (lib/ofl_gdtf.py); elk zo'n GDTF in de export gaat tegen
gdtf.xsd. Plus twee negatieve controles: een kapotte Matrix en een punt in een GDTF-naam moeten
worden afgekeurd. Alle 647 OFL-fixtures tegen gdtf.xsd: ofl_gdtf_alle.py.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BRONNEN = Path(os.environ.get("SHOWTOOLS_BRONNEN") or REPO / ".bronnen")
XSD = BRONNEN / "mvr-spec" / "mvr.xsd"
XSD_GDTF = BRONNEN / "gdtf-spec" / "gdtf.xsd"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from gdtf_maker import gdtf_bytes, gdtf_xml, kanaal, mode  # noqa: E402
from lib import export, library  # noqa: E402
from lib import patch as patchlib  # noqa: E402

tmp = Path(tempfile.mkdtemp(prefix="st-xsd-"))
GEO = '<Geometry Name="Body"><Axis Name="Yoke"><Beam Name="Beam"/></Axis></Geometry>'
(tmp / "data" / "gdtf").mkdir(parents=True)
(tmp / "data" / "gdtf" / "acme@test-spot.gdtf").write_bytes(gdtf_bytes(gdtf_xml(name="Test Spot", geometries=GEO, modes=mode(
    "Standard", "Body", kanaal("Body", "Dimmer", "1") + kanaal("Yoke", "Pan", "2,3")))))
(tmp / "data" / "gdtf" / "acme@scroller.gdtf").write_bytes(gdtf_bytes(gdtf_xml(name="Scroller", geometries=GEO, modes=mode(
    "Dubbel", "Body", kanaal("Body", "Dimmer", "1,2", dmx_break="1") + kanaal("Body", "Color1", "1", dmx_break="2")))))
library.DATA_DIRS = [REPO / "data" / "samples", tmp / "data" / "gdtf"]
lib = library.load_library()
gemaakt: dict = {}   # naam van een gemaakt GDTF in een export → zijn description.xml


def _xmllint(xsd: Path, pad: Path) -> tuple:
    r = subprocess.run(["xmllint", "--noout", "--schema", str(xsd), str(pad)],
                       capture_output=True, encoding="utf-8", errors="replace")
    return r.returncode == 0, r.stderr.strip().splitlines()[-1][:140]


def _uitslag(naam: str, goed: bool, regel: str, kapot: bool) -> bool:
    verwacht = not kapot
    print(f"{'ok  ' if goed == verwacht else 'FAIL'} {naam}: {'valid' if goed else 'rejected'}"
          f"{' (as expected)' if kapot and not goed else ''} — {regel}")
    return goed == verwacht


def valideer(naam: str, plan: dict, kapot: bool = False) -> bool:
    pad = tmp / f"{naam}.mvr"
    export.plan_naar_mvr(plan, pad, library=lib)
    with zipfile.ZipFile(pad) as z:
        xml = z.read("GeneralSceneDescription.xml").decode("utf-8")
        for lid in z.namelist():
            if lid.endswith("@showtools-ofl.gdtf"):
                with zipfile.ZipFile(io.BytesIO(z.read(lid))) as g:
                    gemaakt[lid] = g.read("description.xml").decode("utf-8")
    if kapot:
        xml = xml.replace("<Matrix>{", "<Matrix>{1,0}{", 1)
    (tmp / f"{naam}.xml").write_text(xml, encoding="utf-8")
    return _uitslag(naam, *_xmllint(XSD, tmp / f"{naam}.xml"), kapot)


def valideer_gdtf(naam: str, xml: str, kapot: bool = False) -> bool:
    if kapot:   # Annex C: een punt scheidt nodes, dus nooit in een naam
        xml = re.sub(r'(<Attribute Name="[^"]+)"', r'\1.1"', xml, count=1)
    pad = tmp / (re.sub(r"[^A-Za-z0-9@_-]", "_", naam) + ".xml")
    pad.write_text(xml, encoding="utf-8")
    return _uitslag(f"GDTF {naam}", *_xmllint(XSD_GDTF, pad), kapot)


plannen = {}
p = patchlib.new_plan("OFL without position")
patchlib.add_fixture(p, "samples/generic-spot", "16ch", count=2, library=lib)
plannen["ofl-without-position"] = p

p = patchlib.new_plan("OFL with position")
patchlib.add_fixture(p, "samples/generic-spot", "16ch", count=3, positie=[-1.5, 0, 6], stap=[1.5, 0, 0], library=lib)
plannen["ofl-with-position"] = p

p = patchlib.new_plan("GDTF with orientation")
patchlib.add_fixture(p, "acme/test-spot.gdtf", "Standard", count=2, positie=[0, -2.5, 6.25], library=lib)
p["universes"]["1"][1]["orientation"] = [[0.158127, -0.987419, 0], [0.987419, 0.158127, 0], [0, 0, 1]]
plannen["gdtf-with-orientation"] = p

p = patchlib.new_plan("Multi-part")
p["universes"]["1"] = [{"label": "106 · break 1", "fixture": "acme/scroller.gdtf", "mode": "Dubbel (break 1)",
                        "address": 20, "footprint": 2, "position": [1, 0, 5]}]
p["universes"]["2"] = [{"label": "106 · break 2", "fixture": "acme/scroller.gdtf", "mode": "Dubbel (break 2)",
                        "address": 88, "footprint": 1, "position": [1, 0, 5]}]
plannen["multi-part"] = p

# Een stand zoals Capture hem schrijft: piepkleine getallen (8.5e-08) die wij zonder exponent moeten
# schrijven, en -1.51e-07 dat op zes decimalen -0 wordt.
p = patchlib.new_plan("Capture orientation")
patchlib.add_fixture(p, "samples/generic-spot", "16ch", positie=[-6.67087305, -0.890867859, 5.5650166], library=lib)
p["universes"]["1"][0]["orientation"] = [[8.5e-08, -1.51e-07, 1.00000036], [1.5e-08, 1.0, 1.51e-07],
                                        [-1.00000095, 1.4e-08, 8.5e-08]]
plannen["capture-orientation"] = p

# Alle voorbeeldfixtures in één plan (elk in een eigen universe), zodat elk gemaakt GDTF van de
# voorbeelden langs gdtf.xsd gaat.
p = patchlib.new_plan("All samples")
for i, fx in enumerate(f for f in lib if f.key.startswith("samples/")):
    patchlib.add_fixture(p, fx.key, fx.modes[-1].name, universe=i + 1, library=lib)
plannen["all-samples"] = p

alles = [valideer(naam, plan) for naam, plan in plannen.items()]
alles.append(valideer("negative-check", plannen["ofl-with-position"], kapot=True))
alles += [valideer_gdtf(naam, xml) for naam, xml in sorted(gemaakt.items())]
if gemaakt:
    alles.append(valideer_gdtf("negative-check", gemaakt[min(gemaakt)], kapot=True))
else:
    print("FAIL no generated GDTF in the export")
    alles.append(False)
print(json.dumps({"checks": len(alles), "passed": sum(alles), "generated_gdtf": len(gemaakt)}))
shutil.rmtree(tmp)
sys.exit(0 if all(alles) else 1)
