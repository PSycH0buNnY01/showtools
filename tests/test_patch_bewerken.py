"""Tests voor patch bewerken: verwijderen, verplaatsen, atomair toevoegen, plannenmap.

Twee bestaande fouten kwamen boven toen de web-UI ging schrijven:
- add_fixture zette entries al in het plan en gooide pas daarna de fout bij een overlap
  of een volle universe; het plan in het geheugen was dan beschadigd.
- labels werden genummerd als "<naam> <aantal + 1>", zodat verwijderen en weer toevoegen
  dubbele labels gaf.

Draaien:  python3 -m unittest discover -s tests
"""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.library import Fixture, Mode  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib.plannen import PlanMap  # noqa: E402


def _fx(key: str, footprint: int) -> Fixture:
    return Fixture(key=key, manufacturer=key.split("/")[0], name=key.split("/")[1].title(),
                   categories=["Moving Head"],
                   modes=[Mode(name=f"{footprint}ch", short_name=f"{footprint}ch",
                               channels=[f"K{i}" for i in range(footprint)])],
                   physical={}, source_file=Path(f"/nergens/{key}.json"))


BIB = [_fx("acme/spot", 16), _fx("acme/par", 8)]


class TestAtomairToevoegen(unittest.TestCase):
    def setUp(self):
        self.plan = patchlib.new_plan("t")
        patchlib.add_fixture(self.plan, "acme/spot", "16ch", address=1, library=BIB)

    def test_overlap_laat_het_plan_ongemoeid(self):
        voor = copy.deepcopy(self.plan)
        with self.assertRaises(ValueError):
            patchlib.add_fixture(self.plan, "acme/par", "8ch", address=10, library=BIB)
        self.assertEqual(self.plan, voor)

    def test_volle_universe_halverwege_laat_het_plan_ongemoeid(self):
        voor = copy.deepcopy(self.plan)
        with self.assertRaises(ValueError):
            patchlib.add_fixture(self.plan, "acme/par", "8ch", count=70, library=BIB)  # 62 passen
        self.assertEqual(self.plan, voor)


class TestLabels(unittest.TestCase):
    def test_geen_dubbele_labels_na_verwijderen(self):
        plan = patchlib.new_plan("t")
        patchlib.add_fixture(plan, "acme/spot", "16ch", count=2, library=BIB)
        patchlib.remove_entry(plan, 1, 1)
        patchlib.add_fixture(plan, "acme/spot", "16ch", library=BIB)
        labels = [e["label"] for e in plan["universes"]["1"]]
        self.assertEqual(len(labels), len(set(labels)), labels)


class TestVerwijderenEnVerplaatsen(unittest.TestCase):
    def setUp(self):
        self.plan = patchlib.new_plan("t")
        patchlib.add_fixture(self.plan, "acme/spot", "16ch", address=1, library=BIB)
        patchlib.add_fixture(self.plan, "acme/par", "8ch", address=101, library=BIB)

    def _adressen(self, uni="1"):
        return sorted(e["address"] for e in self.plan["universes"].get(uni, []))

    def test_verwijderen_op_universe_en_adres(self):
        weg = patchlib.remove_entry(self.plan, 1, 101)
        self.assertEqual(weg["fixture"], "acme/par")
        self.assertEqual(self._adressen(), [1])

    def test_verwijderen_van_een_onbekend_adres(self):
        with self.assertRaises(ValueError):
            patchlib.remove_entry(self.plan, 1, 50)

    def test_verplaatsen(self):
        patchlib.move_entry(self.plan, 1, 101, nieuw_adres=200)
        self.assertEqual(self._adressen(), [1, 200])

    def test_verplaatsen_naar_een_andere_universe(self):
        patchlib.move_entry(self.plan, 1, 101, nieuw_adres=1, nieuwe_universe=2)
        self.assertEqual((self._adressen("1"), self._adressen("2")), ([1], [1]))

    def test_verplaatsen_op_een_overlap_wordt_geweigerd_en_verandert_niets(self):
        voor = copy.deepcopy(self.plan)
        with self.assertRaises(ValueError):
            patchlib.move_entry(self.plan, 1, 101, nieuw_adres=10)
        self.assertEqual(self.plan, voor)

    def test_verplaatsen_voorbij_512_wordt_geweigerd(self):
        with self.assertRaises(ValueError):
            patchlib.move_entry(self.plan, 1, 101, nieuw_adres=506)  # 506 + 8 − 1 = 513


class TestPlanMap(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.map = PlanMap(tmp / "plannen")

    def test_nieuw_lezen_schrijven_en_lijst(self):
        plan = self.map.nieuw("Zaal A vrijdag")
        patchlib.add_fixture(plan, "acme/par", "8ch", library=BIB)
        self.map.schrijf("Zaal A vrijdag", plan)
        self.assertEqual(self.map.lees("Zaal A vrijdag"), plan)
        self.assertEqual([p["name"] for p in self.map.lijst()], ["Zaal A vrijdag"])

    def test_bestaand_plan_niet_overschrijven(self):
        self.map.nieuw("x")
        with self.assertRaises(ValueError):
            self.map.nieuw("x")

    def test_namen_die_uit_de_map_kunnen_ontsnappen(self):
        for naam in ("../buiten", "a/b", "a\\b", "", ".verborgen", "x" * 61, "con:"):
            with self.subTest(naam=naam), self.assertRaises(ValueError):
                self.map.pad(naam)

    def test_onbekend_plan(self):
        with self.assertRaises(ValueError):
            self.map.lees("bestaat-niet")


class TestPlanVorm(unittest.TestCase):
    """Eén planbestand met een verkeerde vorm liet de web-UI zonder antwoord (GET /api/plans viel
    om, dus geen enkel plan meer zichtbaar) en gaf in de MCP-server een interne fout zonder reden.
    load_plan toetst nu de vorm en noemt de plek. Wat de code zelf schrijft, en velden die hij niet
    kent, blijven mogen.
    """

    REGEL = {"label": "Spot 1", "fixture": "acme/spot", "mode": "16ch", "address": 1, "footprint": 16}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.pad = Path(self._tmp.name) / "plan.json"

    def tearDown(self):
        self._tmp.cleanup()

    def _laad(self, plan) -> dict:
        self.pad.write_text(json.dumps(plan), encoding="utf-8")
        return patchlib.load_plan(self.pad)

    def test_kapotte_vormen_geven_een_reden(self):
        r = self.REGEL
        zonder = lambda veld: {k: v for k, v in r.items() if k != veld}  # noqa: E731
        gevallen = {
            "universes is een lijst": {"universes": []},
            "universes is tekst": {"universes": "1"},
            "universe geen nummer": {"universes": {"een": []}},
            "universe 0": {"universes": {"0": []}},
            "universe met voorloopnul": {"universes": {"01": []}},
            "universe geen lijst": {"universes": {"1": {"a": 1}}},
            "regel geen object": {"universes": {"1": ["los"]}},
            "adres ontbreekt": {"universes": {"1": [zonder("address")]}},
            "adres is tekst": {"universes": {"1": [dict(r, address="x")]}},
            "adres is bool": {"universes": {"1": [dict(r, address=True)]}},
            "adres 0": {"universes": {"1": [dict(r, address=0)]}},
            "adres 513": {"universes": {"1": [dict(r, address=513)]}},
            "adres met komma": {"universes": {"1": [dict(r, address=1.5)]}},
            "footprint ontbreekt": {"universes": {"1": [zonder("footprint")]}},
            "footprint 0": {"universes": {"1": [dict(r, footprint=0)]}},
            "fixture ontbreekt": {"universes": {"1": [zonder("fixture")]}},
            "mode is null": {"universes": {"1": [dict(r, mode=None)]}},
            "label is een lijst": {"universes": {"1": [dict(r, label=["x"])]}},
        }
        for wat, plan in gevallen.items():
            with self.subTest(wat), self.assertRaisesRegex(ValueError, r"^plan\.json: invalid patch plan"):
                self._laad(plan)

    def test_de_reden_noemt_de_plek(self):
        plan = {"universes": {"2": [self.REGEL, dict(self.REGEL, address="x")]}}
        with self.assertRaisesRegex(ValueError, r"universe 2, entry 2: address"):
            self._laad(plan)

    def test_goede_plannen_blijven_laden(self):
        # Zoals add_fixture en de MVR-import schrijven, oude plannen zonder label of naam, en een
        # veld dat deze versie niet kent: dat mag allemaal.
        mvr = dict(self.REGEL, position=[0, -2.5, 6], orientation=[[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
        for plan in ({}, {"name": "Leeg", "universes": {}},
                     {"name": "Zaal", "universes": {"1": [self.REGEL], "12": [mvr]}}):
            with self.subTest(plan=plan):
                self.assertEqual(self._laad(plan)["universes"], plan.get("universes", {}))
        # Zonder label (of met null) wordt de key het label: de rest van showtools rekent erop
        # (KeyError in patch show/add/csv en export, 500 in de web-UI).
        zonder_label = {k: v for k, v in self.REGEL.items() if k != "label"}
        for regel in (zonder_label, dict(self.REGEL, label=None, notitie="later")):
            with self.subTest(regel=regel):
                self.assertEqual(self._laad({"universes": {"1": [regel]}})["universes"],
                                 {"1": [dict(regel, label="acme/spot")]})

    def test_wat_add_fixture_schrijft_laadt_weer(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/spot", "16ch", count=3, positie=[0, 0, 6], stap=[1, 0, 0], library=BIB)
        patchlib.add_fixture(plan, "acme/par", "8ch", universe=4, label="Front", library=BIB)
        patchlib.save_plan(plan, self.pad)
        self.assertEqual(patchlib.load_plan(self.pad), plan)


if __name__ == "__main__":
    unittest.main()
