#!/usr/bin/env python3
"""showtools — open fixture finder and DMX patch planner on Open Fixture Library data.

Usage:
  showtools.py fetch                          download the data set (needs internet)
  showtools.py search [query] [filters]       search fixtures
  showtools.py show <fixture> [--mode NAME]   details and channel list
  showtools.py patch new <plan.json> --name "Hall A"
  showtools.py patch add <plan.json> <fixture> <mode> [--count N] [--universe U]
                                              [--address A] [--label TEXT]
                                              [--position X Y Z] [--step DX DY DZ]
  showtools.py patch pos <plan.json> <universe> <address> X Y Z | --clear
  showtools.py patch move <plan.json> <universe> <address> <new_address> [--to-universe U]
  showtools.py patch remove <plan.json> <universe> <address>
  showtools.py patch show <plan.json>
  showtools.py patch csv <plan.json> [-o patch.csv]
  showtools.py cue gen <plan.json> <show.json> [-o cues.json] [--per beat|bar|section]
  showtools.py cue show <cues.json>
  showtools.py cue csv <cues.json> [-o cues.csv]
  showtools.py cue html <cues.json> [-o preview.html] [--title TEXT]
  showtools.py throw <fixture> --distance M [--angle DEG] [--lumen LM] [--diameter M]
  showtools.py import gdtf <type.gdtf> [--to DIR]
  showtools.py import mvr <rig.mvr> -o <plan.json> [--name TEXT]
  showtools.py export mvr|ma2|hog <plan.json> -o <file> [--first-id N] [--no-gdtf]
  showtools.py serve [--port 8600] [--plans DIR]
                                              local web UI
  showtools.py mcp [--plans DIR]              MCP server over stdio

Python 3.9+ standard library only. Data: Open Fixture Library (MIT), plus your own GDTF files.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

# De Windows-console gebruikt standaard cp1252 en kan Unicode zoals → of × niet
# encoden; zonder deze fix crasht bv. 'patch add' met een UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.library import DATA_DIRS, load_library, find, lijkt_key, lijkt_op, matches  # noqa: E402
from lib.search import search, fixture_row, compare  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib import cues as cuelib  # noqa: E402
from lib import photometry  # noqa: E402
from lib.positie import tekst_m as positie_tekst  # noqa: E402
from lib.opties import Parser, markeer_alias  # noqa: E402


def _niet_eenduidig(lib, term: str, commando: str) -> int:
    """Meld 'niet gevonden' of de kandidaten op stderr; altijd exit 1."""
    hits = matches(lib, term)
    if not hits:
        bijna = lijkt_op(lib, term)
        print(f"not found: {term} ({bijna or 'find the key with: showtools.py search <words>'})", file=sys.stderr)
        return 1
    print(f"several fixtures match '{term}' ({len(hits)}):", file=sys.stderr)
    for kandidaat in hits[:25]:
        print(f"  {kandidaat.key:<40}  {kandidaat.name}", file=sys.stderr)
    if len(hits) > 25:
        print(f"  … and {len(hits) - 25} more; make the search term more specific", file=sys.stderr)
    print(f"use the key, for example: showtools.py {commando} {hits[0].key}", file=sys.stderr)
    return 1


def _bundel(beam) -> str:
    """'7–58°' voor een zoom, '80°' voor een vaste bundel ('80–80°' las als een fout)."""
    return f"{beam[0]:g}°" if beam[0] == beam[1] else f"{beam[0]:g}–{beam[1]:g}°"


def _fout(e: Exception) -> str:
    """Een fout als één regel. Een pad dat ontbreekt zonder '[Errno 2]': het bestand, of de map waarin het moest komen."""
    if isinstance(e, FileNotFoundError) and e.filename:
        pad = Path(str(e.filename))
        if not pad.parent.is_dir():
            return f"the directory {pad.parent} does not exist"
        return f"file not found: {pad}"
    return str(e)


def cmd_search(args) -> int:
    lib = load_library()
    hits = search(
        lib,
        query=args.query or "",
        category=args.category,
        manufacturer=args.manufacturer,
        max_weight=args.max_weight,
        max_power=args.max_power,
        max_channels=args.max_channels,
        min_beam=args.min_beam,
        max_beam=args.max_beam,
    )
    if args.json:
        print(json.dumps(compare(hits), indent=2, ensure_ascii=False))
        return 0
    if not hits:
        categorieen = sorted({c for fx in lib for c in fx.categories})
        if args.category and not any(args.category.lower() in c.lower() for c in categorieen):
            print(f"no category contains '{args.category}'. The categories: {', '.join(categorieen)}")
        elif DATA_DIRS[0].is_dir():
            print("no fixtures found")
        else:
            # Alleen zonder de OFL-set: met de set erbij stuurde deze tip iemand met een tikfout de verkeerde kant op.
            print("no fixtures found in the example fixtures — for the full OFL data set, run: showtools.py fetch")
        return 1
    print(f"{len(hits)} fixture(s):")
    for fx in hits:
        beam = fx.beam_degrees
        parts = [
            f"{fx.key:<40}",
            f"{fx.weight_kg or '?':>6} kg",
            f"{fx.power_w or '?':>6} W",
            f"beam {_bundel(beam)}" if beam else "beam ?",
            "modes: " + ", ".join(f"{m.short_name}({m.footprint})" for m in fx.modes),
        ]
        print("  " + "  ".join(parts))
    return 0


def cmd_show(args) -> int:
    lib = load_library()
    fx = find(lib, args.fixture)
    if fx is None:
        return _niet_eenduidig(lib, args.fixture, "show")
    if args.mode and fx.mode(args.mode) is None:
        print(f"error: unknown mode '{args.mode}' for {fx.name}. Options: {patchlib.mode_opties(fx)}", file=sys.stderr)
        return 1
    print(f"{fx.manufacturer} — {fx.name}  ({fx.key})")
    print(f"categories  : {', '.join(fx.categories) or '-'}")
    print(f"weight      : {fx.weight_kg or '?'} kg   power: {fx.power_w or '?'} W")
    beam = fx.beam_degrees
    if beam:
        print(f"beam        : {_bundel(beam)}")
    for m in fx.modes:
        marker = " ← " + args.mode if args.mode and fx.mode(args.mode) is m else ""
        print(f"\nmode {m.name} [{m.short_name}] — {m.footprint} channels{marker}")
        for i, ch in enumerate(m.channel_labels(), start=1):
            print(f"  {i:>3}  {ch}")
    return 0


def _bestaat_al(path: Path) -> bool:
    """True, met een regel op stderr, als er al een bestand staat waar een nieuw plan zou komen.

    Een nieuw plan (`patch new`, `import mvr -o`) wist nooit een oud, zoals de web-UI en de
    MCP-server dat al weigeren (lib/plannen.py).
    """
    if path.exists():
        print(f"error: {path} already exists; choose another name, or remove it first", file=sys.stderr)
        return True
    return False


def _schrijf_csv(pad, tekst: str) -> None:
    """Schrijf een CSV met de regeleinden die erin staan (\\r\\n, zoals de csv-module ze maakt).

    In tekstmodus maakte Windows van elke \\n nog een \\r\\n: het bestand kreeg \\r\\r\\n, en wie het
    weer inleest ziet een lege rij tussen elke twee rijen.
    """
    with open(pad, "w", encoding="utf-8", newline="") as f:
        f.write(tekst)


def _druk_csv(tekst: str) -> None:
    """Een CSV naar stdout, met dezelfde bytes als in een bestand: op Windows zet de uitvoerlaag de
    \\r al voor elke \\n, dus daar gaat alleen de \\n erin."""
    sys.stdout.write(tekst.replace("\r\n", "\n") if os.linesep == "\r\n" else tekst)


def cmd_patch(args) -> int:
    path = Path(args.plan)
    if args.patch_cmd == "new":
        if _bestaat_al(path):
            return 1
        patchlib.save_plan(patchlib.new_plan(args.name or path.stem), path)
        print(f"new plan: {path}")
        return 0
    try:
        plan = patchlib.load_plan(path)
    except FileNotFoundError:
        met_json = path.with_name(path.name + ".json")
        if not path.suffix and met_json.is_file():   # `patch show theater` naast theater.json
            print(f"error: plan not found: {path}. Did you mean {met_json}?", file=sys.stderr)
        elif lijkt_key(args.plan) and matches(load_library(), args.plan):
            # `patch add <fixture> <mode> <plan>`: de tip was een plan te maken dat naar de fixture heet.
            print(f"error: plan not found: {args.plan}. That is a fixture: the plan file comes first,"
                  f" as in 'showtools.py patch {args.patch_cmd} <plan> …'", file=sys.stderr)
        else:
            print(f"error: plan not found: {path} (make one with: showtools.py patch new {path})", file=sys.stderr)
        return 1
    if args.patch_cmd == "add":
        try:
            added = patchlib.add_fixture(
                plan, args.fixture, args.mode,
                count=args.count, universe=args.universe,
                label=args.label, address=args.address,
                positie=args.positie, stap=args.stap,
            )
        except ValueError as e:  # onbekende of dubbelzinnige fixture, onbekende mode, vol, positie
            print(f"error: {e}", file=sys.stderr)
            return 1
        patchlib.save_plan(plan, path)
        for e in added:
            end = e["address"] + e["footprint"] - 1
            plek = f" @ {positie_tekst(e['position'])}" if "position" in e else ""
            print(f"patched: {e['label']} → universe {args.universe}, address {e['address']}-{end}{plek}")
        return 0
    if args.patch_cmd == "pos":
        if args.wis == bool(args.xyz) or (args.xyz and len(args.xyz) != 3):
            print("error: give x y z in meters, or --clear", file=sys.stderr)
            return 1
        try:
            regels = patchlib.zet_positie(plan, args.universe, args.adres, None if args.wis else args.xyz)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        patchlib.save_plan(plan, path)
        for e in regels:
            plek = positie_tekst(e["position"]) if "position" in e else "no position"
            print(f"{e['label']}: {plek}")
        return 0
    if args.patch_cmd in ("move", "remove"):
        try:
            if args.patch_cmd == "move":
                e = patchlib.move_entry(plan, args.universe, args.adres, args.nieuw_adres, args.naar_universe)
            else:
                e = patchlib.remove_entry(plan, args.universe, args.adres)
        except ValueError as fout:   # geen fixture op dat adres, overlap, buiten 1-512
            print(f"error: {fout}", file=sys.stderr)
            return 1
        patchlib.save_plan(plan, path)
        end = e["address"] + e["footprint"] - 1
        if args.patch_cmd == "move":
            doel = args.naar_universe if args.naar_universe is not None else args.universe
            print(f"moved: {e['label']} → universe {doel}, address {e['address']}-{end}")
        else:
            print(f"removed: {e['label']} (universe {args.universe}, address {e['address']}-{end})")
        return 0
    if args.patch_cmd == "show":
        print(patchlib.plan_summary(plan, library=load_library()))
        return 0
    if args.patch_cmd == "csv":
        out = patchlib.to_csv(plan)
        if args.output:
            _schrijf_csv(args.output, out)
            print(f"written: {args.output}")
        else:
            _druk_csv(out)
        return 0
    return 2


def cmd_cue(args) -> int:
    if args.cue_cmd == "gen":
        plan = patchlib.load_plan(Path(args.plan))
        show = json.loads(Path(args.show).read_text(encoding="utf-8"))
        seq = cuelib.generate(plan, show, per=args.per)
        if args.output:
            cuelib.save_sequence(seq, Path(args.output))
            print(f"cue sequence written: {args.output}  "
                  f"({len(seq['cues'])} cues, {seq['duration_s']:g}s)")
        else:
            print(json.dumps(seq, indent=2, ensure_ascii=False))
        return 0
    seq = cuelib.load_sequence(Path(args.sequence))
    if args.cue_cmd == "show":
        print(cuelib.sequence_summary(seq))
        return 0
    if args.cue_cmd == "csv":
        out = cuelib.to_csv(seq)
        if args.output:
            _schrijf_csv(args.output, out)
            print(f"written: {args.output}")
        else:
            _druk_csv(out)
        return 0
    if args.cue_cmd == "html":
        out = cuelib.to_html(seq, titel=args.titel)
        target = Path(args.output) if args.output else Path(args.sequence).with_suffix(".html")
        target.write_text(out, encoding="utf-8")
        print(f"preview written: {target}")
        return 0
    return 2


def cmd_throw(args) -> int:
    lib = load_library()
    fx = find(lib, args.fixture)
    if fx is None:
        return _niet_eenduidig(lib, args.fixture, "throw")
    try:
        t = photometry.throw_tabel(fx, args.afstand, hoeken=args.hoek, lumen=args.lumen,
                                   gewenste_diameter=args.diameter)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(t, indent=2, ensure_ascii=False))
        return 0
    lumen = f"{t['lumen']:g} lm ({t['lumen_source']})" if t["lumen"] else "lumens unknown"
    soort = "beam" if t["zoom"][0] == t["zoom"][1] else "zoom"
    print(f"{fx.name} ({fx.key}) — {soort} {_bundel(t['zoom'])}, {lumen}")
    print(f"at {t['distance_m']:g} m:")
    print(f"  {'angle':>7}  {'diameter':>9}  {'area':>10}  {'lux (estimate)':>15}")
    for r in t["rows"]:
        # Duizendtallen met een spatie: decimalen zijn hier punten, dus "116.108" zou 116,1 lezen.
        lx = f"{r['lux']:,.0f}".replace(",", " ") if r["lux"] is not None else "?"
        print(f"  {r['angle']:>6g}°  {r['diameter_m']:>7.2f} m  {r['area_m2']:>8.1f} m²  {lx:>15}")
    if t["skipped"]:
        grenzen = " and ".join(f"{h:g}°" for h in t["skipped"])
        print(f"{grenzen} from the data skipped: the formula needs more than 0 and less than 180°")
    if t.get("for_diameter"):
        v = t["for_diameter"]
        oordeel = "within the zoom range" if v["fits"] else "outside the zoom range"
        print(f"for {v['diameter_m']:g} m at {t['distance_m']:g} m: {v['angle']:.1f}° needed — {oordeel}")
    if t["lux_reason"]:
        print(f"lux: {t['lux_reason']}; give the luminous flux with --lumen")
    else:
        print("lux: estimate for an even beam (lumens ÷ solid angle of the beam ÷ distance²), not a measurement")
    return 0


def _gdtf_doel(map_: Path, fx, data: bytes) -> Path:
    """Waar een GDTF komt: een eigen, veilige naam (nooit de naam uit een archief).

    Staat daar al een ander GDTF (een andere revisie van hetzelfde type: zelfde fabrikant, naam en
    key), dan ValueError. Overschrijven gaf plannen die met het oude gemaakt zijn stil een andere
    footprint. Hetzelfde bestand nog een keer mag. Een type zonder fabrikant of naam stond vóór 0.4.0
    onder 'onbekend@…' (lib/gdtf.py: oude_gdtf_key): dat bestand telt ook mee.
    """
    from lib.gdtf import slug
    doel = map_ / f"{slug(fx.manufacturer)}@{slug(fx.name)}.gdtf"
    oud = [map_ / k.replace("/", "@") for k in fx.oude_keys if k.endswith(".gdtf")]
    for pad in [doel, *oud]:
        if pad.is_file():
            if pad.read_bytes() != data:
                raise ValueError(f"a different GDTF for '{fx.manufacturer} {fx.name}' already exists: {pad}."
                                 " Remove or rename it first, or choose another directory")
            return pad
    return doel


def _installeer_gdtf(map_: Path, fx, data: bytes) -> Path:
    """Bewaar een GDTF in `map_` (zie _gdtf_doel)."""
    doel = _gdtf_doel(map_, fx, data)
    map_.mkdir(parents=True, exist_ok=True)
    doel.write_bytes(data)
    return doel


def cmd_import(args) -> int:
    from lib import gdtf as gdtflib
    from lib import mvr as mvrlib
    try:
        if args.import_cmd == "gdtf":
            bron = Path(args.bestand)
            fx = gdtflib.lees_gdtf(bron)
            doel = _installeer_gdtf(Path(args.naar), fx, bron.read_bytes())
            print(f"imported: {fx.key} — {fx.manufacturer} {fx.name}")
            for m in fx.modes:
                print(f"  mode {m.name}: {m.footprint} channels")
            print(f"saved: {doel}")
            return 0
        if _bestaat_al(Path(args.output)):
            return 1
        uit = mvrlib.mvr_naar_plan(Path(args.bestand), args.naam or Path(args.bestand).stem)
        doelen: dict = {}
        for archiefnaam, data in uit.gdtf.items():   # eerst alles toetsen: niets half installeren
            doel = _gdtf_doel(Path(args.gdtf_naar), uit.fixtures[archiefnaam], data)
            if doelen.setdefault(doel, data) != data:
                raise ValueError(f"the MVR contains two different GDTF files that would both become {doel.name}")
        for archiefnaam, data in uit.gdtf.items():
            _installeer_gdtf(Path(args.gdtf_naar), uit.fixtures[archiefnaam], data)
        patchlib.save_plan(uit.plan, Path(args.output))
        regels = sum(len(v) for v in uit.plan["universes"].values())
        print(f"plan written: {args.output} — {regels} entries, {len(uit.gdtf)} GDTF type(s) installed")
        if uit.ofl:
            print(f"  {len(uit.ofl)} GDTF type(s) made by showtools recognized and mapped back to the OFL fixture"
                  f" ({', '.join(sorted(set(uit.ofl.values())))}); not installed again")
        for melding in uit.meldingen:
            print(f"  warning: {melding}")
        print(patchlib.plan_summary(uit.plan))
        return 0
    except BrokenPipeError:   # de lezer stopte: dat regelt _start, het is geen fout van de import
        raise
    except (ValueError, OSError) as e:
        print(f"error: {_fout(e)}", file=sys.stderr)
        return 1


def cmd_export(args) -> int:
    from lib import export as exportlib
    try:
        plan = patchlib.load_plan(Path(args.plan))
        if args.tafel == "mvr":
            uit = exportlib.plan_naar_mvr(plan, Path(args.output), eerste_id=args.eerste_id,
                                          gdtf_maken=not args.geen_gdtf)
            print(f"MVR written: {args.output} — {uit.fixtures} fixtures, {len(uit.gdtf)} GDTF type(s) embedded")
            for melding in uit.meldingen:
                print(f"  warning: {melding}")
            if uit.gemaakt:
                print(f"{len(uit.gemaakt)} GDTF type(s) made from the OFL data (not a manufacturer file):")
                for naam in uit.gemaakt:
                    print(f"  {naam}")
                print("  With these, grandMA3 patches the fixtures right away on Partial Show Read. Prefer a type from"
                      " the MA library? Choose it in Prepare, or export with --no-gdtf.")
            if uit.zonder_gdtf:
                print(f"{len(uit.zonder_gdtf)} fixture(s) without a GDTF (the MVR spec allows that):")
                for regel in uit.zonder_gdtf:
                    print(f"  {regel}")
                print("  grandMA3 only patches them once they have a type: on Partial Show Read, give them a type"
                      " in Prepare (column Fixture Type, which shows '1 MISSING'). Then address and position come in"
                      " correctly (tested in grandMA3 onPC 2.5.1.0, see docs/TESTING.md). Or patch them by hand.")
            return 0
        _schrijf_csv(args.output, exportlib.patchsheet(plan, args.tafel, eerste_id=args.eerste_id))
        tafel = {"ma2": "grandMA2", "hog": "Hog"}[args.tafel]
        print(f"patch sheet written: {args.output} — one command line per fixture for {tafel};"
              " the fixtures must already exist on the console, with this ID and the right type")
        return 0
    except BrokenPipeError:
        raise
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as e:
        print(f"error: {_fout(e)}", file=sys.stderr)
        return 1


def cmd_fetch(args) -> int:
    import fetch_data
    return fetch_data.main()


def cmd_serve(args) -> int:
    from lib.plannen import standaard_planmap
    from web.server import serve
    return serve(port=args.port, plannen=Path(args.plannen) if args.plannen else standaard_planmap())


def cmd_mcp(args) -> int:
    from lib.mcpserver import serve_stdio
    from lib.plannen import standaard_planmap
    return serve_stdio(Path(args.plannen) if args.plannen else standaard_planmap())


def _optie(parser, engels: str, oud: str, *, required: bool = False, **kw):
    """Optie `engels` (gedocumenteerd) met de oude Nederlandse naam `oud` als verborgen alias.

    De alias heeft dezelfde dest, type, nargs, action en default, maar staat niet in --help, zodat
    oude scripts blijven werken. argparse kent geen verplichte optie met twee losse namen: met
    `required` komen beide in een verplichte groep waarvan er één moet; de usage toont dan alleen
    de Engelse naam, zonder haken. Een afkorting die alleen deze twee namen raakt, is de Engelse
    optie (zie lib/opties.py).
    """
    doel = parser.add_mutually_exclusive_group(required=True) if required else parser
    actie = doel.add_argument(engels, **kw)
    alias = {k: v for k, v in kw.items() if k not in ("help", "metavar", "dest")}
    markeer_alias(doel.add_argument(oud, dest=actie.dest, help=argparse.SUPPRESS, **alias), actie)
    return actie


def main() -> int:
    from lib.export import VERSIE
    p = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"showtools {VERSIE}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="search fixtures")
    s.add_argument("query", nargs="?", default="", help="words in the name, manufacturer or category")
    s.add_argument("--category", metavar="NAME",
                   help="an OFL category or part of its name, such as 'Moving Head', 'Color Changer', 'Blinder' or 'Strobe'")
    s.add_argument("--manufacturer", metavar="NAME", help="the manufacturer, or part of its name")
    s.add_argument("--max-weight", type=float, metavar="KG", help="weighs at most KG kilograms")
    s.add_argument("--max-power", type=float, metavar="W", help="draws at most W watts")
    s.add_argument("--max-channels", type=int, metavar="N", help="the smallest mode has at most N channels")
    s.add_argument("--max-beam", type=float, metavar="DEG", help="can go at least this narrow (smallest beam angle ≤ DEG°)")
    s.add_argument("--min-beam", type=float, metavar="DEG", help="can go at least this wide (largest beam angle ≥ DEG°)")
    s.add_argument("--json", action="store_true", help="print the result as JSON")
    s.set_defaults(fn=cmd_search)

    s = sub.add_parser("show", help="fixture details")
    s.add_argument("fixture")
    s.add_argument("--mode", metavar="NAME", help="mark this mode in the list (its name or its short name)")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("patch", help="DMX patch planner")
    ps = s.add_subparsers(dest="patch_cmd", required=True)
    pn = ps.add_parser("new", help="create an empty patch plan")
    pn.add_argument("plan"); pn.add_argument("--name", help="name of the plan (default: the file name)")
    pa = ps.add_parser("add", help="patch one or more fixtures")
    pa.add_argument("plan"); pa.add_argument("fixture"); pa.add_argument("mode")
    pa.add_argument("--count", type=int, default=1, metavar="N", help="how many fixtures (default 1)")
    pa.add_argument("--universe", type=int, default=1, metavar="U", help="DMX universe (default 1)")
    pa.add_argument("--address", type=int, help="start address (default: the first free block)")
    pa.add_argument("--label", metavar="TEXT",
                    help="label; each fixture gets it with a number: 'TEXT 1', 'TEXT 2' (default: the fixture name)")
    _optie(pa, "--position", "--positie", dest="positie", type=float, nargs=3, metavar=("X", "Y", "Z"),
           help="position of the first fixture in meters (for the MVR export); Z is the height")
    _optie(pa, "--step", "--stap", dest="stap", type=float, nargs=3, metavar=("DX", "DY", "DZ"),
           help="distance between consecutive fixtures in meters (with --count)")
    pp = ps.add_parser("pos", help="set or clear the position of a fixture (meters)")
    pp.add_argument("plan"); pp.add_argument("universe", type=int)
    pp.add_argument("adres", type=int, metavar="address", help="start address of the fixture")
    pp.add_argument("xyz", type=float, nargs="*", metavar="X Y Z")
    _optie(pp, "--clear", "--wis", dest="wis", action="store_true", help="remove the position (and orientation)")
    pm = ps.add_parser("move", help="move a fixture to another address or universe")
    pm.add_argument("plan"); pm.add_argument("universe", type=int)
    pm.add_argument("adres", type=int, metavar="address", help="start address of the fixture")
    pm.add_argument("nieuw_adres", type=int, metavar="new_address", help="the new start address")
    pm.add_argument("--to-universe", dest="naar_universe", type=int, metavar="U",
                    help="the universe to move it to (default: it stays in its universe)")
    pr = ps.add_parser("remove", help="remove a fixture from the plan")
    pr.add_argument("plan"); pr.add_argument("universe", type=int)
    pr.add_argument("adres", type=int, metavar="address", help="start address of the fixture")
    pw = ps.add_parser("show", help="overview per universe"); pw.add_argument("plan")
    pc = ps.add_parser("csv", help="the plan as a CSV patch sheet")
    pc.add_argument("plan"); pc.add_argument("-o", "--output")
    s.set_defaults(fn=cmd_patch)

    s = sub.add_parser("cue", help="light pattern generator / show control sync")
    cs = s.add_subparsers(dest="cue_cmd", required=True)
    cg = cs.add_parser("gen", help="generate a cue sequence from a plan and a show description")
    cg.add_argument("plan"); cg.add_argument("show")
    cg.add_argument("-o", "--output")
    cg.add_argument("--per", choices=["beat", "bar", "section"], default="bar",
                    help="one cue per beat, per bar or per section (default: bar)")
    cw = cs.add_parser("show", help="show a cue sequence as text"); cw.add_argument("sequence")
    cc = cs.add_parser("csv", help="timecode→DMX frame table (CSV)")
    cc.add_argument("sequence"); cc.add_argument("-o", "--output")
    ch = cs.add_parser("html", help="self-contained cue preview (HTML)")
    ch.add_argument("sequence"); ch.add_argument("-o", "--output")
    _optie(ch, "--title", "--titel", dest="titel", metavar="TEXT", help="title of the page (default: the sequence name)")
    s.set_defaults(fn=cmd_cue)

    s = sub.add_parser("throw", help="beam diameter and lux at a distance (OFL photometry)")
    s.add_argument("fixture")
    _optie(s, "--distance", "--afstand", required=True, dest="afstand", type=float, metavar="M",
           help="throw distance in meters")
    _optie(s, "--angle", "--hoek", dest="hoek", type=float, action="append", metavar="DEG",
           help="beam angle in degrees (repeatable); default: the narrowest and widest setting")
    s.add_argument("--lumen", type=float, metavar="LM",
                   help="luminous flux in lumens when OFL does not have it, or to override it")
    s.add_argument("--diameter", type=float, metavar="M", help="wanted beam diameter in meters: which angle does it take?")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_throw)

    gdtf_map = str(Path(__file__).resolve().parent / "data" / "gdtf")
    s = sub.add_parser("import", help="import GDTF fixture types and MVR scenes")
    si = s.add_subparsers(dest="import_cmd", required=True)
    ig = si.add_parser("gdtf", help="add a .gdtf fixture type to the library")
    ig.add_argument("bestand", metavar="file")
    _optie(ig, "--to", "--naar", dest="naar", default=gdtf_map, metavar="DIR",
           help="directory for imported GDTF files (default data/gdtf)")
    im = si.add_parser("mvr", help="convert an .mvr scene to a patch plan")
    im.add_argument("bestand", metavar="file")
    im.add_argument("-o", "--output", required=True, help="patch plan (JSON) to write")
    _optie(im, "--name", "--naam", dest="naam", metavar="TEXT", help="name of the plan (default: the file name)")
    _optie(im, "--gdtf-to", "--gdtf-naar", dest="gdtf_naar", default=gdtf_map, metavar="DIR",
           help="directory for the embedded GDTF files (default data/gdtf)")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("export", help="send a patch plan to a lighting console (MVR, or a patch sheet for MA2/Hog)")
    s.add_argument("tafel", choices=["mvr", "ma2", "hog"], metavar="console",
                   help="mvr: MVR 1.6 for grandMA3 and others; ma2, hog: CSV with one command line per fixture")
    s.add_argument("plan", help="patch plan (JSON)")
    s.add_argument("-o", "--output", required=True, help="file to write (.mvr or .csv)")
    _optie(s, "--first-id", "--eerste-id", dest="eerste_id", type=int, default=1, metavar="N",
           help="first fixture ID for entries without an ID of their own (default 1)")
    _optie(s, "--no-gdtf", "--geen-gdtf", dest="geen_gdtf", action="store_true",
           help="mvr: send OFL fixtures without a GDTF (by default showtools makes one from the OFL data)")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("fetch", help="download the OFL data set")
    s.set_defaults(fn=cmd_fetch)

    s = sub.add_parser("serve", help="local web UI")
    s.add_argument("--port", type=int, default=8600, help="port to listen on (default 8600)")
    _optie(s, "--plans", "--plannen", dest="plannen", metavar="DIR",
           help="directory of patch plans for the web UI (default ./plans, or ./plannen if only that exists)")
    s.set_defaults(fn=cmd_serve)

    s = sub.add_parser("mcp", help="MCP server over stdio, for Claude and other LLM clients")
    _optie(s, "--plans", "--plannen", dest="plannen", metavar="DIR", help="directory of patch plans (default ./plans, or ./plannen if only that exists)")
    s.set_defaults(fn=cmd_mcp)

    args = p.parse_args()
    if args.fn in (cmd_patch, cmd_cue):
        # Een plan of sequence die ontbreekt, geen JSON is of geen object: één regel, geen traceback
        # (zoals `export` al deed). Alleen hier, zodat een echte bug elders wel zichtbaar blijft.
        try:
            return args.fn(args)
        except BrokenPipeError:   # ook een OSError, maar geen fout: de lezer stopte (zie _start)
            raise
        except (OSError, json.JSONDecodeError, ValueError) as e:
            print(f"error: {_fout(e)}", file=sys.stderr)
            return 1
    return args.fn(args)


def _start() -> int:
    """main(), zonder traceback als de lezer van de uitvoer eerder stopt (`search wash | head -1`)."""
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:
        # De flush bij het afsluiten mag niet opnieuw op de dichte pijp lopen
        # (Python-documentatie, "Note on SIGPIPE").
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(_start())
