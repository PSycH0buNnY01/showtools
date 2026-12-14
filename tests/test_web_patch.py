"""Tests voor patch bewerken via de web-API.

De server gaat schrijven, dus naast het gedrag ook de grenzen: alleen JSON (een andere
website kan geen application/json sturen zonder CORS-preflight), alleen een Host op deze
machine (DNS-rebinding), een maximale body, en plannamen die niet uit de map ontsnappen.

Draaien:  python3 -m unittest discover -s tests
"""
from __future__ import annotations

import http.client
import io
import json
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import library  # noqa: E402
from lib.plannen import PlanMap  # noqa: E402
from web.server import Handler  # noqa: E402


def _fixture(naam: str, kanalen: int) -> str:
    chans = [f"K{i}" for i in range(kanalen)]
    return json.dumps({"name": naam, "categories": ["Moving Head"],
                       "availableChannels": {c: {} for c in chans},
                       "modes": [{"name": f"{kanalen}ch", "channels": chans}]})


class TestWebPatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._oud_dirs, cls._oud_plannen = library.DATA_DIRS, Handler.plannen
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        for key, naam, k in (("acme/spot", "Spot", 16), ("acme/par", "Par", 8), ("bcme/par", "Par", 7)):
            pad = cls.tmp / "lib" / f"{key}.json"
            pad.parent.mkdir(parents=True, exist_ok=True)
            pad.write_text(_fixture(naam, k), encoding="utf-8")
        library.DATA_DIRS = [cls.tmp / "lib"]
        Handler.plannen = PlanMap(cls.tmp / "plannen")
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.poort = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        library.DATA_DIRS, Handler.plannen = cls._oud_dirs, cls._oud_plannen

    def _verzoek(self, methode, pad, body=None, headers=None):
        verbinding = http.client.HTTPConnection("127.0.0.1", self.poort, timeout=10)
        data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
        kop = {"Content-Type": "application/json"} if data is not None else {}
        kop.update(headers or {})
        verbinding.request(methode, pad, body=data, headers=kop)
        r = verbinding.getresponse()
        inhoud = r.read()
        verbinding.close()
        try:
            return r.status, json.loads(inhoud), r
        except ValueError:
            return r.status, inhoud.decode("utf-8", "replace"), r

    def _nieuw(self, naam):
        status, body, _ = self._verzoek("POST", "/api/plans", {"name": naam})
        self.assertEqual(status, 201, body)

    def test_nieuw_plan_en_lijst(self):
        self._nieuw("Hall A")
        status, lijst, _ = self._verzoek("GET", "/api/plans")
        self.assertEqual(status, 200)
        self.assertIn({"name": "Hall A", "fixtures": 0, "universes": 0}, lijst)

    def test_bestaand_plan_409(self):
        self._nieuw("Dubbel")
        status, _, _ = self._verzoek("POST", "/api/plans", {"name": "Dubbel"})
        self.assertEqual(status, 409)

    def test_ongeldige_plannaam_400(self):
        status, body, _ = self._verzoek("POST", "/api/plans", {"name": "../buiten"})
        self.assertEqual(status, 400)
        self.assertFalse((self.tmp / "buiten.json").exists())

    def test_de_oude_nederlandse_velden_bestaan_niet_meer(self):
        # De API heeft één client (web/index.html); de velden zijn Engels, zonder aliassen.
        status, body, _ = self._verzoek("POST", "/api/plans", {"naam": "Oud"})
        self.assertEqual((status, body), (400, {"error": "invalid plan name None: letters, digits, space, _ . - "
                                                         "(max 60 characters)"}))
        self.assertEqual(self._verzoek("GET", "/api/plan?naam=Oud")[0], 400)

    def test_toevoegen_en_lezen(self):
        self._nieuw("Toevoegen")
        status, body, _ = self._verzoek("POST", "/api/plan/add",
                                        {"name": "Toevoegen", "fixture": "acme/spot", "mode": "16ch", "count": 2})
        self.assertEqual(status, 200, body)
        status, plan, _ = self._verzoek("GET", "/api/plan?name=Toevoegen")
        self.assertEqual(status, 200)
        uni = plan["universes"][0]
        self.assertEqual([(e["address"], e["end"]) for e in uni["entries"]], [(1, 16), (17, 32)])
        self.assertEqual(uni["used"], 32)
        self.assertEqual(uni["overlaps"], [])

    def test_dubbelzinnige_fixture_400_met_de_keys(self):
        self._nieuw("Dubbelzinnig")
        status, body, _ = self._verzoek("POST", "/api/plan/add",
                                        {"name": "Dubbelzinnig", "fixture": "Par", "mode": "8ch"})
        self.assertEqual(status, 400)
        self.assertIn("acme/par", body["error"])
        self.assertIn("bcme/par", body["error"])

    def test_verplaatsen_en_verwijderen(self):
        self._nieuw("Bewerken")
        self._verzoek("POST", "/api/plan/add", {"name": "Bewerken", "fixture": "acme/spot", "mode": "16ch", "count": 2})
        status, _, _ = self._verzoek("POST", "/api/plan/move",
                                     {"name": "Bewerken", "universe": 1, "address": 17, "new_address": 100})
        self.assertEqual(status, 200)
        status, _, _ = self._verzoek("POST", "/api/plan/remove", {"name": "Bewerken", "universe": 1, "address": 1})
        self.assertEqual(status, 200)
        _, plan, _ = self._verzoek("GET", "/api/plan?name=Bewerken")
        self.assertEqual([e["address"] for e in plan["universes"][0]["entries"]], [100])

    def test_verplaatsen_op_een_overlap_400(self):
        self._nieuw("Overlap")
        self._verzoek("POST", "/api/plan/add", {"name": "Overlap", "fixture": "acme/spot", "mode": "16ch", "count": 2})
        status, body, _ = self._verzoek("POST", "/api/plan/move",
                                        {"name": "Overlap", "universe": 1, "address": 17, "new_address": 10})
        self.assertEqual(status, 400)
        self.assertIn("overlap", body["error"])

    def test_null_telt_als_weggelaten(self):
        # `"count": null` en `"universe": null` sloegen de standaard over en gaven verderop een TypeError:
        # een 500, met de traceback in de terminal van `serve`.
        self._nieuw("Null")
        status, body, _ = self._verzoek("POST", "/api/plan/add", {"name": "Null", "fixture": "acme/par", "mode": "8ch",
                                                                   "count": None, "universe": None, "address": None})
        self.assertEqual(status, 200, body)
        self.assertEqual([e["address"] for e in body["added"]], [1])
        self.assertEqual([u["universe"] for u in body["plan"]["universes"]], [1])

    def test_verplaatsen_zonder_nieuw_adres_zegt_wat_ontbreekt(self):
        # Zonder `new_address`, of met null, gaf de verplaatsing een TypeError: een 500.
        self._nieuw("Doel")
        self._verzoek("POST", "/api/plan/add", {"name": "Doel", "fixture": "acme/par", "mode": "8ch"})
        for extra in ({}, {"new_address": None}, {"new_universe": 2}):
            with self.subTest(extra=extra):
                status, body, _ = self._verzoek("POST", "/api/plan/move",
                                                dict({"name": "Doel", "universe": 1, "address": 1}, **extra))
                self.assertEqual((status, body), (400, {"error": "new_address is missing"}))
        _, plan, _ = self._verzoek("GET", "/api/plan?name=Doel")
        self.assertEqual([(u["universe"], [e["address"] for e in u["entries"]]) for u in plan["universes"]], [(1, [1])])

    def test_een_regel_aanwijzen_zonder_universe_of_adres_zegt_wat_ontbreekt(self):
        self._nieuw("Wijzen")
        self._verzoek("POST", "/api/plan/add", {"name": "Wijzen", "fixture": "acme/par", "mode": "8ch"})
        weg = object()
        for pad, extra in (("/api/plan/pos", {"position": [0, 0, 1]}), ("/api/plan/remove", {}),
                           ("/api/plan/move", {"new_address": 9})):
            for veld in ("universe", "address"):
                for waarde in (weg, None):
                    with self.subTest(pad=pad, veld=veld, null=waarde is None):
                        body = dict({"name": "Wijzen", "universe": 1, "address": 1}, **extra)
                        if waarde is weg:
                            del body[veld]
                        else:
                            body[veld] = waarde
                        self.assertEqual(self._verzoek("POST", pad, body)[:2], (400, {"error": f"{veld} is missing"}))
        _, plan, _ = self._verzoek("GET", "/api/plan?name=Wijzen")
        self.assertEqual([(e["address"], e.get("position")) for e in plan["universes"][0]["entries"]], [(1, None)])

    def test_geen_vreemde_waarde_geeft_een_500(self):
        # Elk veld van elke POST en elke parameter van elke GET, met een waarde die er niet hoort: weg, null,
        # leeg, tekst, een breuk, negatief, nul, true, een lijst, een object, dertig cijfers, een getal als
        # tekst. De server mag weigeren of aannemen, maar niet omvallen. Vier combinaties gaven een 500:
        # count en universe met null bij toevoegen, en new_address weggelaten of null bij verplaatsen.
        weg = object()
        vreemd = (weg, None, "", "x", 1.5, -1, 0, True, [], {}, 10 ** 30, "1")
        posts = {
            "/api/plans": {"name": "Veeg2"},
            "/api/plan/add": {"name": "Veeg", "fixture": "acme/par", "mode": "8ch", "count": 1, "universe": 2,
                              "address": 1, "label": "L", "position": [0, 0, 5], "step": [1, 0, 0]},
            "/api/plan/pos": {"name": "Veeg", "universe": 1, "address": 1, "position": [1, 2, 3]},
            "/api/plan/remove": {"name": "Veeg", "universe": 1, "address": 17},
            "/api/plan/move": {"name": "Veeg", "universe": 1, "address": 1, "new_address": 300, "new_universe": 1},
        }
        gets = {
            "/api/plan": {"name": "Veeg"},
            "/api/plan.csv": {"name": "Veeg"},
            "/api/plan.export": {"name": "Veeg", "console": "mvr"},
            "/api/fixtures": {"q": "par", "category": "Moving Head", "manufacturer": "acme", "max_weight": "10",
                              "max_power": "500", "max_channels": "20", "min_beam": "5", "max_beam": "40",
                              "page": "1", "per_page": "5"},
            "/api/fixture": {"key": "acme/spot"},
            "/api/throw": {"key": "acme/spot", "distance": "10", "angle": "20", "lumen": "5000", "diameter": "3"},
        }

        def vers():
            for naam in ("Veeg", "Veeg2", "x", "1"):
                (self.tmp / "plannen" / f"{naam}.json").unlink(missing_ok=True)
            self._nieuw("Veeg")
            self._verzoek("POST", "/api/plan/add", {"name": "Veeg", "fixture": "acme/spot", "mode": "16ch", "count": 2})

        def met(goed, veld, waarde):
            body = {k: v for k, v in goed.items() if k != veld}
            if waarde is not weg:
                body[veld] = waarde
            return body

        aantal, log = 0, io.StringIO()
        with mock.patch("sys.stderr", log):
            for pad, goed in posts.items():
                vers()
                self.assertIn(self._verzoek("POST", pad, goed)[0], (200, 201), pad)  # de veeg meet een echte aanroep
                vers()
                for veld in goed:
                    for waarde in vreemd:
                        status, antwoord, _ = self._verzoek("POST", pad, met(goed, veld, waarde))
                        self.assertIn(status, (200, 201, 400, 404, 409), (pad, veld, waarde, antwoord))
                        aantal += 1
                        if status < 300:
                            vers()  # alleen een aangenomen aanroep verandert de plannen
            vers()
            for pad, goed in gets.items():
                for veld in goed:
                    for waarde in (weg, "", "x", "1.5", "-1", "0", "nan", "inf", "1e400", "a" * 3000):
                        status, antwoord, _ = self._verzoek("GET", pad + "?" + urllib.parse.urlencode(met(goed, veld, waarde)))
                        self.assertIn(status, (200, 400, 404, 409), (pad, veld, waarde, antwoord))
                        aantal += 1
        self.assertEqual(aantal, 464)  # 22 velden × 12 waarden en 20 parameters × 10 waarden
        self.assertNotIn("Traceback", log.getvalue())
        self.assertEqual(self._verzoek("GET", "/api/plans")[0], 200)

    def test_onbekend_plan_404(self):
        self.assertEqual(self._verzoek("GET", "/api/plan?name=does-not-exist")[0], 404)
        self.assertEqual(self._verzoek("POST", "/api/plan/add",
                                       {"name": "does-not-exist", "fixture": "acme/spot", "mode": "16ch"})[0], 404)

    def test_positie_bij_toevoegen_zetten_en_wissen(self):
        self._nieuw("Posities")
        status, body, _ = self._verzoek("POST", "/api/plan/add",
                                        {"name": "Posities", "fixture": "acme/spot", "mode": "16ch", "count": 2,
                                         "position": [0, -2.5, 6], "step": [1.5, 0, 0]})
        self.assertEqual(status, 200, body)
        entries = body["plan"]["universes"][0]["entries"]
        self.assertEqual([e["position"] for e in entries], [[0, -2.5, 6], [1.5, -2.5, 6]])
        status, body, _ = self._verzoek("POST", "/api/plan/pos",
                                        {"name": "Posities", "universe": 1, "address": 17, "position": [3, 0, 6.5]})
        self.assertEqual(status, 200, body)
        status, body, _ = self._verzoek("POST", "/api/plan/pos",
                                        {"name": "Posities", "universe": 1, "address": 1, "position": None})
        self.assertEqual(status, 200, body)
        _, plan, _ = self._verzoek("GET", "/api/plan?name=Posities")
        self.assertEqual([e.get("position") for e in plan["universes"][0]["entries"]], [None, [3, 0, 6.5]])
        # Eén van de twee zonder positie: dat zegt de export, en de planweergave zegt het vooraf.
        self.assertTrue(any("1 of the 2" in m for m in plan["warnings"]), plan["warnings"])

    def test_ongeldige_positie_400_en_het_plan_blijft(self):
        self._nieuw("PosFout")
        self._verzoek("POST", "/api/plan/add", {"name": "PosFout", "fixture": "acme/spot", "mode": "16ch"})
        for positie in ([1, 2], [1, "2", 3], [1, True, 3], "1,2,3", [1, 2, float("inf")]):
            with self.subTest(positie=positie):
                body = json.dumps({"name": "PosFout", "universe": 1, "address": 1, "position": positie},
                                  allow_nan=True).encode()
                status, _, _ = self._verzoek("POST", "/api/plan/pos", body)
                self.assertEqual(status, 400)
        status, _, _ = self._verzoek("POST", "/api/plan/add", {"name": "PosFout", "fixture": "acme/par", "mode": "8ch",
                                                                "position": [1, 2]})
        self.assertEqual(status, 400)
        status, _, _ = self._verzoek("POST", "/api/plan/add", {"name": "PosFout", "fixture": "acme/par", "mode": "8ch",
                                                                "step": [1, 0, 0]})
        self.assertEqual(status, 400)
        _, plan, _ = self._verzoek("GET", "/api/plan?name=PosFout")
        self.assertEqual(len(plan["universes"][0]["entries"]), 1)
        self.assertNotIn("position", plan["universes"][0]["entries"][0])

    def test_csv_download(self):
        self._nieuw("Csv")
        self._verzoek("POST", "/api/plan/add", {"name": "Csv", "fixture": "acme/par", "mode": "8ch"})
        status, tekst, r = self._verzoek("GET", "/api/plan.csv?name=Csv")
        self.assertEqual(status, 200)
        self.assertTrue(r.getheader("Content-Type").startswith("text/csv"))
        self.assertIn('filename="Csv.csv"', r.getheader("Content-Disposition"))
        self.assertTrue(tekst.startswith("universe,address,end,label"))

    def _ruw(self, pad):
        verbinding = http.client.HTTPConnection("127.0.0.1", self.poort, timeout=10)
        verbinding.request("GET", pad)
        r = verbinding.getresponse()
        data = r.read()
        verbinding.close()
        return r.status, data, r

    def test_export_mvr_download(self):
        self._nieuw("Rig")
        self._verzoek("POST", "/api/plan/add", {"name": "Rig", "fixture": "acme/spot", "mode": "16ch", "count": 2})
        status, data, r = self._ruw("/api/plan.export?name=Rig&console=mvr")
        self.assertEqual(status, 200, data[:200])
        self.assertIn('filename="Rig.mvr"', r.getheader("Content-Disposition"))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIn("GeneralSceneDescription.xml", z.namelist())
            self.assertEqual(len([n for n in z.namelist() if n.endswith("@showtools-ofl.gdtf")]), 1)
        # De plan-weergave telt de OFL-fixtures die een gemaakt GDTF krijgen, zodat de UI dat kan zeggen.
        _, plan, _ = self._verzoek("GET", "/api/plan?name=Rig")
        self.assertEqual(plan["ofl_gdtf"], 2)

    def test_export_patchsheet_download(self):
        self._nieuw("Sheet")
        self._verzoek("POST", "/api/plan/add", {"name": "Sheet", "fixture": "acme/par", "mode": "8ch", "address": 9})
        status, data, r = self._ruw("/api/plan.export?name=Sheet&console=ma2")
        self.assertEqual(status, 200)
        self.assertTrue(r.getheader("Content-Type").startswith("text/csv"))
        self.assertIn('filename="Sheet-ma2.csv"', r.getheader("Content-Disposition"))
        self.assertIn("Assign Dmx 1.9 At Fixture 1", data.decode("utf-8"))

    def test_export_fouten(self):
        self._nieuw("Fout")
        self.assertEqual(self._ruw("/api/plan.export?name=Fout&console=avolites")[0], 400)
        self.assertEqual(self._ruw("/api/plan.export?name=does-not-exist&console=mvr")[0], 404)

    def test_post_zonder_json_415(self):
        self._nieuw("Json")
        status, _, _ = self._verzoek("POST", "/api/plan/add",
                                     b'{"name": "Json", "fixture": "acme/par", "mode": "8ch"}',
                                     headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        _, plan, _ = self._verzoek("GET", "/api/plan?name=Json")
        self.assertEqual(plan["universes"], [])

    def test_vreemde_host_403(self):
        status, _, _ = self._verzoek("POST", "/api/plans", {"name": "Rebind"}, headers={"Host": "evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(self._verzoek("GET", "/api/plans", headers={"Host": "evil.example:8600"})[0], 403)

    def test_te_grote_body_413(self):
        status, _, _ = self._verzoek("POST", "/api/plans", {"name": "x", "vulling": "a" * 70_000})
        self.assertEqual(status, 413)

    def test_kapotte_json_400(self):
        status, _, _ = self._verzoek("POST", "/api/plans", b'{"name": ')
        self.assertEqual(status, 400)

    def _late_body_post(self, ctype: str, host: str, body: bytes, lengte_kop: str | None = None) -> tuple:
        """POST over een kale socket; de body gaat pas weg als de statusregel binnen is.

        Zo ligt de body altijd nog ongelezen bij de server terwijl die zijn antwoord al
        verstuurd heeft. Geeft (statusregel, einde): einde is "eof" bij een nette
        afsluiting, anders de naam van de socketfout (een RST).
        """
        s = socket.create_connection(("127.0.0.1", self.poort), timeout=10)
        antwoord, einde = b"", "eof"
        lengte_kop = lengte_kop or f"Content-Length: {len(body)}"
        try:
            s.sendall((f"POST /api/plans HTTP/1.1\r\nHost: {host}\r\nContent-Type: {ctype}\r\n"
                       f"{lengte_kop}\r\n\r\n").encode())
            while b"\r\n" not in antwoord:
                stuk = s.recv(65536)
                if not stuk:
                    break
                antwoord += stuk
            s.sendall(body)
            time.sleep(0.2)  # een RST van de server is er dan, als hij komt
            while True:
                stuk = s.recv(65536)
                if not stuk:
                    break
                antwoord += stuk
        except OSError as e:
            einde = type(e).__name__
        finally:
            s.close()
        return antwoord.split(b"\r\n", 1)[0], einde

    def test_weigering_sluit_netjes_af(self):
        # De server weigerde zodra hij de kop had gelezen. Komt de body daarna binnen, dan
        # antwoordt TCP met een RST in plaats van een nette afsluiting. Windows gooit het
        # antwoord dan weg (WinError 10053, gezien in de CI op Windows); macOS en Linux melden een
        # reset. Hier komt de body expres pas na het antwoord, zodat dat elke keer gebeurt.
        gevallen = ((b"403", "application/json", "evil.example", b"x" * 1000),
                    (b"415", "text/plain", "127.0.0.1", b"x" * 1000),
                    (b"413", "application/json", "127.0.0.1", b"x" * 100_000))
        for status, ctype, host, body in gevallen:
            with self.subTest(status=status):
                regel, einde = self._late_body_post(ctype, host, body)
                self.assertEqual(einde, "eof", regel)
                self.assertIn(b" " + status + b" ", regel)

    def test_chunked_body_411(self):
        # Zonder Content-Length las de server een lege body ({}) en liet hij de echte body
        # ongelezen liggen. Een body in stukken (chunked) leest deze server niet: weigeren.
        chunks = b'10\r\n{"name": "Stuk"}\r\n0\r\n\r\n'
        regel, einde = self._late_body_post("application/json", "127.0.0.1", chunks,
                                            lengte_kop="Transfer-Encoding: chunked")
        self.assertEqual(einde, "eof", regel)
        self.assertIn(b" 411 ", regel)
        self.assertNotIn({"name": "Stuk", "fixtures": 0, "universes": 0},
                         self._verzoek("GET", "/api/plans")[1])


class TestWebRobuust(unittest.TestCase):
    """Gemeten met een echte server (okt 2026):

    - één planbestand met een verkeerde vorm liet GET /api/plans omvallen zonder antwoord, dus
      de tab Patch toonde geen enkel plan meer; GET /api/plan en de POST's op dat plan ook;
    - een onverwachte fout gaf een verbroken verbinding in plaats van een antwoord;
    - geen koppen tegen inlijsten door een andere site (clickjacking) of MIME-sniffing, en de
      Server-kop noemde de Python-versie;
    - een onbekende pagina gaf JSON in plaats van een pagina.
    """

    @classmethod
    def setUpClass(cls):
        cls._oud_dirs, cls._oud_plannen = library.DATA_DIRS, Handler.plannen
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        pad = cls.tmp / "lib" / "acme" / "spot.json"
        pad.parent.mkdir(parents=True)
        pad.write_text(_fixture("Spot", 16), encoding="utf-8")
        library.DATA_DIRS = [cls.tmp / "lib"]
        plannen = cls.tmp / "plannen"
        plannen.mkdir()
        regel = {"label": "Spot 1", "fixture": "acme/spot", "mode": "16ch", "address": 1, "footprint": 16}
        (plannen / "Goed.json").write_text(json.dumps({"name": "Goed", "universes": {"1": [regel]}}),
                                           encoding="utf-8")
        (plannen / "Kapot.json").write_text('{"name": "Kapot", "universes": []}', encoding="utf-8")
        Handler.plannen = PlanMap(plannen)
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.poort = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        library.DATA_DIRS, Handler.plannen = cls._oud_dirs, cls._oud_plannen

    _verzoek = TestWebPatch._verzoek

    def test_een_kapot_plan_breekt_de_lijst_niet(self):
        status, lijst, _ = self._verzoek("GET", "/api/plans")
        self.assertEqual(status, 200, lijst)
        self.assertEqual([p["name"] for p in lijst], ["Goed"])

    def test_een_kapot_plan_geeft_400_met_de_reden(self):
        for methode, pad, body in (("GET", "/api/plan?name=Kapot", None),
                                   ("GET", "/api/plan.csv?name=Kapot", None),
                                   ("GET", "/api/plan.export?name=Kapot&console=ma2", None),
                                   ("POST", "/api/plan/remove", {"name": "Kapot", "universe": 1, "address": 1}),
                                   ("POST", "/api/plan/add", {"name": "Kapot", "fixture": "acme/spot", "mode": "16ch"})):
            with self.subTest(methode=methode, pad=pad):
                status, antwoord, _ = self._verzoek(methode, pad, body)
                self.assertEqual(status, 400, antwoord)
                self.assertIn("invalid patch plan", antwoord["error"])

    def test_koppen_tegen_inlijsten_en_sniffen_op_elk_antwoord(self):
        for methode, pad, kop in (("GET", "/", {}), ("GET", "/api/plans", {}), ("GET", "/does-not-exist", {}),
                                  ("GET", "/", {"Host": "evil.example"}), ("PUT", "/api/plans", {})):
            with self.subTest(methode=methode, pad=pad, kop=kop):
                _, _, r = self._verzoek(methode, pad, headers=kop)
                self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
                self.assertEqual(r.getheader("X-Frame-Options"), "DENY")
                self.assertEqual(r.getheader("Content-Security-Policy"), "frame-ancestors 'none'")
                self.assertEqual(r.getheader("Server"), "showtools")

    def test_onbekende_pagina_is_een_pagina_de_api_blijft_json(self):
        status, body, r = self._verzoek("GET", "/does-not-exist")
        self.assertEqual(status, 404)
        self.assertTrue(r.getheader("Content-Type").startswith("text/html"), r.getheader("Content-Type"))
        self.assertRegex(body, r'<a href="/"[ >]')  # de weg terug naar de UI
        self.assertIn('<html lang="en">', body)
        self.assertIn("<h1 style=\"font-size:24px\">This page does not exist</h1>", body)
        self.assertEqual(self._verzoek("GET", "/api/does-not-exist")[:2], (404, {"error": "unknown path"}))

    def test_een_onverwachte_fout_geeft_500_en_de_server_blijft(self):
        log = io.StringIO()
        with mock.patch("web.server.search", side_effect=RuntimeError("expres")), mock.patch("sys.stderr", log):
            status, body, _ = self._verzoek("GET", "/api/fixtures")
        self.assertEqual(status, 500, body)
        self.assertIn("internal error in showtools", body["error"])
        with mock.patch("web.server.patchlib.add_fixture", side_effect=RuntimeError("expres")), \
                mock.patch("sys.stderr", log):
            status, body, _ = self._verzoek("POST", "/api/plan/add",
                                            {"name": "Goed", "fixture": "acme/spot", "mode": "16ch"})
        self.assertEqual(status, 500, body)
        self.assertEqual(log.getvalue().count("RuntimeError: expres"), 2, log.getvalue())
        self.assertEqual(self._verzoek("GET", "/api/plans")[0], 200)


if __name__ == "__main__":
    unittest.main()
