#!/usr/bin/env python3
"""Mutatietoets voor het GDTF uit OFL-data (lib/ofl_gdtf.py) en wat export en import ermee doen.

Elke mutatie moet minstens één test laten falen. Werkt op een wegwerpkopie van de werkboom
(argument 1, standaard st-mut-ofl-gdtf in de tijdelijke map), nooit op de repo zelf. Argument 2
(optioneel): de repo; standaard de repo waar dit script in staat.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KOPIE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "st-mut-ofl-gdtf"
REPO = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
MARKER = ".mutatiekopie"
TESTS = ["tests.test_ofl_gdtf", "tests.test_export"]
OG, EX, MV, CLI = "lib/ofl_gdtf.py", "lib/export.py", "lib/mvr.py", "showtools.py"

MUTATIES = [
    # Het GDTF zelf.
    ("fine bytes not in the same DMXChannel", OG,
     "            while i in per_byte:\n                offsets.append(per_byte[i][0])\n                i += 1\n",
     "            offsets.append(per_byte[0][0])\n            i = 1\n"),
    ("gap at the end without NoFeature", OG, "        if max(gedekt | {0}) < len(slots):", "        if False:"),
    ("Geometry_Attribute not unique", OG, 'return not al if not modes or "*" in al else not (al & modes)',
     "return True"),
    ("unique across all modes instead of per mode", OG,
     'return not al if not modes or "*" in al else not (al & modes)', "return not al"),
    ("MainAttribute not defined", OG, "        if hoofd:\n            wachtrij.append((hoofd, _inst(hoofd, nummer)))\n",
     ""),
    ("Annex C not applied", OG, '    t = re.sub(r"\\s+", " ", _TOEGESTAAN.sub("_", t)).strip()',
     '    t = re.sub(r"\\s+", " ", t).strip()'),
    ("file name not safe on Windows", OG, '"-", f"{naam(fabrikant)}@{naam(fx.name)}@showtools-ofl.gdtf")',
     '"-", "") + f"{naam(fabrikant)}@{naam(fx.name)}@showtools-ofl.gdtf"'),
    ("pixel pitch without the size of the pixel", OG, "stap = [m + t if m + t > 0 else 0.05 for m, t in zip(",
     "stap = [t if t > 0 else 0.05 for m, t in zip("),
    ("name from the channel name ignored", OG, "            for patroon, sjabloon in NAAMREGELS:\n",
     "            for patroon, sjabloon in ():\n"),
    ("Revision without the OFL key", OG, 'Text=f"{GENERATOR}: generated from OFL {fx.key}"', 'Text=f"{GENERATOR}"'),
    # De export.
    ("export: generated GDTF not in the zip", EX, "                    bronnen[g.bestandsnaam] = g.data\n", ""),
    ("export: existing GDTF with the same name replaced", EX, " or g.bestandsnaam in vast:", ":"),
    ("export: a GDTF that fails breaks the export", EX, "except (ValueError, OSError) as fout:",
     "except KeyError as fout:"),
    ("export: mode without a GDTF mode still gets a GDTFSpec", EX,
     'if isinstance(g, ofl_gdtf.GemaaktGdtf) and groep["mode"] in g.modes:', "if isinstance(g, ofl_gdtf.GemaaktGdtf):"),
    ("export: generated GDTF twice under the same name", EX, "                if fx.key not in meegestuurd:",
     "                if True:"),
    ("CLI: --no-gdtf ignored", CLI, "gdtf_maken=not args.geen_gdtf)", "gdtf_maken=True)"),
    # De import van een MVR met een GDTF van showtools.
    ("import: GDTF made by showtools not recognized", MV, '    sleutels = [m["key"] for r in root.iter("Revision")',
     '    sleutels = [] and [m["key"] for r in root.iter("Revision")'),
    ("import: a different footprint still mapped back", MV,
     "        if o is None or o.footprint != m.footprint:\n            return None\n", ""),
    ("import: recognized GDTF still installed", MV, "                else:\n                    uit.gdtf[kandidaat] = data\n",
     "                uit.gdtf[kandidaat] = data\n"),
]


def draai() -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "unittest", *TESTS], cwd=KOPIE, capture_output=True,
                          encoding="utf-8", errors="replace")


def main() -> int:
    if KOPIE.exists():
        if not (KOPIE / MARKER).exists():  # nooit een map wissen die deze toets niet zelf maakte
            print(f"{KOPIE} already exists and is not a mutation copy: choose another directory", file=sys.stderr)
            return 2
        shutil.rmtree(KOPIE)
    shutil.copytree(REPO, KOPIE, ignore=shutil.ignore_patterns(".git", "data", "plannen", "plans", "__pycache__", ".bronnen"))
    (KOPIE / MARKER).write_text("throwaway copy of a mutation test\n", encoding="utf-8")
    (KOPIE / "data").symlink_to(REPO / "data")
    basis = draai()
    print("baseline:", "green" if basis.returncode == 0 else "RED", basis.stderr.strip().splitlines()[-1])
    if basis.returncode:
        print(basis.stderr[-3000:])
        return 1
    gemist = 0
    for naam, bestand, oud, nieuw in MUTATIES:
        pad = KOPIE / bestand
        tekst = pad.read_text(encoding="utf-8")
        if tekst.count(oud) != 1:
            print(f"  ?? {naam}: pattern found {tekst.count(oud)}×")
            gemist += 1
            continue
        pad.write_text(tekst.replace(oud, nieuw), encoding="utf-8")
        r = draai()
        pad.write_text(tekst, encoding="utf-8")
        regel = r.stderr.strip().splitlines()[-1]
        status = "caught" if r.returncode else "MISSED"
        gemist += r.returncode == 0
        print(f"  {status:8} {naam} — {regel}")
    print(f"{len(MUTATIES) - gemist}/{len(MUTATIES)} caught")
    shutil.rmtree(KOPIE)
    return 1 if gemist else 0


if __name__ == "__main__":
    sys.exit(main())
