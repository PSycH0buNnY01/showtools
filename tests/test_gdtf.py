"""Tests voor de GDTF-importer.

Synthetische bestanden naar de spec-voorbeelden (tests/gdtf_maker.py). De verwachte
indelingen zijn met de hand uitgeschreven uit de rekenregel in DIN SPEC 15800 (zoals de
referentie-library libMVRgdtf hem toepast):
  - een DMXChannel bezet de slots uit Offset ("1,2" = 16-bit coarse/fine); zonder Offset is
    hij virtueel en bezet hij niets;
  - een GeometryReference telt de kanalen van de hele gerefereerde boom opnieuw, op
    Offset + Break@DMXOffset − 1; DMXBreak="Overwrite" neemt de laatste Break;
  - footprint = hoogste bezette slot; gaten tellen mee (None).

Draaien:  python3 -m unittest discover -s tests
"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gdtf_maker import gdtf_bytes, gdtf_xml, kanaal, mode  # noqa: E402
from lib import gdtf, library  # noqa: E402

GEO_KOP = '<Geometry Name="Body"><Axis Name="Yoke"><Axis Name="Head"><Beam Name="Beam"{beam}/></Axis></Axis></Geometry>'


def _schrijf(tmp: Path, naam: str, xml: str) -> Path:
    pad = tmp / naam
    pad.write_bytes(gdtf_bytes(xml))
    return pad


class TestGdtfModes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _lees(self, geometries, modes, physical=""):
        return gdtf.lees_gdtf(_schrijf(self.tmp, "Acme@Test_Spot@v1.gdtf",
                                       gdtf_xml(geometries=geometries, modes=modes, physical=physical)))

    def test_8_en_16_bit_en_een_virtueel_kanaal(self):
        fx = self._lees(GEO_KOP.format(beam=""), mode("Standard", "Body",
                        kanaal("Body", "Dimmer", "1") + kanaal("Yoke", "Pan", "2,3")
                        + kanaal("Body", "Virtueel", None)))
        m = fx.mode("Standard")
        # In de hoofdboom alleen het attribuut (zoals OFL); via een reference de instantie ervoor.
        self.assertEqual(m.channels, ["Dimmer", "Pan", "Pan fine"])
        self.assertEqual(m.footprint, 3)

    def test_gaten_tellen_mee(self):
        fx = self._lees(GEO_KOP.format(beam=""), mode("Gaten", "Body",
                        kanaal("Body", "Dimmer", "1") + kanaal("Body", "Shutter1", "3")))
        self.assertEqual(fx.mode("Gaten").channels, ["Dimmer", None, "Shutter1"])

    def test_geometry_references_op_dmxoffset(self):
        # Spec-voorbeeld LED-paneel: Pixel wordt per instantie herhaald op DMXOffset 1, 4, 7.
        geos = ('<Geometry Name="Body">'
                + "".join(f'<GeometryReference Name="Pixel {i}" Geometry="Pixel"><Break DMXOffset="{o}" DMXBreak="1"/></GeometryReference>'
                          for i, o in ((1, 1), (2, 4), (3, 7)))
                + '</Geometry><Beam Name="Pixel"/>')
        kanalen = kanaal("Pixel", "ColorAdd_R", "1") + kanaal("Pixel", "ColorAdd_G", "2") + kanaal("Pixel", "ColorAdd_B", "3")
        fx = self._lees(geos, mode("9ch", "Body", kanalen))
        self.assertEqual(fx.mode("9ch").channels, [
            "Pixel 1 ColorAdd_R", "Pixel 1 ColorAdd_G", "Pixel 1 ColorAdd_B",
            "Pixel 2 ColorAdd_R", "Pixel 2 ColorAdd_G", "Pixel 2 ColorAdd_B",
            "Pixel 3 ColorAdd_R", "Pixel 3 ColorAdd_G", "Pixel 3 ColorAdd_B"])

    def test_reference_neemt_ook_kanalen_op_kinderen_van_de_gerefereerde_boom(self):
        # libMVRgdtf telt de hele subboom; pygdtf slaat de kinderen over. Wij volgen libMVRgdtf.
        geos = ('<Geometry Name="Bar"><GeometryReference Name="Kop 1" Geometry="Kop"><Break DMXOffset="1"/></GeometryReference>'
                '<GeometryReference Name="Kop 2" Geometry="Kop"><Break DMXOffset="3"/></GeometryReference></Geometry>'
                '<Geometry Name="Kop"><Axis Name="Tilt"/></Geometry>')
        kanalen = kanaal("Kop", "Dimmer", "1") + kanaal("Tilt", "Tilt", "2")
        fx = self._lees(geos, mode("4ch", "Bar", kanalen))
        self.assertEqual(fx.mode("4ch").channels, ["Kop 1 Dimmer", "Kop 1 Tilt", "Kop 2 Dimmer", "Kop 2 Tilt"])

    def test_overwrite_break_neemt_de_laatste_break(self):
        geos = ('<Geometry Name="Body"><GeometryReference Name="Element 1" Geometry="Element">'
                '<Break DMXOffset="1" DMXBreak="1"/><Break DMXOffset="5" DMXBreak="1"/></GeometryReference></Geometry>'
                '<Geometry Name="Element"/>')
        kanalen = kanaal("Element", "Dimmer", "1", dmx_break="Overwrite")
        fx = self._lees(geos, mode("Overwrite", "Body", kanalen))
        self.assertEqual(fx.mode("Overwrite").channels, [None, None, None, None, "Element 1 Dimmer"])

    def test_meerdere_breaks_worden_aparte_modes(self):
        kanalen = (kanaal("Body", "Dimmer", "1,2", dmx_break="1") + kanaal("Body", "Color1", "1", dmx_break="2"))
        fx = self._lees(GEO_KOP.format(beam=""), mode("Scroller", "Body", kanalen))
        self.assertEqual([(m.name, m.footprint) for m in fx.modes],
                         [("Scroller (break 1)", 2), ("Scroller (break 2)", 1)])


class TestGdtfFysiek(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _lees(self, beam_attr="", physical="", extra_kanalen=""):
        kanalen = kanaal("Body", "Dimmer", "1") + extra_kanalen
        return gdtf.lees_gdtf(_schrijf(self.tmp, "Acme@Test_Spot@v1.gdtf", gdtf_xml(
            geometries=GEO_KOP.format(beam=beam_attr), modes=mode("Standard", "Body", kanalen), physical=physical)))

    def test_naam_fabrikant_key_en_categorie(self):
        fx = self._lees()
        self.assertEqual((fx.name, fx.manufacturer, fx.key), ("Test Spot", "Acme", "acme/test-spot.gdtf"))
        self.assertIn("Moving Head", fx.categories)  # Axis-geometrie = beweegt

    def test_spec_defaults_zijn_geen_meetwaarden(self):
        fx = self._lees()
        self.assertIsNone(fx.beam_degrees)
        self.assertIsNone(fx.power_w)
        self.assertIsNone(fx.weight_kg)
        self.assertNotIn("lumens", fx.physical.get("bulb") or {})

    def test_expliciete_waarden(self):
        fx = self._lees(
            beam_attr=' BeamAngle="19" LuminousFlux="12000"',
            physical='<Properties><Weight Value="12.5"/></Properties>',
        )
        self.assertEqual(fx.weight_kg, 12.5)
        self.assertEqual(fx.beam_degrees, (19.0, 19.0))
        self.assertEqual(fx.physical["bulb"]["lumens"], 12000.0)

    def test_een_zoom_met_de_standaardwaarden_is_geen_bundelhoek(self):
        # PhysicalFrom 0 en PhysicalTo 1 zijn de standaardwaarden van GDTF. Zo'n zoom gaf "beam 0–1°".
        fx = self._lees(extra_kanalen=kanaal("Head", "Zoom", "2", zoom=(0, 1)))
        self.assertIsNone(fx.beam_degrees)
        fx = self._lees(beam_attr=' BeamAngle="19"', extra_kanalen=kanaal("Head", "Zoom", "2", zoom=(0, 1)))
        self.assertEqual(fx.beam_degrees, (19.0, 19.0))   # dan telt de vaste hoek van de Beam

    def test_zoombereik_uit_de_zoom_functie(self):
        fx = self._lees(beam_attr=' BeamAngle="19"',
                        extra_kanalen=kanaal("Head", "Zoom", "2", zoom=(5, 50)))
        self.assertEqual(fx.beam_degrees, (5.0, 50.0))

    def test_vermogen_uit_wiringobject_consumers(self):
        geos = (GEO_KOP.format(beam="")
                + '<WiringObject Name="PSU" ConnectorType="powerCON" ComponentType="Consumer" ElectricalPayLoad="350"/>')
        fx = gdtf.lees_gdtf(_schrijf(self.tmp, "Acme@Watt@v1.gdtf", gdtf_xml(
            geometries=geos, modes=mode("Standard", "Body", kanaal("Body", "Dimmer", "1")))))
        self.assertEqual(fx.power_w, 350.0)


class TestGdtfVeiligheid(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_doctype_en_entities_worden_geweigerd(self):
        xml = gdtf_xml(geometries=GEO_KOP.format(beam=""), modes=mode("S", "Body", kanaal("Body", "Dimmer")))
        xml = xml.replace('<GDTF ', '<!DOCTYPE GDTF [<!ENTITY a "aaaa">]>\n<GDTF ', 1)
        with self.assertRaises(ValueError):
            gdtf.lees_gdtf(_schrijf(self.tmp, "Acme@Doctype@v1.gdtf", xml))

    def test_geen_description_xml(self):
        import zipfile
        pad = self.tmp / "leeg.gdtf"
        with zipfile.ZipFile(pad, "w") as z:
            z.writestr("iets.txt", "x")
        with self.assertRaises(ValueError):
            gdtf.lees_gdtf(pad)

    def test_te_groot_uitgepakt(self):
        xml = gdtf_xml(geometries=GEO_KOP.format(beam=""), modes=mode("S", "Body", kanaal("Body", "Dimmer")))
        pad = _schrijf(self.tmp, "Acme@Groot@v1.gdtf", xml + "<!--" + "x" * 2_000_000 + "-->")
        with self.assertRaises(ValueError):
            gdtf.lees_gdtf(pad, max_bytes=1_000_000)

    def test_geen_zip(self):
        pad = self.tmp / "nep.gdtf"
        pad.write_text("geen zip", encoding="utf-8")
        with self.assertRaises(ValueError):
            gdtf.lees_gdtf(pad)


class TestGdtfInDeBibliotheek(unittest.TestCase):
    def setUp(self):
        self._oud = library.DATA_DIRS
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        _schrijf(self.tmp, "Acme@Test_Spot@v1.gdtf", gdtf_xml(
            geometries=GEO_KOP.format(beam=""), modes=mode("Standard", "Body", kanaal("Body", "Dimmer"))))
        library.DATA_DIRS = [self.tmp]

    def tearDown(self):
        library.DATA_DIRS = self._oud

    def test_load_library_leest_gdtf_en_ziet_een_nieuw_bestand(self):
        self.assertEqual([f.key for f in library.load_library()], ["acme/test-spot.gdtf"])
        _schrijf(self.tmp, "Acme@Wash@v1.gdtf", gdtf_xml(
            name="Wash", geometries=GEO_KOP.format(beam=""), modes=mode("S", "Body", kanaal("Body", "Dimmer"))))
        self.assertEqual(sorted(f.key for f in library.load_library()), ["acme/test-spot.gdtf", "acme/wash.gdtf"])


class TestGdtfZonderFabrikant(unittest.TestCase):
    """Zonder fabrikant heet een GDTF-fixture 'Unknown' (key unknown/…); vóór 0.4.0 was dat 'Onbekend'
    (key onbekend/…). Een plan met de oude key en een bestand dat onder de oude naam is geïnstalleerd,
    vinden de fixture nog (Fixture.oude_keys)."""

    def setUp(self):
        self._oud = library.DATA_DIRS
        self.addCleanup(setattr, library, "DATA_DIRS", self._oud)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.xml = gdtf_xml(manufacturer="", geometries=GEO_KOP.format(beam=""),
                            modes=mode("Standard", "Body", kanaal("Body", "Dimmer")))
        # Zo installeerde `import gdtf` hem vóór 0.4.0: slug(fabrikant)@slug(naam).gdtf.
        self.oud_bestand = _schrijf(self.tmp, "onbekend@test-spot.gdtf", self.xml)
        library.DATA_DIRS = [self.tmp]

    def test_unknown_en_de_oude_key(self):
        fx = gdtf.lees_gdtf(self.oud_bestand)
        self.assertEqual((fx.manufacturer, fx.key, fx.oude_keys),
                         ("Unknown", "unknown/test-spot.gdtf", ["onbekend/test-spot.gdtf"]))
        self.assertEqual((gdtf.slug(""), gdtf.slug("€ ?")), ("unknown", "unknown"))
        zonder_naam = gdtf.lees_gdtf(_schrijf(self.tmp, "x.gdtf", gdtf_xml(
            name="€", geometries=GEO_KOP.format(beam=""), modes=mode("S", "Body", kanaal("Body", "Dimmer")))))
        self.assertEqual((zonder_naam.key, zonder_naam.oude_keys), ("acme/unknown.gdtf", ["acme/onbekend.gdtf"]))
        gewoon = gdtf.lees_gdtf(_schrijf(self.tmp, "y.gdtf", gdtf_xml(
            geometries=GEO_KOP.format(beam=""), modes=mode("S", "Body", kanaal("Body", "Dimmer")))))
        self.assertEqual((gewoon.key, gewoon.oude_keys), ("acme/test-spot.gdtf", []))

    def test_een_bestand_onder_de_oude_naam_laadt_en_de_oude_key_vindt_het(self):
        lib = library.load_library()
        self.assertEqual([f.key for f in lib], ["unknown/test-spot.gdtf"])
        for key in ("onbekend/test-spot.gdtf", "unknown/test-spot.gdtf", "ONBEKEND/Test-Spot.gdtf"):
            with self.subTest(key):
                self.assertEqual(getattr(library.op_key(lib, key), "key", None), "unknown/test-spot.gdtf")
                self.assertEqual(getattr(library.find(lib, key), "key", None), "unknown/test-spot.gdtf")
                self.assertEqual([f.key for f in library.matches(lib, key)], ["unknown/test-spot.gdtf"])

    def test_een_plan_met_de_oude_key_vindt_de_fixture(self):
        import io
        from lib import export, patch as patchlib
        plan_pad = self.tmp / "plan.json"
        plan_pad.write_text('{"name": "Hall A", "universes": {"1": [{"label": "Spot", "fixture":'
                            ' "onbekend/test-spot.gdtf", "mode": "Standard", "address": 1, "footprint": 1}]}}',
                            encoding="utf-8")
        plan = patchlib.load_plan(plan_pad)
        lib = library.load_library()
        self.assertEqual(patchlib.verouderde_footprints(plan, lib), [])
        uit = export.plan_naar_mvr(plan, io.BytesIO(), library=lib)
        self.assertEqual((uit.fixtures, uit.zonder_gdtf, list(uit.gdtf)), (1, [], ["onbekend@test-spot.gdtf"]))

    def test_een_echte_fixture_met_de_oude_key_gaat_voor(self):
        _schrijf(self.tmp, "echt.gdtf", gdtf_xml(manufacturer="Onbekend", geometries=GEO_KOP.format(beam=""),
                                                 modes=mode("S", "Body", kanaal("Body", "Dimmer"))))
        lib = library.load_library()
        self.assertEqual(sorted(f.key for f in lib), ["onbekend/test-spot.gdtf", "unknown/test-spot.gdtf"])
        self.assertEqual(library.op_key(lib, "onbekend/test-spot.gdtf").manufacturer, "Onbekend")
        self.assertEqual([f.manufacturer for f in library.matches(lib, "onbekend/test-spot.gdtf")], ["Onbekend"])

    def _importeer(self, bron: Path):
        import subprocess
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), "import", "gdtf", str(bron),
                               "--to", str(self.tmp)], capture_output=True, encoding="utf-8")

    def test_import_kijkt_ook_naar_het_bestand_onder_de_oude_naam(self):
        oud_data = self.oud_bestand.read_bytes()   # een zip draagt zijn tijd: altijd deze bytes, nooit opnieuw maken
        with tempfile.TemporaryDirectory() as td:
            # Hetzelfde bestand nog een keer: geen tweede kopie onder de nieuwe naam.
            zelfde = Path(td) / "zelfde.gdtf"
            zelfde.write_bytes(oud_data)
            r = self._importeer(zelfde)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn(f"saved: {self.oud_bestand}", r.stdout)
            self.assertFalse((self.tmp / "unknown@test-spot.gdtf").exists())
            # Een andere revisie van hetzelfde type: geweigerd, zoals onder de nieuwe naam.
            anders = _schrijf(Path(td), "anders.gdtf", gdtf_xml(
                manufacturer="", geometries=GEO_KOP.format(beam=""),
                modes=mode("Standard", "Body", kanaal("Body", "Dimmer", "1") + kanaal("Body", "Shutter1", "2"))))
            r = self._importeer(anders)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stderr, f"error: a different GDTF for 'Unknown Test Spot' already exists:"
                                       f" {self.oud_bestand}. Remove or rename it first, or choose another directory\n")
            self.assertFalse((self.tmp / "unknown@test-spot.gdtf").exists())
            self.assertEqual(self.oud_bestand.read_bytes(), oud_data)


if __name__ == "__main__":
    unittest.main()
