"""Tests voor de GDTF-importer op echte bestanden van een derde.

De bestanden in tests/gdtf_fixtures/ komen uit Firionus' opengdtf (MIT; zie LICENSE en SOURCE.md in
die map). Het is één testfixture die de lastige gevallen van de spec in één mode stopt, met de
verwachte indeling in expected_channel_layout.md. Die indeling is hier de maatstaf: de test leest
hem in en vergelijkt slot voor slot. test_gdtf.py toetst onze eigen lezing van de spec op
synthetische bestanden; deze test toetst tegen een onafhankelijke bron. De fixture bevat:
  - gaten in de footprint (1.2 en 1.10);
  - GeometryReferences met per break een eigen DMXOffset (Element 1 en Element 2);
  - DMXBreak="Overwrite" (Zoom op 1.7 en 1.8);
  - 16- en 24-bit-kanalen, ook in omgekeerde volgorde (Offset "4,3,5": byte 2 vóór byte 1);
  - een tweede break, en hetzelfde bestand als GDTF 1.1 en als GDTF 1.2.

Namen bij showtools: een kanaal op een gewone geometrie heet naar zijn attribuut ("Dimmer"), een
kanaal via een GeometryReference krijgt de naam van die reference ervoor ("Element 1 Pan"), en
byte 2 en 3 van een 16/24-bit-kanaal krijgen " fine" en " ultra".

Draaien:  python3 -m unittest discover -s tests
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import gdtf  # noqa: E402

MAP = Path(__file__).resolve().parent / "gdtf_fixtures"
VERWACHTING = MAP / "expected_channel_layout.md"
GOEDE_BESTANDEN = {
    "GDTF 1.2": "Test@Channel_Layout_Test_v1-2@replicated_v1-1_channel_layout_test.gdtf",
    "GDTF 1.1": "Test@Channel_Layout_Test@v1_first_try.gdtf",
}
# Bewust hier vastgelegd en niet uit lib/gdtf.py gehaald: anders toetst de test zichzelf.
BYTE_ACHTERVOEGSEL = {1: "", 2: " fine", 3: " ultra"}


def verwachte_indeling() -> dict[int, list[str | None]]:
    """{break: [kanaalnaam of None per slot]} uit expected_channel_layout.md, in showtools-namen.

    Regels hebben de vorm '<break>.<slot> <naam>'; zonder naam is het slot een gat. Een slot dat
    in het bestand ontbreekt is een fout, geen gat.
    """
    per_break: dict[int, dict[int, str | None]] = {}
    for regel in VERWACHTING.read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"(\d+)\.(\d+)(?: (.+))?", regel.strip())
        if not m:
            continue
        brk, slot, naam = int(m[1]), int(m[2]), m[3]
        label = None
        if naam:
            achter = ""
            byte = re.fullmatch(r"(.+) \((\d)/\d\)", naam)  # "Main_XYZ_Y (2/3)"
            if byte:
                naam, achter = byte[1], BYTE_ACHTERVOEGSEL[int(byte[2])]
            if " -> " in naam:  # "Element 1 -> AbstractElement_Pan": via een GeometryReference
                reference, kanaal = naam.split(" -> ")
                label = f"{reference} {kanaal.split('_', 1)[1]}"
            else:  # "Main_XYZ_X": op een gewone geometrie
                label = naam.split("_", 1)[1]
            label += achter
        per_break.setdefault(brk, {})[slot] = label
    indeling = {}
    for brk, slots in per_break.items():
        if sorted(slots) != list(range(1, max(slots) + 1)):
            raise ValueError(f"{VERWACHTING.name}: break {brk} mist slots")
        indeling[brk] = [slots[i] for i in range(1, max(slots) + 1)]
    return indeling


class TestChannelLayoutTest(unittest.TestCase):
    def test_verwachting_volledig_ingelezen(self):
        # De kop "Mode 1 (20 ch)" noemt het totaal; zo valt een regel die de parser mist op.
        totaal = int(re.search(r"\((\d+) ch\)", VERWACHTING.read_text(encoding="utf-8"))[1])
        self.assertEqual(sum(len(slots) for slots in verwachte_indeling().values()), totaal)

    def test_indeling_slot_voor_slot(self):
        verwacht = {f"Mode 1 (break {brk})": slots for brk, slots in verwachte_indeling().items()}
        for versie, bestand in GOEDE_BESTANDEN.items():
            with self.subTest(versie=versie):
                fx = gdtf.lees_gdtf(MAP / bestand)
                self.assertEqual(fx.manufacturer, "Test")
                self.assertEqual({m.name: m.channels for m in fx.modes}, verwacht)


class TestKapotteVarianten(unittest.TestCase):
    """De kapotte varianten uit dezelfde bron: weigeren met een duidelijke melding, niet gokken."""

    def test_kanaalbotsing(self):
        # Dimmer en Element 1 Pan staan allebei op Offset 3 van break 1.
        with self.assertRaisesRegex(ValueError, r"channel clash on slot 3 \(break 1\)"):
            gdtf.lees_gdtf(MAP / "Test@Channel_Layout_Test@v1_first_try.channel_clash.gdtf")

    def test_reference_zonder_break(self):
        with self.assertRaisesRegex(ValueError, r"GeometryReference Element 2: no Break for DMXBreak 2"):
            gdtf.lees_gdtf(MAP / "Test@Channel_Layout_Test@v1_first_try.missing_break_in_geometry_reference.gdtf")

    def test_leeg_archief(self):
        with self.assertRaisesRegex(ValueError, r"no description\.xml"):
            gdtf.lees_gdtf(MAP / "Test@Channel_Layout_Test@v1_first_try.empty.gdtf")


if __name__ == "__main__":
    unittest.main()
