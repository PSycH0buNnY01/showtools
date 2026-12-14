"""Tests voor de export naar lichttafels.

Onderzoek: alleen grandMA3 heeft een officiële externe patch-import, en
dat is MVR. grandMA2 heeft een layer-XML zonder gepubliceerd schema, met typenummers die per
show verschillen; Hog OS 5 heeft geen gedocumenteerde patch-import. Daarom:
  - MVR 1.6 voor grandMA3: adres als geheel getal (de XSD kent geen "2.1"), stabiele uuid5's,
    FixtureID + UnitNumber, geïmporteerde GDTF's mee in de zip, en voor een OFL-fixture een GDTF
    uit de OFL-data (lib/ofl_gdtf.py; met gdtf_maken=False zonder GDTFSpec, zoals voor 13 okt 2026);
  - patchsheets voor grandMA2 en Hog met de commandoregels uit hun handleidingen:
    `Assign Dmx 2.101 At Fixture 5` en `Fixture 1 @ 4/17`.
Fixtures met meer DMX-breaks: grandMA2 nummert breaks vanaf 1 (`/break=1` is "the first break
of fixture 2"). Hog maakt bij een tweede `Fixture 1 @ …` een extra patchpunt met dezelfde data
("You can patch one fixture to multiple different DMX addresses"), dus voor zulke fixtures geeft
de Hog-sheet geen commandoregel maar een aanwijzing.

Draaien:  python3 -m unittest discover -s tests
"""
import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gdtf_maker import gdtf_bytes, gdtf_xml, kanaal, mode  # noqa: E402
from lib import export, library, mvr  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib import cues as cuelib  # noqa: E402

GEO = '<Geometry Name="Body"><Axis Name="Yoke"><Beam Name="Beam"/></Axis></Geometry>'
SPOT = gdtf_bytes(gdtf_xml(name="Test Spot", geometries=GEO, modes=mode(
    "Standard", "Body", kanaal("Body", "Dimmer", "1") + kanaal("Yoke", "Pan", "2,3"))))
SCROLLER = gdtf_bytes(gdtf_xml(name="Scroller", geometries=GEO, modes=mode(
    "Dubbel", "Body", kanaal("Body", "Dimmer", "1,2", dmx_break="1") + kanaal("Body", "Color1", "1", dmx_break="2"))))
PAR_JSON = json.dumps({"name": "Par", "categories": ["Color Changer"],
                       "availableChannels": {"R": {}, "G": {}, "B": {}},
                       "modes": [{"name": "3ch", "channels": ["R", "G", "B"]}]})


class Basis(unittest.TestCase):
    def setUp(self):
        self._oud = library.DATA_DIRS
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        data = self.tmp / "data"
        (data / "gdtf").mkdir(parents=True)
        (data / "ofl" / "acme").mkdir(parents=True)
        (data / "gdtf" / "acme@test-spot.gdtf").write_bytes(SPOT)
        (data / "gdtf" / "acme@scroller.gdtf").write_bytes(SCROLLER)
        (data / "ofl" / "acme" / "par.json").write_text(PAR_JSON, encoding="utf-8")
        library.DATA_DIRS = [data / "ofl", data / "gdtf"]
        self.lib = library.load_library()
        self.plan = patchlib.new_plan("Zaal A")
        patchlib.add_fixture(self.plan, "acme/test-spot.gdtf", "Standard", address=1, label="Spot", library=self.lib)
        patchlib.add_fixture(self.plan, "acme/par", "3ch", universe=2, address=1, label="Par", library=self.lib)
        # Een fixture met twee breaks staat in het plan als twee regels, zoals de MVR-import ze maakt.
        self.plan["universes"]["1"].append({"label": "106 · break 1", "fixture": "acme/scroller.gdtf",
                                            "mode": "Dubbel (break 1)", "address": 20, "footprint": 2})
        self.plan["universes"]["2"].append({"label": "106 · break 2", "fixture": "acme/scroller.gdtf",
                                            "mode": "Dubbel (break 2)", "address": 88, "footprint": 1})

    def tearDown(self):
        library.DATA_DIRS = self._oud


class TestMvrExport(Basis):
    def _export(self, naam="rig.mvr", **kw):
        pad = self.tmp / naam
        uit = export.plan_naar_mvr(self.plan, pad, library=self.lib, **kw)
        with zipfile.ZipFile(pad) as z:
            root = ET.fromstring(z.read("GeneralSceneDescription.xml"))
            leden = sorted(z.namelist())
        return root, leden, uit

    def test_container_en_kop(self):
        root, leden, _ = self._export()
        self.assertEqual((root.get("verMajor"), root.get("verMinor"), root.get("provider")), ("1", "6", "showtools"))
        self.assertEqual(root.get("providerVersion"), "0.4.0")
        self.assertEqual(leden, ["GeneralSceneDescription.xml", "acme@Par@showtools-ofl.gdtf", "acme@scroller.gdtf",
                                 "acme@test-spot.gdtf"])
        laag = root.find("Scene/Layers/Layer")
        self.assertEqual(laag.get("name"), "Zaal A")
        uuid.UUID(laag.get("uuid"))

    def test_fixtures_ids_adressen_als_getal(self):
        root, _, _ = self._export()
        fixtures = root.findall(".//Fixture")
        rijen = [(f.get("name"), f.findtext("FixtureID"), f.findtext("UnitNumber"),
                  [(a.get("break"), a.text) for a in f.findall("Addresses/Address")]) for f in fixtures]
        self.assertEqual(rijen, [
            ("Spot 1", "1", "0", [("0", "1")]),
            ("106", "2", "0", [("0", "20"), ("1", "600")]),   # break 2: universe 2, adres 88 = 512 + 88
            ("Par 1", "3", "0", [("0", "513")]),
        ])

    def test_gdtf_mee_en_ofl_met_gemaakt_gdtf(self):
        # Sinds 13 okt 2026 krijgt een OFL-fixture een GDTF uit de OFL-data (lib/ofl_gdtf.py): zonder
        # type patcht grandMA3 hem niet (onPC 2.5.1.0, 8 en 11 okt 2026: "1 MISSING" in Prepare).
        root, leden, uit = self._export()
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertEqual((f["Spot 1"].findtext("GDTFSpec"), f["Spot 1"].findtext("GDTFMode")),
                         ("acme@test-spot.gdtf", "Standard"))
        self.assertEqual(f["106"].findtext("GDTFMode"), "Dubbel")
        self.assertEqual((f["Par 1"].findtext("GDTFSpec"), f["Par 1"].findtext("GDTFMode")),
                         ("acme@Par@showtools-ofl.gdtf", "3ch"))
        self.assertEqual(uit.gemaakt, ["acme@Par@showtools-ofl.gdtf"])
        self.assertEqual(uit.zonder_gdtf, [])
        self.assertIn("acme@Par@showtools-ofl.gdtf", leden)
        self.assertEqual(uit.gdtf, ["acme@Par@showtools-ofl.gdtf", "acme@scroller.gdtf", "acme@test-spot.gdtf"])

    def test_zonder_gdtf_maken_gaat_ofl_zonder_gdtfspec(self):
        root, leden, uit = self._export(gdtf_maken=False)
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertIsNone(f["Par 1"].find("GDTFSpec"))
        self.assertEqual(uit.zonder_gdtf, ["Par 1 (acme/par, 3ch)"])
        self.assertEqual((uit.gemaakt, leden), ([], ["GeneralSceneDescription.xml", "acme@scroller.gdtf",
                                                     "acme@test-spot.gdtf"]))

    def test_een_fixture_een_gdtf_ook_bij_meer_regels(self):
        patchlib.add_fixture(self.plan, "acme/par", "3ch", universe=3, address=1, count=3, label="Extra",
                             library=self.lib)
        root, leden, uit = self._export()
        self.assertEqual(uit.gemaakt, ["acme@Par@showtools-ofl.gdtf"])
        specs = [x.findtext("GDTFSpec") for x in root.findall(".//Fixture") if x.get("name").startswith(("Par", "Extra"))]
        self.assertEqual(specs, ["acme@Par@showtools-ofl.gdtf"] * 4)

    def test_twee_ofl_fixtures_met_dezelfde_naam_krijgen_elk_een_gdtf(self):
        (self.tmp / "data" / "ofl" / "acme" / "par-2.json").write_text(PAR_JSON, encoding="utf-8")
        self.lib = library.load_library()
        patchlib.add_fixture(self.plan, "acme/par-2", "3ch", universe=3, address=1, label="Tweede", library=self.lib)
        root, leden, uit = self._export()
        self.assertEqual(uit.gemaakt, ["acme@Par@showtools-ofl.gdtf", "acme@Par@showtools-ofl@acme-par-2.gdtf"])
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertEqual(f["Tweede 1"].findtext("GDTFSpec"), "acme@Par@showtools-ofl@acme-par-2.gdtf")
        self.assertIn("acme@Par@showtools-ofl@acme-par-2.gdtf", leden)

    def test_gemaakt_gdtf_vervangt_geen_bestaand_gdtf_met_dezelfde_naam(self):
        # Een eerder geïmporteerd GDTF dat zo heet als het gemaakte (ook al staat het later in het plan):
        # dat blijft staan, en het gemaakte krijgt de key erbij.
        oud_pad = self.tmp / "data" / "gdtf" / "acme@Par@showtools-ofl.gdtf"
        oud_pad.write_bytes(gdtf_bytes(gdtf_xml(name="Oude Par", geometries=GEO, modes=mode(
            "Standard", "Body", kanaal("Body", "Dimmer", "1")))))
        self.lib = library.load_library()
        oud = next(fx for fx in self.lib if fx.source_file.name == oud_pad.name)
        patchlib.add_fixture(self.plan, oud.key, "Standard", universe=3, address=1, label="Oud", library=self.lib)
        root, leden, uit = self._export()
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertEqual(f["Oud 1"].findtext("GDTFSpec"), "acme@Par@showtools-ofl.gdtf")
        self.assertEqual(f["Par 1"].findtext("GDTFSpec"), "acme@Par@showtools-ofl@acme-par.gdtf")
        self.assertEqual(uit.gemaakt, ["acme@Par@showtools-ofl@acme-par.gdtf"])
        with zipfile.ZipFile(self.tmp / "rig.mvr") as z:
            self.assertEqual(z.read("acme@Par@showtools-ofl.gdtf"), oud_pad.read_bytes())

    def test_mode_die_de_ofl_fixture_niet_heeft_gaat_zonder_gdtf(self):
        # Een plan van een oudere OFL-versie, met een mode die nu anders heet: niet gokken, en geen
        # GDTF in de zip waar geen fixture naar verwijst.
        self.plan["universes"]["2"][0]["mode"] = "3-channel"
        root, leden, uit = self._export()
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertIsNone(f["Par 1"].find("GDTFSpec"))
        self.assertEqual(uit.zonder_gdtf, ["Par 1 (acme/par, 3-channel)"])
        self.assertEqual((uit.gemaakt, leden), ([], ["GeneralSceneDescription.xml", "acme@scroller.gdtf",
                                                     "acme@test-spot.gdtf"]))

    def test_een_gdtf_dat_niet_lukt_wordt_gemeld_en_de_rest_gaat_door(self):
        # Een OFL-bestand dat na het laden kapot is: geen GDTF, wel een melding en de rest van de export.
        (self.tmp / "data" / "ofl" / "acme" / "par.json").write_text("{kapot", encoding="utf-8")
        root, _, uit = self._export()
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertIsNone(f["Par 1"].find("GDTFSpec"))
        self.assertEqual(uit.zonder_gdtf, ["Par 1 (acme/par, 3ch)"])
        self.assertTrue(any("acme/par" in m and "cannot make a GDTF" in m for m in uit.meldingen), uit.meldingen)
        self.assertEqual(f["Spot 1"].findtext("GDTFSpec"), "acme@test-spot.gdtf")

    def test_uuids_geldig_en_stabiel(self):
        eerste, _, _ = self._export("a.mvr")
        tweede, _, _ = self._export("b.mvr")
        u1 = [f.get("uuid") for f in eerste.findall(".//Fixture")]
        u2 = [f.get("uuid") for f in tweede.findall(".//Fixture")]
        self.assertEqual(u1, u2)
        self.assertEqual(len(set(u1)), 3)
        for u in u1:
            self.assertEqual(uuid.UUID(u).version, 5)

    def test_eigen_fixture_id_en_startnummer(self):
        self.plan["universes"]["2"][0]["fid"] = 501
        root, _, _ = self._export(eerste_id=101)
        ids = [f.findtext("FixtureID") for f in root.findall(".//Fixture")]
        self.assertEqual(ids, ["101", "102", "501"])

    def test_dubbel_fixture_id_wordt_geweigerd(self):
        self.plan["universes"]["1"][0]["fid"] = 7
        self.plan["universes"]["2"][0]["fid"] = 7
        with self.assertRaises(ValueError):
            self._export()

    def test_losse_break_houdt_zijn_breaknummer_en_wordt_gemeld(self):
        # Alleen break 2 van de scroller in het plan: het adres hoort bij break 2, niet bij break 1.
        self.plan["universes"]["1"] = [e for e in self.plan["universes"]["1"] if "break" not in e["label"]]
        root, _, uit = self._export()
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertEqual([(a.get("break"), a.text) for a in f["106"].findall("Addresses/Address")], [("1", "600")])
        self.assertTrue(any("106" in m and "break 1" in m for m in uit.meldingen), uit.meldingen)

    def test_dubbele_break_wordt_geweigerd(self):
        self.plan["universes"]["2"].append({"label": "106 · break 1", "fixture": "acme/scroller.gdtf",
                                            "mode": "Dubbel (break 1)", "address": 300, "footprint": 2})
        with self.assertRaises(ValueError):
            self._export()

    def test_round_trip_via_de_eigen_import(self):
        # Het gemaakte GDTF van de Par gaat bij de import terug naar de OFL-fixture: zelfde plan.
        pad = self.tmp / "rond.mvr"
        export.plan_naar_mvr(self.plan, pad, library=self.lib)
        terug = mvr.mvr_naar_plan(pad, "terug")
        regels = sorted((u, e["address"], e["fixture"], e["mode"], e["footprint"])
                        for u, entries in terug.plan["universes"].items() for e in entries)
        self.assertEqual(regels, [
            ("1", 1, "acme/test-spot.gdtf", "Standard", 3),
            ("1", 20, "acme/scroller.gdtf", "Dubbel (break 1)", 2),
            ("2", 1, "acme/par", "3ch", 3),
            ("2", 88, "acme/scroller.gdtf", "Dubbel (break 2)", 1),
        ])
        self.assertEqual(terug.meldingen, [])
        self.assertEqual(terug.ofl, {"acme@Par@showtools-ofl.gdtf": "acme/par"})
        self.assertNotIn("acme@Par@showtools-ofl.gdtf", terug.gdtf)   # wordt dus niet als type geïnstalleerd

    def test_round_trip_houdt_het_gdtf_als_de_ofl_fixture_er_niet_meer_is(self):
        pad = self.tmp / "rond.mvr"
        export.plan_naar_mvr(self.plan, pad, library=self.lib)
        zonder_par = [fx for fx in self.lib if fx.key != "acme/par"]
        terug = mvr.mvr_naar_plan(pad, "terug", library=zonder_par)
        par = [e for e in terug.plan["universes"]["2"] if e["address"] == 1]
        self.assertEqual([(e["fixture"], e["mode"], e["footprint"]) for e in par], [("acme/par.gdtf", "3ch", 3)])
        self.assertIn("acme@Par@showtools-ofl.gdtf", terug.gdtf)
        self.assertEqual(terug.ofl, {})

    def test_round_trip_houdt_het_gdtf_als_de_ofl_data_veranderd_is(self):
        # Een nieuwere OFL-versie met een andere footprint: dan hoort het GDTF uit de MVR bij de patch.
        pad = self.tmp / "rond.mvr"
        export.plan_naar_mvr(self.plan, pad, library=self.lib)
        (self.tmp / "data" / "ofl" / "acme" / "par.json").write_text(json.dumps({
            "name": "Par", "categories": ["Color Changer"], "availableChannels": {"R": {}, "G": {}, "B": {}, "W": {}},
            "modes": [{"name": "3ch", "channels": ["R", "G", "B", "W"]}]}), encoding="utf-8")
        terug = mvr.mvr_naar_plan(pad, "terug", library=library.load_library())
        par = [e for e in terug.plan["universes"]["2"] if e["address"] == 1]
        self.assertEqual([(e["fixture"], e["mode"], e["footprint"]) for e in par], [("acme/par.gdtf", "3ch", 3)])
        self.assertIn("acme@Par@showtools-ofl.gdtf", terug.gdtf)
        self.assertEqual(terug.ofl, {})

    def test_round_trip_zonder_gdtf_maken(self):
        pad = self.tmp / "rond.mvr"
        export.plan_naar_mvr(self.plan, pad, library=self.lib, gdtf_maken=False)
        terug = mvr.mvr_naar_plan(pad, "terug")
        self.assertTrue(any("Par 1" in m and "GDTFSpec" in m for m in terug.meldingen), terug.meldingen)


class TestPatchsheets(Basis):
    def _csv(self, tafel, **kw):
        return list(csv.DictReader(io.StringIO(export.patchsheet(self.plan, tafel, library=self.lib, **kw))))

    def test_grandma2_commando(self):
        rijen = self._csv("ma2")
        self.assertEqual([(r["fixture_id"], r["universe"], r["address"], r["command"]) for r in rijen], [
            ("1", "1", "1", "Assign Dmx 1.1 At Fixture 1"),
            ("2", "1", "20", "Assign Dmx 1.20 At Fixture 2 /break=1"),
            ("2", "2", "88", "Assign Dmx 2.88 At Fixture 2 /break=2"),
            ("3", "2", "1", "Assign Dmx 2.1 At Fixture 3"),
        ])
        self.assertEqual(rijen[3]["manufacturer"], "acme")
        self.assertEqual(export.patchsheet(self.plan, "ma2", library=self.lib).splitlines()[0],
                         "fixture_id,label,manufacturer,model,mode,channels,universe,address,command,note")

    def test_hog_commando(self):
        rijen = self._csv("hog", eerste_id=101)
        self.assertEqual([r["command"] for r in rijen], ["Fixture 101 @ 1/1", "", "", "Fixture 103 @ 2/1"])
        # Voor de scroller (twee breaks) geen commandoregel, wel waar je het wél doet.
        self.assertEqual([bool(r["note"]) for r in rijen], [False, True, True, False])
        self.assertIn("Fixture Patch", rijen[1]["note"])

    def test_losse_break_in_de_patchsheet(self):
        self.plan["universes"]["1"] = [e for e in self.plan["universes"]["1"] if "break" not in e["label"]]
        rijen = self._csv("ma2")
        scroller = [r for r in rijen if r["label"] == "106"]
        self.assertEqual([r["command"] for r in scroller], ["Assign Dmx 2.88 At Fixture 3 /break=2"])
        self.assertIn("break 1", scroller[0]["note"])

    def test_formules_in_labels_worden_onschadelijk(self):
        # Een label uit een vreemde MVR mag in Excel geen formule worden.
        self.plan["universes"]["1"][0]["label"] = "=HYPERLINK(\"x\")"
        rijen = self._csv("ma2")
        self.assertEqual(rijen[0]["label"], "'=HYPERLINK(\"x\")")
        regels = list(csv.DictReader(io.StringIO(patchlib.to_csv(self.plan))))
        self.assertEqual(regels[0]["label"], "'=HYPERLINK(\"x\")")

    def test_twee_ids_voor_een_fixture_wordt_geweigerd(self):
        self.plan["universes"]["1"][1]["fid"] = 5   # 106 · break 1
        self.plan["universes"]["2"][1]["fid"] = 6   # 106 · break 2
        with self.assertRaises(ValueError):
            self._csv("ma2")

    def test_onbekende_tafel(self):
        with self.assertRaises(ValueError):
            export.patchsheet(self.plan, "avolites", library=self.lib)


class TestPatchregelZoektOpDeExacteKey(Basis):
    """Een key die niet in de bibliotheek staat, werd via find() een andere fixture.

    find() is voor wat een mens intypt: exacte key, dan exacte naam, dan een deel van naam of key.
    Een patchregel bevat een key; 'acme/pa' (bestaat niet) werd zo stil 'acme/par', met diens GDTF.
    """

    def setUp(self):
        super().setUp()
        self.plan["universes"]["2"][0]["fixture"] = "acme/pa"   # zelfde mode (3ch) als de echte Par

    def test_mvr_kiest_geen_andere_fixture_en_meldt_het(self):
        pad = self.tmp / "rig.mvr"
        uit = export.plan_naar_mvr(self.plan, pad, library=self.lib)
        with zipfile.ZipFile(pad) as z:
            root = ET.fromstring(z.read("GeneralSceneDescription.xml"))
            leden = sorted(z.namelist())
        f = {x.get("name"): x for x in root.findall(".//Fixture")}
        self.assertIsNone(f["Par 1"].find("GDTFSpec"))
        self.assertEqual(uit.gemaakt, [])
        self.assertNotIn("acme@Par@showtools-ofl.gdtf", leden)
        self.assertEqual(uit.zonder_gdtf, ["Par 1 (acme/pa, 3ch)"])
        self.assertTrue(any("acme/pa" in m and "not in the library" in m for m in uit.meldingen), uit.meldingen)

    def test_patchsheet_noemt_geen_andere_fixture(self):
        rijen = list(csv.DictReader(io.StringIO(export.patchsheet(self.plan, "ma2", library=self.lib))))
        par = [r for r in rijen if r["label"] == "Par 1"][0]
        self.assertEqual((par["manufacturer"], par["model"]), ("", "acme/pa"))
        self.assertIn("not in the library", par["note"])

    def test_de_exacte_key_werkt_ook_met_andere_hoofdletters(self):
        self.plan["universes"]["2"][0]["fixture"] = "ACME/Par"
        uit = export.plan_naar_mvr(self.plan, self.tmp / "rig.mvr", library=self.lib)
        self.assertEqual(uit.gemaakt, ["acme@Par@showtools-ofl.gdtf"])


class TestVerouderdeFootprint(Basis):
    """De footprint in een plan is een momentopname van `patch add`.

    Verandert de mode in de bibliotheek daarna (OFL bijgewerkt, een nieuwer GDTF), dan ging het oude
    getal stil naar de tafel: de MVR stuurt de mode zoals hij nu is, op adressen die met het oude
    getal berekend zijn, dus met een overlap die de planner nooit toestond.
    """

    def setUp(self):
        super().setUp()
        self.plan["universes"]["2"][0]["footprint"] = 2   # mode 3ch van acme/par heeft er 3

    def test_mvr_export_weigert_en_zegt_waarom(self):
        with self.assertRaises(ValueError) as fout:
            export.plan_naar_mvr(self.plan, self.tmp / "rig.mvr", library=self.lib)
        tekst = str(fout.exception)
        for stuk in ("Par 1", "2 channels", "3ch", "3"):
            self.assertIn(stuk, tekst)
        self.assertFalse((self.tmp / "rig.mvr").exists())

    def test_patchsheets_weigeren_ook(self):
        for tafel in ("ma2", "hog"):
            with self.subTest(tafel=tafel), self.assertRaises(ValueError):
                export.patchsheet(self.plan, tafel, library=self.lib)

    def test_patch_show_waarschuwt(self):
        tekst = patchlib.plan_summary(self.plan, library=self.lib)
        self.assertIn("⚠ STALE FOOTPRINT", tekst)
        self.assertIn("Par 1", tekst)
        self.assertNotIn("⚠", patchlib.plan_summary(self.plan))   # zonder bibliotheek: als vroeger

    def test_een_fixture_die_de_bibliotheek_niet_kent_wordt_niet_getoetst(self):
        self.plan["universes"]["2"][0]["fixture"] = "acme/weg"
        uit = export.plan_naar_mvr(self.plan, self.tmp / "rig.mvr", library=self.lib)
        self.assertIn("Par 1 (acme/weg, 3ch)", uit.zonder_gdtf)

    def test_breaks_van_een_gdtf_tellen_per_break(self):
        # De scroller staat als twee regels (break 1: 2 kanalen, break 2: 1): die kloppen.
        self.plan["universes"]["2"][0]["footprint"] = 3
        export.plan_naar_mvr(self.plan, self.tmp / "rig.mvr", library=self.lib)
        self.assertEqual(patchlib.verouderde_footprints(self.plan, self.lib), [])


class TestVerouderdeFootprintOveral(Basis):
    """Eerst kenden alleen `patch show` en `export` de controle.

    `patch add` zette een nieuwe fixture op de echte kanalen van de verouderde regel, en `patch csv`
    en `cue gen` rekenden stil met het oude getal. Wat adressen rekent of het plan naar buiten
    brengt, weigert nu; een positie zetten of de regel verwijderen (repareren) mag wel.
    """

    def setUp(self):
        super().setUp()
        self.plan["universes"]["2"][0]["footprint"] = 2   # mode 3ch van acme/par heeft er 3

    def test_patch_add_in_die_universe_weigert_en_laat_het_plan_heel(self):
        voor = json.dumps(self.plan, sort_keys=True)
        with self.assertRaisesRegex(ValueError, "stale footprint"):
            patchlib.add_fixture(self.plan, "acme/par", "3ch", universe=2, library=self.lib)
        self.assertEqual(json.dumps(self.plan, sort_keys=True), voor)

    def test_patch_add_in_een_andere_universe_mag(self):
        patchlib.add_fixture(self.plan, "acme/par", "3ch", universe=3, library=self.lib)

    def test_patch_move_weigert(self):
        with self.assertRaisesRegex(ValueError, "stale footprint"):
            patchlib.move_entry(self.plan, 2, 1, 10)

    def test_patch_csv_weigert(self):
        with self.assertRaisesRegex(ValueError, "stale footprint"):
            patchlib.to_csv(self.plan)

    def test_cue_gen_weigert(self):
        show = {"bpm": 120, "sections": [{"name": "A", "bars": 1, "mood": "calm"}]}
        with self.assertRaisesRegex(ValueError, "stale footprint"):
            cuelib.generate(self.plan, show, library=self.lib)

    def test_repareren_mag(self):
        patchlib.zet_positie(self.plan, 2, 1, [1.0, 2.0, 3.0])
        patchlib.remove_entry(self.plan, 2, 1)
        self.assertEqual(patchlib.verouderde_footprints(self.plan, self.lib), [])
        patchlib.add_fixture(self.plan, "acme/par", "3ch", universe=2, library=self.lib)


class TestExportCli(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), "export", *args],
                              capture_output=True, encoding="utf-8")

    def _plan(self, tmp: Path) -> Path:
        plan = patchlib.new_plan("cli")
        patchlib.add_fixture(plan, "samples/generic-spot", "16ch", count=2, address=1)
        pad = tmp / "plan.json"
        patchlib.save_plan(plan, pad)
        return pad

    def test_export_mvr(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        r = self._run("mvr", str(self._plan(tmp)), "-o", str(tmp / "rig.mvr"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 GDTF type(s) made from the OFL data", r.stdout)
        self.assertIn("Generic@Generic Moving Head Spot 250@showtools-ofl.gdtf", r.stdout)
        self.assertNotIn("1 MISSING", r.stdout)
        with zipfile.ZipFile(tmp / "rig.mvr") as z:
            self.assertEqual(sorted(z.namelist()), ["GeneralSceneDescription.xml",
                                                    "Generic@Generic Moving Head Spot 250@showtools-ofl.gdtf"])

    def test_export_mvr_geen_gdtf(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        r = self._run("mvr", str(self._plan(tmp)), "-o", str(tmp / "rig.mvr"), "--no-gdtf")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("without a GDTF", r.stdout)
        self.assertIn("1 MISSING", r.stdout)       # wat onPC 2.5.1.0 dan in Prepare laat zien (11 okt 2026)
        with zipfile.ZipFile(tmp / "rig.mvr") as z:
            self.assertEqual(z.namelist(), ["GeneralSceneDescription.xml"])

    def test_export_hog_csv(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        r = self._run("hog", str(self._plan(tmp)), "-o", str(tmp / "hog.csv"), "--first-id", "11")
        self.assertEqual(r.returncode, 0, r.stderr)
        tekst = (tmp / "hog.csv").read_text(encoding="utf-8")
        self.assertIn("Fixture 11 @ 1/1", tekst)
        self.assertIn("Fixture 12 @ 1/17", tekst)


if __name__ == "__main__":
    unittest.main()
