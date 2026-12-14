"""Tests voor de cache van load_library().

load_library() las bij elke aanroep alle JSON-bestanden opnieuw; de web-UI deed dat per
verzoek (647 OFL-fixtures: ~0,6 s per aanroep op de Mac). De cache mag alleen hergebruiken
zolang er op schijf niets veranderd is.

Draaien:  python3 -m unittest discover -s tests
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import library  # noqa: E402


def _fixture(naam: str, kanalen: int = 2) -> str:
    chans = [f"K{i}" for i in range(kanalen)]
    return json.dumps({
        "name": naam,
        "categories": ["Dimmer"],
        "availableChannels": {c: {} for c in chans},
        "modes": [{"name": f"{kanalen}ch", "channels": chans}],
    })


class TestLibraryCache(unittest.TestCase):
    def setUp(self):
        self._oud = library.DATA_DIRS
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fixtures = self.tmp / "ofl" / "fixtures"
        (self.fixtures / "acme").mkdir(parents=True)
        self.samples = self.tmp / "samples"
        self.samples.mkdir()
        self.bestand = self.fixtures / "acme" / "spot.json"
        self.bestand.write_text(_fixture("Spot A"), encoding="utf-8")
        library.DATA_DIRS = [self.fixtures, self.samples]

    def tearDown(self):
        library.DATA_DIRS = self._oud

    def _namen(self):
        return sorted(f.name for f in library.load_library())

    def test_zonder_wijziging_dezelfde_fixtures_zonder_opnieuw_parsen(self):
        eerste = library.load_library()
        tweede = library.load_library()
        self.assertEqual(len(eerste), 1)
        self.assertIs(eerste[0], tweede[0])

    def test_gewijzigd_bestand_komt_door(self):
        self.assertEqual(self._namen(), ["Spot A"])
        self.bestand.write_text(_fixture("Spot B"), encoding="utf-8")
        st = self.bestand.stat()  # mtime expliciet verzetten: een snelle schrijfactie kan binnen dezelfde tik vallen
        os.utime(self.bestand, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        self.assertEqual(self._namen(), ["Spot B"])

    def test_nieuw_bestand_komt_door(self):
        self.assertEqual(self._namen(), ["Spot A"])
        (self.samples / "wash.json").write_text(_fixture("Wash C", 4), encoding="utf-8")
        self.assertEqual(self._namen(), ["Spot A", "Wash C"])

    def test_verwijderd_bestand_verdwijnt(self):
        self.assertEqual(self._namen(), ["Spot A"])
        self.bestand.unlink()
        self.assertEqual(self._namen(), [])

    def test_andere_datamappen_geven_andere_bibliotheek(self):
        self.assertEqual(self._namen(), ["Spot A"])
        ander = self.tmp / "ander"
        ander.mkdir()
        (ander / "par.json").write_text(_fixture("Par D"), encoding="utf-8")
        library.DATA_DIRS = [ander]
        self.assertEqual(self._namen(), ["Par D"])

    def test_aanroeper_kan_de_cache_niet_beschadigen(self):
        lijst = library.load_library()
        lijst.clear()
        self.assertEqual(self._namen(), ["Spot A"])


if __name__ == "__main__":
    unittest.main()
