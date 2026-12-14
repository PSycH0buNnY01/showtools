"""De tests ruimen hun tijdelijke mappen op.

tempfile.mkdtemp() maakt een map die blijft staan tot iemand hem weghaalt. De suite deed dat niet: na één
run stonden er 108 mappen in de tijdelijke map van het systeem (gemeten op 14 dec 2026, op macOS en op
Linux), en na een nacht met veel runs van de suite en de mutatietoetsen bijna vijftigduizend. Elke aanroep
heeft nu op de volgende regel zijn opruiming; deze test houdt dat zo voor wat erbij komt.

Draaien:  python3 -m unittest discover -s tests
"""
from __future__ import annotations

import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent


def zonder_opruiming(tekst: str) -> list[int]:
    """Regelnummers met een tempfile.mkdtemp() die niet op de volgende regel wordt opgeruimd.

    Een map die binnen een andere tijdelijke map komt (dir=...), gaat met die map mee en telt niet.
    """
    regels = tekst.split("\n")
    uit = []
    for i, regel in enumerate(regels):
        if "tempfile.mkdtemp(" not in regel or "mkdtemp(dir=" in regel:
            continue
        volgende = regels[i + 1] if i + 1 < len(regels) else ""
        if "shutil.rmtree" not in volgende or "Cleanup(" not in volgende:
            uit.append(i + 1)
    return uit


class TestTijdelijkeMappen(unittest.TestCase):
    def test_elke_mkdtemp_in_de_tests_wordt_opgeruimd(self):
        zonder = [f"{pad.name}:{nr}" for pad in sorted(TESTS.glob("test_*.py")) if pad.name != Path(__file__).name
                  for nr in zonder_opruiming(pad.read_text(encoding="utf-8"))]
        self.assertEqual(zonder, [], "tempfile.mkdtemp() without addCleanup(shutil.rmtree, ...) on the next line")

    def test_de_controle_ziet_een_map_die_blijft_staan(self):
        tekst = "\n".join([
            "        self.tmp = Path(tempfile.mkdtemp())",                             # 1: blijft staan
            "        self.fixtures = self.tmp / 'ofl'",
            "        tmp = Path(tempfile.mkdtemp())",                                  # 3: opgeruimd na de test
            "        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)",
            "        cls.tmp = Path(tempfile.mkdtemp())",                              # 5: opgeruimd na de klasse
            "        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)",
            "        werkmap = Path(tempfile.mkdtemp(dir=self.tmp))",                  # 7: binnen een andere map
            "        pad = Path(tempfile.mkdtemp()) / 'rig.mvr'",                      # 8: blijft staan, laatste regel
        ])
        self.assertEqual(zonder_opruiming(tekst), [1, 8])
