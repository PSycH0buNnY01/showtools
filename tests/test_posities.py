"""Tests voor posities in de MVR: een Matrix per fixture, heen en terug.

Bron: MVR 1.6 (DIN SPEC 15801), "Node Definition: Matrix": rechtshandig, Z omhoog, 1 eenheid
= 1 mm; een 4x3-matrix {u1,u2,u3}{v1,v2,v3}{w1,w2,w3}{o1,o2,o3}. Een object ligt "inside the
parent coordinate system": een punt (x, y, z) van het object ligt in de ouder op
x·u + y·v + z·w + o (libMVRgdtf VWTransformMatrix::TransformPoint; pymvr en BlenderDMX lezen de
rijen net zo). De verwachte getallen hieronder zijn met de hand uitgerekend, niet uit de code.

Draaien:  python3 -m unittest discover -s tests
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gdtf_maker import gdtf_bytes, gdtf_xml, kanaal, mode, mvr_bytes, mvr_fixture, scene_xml  # noqa: E402
from lib import export, library, mvr  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib import positie  # noqa: E402

# Het voorbeeld uit de MVR-spec (Fixture-node): een gedraaide fixture op 6,0 / 2,8 / 5,0 m.
SPEC_MATRIX = ("{0.158127,-0.987419,0.000000}{0.987419,0.158127,0.000000}"
               "{0.000000,0.000000,1.000000}{6020.939200,2838.588955,4978.134459}")
# 90° om Z: de x-as van het object wijst in de ouder langs +y, de y-as langs −x.
KWARTSLAG = "{0,1,0}{-1,0,0}{0,0,1}"
# Het patroon van `matrixtype` in mvr.xsd (mvrdevelopment/spec): wat een lezer met het XSD eist.
XSD_MATRIX = re.compile(r"(\{-?[0-9]+\.?[0-9]*(e-?[0-9]*)?(,-?[0-9]+\.?[0-9]*(e-?[0-9]*)?){2}\}){4}")

GEO = '<Geometry Name="Body"><Axis Name="Yoke"><Beam Name="Beam"/></Axis></Geometry>'
SPOT = gdtf_bytes(gdtf_xml(name="Test Spot", geometries=GEO, modes=mode(
    "Standard", "Body", kanaal("Body", "Dimmer", "1") + kanaal("Yoke", "Pan", "2,3"))))
SCROLLER = gdtf_bytes(gdtf_xml(name="Scroller", geometries=GEO, modes=mode(
    "Dubbel", "Body", kanaal("Body", "Dimmer", "1,2", dmx_break="1") + kanaal("Body", "Color1", "1", dmx_break="2"))))
PAR_JSON = json.dumps({"name": "Par", "categories": ["Color Changer"],
                       "availableChannels": {"R": {}, "G": {}, "B": {}},
                       "modes": [{"name": "3ch", "channels": ["R", "G", "B"]}]})


def _uuid(n: int) -> str:
    return f"00000000-0000-0000-0000-{n:012d}"


def _bijna(test: unittest.TestCase, a, b, plaatsen: int = 6) -> None:
    """Lijsten (ook genest) getal voor getal gelijk tot op `plaatsen` decimalen."""
    if isinstance(a, (list, tuple)):
        test.assertEqual(len(a), len(b), (a, b))
        for x, y in zip(a, b):
            _bijna(test, x, y, plaatsen)
    else:
        test.assertAlmostEqual(a, b, places=plaatsen)


class TestMatrix(unittest.TestCase):
    def test_spec_voorbeeld_lezen(self):
        m = positie.lees_matrix(SPEC_MATRIX)
        _bijna(self, m, [[0.158127, -0.987419, 0], [0.987419, 0.158127, 0], [0, 0, 1],
                         [6020.9392, 2838.588955, 4978.134459]])

    def test_exponent_zoals_capture_hem_schrijft_en_witruimte_eromheen(self):
        m = positie.lees_matrix(" {8.53590478e-08,-1.50995803e-07,1.00000036} {1.48444723e-08,1,1.50995859e-07}"
                                "{-1.00000095,1.41110048e-08,8.53590052e-08}{-6670.87305,-890.867859,5565.0166} ")
        _bijna(self, m[3], [-6670.87305, -890.867859, 5565.0166])

    def test_ongeldig_geeft_none(self):
        for tekst in ("", "0", "{1,0,0}{0,1,0}{0,0,1}", "{1,0,0,0}{0,1,0,0}{0,0,1,0}{0,0,0,1}",
                      "{a,0,0}{0,1,0}{0,0,1}{0,0,0}", "{nan,0,0}{0,1,0}{0,0,1}{0,0,0}",
                      "{1e999,0,0}{0,1,0}{0,0,1}{0,0,0}",   # past op het patroon, maar float() maakt er inf van
                      "{1 0,0,0}{0,1,0}{0,0,1}{0,0,0}",     # geen 10: witruimte binnen een getal is een fout
                      "{1_0,0,0}{0,1,0}{0,0,1}{0,0,0}",     # float() slikt 1_0, het XSD niet
                      "{\u0661,0,0}{0,1,0}{0,0,1}{0,0,0}",  # Arabisch-Indische 1: float() wel, XSD [0-9] niet
                      "{1,0,0}{0,1,0}{0,0,1}{0,0,0}x", None):
            with self.subTest(tekst=tekst):
                self.assertIsNone(positie.lees_matrix(tekst))

    def test_geen_regex_valkuil_bij_lange_getallen(self):
        # Het eerste patroon backtrackte exponentieel (ReDoS) op lange getallen gevolgd door één
        # fout teken; 5 cijfers per getal duurde al >15 s. Een MVR komt
        # van buiten (upload in de web-UI), dus dit moet lineair blijven. Apart proces: een
        # hangende regex is in-proces niet te onderbreken.
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from lib import positie; "
                "g = '{' + ','.join(['1' * 400] * 3) + '}'; "
                "lang = '{' + ','.join(['0.' + '1' * 400] * 3) + '}'; "   # lang maar eindig
                "print(positie.lees_matrix(g * 4 + 'x'), positie.lees_matrix(lang * 4) is not None)")
        r = subprocess.run([sys.executable, "-c", code, str(ROOT)],
                           capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.stdout.split(), ["None", "True"], r.stderr)

    def test_samenstellen_volgt_de_spec(self):
        # Ouder: kwartslag om Z, oorsprong op x = 1000 mm. Kind: 500 mm langs zijn eigen x-as.
        ouder = positie.lees_matrix(KWARTSLAG + "{1000,0,0}")
        kind = positie.lees_matrix("{1,0,0}{0,1,0}{0,0,1}{500,0,0}")
        m = positie.samenstellen(ouder, kind)
        _bijna(self, m, [[0, 1, 0], [-1, 0, 0], [0, 0, 1], [1000, 500, 0]])

    def test_tekst_volgt_het_xsd_patroon(self):
        m = ((1.0, -0.0, 1e-9), (0.0, 1.0, 0.0), (-3.5, 0.0, 1.0), (12345678.9, -0.0000001, 6000.0))
        tekst = positie.matrix_tekst(m)
        self.assertRegex(tekst, XSD_MATRIX)
        self.assertTrue(XSD_MATRIX.fullmatch(tekst), tekst)
        self.assertNotIn("-0.000000", tekst)
        self.assertEqual(tekst.split("}{")[3], "12345678.900000,0.000000,6000.000000}")

    def test_plan_heen_en_terug(self):
        m = positie.lees_matrix(SPEC_MATRIX)
        velden = positie.naar_plan(m)
        _bijna(self, velden["position"], [6.0209392, 2.838588955, 4.978134459])
        _bijna(self, positie.uit_plan(velden["position"], velden["orientation"]), m, plaatsen=4)

    def test_hangend_zonder_draaiing_krijgt_geen_orientatie(self):
        velden = positie.naar_plan(positie.lees_matrix("{1,0,0}{0,1,0}{0,0,1}{0,-2500,6000}"))
        self.assertEqual(velden, {"position": [0.0, -2.5, 6.0]})

    def test_xyz_controleren(self):
        self.assertEqual(positie.controleer_xyz([2.5, 0, 6]), [2.5, 0.0, 6.0])
        for fout in ([1, 2], [1, 2, 3, 4], [1, "2", 3], [1, True, 3], [float("nan"), 0, 0],
                     [float("inf"), 0, 0], "1,2,3", None):
            with self.subTest(fout=fout), self.assertRaises(ValueError):
                positie.controleer_xyz(fout)

    def test_overzicht_in_meter(self):
        self.assertEqual(positie.tekst_m([2.0, -0.0, 6.5]), "2, 0, 6.5 m")
        self.assertEqual(positie.tekst_m([0.0004, 1.2346, -3.0]), "0, 1.235, -3 m")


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

    def tearDown(self):
        library.DATA_DIRS = self._oud

    def _export(self, plan, naam="rig.mvr"):
        pad = self.tmp / naam
        uit = export.plan_naar_mvr(plan, pad, library=self.lib)
        with zipfile.ZipFile(pad) as z:
            # Onze eigen uitvoer, net geschreven: geen vreemde XML (zie lib/gdtf.py voor die route).
            root = ET.fromstring(z.read("GeneralSceneDescription.xml"))
        return {f.get("name"): f for f in root.iter("Fixture")}, uit, pad


class TestExport(Basis):
    def test_matrix_per_fixture_met_positie(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/par", "3ch", count=3, address=1, positie=[0, -2.5, 6], stap=[1.5, 0, 0],
                             library=self.lib)
        f, uit, _ = self._export(plan)
        self.assertEqual(f["Par 2"].findtext("Matrix"),
                         "{1.000000,0.000000,0.000000}{0.000000,1.000000,0.000000}"
                         "{0.000000,0.000000,1.000000}{1500.000000,-2500.000000,6000.000000}")
        self.assertEqual(uit.meldingen, [])

    def test_zonder_positie_geen_matrix_en_bij_een_mix_een_melding(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/par", "3ch", address=1, library=self.lib)
        f, uit, _ = self._export(plan)
        self.assertIsNone(f["Par 1"].find("Matrix"))
        self.assertEqual(uit.meldingen, [])
        patchlib.add_fixture(plan, "acme/par", "3ch", address=10, positie=[1, 2, 3], library=self.lib)
        f, uit, _ = self._export(plan)
        self.assertIsNone(f["Par 1"].find("Matrix"))
        self.assertIsNotNone(f["Par 2"].find("Matrix"))
        self.assertTrue(any("1 of the 2" in m and "position" in m for m in uit.meldingen), uit.meldingen)

    def test_meerdelige_fixture_heeft_een_positie(self):
        plan = patchlib.new_plan("Zaal")
        plan["universes"]["1"] = [{"label": "106 · break 1", "fixture": "acme/scroller.gdtf",
                                   "mode": "Dubbel (break 1)", "address": 20, "footprint": 2, "position": [1, 0, 5]}]
        plan["universes"]["2"] = [{"label": "106 · break 2", "fixture": "acme/scroller.gdtf",
                                   "mode": "Dubbel (break 2)", "address": 88, "footprint": 1}]
        f, _, _ = self._export(plan)
        self.assertTrue(f["106"].findtext("Matrix").endswith("{1000.000000,0.000000,5000.000000}"))
        plan["universes"]["2"][0]["position"] = [9, 9, 9]
        with self.assertRaises(ValueError) as ctx:
            self._export(plan)
        self.assertIn("106", str(ctx.exception))

    def test_orientatie_gaat_mee(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/par", "3ch", address=1, positie=[1, 2, 3], library=self.lib)
        plan["universes"]["1"][0]["orientation"] = [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]
        f, _, _ = self._export(plan)
        self.assertEqual(f["Par 1"].findtext("Matrix"),
                         "{0.000000,1.000000,0.000000}{-1.000000,0.000000,0.000000}"
                         "{0.000000,0.000000,1.000000}{1000.000000,2000.000000,3000.000000}")

    def test_kapotte_positie_in_het_plan_is_een_fout(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/par", "3ch", address=1, library=self.lib)
        plan["universes"]["1"][0]["position"] = [1, "twee", 3]
        with self.assertRaises(ValueError):
            self._export(plan)

    def test_meldingen_ook_zonder_te_schrijven(self):
        # De web-UI toont de meldingen bij de exportknop zonder eerst een MVR te bouwen.
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/par", "3ch", address=1, library=self.lib)
        patchlib.add_fixture(plan, "acme/par", "3ch", address=10, positie=[1, 2, 3], library=self.lib)
        _, uit, _ = self._export(plan)
        self.assertEqual(export.controleer(plan, library=self.lib), uit.meldingen)


class TestImport(unittest.TestCase):
    def _import(self, kinderen: str, laag_matrix: str | None = None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        pad = tmp / "rig.mvr"
        pad.write_bytes(mvr_bytes(scene_xml(kinderen, laag_matrix=laag_matrix), {"Acme@Test Spot.gdtf": SPOT}))
        uit = mvr.mvr_naar_plan(pad, "Rig")
        return {e["label"]: e for entries in uit.plan["universes"].values() for e in entries}, uit

    def _spot(self, fid: str, adres: str, n: int, matrix: str | None = None, children: str = "") -> str:
        return mvr_fixture(f"Spot {fid}", fid, "Acme@Test Spot.gdtf", "Standard", [(0, adres)], _uuid(n),
                           children=children, matrix=matrix)

    def test_positie_in_meter_en_de_stand(self):
        rijen, _ = self._import(self._spot("1", "1", 1, SPEC_MATRIX))
        _bijna(self, rijen["1"]["position"], [6.0209392, 2.838588955, 4.978134459])
        _bijna(self, rijen["1"]["orientation"], [[0.158127, -0.987419, 0], [0.987419, 0.158127, 0], [0, 0, 1]])

    def test_laag_en_groep_tellen_mee(self):
        # Laag 1 m omhoog; groep een kwartslag om Z op x = 1 m; spot 0,5 m langs de x-as van de groep.
        groep = (f'<GroupObject uuid="{_uuid(9)}" name="Truss"><Matrix>{KWARTSLAG}{{1000,0,0}}</Matrix><ChildList>'
                 + self._spot("1", "1", 1, "{1,0,0}{0,1,0}{0,0,1}{500,0,0}") + "</ChildList></GroupObject>")
        rijen, _ = self._import(groep, laag_matrix="{1,0,0}{0,1,0}{0,0,1}{0,0,1000}")
        _bijna(self, rijen["1"]["position"], [1.0, 0.5, 1.0])
        _bijna(self, rijen["1"]["orientation"], [[0, 1, 0], [-1, 0, 0], [0, 0, 1]])

    def test_zonder_matrix_op_het_pad_geen_positie(self):
        rijen, _ = self._import(self._spot("1", "1", 1))
        self.assertNotIn("position", rijen["1"])

    def test_kapotte_matrix_wordt_gemeld_en_niet_gegokt(self):
        groep = (f'<GroupObject uuid="{_uuid(9)}" name="Truss"><Matrix>0</Matrix><ChildList>'
                 + self._spot("1", "1", 1, "{1,0,0}{0,1,0}{0,0,1}{500,0,0}") + "</ChildList></GroupObject>")
        rijen, uit = self._import(groep + self._spot("2", "10", 2, "{1,0,0}{0,1,0}{0,0,1}{0,0,0}"))
        self.assertNotIn("position", rijen["1"])        # onder de kapotte groep: onbekend
        self.assertEqual(rijen["2"]["position"], [0.0, 0.0, 0.0])
        self.assertTrue(any("Truss" in m and "Matrix" in m for m in uit.meldingen), uit.meldingen)


class TestHeenEnTerug(Basis):
    def test_export_en_import_geven_dezelfde_positie_en_stand(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/test-spot.gdtf", "Standard", count=2, address=1,
                             positie=[-1.25, 3, 7.5], stap=[0.5, 0, 0], library=self.lib)
        plan["universes"]["1"][1]["orientation"] = [[0.158127, -0.987419, 0], [0.987419, 0.158127, 0], [0, 0, 1]]
        _, _, pad = self._export(plan)
        terug = mvr.mvr_naar_plan(pad, "terug")
        rijen = sorted(terug.plan["universes"]["1"], key=lambda e: e["address"])
        _bijna(self, [e["position"] for e in rijen], [[-1.25, 3, 7.5], [-0.75, 3, 7.5]])
        self.assertNotIn("orientation", rijen[0])
        _bijna(self, rijen[1]["orientation"], plan["universes"]["1"][1]["orientation"])


class TestPlanEnCli(Basis):
    def test_positie_zetten_en_wissen_ook_voor_alle_breaks(self):
        plan = patchlib.new_plan("Zaal")
        plan["universes"]["1"] = [{"label": "106 · break 1", "fixture": "acme/scroller.gdtf",
                                   "mode": "Dubbel (break 1)", "address": 20, "footprint": 2,
                                   "position": [1, 0, 5], "orientation": [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]},
                                  {"label": "Ander", "fixture": "acme/par", "mode": "3ch", "address": 1, "footprint": 3}]
        plan["universes"]["2"] = [{"label": "106 · break 2", "fixture": "acme/scroller.gdtf",
                                   "mode": "Dubbel (break 2)", "address": 88, "footprint": 1,
                                   "position": [1, 0, 5], "orientation": [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]}]
        gezet = patchlib.zet_positie(plan, 2, 88, [2, 0, 5])
        self.assertEqual(len(gezet), 2)
        self.assertEqual([e.get("position") for e in (plan["universes"]["1"][0], plan["universes"]["2"][0])],
                         [[2.0, 0.0, 5.0], [2.0, 0.0, 5.0]])
        self.assertNotIn("position", plan["universes"]["1"][1])
        self.assertEqual(plan["universes"]["1"][0]["orientation"], [[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
        patchlib.zet_positie(plan, 1, 20, None)
        for e in (plan["universes"]["1"][0], plan["universes"]["2"][0]):
            self.assertNotIn("position", e)
            self.assertNotIn("orientation", e)   # zonder positie zegt de stand niets meer

    def test_verplaatsen_houdt_de_positie(self):
        plan = patchlib.new_plan("Zaal")
        patchlib.add_fixture(plan, "acme/par", "3ch", address=1, positie=[1, 2, 3], library=self.lib)
        nieuw = patchlib.move_entry(plan, 1, 1, 100)
        self.assertEqual(nieuw["position"], [1.0, 2.0, 3.0])

    def test_plan_met_de_oude_sleutels_laadt_en_wordt_engels_opgeslagen(self):
        # Een plan van voor de Engelse sleutels: `positie` en `orientatie` in plaats van `position`
        # en `orientation`. Het laadt, de export geeft dezelfde Matrix, en opslaan schrijft de nieuwe.
        stand = [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]
        regel = {"label": "Par 1", "fixture": "acme/par", "mode": "3ch", "address": 1, "footprint": 3}
        oud = {"name": "Zaal", "universes": {"1": [dict(regel, positie=[1, 2, 3], orientatie=stand)]}}
        nieuw = {"name": "Zaal", "universes": {"1": [dict(regel, position=[1, 2, 3], orientation=stand)]}}
        pad = self.tmp / "oud.json"
        pad.write_text(json.dumps(oud), encoding="utf-8")
        geladen = patchlib.load_plan(pad)
        self.assertEqual(geladen, nieuw)
        f_oud, _, _ = self._export(geladen, "oud.mvr")
        f_nieuw, _, _ = self._export(json.loads(json.dumps(nieuw)), "nieuw.mvr")
        self.assertEqual(f_oud["Par 1"].findtext("Matrix"), f_nieuw["Par 1"].findtext("Matrix"))
        self.assertEqual(f_oud["Par 1"].findtext("Matrix"),
                         "{0.000000,1.000000,0.000000}{-1.000000,0.000000,0.000000}"
                         "{0.000000,0.000000,1.000000}{1000.000000,2000.000000,3000.000000}")
        patchlib.save_plan(geladen, pad)
        opgeslagen = json.loads(pad.read_text(encoding="utf-8"))["universes"]["1"][0]
        self.assertEqual((opgeslagen["position"], opgeslagen["orientation"]), ([1, 2, 3], stand))
        self.assertNotIn("positie", opgeslagen)
        self.assertNotIn("orientatie", opgeslagen)

    def test_oud_plan_via_de_cli(self):
        # `patch pos` op een plan met de oude sleutel: de positie wordt gezet en het plan heeft daarna
        # alleen `position`; `patch show` toonde de oude positie al.
        pad = self.tmp / "oud.json"
        pad.write_text(json.dumps({"name": "Zaal", "universes": {"1": [
            {"label": "Spot 1", "fixture": "samples/generic-spot", "mode": "16ch", "address": 1, "footprint": 16,
             "positie": [0, -2.5, 6]},
            {"label": "Spot 2", "fixture": "samples/generic-spot", "mode": "16ch", "address": 17, "footprint": 16,
             "positie": [1.5, -2.5, 6]}]}}), encoding="utf-8")
        cmd = [sys.executable, str(ROOT / "showtools.py"), "patch"]
        r = subprocess.run(cmd + ["show", str(pad)], capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("0, -2.5, 6 m", r.stdout)
        r = subprocess.run(cmd + ["pos", str(pad), "1", "17", "3", "0", "6"], capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        regels = json.loads(pad.read_text(encoding="utf-8"))["universes"]["1"]
        self.assertEqual([e.get("position") for e in regels], [[0, -2.5, 6], [3.0, 0.0, 6.0]])
        self.assertFalse(any("positie" in e for e in regels), regels)

    def test_nieuwe_sleutel_wint_van_de_oude(self):
        plan = {"universes": {"1": [{"label": "A", "fixture": "acme/par", "mode": "3ch", "address": 1,
                                     "footprint": 3, "positie": [9, 9, 9], "position": [1, 2, 3]}]}}
        regel = patchlib.controleer_plan(plan)["universes"]["1"][0]
        self.assertEqual(regel["position"], [1, 2, 3])
        self.assertNotIn("positie", regel)

    def test_cli_add_pos_en_show(self):
        plan = self.tmp / "plan.json"
        cmd = [sys.executable, str(ROOT / "showtools.py"), "patch"]
        subprocess.run(cmd + ["new", str(plan), "--name", "Zaal"], check=True, capture_output=True)
        r = subprocess.run(cmd + ["add", str(plan), "samples/generic-spot", "16ch", "--count", "2",
                                  "--position", "0", "0", "6", "--step", "1.5", "0", "0"],
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(plan.read_text(encoding="utf-8"))
        self.assertEqual([e["position"] for e in data["universes"]["1"]], [[0.0, 0.0, 6.0], [1.5, 0.0, 6.0]])
        r = subprocess.run(cmd + ["pos", str(plan), "1", "17", "2", "-0.5", "6.5"], capture_output=True,
                           encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = subprocess.run(cmd + ["show", str(plan)], capture_output=True, encoding="utf-8")
        self.assertIn("2, -0.5, 6.5 m", r.stdout)
        r = subprocess.run(cmd + ["pos", str(plan), "1", "1", "--clear"], capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(plan.read_text(encoding="utf-8"))
        self.assertNotIn("position", data["universes"]["1"][0])
        for fout in (["1", "2"], [], ["1", "2", "3", "--clear"]):
            with self.subTest(fout=fout):
                r = subprocess.run(cmd + ["pos", str(plan), "1", "1", *fout], capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertNotIn("Traceback", r.stderr)

    def test_cli_export_toont_de_meldingen(self):
        # De MVR-export rekende meldingen uit, maar de CLI drukte ze niet af.
        plan = self.tmp / "plan.json"
        cmd = [sys.executable, str(ROOT / "showtools.py")]
        subprocess.run(cmd + ["patch", "new", str(plan)], check=True, capture_output=True)
        subprocess.run(cmd + ["patch", "add", str(plan), "samples/generic-spot", "16ch"], check=True, capture_output=True)
        subprocess.run(cmd + ["patch", "add", str(plan), "samples/generic-spot", "16ch", "--position", "1", "0", "6"],
                       check=True, capture_output=True)
        r = subprocess.run(cmd + ["export", "mvr", str(plan), "-o", str(self.tmp / "rig.mvr")],
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("warning: 1 of the 2 fixtures have no position", r.stdout)


if __name__ == "__main__":
    unittest.main()
