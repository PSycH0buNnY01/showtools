#!/usr/bin/env python3
"""tafeltoets.py — de MVR-export van showtools toetsen in grandMA3 onPC, met één commando (macOS).

    python3 tools/tafeltoets.py                    alles, van systeemcheck tot uitslag
    python3 tools/tafeltoets.py --check PAD        alleen een export van onPC vergelijken (werkt overal)

Wat het doet:
  1. Kijkt of deze Mac voldoet aan de minimumeisen van MA voor onPC 2.5.
  2. Kijkt of onPC er staat. De installatie maakt ~/MALightingTechnology aan. Ontbreekt die map,
     dan toont het de installatiestappen en stopt het. Zelf installeert het niets: MA eist daarvoor
     beheerdersrechten, en het akkoord met de EULA is aan de gebruiker.
  3. Maakt het toetsbestand en zet het in ~/MALightingTechnology/gma3_library/mvr. Daarin zitten
     zes OFL-fixtures, vier op een rij op 6 m hoogte, één gedraaid in universe 2 en één zonder
     positie, met het GDTF dat showtools uit de OFL-data maakt (lib/ofl_gdtf.py). Met --no-gdtf
     gaan ze zonder GDTF, zoals op 8 en 11 okt 2026.
  4. Start onPC en toont de stappen: inlezen met Partial Show Read, terugschrijven met Patch → Export.
  5. Wacht op die export en vergelijkt per fixture adres, positie en stand met wat er heen ging.
     De uitslag komt ook in een tekstbestand, standaard op het bureaublad.

Bronnen (MA, grandMA3 2.5, opgehaald 8 okt 2026; help.malighting.com/grandMA3/2.5/HTML/…):
onpc_system_requirements, onpc_macos_installation, fm_folder_structure, sc_psr (MVR-import),
patch_mvr en patch (export), ft_import (Menu → Patch). Uitslagen: docs/TESTING.md.
"""
from __future__ import annotations

import argparse
import datetime
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from lib import export, mvr  # noqa: E402
from lib import gdtf as gdtflib  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib import positie as positielib  # noqa: E402
from lib.library import load_library  # noqa: E402
from lib.opties import Parser, markeer_alias  # noqa: E402

TOETS_NAAM = "showtools-console-test.mvr"
TERUG = "showtools-return"
UITSLAG_NAAM = "showtools-console-test-result.txt"
PLAN_NAAM = "showtools-console-test"
FIXTURE, MODE = "samples/generic-spot", "16-channel"
KWARTSLAG = ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))  # 90° om Z: x langs +y, y langs −x
# Label, fixture-ID, universe, adres, positie in meter (of None), stand (of None = recht).
TOETS = (
    ("Spot 1", 1, 1, 1, (-3.0, 0.0, 6.0), None),
    ("Spot 2", 2, 1, 17, (-1.0, 0.0, 6.0), None),
    ("Spot 3", 3, 1, 33, (1.0, 0.0, 6.0), None),
    ("Spot 4", 4, 1, 49, (3.0, 0.0, 6.0), None),
    ("Spot 5 rotated", 5, 2, 1, (0.0, 2.0, 4.0), KWARTSLAG),
    ("Spot 6 no position", 6, 2, 17, None, None),
)
TOL_MM = 1.0      # afronding in de export van een tafel; een fout in eenheid of as is veel groter
TOL_AS = 1e-3
DOWNLOADS = "https://www.malighting.com/downloads/products/grandma3/"
EISEN_BRON = "https://help.malighting.com/grandMA3/2.5/HTML/onpc_system_requirements.html"

INSTALLEREN = f"""   ✗ onPC is not installed yet: the folder ~/MALightingTechnology is missing (the installation creates it).

   You install it yourself (MA, "macOS Installation", grandMA3 2.5). macOS asks for your password,
   because MA requires administrator rights, and accepting the EULA is up to you. This command installs nothing.
     1. Open {DOWNLOADS}
        and click Software + Release Notes.
     2. Click "grandMA3 onPC Software for macOS" with the highest version number
        (on Oct 8, 2026: 2.5.1.0, a 767 MB zip).
     3. Read the EULA and click Accept and download.
     4. In Downloads, double-click the zip. Open the folder ma and double-click the .pkg.
     5. Continue, Continue, Agree, Install (your password), Close. Allow access to Downloads and
        choose Move to Trash. Does it say "Installation failed"? Put the folder ma on the Desktop and try
        again.

   Then run this command again."""

_STAPPEN_AD = f"""   On the first start macOS asks for access (Local Network, among others): allow it, says MA.
   Partial Show Read clears the programmer and cannot be undone: do not do this in a show you want to keep.
   a. Press Menu, tap Show Creator and then Partial Show Read (bottom left).
   b. Tap MVR (top right) and choose User (top right).
   c. On the left, choose {TOETS_NAAM[:-4]}. Leave Fixtures checked on the right and tap Select.
   d. If Rename Show File appears, tap Do Not Rename. (On Oct 11, 2026 it did not appear.)"""
TYPE_NAAM = "Generic Moving Head Spot 250"   # de naam van FIXTURE, en dus van zijn GDTF
STAP_E = f"""   e. Prepare: the Fixture Type column should show the type from the MVR, "{TYPE_NAAM}"
      (showtools made it from the OFL data). Do not choose anything, only look at what it shows: this
      command asks about it later. If it shows "1 MISSING" anyway, give them a type as with --no-gdtf (step e)."""
STAP_E_ZONDER_GDTF = """   e. Prepare: look on the left, in the Fixture Type column, at what onPC puts for these fixtures. This
      command asks about it later. Without GDTF it shows "1 MISSING", and onPC does not patch such a
      fixture. So give them a type: swipe in that column from Spot 1 to Spot 6 (the six cells turn blue)
      and press Enter. The window "Select fixture type to import from library" opens. Look for a type with
      at most 16 channels, for example "inno spot pro" (ADJ, Inno Spot Pro, Mode 0, 14 channels). Tap the
      manufacturer, the type and the mode, and tap Select. For addresses and positions the type does not matter."""
_STAPPEN_FG = f"""   f. Tap Use MVR Only (at the bottom), then Finish (bottom right), and OK in Patch Summary.
   g. Press Menu and tap Patch. Tap Export (at the bottom). Leave the internal drive selected (no USB stick),
      type {TERUG} at Name, choose MVR and Entire Patch, and tap Export. Or type on the command line
      Export Stage If Drive 1 /File '{TERUG}' /MVR
      That is the same command the Export button gives."""
STAPPEN = "\n".join((_STAPPEN_AD, STAP_E, _STAPPEN_FG))
STAPPEN_ZONDER_GDTF = "\n".join((_STAPPEN_AD, STAP_E_ZONDER_GDTF, _STAPPEN_FG))

GEEN_TYPE = ("No address came back and no type: onPC does not patch a fixture without a type (Prepare then"
             " shows '1 MISSING'). Give them a type in Prepare (step e) and export again.")
OPEN_WACHT = 20.0   # seconden; zo lang mag `open` duren voordat de starter in de app het overneemt

VRAAG = f"""
What did onPC show in Prepare under Fixture Type for these fixtures?
  1) the type from the MVR ({TYPE_NAAM})
  2) 1 MISSING
  3) an error message
  4) something else
Choose 1-4 (Enter = skip): """
VRAAG_ZONDER_GDTF = """
What did onPC show in Prepare under Fixture Type for these fixtures without GDTF?
  1) a type that onPC chose itself
  2) nothing (empty)
  3) an error message
  4) something else
Choose 1-4 (Enter = skip): """


# ---------------------------------------------------------------- deze Mac

def _versie(tekst) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(tekst or "")))


def laatste_onpc(macos: tuple) -> str | None:
    """De hoogste onPC-versie voor een macOS ouder dan 14 (Sonoma), of None als 2.5 kan (MA, 2.5)."""
    if macos >= (14,):
        return None
    if macos >= (12,):
        return "2.4.2.2"
    if macos >= (10, 15):
        return "2.1.1.5"
    if macos >= (10, 13):
        return "1.8.8.2"
    return "none"


def toets_eisen(g: dict) -> list:
    """(ok, regel) per eis van MA; ok is None als de waarde onbekend is."""
    r = []
    macos = g.get("macos")
    if not macos:
        r.append((None, "macOS: unknown (MA: 14 Sonoma or newer)"))
    else:
        oud = laatste_onpc(_versie(macos))
        if oud is None:
            r.append((True, f"macOS {macos} (MA: 14 Sonoma or newer)"))
        else:
            r.append((False, f"macOS {macos} is too old for onPC 2.5 (MA: 14 Sonoma or newer); this Mac can run"
                             f" onPC {oud} at most"))
    chip, machine = g.get("chip") or "Apple chip", g.get("machine")
    if machine == "arm64":
        cpu, gpu = g.get("cpu_kernen"), g.get("gpu_kernen")
        r.append((None, f"{chip}: CPU cores unknown (MA: at least 8)") if cpu is None else
                 (cpu >= 8, f"{chip}, {cpu} CPU cores (MA: Apple M1 or newer with at least 8)"))
        r.append((None, "GPU: cores unknown (MA: at least 8)") if gpu is None else
                 (gpu >= 8, f"GPU {gpu} cores (MA: at least 8)"))
    elif machine:
        r.append((None, f"{g.get('chip') or machine}: MA requires a 6th generation Intel Core or newer with"
                        " at least 4 cores; this command does not check that"))
    else:
        r.append((None, "processor: unknown (MA: Apple M1 or newer with at least 8 CPU and 8 GPU cores)"))
    geheugen, vrij, scherm = g.get("geheugen_gb"), g.get("vrij_gb"), g.get("scherm")
    r.append((None, "memory: unknown (MA: at least 8 GB, 16 recommended)") if geheugen is None else
             (geheugen >= 7.5, f"{geheugen:.0f} GB memory (MA: at least 8, 16 recommended)"))
    r.append((None, "free disk space: unknown (MA: at least 32 GB)") if vrij is None else
             (vrij >= 32, f"{vrij:.0f} GB free (MA: at least 32)"))
    r.append((None, "display: unknown (MA: at least 1920 x 1080)") if not scherm else
             (scherm[0] >= 1920 and scherm[1] >= 1080, f"display {scherm[0]} x {scherm[1]} (MA: at least 1920 x 1080)"))
    beheerder = g.get("beheerder")
    if beheerder is None:
        r.append((None, "administrator: unknown (MA: installing requires administrator rights)"))
    elif beheerder:
        r.append((True, "this account is an administrator (MA: installing requires administrator rights)"))
    else:
        r.append((False, "this account is not an administrator, and MA requires administrator rights to install"))
    return r


def _uit(*cmd) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def mac_gegevens(home: Path) -> dict:
    """Wat de eisen van MA nodig hebben, gelezen met sw_vers, sysctl, system_profiler en id (alleen lezen)."""
    g = {"macos": _uit("sw_vers", "-productVersion") or platform.mac_ver()[0] or None,
         "machine": "arm64" if _uit("sysctl", "-n", "hw.optional.arm64") == "1" else (platform.machine() or None),
         "chip": _uit("sysctl", "-n", "machdep.cpu.brand_string"), "cpu_kernen": os.cpu_count()}
    geheugen = _uit("sysctl", "-n", "hw.memsize")
    g["geheugen_gb"] = int(geheugen) / 2 ** 30 if geheugen and geheugen.isdigit() else None
    beeld = _uit("system_profiler", "SPDisplaysDataType") or ""
    kernen = re.search(r"Total Number of Cores:\s*(\d+)", beeld)
    g["gpu_kernen"] = int(kernen.group(1)) if kernen else None
    schermen = [(int(b), int(h)) for b, h in re.findall(r"Resolution:\s*(\d+)\s*x\s*(\d+)", beeld)]
    g["scherm"] = max(schermen, key=lambda s: s[0] * s[1]) if schermen else None
    try:
        g["vrij_gb"] = shutil.disk_usage(home).free / 1e9
    except OSError:
        g["vrij_gb"] = None
    groepen = _uit("id", "-Gn")
    g["beheerder"] = "admin" in groepen.split() if groepen is not None else None
    return g


# ---------------------------------------------------------------- onPC

def ma_map(home: Path) -> Path:
    """Waar onPC op macOS MVR-bestanden leest en schrijft (MA: Folder Structure, Library)."""
    return home / "MALightingTechnology" / "gma3_library" / "mvr"


def onpc_installaties(apps: Path) -> list:
    """(app, versie) voor elke grandMA3-app in `apps` (en één map dieper), nieuwste versie eerst.

    De Terminal-app die onPC meelevert ("grandMA3 Terminal 2.5.1.0.app") is geen onPC: die telt niet
    mee, anders kon de toets bij gelijke versies die starten in plaats van onPC (gezien 11 okt 2026).
    """
    uit = []
    for app in [*apps.glob("*.app"), *apps.glob("*/*.app")]:
        naam = app.name.lower()
        if "grandma3" not in naam or "terminal" in naam:
            continue
        versie = None
        try:
            with open(app / "Contents" / "Info.plist", "rb") as f:
                info = plistlib.load(f)
            v = info.get("CFBundleShortVersionString") or info.get("CFBundleVersion")
            versie = str(v) if v else None
        except (OSError, ValueError):
            pass
        uit.append((app, versie))
    return sorted(uit, key=lambda x: (x[1] is not None, _versie(x[1])), reverse=True)


def _starter(app: Path) -> Path | None:
    """Het programma in de app dat onPC start (CFBundleExecutable), of None."""
    try:
        with open(app / "Contents" / "Info.plist", "rb") as f:
            naam = plistlib.load(f).get("CFBundleExecutable")
    except (OSError, ValueError):
        return None
    pad = app / "Contents" / "MacOS" / str(naam or "")
    return pad if naam and pad.is_file() else None


def _draait(app: Path, run=subprocess.run) -> bool:
    """Draait er al een programma uit deze app (pgrep op het pad)?"""
    try:
        return run(["pgrep", "-f", str(app / "Contents" / "MacOS")], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def start_onpc(app: Path, popen=subprocess.Popen, run=subprocess.run, wacht: float = OPEN_WACHT) -> str:
    """Start onPC zonder te blijven hangen; geeft 'draait al', 'open', 'direct' of 'niet'.

    Op 11 okt 2026 bleef `open` op deze Mac hangen: LaunchServices wachtte op CoreServicesUIAgent, en er
    kwam geen venster. De zegel van de app klopt sinds de installatie niet meer ("a sealed resource is
    missing or invalid"; de installatie zet de bibliotheken in ~/MALightingTechnology). Of dat de oorzaak
    is, is niet bewezen. Geeft `open` geen antwoord, dan start dit de starter in de app zelf.
    """
    if _draait(app, run):
        return "draait al"
    leeg = subprocess.DEVNULL
    try:
        p = popen(["open", str(app)], stdin=leeg, stdout=leeg, stderr=leeg)
    except OSError:
        p = None
    if p is not None:
        try:
            if p.wait(timeout=wacht) == 0:
                return "open"
        except subprocess.TimeoutExpired:
            p.kill()
    starter = _starter(app)
    if starter is None:
        return "niet"
    try:
        popen([str(starter)], stdin=leeg, stdout=leeg, stderr=leeg, start_new_session=True)
    except OSError:
        return "niet"
    return "direct"


# ---------------------------------------------------------------- het toetsbestand

def toets_plan(library=None) -> dict:
    library = library if library is not None else load_library()
    plan = patchlib.new_plan(PLAN_NAAM)
    for label, fid, universe, adres, positie, stand in TOETS:
        entry = patchlib.add_fixture(plan, FIXTURE, MODE, universe=universe, label=label, address=adres,
                                     library=library, positie=list(positie) if positie else None)[0]
        entry["label"], entry["fid"] = label, fid      # add_fixture nummert labels ("Spot 1 1"); hier vast
        if stand is not None:
            entry["orientation"] = [list(rij) for rij in stand]
    return plan


def verwachting(scene: list) -> list:
    """Wat er terug moet komen: de waarden uit TOETS (met de hand), met de uuid uit het eigen bestand."""
    op_naam = {o["naam"]: o for o in scene}
    uit = []
    for label, fid, universe, adres, positie, stand in TOETS:
        if label not in op_naam:
            raise ValueError(f"test file: {label} is missing")
        matrix = None
        if positie is not None:
            assen = tuple(tuple(float(x) for x in rij) for rij in (stand or positielib.IDENTITEIT))
            matrix = assen + (tuple(float(x) * 1000 for x in positie),)
        uit.append({"naam": label, "fid": str(fid), "uuid": op_naam[label]["uuid"], "adres": (universe, adres),
                    "matrix": matrix})
    return uit


def maak_toetsbestand(doel: Path, library=None, gdtf_maken: bool = True) -> list:
    """Schrijf het toetsbestand, lees het terug en geef de verwachting; een afwijking is een fout."""
    library = library if library is not None else load_library()
    export.plan_naar_mvr(toets_plan(library), doel, library=library, gdtf_maken=gdtf_maken)
    scene, meldingen = lees_scene(doel)
    verwacht = verwachting(scene)
    goed, regels = vergelijk(verwacht, scene)
    if not goed or meldingen or len(scene) != len(TOETS):
        raise RuntimeError("the test file does not match TOETS in tools/tafeltoets.py:\n" + "\n".join(regels + meldingen))
    return verwacht


# ---------------------------------------------------------------- een export lezen en vergelijken

def _plaats(el, ouder, meldingen: list) -> tuple:
    """(stelsel van `el` in de zaal of None, heeft een eigen Matrix). Zonder Matrix: dat van de ouder."""
    m_el = el.find("Matrix")
    if m_el is None:
        return ouder, False
    lokaal = positielib.lees_matrix(m_el.text)
    if lokaal is None:
        wie = (el.get("name") or "").strip() or el.get("uuid") or el.tag
        meldingen.append(f"{wie}: Matrix '{(m_el.text or '').strip()[:60]}' is not an MVR matrix")
        return None, True
    return (positielib.samenstellen(ouder, lokaal) if ouder is not None else None), True


def _object(el, wereld, eigen: bool, meldingen: list) -> dict:
    naam = (el.get("name") or "").strip()
    adressen = []
    for a in el.find("Addresses").findall("Address"):
        try:
            brk, ua = int(a.get("break", "0")), mvr.adres(a.text or "")
        except ValueError as fout:
            meldingen.append(f"{naam or el.get('uuid')}: {fout}")
            continue
        adressen.append((brk, ua))
    return {"naam": naam, "uuid": (el.get("uuid") or "").strip().lower(),
            "fid": (el.findtext("FixtureID") or "").strip(), "gdtf": (el.findtext("GDTFSpec") or "").strip(),
            "mode": (el.findtext("GDTFMode") or "").strip(), "adressen": sorted(adressen, key=lambda x: x[0]),
            "matrix": wereld, "eigen_matrix": eigen, "soort": el.tag}


def _verzamel(childlist, ouder, uit: list, meldingen: list) -> None:
    for kind in childlist:
        wereld, eigen = _plaats(kind, ouder, meldingen)
        if kind.tag in mvr.PATCHBAAR and kind.find("Addresses") is not None:
            uit.append(_object(kind, wereld, eigen, meldingen))
        sub = kind.find("ChildList")
        if sub is not None:
            _verzamel(sub, wereld, uit, meldingen)


def lees_scene(pad: Path) -> tuple:
    """Alle patchbare objecten in een MVR, met hun plek in de zaal (MVR 1.6: kind × ouder)."""
    root = gdtflib.lees_zip_xml(Path(pad), "GeneralSceneDescription.xml", mvr.MAX_SCENE_BYTES)
    if root.tag != "GeneralSceneDescription":
        raise ValueError(f"{Path(pad).name}: root is <{root.tag}>, not GeneralSceneDescription")
    objecten: list = []
    meldingen: list = []
    zaal = positielib.IDENTITEIT + ((0.0, 0.0, 0.0),)
    try:
        for laag in root.iter("Layer"):
            stelsel, _ = _plaats(laag, zaal, meldingen)
            sub = laag.find("ChildList")
            if sub is not None:
                _verzamel(sub, stelsel, objecten, meldingen)
    except RecursionError:
        raise ValueError(f"{Path(pad).name}: nested too deeply") from None
    return objecten, meldingen


def _adres_tekst(ua) -> str:
    return f"{ua[0]}.{ua[1]:03d}" if ua else "none"


def _getal(x: float, decimalen: int) -> str:
    tekst = f"{x:.{decimalen}f}"
    return tekst[1:] if re.fullmatch(r"-0\.?0*", tekst) else tekst


def _m(matrix) -> str:
    return "(" + ", ".join(_getal(x / 1000, 3) for x in matrix[3]) + ")"


def _assen(matrix) -> str:
    return "".join("{" + ",".join(_getal(x, 3) for x in rij) + "}" for rij in matrix[:3])


def _koppel(v: dict, over: list) -> tuple:
    """Het object in de export bij een verstuurde fixture: op uuid, dan fixture-ID, dan naam (eenduidig)."""
    for hoe, sleutel in (("uuid", "uuid"), ("fixture-ID", "fid"), ("name", "naam")):
        if not v.get(sleutel):
            continue
        kandidaten = [t for t in over if t.get(sleutel) == v[sleutel]]
        if len(kandidaten) == 1:
            return kandidaten[0], hoe
    return None, None


def vergelijk(verwacht: list, terug: list, tol_mm: float = TOL_MM, tol_as: float = TOL_AS) -> tuple:
    """(alles goed, regels): ✓ of ✗ per verstuurde fixture, · voor wat alleen informatie is."""
    over = list(terug)
    goed, regels, gekoppeld = True, [], []
    for v in verwacht:
        t, hoe = _koppel(v, over)
        if t is None:
            goed = False
            regels.append(f"✗ {v['naam']}: not back in the export (sent at address {_adres_tekst(v['adres'])})")
            continue
        over.remove(t)
        gekoppeld.append(t)
        fouten, info = [], []
        adres = t["adressen"][0][1] if t["adressen"] else None
        if adres != v["adres"]:
            fouten.append(f"address {_adres_tekst(v['adres'])} → {_adres_tekst(adres)}")
        if v["matrix"] is not None:
            if t["matrix"] is None:
                fouten.append("position: cannot be read back")
            else:
                if max(abs(a - b) for a, b in zip(t["matrix"][3], v["matrix"][3])) > tol_mm:
                    fouten.append(f"position {_m(v['matrix'])} m → {_m(t['matrix'])} m")
                if max(abs(a - b) for r1, r2 in zip(t["matrix"][:3], v["matrix"][:3]) for a, b in zip(r1, r2)) > tol_as:
                    fouten.append(f"orientation {_assen(v['matrix'])} → {_assen(t['matrix'])}")
        elif t["matrix"] is not None and t["eigen_matrix"]:
            info.append(f"sent without position; onPC put it at {_m(t['matrix'])} m")
        else:
            info.append("sent without position and came back without Matrix")
        if hoe != "uuid":
            info.append(f"matched on {hoe}")
        if t["fid"] != v["fid"]:
            info.append(f"fixture-ID {v['fid']} → {t['fid'] or 'none'}")
        if t["gdtf"]:
            info.append(f"type from onPC: {t['gdtf']}" + (f" ({t['mode']})" if t["mode"] else ""))
        if len(t["adressen"]) > 1:
            info.append(f"{len(t['adressen'])} addresses")
        if fouten:
            goed = False
            tekst = "; ".join(fouten)
        else:
            tekst = f"address {_adres_tekst(adres)}" + (f", position {_m(t['matrix'])} m" if v["matrix"] else "")
        regels.append(f"{'✗' if fouten else '✓'} {v['naam']}: {tekst}" + (f" ({'; '.join(info)})" if info else ""))
    for t in over:
        adres = t["adressen"][0][1] if t["adressen"] else None
        regels.append(f"· extra in the export: {t['naam'] or t['uuid'] or '?'} (address {_adres_tekst(adres)}"
                      + (f", type {t['gdtf']}" if t["gdtf"] else "") + ")")
    if gekoppeld and all(not t["adressen"] and not t["gdtf"] for t in gekoppeld):
        regels.append(f"· {GEEN_TYPE}")
    return goed, regels


# ---------------------------------------------------------------- wachten op onPC

def wacht_op_export(map_: Path, sinds: float, slaap=time.sleep, nu=time.time, max_s: float = 3600,
                    stap: float = 2.0) -> Path | None:
    """Het eerste nieuwe .mvr-bestand in `map_` (niet het toetsbestand) zodra het niet meer groeit."""
    begin, vorige = nu(), {}
    while True:
        try:
            kandidaten = [p for p in map_.iterdir() if p.suffix.lower() == ".mvr" and p.name != TOETS_NAAM]
        except OSError:
            kandidaten = []
        nieuw = []
        for p in kandidaten:
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_mtime >= sinds:
                nieuw.append((st.st_mtime, p, st.st_size))
        for _, p, grootte in sorted(nieuw, reverse=True):
            if grootte > 0 and vorige.get(p) == grootte:
                return p
            vorige[p] = grootte
        if nu() - begin >= max_s:
            return None
        slaap(stap)


# ---------------------------------------------------------------- het commando

def _teken(ok) -> str:
    return {True: "✓", False: "✗"}.get(ok, "?")


def _vraag(invoer, met_gdtf: bool = True) -> str | None:
    vraag = VRAAG if met_gdtf else VRAAG_ZONDER_GDTF
    antwoorden = ({"1": f"the type from the MVR ({TYPE_NAAM})", "2": "1 MISSING", "3": "an error message"} if met_gdtf
                  else {"1": "a type that onPC chose itself", "2": "nothing (empty)", "3": "an error message"})
    try:
        keuze = invoer(vraag).strip()
        if keuze in ("1", "3"):
            detail = invoer("Which type or which message exactly? (Enter = skip): ").strip()
            return antwoorden[keuze] + (f": {detail}" if detail else "")
        if keuze == "2":
            return antwoorden[keuze]
        if keuze == "4":
            return "something else: " + invoer("What? ").strip()
    except EOFError:
        pass
    return None


def _controleer(pad: Path, uitslag_pad: Path, kop: list, verwacht=None, waarneming=None) -> int:
    if verwacht is None:
        with tempfile.TemporaryDirectory(prefix="showtools-console-test-") as tmp:
            verwacht = maak_toetsbestand(Path(tmp) / TOETS_NAAM)
    try:
        terug, meldingen = lees_scene(pad)
    except ValueError as fout:
        print(f"✗ {fout}")
        return 2
    goed, regels = vergelijk(verwacht, terug)
    n_fout = sum(1 for r in regels if r.startswith("✗"))
    if goed:
        oordeel = (f"PASS: onPC read the addresses, positions and orientation of all {len(verwacht)} fixtures as"
                   " showtools wrote them.")
    else:
        oordeel = f"MISMATCH in {n_fout} of the {len(verwacht)} fixtures (✗ above)."
    print(f"\nComparison: sent → back from {pad}")
    for r in regels + [f"· {m}" for m in meldingen]:
        print(f"   {r}")
    print(f"\n{oordeel}")
    tekst = [*kop, f"export: {pad}"]
    if waarneming:
        tekst.append(f"Fixture Type in Prepare (observed): {waarneming}")
    tekst += ["", *regels, *[f"· {m}" for m in meldingen], "", oordeel, ""]
    try:
        uitslag_pad.write_text("\n".join(tekst), encoding="utf-8")
        print(f"The result is also in {uitslag_pad}.")
    except OSError as fout:
        print(f"Could not write the result to {uitslag_pad}: {fout}")
    return 0 if goed else 1


def _vlag(p: argparse.ArgumentParser, naam: str, oud: str, **kw) -> None:
    """De vlag `naam`, met `oud` (de Nederlandse naam van vroeger) als verborgen alias: zelfde dest, type en default.

    Een afkorting die alleen deze twee namen raakt, is `naam` (zie lib/opties.py).
    """
    actie = p.add_argument(naam, **kw)
    markeer_alias(p.add_argument(oud, **{**kw, "help": argparse.SUPPRESS}), actie)


def _argumenten(argv):
    p = Parser(prog="tafeltoets.py",
               description="Console test: check the MVR export of showtools in grandMA3 onPC (macOS).")
    _vlag(p, "--check", "--controleer", dest="controleer", metavar="PATH",
          help="only compare an export from onPC with the test")
    _vlag(p, "--result", "--uitslag", dest="uitslag", metavar="PATH",
          help=f"where the result goes (default ~/Desktop/{UITSLAG_NAAM})")
    _vlag(p, "--max-wait", "--max-wachten", dest="max_wachten", type=float, default=3600, metavar="SEC",
          help="how long to wait for the export (default 3600 seconds)")
    _vlag(p, "--no-start", "--niet-starten", dest="niet_starten", action="store_true", help="do not start onPC")
    _vlag(p, "--no-gdtf", "--geen-gdtf", dest="geen_gdtf", action="store_true",
          help="write the test file without a GDTF (you then choose a fixture type in Prepare)")
    p.add_argument("--home", help=argparse.SUPPRESS)
    p.add_argument("--apps", default="/Applications", help=argparse.SUPPRESS)
    _vlag(p, "--no-system-check", "--geen-systeemcheck", dest="geen_systeemcheck", action="store_true",
          help=argparse.SUPPRESS)
    return p.parse_args(argv)


def main(argv=None, invoer=input) -> int:
    for stroom in (sys.stdout, sys.stderr):
        try:
            stroom.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    a = _argumenten(argv)
    home = Path(a.home).expanduser() if a.home else Path.home()
    bureaublad = home / "Desktop"
    uitslag_pad = Path(a.uitslag).expanduser() if a.uitslag else (bureaublad if bureaublad.is_dir() else home) / UITSLAG_NAAM
    kop = [f"showtools console test, {datetime.datetime.now():%Y-%m-%d %H:%M}"]
    if a.controleer:
        return _controleer(Path(a.controleer).expanduser(), uitslag_pad, kop)

    print("showtools — console test with grandMA3 onPC\n")
    print(f"1. This Mac, against the requirements of MA ({EISEN_BRON})")
    if a.geen_systeemcheck or sys.platform != "darwin":
        print("   skipped" + ("" if a.geen_systeemcheck else ": this is not a Mac"))
    else:
        for ok, tekst in toets_eisen(mac_gegevens(home)):
            print(f"   {_teken(ok)} {tekst}")
            kop.append(f"{_teken(ok)} {tekst}")

    print("\n2. grandMA3 onPC")
    apps = onpc_installaties(Path(a.apps))
    hoofdmap = home / "MALightingTechnology"
    if not hoofdmap.is_dir():
        print(INSTALLEREN)
        return 2
    for app, versie in apps:
        print(f"   ✓ {app.name} (version {versie or 'unknown'})")
        kop.append(f"onPC: {app.name} (version {versie or 'unknown'})")
    if not apps:
        print(f"   · no grandMA3 app found in {a.apps}; start onPC yourself later")
    elif apps[0][1] and _versie(apps[0][1]) < (2, 4):
        print("   ! these steps are for 2.4 and newer; in 2.3 and older, MVR goes through Patch → Import MVR")
    print(f"   ✓ {hoofdmap}")

    map_ = ma_map(home)
    map_.mkdir(parents=True, exist_ok=True)
    doel = map_ / TOETS_NAAM
    met_gdtf = not a.geen_gdtf
    verwacht = maak_toetsbestand(doel, gdtf_maken=met_gdtf)
    print(f"\n3. Test file: {doel}")
    print(f"   {len(verwacht)} fixtures " + (f"with the GDTF that showtools made from the OFL data (type {TYPE_NAAM})"
                                         if met_gdtf else "without GDTF (--no-gdtf)")
          + ", read back and correct:")
    for v in verwacht:
        plek = f"position {_m(v['matrix'])} m" + ("" if v["matrix"][:3] == positielib.IDENTITEIT
                                                  else f", orientation {_assen(v['matrix'])}") if v["matrix"] else "no position"
        print(f"   · {v['naam']}: fixture-ID {v['fid']}, address {_adres_tekst(v['adres'])}, {plek}")

    if apps and not a.niet_starten and sys.platform == "darwin":
        hoe = start_onpc(apps[0][0])
        print({"open": "\n4. onPC is starting now. Do this there:",
               "draait al": "\n4. onPC is already running. Do this there:",
               "direct": f"\n4. `open` gave no answer after {OPEN_WACHT:.0f} s; so onPC was started directly. Do this there:",
               "niet": "\n4. onPC would not start. Start it yourself and do this there:"}[hoe])
    else:
        print("\n4. Start onPC and do this there:")
    print(STAPPEN if met_gdtf else STAPPEN_ZONDER_GDTF)

    print(f"\n5. Waiting until {TERUG}.mvr (or another new .mvr file) is in {map_}. Ctrl-C stops.")
    try:
        gevonden = wacht_op_export(map_, time.time(), max_s=a.max_wachten)
    except KeyboardInterrupt:
        gevonden = None
    if gevonden is None:
        print(f"\nNo export seen. Compare later with:\n"
              f"   python3 {Path(__file__).resolve()} --check \"{map_ / (TERUG + '.mvr')}\"")
        return 2
    waarneming = _vraag(invoer, met_gdtf) if sys.stdin is not None and sys.stdin.isatty() else None
    return _controleer(gevonden, uitslag_pad, kop, verwacht=verwacht, waarneming=waarneming)


if __name__ == "__main__":
    sys.exit(main())
