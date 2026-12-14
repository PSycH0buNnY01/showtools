#!/usr/bin/env python3
"""Echte MVR's (pymvr-tests, MIT) door de showtools-import, met een onafhankelijk orakel.

Het orakel rekent de wereldpositie zelf uit, los van lib/positie.py: per fixture het pad van
lagen en groepen omhoog, matrices met de hand vermenigvuldigd volgens de spec
(punt · [u; v; w] + o, dus kind × ouder). Daarna vergelijken met wat de import in het plan zet.
"""
import os
import re
import sys
import xml.etree.ElementTree as ET  # alleen de bestanden uit .bronnen/, met vaste sha256
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from lib import mvr  # noqa: E402

GETAL = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def m_lees(tekst):
    g = [float(x) for x in GETAL.findall(tekst or "")]
    return [g[0:3], g[3:6], g[6:9], g[9:12]] if len(g) == 12 else None


def m_maal(kind, ouder):
    """kind × ouder in 4x4 met de laatste kolom (0,0,0,1)."""
    K = [r + [0.0] for r in kind[:3]] + [kind[3] + [1.0]]
    O = [r + [0.0] for r in ouder[:3]] + [ouder[3] + [1.0]]
    R = [[sum(K[i][k] * O[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
    return [R[i][:3] for i in range(4)]


IDENT = [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0], [0, 0, 0]]


def orakel(pad):
    root = ET.fromstring(zipfile.ZipFile(pad).read("GeneralSceneDescription.xml"))
    uit = {}

    def loop(el, stelsel):
        for kind in el:
            if kind.tag == "ChildList":
                loop(kind, stelsel)
                continue
            eigen = kind.find("Matrix")
            nieuw = m_maal(m_lees(eigen.text), stelsel) if eigen is not None else stelsel
            if kind.tag == "Fixture" and eigen is not None:
                fid = (kind.findtext("FixtureID") or "").strip() or kind.get("name")
                uit.setdefault(fid, []).append([x / 1000 for x in nieuw[3]])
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


def main():
    map_ = Path(os.environ.get("SHOWTOOLS_BRONNEN") or REPO / ".bronnen") / "mvr-spec"
    totaal = fout = 0
    for naam in ("basic_fixture.mvr", "scene_objects.mvr", "capture_demo_show.mvr"):
        pad = map_ / naam
        verwacht = orakel(pad)
        imp = mvr.mvr_naar_plan(pad, naam)
        regels = [e for lijst in imp.plan["universes"].values() for e in lijst]
        met = [e for e in regels if "position" in e]
        print(f"== {naam}: {len(regels)} patch entries, {len(met)} with position, "
              f"{sum(1 for e in regels if 'orientation' in e)} with orientation, {len(imp.meldingen)} warnings")
        for m in imp.meldingen[:3]:
            print("   warning:", m[:150])
        for e in met:
            label = e["label"].split(" · break ")[0]
            kandidaten = verwacht.get(label, [])
            totaal += 1
            if not any(all(abs(a - b) < 1e-6 for a, b in zip(e["position"], k)) for k in kandidaten):
                fout += 1
                print(f"   MISMATCH {e['label']}: import {e['position']} — oracle {kandidaten}")
        if met:
            e = met[0]
            print(f"   example {e['label']}: {e['position']} m, orientation {e.get('orientation')}")
    print(f"{totaal - fout}/{totaal} positions equal to the oracle")
    return 1 if fout else 0


if __name__ == "__main__":
    sys.exit(main())
