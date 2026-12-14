#!/usr/bin/env python3
"""Alle objecten die de showtools-traversal verzamelt (ook ongepatcht), tegen een onafhankelijk orakel.

Aanvulling op echt_mvr.py, dat alleen gepatchte regels vergelijkt. Hier per object (op uuid) de
wereldmatrix uit lib/mvr.py (_objecten/_matrix) naast een orakel dat de spec met de hand volgt:
4x4 met laatste kolom (0,0,0,1), kind × ouder, ontbrekende Matrix = identiteit. Positie én assen.
Bestanden: de test-MVR's van pymvr (MIT, @9bbcabc), in .bronnen/ (haal-bronnen.sh).
"""
import os
import re
import sys
import xml.etree.ElementTree as ET  # alleen de bestanden uit .bronnen/, met vaste sha256
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from lib import mvr, positie  # noqa: E402

# Orakel-parser: los van lib/positie.py; alleen voor deze vertrouwde bestanden.
GETAL = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")
IDENT = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0], [0.0, 0.0, 0.0]]


def m_lees(tekst):
    g = [float(x) for x in GETAL.findall(tekst or "")]
    assert len(g) == 12, tekst
    return [g[0:3], g[3:6], g[6:9], g[9:12]]


def m_maal(kind, ouder):
    K = [r + [0.0] for r in kind[:3]] + [kind[3] + [1.0]]
    O = [r + [0.0] for r in ouder[:3]] + [ouder[3] + [1.0]]
    R = [[sum(K[i][k] * O[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
    return [R[i][:3] for i in range(4)]


def orakel(root):
    """uuid → wereldmatrix, voor elk object met een eigen Matrix."""
    uit = {}

    def loop(childlist, stelsel):
        for kind in childlist:
            eigen = kind.find("Matrix")
            nieuw = m_maal(m_lees(eigen.text), stelsel) if eigen is not None else stelsel
            if eigen is not None:
                uit[kind.get("uuid")] = nieuw
            sub = kind.find("ChildList")
            if sub is not None:
                loop(sub, nieuw)

    for laag in root.iter("Layer"):
        lm = laag.find("Matrix")
        stelsel = m_lees(lm.text) if lm is not None else IDENT
        sub = laag.find("ChildList")
        if sub is not None:
            loop(sub, stelsel)
    return uit


def showtools(root):
    """uuid → wereldmatrix zoals lib/mvr.py hem uitrekent (None = geen eigen Matrix)."""
    objecten, meldingen = [], []
    zaal = positie.IDENTITEIT + ((0.0, 0.0, 0.0),)
    for laag in root.iter("Layer"):
        _, stelsel = mvr._matrix(laag, zaal, meldingen)
        sub = laag.find("ChildList")
        if sub is not None:
            mvr._objecten(sub, objecten, stelsel, meldingen)
    return {obj.get("uuid"): wereld for obj, wereld in objecten}, meldingen


def main():
    map_ = Path(os.environ.get("SHOWTOOLS_BRONNEN") or REPO / ".bronnen") / "mvr-spec"
    totaal = goed = 0
    for naam in ("basic_fixture.mvr", "scene_objects.mvr", "capture_demo_show.mvr"):
        root = ET.fromstring(zipfile.ZipFile(map_ / naam).read("GeneralSceneDescription.xml"))
        verwacht = orakel(root)
        gekregen, meldingen = showtools(root)
        n = g = 0
        for uuid, wereld in gekregen.items():
            n += 1
            o = verwacht.get(uuid)
            if wereld is None and o is None:
                g += 1
                continue
            if wereld is None or o is None:
                print(f"   MISMATCH {naam} {uuid}: showtools {wereld} — oracle {o}")
                continue
            if all(abs(a - b) < 1e-6 for r1, r2 in zip(wereld, o) for a, b in zip(r1, r2)):
                g += 1
            else:
                print(f"   MISMATCH {naam} {uuid}: showtools {wereld} — oracle {o}")
        print(f"== {naam}: {g}/{n} objects equal (position and axes), {len(meldingen)} matrix warnings")
        totaal += n
        goed += g
    print(f"{goed}/{totaal} objects equal to the oracle")
    return 0 if goed == totaal else 1


if __name__ == "__main__":
    sys.exit(main())
