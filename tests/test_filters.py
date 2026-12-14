"""Tests voor het beam-filter.

Een lichtontwerper zoekt op "kan dit smal genoeg" of "breed genoeg". In de OFL-set hebben
412 van de 647 fixtures een beamhoek (lens.degreesMinMax).

  max_beam X → de kleinste beam is ≤ X°  (kan zo smal)
  min_beam Y → de grootste beam is ≥ Y°  (kan zo breed)

Zonder lensdata valt een fixture af zodra je op beam filtert, zoals bij gewicht en vermogen.

Draaien:  python3 -m unittest discover -s tests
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
from lib.library import Fixture, Mode  # noqa: E402
from lib.search import search  # noqa: E402


def _fx(key: str, beam: tuple[float, float] | None) -> Fixture:
    physical = {"lens": {"degreesMinMax": list(beam)}} if beam else {}
    return Fixture(key=key, manufacturer="acme", name=key.split("/")[1], categories=["Moving Head"],
                   modes=[Mode(name="1ch", short_name="1ch", channels=["Dimmer"])],
                   physical=physical, source_file=Path(f"/nergens/{key}.json"))


BIB = [
    _fx("acme/beam", (2, 2)),
    _fx("acme/spot", (15, 30)),
    _fx("acme/wash", (10, 60)),
    _fx("acme/zonder-lens", None),
]


def _keys(**filters):
    return [f.key for f in search(BIB, **filters)]


class TestBeamFilter(unittest.TestCase):
    def test_max_beam_is_de_kleinste_hoek(self):
        self.assertEqual(_keys(max_beam=5), ["acme/beam"])
        self.assertEqual(_keys(max_beam=15), ["acme/beam", "acme/spot", "acme/wash"])

    def test_min_beam_is_de_grootste_hoek(self):
        self.assertEqual(_keys(min_beam=50), ["acme/wash"])

    def test_beide_grenzen_vragen_een_zoombereik_dat_de_hoek_bevat(self):
        self.assertEqual(_keys(min_beam=20, max_beam=20), ["acme/spot", "acme/wash"])

    def test_zonder_lensdata_alleen_zonder_beamfilter(self):
        self.assertIn("acme/zonder-lens", _keys())
        self.assertNotIn("acme/zonder-lens", _keys(max_beam=90))


class TestBeamFilterCli(unittest.TestCase):
    def test_search_max_beam_json(self):
        r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "search", "--max-beam", "10", "--json"],
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        rijen = json.loads(r.stdout)
        self.assertTrue(rijen)
        self.assertTrue(all(f["beam_degrees"] and f["beam_degrees"][0] <= 10 for f in rijen))


class TestZoekenOpMerknaam(unittest.TestCase):
    """Zoeken op de naam van de fabrikant ('Clay Paky') vond niets.

    Het filter vergeleek alleen met de mapnaam ('clay-paky'), niet met de naam uit OFL's
    manufacturers.json; ook 'Clay Paky Sharpy' als zoekterm vond niets.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        d = Path(self._tmp.name) / "fixtures"
        for key, naam in (("clay-paky/sharpy", "Sharpy"), ("look/unique-2-1", "Unique 2.1"),
                          ("dmg-lumiere/mini-mix", "Mini Mix"), ("acme/par", "Par")):
            pad = d / f"{key}.json"
            pad.parent.mkdir(parents=True, exist_ok=True)
            pad.write_text(json.dumps({"name": naam, "categories": ["Other"],
                                       "modes": [{"name": "1ch", "channels": ["Dimmer"]}]}), encoding="utf-8")
        (d / "manufacturers.json").write_text(json.dumps({
            "$schema": "https://example.invalid/manufacturers.json", "clay-paky": {"name": "Clay Paky"},
            "look": {"name": "Look Solutions"}, "dmg-lumiere": {"name": "DMG Lumière"}}), encoding="utf-8")
        self.lib = library._laad([d])

    def _keys(self, **kw) -> list:
        return [f.key for f in search(self.lib, **kw)]

    def test_filter_op_de_naam_van_de_fabrikant(self):
        for merk, key in (("Clay Paky", "clay-paky/sharpy"), ("clay-paky", "clay-paky/sharpy"),
                          ("CLAY PAKY", "clay-paky/sharpy"), ("Look Solutions", "look/unique-2-1"),
                          ("DMG Lumière", "dmg-lumiere/mini-mix"), ("dmg lumiere", "dmg-lumiere/mini-mix")):
            with self.subTest(merk):
                self.assertEqual(self._keys(manufacturer=merk), [key])

    def test_zoekterm_met_merk_en_naam(self):
        self.assertEqual(self._keys(query="Clay Paky Sharpy"), ["clay-paky/sharpy"])
        self.assertEqual(self._keys(query="Look Solutions"), ["look/unique-2-1"])
        self.assertEqual(self._keys(query="sharpy"), ["clay-paky/sharpy"])   # zoals voorheen
        self.assertEqual(self._keys(query="par"), ["acme/par"])


if __name__ == "__main__":
    unittest.main()
