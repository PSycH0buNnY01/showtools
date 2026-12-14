#!/usr/bin/env python3
"""Mutatietoets voor de posities: elke mutatie moet minstens één test laten falen.

Werkt op een wegwerpkopie van de werkboom (argument 1, standaard st-mut-posities in de tijdelijke map),
nooit op de repo zelf. Argument 2 (optioneel): de repo; standaard de repo waar dit script in staat.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KOPIE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "st-mut-posities"
REPO = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
MARKER = ".mutatiekopie"
TESTS = ["tests.test_posities", "tests.test_web_patch"]

MUTATIES = [
    ("composed in the wrong order (parent × child)", "lib/positie.py",
     "assen = tuple(_rij_maal(kind[i], ouder) for i in range(3))\n    oorsprong = tuple(a + b for a, b in zip(_rij_maal(kind[3], ouder), ouder[3]))",
     "assen = tuple(_rij_maal(ouder[i], kind) for i in range(3))\n    oorsprong = tuple(a + b for a, b in zip(_rij_maal(ouder[3], kind), kind[3]))"),
    ("row times matrix transposed", "lib/positie.py",
     "rij[0] * m[0][k] + rij[1] * m[1][k] + rij[2] * m[2][k]",
     "rij[0] * m[k][0] + rij[1] * m[k][1] + rij[2] * m[k][2]"),
    ("export in meters instead of mm", "lib/positie.py",
     "(tuple(float(x) * 1000 for x in positie),)", "(tuple(float(x) for x in positie),)"),
    ("import in mm instead of meters", "lib/positie.py",
     "round(x / 1000, 9)", "round(x, 9)"),
    ("matrix text transposed", "lib/positie.py",
     'for x in rij) + "}" for rij in m)', 'for x in rij) + "}" for rij in (tuple(zip(*m[:3])) + (m[3],)))'),
    ("orientation not passed to the export", "lib/export.py",
     "positielib.uit_plan(*plek)", "positielib.uit_plan(plek[0])"),
    ("layer Matrix ignored", "lib/mvr.py",
     "_, stelsel = _matrix(laag, zaal, meldingen)", "stelsel = zaal"),
    ("invalid parent Matrix guessed as identity", "lib/mvr.py",
     '                         " positions inside it are unknown")\n        return None, None',
     '                         " positions inside it are unknown")\n        return None, ouder'),
    ("setting a position changes only one break", "lib/patch.py",
     "    if groep is None:\n        regels = [entries[i]]", "    if True:\n        regels = [entries[i]]"),
    ("clearing keeps the orientation", "lib/patch.py",
     '            e.pop("orientation", None)\n', ""),
    ("step not multiplied", "lib/patch.py",
     "positielib.afronden(p + i * s)", "positielib.afronden(p + s)"),
    ("no warning for a mix with and without position", "lib/export.py",
     "if zonder_positie and len(zonder_positie) < len(groepen):", "if False:"),
    ("breaks at different positions not refused", "lib/export.py",
     "    if len(gezien) > 1:\n", "    if False:\n"),
    ("inf allowed in a matrix", "lib/positie.py",
     "if not all(math.isfinite(x) for rij in rijen for x in rij):", "if False:"),
    ("CLI export does not print the warnings", "showtools.py",
     '            for melding in uit.meldingen:\n                print(f"  warning: {melding}")\n            if uit.gemaakt:',
     "            if uit.gemaakt:"),
    ("web: step ignored", "web/server.py",
     'positie=_xyz(body, "position"), stap=_xyz(body, "step"),', 'positie=_xyz(body, "position"),'),
    # De parser van een Matrix-tekst.
    ("the old ambiguous pattern back (ReDoS)", "lib/positie.py",
     "    groepen = _VIER_GROEPEN.fullmatch(schoon)\n",
     r'''    if not re.fullmatch(r"(?:\{%s,%s,%s\}){4}" % ((r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?",) * 3), schoon):
        return None
    groepen = _VIER_GROEPEN.fullmatch(schoon)
'''),
    ("numbers in a group not checked", "lib/positie.py",
     "if len(delen) != 3 or not all(_GETAL.fullmatch(d) for d in delen):", "if len(delen) != 3:"),
    ("whitespace inside a number removed (1 0 becomes 10)", "lib/positie.py",
     r'''    schoon = "".join(deel.strip() for deel in re.split(r"([{},])", tekst or ""))''',
     r'''    schoon = re.sub(r"\s+", "", tekst or "")'''),
    ("Unicode digits allowed (the XSD says [0-9])", "lib/positie.py",
     ", re.ASCII)", ")"),
    # Bestandsfouten in de CLI.
    ("load_plan accepts JSON that is not an object", "lib/patch.py",
     "    if not isinstance(plan, dict):\n        raise ValueError(", "    if False:\n        raise ValueError("),
    ("CLI does not catch file errors (traceback)", "showtools.py",
     "    if args.fn in (cmd_patch, cmd_cue):", "    if False:"),
]
TESTS.append("tests.test_showtools")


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
