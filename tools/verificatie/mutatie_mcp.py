#!/usr/bin/env python3
"""Mutatietoets voor de MCP-server: elke mutatie moet minstens één test laten falen.

Werkt op een wegwerpkopie van de werkboom (argument 1, standaard st-mut-mcp in de tijdelijke map),
nooit op de repo zelf. Argument 2 (optioneel): de repo; standaard de repo waar dit script in staat.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KOPIE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "st-mut-mcp"
REPO = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parents[2]
MARKER = ".mutatiekopie"
TESTS = ["tests.test_mcp", "tests.test_web_patch", "tests.test_throw"]

MUTATIES = [
    ("unknown version not refused", "lib/mcpserver.py",
     "        if versie != MODERN:\n", "        if False:\n"),
    ("clientCapabilities not required", "lib/mcpserver.py",
     "        if not isinstance(meta.get(CAPS), dict):\n", "        if False:\n"),
    ("old forms without initialize", "lib/mcpserver.py",
     "        if self.legacy or methode == \"ping\":", "        if True:"),
    ("initialize does not negotiate (always the newest)", "lib/mcpserver.py",
     "        self.legacy = gevraagd if gevraagd in LEGACY else LEGACY[0]", "        self.legacy = LEGACY[0]"),
    ("ping also in the modern protocol", "lib/mcpserver.py",
     "        elif methode == \"tools/call\":\n            uit = self._roep(params)\n        else:",
     "        elif methode == \"tools/call\":\n            uit = self._roep(params)\n        elif methode == \"ping\":\n            uit = {}\n        else:"),
    ("no resultType in modern", "lib/mcpserver.py",
     "        return {\"resultType\": \"complete\", **uit,", "        return {**uit,"),
    ("no ttlMs/cacheScope on tools/list", "lib/mcpserver.py",
     "            uit = {\"tools\": TOOLS, \"ttlMs\": TTL_MS, \"cacheScope\": \"public\"}", "            uit = {\"tools\": TOOLS}"),
    ("unknown arguments allowed", "lib/mcpserver.py",
     "        if schema.get(\"additionalProperties\") is False:", "        if False:"),
    ("missing required arguments allowed", "lib/mcpserver.py",
     "            if k not in waarde:\n                raise", "            if False:\n                raise"),
    ("bool counts as a number", "lib/mcpserver.py",
     "\"number\": lambda w: isinstance(w, (int, float)) and not isinstance(w, bool),",
     "\"number\": lambda w: isinstance(w, (int, float)),"),
    ("1.5 counts as an integer", "lib/mcpserver.py",
     "or (isinstance(w, float) and w.is_integer()),", "or isinstance(w, float),"),
    ("infinity allowed", "lib/mcpserver.py",
     "            if not math.isfinite(waarde):", "            if False:"),
    ("minimum not checked", "lib/mcpserver.py",
     "(\"minimum\", lambda w, g: w >= g, \"at least\")", "(\"minimum\", lambda w, g: True, \"at least\")"),
    ("exclusiveMaximum not checked", "lib/mcpserver.py",
     "(\"exclusiveMaximum\", lambda w, g: w < g, \"less than\")", "(\"exclusiveMaximum\", lambda w, g: True, \"less than\")"),
    ("number of items not checked", "lib/mcpserver.py",
     "        if not schema.get(\"minItems\", 0) <= len(waarde) <= schema.get(\"maxItems\", len(waarde)):",
     "        if False:"),
    ("enum not checked", "lib/mcpserver.py",
     "    if \"enum\" in schema and waarde not in schema[\"enum\"]:", "    if False:"),
    ("category free text again", "lib/mcpserver.py",
     "those with query.\", enum=CATEGORIEEN),", "those with query.\"),"),
    ("limit ignored", "lib/mcpserver.py",
     "\"fixtures\": [fixture_row(f) for f in hits[:limit]]}", "\"fixtures\": [fixture_row(f) for f in hits]}"),
    ("no candidates for a duplicate name", "lib/mcpserver.py",
     "    if len(hits) > 1:\n        raise _ToolFout(", "    if False:\n        raise _ToolFout("),
    ("step not passed on", "lib/mcpserver.py",
     "positie=a.get(\"position\"),\n                stap=a.get(\"step\"))", "positie=a.get(\"position\"))"),
    ("plan not saved", "lib/mcpserver.py",
     "        self.plannen.schrijf(a[\"plan\"], plan)\n", "        pass\n"),
    ("tool error as protocol error", "lib/mcpserver.py",
     "        except (ValueError, OSError) as e:\n            return {", "        except OSError as e:\n            return {"),
    ("no text block next to structuredContent", "lib/mcpserver.py",
     "        return {\"content\": [{\"type\": \"text\", \"text\": _json(gegevens)}], \"structuredContent\": gegevens}",
     "        return {\"content\": [], \"structuredContent\": gegevens}"),
    ("null allowed as id", "lib/mcpserver.py",
     "        if id_ is None:\n            return _foutbericht(None, INVALID_REQUEST,", "        if False:\n            return _foutbericht(None, INVALID_REQUEST,"),
    ("batch not refused", "lib/mcpserver.py",
     "    if not isinstance(bericht, dict):\n            # Ook een batch", "    if isinstance(bericht, list) and bericht:\n            bericht = bericht[0]\n        if not isinstance(bericht, dict):\n            # Ook een batch"),
    ("answer to a notification", "lib/mcpserver.py",
     "        if \"id\" not in bericht:\n            return None", "        if \"id\" not in bericht:\n            bericht = dict(bericht, id=0)"),
    ("NaN allowed when parsing", "lib/mcpserver.py",
     "parse_constant=_geen_constante", "parse_constant=float"),
    ("print ends up on stdout", "lib/mcpserver.py",
     "    with contextlib.redirect_stdout(sys.stderr):", "    with contextlib.nullcontext():"),
    ("too long line not cut off", "lib/mcpserver.py",
     "            if len(regel) > MAX_REGEL and not regel.endswith(b\"\\n\"):", "            if False:"),
    ("plan name not checked", "lib/plannen.py",
     "        if not isinstance(naam, str) or not _NAAM.fullmatch(naam):", "        if not isinstance(naam, str):"),
    ("export outside the plans directory", "lib/mcpserver.py",
     "            pad = self.plannen.map / f\"{naam}.mvr\"", "            pad = self.plannen.map.parent / f\"{naam}.mvr\""),
    ("read-only tool without readOnlyHint", "lib/mcpserver.py",
     "        return {\"readOnlyHint\": True, \"openWorldHint\": False}", "        return {\"readOnlyHint\": False, \"openWorldHint\": False}"),
    ("web and MCP do not show the same warnings", "lib/plannen.py",
     "        meldingen = exportlib.controleer(plan) if plan[\"universes\"] else []", "        meldingen = []"),
    ("throw: infinite distance allowed", "lib/photometry.py",
     "    if not (afstand > 0 and math.isfinite(afstand)):", "    if not afstand > 0:"),
    ("throw: overflow not caught", "lib/photometry.py",
     "    if not math.isfinite(waarde):\n        raise ValueError(f\"{wat} is outside", "    if False:\n        raise ValueError(f\"{wat} is outside"),
    ("throw: OverflowError leaks through", "lib/photometry.py",
     "    except (OverflowError, ZeroDivisionError):", "    except ZeroDivisionError:"),
    ("throw: negative lumen allowed", "lib/photometry.py",
     "    if lumen is not None:\n        _positief(lumen,", "    if False:\n        _positief(lumen,"),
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
