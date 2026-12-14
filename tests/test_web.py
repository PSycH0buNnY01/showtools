"""Tests voor de web-API: paginering, kandidaten en nette fouten.

/api/fixtures gaf alle treffers in één lijst (de OFL-set: 647 kaarten in één keer) en
een ongeldige filterwaarde liet de handler crashen. Een echte HTTPServer op een vrije
poort, met een kleine bibliotheek in een tijdelijke map.

Draaien:  python3 -m unittest discover -s tests
"""
from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import library  # noqa: E402
from web.server import Handler  # noqa: E402


def _fixture(naam: str, kanalen: int = 2, gewicht: float | None = None) -> str:
    chans = [f"K{i}" for i in range(kanalen)]
    raw = {"name": naam, "categories": ["Color Changer"],
           "availableChannels": {c: {} for c in chans},
           "modes": [{"name": f"{kanalen}ch", "channels": chans}]}
    if gewicht is not None:
        raw["physical"] = {"weight": gewicht}
    return json.dumps(raw)


class TestWebApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._oud = library.DATA_DIRS
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        acme = cls.tmp / "acme"
        bcme = cls.tmp / "bcme"
        acme.mkdir()
        bcme.mkdir()
        for i in range(1, 8):  # acme/par-1 … acme/par-7
            (acme / f"par-{i}.json").write_text(_fixture(f"Par {i}", gewicht=float(i)), encoding="utf-8")
        (bcme / "par-1.json").write_text(_fixture("Par 1"), encoding="utf-8")  # dubbele naam
        library.DATA_DIRS = [cls.tmp]
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.basis = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        library.DATA_DIRS = cls._oud

    def _get(self, pad):
        try:
            with urllib.request.urlopen(self.basis + pad, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_eerste_pagina_met_totaal(self):
        code, body = self._get("/api/fixtures?per_page=3")
        self.assertEqual(code, 200)
        self.assertEqual((body["total"], body["page"], body["per_page"], body["pages"]), (8, 1, 3, 3))
        self.assertEqual([f["key"] for f in body["items"]], ["acme/par-1", "acme/par-2", "acme/par-3"])

    def test_laatste_pagina_is_de_rest(self):
        code, body = self._get("/api/fixtures?per_page=3&page=3")
        self.assertEqual(code, 200)
        self.assertEqual([f["key"] for f in body["items"]], ["acme/par-7", "bcme/par-1"])

    def test_voorbij_het_einde_leeg_maar_met_totaal(self):
        code, body = self._get("/api/fixtures?per_page=3&page=9")
        self.assertEqual((code, body["total"], body["items"]), (200, 8, []))

    def test_filters_blijven_werken_met_paginering(self):
        code, body = self._get("/api/fixtures?max_weight=2&per_page=10")
        self.assertEqual((code, body["total"]), (200, 2))

    def test_beamfilter_zit_in_de_api(self):
        # Geen fixture in deze bibliotheek heeft lensdata: met een beamfilter valt alles af.
        code, body = self._get("/api/fixtures?max_beam=90")
        self.assertEqual((code, body["total"]), (200, 0))

    def test_ongeldige_waarden_geven_400_geen_crash(self):
        for pad in ("/api/fixtures?page=0", "/api/fixtures?per_page=abc",
                    "/api/fixtures?per_page=100000", "/api/fixtures?max_weight=zwaar",
                    "/api/fixtures?min_beam=breed"):
            with self.subTest(pad=pad):
                code, body = self._get(pad)
                self.assertEqual(code, 400)
                self.assertIn("error", body)

    def test_fixture_op_key(self):
        code, body = self._get("/api/fixture?key=bcme/par-1")
        self.assertEqual((code, body["key"]), (200, "bcme/par-1"))

    def test_dubbelzinnige_naam_geeft_409_met_kandidaten(self):
        code, body = self._get("/api/fixture?key=Par%201")
        self.assertEqual(code, 409)
        self.assertEqual(body["error"], "several fixtures match 'Par 1' (2); use the key")
        self.assertEqual([k["key"] for k in body["candidates"]], ["acme/par-1", "bcme/par-1"])

    def test_onbekend_is_404(self):
        code, body = self._get("/api/fixture?key=does-not-exist")
        self.assertEqual((code, body), (404, {"error": "not found: does-not-exist"}))


class TestUiAfwerking(unittest.TestCase):
    """Basiseisen voor een website, gemeten op de lokale web-UI in een echte browser (390 en
    1280 px). Wat ontbrak: een favicon (de browser vraagt dan /favicon.ico
    en krijgt een 404), een meta description, en een weg met het toetsenbord naar de details van
    een fixture (kanalen, throw): de kaart reageerde alleen op een muisklik.
    """

    HTML = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text(encoding="utf-8")

    def test_favicon_zonder_extra_verzoek(self):
        self.assertRegex(self.HTML, r'<link rel="icon" href="data:image/svg\+xml,')

    def test_meta_description(self):
        self.assertRegex(self.HTML, r'<meta name="description" content="[^"]{30,}">')

    def test_engels(self):
        self.assertIn('<html lang="en">', self.HTML)
        self.assertIn("<title>showtools — fixture finder and patch planner</title>", self.HTML)

    def test_details_met_het_toetsenbord(self):
        # Een echte knop in elke kaart; Enter of spatie op een knop is een klik, en een klik in
        # de kaart opent de details.
        self.assertIn('<button type="button" class="kaartnaam" data-detail="${esc(f.key)}">', self.HTML)

    def test_een_traag_antwoord_overschrijft_geen_nieuwer_venster(self):
        # Gemeten in een echte browser (tools/verificatie/ui_toets.py): een traag antwoord voor een
        # eerder aangeklikte fixture overschreef het venster van de nieuwere, en een throw die
        # nog onderweg was gaf een TypeError in het volgende venster. Deze toets bewaakt in de CI
        # (zonder browser) dat de volgnummers er blijven; het gedrag zelf toetst ui_toets.py.
        for functie, teller in (("detail", "laatsteDetail"), ("toevoegDialoog", "laatsteToevoeg")):
            with self.subTest(functie):
                romp = self.HTML.split(f"async function {functie}(key) {{", 1)[1].split("\n}\n", 1)[0]
                self.assertIn(f"const mijn = ++{teller};", romp)
                self.assertIn(f"if (mijn !== {teller}) return;", romp)
        romp = self.HTML.split("async function throwRekenen(key) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("if (mijn !== laatsteThrow || !uit) return;", romp)


def _start_serve(test: unittest.TestCase, *args: str, cwd: Path | None = None) -> int:
    """`showtools.py serve` als echt proces op een vrije poort; stopt met de test. Geeft de poort."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        poort = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(ROOT / "showtools.py"), "serve", "--port", str(poort), *args],
                            cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    test.addCleanup(proc.wait, 10)
    test.addCleanup(proc.terminate)
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", poort), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    return poort


class TestServeZonderPlans(unittest.TestCase):
    """Regel 11 voor `serve`: zonder --plans de map `plans`, of `plannen` als alleen die er is."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.werkmap = Path(tmp.name)

    def test_alleen_de_oude_map_plannen(self):
        (self.werkmap / "plannen").mkdir()
        (self.werkmap / "plannen" / "Oud.json").write_text('{"name": "Oud", "universes": {}}', encoding="utf-8")
        poort = _start_serve(self, cwd=self.werkmap)
        with urllib.request.urlopen(f"http://127.0.0.1:{poort}/api/plans", timeout=10) as r:
            self.assertEqual(json.loads(r.read()), [{"name": "Oud", "fixtures": 0, "universes": 0}])
        self.assertFalse((self.werkmap / "plans").exists())

    def test_geen_map_dan_komt_het_plan_in_plans(self):
        poort = _start_serve(self, cwd=self.werkmap)
        verzoek = urllib.request.Request(f"http://127.0.0.1:{poort}/api/plans", method="POST",
                                         data=json.dumps({"name": "Nieuw"}).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(verzoek, timeout=10) as r:
            self.assertEqual(r.status, 201)
        self.assertTrue((self.werkmap / "plans" / "Nieuw.json").is_file())
        self.assertFalse((self.werkmap / "plannen").exists())


class TestEenOpenVerbindingLegtNietsStil(unittest.TestCase):
    """`serve` gebruikte HTTPServer: één verbinding tegelijk, zonder
    timeout. Eén verbinding die niets stuurt (Chromium opent die vooraf) legde de web-UI stil.
    """

    def test_api_antwoordt_terwijl_een_andere_verbinding_openstaat(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        poort = _start_serve(self, "--plans", tmp.name)
        stil = socket.create_connection(("127.0.0.1", poort))   # stuurt niets
        self.addCleanup(stil.close)
        with urllib.request.urlopen(f"http://127.0.0.1:{poort}/api/plans", timeout=3) as r:
            self.assertEqual(r.status, 200)

    def test_een_time_out_in_het_log_laat_de_handler_niet_vallen(self):
        # De stdlib logt een time-out met één argument; log_message las args[1] (IndexError).
        Handler.log_message(Handler.__new__(Handler), "Request timed out: %r", TimeoutError())


if __name__ == "__main__":
    unittest.main()
