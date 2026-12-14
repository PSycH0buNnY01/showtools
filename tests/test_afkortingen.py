"""Afgekorte vlaggen: een afkorting die alleen een Engelse vlag en haar eigen Nederlandse alias raakt.

Sinds elke Nederlandse vlag een verborgen alias van een Engelse is, paste een afkorting als `--pos` op
`--position` én `--positie`, en argparse weigerde haar als dubbelzinnig. Zo'n afkorting is nu de Engelse
optie. Een afkorting die twee verschillende opties raakt, blijft dubbelzinnig (exit 2), en de melding
noemt dan elke optie één keer. Voor showtools.py, tools/tafeltoets.py en dashboard/render.py.

Draaien:  python3 -m unittest discover -s tests
"""
import argparse
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "dashboard"))

import render  # noqa: E402
import showtools  # noqa: E402
import tafeltoets  # noqa: E402
from lib import opties  # noqa: E402
from lib import patch as patchlib  # noqa: E402

COMMANDOS = ("cmd_search", "cmd_show", "cmd_patch", "cmd_cue", "cmd_throw", "cmd_import",
             "cmd_export", "cmd_fetch", "cmd_serve", "cmd_mcp")


def showtools_args(*argv):
    """(Namespace als dict, None) wat main() aan het commando geeft; of (None, stderr) bij een gebruiksfout."""
    gezien = []

    def vang(args):
        gezien.append(vars(args))
        return 0
    fout = io.StringIO()
    with mock.patch.multiple(showtools, **{naam: vang for naam in COMMANDOS}), \
            mock.patch.object(sys, "argv", ["showtools.py", *argv]), contextlib.redirect_stderr(fout):
        try:
            showtools.main()
        except SystemExit as stop:
            assert stop.code == 2, stop.code
            return None, fout.getvalue()
    args = dict(gezien[0])
    args.pop("fn")
    return args, None


def tafeltoets_args(*argv):
    fout = io.StringIO()
    with contextlib.redirect_stderr(fout):
        try:
            return vars(tafeltoets._argumenten(list(argv))), None
        except SystemExit as stop:
            assert stop.code == 2, stop.code
            return None, fout.getvalue()


class TestShowtools(unittest.TestCase):
    # (afgekort, voluit in het Engels): moeten dezelfde Namespace geven.
    PAREN = [
        (["patch", "add", "p.json", "spot", "16ch", "--pos", "0", "0", "6", "--st", "1.5", "0", "0"],
         ["patch", "add", "p.json", "spot", "16ch", "--position", "0", "0", "6", "--step", "1.5", "0", "0"]),
        (["patch", "add", "p.json", "spot", "16ch", "--posit", "1", "2", "3"],
         ["patch", "add", "p.json", "spot", "16ch", "--position", "1", "2", "3"]),
        (["cue", "html", "c.json", "--ti", "Friday show"], ["cue", "html", "c.json", "--title", "Friday show"]),
        (["cue", "html", "c.json", "--t", "Friday show"], ["cue", "html", "c.json", "--title", "Friday show"]),
        (["import", "mvr", "a.mvr", "-o", "p.json", "--na", "Hall A", "--gdtf", "map"],
         ["import", "mvr", "a.mvr", "-o", "p.json", "--name", "Hall A", "--gdtf-to", "map"]),
        (["serve", "--pla", "map"], ["serve", "--plans", "map"]),
        (["mcp", "--pl", "map"], ["mcp", "--plans", "map"]),
        (["throw", "spot", "--dis", "10"], ["throw", "spot", "--distance", "10"]),
        (["throw", "spot", "--dis=10"], ["throw", "spot", "--distance", "10"]),
    ]

    def test_afkorting_van_een_vlag_en_haar_alias_is_de_vlag(self):
        for kort, voluit in self.PAREN:
            with self.subTest(kort=" ".join(kort)):
                a, fout = showtools_args(*kort)
                self.assertIsNone(fout)
                self.assertEqual(a, showtools_args(*voluit)[0])

    def test_de_waarde_komt_aan(self):
        a, _ = showtools_args("patch", "add", "p.json", "spot", "16ch", "--pos", "0", "0", "6", "--st", "1.5", "0", "0")
        self.assertEqual((a["positie"], a["stap"]), ([0.0, 0.0, 6.0], [1.5, 0.0, 0.0]))
        a, _ = showtools_args("import", "mvr", "a.mvr", "-o", "p.json", "--na", "Hall A", "--gdtf", "map")
        self.assertEqual((a["naam"], a["gdtf_naar"]), ("Hall A", "map"))

    def test_twee_verschillende_opties_blijven_dubbelzinnig(self):
        # --di: --distance en --diameter; --a: --afstand (alias van --distance) en --angle.
        for argv, melding in ((("throw", "spot", "--di", "10"), "ambiguous option: --di could match --distance, --diameter\n"),
                              (("throw", "spot", "--a", "10"), "ambiguous option: --a could match --afstand, --angle\n")):
            with self.subTest(argv=argv):
                a, fout = showtools_args(*argv)
                self.assertIsNone(a)
                self.assertTrue(fout.endswith(melding), fout)

    def test_van_begin_tot_eind_met_afkortingen(self):
        with tempfile.TemporaryDirectory() as td:
            plan = Path(td) / "plan.json"
            st = [sys.executable, str(ROOT / "showtools.py")]
            subprocess.run([*st, "patch", "new", str(plan)], check=True, capture_output=True)
            r = subprocess.run([*st, "patch", "add", str(plan), "samples/generic-spot", "16ch", "--count", "2",
                                "--pos", "0", "0", "6", "--st", "1.5", "0", "0"], capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            regels = patchlib.load_plan(plan)["universes"]["1"]
            self.assertEqual([e["position"] for e in regels], [[0.0, 0.0, 6.0], [1.5, 0.0, 6.0]])
            r = subprocess.run([*st, "throw", "samples/generic-spot", "--di", "10"], capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 2)
            self.assertIn("ambiguous option: --di could match --distance, --diameter", r.stderr)


class TestTafeltoets(unittest.TestCase):
    def test_afkorting_van_een_vlag_en_haar_alias_is_de_vlag(self):
        kort, fout = tafeltoets_args("--c", "a.mvr", "--max-w", "5", "--r", "u.txt")
        self.assertIsNone(fout)
        self.assertEqual(kort, tafeltoets_args("--check", "a.mvr", "--max-wait", "5", "--result", "u.txt")[0])
        self.assertEqual((kort["controleer"], kort["max_wachten"], kort["uitslag"]), ("a.mvr", 5.0, "u.txt"))

    def test_twee_verschillende_opties_blijven_dubbelzinnig(self):
        a, fout = tafeltoets_args("--n")
        self.assertIsNone(a)
        # Elke optie één keer, met haar Engelse naam; --niet-starten is dezelfde optie als --no-start.
        self.assertIn("ambiguous option: --n could match --no-start, --no-gdtf, --no-system-check", fout)
        self.assertNotIn("--niet-starten", fout)
        a, fout = tafeltoets_args("--g")
        self.assertIsNone(a)
        self.assertIn("ambiguous option: --g could match --geen-gdtf, --geen-systeemcheck", fout)


class TestRender(unittest.TestCase):
    def test_t_is_title(self):
        with tempfile.TemporaryDirectory() as td:
            plan = Path(td) / "plan.json"
            plan.write_text('{"name": "Hall A", "universes": {}}', encoding="utf-8")
            uit = Path(td) / "d.html"
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, str(ROOT / "dashboard" / "render.py"), str(plan), "-o", str(uit),
                                "--t", "Friday show"], capture_output=True, encoding="utf-8", env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("<title>Show-ops — Friday show</title>", uit.read_text(encoding="utf-8"))

    def test_twee_verschillende_opties_blijven_dubbelzinnig(self):
        p = render._Parser(prog="render.py")
        titel = p.add_argument("--title", dest="titel")
        alias = p.add_argument("--titel", dest="titel", help=argparse.SUPPRESS)
        setattr(alias, "alias_van", titel)
        p.add_argument("--tint")
        self.assertEqual(p.parse_args(["--tit", "x"]).titel, "x")
        fout = io.StringIO()
        with contextlib.redirect_stderr(fout), self.assertRaises(SystemExit) as stop:
            p.parse_args(["--t", "x"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("ambiguous option: --t could match --title, --tint", fout.getvalue())


class TestParser(unittest.TestCase):
    def test_subparsers_krijgen_dezelfde_klasse(self):
        p = opties.Parser(prog="x")
        sub = p.add_subparsers(dest="cmd").add_parser("a")
        self.assertIsInstance(sub, opties.Parser)
        actie = sub.add_argument("--position", dest="positie")
        opties.markeer_alias(sub.add_argument("--positie", dest="positie"), actie)
        self.assertEqual(p.parse_args(["a", "--pos", "1"]).positie, "1")

    def test_een_alias_met_een_andere_dest_wordt_geweigerd(self):
        p = opties.Parser(prog="x")
        actie = p.add_argument("--position", dest="positie")
        with self.assertRaises(ValueError):
            opties.markeer_alias(p.add_argument("--plek"), actie)

    def test_zonder_alias_verandert_er_niets(self):
        p = opties.Parser(prog="x")
        p.add_argument("--max-weight")
        p.add_argument("--max-power")
        self.assertEqual(p.parse_args(["--max-w", "3"]).max_weight, "3")
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            p.parse_args(["--max", "3"])


if __name__ == "__main__":
    unittest.main()
