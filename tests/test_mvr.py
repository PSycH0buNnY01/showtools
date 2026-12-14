"""Tests voor de MVR-import: een MVR-scène wordt een showtools-patchplan.

Regels uit MVR 1.6 (DIN SPEC 15801) en de referentie-libs:
  - <Address break="n">waarde</Address>: waarde is een absoluut 1-based adres
    ((universe − 1) · 512 + adres) of de string "universe.adres"; break is standaard 0;
  - adres 0 = niet gepatcht (Vectorworks-export);
  - fixtures kunnen genest staan (GroupObject/ChildList); GDTFSpec mag zonder .gdtf;
  - MVR-breaks (vanaf 0) horen op volgorde bij de GDTF-breaks (vanaf 1);
  - zonder GDTF in het archief geen footprint, dus niet patchen maar melden.

Draaien:  python3 -m unittest discover -s tests
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gdtf_maker import gdtf_bytes, gdtf_xml, kanaal, mode, mvr_bytes, mvr_fixture, scene_xml  # noqa: E402
from lib import mvr  # noqa: E402

GEO = '<Geometry Name="Body"><Axis Name="Yoke"><Beam Name="Beam"/></Axis></Geometry>'
SPOT = gdtf_bytes(gdtf_xml(name="Test Spot", geometries=GEO, modes=mode(
    "Standard", "Body", kanaal("Body", "Dimmer", "1") + kanaal("Yoke", "Pan", "2,3"))))
SCROLLER = gdtf_bytes(gdtf_xml(name="Scroller", geometries=GEO, modes=mode(
    "Dubbel", "Body", kanaal("Body", "Dimmer", "1,2", dmx_break="1") + kanaal("Body", "Color1", "1", dmx_break="2"))))


def _uuid(n: int) -> str:
    return f"00000000-0000-0000-0000-{n:012d}"


def _scene(extra: str = "") -> bytes:
    kinderen = (
        mvr_fixture("Spot links", "101", "Acme@Test Spot.gdtf", "Standard", [(0, "515")], _uuid(1))
        + mvr_fixture("Spot rechts", "102", "Acme@Test Spot", "Standard", [(0, "1.10")], _uuid(2))
        + f'<GroupObject uuid="{_uuid(3)}" name="Truss 1"><ChildList>'
        + mvr_fixture("Spot midden", "103", "Acme@Test Spot.gdtf", "Standard", [(0, "1")], _uuid(4))
        + "</ChildList></GroupObject>"
        + mvr_fixture("Reserve", "104", "Acme@Test Spot.gdtf", "Standard", [(0, "0")], _uuid(5))
        + mvr_fixture("Onbekend", "105", "Acme@Bestaat Niet.gdtf", "Standard", [(0, "200")], _uuid(6))
        + mvr_fixture("Scroller", "106", "Acme@Scroller.gdtf", "Dubbel", [(0, "20"), (1, "600")], _uuid(7))
        + extra
    )
    return mvr_bytes(scene_xml(kinderen), {"Acme@Test Spot.gdtf": SPOT, "Acme@Scroller.gdtf": SCROLLER})


class TestMvrNaarPlan(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pad = self.tmp / "rig.mvr"
        self.pad.write_bytes(_scene())
        self.uit = mvr.mvr_naar_plan(self.pad, "Rig")

    def _rijen(self, uni):
        return [(e["label"], e["address"], e["footprint"], e["mode"])
                for e in sorted(self.uit.plan["universes"].get(uni, []), key=lambda e: e["address"])]

    def test_adressen_absoluut_en_als_universe_punt_adres(self):
        self.assertEqual(self._rijen("2"), [("101", 3, 3, "Standard"), ("106 · break 2", 88, 1, "Dubbel (break 2)")])
        self.assertEqual(self._rijen("1"), [("103", 1, 3, "Standard"), ("102", 10, 3, "Standard"),
                                            ("106 · break 1", 20, 2, "Dubbel (break 1)")])

    def test_fixture_keys_uit_de_ingebedde_gdtf(self):
        keys = {e["fixture"] for entries in self.uit.plan["universes"].values() for e in entries}
        self.assertEqual(keys, {"acme/test-spot.gdtf", "acme/scroller.gdtf"})
        self.assertEqual(sorted(self.uit.gdtf), ["Acme@Scroller.gdtf", "Acme@Test Spot.gdtf"])

    def test_niet_gepatcht_en_ontbrekende_gdtf_worden_gemeld_niet_gegokt(self):
        meldingen = " | ".join(self.uit.meldingen)
        self.assertIn("104", meldingen)
        self.assertIn("not patched", meldingen)
        self.assertIn("Acme@Bestaat Niet.gdtf", meldingen)
        alle = [e["label"] for entries in self.uit.plan["universes"].values() for e in entries]
        self.assertNotIn("104", alle)
        self.assertNotIn("105", alle)

    def test_overlap_in_de_bron_wordt_gemeld(self):
        pad = self.tmp / "botsing.mvr"
        pad.write_bytes(_scene(mvr_fixture("Te dicht", "107", "Acme@Test Spot.gdtf", "Standard", [(0, "1.2")], _uuid(8))))
        uit = mvr.mvr_naar_plan(pad, "Botsing")
        self.assertTrue(any("overlap" in m for m in uit.meldingen), uit.meldingen)


class TestMvrVeiligheid(unittest.TestCase):
    def test_doctype_wordt_geweigerd(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        xml = scene_xml("").replace("<GeneralSceneDescription ", '<!DOCTYPE x [<!ENTITY a "b">]>\n<GeneralSceneDescription ', 1)
        pad = tmp / "kwaad.mvr"
        pad.write_bytes(mvr_bytes(xml, {}))
        with self.assertRaises(ValueError):
            mvr.mvr_naar_plan(pad, "x")

    def test_geen_scene(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("AnderBestand.xml", "<x/>")
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        pad = tmp / "leeg.mvr"
        pad.write_bytes(buf.getvalue())
        with self.assertRaises(ValueError) as ctx:
            mvr.mvr_naar_plan(pad, "x")
        self.assertIn("GeneralSceneDescription.xml", str(ctx.exception))


class TestImportCli(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), "import", *args],
                              capture_output=True, encoding="utf-8")

    def test_import_gdtf_kopieert_en_toont_de_modes(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bron = tmp / "Acme@Test_Spot@v1.gdtf"
        bron.write_bytes(SPOT)
        r = self._run("gdtf", str(bron), "--to", str(tmp / "gdtf"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("acme/test-spot.gdtf", r.stdout)
        self.assertIn("Standard", r.stdout)
        self.assertEqual([p.name for p in (tmp / "gdtf").iterdir()], ["acme@test-spot.gdtf"])

    def test_import_mvr_schrijft_een_plan(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bron = tmp / "rig.mvr"
        bron.write_bytes(_scene())
        plan = tmp / "rig.json"
        r = self._run("mvr", str(bron), "-o", str(plan), "--gdtf-to", str(tmp / "gdtf"))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(plan.read_text(encoding="utf-8"))
        # 101, 102, 103 en de scroller 106 met twee breaks; 104 (adres 0) en 105 (geen GDTF) niet.
        self.assertEqual(sum(len(v) for v in data["universes"].values()), 5)
        self.assertIn("not patched", r.stdout + r.stderr)
        self.assertEqual(sorted(p.name for p in (tmp / "gdtf").iterdir()), ["acme@scroller.gdtf", "acme@test-spot.gdtf"])

    def test_import_kapot_bestand_exit_1(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        bron = tmp / "kapot.gdtf"
        bron.write_text("geen zip", encoding="utf-8")
        r = self._run("gdtf", str(bron), "--to", str(tmp / "gdtf"))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)


# Een andere revisie van "Test Spot": zelfde fabrikant en naam, dus dezelfde bestandsnaam en key,
# maar een kanaal meer.
SPOT_B = gdtf_bytes(gdtf_xml(name="Test Spot", geometries=GEO, modes=mode(
    "Standard", "Body", kanaal("Body", "Dimmer", "1") + kanaal("Yoke", "Pan", "2,3") + kanaal("Yoke", "Tilt", "4"))))


class TestImportOverschrijftGeenAnderGdtf(unittest.TestCase):
    """Een tweede GDTF met dezelfde fabrikant en naam verving het eerste stil.

    Plannen die met het eerste gemaakt waren, hadden daarna een verouderde footprint. Nu weigert
    de import, en blijft het bestaande bestand staan; hetzelfde bestand opnieuw importeren mag.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.map = self.tmp / "gdtf"
        self.bestaand = self.map / "acme@test-spot.gdtf"

    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), "import", *args],
                              capture_output=True, encoding="utf-8")

    def _bron(self, naam: str, data: bytes) -> str:
        (self.tmp / naam).write_bytes(data)
        return str(self.tmp / naam)

    def test_import_gdtf(self):
        self.assertEqual(self._run("gdtf", self._bron("a.gdtf", SPOT), "--to", str(self.map)).returncode, 0)
        r = self._run("gdtf", self._bron("b.gdtf", SPOT_B), "--to", str(self.map))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertTrue(r.stderr.startswith("error: "), r.stderr)
        self.assertIn("a different GDTF", r.stderr)
        self.assertEqual(self.bestaand.read_bytes(), SPOT)
        # Hetzelfde bestand nog een keer: geen fout.
        self.assertEqual(self._run("gdtf", self._bron("a2.gdtf", SPOT), "--to", str(self.map)).returncode, 0)

    def test_import_mvr_installeert_niets_en_schrijft_geen_plan(self):
        self.map.mkdir()
        self.bestaand.write_bytes(SPOT_B)
        plan = self.tmp / "rig.json"
        r = self._run("mvr", self._bron("rig.mvr", _scene()), "-o", str(plan), "--gdtf-to", str(self.map))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("a different GDTF", r.stderr)
        self.assertEqual(self.bestaand.read_bytes(), SPOT_B)
        self.assertFalse(plan.exists())
        self.assertEqual(sorted(p.name for p in self.map.iterdir()), ["acme@test-spot.gdtf"])

    def test_twee_revisies_in_een_mvr(self):
        kinderen = (mvr_fixture("Spot A", "101", "Acme@Test Spot.gdtf", "Standard", [(0, "1")], _uuid(1))
                    + mvr_fixture("Spot B", "102", "Acme@Test Spot v2.gdtf", "Standard", [(0, "10")], _uuid(2)))
        bron = self._bron("twee.mvr", mvr_bytes(scene_xml(kinderen),
                                                {"Acme@Test Spot.gdtf": SPOT, "Acme@Test Spot v2.gdtf": SPOT_B}))
        plan = self.tmp / "twee.json"
        r = self._run("mvr", bron, "-o", str(plan), "--gdtf-to", str(self.map))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("two different GDTF files", r.stderr)
        self.assertFalse(plan.exists())
        self.assertFalse(self.map.exists())


class TestImportMvrOverschrijftGeenPlan(unittest.TestCase):
    """`import mvr -o <bestaand plan>` verving het plan, met exit 0.

    Hetzelfde als bij `patch new`, op een tweede plek. Nu weigert de import vóór hij iets doet.
    """

    def test_bestaand_plan_blijft_heel_en_er_wordt_niets_geinstalleerd(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            plan = tmp / "zaal-a.json"
            st = [sys.executable, str(ROOT / "showtools.py")]
            subprocess.run([*st, "patch", "new", str(plan)], capture_output=True, check=True)
            subprocess.run([*st, "patch", "add", str(plan), "samples/generic-spot", "16ch", "--count", "4"],
                           capture_output=True, check=True)
            voor = plan.read_bytes()
            (tmp / "rig.mvr").write_bytes(_scene())
            r = subprocess.run([*st, "import", "mvr", str(tmp / "rig.mvr"), "-o", str(plan),
                                "--gdtf-to", str(tmp / "gdtf")], capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertTrue(r.stderr.startswith("error: "), r.stderr)
            self.assertIn("already exists", r.stderr)
            self.assertEqual(plan.read_bytes(), voor)
            self.assertFalse((tmp / "gdtf").exists())


class TestEenOngeldigAdresBreektDeImportNietAf(unittest.TestCase):
    """Eén ongeldig adres ('1.600') brak de hele import af, zonder plan.

    De README belooft dat wat niet zeker kan, gemeld en niet gepatcht wordt. Zo gaat het nu ook met
    een ongeldig adres en een break die geen getal is.
    """

    def test_de_rest_wordt_gepatcht_en_de_fout_gemeld(self):
        kinderen = (mvr_fixture("Goed", "1", "Acme@Test Spot.gdtf", "Standard", [(0, "1")], _uuid(1))
                    + mvr_fixture("Fout", "2", "Acme@Test Spot.gdtf", "Standard", [(0, "1.600")], _uuid(2))
                    + mvr_fixture("Break", "3", "Acme@Test Spot.gdtf", "Standard", [("x", "1.100")], _uuid(3)))
        with tempfile.TemporaryDirectory() as td:
            pad = Path(td) / "rig.mvr"
            pad.write_bytes(mvr_bytes(scene_xml(kinderen), {"Acme@Test Spot.gdtf": SPOT}))
            uit = mvr.mvr_naar_plan(pad, "rig")
        self.assertEqual([e["label"] for e in uit.plan["universes"]["1"]], ["1"])
        tekst = "\n".join(uit.meldingen)
        self.assertIn("2 (Fout): invalid MVR address '1.600'; not patched", tekst)
        self.assertIn("3 (Break): invalid break 'x'; not patched", tekst)


if __name__ == "__main__":
    unittest.main()
