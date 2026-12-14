#!/usr/bin/env python3
"""fetch_data.py — haalt de volledige Open Fixture Library-dataset binnen.

Strategieën (in volgorde):
  1. git clone --depth 1 van de OFL-GitHub-repo (snelst, makkelijk bij te werken)
  2. zip-download van open-fixture-library.org

Resultaat: data/ofl/fixtures/<fabrikant>/<fixture>.json
Zonder internet blijft showtools werken op de meegeleverde data/samples.
"""
from __future__ import annotations

import argparse
import io
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "data" / "ofl"
REPO = "https://github.com/OpenLightingProject/open-fixture-library.git"
ZIP_URL = "https://open-fixture-library.org/download.ofl"


def via_git() -> bool:
    if shutil.which("git") is None:
        return False
    tmp = ROOT / "data" / "_ofl_clone"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", REPO, str(tmp)],
            check=True, capture_output=True, timeout=600,
        )
        subprocess.run(
            ["git", "-C", str(tmp), "sparse-checkout", "set", "fixtures"],
            check=True, capture_output=True, timeout=600,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        print(f"git route failed: {exc}", file=sys.stderr)
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    gekloond = tmp / "fixtures"
    if not gekloond.is_dir():
        print("git route failed: no 'fixtures' directory in the clone", file=sys.stderr)
        shutil.rmtree(tmp, ignore_errors=True)
        return False
    DEST.mkdir(parents=True, exist_ok=True)
    nieuw = DEST / "_fixtures_nieuw"
    shutil.rmtree(nieuw, ignore_errors=True)
    shutil.move(str(gekloond), str(nieuw))
    shutil.rmtree(tmp, ignore_errors=True)
    return _vervang(nieuw, DEST / "fixtures")


def via_zip() -> bool:
    try:
        print(f"downloading: {ZIP_URL} ...")
        with urllib.request.urlopen(ZIP_URL, timeout=300) as resp:
            payload = resp.read()
        zf = zipfile.ZipFile(io.BytesIO(payload))
    except Exception as exc:  # noqa: BLE001
        print(f"zip route failed: {exc}", file=sys.stderr)
        return False
    nieuw = DEST / "_fixtures_nieuw"
    shutil.rmtree(nieuw, ignore_errors=True)
    nieuw.mkdir(parents=True)
    try:
        for name in zf.namelist():
            if name.endswith(".json"):
                _veilig_uitpakken(zf, name, nieuw)
    except Exception as exc:  # noqa: BLE001 — een kapot archief (CRC, afgebroken download)
        print(f"zip route failed while extracting: {exc}; the existing set stays in place", file=sys.stderr)
        shutil.rmtree(nieuw, ignore_errors=True)
        return False
    return _vervang(nieuw, DEST / "fixtures")


def _vervang(nieuw: Path, target: Path) -> bool:
    """Zet de nieuwe set op de plek van de oude, maar alleen als er fixtures in zitten.

    Eerst alles binnen, dan pas wisselen. Vroeger werd de oude set vooraf gewist: een download
    met een kapot bestand liet een halve set achter, een download zonder fixtures een lege.
    """
    if not any(p.parent != nieuw for p in nieuw.rglob("*.json")):
        print("no fixture files in the download; the existing set stays in place", file=sys.stderr)
        shutil.rmtree(nieuw, ignore_errors=True)
        return False
    oud = target.with_name(target.name + "_oud")
    shutil.rmtree(oud, ignore_errors=True)
    if target.exists():
        target.rename(oud)
    nieuw.rename(target)
    shutil.rmtree(oud, ignore_errors=True)
    return True


def _veilig_uitpakken(zf: zipfile.ZipFile, name: str, target: Path) -> bool:
    """Schrijf één zip-entry weg, maar alleen als hij binnen `target` blijft.

    Zonder deze controle is dit een zip-slip: de padnamen komen ongefilterd uit
    het archief. `../`-stappen klimmen uit de doelmap, en een absoluut pad is nog
    erger — `Path("data") / Path("/etc/x.json")` levert in pathlib gewoon
    `/etc/x.json` op, want een absoluut rechterdeel wint. Een kwaadaardig archief
    kon zo elk `.json`-pad op de schijf overschrijven.
    """
    basis = target.resolve()
    bestemming = (target / name).resolve()
    if basis not in bestemming.parents:
        print(f"skipped — path points outside the target directory: {name}", file=sys.stderr)
        return False
    bestemming.parent.mkdir(parents=True, exist_ok=True)
    bestemming.write_bytes(zf.read(name))
    return True


def _argumenten(argv: list[str]) -> argparse.Namespace:
    """De opdrachtregel van `python3 fetch_data.py`: nog geen opties, maar --help start geen download."""
    p = argparse.ArgumentParser(
        prog="fetch_data.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description=("Download the full Open Fixture Library data set to data/ofl/fixtures:\n"
                     "with a shallow git clone of the OFL repository, or else as a zip from\n"
                     "open-fixture-library.org. The existing set is only replaced once the new\n"
                     "one contains fixture files. Without arguments the download starts.\n"
                     "The same as: showtools.py fetch"),
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Haal de set binnen. `argv` alleen als script (zie onder); `showtools.py fetch` geeft niets mee."""
    if argv is not None:
        _argumenten(argv)
    if via_git() or via_zip():
        n = sum(1 for _ in (DEST / "fixtures").rglob("*.json"))
        print(f"done: {n} fixture files in {DEST / 'fixtures'}")
        return 0
    print(
        "Both download routes failed. Run this on a machine with open internet access,\n"
        "or clone https://github.com/OpenLightingProject/open-fixture-library yourself and\n"
        "copy its 'fixtures' directory to data/ofl/fixtures.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
