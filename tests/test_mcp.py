"""Tests voor de MCP-server: showtools als tools voor een LLM-client.

Protocol volgens modelcontextprotocol.io: 2026-07-28 (staatloos: server/discover, en per
verzoek de versie en capabilities in _meta) en de oudere versies met initialize (2025-11-25,
2025-06-18). De verwachte vormen en foutcodes komen uit schema.ts van die versies. De toets
tegen het officiële JSON-schema en tegen echte clients doen tools/verificatie/mcp_schema_toets.py en
mcp_sdk_toets.py; zie docs/TESTING.md.

Draaien:  python3 -m unittest discover -s tests
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import library  # noqa: E402
from lib import mcpserver  # noqa: E402
from lib.export import VERSIE  # noqa: E402
from lib.plannen import PlanMap, standaard_planmap  # noqa: E402

PV = "io.modelcontextprotocol/protocolVersion"
CAPS = "io.modelcontextprotocol/clientCapabilities"
MODERN_META = {
    PV: "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
    CAPS: {},
}


def _fixture(naam: str, kanalen: int, lens=None, lumen=None) -> str:
    chans = [f"K{i}" for i in range(kanalen)]
    raw = {"name": naam, "categories": ["Moving Head"],
           "availableChannels": {c: {} for c in chans},
           "modes": [{"name": f"{kanalen}ch", "channels": chans}]}
    physical = {}
    if lens:
        physical["lens"] = {"degreesMinMax": list(lens)}
    if lumen:
        physical["bulb"] = {"lumens": lumen}
    if physical:
        raw["physical"] = physical
    return json.dumps(raw)


class _Basis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._oud = library.DATA_DIRS
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        for key, naam, k, lens, lumen in (("acme/spot", "Spot", 16, (10, 40), 10000),
                                          ("acme/par", "Par", 8, None, None),
                                          ("bcme/par", "Par", 7, None, None)):
            pad = cls.tmp / "lib" / f"{key}.json"
            pad.parent.mkdir(parents=True, exist_ok=True)
            pad.write_text(_fixture(naam, k, lens, lumen), encoding="utf-8")
        library.DATA_DIRS = [cls.tmp / "lib"]

    @classmethod
    def tearDownClass(cls):
        library.DATA_DIRS = cls._oud

    def setUp(self):
        self.map = Path(tempfile.mkdtemp(dir=self.tmp)) / "plannen"
        self.server = mcpserver.McpServer(PlanMap(self.map))
        self._id = 0

    def vraag(self, methode: str, params: dict | None = None, meta: dict | None = MODERN_META) -> dict:
        self._id += 1
        p = dict(params or {})
        if meta is not None:
            p["_meta"] = meta
        return self.server.verwerk({"jsonrpc": "2.0", "id": self._id, "method": methode, "params": p})

    def roep(self, tool: str, **args) -> dict:
        antwoord = self.vraag("tools/call", {"name": tool, "arguments": args})
        self.assertIn("result", antwoord, antwoord)
        return antwoord["result"]

    def ok(self, tool: str, **args):
        r = self.roep(tool, **args)
        self.assertFalse(r.get("isError"), r)
        # De spec (tools, structured content): dezelfde data ook als JSON in een tekstblok.
        self.assertEqual(json.loads(r["content"][0]["text"]), r["structuredContent"])
        return r["structuredContent"]

    def fout(self, tool: str, **args) -> str:
        r = self.roep(tool, **args)
        self.assertTrue(r.get("isError"), r)
        return r["content"][0]["text"]


class TestProtocol(_Basis):
    def test_discover(self):
        r = self.vraag("server/discover")["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertEqual(r["supportedVersions"][0], "2026-07-28")
        self.assertIn("2025-11-25", r["supportedVersions"])
        self.assertEqual(r["capabilities"], {"tools": {}})
        self.assertIsInstance(r["ttlMs"], int)
        self.assertGreaterEqual(r["ttlMs"], 0)
        self.assertIn(r["cacheScope"], ("public", "private"))
        self.assertEqual(r["_meta"]["io.modelcontextprotocol/serverInfo"],
                         {"name": "showtools", "title": "showtools", "version": VERSIE})
        self.assertTrue(r["instructions"])

    def test_elk_modern_resultaat_is_compleet_en_zegt_wie_het_stuurt(self):
        r = self.roep("plans")
        self.assertEqual(r["resultType"], "complete")
        self.assertEqual(r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "showtools")

    def test_onbekende_versie_geeft_32022_met_wat_wel_kan(self):
        a = self.vraag("tools/list", meta={**MODERN_META, PV: "2099-01-01"})
        self.assertEqual(a["id"], self._id)
        self.assertEqual(a["error"]["code"], -32022)
        self.assertEqual(a["error"]["data"], {"supported": list(mcpserver.ONDERSTEUND), "requested": "2099-01-01"})

    def test_modern_zonder_clientcapabilities_is_ongeldig(self):
        meta = {k: v for k, v in MODERN_META.items() if k != CAPS}
        self.assertEqual(self.vraag("tools/list", meta=meta)["error"]["code"], -32602)
        self.assertEqual(self.vraag("tools/list", meta={**MODERN_META, PV: 20260728})["error"]["code"], -32602)

    def test_zonder_meta_en_zonder_initialize_is_ongeldig(self):
        self.assertEqual(self.vraag("tools/list", meta=None)["error"]["code"], -32602)

    def test_oud_protocol_initialize_en_daarna_zonder_meta(self):
        r = self.vraag("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                                      "clientInfo": {"name": "t", "version": "0"}}, meta=None)["result"]
        self.assertEqual(r["protocolVersion"], "2025-11-25")
        self.assertEqual(r["capabilities"], {"tools": {}})
        self.assertEqual(r["serverInfo"], {"name": "showtools", "title": "showtools", "version": VERSIE})
        self.assertNotIn("resultType", r)
        self.assertIsNone(self.server.verwerk({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        # De oude vormen: geen resultType, ttlMs of cacheScope.
        self.assertEqual(set(self.vraag("tools/list", meta=None)["result"]), {"tools"})
        r = self.vraag("tools/call", {"name": "plans", "arguments": {}}, meta=None)["result"]
        self.assertEqual(set(r), {"content", "structuredContent"})

    def test_initialize_onderhandelt_de_versie(self):
        # Lifecycle 2025-11-25: dezelfde versie als die kan, anders de nieuwste die de server kent.
        for gevraagd, verwacht in (("2025-06-18", "2025-06-18"), ("2024-11-05", "2025-11-25"),
                                   ("2026-07-28", "2025-11-25")):
            with self.subTest(gevraagd=gevraagd):
                r = self.vraag("initialize", {"protocolVersion": gevraagd, "capabilities": {}}, meta=None)
                self.assertEqual(r["result"]["protocolVersion"], verwacht)
        self.assertEqual(self.vraag("initialize", {"capabilities": {}}, meta=None)["error"]["code"], -32602)

    def test_ping_alleen_in_het_oude_protocol(self):
        self.assertEqual(self.vraag("ping", meta=None)["result"], {})
        self.assertEqual(self.vraag("ping")["error"]["code"], -32601)  # 2026-07-28 schrapte ping

    def test_onbekende_methode(self):
        self.assertEqual(self.vraag("resources/list")["error"]["code"], -32601)

    def test_notificaties_en_antwoorden_krijgen_geen_antwoord(self):
        for bericht in ({"jsonrpc": "2.0", "method": "notifications/initialized"},
                        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 3}},
                        {"jsonrpc": "2.0", "method": "iets/anders", "params": {}},
                        {"jsonrpc": "2.0", "id": 9, "result": {}}):
            with self.subTest(bericht=bericht):
                self.assertIsNone(self.server.verwerk(bericht))

    def test_ongeldige_verzoeken(self):
        for bericht in ([{"jsonrpc": "2.0", "id": 1, "method": "ping"}],  # batch: geschrapt in 2025-06-18
                        {"jsonrpc": "2.0", "id": None, "method": "ping"},  # id mag niet null zijn
                        {"jsonrpc": "2.0", "id": 1.5, "method": "ping"},
                        {"jsonrpc": "2.0", "id": True, "method": "ping"},
                        {"id": 1, "method": "ping"},
                        {"jsonrpc": "2.0", "id": 1, "method": 5},
                        {"jsonrpc": "2.0", "id": 1},
                        "ping"):
            with self.subTest(bericht=bericht):
                self.assertEqual(self.server.verwerk(bericht)["error"]["code"], -32600)

    def test_params_moet_een_object_zijn(self):
        a = self.server.verwerk({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": [1]})
        self.assertEqual(a["error"]["code"], -32602)
        self.assertEqual(self.vraag("tools/list", meta="2026-07-28")["error"]["code"], -32602)

    def test_parse_error_zonder_id(self):
        for regel in (b"{kapot\n", b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "x": NaN}\n',
                      b"\xff\xfe\n", b"[" * 100000 + b"\n"):
            with self.subTest(regel=regel[:40]):
                a = json.loads(self.server.verwerk_regel(regel))
                self.assertEqual(a["error"]["code"], -32700)
                self.assertNotIn("id", a)

    def test_tools_list(self):
        r = self.vraag("tools/list")["result"]
        self.assertEqual(r["resultType"], "complete")
        self.assertIn(r["cacheScope"], ("public", "private"))
        namen = [t["name"] for t in r["tools"]]
        self.assertEqual(namen, [t["name"] for t in self.vraag("tools/list")["result"]["tools"]])  # vaste volgorde
        self.assertEqual(len(namen), len(set(namen)))
        for t in r["tools"]:
            with self.subTest(tool=t["name"]):
                self.assertRegex(t["name"], r"^[A-Za-z0-9_.-]{1,128}$")  # tools: "Tool Names"
                self.assertTrue(t["title"] and t["description"])
                self.assertEqual(t["inputSchema"]["type"], "object")
                self.assertIs(t["inputSchema"]["additionalProperties"], False)
                for veld in t["inputSchema"].get("required", []):
                    self.assertIn(veld, t["inputSchema"]["properties"])
        lezen = {t["name"] for t in r["tools"] if t["annotations"]["readOnlyHint"]}
        self.assertEqual(lezen, {"search", "show", "throw", "plans", "patch_show"})
        wissen = {t["name"] for t in r["tools"] if t["annotations"].get("destructiveHint")}
        self.assertEqual(wissen, {"patch_pos", "patch_move", "patch_remove"})

    def test_een_cursor_bestaat_hier_niet(self):
        self.assertEqual(self.vraag("tools/list", {"cursor": "x"})["error"]["code"], -32602)

    def test_de_controle_kent_elk_sleutelwoord_uit_de_schemas(self):
        # Een sleutelwoord dat _controleer niet kent, zou stil niets controleren.
        def sleutels(schema):
            yield from schema
            for sub in schema.get("properties", {}).values():
                yield from sleutels(sub)
            if isinstance(schema.get("items"), dict):
                yield from sleutels(schema["items"])

        for t in mcpserver.TOOLS:
            with self.subTest(tool=t["name"]):
                self.assertLessEqual(set(sleutels(t["inputSchema"])), mcpserver.BEKENDE_SLEUTELS)

    def test_onbekende_tool_en_kapotte_aanroep(self):
        self.assertEqual(self.vraag("tools/call", {"name": "bestaat_niet"})["error"]["code"], -32602)
        self.assertEqual(self.vraag("tools/call", {"name": "search", "arguments": [1]})["error"]["code"], -32602)
        self.assertEqual(self.vraag("tools/call", {"arguments": {}})["error"]["code"], -32602)

    def test_een_onverwachte_fout_is_een_interne_fout(self):
        with mock.patch.object(mcpserver, "search", side_effect=KeyError("kapot")), \
                mock.patch("sys.stderr", new_callable=io.StringIO):
            a = self.vraag("tools/call", {"name": "search", "arguments": {}})
        self.assertEqual(a["error"]["code"], -32603)


class TestTools(_Basis):
    def test_search_met_filters_en_limiet(self):
        uit = self.ok("search", query="par")
        self.assertEqual(uit["total"], 2)
        self.assertEqual({f["key"] for f in uit["fixtures"]}, {"acme/par", "bcme/par"})
        uit = self.ok("search", query="par", limit=1)
        self.assertEqual((uit["total"], uit["shown"], len(uit["fixtures"])), (2, 1, 1))
        self.assertEqual([f["key"] for f in self.ok("search", max_beam=20)["fixtures"]], ["acme/spot"])

    def test_argumenten_worden_gecontroleerd(self):
        self.assertIn("max_weight", self.fout("search", max_weight="heavy"))
        self.assertIn("unknown argument: color", self.fout("search", color="red"))
        self.assertIn("limit", self.fout("search", limit=0))
        self.assertIn("limit", self.fout("search", limit=True))  # een bool is geen getal
        self.assertIn("distance is missing", self.fout("throw", fixture="acme/spot"))  # verplicht
        self.assertIn("distance: expected a finite number",  # het schema zelf, niet de rekenlaag
                      self.fout("throw", fixture="acme/spot", distance=float("inf")))  # JSON 1e999
        self.assertIn("distance", self.fout("throw", fixture="acme/spot", distance=0))
        self.assertIn("angle", self.fout("throw", fixture="acme/spot", distance=5, angle=180))
        self.assertIn("position", self.fout("patch_add", plan="x", fixture="acme/spot", mode="16ch", position=[1, 2]))

    def test_een_geheel_getal_mag_als_1_punt_0(self):
        # JSON Schema 2020-12: een integer is elk getal zonder breukdeel.
        self.assertEqual(self.ok("search", query="par", limit=1.0)["shown"], 1)
        self.assertIn("limit", self.fout("search", limit=1.5))

    def test_category_alleen_uit_de_ofl_lijst(self):
        # Een LLM-client zocht in een echte run category "Wash": geen OFL-categorie, dus 1 treffer in plaats van 22.
        # De lijst komt uit schemas/fixture.json van de OFL, plus GDTF voor geïmporteerde fixtures.
        self.assertIn("category: choose from Barrel Scanner,", self.fout("search", category="Wash"))
        self.assertEqual(self.ok("search", category="Moving Head")["total"], 3)
        schema = next(t for t in mcpserver.TOOLS if t["name"] == "search")["inputSchema"]
        self.assertIn("query", schema["properties"]["category"]["description"])

    def test_show_en_kandidaten(self):
        uit = self.ok("show", fixture="acme/spot")
        self.assertEqual(uit["modes"][0]["channels"], [f"K{i}" for i in range(16)])
        r = self.roep("show", fixture="Par")
        self.assertTrue(r["isError"])
        self.assertEqual([k["key"] for k in r["structuredContent"]["candidates"]], ["acme/par", "bcme/par"])
        self.assertEqual(r["structuredContent"]["count"], 2)
        self.assertIn("several fixtures match 'Par' (2); use the key", r["structuredContent"]["error"])
        self.assertIn("fixture not found: does-not-exist", self.fout("show", fixture="does-not-exist"))

    def test_throw_met_de_hand_uitgerekend(self):
        uit = self.ok("throw", fixture="acme/spot", distance=10)
        # d = 2 · 10 · tan(5°) = 1,7498 m en 2 · 10 · tan(20°) = 7,2794 m
        self.assertAlmostEqual(uit["rows"][0]["diameter_m"], 1.7498, places=4)
        self.assertAlmostEqual(uit["rows"][1]["diameter_m"], 7.2794, places=4)
        self.assertIsNotNone(uit["rows"][0]["lux"])
        # Voor 4 m op 10 m: 2 · atan(2/10) = 22,62°, binnen 10–40°.
        uit = self.ok("throw", fixture="acme/spot", distance=10, diameter=4)
        self.assertAlmostEqual(uit["for_diameter"]["angle"], 22.62, places=2)
        self.assertTrue(uit["for_diameter"]["fits"])

    def test_throw_buiten_het_rekenbereik_is_een_toolfout(self):
        # 1e308 m is een eindig getal en komt door het schema; de rekensom loopt over.
        self.assertIn("distance", self.fout("throw", fixture="acme/spot", distance=1e308))
        self.assertIn("distance", self.fout("throw", fixture="acme/spot", distance=1e200))

    def test_een_bool_is_geen_getal(self):
        # In Python is True een int; in JSON Schema is true geen number en geen integer.
        self.assertIn("distance: expected number", self.fout("throw", fixture="acme/spot", distance=True))
        self.assertIn("limit: expected integer", self.fout("search", limit=True))

    def test_elke_grens_komt_uit_het_schema_zelf(self):
        # De rekenlaag weigert een hoek van 180° ook. Hier moet het schema het al doen: de grens
        # staat dan vooraf in tools/list, en de fout noemt het argument bij naam.
        for tool, args, verwacht in (
                ("throw", {"fixture": "acme/spot", "distance": 10, "angle": 180}, "angle: must be less than 180"),
                ("throw", {"fixture": "acme/spot", "distance": 0}, "distance: must be greater than 0"),
                ("throw", {"fixture": "acme/spot", "distance": 10, "angle": 0}, "angle: must be greater than 0"),
                ("patch_add", {"plan": "x", "fixture": "acme/spot", "mode": "16ch", "address": 513},
                 "address: must be at most 512")):
            with self.subTest(tool=tool, args=args):
                self.assertIn(verwacht, self.fout(tool, **args))

    def test_patchplan_van_begin_tot_export(self):
        self.ok("patch_new", plan="Hall A")
        self.assertEqual(self.ok("plans")["plans"], [{"name": "Hall A", "fixtures": 0, "universes": 0}])
        uit = self.ok("patch_add", plan="Hall A", fixture="acme/spot", mode="16ch", count=3,
                      position=[0, -2, 6], step=[1.5, 0, 0])
        self.assertEqual(len(uit["added"]), 3)
        entries = uit["plan"]["universes"][0]["entries"]
        self.assertEqual([e["address"] for e in entries], [1, 17, 33])
        self.assertEqual([e["position"] for e in entries], [[0, -2, 6], [1.5, -2, 6], [3, -2, 6]])
        self.assertEqual(uit["plan"]["warnings"], [])

        # Een positie wissen: de MVR-export meldt het meteen, en weer zetten haalt de melding weg.
        uit = self.ok("patch_pos", plan="Hall A", universe=1, address=17, position=None)
        self.assertEqual(len(uit["plan"]["warnings"]), 1)
        self.assertIn("fixtures have no position", uit["plan"]["warnings"][0])
        self.assertEqual(self.ok("patch_pos", plan="Hall A", universe=1, address=17,
                                 position=[1.5, -2, 6])["plan"]["warnings"], [])

        uit = self.ok("patch_move", plan="Hall A", universe=1, address=33, new_address=101, new_universe=2)
        self.assertEqual([u["universe"] for u in uit["plan"]["universes"]], [1, 2])
        self.assertEqual([(u["used"], [e["end"] for e in u["entries"]]) for u in uit["plan"]["universes"]],
                         [(32, [16, 32]), (16, [116])])
        uit = self.ok("patch_remove", plan="Hall A", universe=1, address=1)
        self.assertEqual(sum(len(u["entries"]) for u in uit["plan"]["universes"]), 2)
        self.assertEqual(self.ok("patch_show", plan="Hall A")["name"], "Hall A")

        mvr = self.ok("export", plan="Hall A", console="mvr")
        self.assertEqual(Path(mvr["file"]), (self.map / "Hall A.mvr").resolve())
        self.assertEqual(mvr["fixtures"], 2)
        # Sinds 13 okt 2026: de OFL-fixtures krijgen een GDTF uit de OFL-data, dus geen without_gdtf meer.
        self.assertEqual((len(mvr["created"]), mvr["without_gdtf"], mvr["warnings"]), (1, [], []))
        self.assertTrue(mvr["created"][0].endswith("@showtools-ofl.gdtf"), mvr["created"])
        with zipfile.ZipFile(mvr["file"]) as z:
            xml = z.read("GeneralSceneDescription.xml").decode("utf-8")
            self.assertIn(mvr["created"][0], z.namelist())
        self.assertEqual(xml.count("<Matrix>"), 2)
        self.assertEqual(xml.count(f"<GDTFSpec>{mvr['created'][0]}</GDTFSpec>"), 2)
        ma2 = self.ok("export", plan="Hall A", console="ma2", first_id=101)
        self.assertEqual(Path(ma2["file"]), (self.map / "Hall A-ma2.csv").resolve())
        self.assertIn("Assign Dmx 1.17 At Fixture 101", ma2["content"])
        self.assertIn("Assign Dmx 2.101 At Fixture 102", ma2["content"])
        self.assertEqual((self.map / "Hall A-ma2.csv").read_bytes().decode("utf-8"), ma2["content"])

    def test_een_mislukte_patch_laat_het_plan_heel(self):
        self.ok("patch_new", plan="P")
        self.ok("patch_add", plan="P", fixture="acme/spot", mode="16ch")
        voor = (self.map / "P.json").read_bytes()
        self.assertIn("overlap", self.fout("patch_add", plan="P", fixture="acme/par", mode="8ch", address=10))
        self.assertIn("several fixtures match", self.fout("patch_add", plan="P", fixture="Par", mode="8ch"))
        self.assertIn("a step without a position", self.fout("patch_add", plan="P", fixture="acme/spot", mode="16ch", step=[1, 0, 0]))
        self.assertEqual((self.map / "P.json").read_bytes(), voor)

    def test_plannen_blijven_in_hun_map(self):
        for naam in ("../buiten", "/tmp/buiten", "", "a/b", ".verborgen"):
            with self.subTest(naam=naam):
                self.assertTrue(self.roep("patch_new", plan=naam)["isError"])
        self.assertEqual(list(self.map.parent.glob("buiten*")), [])
        self.assertIn("plan 'Nergens' does not exist", self.fout("patch_show", plan="Nergens"))
        self.ok("patch_new", plan="Dubbel")
        self.assertIn("plan 'Dubbel' already exists", self.fout("patch_new", plan="Dubbel"))
        self.assertIn("console: choose from mvr, ma2, hog, csv, not 'grandma5'",
                      self.fout("export", plan="Dubbel", console="grandma5"))

    def test_een_kapot_plan_geeft_een_reden(self):
        # Een planbestand met een verkeerde vorm gaf een interne fout zonder reden, en stond wel in
        # de lijst van `plans`.
        self.map.mkdir(parents=True, exist_ok=True)
        (self.map / "Kapot.json").write_text('{"universes": {"1": [{"fixture": "acme/spot"}]}}', encoding="utf-8")
        self.assertIn("invalid patch plan", self.fout("patch_show", plan="Kapot"))
        self.assertIn("invalid patch plan", self.fout("patch_remove", plan="Kapot", universe=1, address=1))
        self.assertIn("invalid patch plan", self.fout("export", plan="Kapot", console="mvr"))
        self.assertEqual(self.ok("plans")["plans"], [])

    def test_een_grote_patchsheet_alleen_als_bestand(self):
        self.ok("patch_new", plan="Groot")
        self.ok("patch_add", plan="Groot", fixture="acme/par", mode="8ch", count=4)
        with mock.patch.object(mcpserver, "MAX_INHOUD", 10):
            uit = self.ok("export", plan="Groot", console="csv")
        self.assertNotIn("content", uit)
        self.assertTrue(Path(uit["file"]).is_file())


class TestStdio(_Basis):
    def _sessie(self, invoer: bytes) -> list:
        uit = io.BytesIO()
        self.assertEqual(mcpserver.serve_stdio(self.map, io.BytesIO(invoer), uit), 0)
        regels = uit.getvalue().split(b"\n")
        self.assertEqual(regels[-1], b"")  # elk bericht eindigt op een regeleinde
        return [json.loads(r) for r in regels[:-1]]

    @staticmethod
    def _regel(bericht) -> bytes:
        return json.dumps(bericht).encode("utf-8") + b"\n"

    def test_een_bericht_per_regel_en_stoppen_bij_eof(self):
        invoer = b"".join(self._regel(b) for b in (
            {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": MODERN_META}},
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
            {"jsonrpc": "2.0", "id": "twee", "method": "tools/call",
             "params": {"_meta": MODERN_META, "name": "search", "arguments": {"query": "spot"}}},
        )) + b"\n  \n{kapot\n"
        antwoorden = self._sessie(invoer)
        self.assertEqual([a.get("id") for a in antwoorden], [1, "twee", None])
        self.assertEqual(antwoorden[1]["result"]["structuredContent"]["total"], 1)
        self.assertEqual(antwoorden[2]["error"]["code"], -32700)

    def test_een_te_lange_regel_wordt_overgeslagen(self):
        with mock.patch.object(mcpserver, "MAX_REGEL", 100):
            antwoorden = self._sessie(b'{"x": "' + b"a" * 500 + b'"}\n'
                                      + self._regel({"jsonrpc": "2.0", "id": 7, "method": "ping"}))
        self.assertEqual(antwoorden[0]["error"]["code"], -32600)
        self.assertEqual(antwoorden[1], {"jsonrpc": "2.0", "id": 7, "result": {}})

    def test_een_verdwaalde_print_komt_niet_op_stdout(self):
        echt = mcpserver.search

        def praat(*a, **k):
            print("ik hoor hier niet")
            return echt(*a, **k)

        with mock.patch.object(mcpserver, "search", praat), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            antwoorden = self._sessie(self._regel({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "_meta": MODERN_META, "name": "search", "arguments": {}}}))
        self.assertEqual(len(antwoorden), 1)
        self.assertIn("ik hoor hier niet", err.getvalue())

    def test_echt_proces_via_de_cli(self):
        # Zoals een client hem start: python3 showtools.py mcp --plans <map>; stdin dicht = stoppen.
        verzoek = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                              "clientInfo": {"name": "t", "version": "0"}}}
        p = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "mcp", "--plans", str(self.map)],
                           input=self._regel(verzoek), capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        regels = p.stdout.splitlines()
        self.assertEqual(len(regels), 1)
        self.assertEqual(json.loads(regels[0])["result"]["serverInfo"]["version"], VERSIE)

    def _mcp_zonder_plans(self, werkmap: Path, *aanroepen: dict) -> list:
        """`showtools.py mcp` zonder --plans in `werkmap`; de structuredContent van elke tools/call."""
        invoer = b"".join(self._regel({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                                       "params": {"_meta": MODERN_META, **a}})
                          for i, a in enumerate(aanroepen, 1))
        p = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "mcp"], cwd=werkmap,
                           input=invoer, capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        return [json.loads(r)["result"]["structuredContent"] for r in p.stdout.splitlines()]

    def test_zonder_plans_de_oude_map_als_alleen_die_er_is(self):
        # Regel 11: een opstelling met alleen ./plannen blijft werken.
        werkmap = Path(tempfile.mkdtemp(dir=self.tmp))
        (werkmap / "plannen").mkdir()
        (werkmap / "plannen" / "Oud.json").write_text('{"name": "Oud", "universes": {}}', encoding="utf-8")
        uit = self._mcp_zonder_plans(werkmap, {"name": "plans", "arguments": {}})[0]
        self.assertEqual(uit["plans"], [{"name": "Oud", "fixtures": 0, "universes": 0}])
        self.assertEqual(Path(uit["directory"]), (werkmap / "plannen").resolve())
        self.assertFalse((werkmap / "plans").exists())

    def test_zonder_plans_standaard_de_map_plans(self):
        werkmap = Path(tempfile.mkdtemp(dir=self.tmp))
        uit = self._mcp_zonder_plans(werkmap, {"name": "patch_new", "arguments": {"plan": "Nieuw"}},
                                     {"name": "plans", "arguments": {}})
        self.assertEqual(Path(uit[1]["directory"]), (werkmap / "plans").resolve())
        self.assertTrue((werkmap / "plans" / "Nieuw.json").is_file())
        self.assertFalse((werkmap / "plannen").exists())


class TestStandaardPlanmap(unittest.TestCase):
    """Regel 11: zonder --plans is de plannenmap `plans`; bestaat die niet en `plannen` wel, dan `plannen`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.basis = Path(tmp.name)

    def test_alleen_plans(self):
        (self.basis / "plans").mkdir()
        self.assertEqual(standaard_planmap(self.basis), self.basis / "plans")

    def test_alleen_plannen(self):
        (self.basis / "plannen").mkdir()
        self.assertEqual(standaard_planmap(self.basis), self.basis / "plannen")

    def test_geen_van_beide(self):
        self.assertEqual(standaard_planmap(self.basis), self.basis / "plans")
        self.assertEqual(list(self.basis.iterdir()), [])  # de map komt er pas bij het eerste plan

    def test_allebei_dan_plans(self):
        (self.basis / "plans").mkdir()
        (self.basis / "plannen").mkdir()
        self.assertEqual(standaard_planmap(self.basis), self.basis / "plans")

    def test_een_bestand_plannen_telt_niet(self):
        (self.basis / "plannen").write_text("", encoding="utf-8")
        self.assertEqual(standaard_planmap(self.basis), self.basis / "plans")

    def test_zonder_basis_de_werkmap(self):
        (self.basis / "plannen").mkdir()
        with mock.patch.object(Path, "cwd", return_value=self.basis):
            self.assertEqual(standaard_planmap(), self.basis / "plannen")


if __name__ == "__main__":
    unittest.main()
