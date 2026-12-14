"""Elk fragment van een mutatietoets (tools/verificatie/mutatie_*.py) staat precies één keer in zijn bestand.

Een mutatietoets vervangt een stuk broncode en kijkt of een test dan faalt. Staat het fragment er na
een wijziging niet meer (of twee keer), dan meldt het script alleen `??` en toetst het niets. Deze test
ziet dat al in de gewone suite; de mutaties zelf draaien apart (zie docs/TESTING.md).

Draaien:  python3 -m unittest discover -s tests
"""
import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = sorted((ROOT / "tools" / "verificatie").glob("mutatie_*.py"))


def _mutaties(script: Path) -> list:
    """[(naam, bestand, fragment)] uit een mutatiescript, zonder het uit te voeren."""
    spec = importlib.util.spec_from_file_location(f"_frag_{script.stem}", script)
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "argv", [str(script)]):   # de scripts lezen argv bij het laden
        spec.loader.exec_module(mod)
    uit = []
    for m in mod.MUTATIES:
        naam, bestand, oud = (m[0], m[1], m[2]) if len(m) == 4 else (m[0], mod.BESTAND, m[1])
        uit.append((naam, bestand, oud))
    return uit


class TestFragmenten(unittest.TestCase):
    def test_er_zijn_mutatiescripts(self):
        self.assertGreaterEqual(len(SCRIPTS), 4, [s.name for s in SCRIPTS])

    def test_elk_fragment_precies_een_keer(self):
        for script in SCRIPTS:
            mutaties = _mutaties(script)
            self.assertTrue(mutaties, script.name)
            for naam, bestand, oud in mutaties:
                with self.subTest(script=script.name, mutatie=naam):
                    self.assertEqual((ROOT / bestand).read_text(encoding="utf-8").count(oud), 1)


if __name__ == "__main__":
    unittest.main()
