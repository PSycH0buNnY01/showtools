"""Tests voor de throw/lux-calculator.

Verwachte waarden zijn met de hand uitgerekend, niet met dezelfde formule als de code:
  diameter op 10 m bij 20°  = 2 × 10 × tan 10° = 3,5265 m
  Ω bij 20°                 = 2π(1 − cos 10°)  = 0,0954557 sr
  10 000 lm in die bundel   → 104 761 cd → op 10 m: 1047,6 lux
  4 m breed op 12 m         = 2 × atan(2/12)    = 18,925°

Draaien:  python3 -m unittest discover -s tests
"""
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.library import Fixture, Mode  # noqa: E402
from lib import photometry as ph  # noqa: E402


def _fx(beam, lumen=None):
    physical = {"lens": {"degreesMinMax": list(beam)}}
    if lumen is not None:
        physical["bulb"] = {"type": "LED", "lumens": lumen}
    return Fixture(key="acme/spot", manufacturer="acme", name="Spot", categories=["Moving Head"],
                   modes=[Mode(name="1ch", short_name="1ch", channels=["Dimmer"])],
                   physical=physical, source_file=Path("/nergens/acme/spot.json"))


class TestFormules(unittest.TestCase):
    def test_diameter(self):
        self.assertAlmostEqual(ph.diameter(10, 20), 3.5265, places=3)

    def test_hoek_voor_diameter(self):
        self.assertAlmostEqual(ph.hoek_voor_diameter(12, 4), 18.925, places=2)

    def test_afstand_voor_diameter(self):
        self.assertAlmostEqual(ph.afstand_voor_diameter(3.5265, 20), 10.0, places=2)

    def test_lux_in_het_midden(self):
        self.assertAlmostEqual(ph.lux(10_000, 20, 10), 1047.6, delta=0.5)

    def test_kwadratenwet(self):
        self.assertAlmostEqual(ph.lux(10_000, 20, 20), 1047.6 / 4, delta=0.2)

    def test_onzin_wordt_geweigerd(self):
        for args in ((0, 20), (-3, 20), (10, 0), (10, 180)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                ph.diameter(*args)

    def test_een_uitkomst_is_eindig_of_een_valueerror(self):
        # 1e308 m gaf inf in de CLI, Infinity (geen geldige JSON) in de web-API en een interne fout
        # in de MCP-server.
        gevallen = (
            (ph.diameter, (math.inf, 20)),
            (ph.diameter, (1e308, 20)),                   # 2·d loopt over
            (ph.hoek_voor_diameter, (math.inf, 4)),
            (ph.hoek_voor_diameter, (12, math.nan)),
            (ph.afstand_voor_diameter, (1e300, 1e-300)),  # tan(hoek/2) is bijna 0
            (ph.lux, (1000, 20, 1e200)),                  # d² loopt over
            (ph.lux, (1000, 20, 1e-200)),                 # d² wordt 0
            (ph.lux, (-5, 20, 10)),                       # negatieve lichtstroom
            (ph.lux, (math.nan, 20, 10)),
        )
        for f, args in gevallen:
            with self.subTest(f=f.__name__, args=args), self.assertRaises(ValueError):
                f(*args)


class TestThrowTabel(unittest.TestCase):
    def test_zoom_geeft_smal_en_breed(self):
        t = ph.throw_tabel(_fx((2, 44), lumen=10_000), afstand=10)
        self.assertEqual([r["angle"] for r in t["rows"]], [2.0, 44.0])
        self.assertAlmostEqual(t["rows"][1]["diameter_m"], 8.0805, places=3)  # 2 × 10 × tan 22°
        self.assertIsNotNone(t["rows"][0]["lux"])

    def test_vaste_bundel_is_een_rij(self):
        t = ph.throw_tabel(_fx((25, 25)), afstand=8)
        self.assertEqual([r["angle"] for r in t["rows"]], [25.0])

    def test_zonder_lumen_geen_lux_maar_wel_een_reden(self):
        t = ph.throw_tabel(_fx((25, 25)), afstand=8)
        self.assertIsNone(t["rows"][0]["lux"])
        self.assertIn("lumen", t["lux_reason"])

    def test_lumen_meegeven_vult_het_gat(self):
        t = ph.throw_tabel(_fx((20, 20)), afstand=10, lumen=10_000)
        self.assertAlmostEqual(t["rows"][0]["lux"], 1047.6, delta=0.5)

    def test_gewenste_diameter_binnen_en_buiten_het_zoombereik(self):
        binnen = ph.throw_tabel(_fx((2, 44)), afstand=12, gewenste_diameter=4)
        self.assertAlmostEqual(binnen["for_diameter"]["angle"], 18.925, places=2)
        self.assertTrue(binnen["for_diameter"]["fits"])
        buiten = ph.throw_tabel(_fx((25, 25)), afstand=12, gewenste_diameter=4)
        self.assertFalse(buiten["for_diameter"]["fits"])

    def test_de_sleutels_van_de_tabel(self):
        # Wat --json, de web-API en de MCP-server teruggeven: Engelse sleutels, en de bron van het
        # lumengetal als 'given' (met --lumen) of 'OFL'.
        t = ph.throw_tabel(_fx((2, 44), lumen=10_000), afstand=12, lumen=5000, gewenste_diameter=4)
        self.assertEqual(set(t), {"fixture", "name", "distance_m", "zoom", "lumen", "lumen_source", "lux_reason",
                                  "rows", "skipped", "for_diameter"})
        self.assertEqual(set(t["rows"][0]), {"angle", "diameter_m", "area_m2", "lux"})
        self.assertEqual(set(t["for_diameter"]), {"diameter_m", "angle", "fits"})
        self.assertEqual((t["name"], t["distance_m"], t["lumen_source"]), ("Spot", 12.0, "given"))
        self.assertEqual(ph.throw_tabel(_fx((2, 44), lumen=10_000), afstand=12)["lumen_source"], "OFL")

    def test_zonder_lensdata_een_nette_fout(self):
        fx = _fx((10, 10))
        fx.physical.pop("lens")
        with self.assertRaises(ValueError):
            ph.throw_tabel(fx, afstand=10)

    def test_oppervlak_dat_overloopt_is_een_valueerror(self):
        # Bij 1e200 m is de diameter nog eindig, maar zijn kwadraat (het oppervlak) niet meer.
        with self.assertRaises(ValueError):
            ph.throw_tabel(_fx((20, 20)), afstand=1e200)

    def test_negatieve_lumen_geweigerd(self):
        # Al vóór de rekensom, met de reden; ook als er geen rij met lux zou komen.
        with self.assertRaisesRegex(ValueError, "luminous flux"):
            ph.throw_tabel(_fx((20, 20)), afstand=10, lumen=-5)
        with self.assertRaisesRegex(ValueError, "luminous flux"):
            ph.throw_tabel(_fx((20, 20)), afstand=10, hoeken=[], lumen=-5)

    def test_oneindige_invoer_heet_ook_zo(self):
        # Een oneindige afstand is een invoerfout, geen rekenbereik dat overloopt.
        for f, args in ((ph.diameter, (math.inf, 20)), (ph.lux, (1000, 20, math.inf)),
                        (ph.lux, (1000, 20, math.nan))):
            with self.subTest(f=f.__name__, args=args):
                with self.assertRaisesRegex(ValueError, "distance must be a finite number"):
                    f(*args)


class TestOnbruikbareZoomgrens(unittest.TestCase):
    """10 van de 412 OFL-fixtures met een beamhoek noemen een grens van 0° of van
    180° en meer (clay-paky/sharpy 0–3,8°, hive/bee-50-c 13–180°, gruft/pixel-tube 270°). `throw`
    zonder --hoek gaf dan "beamhoek moet tussen 0 en 180 graden liggen, niet 0.0", een hoek die de
    gebruiker niet opgaf. Nu rekent hij met de bruikbare grens en zegt hij welke hij oversloeg.
    """

    def test_nul_graden_wordt_overgeslagen(self):
        t = ph.throw_tabel(_fx((0, 3.8), lumen=7950), afstand=10)
        self.assertEqual([r["angle"] for r in t["rows"]], [3.8])
        self.assertEqual(t["skipped"], [0.0])

    def test_180_graden_en_meer_wordt_overgeslagen(self):
        t = ph.throw_tabel(_fx((13, 180)), afstand=10)
        self.assertEqual([r["angle"] for r in t["rows"]], [13.0])
        self.assertEqual(t["skipped"], [180.0])

    def test_geen_bruikbare_grens_noemt_de_data_en_hoek(self):
        with self.assertRaises(ValueError) as fout:
            ph.throw_tabel(_fx((270, 270)), afstand=10)
        self.assertIn("270", str(fout.exception))
        self.assertIn("--angle", str(fout.exception))
        self.assertNotIn("not 270", str(fout.exception))

    def test_een_gewone_zoom_slaat_niets_over(self):
        self.assertEqual(ph.throw_tabel(_fx((2, 44)), afstand=10)["skipped"], [])

    def test_cli_toont_de_rij_en_de_reden(self):
        # In een eigen proces met een eigen datamap, zodat de test niet van de OFL-set afhangt.
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "acme").mkdir()
            (Path(td) / "acme" / "spot.json").write_text(json.dumps({
                "name": "Spot", "modes": [{"name": "1ch", "channels": ["Dimmer"]}],
                "physical": {"lens": {"degreesMinMax": [0, 3.8]}, "bulb": {"lumens": 7950}}}), encoding="utf-8")
            code = ("import sys; from pathlib import Path; import lib.library as L; "
                    f"L.DATA_DIRS = [Path({td!r})]; import showtools; "
                    "sys.argv = ['showtools.py', 'throw', 'acme/spot', '--distance', '10']; sys.exit(showtools.main())")
            r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("3.8°", r.stdout)
        self.assertIn("0° from the data skipped", r.stdout)


class TestThrowApi(unittest.TestCase):
    """/api/throw tegen een echte HTTPServer met één fixture met lens en lumen."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        import threading
        from http.server import HTTPServer
        from lib import library
        from web.server import Handler
        cls.library, cls._oud = library, library.DATA_DIRS
        wortel = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, wortel, ignore_errors=True)
        tmp = wortel / "acme"
        tmp.mkdir()
        (tmp / "spot.json").write_text(json.dumps({
            "name": "Spot", "categories": ["Moving Head"],
            "availableChannels": {"Dimmer": {}}, "modes": [{"name": "1ch", "channels": ["Dimmer"]}],
            "physical": {"lens": {"degreesMinMax": [20, 20]}, "bulb": {"lumens": 10000}},
        }), encoding="utf-8")
        library.DATA_DIRS = [tmp.parent]
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.basis = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.library.DATA_DIRS = cls._oud

    def _get(self, pad):
        import urllib.error
        import urllib.request

        def streng(tekst):
            # Een browser (JSON.parse) kent geen Infinity of NaN.
            return json.loads(tekst, parse_constant=lambda c: self.fail(f"geen geldige JSON: {c}"))
        try:
            with urllib.request.urlopen(self.basis + pad, timeout=10) as r:
                return r.status, streng(r.read())
        except urllib.error.HTTPError as e:
            return e.code, streng(e.read())

    def test_throw_geeft_de_tabel(self):
        code, t = self._get("/api/throw?key=acme/spot&distance=10")
        self.assertEqual(code, 200)
        self.assertAlmostEqual(t["rows"][0]["lux"], 1047.6, delta=0.5)
        self.assertAlmostEqual(t["rows"][0]["diameter_m"], 3.5265, places=3)

    def test_zonder_of_met_onzinnige_afstand_400(self):
        for pad in ("/api/throw?key=acme/spot", "/api/throw?key=acme/spot&distance=0",
                    "/api/throw?key=acme/spot&distance=ver", "/api/throw?key=acme/spot&distance=inf",
                    "/api/throw?key=acme/spot&distance=nan", "/api/throw?key=acme/spot&distance=1e308",
                    "/api/throw?key=acme/spot&distance=10&angle=inf"):
            with self.subTest(pad=pad):
                code, body = self._get(pad)
                self.assertEqual(code, 400)
                self.assertIn("error", body)


class TestThrowCli(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), "throw", *args],
                              capture_output=True, encoding="utf-8")

    def test_throw_op_een_voorbeeldfixture(self):
        r = self._run("samples/generic-wash-rgbw", "--distance", "10", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        t = json.loads(r.stdout)
        self.assertEqual([row["angle"] for row in t["rows"]], [7.0, 50.0])

    def test_throw_zonder_lensdata_exit_1(self):
        r = self._run("samples/generic-dimmer", "--distance", "10")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)

    def test_onzinnige_getallen_exit_1_zonder_traceback(self):
        for args in (("--distance", "1e308"), ("--distance", "inf"), ("--distance", "10", "--lumen", "-5"),
                     ("--distance", "10", "--angle", "nan")):
            with self.subTest(args=args):
                r = self._run("samples/generic-spot", *args)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertTrue(r.stderr.startswith("error: "), r.stderr)


if __name__ == "__main__":
    unittest.main()
