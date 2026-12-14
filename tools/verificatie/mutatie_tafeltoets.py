#!/usr/bin/env python3
"""Mutatietoets voor tools/tafeltoets.py: elke mutatie moet minstens één test laten falen.

Werkt op een wegwerpkopie van de werkboom (argument 1, standaard st-mut-tafeltoets in de tijdelijke
map), nooit op de repo zelf. Argument 2 (optioneel): de repo; standaard de repo waar dit script in staat.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KOPIE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "st-mut-tafeltoets"
REPO = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
MARKER = ".mutatiekopie"
TESTS = ["tests.test_tafeltoets"]
BESTAND = "tools/tafeltoets.py"

MUTATIES = [
    ("tolerance from 1 mm to 1 m", "TOL_MM = 1.0 ", "TOL_MM = 1000.0 "),
    ("address not compared", 'if adres != v["adres"]:', "if False:"),
    ("orientation not compared", "for a, b in zip(r1, r2)) > tol_as:", "for a, b in zip(r1, r2)) > 10:"),
    ("layer Matrix ignored", "return (positielib.samenstellen(ouder, lokaal) if ouder is not None else None), True",
     "return lokaal, True"),
    ("duplicate fixture ID guessed", "if len(kandidaten) == 1:", "if kandidaten:"),
    ("not waited until the export is complete", "if grootte > 0 and vorige.get(p) == grootte:", "if grootte > 0:"),
    ("own test file taken for the export", 'p.suffix.lower() == ".mvr" and p.name != TOETS_NAAM',
     'p.suffix.lower() == ".mvr"'),
    ("old export included", "if st.st_mtime >= sinds:", "if True:"),
    ("macOS 12 boundary moved", "if macos >= (12,):", "if macos >= (13,):"),
    ("memory requirement too strict", "geheugen >= 7.5", "geheugen >= 16"),
    ("missing fixture counts as passed",
     "            goed = False\n            regels.append(f\"✗ {v['naam']}: not back",
     "            regels.append(f\"✗ {v['naam']}: not back"),
    ("self-check of the test file off", "    if not goed or meldingen or len(scene) != len(TOETS):",
     "    if False:"),
    ("orientation not in the test file", '            entry["orientation"] = [list(rij) for rij in stand]',
     "            pass"),
    ("GPU requirement not checked", "(gpu >= 8, ", "(True, "),
    # 11 okt 2026: onPC starten mag niet blijven hangen, en '1 MISSING' krijgt een aanwijzing.
    ("open without a time limit", "if p.wait(timeout=wacht) == 0:", "if p.wait() == 0:"),
    ("hanging open not stopped", "            p.kill()\n", "            pass\n"),
    ("no launcher when open hangs", "    starter = _starter(app)\n", "    starter = None\n"),
    ("launcher not detached from the test", "stderr=leeg, start_new_session=True)", "stderr=leeg)"),
    ("second onPC next to a running one", "    if _draait(app, run):\n        return \"draait al\"\n", ""),
    ("hint for no type removed", '        regels.append(f"· {GEEN_TYPE}")', "        pass"),
    ("hint also with a type", 'all(not t["adressen"] and not t["gdtf"] for t in gekoppeld)',
     'all(not t["adressen"] for t in gekoppeld)'),
    ("Terminal app counts as onPC", 'if "grandma3" not in naam or "terminal" in naam:', 'if "grandma3" not in naam:'),
    # 13 okt 2026: het toetsbestand gaat met het GDTF dat showtools uit de OFL-data maakt.
    ("test file still without GDTF", "library=library, gdtf_maken=gdtf_maken)", "library=library, gdtf_maken=False)"),
    ("--no-gdtf ignored", "met_gdtf = not a.geen_gdtf", "met_gdtf = True"),
    ("steps without GDTF also with GDTF", "print(STAPPEN if met_gdtf else STAPPEN_ZONDER_GDTF)",
     "print(STAPPEN_ZONDER_GDTF)"),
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
    pad = KOPIE / BESTAND
    for naam, oud, nieuw in MUTATIES:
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
