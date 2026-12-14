"""library.py — laden en indexeren van fixture-definities in OFL- en GDTF-formaat.

Zoekt data in deze volgorde:
  1. data/ofl/fixtures/<fabrikant>/<fixture>.json  (volledige dataset via fetch_data.py)
  2. data/gdtf/*.gdtf                               (geïmporteerd: showtools.py import gdtf/mvr;
                                                     key "<fabrikant>/<fixture>.gdtf", zie lib/gdtf.py)
  3. data/samples/*.json                            (meegeleverde voorbeelden)

Alleen Python-stdlib; geen dependencies.

OFL-modestructuur
-----------------
Een echte OFL-mode somt zijn kanalen NIET op als platte namen. De `channels`-lijst
van een mode kan drie soorten entries bevatten:

  * een string  → verwijst naar een kanaal in `availableChannels` (1 DMX-kanaal);
  * `null`      → een bewust gereserveerd/ongebruikt slot dat wél een DMX-adres
                  inneemt (telt als 1 kanaal — weggooien laat adressen verschuiven);
  * een insert-object `{"insert":"matrixChannels", ...}` → wordt per pixel (of per
                  pixelgroep) uitgevouwen met de `templateChannels` van de fixture,
                  waarbij `$pixelKey` door de pixelsleutel wordt vervangen.

`_resolve_mode_channels` vouwt dit alles uit tot een platte lijst kanaalnamen
(met `None` voor gereserveerde slots). De `footprint` = de lengte van die lijst en
is daarmee de correcte DMX-voetafdruk waarop de patchplanner adressen reserveert.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIRS = [ROOT / "data" / "ofl" / "fixtures", ROOT / "data" / "gdtf", ROOT / "data" / "samples"]

RESERVED = "(reserved)"  # weergave voor een null-slot


@dataclass
class Mode:
    name: str
    short_name: str
    # Uitgevouwen kanalen; None = gereserveerd slot (telt mee voor de footprint).
    channels: list = field(default_factory=list)

    @property
    def footprint(self) -> int:
        """Aantal DMX-kanalen dat deze mode inneemt (incl. gereserveerde slots)."""
        return len(self.channels)

    def channel_labels(self) -> list[str]:
        """Kanaalnamen voor weergave; gereserveerde slots als '(reserved)'."""
        return [c if c is not None else RESERVED for c in self.channels]


@dataclass
class Fixture:
    key: str                # "<fabrikant>/<fixture>"
    manufacturer: str
    name: str
    categories: list[str]
    modes: list[Mode]
    physical: dict
    source_file: Path
    # Keys die OFL naar deze fixture doorverwijst (`redirectTo`: hernoemd, of hetzelfde apparaat onder
    # een ander merk), en bij een GDTF de key van vóór 0.4.0 als die anders was (lib/gdtf.py:
    # oude_gdtf_key); find(), matches() en op_key() vinden de fixture ook daarmee. Zie _laad().
    oude_keys: list = field(default_factory=list, repr=False)
    # De naam van de fabrikant zoals OFL hem schrijft (manufacturers.json: 'Clay Paky'); leeg als die
    # er niet is. `manufacturer` is de mapnaam ('clay-paky').
    merknaam: str = field(default="", repr=False)

    @property
    def weight_kg(self) -> float | None:
        w = self.physical.get("weight")
        return float(w) if w is not None else None

    @property
    def power_w(self) -> float | None:
        p = self.physical.get("power")
        return float(p) if p is not None else None

    @property
    def beam_degrees(self) -> tuple[float, float] | None:
        lens = self.physical.get("lens") or {}
        deg = lens.get("degreesMinMax")
        if deg and len(deg) == 2:
            return float(deg[0]), float(deg[1])
        return None

    def mode(self, name_or_short: str) -> Mode | None:
        for m in self.modes:
            if name_or_short.lower() in (m.name.lower(), m.short_name.lower()):
                return m
        return None


# --------------------------------------------------------------------------- #
# OFL matrix-resolutie
# --------------------------------------------------------------------------- #
def _natural_key(s: str) -> list:
    """Natuurlijke sorteersleutel: 'LED 2' < 'LED 10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


def _matrix_pixel_coords(matrix: dict | None) -> list[tuple[int, int, int, str]] | None:
    """Alle pixels als (x, y, z, pixelKey); None als de matrixomvang onbekend is.

    Ondersteunt beide OFL-varianten:
      * `pixelKeys`  — 3D-array [z][y][x] met expliciete sleutels (null = geen pixel);
      * `pixelCount` — [X, Y, Z]; sleutels worden 1..N genummerd in XYZ-volgorde.
    """
    if not matrix:
        return None
    pixel_keys = matrix.get("pixelKeys")
    if pixel_keys is not None:
        coords = []
        for z, layer in enumerate(pixel_keys):
            for y, row in enumerate(layer):
                for x, key in enumerate(row):
                    if key is not None:
                        coords.append((x, y, z, key))
        return coords
    count = matrix.get("pixelCount")
    if count and len(count) == 3:
        cx, cy, cz = count
        coords = []
        n = 0
        for z in range(int(cz)):
            for y in range(int(cy)):
                for x in range(int(cx)):
                    n += 1
                    coords.append((x, y, z, str(n)))
        return coords
    return None


def _repeat_keys(repeat_for, matrix: dict | None) -> list[str] | None:
    """Sleutels waarover een matrix-insert herhaalt, in de juiste volgorde.

    `repeat_for` is:
      * een lijst  → expliciete pixel-/pixelgroep-sleutels (volgorde blijft);
      * "eachPixelGroup" → elke pixelgroep uit `matrix.pixelGroups`;
      * "eachPixelXYZ" / "eachPixelABC" / ... → elke pixel, gesorteerd op as-
        prioriteit (XYZ) of natuurlijk op sleutel (ABC / onbekend).
    Geeft None als de omvang niet te bepalen valt (→ fallback bij de aanroeper).
    """
    if isinstance(repeat_for, list):
        return [str(k) for k in repeat_for]
    if repeat_for == "eachPixelGroup":
        groups = (matrix or {}).get("pixelGroups") or {}
        return list(groups.keys())
    if isinstance(repeat_for, str) and repeat_for.startswith("eachPixel"):
        coords = _matrix_pixel_coords(matrix)
        if coords is None:
            return None
        order = repeat_for[len("eachPixel"):]
        if order and set(order) <= set("XYZ"):
            axis = {"X": 0, "Y": 1, "Z": 2}
            prio = [axis[c] for c in order]
            coords = sorted(coords, key=lambda t: tuple(t[p] for p in prio))
        else:  # eachPixelABC en onbekende varianten: natuurlijk op sleutel
            coords = sorted(coords, key=lambda t: _natural_key(t[3]))
        return [c[3] for c in coords]
    return None


def _expand_matrix_insert(entry: dict, matrix: dict | None) -> list:
    """Vouw één matrixChannels-insert uit tot concrete kanaalnamen.

    Een `null` in `templateChannels` is een ongebruikt slot (zo staat het in het OFL-schema) en
    blijft None, net als een `null` in de kanalenlijst van de mode. Voorheen werd het een kanaal
    dat "None" heette, één per pixel: de footprint klopte, maar er kon geen GDTF van gemaakt worden.

    Fallback: als de matrixomvang onbekend is (geen bruikbare `matrix`-definitie),
    behandelen we de insert als één enkele pixel — dan blijft de footprint gelijk
    aan het aantal templateChannels i.p.v. te crashen of naar 0 te vallen.
    """
    templates = entry.get("templateChannels") or []
    keys = _repeat_keys(entry.get("repeatFor"), matrix)
    if keys is None:
        keys = ["1"]  # fallback: onbekende matrixomvang → één pixel
    order = entry.get("channelOrder", "perPixel")

    def naam(tpl, key):
        return None if tpl is None else str(tpl).replace("$pixelKey", str(key))

    if order == "perChannel":
        return [naam(tpl, key) for tpl in templates for key in keys]
    return [naam(tpl, key) for key in keys for tpl in templates]   # perPixel (default)


def _resolve_mode_channels(mode: dict, matrix: dict | None) -> list:
    """Zet de `channels` van een OFL-mode om naar een platte lijst kanaalnamen.

    Strings blijven staan (verwijzing naar availableChannels), `null` wordt een
    gereserveerd slot (None, telt als 1 kanaal), matrix-inserts worden uitgevouwen.
    """
    resolved: list = []
    for entry in mode.get("channels") or []:
        if entry is None:
            resolved.append(None)
        elif isinstance(entry, str):
            resolved.append(entry)
        elif isinstance(entry, dict) and entry.get("insert") == "matrixChannels":
            resolved.extend(_expand_matrix_insert(entry, matrix))
        else:
            # Onbekend insert-type: reserveer één slot i.p.v. het adresplan te breken.
            resolved.append(None)
    return resolved


# --------------------------------------------------------------------------- #
# Fixture-parsing
# --------------------------------------------------------------------------- #
def _parse_fixture(path: Path, manufacturer: str) -> Fixture | None:
    """Een OFL-fixture uit `path`, of None als het bestand geen bruikbare fixture is.

    Een onleesbaar bestand (geen UTF-8, geen JSON) of een JSON met een andere vorm (geen object,
    `modes` geen lijst van objecten, een naam die geen tekst is) wordt overgeslagen, zoals een kapot
    GDTF: anders liet één bestand van buiten elk commando vallen. OFL-redirects (alleen `name` en
    `redirectTo`) hebben geen modes en vallen hier ook af.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):   # ValueError: ook JSONDecodeError en UnicodeDecodeError
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
        return None
    modes_raw = raw.get("modes")
    if not isinstance(modes_raw, list) or not all(isinstance(m, dict) for m in modes_raw):
        return None
    categories = raw.get("categories", [])
    physical = raw.get("physical") or {}
    if not isinstance(categories, list) or not isinstance(physical, dict):
        return None
    matrix = raw.get("matrix")
    modes = [
        Mode(
            name=m.get("name", "?"),
            short_name=m.get("shortName", m.get("name", "?")),
            channels=_resolve_mode_channels(m, matrix),
        )
        for m in modes_raw
    ]
    return Fixture(
        key=f"{manufacturer}/{path.stem}",
        manufacturer=manufacturer,
        name=raw["name"],
        categories=categories,
        modes=modes,
        physical=physical,
        source_file=path,
    )


# Cache van load_library(): de vingerafdruk van de datamappen en de fixtures die erbij horen.
_CACHE: dict = {"vingerafdruk": None, "fixtures": []}


def _vingerafdruk(data_dirs: list[Path]) -> tuple:
    """Pad, mtime en grootte van elk JSON-bestand: alleen stat, geen JSON lezen.

    Kost op 655 OFL-bestanden een fractie van het parsen, en verandert zodra er een
    bestand bijkomt, verdwijnt of wijzigt.
    """
    uit = []
    for data_dir in data_dirs:
        if not data_dir.is_dir():
            uit.append((str(data_dir), None))
            continue
        bestanden = []
        for path in sorted([*data_dir.rglob("*.json"), *data_dir.rglob("*.gdtf")]):
            try:
                st = path.stat()
            except OSError:
                continue
            bestanden.append((str(path), st.st_mtime_ns, st.st_size))
        uit.append((str(data_dir), tuple(bestanden)))
    return tuple(uit)


def load_library() -> list[Fixture]:
    """Laad alle fixtures. Volledige dataset wint van samples bij dubbele keys.

    Gecachet: zolang er in de datamappen niets verandert, komen dezelfde Fixture-objecten
    terug zonder opnieuw te parsen. De web-UI roept dit per verzoek aan; met de volledige
    OFL-set (647 fixtures) kostte dat ~0,6 s per aanroep. Een nieuw, verwijderd of gewijzigd
    bestand (mtime of grootte) laadt alles opnieuw.
    """
    vingerafdruk = _vingerafdruk(DATA_DIRS)
    if _CACHE["vingerafdruk"] != vingerafdruk:
        _CACHE["fixtures"] = _laad(DATA_DIRS)
        _CACHE["vingerafdruk"] = vingerafdruk
    return list(_CACHE["fixtures"])


def _laad(data_dirs: list[Path]) -> list[Fixture]:
    from . import gdtf  # hier: gdtf importeert Fixture en Mode uit deze module

    fixtures: dict[str, Fixture] = {}
    doorverwijzingen: dict[str, str] = {}   # oude key → redirectTo (OFL)
    for data_dir in reversed(data_dirs):  # samples eerst, volledige dataset overschrijft
        if not data_dir.is_dir():
            continue
        merknamen = _merknamen(data_dir / "manufacturers.json")
        for path in sorted(data_dir.rglob("*.json")):
            if path.name == "manufacturers.json":
                continue
            manufacturer = path.parent.name if path.parent != data_dir else "samples"
            fx = _parse_fixture(path, manufacturer)
            if fx:
                fx.merknaam = merknamen.get(manufacturer, "")
                fixtures[fx.key] = fx
            elif manufacturer != "samples":
                naar = _doorverwijzing(path)
                if naar:
                    doorverwijzingen[f"{manufacturer}/{path.stem}"] = naar
        # Geïmporteerde GDTF-bestanden (showtools.py import gdtf); een kapot of onveilig
        # bestand wordt overgeslagen, zoals een onleesbaar OFL-bestand.
        for path in sorted(data_dir.rglob("*.gdtf")):
            try:
                fx = gdtf.lees_gdtf(path)
            except (ValueError, OSError):
                continue
            fixtures[fx.key] = fx
    # De oude key van een GDTF die nu de key van een andere fixture is: die andere gaat voor, zoals bij
    # een OFL-doorverwijzing.
    for fx in fixtures.values():
        fx.oude_keys[:] = [k for k in fx.oude_keys if k not in fixtures]
    _koppel_doorverwijzingen(fixtures, doorverwijzingen)
    return list(fixtures.values())


def _merknamen(path: Path) -> dict:
    """{mapnaam: naam} uit OFL's manufacturers.json ('clay-paky' → 'Clay Paky'); {} zonder."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v["name"] for k, v in data.items() if isinstance(v, dict) and isinstance(v.get("name"), str)}


def _doorverwijzing(path: Path) -> str | None:
    """De key uit een OFL-doorverwijzing (een bestand met alleen `name` en `redirectTo`), of None."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    naar = raw.get("redirectTo") if isinstance(raw, dict) else None
    return naar if isinstance(naar, str) and "/" in naar else None


def _koppel_doorverwijzingen(fixtures: dict, doorverwijzingen: dict) -> None:
    """Zet elke oude key bij de fixture waar OFL naar verwijst, ook via een tussenstap.

    De 13 doorverwijzingen in de OFL-set (bv. cameo/ts60 → cameo/ts-60-rgbw)
    werden overgeslagen, en de oude key was dan "niet gevonden", ook in een plan. Een rondje of een
    doel dat er niet is, blijft niet gevonden; een echte fixture met die key gaat altijd voor.
    """
    for oud, naar in doorverwijzingen.items():
        gezien = {oud}
        while naar in doorverwijzingen and naar not in gezien:
            gezien.add(naar)
            naar = doorverwijzingen[naar]
        doel = fixtures.get(naar)
        if doel is not None and oud not in fixtures:
            doel.oude_keys.append(oud)


_KEYVORM = re.compile(r"[a-z0-9][a-z0-9_.-]*/[a-z0-9][a-z0-9_.-]*")


def lijkt_key(term: str) -> bool:
    """True als `term` de vorm van een key heeft: 'fabrikant/fixture', zonder spaties."""
    return bool(_KEYVORM.fullmatch(term.lower()))


def matches(library: list[Fixture], key_or_name: str) -> list[Fixture]:
    """Alle fixtures die bij `key_or_name` passen, gesorteerd op key.

    Van precies naar ruim, en de eerste stap met treffers wint: exacte key (altijd
    uniek), dan exacte naam, dan een deel van naam of key. Een exacte naam kan bij
    meerdere fabrikanten horen: 'LED Par 56' bestaat in de OFL-set bij lightmaxx én
    stairville, met 4 en 7 kanalen.

    Heeft de term de vorm van een key, dan telt alleen de exacte key (of een key die OFL
    doorverwijst). 'eurolite/led-par-56' bestaat niet en werd stil 'eurolite/led-par-56-tcl', de
    enige key die hem bevat: een ander apparaat in de patch zonder dat iemand het zag. Welke keys
    de term bevatten, voor de melding: lijkt_op().
    """
    low = key_or_name.lower()
    stappen = (
        lambda fx: fx.key.lower() == low or low in (k.lower() for k in fx.oude_keys),
        lambda fx: fx.name.lower() == low,
        lambda fx: low in fx.name.lower() or low in fx.key.lower(),
    )
    for stap in stappen[:1] if lijkt_key(low) else stappen:
        hits = [fx for fx in library if stap(fx)]
        if hits:
            return sorted(hits, key=lambda fx: fx.key.lower())
    return []


def lijkt_op(library: list[Fixture], term: str, maximum: int = 5) -> str:
    """Voor een 'niet gevonden': '' of een zin met de keys die een key-vormige `term` bevatten."""
    low = term.lower()
    if not lijkt_key(low):
        return ""
    keys = sorted(fx.key for fx in library if low in fx.key.lower())
    if not keys:
        return ""
    meer = f", and {len(keys) - maximum} more" if len(keys) > maximum else ""
    return f"a key must be exact; keys that contain it: {', '.join(keys[:maximum])}{meer}"


def find(library: list[Fixture], key_or_name: str) -> Fixture | None:
    """De ene fixture die bij `key_or_name` past, of None als er geen of meerdere zijn.

    Bij meerdere koos dit vroeger stil de eerste exacte naam; welke het zijn, geeft
    matches().
    """
    hits = matches(library, key_or_name)
    return hits[0] if len(hits) == 1 else None


def op_key(library: list[Fixture], key: str) -> Fixture | None:
    """De fixture met precies deze key (hoofdletters tellen niet), of None.

    Voor de key in een patchregel. find() zoekt ruim, voor wat een mens intypt: een key die hier
    niet bestaat (een plan van een andere machine) werd daarmee stil een fixture waarvan de naam of
    key het woord bevat, met een andere kanaalindeling. Een key die OFL doorverwijst (`redirectTo`,
    zie Fixture.oude_keys) vindt wel de fixture zelf: OFL zegt waar hij staat, dat is geen gok.
    """
    low = key.lower()
    for fx in library:
        if fx.key.lower() == low:
            return fx
    for fx in library:
        if low in (k.lower() for k in fx.oude_keys):
            return fx
    return None
