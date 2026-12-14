"""cues.py — lichtpatroon-generator en show-control-sync.

Bouwt voort op de bestaande DMX-patchplanner (`patch.py`) en de OFL-fixture-data
(`library.py`). Uit een simpele **show-beschrijving** (tempo in BPM, secties met
een stemming) genereert deze module een **DMX-cue-sequence**: kanaalwaarden over
tijd voor de reeds-gepatchte fixtures. De sequence is te exporteren naar een
timecode→DMX-frame-tabel (CSV) of een leesbaar cue-overzicht — bruikbaar als
export naar een lichttafel/show-control-systeem.

Waarom "voorspeller" tussen aanhalingstekens: dit is een **deterministische,
regelgebaseerde** generator (geen ML-blackbox). Dezelfde show-beschrijving geeft
altijd exact dezelfde cue-sequence — belangrijk voor reproduceerbare shows en
voor de tests. De regels leunen op de kanaalrollen die uit de OFL-mode volgen
(welk kanaal is Dimmer, Rood, Pan, Strobe, …) zodat de gegenereerde waarden op
de juiste kanaal-offsets binnen elke gepatchte fixture landen.

Show-beschrijving (JSON)
------------------------
{
  "name": "Friday show",
  "bpm": 128,
  "fps": 30,                 // frames/sec voor de SMPTE-timecode
  "beats_per_bar": 4,
  "sections": [
    {"name": "Intro",    "bars": 8,  "mood": "calm"},
    {"name": "Build-up", "bars": 8,  "mood": "warm"},
    {"name": "Drop",     "bars": 16, "mood": "energetic"},
    {"name": "Break",    "bars": 8,  "mood": "cool"}
  ]
}

Een sectie neemt zijn lengte uit `beats` > `bars` > `seconds` (eerste die er is).
De `mood` kiest een kleurenpalet + gedrag (intensiteit, beweging, strobe, zoom): calm, warm,
energetic, cool, dark of festive. De Nederlandse namen van vroeger (kalm, energiek, koel, donker,
feestelijk) betekenen hetzelfde (MOOD_ALIASSEN); een sequence noemt altijd de Engelse.

Alleen Python 3.10+ stdlib; geen dependencies.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

from .library import Fixture, load_library, op_key
from .patch import csv_cel, weiger_verouderd

DMX_SIZE = 512


# --------------------------------------------------------------------------- #
# Stemmingen: kleurenpalet (RGBW 0-255) + gedrag
# --------------------------------------------------------------------------- #
@dataclass
class Mood:
    naam: str
    # Palet van (rood, groen, blauw, wit)-tinten; cyclisch per cue/fixture.
    palette: list = field(default_factory=list)
    intensity: int = 128     # basis-dimmerniveau
    pulse: bool = False      # om-en-om vol/zacht op de beat (energieke stukken)
    movement: int = 40       # pan/tilt-amplitude (0 = stil, 255 = volle uitslag)
    strobe: int = 0          # strobe/shutter-waarde (0 = open, geen strobe)
    zoom: int = 80           # zoomstand (indien de fixture zoom heeft)


# Neutrale terugval als een onbekende stemming wordt opgegeven.
_NEUTRAAL = Mood("neutral", [(160, 160, 160, 120)], intensity=110, movement=30, zoom=80)

MOODS: dict[str, Mood] = {
    "calm": Mood("calm", [(40, 80, 160, 0), (20, 60, 140, 20)],
                 intensity=90, pulse=False, movement=40, strobe=0, zoom=60),
    "warm": Mood("warm", [(255, 140, 40, 40), (255, 90, 20, 60), (200, 60, 10, 80)],
                 intensity=140, pulse=False, movement=30, strobe=0, zoom=80),
    "energetic": Mood("energetic", [(255, 0, 0, 0), (0, 0, 255, 0),
                                    (255, 255, 255, 255), (0, 255, 60, 0)],
                      intensity=255, pulse=True, movement=200, strobe=180, zoom=200),
    "cool": Mood("cool", [(0, 120, 180, 40), (0, 180, 160, 20), (40, 0, 160, 0)],
                 intensity=120, pulse=False, movement=80, strobe=0, zoom=100),
    "dark": Mood("dark", [(20, 0, 40, 0), (40, 0, 20, 0)],
                 intensity=40, pulse=False, movement=20, strobe=0, zoom=40),
    "festive": Mood("festive", [(255, 0, 0, 0), (255, 200, 0, 0),
                                (0, 200, 255, 0), (200, 0, 255, 0)],
                    intensity=220, pulse=True, movement=150, strobe=60, zoom=160),
}
# De Nederlandse namen van voor de Engelse: een oude show-beschrijving of sequence blijft werken.
MOOD_ALIASSEN = {"kalm": "calm", "energiek": "energetic", "koel": "cool", "donker": "dark",
                 "feestelijk": "festive", "neutraal": "neutral"}

HAZE_NIVEAU = 40   # constante lichte haze zodat de bundels zichtbaar zijn
FAN_NIVEAU = 150   # standen voor hazer-fan


def _mood_naam(name) -> str:
    """De Engelse naam van een stemming, ook als hij met de oude Nederlandse naam komt."""
    naam = (name or "").lower().strip()
    return MOOD_ALIASSEN.get(naam, naam)


def _mood(name: str | None) -> Mood:
    return MOODS.get(_mood_naam(name), _NEUTRAAL)


# --------------------------------------------------------------------------- #
# Kanaalrol-classificatie (uit de OFL-kanaalnamen van een mode)
# --------------------------------------------------------------------------- #
def channel_role(name: str | None) -> str | None:
    """Bepaal de rol van een kanaal uit zijn naam, of None (geen sturing).

    Fijn-kanalen (16-bit `... fine`) en snelheids-/onbekende kanalen krijgen
    None: de generator laat ze op 0 staan i.p.v. te gokken.
    """
    if not name:
        return None
    n = name.lower()
    if "fine" in n or "speed" in n:
        return None
    if "pan" in n:
        return "pan"
    if "tilt" in n:
        return "tilt"
    if any(k in n for k in ("dimmer", "master", "intensity")):
        return "dimmer"
    if n.startswith("red"):
        return "red"
    if n.startswith("green"):
        return "green"
    if n.startswith("blue"):
        return "blue"
    if n.startswith("white"):
        return "white"
    if "amber" in n:
        return "amber"
    if n.startswith("uv"):
        return "uv"
    if "zoom" in n:
        return "zoom"
    if "strobe" in n or "shutter" in n or "flash rate" in n:
        return "strobe"
    if any(k in n for k in ("haze", "fog", "smoke")):
        return "haze"
    if "fan" in n:
        return "fan"
    return None


# --------------------------------------------------------------------------- #
# Wat de OFL-data over een kanaal zegt
# --------------------------------------------------------------------------- #
# Welke OFL-capabilitytypes bij een rol uit de kanaalnaam passen. Gemeten op de OFL-set: met alleen
# de naam kregen o.a. 'Dimmer Curve' (Maintenance), 'Pan/Tilt Macro' (Effect), 'Pan Continuous'
# (PanContinuous), 'Green/Magenta Point' (Generic) en framing-shutters als 'Shutter A Insertion'
# (BladeInsertion) een dimmer-, pan-, kleur- of strobewaarde. Strobe: zie _sluiter().
_OFL_TYPEN: dict[str, set] = {
    "dimmer": {"Intensity", "ColorIntensity"},
    "red": {"ColorIntensity"}, "green": {"ColorIntensity"}, "blue": {"ColorIntensity"},
    "white": {"ColorIntensity"}, "amber": {"ColorIntensity"}, "uv": {"ColorIntensity"},
    "pan": {"Pan"}, "tilt": {"Tilt"}, "zoom": {"Zoom"},
    "haze": {"Fog", "FogOutput"}, "fan": {"Rotation", "Speed"},
}
_RESOLUTIE = {"8bit": 1, "16bit": 2, "24bit": 3, "32bit": 4}   # zoals lib/ofl_gdtf.py


def _ofl_kanalen(fx: Fixture) -> dict:
    """{kanaal: [(type, shutterEffect, laag, hoog), …]} uit de OFL-JSON van `fx`; {} zonder.

    Laag en hoog zijn waarden van het grove (8-bit) kanaal, met het fijne kanaal op 0: een bereik in
    16 bit (de standaard bij een fijnkanaal, tenzij `dmxValueResolution` iets anders zegt) wordt aan
    de onderkant naar boven en aan de bovenkant naar beneden afgerond. Een kanaal zonder bruikbare
    capabilities ontbreekt; daar geldt alleen de naam (zoals bij de voorbeeldfixtures en GDTF).
    """
    bron = Path(fx.source_file)
    if bron.suffix.lower() != ".json":
        return {}
    try:
        raw = json.loads(bron.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    kanalen = raw.get("availableChannels") if isinstance(raw, dict) else None
    uit: dict = {}
    for naam, ch in (kanalen.items() if isinstance(kanalen, dict) else ()):
        if not isinstance(ch, dict):
            continue
        fijn = ch.get("fineChannelAliases")
        res = _RESOLUTIE.get(ch.get("dmxValueResolution")) or 1 + (len(fijn) if isinstance(fijn, list) else 0)
        stap = 256 ** (res - 1)
        caps = ch.get("capabilities")
        if caps is None and isinstance(ch.get("capability"), dict):
            caps = [dict(ch["capability"], dmxRange=[0, 256 ** res - 1])]
        rijen = []
        for c in caps if isinstance(caps, list) else ():
            bereik = c.get("dmxRange") if isinstance(c, dict) else None
            if not (isinstance(bereik, list) and len(bereik) == 2 and all(isinstance(x, int) for x in bereik)):
                continue
            laag, hoog = -(-bereik[0] // stap), min(bereik[1] // stap, 255)
            if laag <= hoog:
                rijen.append((c.get("type"), c.get("shutterEffect"), laag, hoog))
        if rijen:
            uit[naam] = rijen
    return uit


def _bereik(caps: list, typen: set) -> tuple[int, int] | None:
    """Het eerste aaneengesloten stuk met een capabilitytype uit `typen`, of None.

    Aaneengesloten, omdat OFL een dimmer vaak splitst ('0–4 off', '5–255 dark…bright'); het stuk
    stopt bij een ander type, zodat 'Dimmer / Strobe' (0–200 Intensity, 201–247 strobe) 0–200 geeft.
    """
    stuk = None
    for t, _effect, laag, hoog in caps:
        if t in typen and stuk is None:
            stuk = (laag, hoog)
        elif t in typen and laag == stuk[1] + 1:
            stuk = (stuk[0], hoog)
        elif stuk is not None:
            break
    return stuk


def _sluiter(caps: list) -> tuple | None:
    """(rust, flits) van een strobe-/sluiterkanaal: open zonder strobe, en strobe.

    Rust is het eerste 'Open'; heeft het kanaal dat niet (een LED-par: '0–9 geen functie, 10–255
    strobe'), dan het eerste 'NoFunction'. None als de data geen sluiter of strobe noemt (bv.
    'Strobe Duration' of 'Strobe Hue'): dan is het geen sluiter.
    """
    def eerste(past) -> tuple[int, int] | None:
        return next(((laag, hoog) for t, e, laag, hoog in caps if past(t, e)), None)
    open_ = eerste(lambda t, e: t == "ShutterStrobe" and e == "Open")
    flits = eerste(lambda t, e: t == "ShutterStrobe" and e == "Strobe")
    if open_ is None and flits is None:
        return None
    return open_ or eerste(lambda t, e: t == "NoFunction"), flits


def _roles_for(fx: Fixture | None, mode_name: str, footprint: int,
               ofl: dict | None = None) -> tuple[list, list]:
    """Rollen en bereiken per kanaal-offset voor een gepatchte fixture.

    De rol komt uit de kanaalnaam. Zegt de OFL-data (`ofl`, anders gelezen met _ofl_kanalen) wat het
    kanaal doet, dan telt dat: een rol die de data tegenspreekt wordt None, en het bereik is het deel
    van het kanaal waar de rol geldt (bij strobe: (rust, flits)). Zonder data: bereik None (0–255).

    Terugval als de fixture/mode niet (meer) te vinden is: kanaal 0 als Dimmer,
    de rest ongestuurd — zodat er tenminste intensiteit uitkomt.
    """
    if fx is not None:
        mode = fx.mode(mode_name)
        if mode is not None:
            ofl = _ofl_kanalen(fx) if ofl is None else ofl
            roles: list[str | None] = []
            bereiken: list = []
            for naam in mode.channels:
                rol, b = channel_role(naam), None
                caps = ofl.get(naam) if naam else None
                if rol and caps:
                    b = _sluiter(caps) if rol == "strobe" else _bereik(caps, _OFL_TYPEN.get(rol, set()))
                    if b is None:
                        rol = None
                roles.append(rol)
                bereiken.append(b)
            return roles, bereiken
    roles = [None] * max(footprint, 1)
    roles[0] = "dimmer"
    return roles, [None] * len(roles)


# --------------------------------------------------------------------------- #
# Fixture-resolutie uit een patchplan
# --------------------------------------------------------------------------- #
@dataclass
class PatchedFixture:
    universe: str
    address: int
    footprint: int
    label: str
    roles: list  # rol per kanaal-offset (None = ongestuurd)
    # Per offset: None (0–255), (laag, hoog) uit de OFL-data, of bij strobe (rust, flits); zie _roles_for.
    bereik: list = field(default_factory=list)


def resolve_fixtures(plan: dict, library: list[Fixture] | None = None) -> list[PatchedFixture]:
    """Zet elk patchplan-entry om naar een PatchedFixture met kanaalrollen."""
    library = library if library is not None else load_library()
    out: list[PatchedFixture] = []
    ofl: dict = {}   # OFL-data per fixture, één keer gelezen
    for uni in sorted(plan.get("universes", {}), key=lambda k: int(k)):
        for e in sorted(plan["universes"][uni], key=lambda x: int(x["address"])):
            fx = op_key(library, e.get("fixture", ""))
            fp = int(e["footprint"])
            if fx is not None and fx.key not in ofl:
                ofl[fx.key] = _ofl_kanalen(fx)
            roles, bereik = _roles_for(fx, e.get("mode", ""), fp, ofl.get(fx.key) if fx else None)
            out.append(PatchedFixture(
                universe=str(uni),
                address=int(e["address"]),
                footprint=fp,
                label=e.get("label", e.get("fixture", "?")),
                roles=roles,
                bereik=bereik,
            ))
    return out


# --------------------------------------------------------------------------- #
# Waardeberekening per fixture, per stap
# --------------------------------------------------------------------------- #
def _clamp(v) -> int:
    return max(0, min(255, int(round(v))))


def _in_bereik(v, laag: int, hoog: int) -> int:
    """Waarde 0–255 naar hetzelfde deel van [laag, hoog] (een bereik uit de OFL-data)."""
    return laag + round(_clamp(v) * (hoog - laag) / 255)


def _sine(step: int, fi: int, amp: int, phase_deg: float) -> int:
    """Zachte pan/tilt-beweging: sinus rond middenstand 128 met amplitude `amp`."""
    ang = math.radians(step * 30 + fi * 45 + phase_deg)
    return _clamp(128 + (amp / 2.0) * math.sin(ang))


def fixture_levels(pf: PatchedFixture, mood: Mood, step: int, fi: int) -> dict[int, int]:
    """Kanaalwaarden {offset: waarde} voor één fixture op stap `step`."""
    r, g, b, w = mood.palette[(step + fi) % len(mood.palette)]
    intensity = mood.intensity
    if mood.pulse and step % 2 == 1:
        intensity = intensity // 3
    has_dimmer = "dimmer" in pf.roles
    kleur = {"red": r, "green": g, "blue": b, "white": w}

    vals: dict[int, int] = {}
    for offset, role in enumerate(pf.roles):
        if role is None or offset >= pf.footprint:
            continue
        if role == "dimmer":
            v = intensity
        elif role in kleur:
            # Met aparte dimmer sturen kleuren op vol; anders schalen op intensiteit.
            v = kleur[role] if has_dimmer else kleur[role] * intensity // 255
        elif role in ("amber", "uv"):
            v = 0
        elif role == "pan":
            v = _sine(step, fi, mood.movement, 0)
        elif role == "tilt":
            v = _sine(step, fi, mood.movement, 90)
        elif role == "zoom":
            v = mood.zoom
        elif role == "strobe":
            v = mood.strobe
        elif role == "haze":
            v = HAZE_NIVEAU
        elif role == "fan":
            v = FAN_NIVEAU
        else:
            continue
        b = pf.bereik[offset] if offset < len(pf.bereik) else None
        if b is not None and role == "strobe":
            rust, flits = b
            if v and flits:
                v = _in_bereik(v, *flits)
            elif rust:
                v = rust[0]
            else:
                continue   # geen stand zonder strobe: niet sturen
        elif b is not None:
            v = _in_bereik(v, *b)
        vals[offset] = _clamp(v)
    return vals


# --------------------------------------------------------------------------- #
# Timecode
# --------------------------------------------------------------------------- #
def timecode(seconds: float, fps: int = 30) -> str:
    """Seconden → SMPTE-timecode HH:MM:SS:FF bij `fps` frames per seconde."""
    # Een half frame gaat altijd omhoog. round() rondt een half naar het even getal: bij 25 fps en
    # maten van 2,5 s wisselden de timecodes tussen :12 en :13.
    total = math.floor(seconds * fps + 0.5)
    frames = total % fps
    secs = (total // fps) % 60
    mins = (total // (fps * 60)) % 60
    hours = total // (fps * 3600)
    return f"{hours:02d}:{mins:02d}:{secs:02d}:{frames:02d}"


# --------------------------------------------------------------------------- #
# Sequence-generatie
# --------------------------------------------------------------------------- #
def _getal(waarde, veld: str, *, geheel: bool = False, nul_mag: bool = False, uitleg: str = ""):
    """Een getal uit een show-beschrijving, of ValueError die het veld noemt (een bool telt niet)."""
    ok = isinstance(waarde, (int, float)) and not isinstance(waarde, bool) and math.isfinite(waarde)
    ok = ok and (not geheel or float(waarde).is_integer()) and (waarde >= 0 if nul_mag else waarde > 0)
    if not ok:
        soort = "a whole number" if geheel else "a number"
        grens = "of 0 or more" if nul_mag else "above 0"
        raise ValueError(f"{veld} must be {soort} {grens}, not {json.dumps(waarde, ensure_ascii=False)}{uitleg}")
    return int(waarde) if geheel else float(waarde)


def _show_instellingen(show) -> tuple[int, float, int]:
    """(fps, bpm, tellen per maat) uit een show-beschrijving; ValueError met het veld als iets niet klopt.

    Een show wordt met de hand geschreven. Een fout gaf een traceback (fps 0, sections als tekst) of
    stil een andere waarde (bpm 0 werd 120 BPM, fps 29.97 werd 29): nu één regel met het veld.
    """
    if not isinstance(show, dict):
        raise ValueError("not a show description: expected a JSON object with bpm, fps and sections")
    fps = _getal(show.get("fps", 30), "fps", geheel=True,
                 uitleg=" (the timecode counts whole frames, for example 25 or 30)")
    bpm = _getal(show.get("bpm", 120), "bpm")
    bpb = _getal(show.get("beats_per_bar", 4), "beats_per_bar", geheel=True)
    secties = show.get("sections", [])
    if not isinstance(secties, list):
        raise ValueError('sections must be a list, such as [{"name": "Intro", "bars": 8, "mood": "calm"}]')
    if not secties:
        # Een patchplan op de plek van de show gaf een sequence met 0 cues en exit 0.
        raise ValueError('no sections in the show description; expected "sections", such as'
                         ' [{"name": "Intro", "bars": 8, "mood": "calm"}]')
    for i, sectie in enumerate(secties, 1):
        if not isinstance(sectie, dict):
            raise ValueError(f"section {i} must be an object with name, bars and mood, "
                             f"not {json.dumps(sectie, ensure_ascii=False)}")
        for veld in ("beats", "bars", "seconds"):
            if veld in sectie:
                _getal(sectie[veld], f"section {i} ({sectie.get('name', '?')}): {veld}",
                       geheel=veld != "seconds", nul_mag=True)
        stemming = sectie.get("mood")
        if stemming is not None and not isinstance(stemming, str):   # null: de neutrale stemming
            raise ValueError(f"section {i} ({sectie.get('name', '?')}): mood must be text, such as \"calm\","
                             f" not {json.dumps(stemming, ensure_ascii=False)}")
        if stemming and stemming.strip() and _mood_naam(stemming) not in MOODS and _mood_naam(stemming) != _NEUTRAAL.naam:
            # Een tikfout in de mood ("energic") werd stil de neutrale stemming.
            raise ValueError(f"section {i} ({sectie.get('name', '?')}): unknown mood"
                             f" {json.dumps(stemming, ensure_ascii=False)}; choose from {', '.join(MOODS)}")
    return fps, bpm, bpb


def _section_beats(section: dict, beats_per_bar: int, spb: float) -> int:
    if "beats" in section:
        return max(0, int(section["beats"]))
    if "bars" in section:
        return max(0, int(section["bars"])) * beats_per_bar
    if "seconds" in section:
        return max(0, round(float(section["seconds"]) / spb)) if spb else 0
    return beats_per_bar * 4  # zinnige terugval: 4 maten


def _seed(name: str) -> int:
    return int(hashlib.sha256(name.encode("utf-8")).hexdigest()[:8], 16)


def generate(
    plan: dict,
    show: dict,
    per: str = "bar",
    library: list[Fixture] | None = None,
) -> dict:
    """Genereer een DMX-cue-sequence uit een patchplan + show-beschrijving.

    `per` bepaalt de cue-dichtheid: "beat" (elke tel), "bar" (elke maat, default)
    of "section" (één cue per sectie). Deterministisch: gelijke invoer → gelijke
    uitvoer.
    """
    fps, bpm, bpb = _show_instellingen(show)
    spb = 60.0 / bpm
    library = library if library is not None else load_library()
    weiger_verouderd(plan, library)   # anders cues op kanalen van een verouderde footprint
    fixtures = resolve_fixtures(plan, library)

    cues: list[dict] = []
    secties_meta: list[dict] = []
    abs_beat = 0
    cue_no = 0
    step = 0  # globale stap-teller voor kleur/beweging (loopt door over secties)

    for section in show.get("sections", []):
        naam = section.get("name", "section")
        mood = _mood(section.get("mood"))
        n_beats = _section_beats(section, bpb, spb)
        step_beats = {"beat": 1, "bar": bpb, "section": max(n_beats, 1)}.get(per, bpb)
        step_beats = max(1, step_beats)
        secties_meta.append({
            "name": naam, "mood": mood.naam,
            "start_beat": abs_beat, "beats": n_beats,
        })

        beat = 0
        while beat < n_beats:
            cue_no += 1
            t = (abs_beat + beat) * spb
            levels: dict[str, dict[str, int]] = {}
            for fi, pf in enumerate(fixtures):
                fvals = fixture_levels(pf, mood, step, fi)
                if not fvals:
                    continue
                ulev = levels.setdefault(pf.universe, {})
                for offset, value in fvals.items():
                    ulev[str(pf.address + offset)] = value
            cues.append({
                "number": cue_no,
                "t": round(t, 3),
                "timecode": timecode(t, fps),
                "section": naam,
                "mood": mood.naam,
                "label": f"{naam} — cue {cue_no}",
                "levels": levels,
            })
            beat += step_beats
            step += 1
        abs_beat += n_beats

    return {
        "name": show.get("name", "cue-sequence"),
        "bpm": bpm,
        "fps": fps,
        "beats_per_bar": bpb,
        "per": per,
        "duration_s": round(abs_beat * spb, 3),
        "sections": secties_meta,
        "cues": cues,
    }


# --------------------------------------------------------------------------- #
# Opslaan / laden
# --------------------------------------------------------------------------- #
def save_sequence(seq: dict, path: Path) -> None:
    Path(path).write_text(json.dumps(seq, indent=2, ensure_ascii=False), encoding="utf-8")


def load_sequence(path: Path) -> dict:
    seq = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(seq, dict):
        raise ValueError(f"{Path(path).name}: not a cue sequence (expected a JSON object)")
    # De velden die show, csv en html lezen. Een patchplan of show heeft ze niet (KeyError).
    ontbreekt = [k for k in ("cues", "bpm", "fps", "beats_per_bar", "duration_s") if k not in seq]
    if ontbreekt or not isinstance(seq["cues"], list):
        raise ValueError(f"{Path(path).name}: not a cue sequence (no {', '.join(ontbreekt) or 'list of cues'});"
                         " make one with 'cue gen <plan> <show> -o <sequence>'")
    return seq


# --------------------------------------------------------------------------- #
# Export: timecode→DMX-frame-tabel (CSV) en leesbaar overzicht
# --------------------------------------------------------------------------- #
def to_csv(seq: dict) -> str:
    """Long-format timecode→DMX-frame-tabel: één rij per actief kanaal per cue."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["cue", "t_seconds", "timecode", "section", "universe", "address", "value"])
    for c in seq["cues"]:
        for uni in sorted(c["levels"], key=int):
            for addr in sorted(c["levels"][uni], key=int):
                w.writerow([c["number"], f'{c["t"]:.3f}', c["timecode"],
                            csv_cel(c["section"]), uni, addr, c["levels"][uni][addr]])   # geen formule, zoals in de patch-CSV
    return buf.getvalue()


def sequence_summary(seq: dict) -> str:
    lines = [f"Cue sequence: {seq.get('name', '(unnamed)')}"]
    lines.append(
        f"tempo {seq['bpm']:g} BPM · {seq['fps']} fps · {seq['beats_per_bar']} beats/bar "
        f"· density: per {seq.get('per', 'bar')}"
    )
    lines.append(
        f"{len(seq['cues'])} cues · duration {seq['duration_s']:g}s "
        f"· {len(seq.get('sections', []))} sections"
    )
    for s in seq.get("sections", []):
        lines.append(f"  section [{s['mood']}] {s['name']} — {s['beats']} beats")
    lines.append("")
    for c in seq["cues"]:
        actief = sum(len(v) for v in c["levels"].values())
        lines.append(
            f"  #{c['number']:>3}  {c['timecode']}  [{c['section']:<10}] "
            f"{c['mood']:<10} — {actief} channels active"
        )
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# HTML-preview (zelfstandig, dependency-vrij, dark/light-bewust)
# --------------------------------------------------------------------------- #
import html as _htmlmod  # noqa: E402

# Sectiekleur voor de tijdlijn, per mood (eenvoudig, editoriaal palet).
_MOOD_KLEUR = {
    "calm": "#3a6ea5", "warm": "#c8641e", "energetic": "#b02a2a",
    "cool": "#2e8b8b", "dark": "#453a5a", "festive": "#9a3fa0",
    "neutral": "#7a7266",
}

_PREVIEW_CSS = """
:root{color-scheme:light dark;
  --papier:#f4efe6;--papier2:#eae2d3;--inkt:#1c1a17;--zacht:#4a453d;
  --lijn:#ccc2ad;--accent:#c8501e;
  --serif:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  --sans:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;
  --mono:ui-monospace,"SF Mono","Cascadia Code",Menlo,monospace;}
@media (prefers-color-scheme:dark){:root{
  --papier:#16140f;--papier2:#1f1c15;--inkt:#ece5d6;--zacht:#b3a992;
  --lijn:#3a352b;--accent:#e8703f;}}
:root[data-thema="donker"]{--papier:#16140f;--papier2:#1f1c15;--inkt:#ece5d6;
  --zacht:#b3a992;--lijn:#3a352b;--accent:#e8703f;}
:root[data-thema="licht"]{--papier:#f4efe6;--papier2:#eae2d3;--inkt:#1c1a17;
  --zacht:#4a453d;--lijn:#ccc2ad;--accent:#c8501e;}
*,*::before,*::after{box-sizing:border-box;}
body{margin:0;background:var(--papier);color:var(--inkt);font-family:var(--sans);
  line-height:1.6;padding:0 0 3rem;}
.wrap{width:min(100% - 2rem,72rem);margin-inline:auto;}
.kop{border-bottom:1px solid var(--lijn);padding:1rem 0;display:flex;
  justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:1rem;}
.merk{font-family:var(--serif);font-size:1.4rem;font-weight:600;}
.merk span{color:var(--accent);}
.knop{font-family:var(--mono);font-size:.8rem;text-transform:uppercase;
  background:transparent;color:inherit;border:1px solid var(--lijn);border-radius:2px;
  padding:.25rem .5rem;cursor:pointer;}
h1{font-family:var(--serif);font-size:clamp(2rem,5vw,3.2rem);margin:2rem 0 .5rem;}
.cijfers{display:grid;grid-template-columns:repeat(auto-fit,minmax(8rem,1fr));
  border:1px solid var(--lijn);margin:1.5rem 0;}
.cijfer{padding:1rem;border-right:1px solid var(--lijn);}
.cijfer:last-child{border-right:0;}
.cijfer b{font-family:var(--serif);font-size:1.8rem;display:block;line-height:1;}
.cijfer span{font-family:var(--mono);font-size:.72rem;text-transform:uppercase;
  letter-spacing:.1em;color:var(--zacht);}
.tijdlijn{display:flex;width:100%;height:2.4rem;border:2px solid var(--inkt);
  border-radius:2px;overflow:hidden;margin:.5rem 0;}
.tijdlijn .sec{height:100%;min-width:2px;display:flex;align-items:center;
  justify-content:center;color:#fff;font-family:var(--mono);font-size:.7rem;
  text-shadow:0 1px 2px rgba(0,0,0,.5);overflow:hidden;white-space:nowrap;}
.legenda{font-family:var(--mono);font-size:.72rem;color:var(--zacht);margin:.25rem 0 2rem;}
.tabelwrap{overflow-x:auto;}
table{width:100%;border-collapse:collapse;}
th{font-family:var(--mono);font-size:.72rem;text-transform:uppercase;letter-spacing:.08em;
  color:var(--zacht);text-align:left;border-bottom:2px solid var(--inkt);padding:.4rem .6rem;}
td{padding:.35rem .6rem;border-bottom:1px solid var(--lijn);}
tr:hover td{background:var(--papier2);}
.tc{font-family:var(--mono);white-space:nowrap;}
.punt{display:inline-block;width:.7rem;height:.7rem;border-radius:2px;
  margin-right:.4rem;vertical-align:middle;}
.voet{border-top:2px solid var(--inkt);margin-top:2rem;padding-top:1rem;
  font-family:var(--mono);font-size:.72rem;color:var(--zacht);}
"""

_PREVIEW_JS = """
(function(){var k=document.getElementById('thema');if(!k)return;
function h(){var t=document.documentElement.getAttribute('data-thema');
  return t||(matchMedia('(prefers-color-scheme:dark)').matches?'donker':'licht');}
function z(t){document.documentElement.setAttribute('data-thema',t);
  k.textContent=t==='donker'?'○ light':'● dark';}
k.addEventListener('click',function(){z(h()==='donker'?'licht':'donker');});
k.textContent=h()==='donker'?'○ light':'● dark';})();
"""


def _esc(s) -> str:
    return _htmlmod.escape(str(s), quote=True)


def _mood_kleur(mood: str) -> str:
    return _MOOD_KLEUR.get(MOOD_ALIASSEN.get(mood, mood), "#7a7266")   # ook een sequence van voor de Engelse namen


def to_html(seq: dict, titel: str | None = None) -> str:
    """Render de cue-sequence als zelfstandige preview-HTML (geen dependencies)."""
    naam = titel or seq.get("name", "cue-sequence")
    secties = seq.get("sections", [])
    totaal_beats = sum(s["beats"] for s in secties) or 1

    tijdlijn = "".join(
        f'<div class="sec" style="flex:0 0 {s["beats"] / totaal_beats * 100:.3f}%;'
        f'background:{_mood_kleur(s["mood"])}" '
        f'title="{_esc(s["name"])} — {_esc(s["mood"])} ({s["beats"]} beats)">'
        f'{_esc(s["name"])}</div>'
        for s in secties
    )
    legenda = " · ".join(
        f'<span class="punt" style="background:{_mood_kleur(s["mood"])}"></span>'
        f'{_esc(s["name"])} [{_esc(s["mood"])}]'
        for s in secties
    )

    rijen = []
    for c in seq["cues"]:
        actief = sum(len(v) for v in c["levels"].values())
        rijen.append(
            "<tr>"
            f'<td class="tc">#{c["number"]}</td>'
            f'<td class="tc">{_esc(c["timecode"])}</td>'
            f'<td><span class="punt" style="background:{_mood_kleur(c["mood"])}"></span>'
            f'{_esc(c["section"])}</td>'
            f'<td>{_esc(c["mood"])}</td>'
            f'<td class="tc">{actief}</td>'
            "</tr>"
        )

    cijfers = [
        (str(len(seq["cues"])), "Cues"),
        (f'{seq["duration_s"]:g}s', "Duration"),
        (f'{seq["bpm"]:g}', "BPM"),
        (str(len(secties)), "Sections"),
    ]
    cijfer_html = "".join(f"<div class='cijfer'><b>{_esc(w)}</b><span>{_esc(l)}</span></div>"
                          for w, l in cijfers)

    return f"""<!DOCTYPE html>
<html lang="en" data-thema="">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cue preview — {_esc(naam)}</title>
<meta name="generator" content="showtools lib/cues.py">
<style>{_PREVIEW_CSS}</style>
</head>
<body>
<header class="kop wrap">
  <div class="merk">show<span>tools</span> · cue preview</div>
  <button class="knop" id="thema" type="button">● dark</button>
</header>
<main class="wrap">
  <h1>{_esc(naam)}</h1>
  <div class="cijfers">{cijfer_html}</div>
  <div class="tijdlijn" role="img" aria-label="Section timeline">{tijdlijn}</div>
  <p class="legenda">{legenda}</p>
  <div class="tabelwrap"><table>
    <thead><tr><th>Cue</th><th>Timecode</th><th>Section</th><th>Mood</th>
    <th>Channels active</th></tr></thead>
    <tbody>{"".join(rijen)}</tbody>
  </table></div>
  <p class="voet">Generated by showtools · lib/cues.py — deterministic
  cue generator on OFL fixture data. DMX universe = {DMX_SIZE} channels.</p>
</main>
<script>{_PREVIEW_JS}</script>
</body>
</html>
"""
