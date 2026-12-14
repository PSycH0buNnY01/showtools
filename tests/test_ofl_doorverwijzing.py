"""OFL-doorverwijzingen (`redirectTo`) worden gevolgd.

De OFL-set heeft 13 bestanden zonder modes die alleen zeggen waar de fixture nu staat (10×
FixtureRenamed, 3× SameAsDifferentBrand), bv. cameo/ts60 → cameo/ts-60-rgbw. Die werden
overgeslagen: de oude key was "niet gevonden", ook in een plan.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import library  # noqa: E402
from lib.library import find, matches, op_key  # noqa: E402

NIEUW = {"name": "Nieuw", "categories": ["Color Changer"], "physical": {},
         "availableChannels": {"Dimmer": {"capability": {"type": "Intensity"}}},
         "modes": [{"name": "1ch", "channels": ["Dimmer"]}]}


class TestOflDoorverwijzing(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "fixtures"
        bestanden = {
            "acme/nieuw.json": NIEUW,
            "acme/oud.json": {"name": "Oud", "redirectTo": "acme/nieuw", "reason": "FixtureRenamed"},
            "merk/zelfde.json": {"name": "Zelfde", "redirectTo": "acme/nieuw", "reason": "SameAsDifferentBrand"},
            "acme/heel-oud.json": {"name": "Heel oud", "redirectTo": "acme/oud", "reason": "FixtureRenamed"},
            "acme/nergens.json": {"name": "Nergens", "redirectTo": "acme/bestaat-niet"},
            "acme/rondje-a.json": {"name": "A", "redirectTo": "acme/rondje-b"},
            "acme/rondje-b.json": {"name": "B", "redirectTo": "acme/rondje-a"},
        }
        for naam, inhoud in bestanden.items():
            pad = self.dir / naam
            pad.parent.mkdir(parents=True, exist_ok=True)
            pad.write_text(json.dumps(inhoud), encoding="utf-8")
        self.lib = library._laad([self.dir])

    def test_oude_key_vindt_de_nieuwe_fixture(self):
        for oud in ("acme/oud", "ACME/Oud", "merk/zelfde", "acme/heel-oud"):
            with self.subTest(oud):
                self.assertEqual(getattr(find(self.lib, oud), "key", None), "acme/nieuw")
                self.assertEqual([f.key for f in matches(self.lib, oud)], ["acme/nieuw"])
                self.assertEqual(getattr(op_key(self.lib, oud), "key", None), "acme/nieuw")

    def test_doorverwijzingen_zijn_geen_eigen_fixtures(self):
        self.assertEqual([f.key for f in self.lib], ["acme/nieuw"])

    def test_naar_een_fixture_die_er_niet_is_of_in_een_rondje(self):
        for oud in ("acme/nergens", "acme/rondje-a"):
            with self.subTest(oud):
                self.assertIsNone(op_key(self.lib, oud))
                self.assertEqual(matches(self.lib, oud), [])

    def test_cli_show_met_de_oude_key(self):
        code = ("import sys; from pathlib import Path; import lib.library as L; "
                f"L.DATA_DIRS = [Path({str(self.dir)!r})]; import showtools; "
                "sys.argv = ['showtools.py', 'show', 'acme/oud']; sys.exit(showtools.main())")
        r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("acme/nieuw", r.stdout)


if __name__ == "__main__":
    unittest.main()
