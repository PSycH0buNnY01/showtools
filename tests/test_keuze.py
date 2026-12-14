"""Tests voor eenduidig vinden.

find() gaf bij meerdere treffers None zonder te zeggen welke, en bij een naam die bij
twee fabrikanten hoort koos hij stil de eerste. In de OFL-set bestaat 'LED Par 56' bij
lightmaxx én stairville (4 en 7 kanalen): `patch add "LED Par 56"` patchte zo de
verkeerde. matches() geeft nu alle kandidaten; find() alleen een eenduidige treffer.

Draaien:  python3 -m unittest discover -s tests
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.library import Fixture, Mode, find, matches  # noqa: E402
from lib import patch as patchlib  # noqa: E402


def _fx(key: str, naam: str, footprint: int) -> Fixture:
    return Fixture(
        key=key,
        manufacturer=key.split("/")[0],
        name=naam,
        categories=["Color Changer"],
        modes=[Mode(name=f"{footprint}-channel", short_name=f"{footprint}ch",
                    channels=[f"K{i}" for i in range(footprint)])],
        physical={},
        source_file=Path(f"/nergens/{key}.json"),
    )


BIB = [
    _fx("stairville/led-par-56", "LED Par 56", 7),
    _fx("lightmaxx/led-par-56", "LED Par 56", 4),
    _fx("acme/wash-zoom", "Wash Zoom 300", 12),
    _fx("acme/par-64", "Par 64 Can", 1),
]


class TestKeuze(unittest.TestCase):
    def test_dubbele_naam_is_niet_eenduidig(self):
        self.assertIsNone(find(BIB, "LED Par 56"))
        self.assertEqual([f.key for f in matches(BIB, "LED Par 56")],
                         ["lightmaxx/led-par-56", "stairville/led-par-56"])

    def test_key_is_altijd_eenduidig(self):
        self.assertEqual(find(BIB, "stairville/led-par-56").key, "stairville/led-par-56")

    def test_deel_van_naam_geeft_alle_kandidaten_op_key(self):
        self.assertEqual([f.key for f in matches(BIB, "par")],
                         ["acme/par-64", "lightmaxx/led-par-56", "stairville/led-par-56"])

    def test_unieke_deelmatch_blijft_werken(self):
        self.assertEqual(find(BIB, "wash").key, "acme/wash-zoom")

    def test_exacte_naam_wint_van_deelmatch(self):
        self.assertEqual(find(BIB, "par 64 can").key, "acme/par-64")

    def test_geen_treffer(self):
        self.assertEqual(matches(BIB, "bestaat-niet"), [])
        self.assertIsNone(find(BIB, "bestaat-niet"))


class TestPatchKeuze(unittest.TestCase):
    def test_patch_add_noemt_de_kandidaten_en_patcht_niets(self):
        plan = patchlib.new_plan("t")
        with self.assertRaises(ValueError) as ctx:
            patchlib.add_fixture(plan, "LED Par 56", "4-channel", library=BIB)
        melding = str(ctx.exception)
        self.assertIn("lightmaxx/led-par-56", melding)
        self.assertIn("stairville/led-par-56", melding)
        self.assertFalse(any(plan["universes"].values()))


class TestCliKeuze(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), *args],
                              capture_output=True, encoding="utf-8")

    def test_show_noemt_de_kandidaten(self):
        r = self._run("show", "generic led")
        self.assertEqual(r.returncode, 1)
        self.assertIn("several fixtures match", r.stderr)
        self.assertIn("samples/generic-ledpar", r.stderr)
        self.assertIn("samples/generic-wash-rgbw", r.stderr)

    def test_patch_add_onbekend_geeft_een_nette_fout(self):
        with tempfile.TemporaryDirectory() as d:
            plan = Path(d) / "plan.json"
            self._run("patch", "new", str(plan))
            r = self._run("patch", "add", str(plan), "bestaat-niet", "8ch")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("not found", r.stderr)


if __name__ == "__main__":
    unittest.main()
