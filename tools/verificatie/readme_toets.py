#!/usr/bin/env python3
"""Draait elk commando dat de README met zijn uitvoer laat zien, en vergelijkt regel voor regel.

De README toont uitvoer in ```text-blokken. Een regel die met "$ " begint is een commando; wat volgt
is wat het programma afdrukte. Een regel "…" staat voor nul of meer weggelaten regels. Een blok
zonder "$ " is de uitvoer van het laatste commando in het ```bash-blok erboven (de regel onder
"Try it").

De commando's lopen in de volgorde van de README, in een wegwerpkopie van de repository in de
tijdelijke map: het plan uit het ene blok is het plan in het volgende. De repository zelf blijft
onaangeroerd.

Nodig: de OFL-set (`showtools.py fetch`). De README noemt de datum van de set waarmee zijn uitvoer
gemaakt is. Met een nieuwere set kunnen aantallen anders zijn; dat is dan wat deze toets meldt.

  python3 tools/verificatie/readme_toets.py [README.md]

Exit 0 als elk commando afdrukt wat de README laat zien, 1 bij een verschil, 2 zonder OFL-set of zonder
het opgegeven bestand. `--help` zegt hetzelfde in het kort.
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BLOK = re.compile(r"```(text|bash)\n(.*?)```", re.S)
EIGEN_BESTANDEN = ("*.json", "*.mvr", "*.csv", "*.html")   # plannen en exports in de hoofdmap (.gitignore)


def commandos(readme):
    """[(commando, verwachte regels)] in de volgorde van de README."""
    uit, bash = [], None
    for soort, inhoud in BLOK.findall(readme):
        regels = inhoud.rstrip("\n").split("\n")
        if soort == "bash":
            bash = regels
        elif regels[0].startswith("$ "):
            for regel in regels:
                if regel.startswith("$ "):
                    uit.append((regel[2:], []))
                else:
                    uit[-1][1].append(regel)
        elif bash:
            uit.append((bash[-1].split("&&")[-1].strip(), regels))
    return uit


def past(verwacht, echt):
    """True als `echt` is wat `verwacht` zegt; een regel '…' in `verwacht` staat voor nul of meer regels."""
    echt = [r.rstrip() for r in echt]
    plekken = {0}                       # hoeveel regels van `echt` er tot hier verbruikt kunnen zijn
    for regel in (r.rstrip() for r in verwacht):
        if regel.strip() == "…":
            plekken = set(range(min(plekken), len(echt) + 1)) if plekken else set()
        else:
            plekken = {i + 1 for i in plekken if i < len(echt) and echt[i] == regel}
    return len(echt) in plekken


def draai(commando, map_):
    """De regels die het commando afdrukt, stdout en stderr door elkaar zoals in een terminal; None als
    het geen showtools-commando is."""
    delen = shlex.split(commando)
    if delen[:2] != ["python3", "showtools.py"]:
        return None
    r = subprocess.run([sys.executable, "-u"] + delen[1:], cwd=str(map_), stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, encoding="utf-8", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return r.stdout.splitlines()


def main(argv):
    if len(argv) > 1 and argv[1] in ("-h", "--help"):   # werd als bestandsnaam gelezen: een traceback
        print("usage: python3 tools/verificatie/readme_toets.py [README.md]")
        print("Runs every command that the README shows with its output, in a throwaway copy of the")
        print("repository, and compares what it prints. Exit 0: all equal. 1: a difference.")
        print("2: the OFL data set or the file is missing.")
        return 0
    readme = Path(argv[1]) if len(argv) > 1 else REPO / "README.md"
    if not readme.is_file():
        print(f"file not found: {readme}")
        return 2
    if not (REPO / "data" / "ofl" / "fixtures").is_dir():
        print("the OFL data set is missing: run 'python3 showtools.py fetch' first")
        return 2
    werk = Path(tempfile.mkdtemp(prefix="showtools-readme-"))
    try:
        kopie = werk / "showtools"
        shutil.copytree(REPO, kopie, ignore=shutil.ignore_patterns(".git", ".bronnen", "__pycache__"))
        for patroon in EIGEN_BESTANDEN:
            for eigen in kopie.glob(patroon):
                eigen.unlink()
        stappen = commandos(readme.read_text(encoding="utf-8"))
        gelijk = 0
        for commando, verwacht in stappen:
            echt = draai(commando, kopie)
            if echt is not None and past(verwacht, echt):
                gelijk += 1
                print("equal      " + commando)
                continue
            print("DIFFERENT  " + commando)
            if echt is None:
                print("    not a showtools command: not run")
                continue
            for regel in verwacht:
                print("    README: " + regel)
            for regel in echt:
                print("    now   : " + regel)
        print(f"{gelijk}/{len(stappen)} commands print what the README shows")
        return 0 if stappen and gelijk == len(stappen) else 1
    finally:
        shutil.rmtree(werk, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
