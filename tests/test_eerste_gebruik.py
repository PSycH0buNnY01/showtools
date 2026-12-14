"""Eerste gebruik: wat een nieuwe gebruiker in het eerste uur raakt, zoals de gebruiksproef het vond.

Een lezer die het programma niet kende, volgde de README en liep hierop vast of werd de verkeerde
kant op gestuurd: een plan verplaatsen of verwijderen kon alleen in de web-UI, een tikfout in een
zoekopdracht gaf de tip om `fetch` te draaien, een bestand dat ontbrak gaf `[Errno 2]`, een
cue-sequence werd als patchplan behandeld (en `patch add` schreef erin), en `--count 0` of een
onbekende `--mode` deed niets en zei niets. Elke test hieronder legt het nieuwe gedrag vast.

Alleen de voorbeeldfixtures, dus gelijk met en zonder de OFL-set.

Draaien:  python3 -m unittest discover -s tests
"""
import contextlib
import csv
import errno
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import showtools  # noqa: E402
from lib import cues  # noqa: E402
from lib import mcpserver  # noqa: E402
from lib import patch as patchlib  # noqa: E402
from lib import photometry  # noqa: E402
from lib.library import find, lijkt_op, load_library, matches  # noqa: E402
from lib.plannen import PlanMap  # noqa: E402
from web import server  # noqa: E402

SPOT = "samples/generic-spot"   # modes 8ch (8) en 16ch (16), zoom 12–30°, geen lumen
PAR = "samples/generic-ledpar"  # modes 4ch en 8ch, vaste bundel van 25°


class MetPlan(unittest.TestCase):
    """Een map met een plan `plan.json`: drie spots in 16ch op universe 2, adres 101, 117 en 133."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.plan = self.tmp / "plan.json"
        self.cli("patch", "new", str(self.plan), "--name", "Club")
        r = self.cli("patch", "add", str(self.plan), SPOT, "16ch", "--count", "3", "--universe", "2",
                     "--address", "101", "--label", "Spot")
        self.assertEqual(r.returncode, 0, r.stderr)

    def cli(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), *args],
                              capture_output=True, encoding="utf-8", cwd=str(self.tmp))

    def adressen(self) -> dict:
        plan = json.loads(self.plan.read_text(encoding="utf-8"))
        return {u: sorted((e["label"], e["address"]) for e in entries) for u, entries in plan["universes"].items()}


class TestVerplaatsenEnVerwijderen(MetPlan):
    def test_move_naar_een_ander_adres(self):
        r = self.cli("patch", "move", str(self.plan), "2", "133", "201")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "moved: Spot 3 → universe 2, address 201-216"))
        self.assertEqual(self.adressen(), {"2": [("Spot 1", 101), ("Spot 2", 117), ("Spot 3", 201)]})

    def test_move_naar_een_andere_universe(self):
        r = self.cli("patch", "move", str(self.plan), "2", "117", "1", "--to-universe", "3")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "moved: Spot 2 → universe 3, address 1-16"))
        self.assertEqual(self.adressen(), {"2": [("Spot 1", 101), ("Spot 3", 133)], "3": [("Spot 2", 1)]})

    def test_move_op_een_bezet_adres_wordt_geweigerd_en_laat_het_plan_staan(self):
        voor = self.plan.read_bytes()
        r = self.cli("patch", "move", str(self.plan), "2", "133", "110")
        self.assertEqual(r.returncode, 1)
        self.assertIn("address overlap in universe 2", r.stderr)
        self.assertEqual(self.plan.read_bytes(), voor)

    def test_move_buiten_het_bereik_noemt_het_laatste_startadres(self):
        voor = self.plan.read_bytes()
        r = self.cli("patch", "move", str(self.plan), "2", "133", "500")
        self.assertEqual(r.returncode, 1)
        self.assertIn("address 500 + 16 channels runs past channel 512 of universe 2"
                      " (16 channels start at 497 at the latest)", r.stderr)
        self.assertEqual(self.plan.read_bytes(), voor)

    def test_move_en_remove_zonder_fixture_op_dat_adres(self):
        for commando in (("move", "2", "150", "1"), ("remove", "2", "150")):
            with self.subTest(commando=commando[0]):
                voor = self.plan.read_bytes()
                r = self.cli("patch", commando[0], str(self.plan), *commando[1:])
                self.assertEqual(r.returncode, 1)
                self.assertIn("no fixture at universe 2, address 150", r.stderr)
                self.assertEqual(self.plan.read_bytes(), voor)

    def test_remove_haalt_precies_die_fixture_weg(self):
        r = self.cli("patch", "remove", str(self.plan), "2", "117")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "removed: Spot 2 (universe 2, address 117-132)"))
        self.assertEqual(self.adressen(), {"2": [("Spot 1", 101), ("Spot 3", 133)]})

    def test_remove_van_de_laatste_fixture_ruimt_de_universe_op(self):
        for adres in ("101", "117", "133"):
            self.assertEqual(self.cli("patch", "remove", str(self.plan), "2", adres).returncode, 0)
        self.assertEqual(self.adressen(), {})


class TestMeldingenBijPatchAdd(MetPlan):
    def _geweigerd(self, *args) -> str:
        voor = self.plan.read_bytes()
        r = self.cli("patch", "add", str(self.plan), *args)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(self.plan.read_bytes(), voor, "een geweigerde opdracht mag het plan niet wijzigen")
        self.assertNotIn("Traceback", r.stderr)
        return r.stderr

    def test_count_nul_of_negatief_is_een_fout(self):
        for count in ("0", "-2"):
            with self.subTest(count=count):
                self.assertIn(f"count must be 1 or higher, not {count}", self._geweigerd(SPOT, "16ch", "--count", count))

    def test_count_nul_is_ook_in_de_bibliotheek_een_fout(self):
        plan = patchlib.new_plan("x")
        with self.assertRaisesRegex(ValueError, "count must be 1 or higher, not 0"):
            patchlib.add_fixture(plan, SPOT, "16ch", count=0)
        self.assertEqual(plan["universes"], {})

    def test_adres_nul_noemt_het_bereik(self):
        self.assertIn("address must be 1 to 497 for 16 channels, not 0", self._geweigerd(SPOT, "16ch", "--address", "0"))

    def test_adres_te_hoog_noemt_het_laatste_startadres(self):
        fout = self._geweigerd(SPOT, "16ch", "--address", "600")
        self.assertIn("error: address 600 + 16 channels runs past channel 512 of universe 1"
                      " (16 channels start at 497 at the latest)", fout)

    def test_een_reeks_die_over_de_rand_loopt_zegt_welke_fixture(self):
        # Vanaf 490 past de eerste (490-505); de tweede zou op 506 beginnen en tot 521 lopen.
        fout = self._geweigerd(SPOT, "16ch", "--address", "490", "--count", "3")
        self.assertIn("error: fixture 2 of 3: address 506 + 16 channels runs past channel 512 of universe 1", fout)

    def test_meer_dan_er_past_zegt_hoeveel_er_passen(self):
        # 512 / 16 = 32 spots in een lege universe; de universe is dus niet "vol".
        fout = self._geweigerd(SPOT, "16ch", "--universe", "5", "--count", "40")
        self.assertIn("universe 5 has room for only 32 of the 40 fixtures (16 channels each); nothing was added", fout)

    def test_volle_universe_zegt_dat_er_geen_blok_vrij_is(self):
        self.assertEqual(self.cli("patch", "add", str(self.plan), SPOT, "16ch", "--universe", "5", "--count", "32").returncode, 0)
        self.assertIn("universe 5 has no free block of 16 channels", self._geweigerd(SPOT, "16ch", "--universe", "5"))

    def test_onbekende_mode_noemt_ook_de_korte_namen(self):
        fout = self._geweigerd(SPOT, "12ch")
        self.assertIn("unknown mode '12ch' for", fout)
        self.assertIn("Options: 8-channel (8ch), 16-channel (16ch)", fout)


class TestEenKeyMoetPreciesKloppen(MetPlan):
    """'samples/generic-spo' bestaat niet. Het is een deel van precies één key, en werd die fixture."""

    BIJNA = "samples/generic-spo"
    TIP = "a key must be exact; keys that contain it: samples/generic-spot"

    def test_de_bibliotheek_vult_een_key_niet_aan(self):
        library = load_library()
        self.assertEqual(matches(library, self.BIJNA), [])
        self.assertIsNone(find(library, self.BIJNA))
        self.assertEqual(lijkt_op(library, self.BIJNA), self.TIP)
        self.assertEqual([fx.key for fx in matches(library, "SAMPLES/Generic-Spot")], [SPOT])   # hoofdletters tellen niet
        self.assertEqual(lijkt_op(library, "generic spo"), "")                                  # geen key: geen tip

    def test_een_naam_of_een_deel_ervan_vindt_nog_wel(self):
        library = load_library()
        self.assertEqual(find(library, "Generic Moving Head Spot 250").key, SPOT)
        self.assertEqual(find(library, "moving head spot 250").key, SPOT)

    def test_show_en_throw_noemen_de_key_die_bedoeld_kan_zijn(self):
        for commando in (("show", self.BIJNA), ("throw", self.BIJNA, "--distance", "5")):
            with self.subTest(commando=commando[0]):
                r = self.cli(*commando)
                self.assertEqual((r.returncode, r.stdout, r.stderr.strip()), (1, "", f"not found: {self.BIJNA} ({self.TIP})"))

    def test_patch_add_zet_geen_ander_apparaat_in_het_plan(self):
        voor = self.plan.read_bytes()
        r = self.cli("patch", "add", str(self.plan), self.BIJNA, "16ch", "--label", "Spot")
        self.assertEqual((r.returncode, r.stderr.strip()), (1, f"error: fixture not found: {self.BIJNA} ({self.TIP})"))
        self.assertEqual(self.plan.read_bytes(), voor)

    def test_de_mcp_server_ook_niet(self):
        with self.assertRaisesRegex(ValueError, "fixture not found: samples/generic-spo \\(a key must be exact"):
            mcpserver._een_fixture(self.BIJNA)
        self.assertEqual(mcpserver._een_fixture(SPOT).key, SPOT)


class TestShowEnSearch(MetPlan):
    def test_show_met_een_onbekende_mode_is_een_fout(self):
        r = self.cli("show", SPOT, "--mode", "12ch")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("unknown mode '12ch' for", r.stderr)
        self.assertIn("Options: 8-channel (8ch), 16-channel (16ch)", r.stderr)

    def test_een_naam_die_niets_vindt_wijst_naar_search(self):
        for commando in (("show", "generic-sopt"), ("throw", "generic-sopt", "--distance", "5")):
            with self.subTest(commando=commando[0]):
                r = self.cli(*commando)
                self.assertEqual((r.returncode, r.stderr.strip()),
                                 (1, "not found: generic-sopt (find the key with: showtools.py search <words>)"))

    def test_show_met_een_bestaande_mode_markeert_hem(self):
        for mode in ("16ch", "16-channel"):
            with self.subTest(mode=mode):
                r = self.cli("show", SPOT, "--mode", mode)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f"mode 16-channel [16ch] — 16 channels ← {mode}", r.stdout)

    def test_vaste_bundel_staat_er_als_een_hoek(self):
        self.assertEqual(showtools._bundel((25.0, 25.0)), "25°")
        self.assertEqual(showtools._bundel((7.0, 58.0)), "7–58°")
        self.assertEqual(showtools._bundel((12.5, 30.0)), "12.5–30°")
        r = self.cli("show", PAR)
        self.assertIn("beam        : 25°\n", r.stdout)
        r = self.cli("search", "generic led par")
        self.assertIn("beam 25°  modes:", r.stdout)
        r = self.cli("throw", PAR, "--distance", "5")
        self.assertIn(") — beam 25°, lumens unknown\n", r.stdout)
        r = self.cli("throw", SPOT, "--distance", "5")
        self.assertIn(") — zoom 12–30°, lumens unknown\n", r.stdout)

    def _search(self, *argv, ofl_aanwezig: bool) -> tuple:
        ofl = self.tmp / "ofl"
        if ofl_aanwezig:
            ofl.mkdir(exist_ok=True)
        uit = io.StringIO()
        with mock.patch.object(showtools, "DATA_DIRS", [ofl]), mock.patch.object(sys, "argv", ["showtools.py", "search", *argv]), \
                contextlib.redirect_stdout(uit):
            code = showtools.main()
        return code, uit.getvalue()

    def test_niets_gevonden_met_de_ofl_set_stuurt_niet_naar_fetch(self):
        code, uit = self._search("zzz-bestaat-niet", ofl_aanwezig=True)
        self.assertEqual((code, uit), (1, "no fixtures found\n"))

    def test_niets_gevonden_zonder_de_ofl_set_noemt_fetch(self):
        code, uit = self._search("zzz-bestaat-niet", ofl_aanwezig=False)
        self.assertEqual(code, 1)
        self.assertIn("no fixtures found in the example fixtures", uit)
        self.assertIn("showtools.py fetch", uit)

    def test_onbekende_categorie_noemt_de_categorieen(self):
        for aanwezig in (True, False):
            with self.subTest(ofl_aanwezig=aanwezig):
                code, uit = self._search("--category", "movinghead", ofl_aanwezig=aanwezig)
                self.assertEqual(code, 1)
                self.assertIn("no category contains 'movinghead'. The categories: ", uit)
                self.assertIn("Moving Head", uit)
                self.assertNotIn("fetch", uit)

    def test_een_deel_van_een_categorie_zonder_hoofdletters_vindt_wel(self):
        code, uit = self._search("--category", "moving", "generic", ofl_aanwezig=True)
        self.assertEqual(code, 0)
        self.assertIn("samples/generic-spot", uit)


class TestBestandenDieOntbreken(MetPlan):
    def test_plan_dat_ontbreekt_zegt_hoe_je_er_een_maakt(self):
        for commando in (("patch", "show", "nee.json"), ("patch", "add", "nee.json", SPOT, "16ch"),
                         ("patch", "remove", "nee.json", "1", "1")):
            with self.subTest(commando=commando[1]):
                r = self.cli(*commando)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr.strip(),
                                 "error: plan not found: nee.json (make one with: showtools.py patch new nee.json)")

    def test_ander_bestand_dat_ontbreekt_is_een_regel_zonder_errno(self):
        self.cli("export", "mvr", str(self.plan), "-o", "rig.mvr")
        gevallen = {
            ("cue", "gen", "nee.json", str(ROOT / "data" / "shows" / "example-show.json")): "error: file not found: nee.json",
            ("cue", "gen", str(self.plan), "nee-show.json"): "error: file not found: nee-show.json",
            ("cue", "show", "nee.json"): "error: file not found: nee.json",
            ("export", "mvr", "nee.json", "-o", "x.mvr"): "error: file not found: nee.json",
            ("import", "mvr", "nee.mvr", "-o", "x.json"): "error: file not found: nee.mvr",
        }
        for commando, verwacht in gevallen.items():
            with self.subTest(commando=" ".join(commando[:3])):
                r = self.cli(*commando)
                self.assertEqual((r.returncode, r.stderr.strip()), (1, verwacht))

    def test_doelmap_die_ontbreekt_wordt_bij_naam_genoemd(self):
        doel = self.tmp / "bestaat" / "niet"
        for commando in (("export", "mvr", str(self.plan), "-o", str(doel / "rig.mvr")),
                         ("export", "ma2", str(self.plan), "-o", str(doel / "rig.csv")),
                         ("patch", "csv", str(self.plan), "-o", str(doel / "patch.csv"))):
            with self.subTest(commando=" ".join(commando[:2])):
                r = self.cli(*commando)
                self.assertEqual((r.returncode, r.stderr.strip()), (1, f"error: the directory {doel} does not exist"))

    def test_een_plan_zonder_json_wijst_naar_het_bestand_dat_er_staat(self):
        r = self.cli("patch", "show", "plan")   # plan.json staat er wel
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "error: plan not found: plan. Did you mean plan.json?"))
        with self.assertRaisesRegex(Exception, "plan 'plan.json' does not exist \\(a plan goes by its name without .json: 'plan'\\)"):
            PlanMap(self.tmp).lees("plan.json")
        with self.assertRaisesRegex(Exception, "plan 'nee.json' does not exist$"):
            PlanMap(self.tmp).lees("nee.json")

    def test_een_bestand_dat_geen_tekst_is_is_geen_plan(self):
        self.assertEqual(self.cli("export", "mvr", str(self.plan), "-o", "rig.mvr").returncode, 0)
        r = self.cli("patch", "show", "rig.mvr")
        self.assertEqual((r.returncode, r.stderr.strip()),
                         (1, "error: rig.mvr: not a patch plan, and not a text file"
                             " (an MVR becomes a plan with: showtools.py import mvr)"))
        (self.tmp / "ruis.json").write_bytes(bytes([0xFF, 0xFE, 0x00, 0x87, 0x9C]))
        r = self.cli("patch", "show", "ruis.json")
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "error: ruis.json: not a patch plan, and not a text file"))

    def test_fout_laat_een_andere_fout_met_rust(self):
        self.assertEqual(showtools._fout(ValueError("x is wrong")), "x is wrong")
        self.assertEqual(showtools._fout(PermissionError(errno.EACCES, "Permission denied", "plan.json")),
                         "[Errno 13] Permission denied: 'plan.json'")


class TestCueSequenceIsGeenPlan(MetPlan):
    def setUp(self):
        super().setUp()
        self.seq = self.tmp / "cues.json"
        r = self.cli("cue", "gen", str(self.plan), str(ROOT / "data" / "shows" / "example-show.json"), "-o", str(self.seq))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_patch_commandos_weigeren_een_cue_sequence_en_schrijven_er_niet_in(self):
        voor = self.seq.read_bytes()
        for commando in (("patch", "show", str(self.seq)), ("patch", "add", str(self.seq), SPOT, "16ch"),
                         ("patch", "csv", str(self.seq)), ("export", "mvr", str(self.seq), "-o", "x.mvr")):
            with self.subTest(commando=" ".join(commando[:2])):
                r = self.cli(*commando)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("cues.json: this is a cue sequence, not a patch plan", r.stderr)
        self.assertEqual(self.seq.read_bytes(), voor)

    def test_de_plannenlijst_biedt_een_cue_sequence_niet_aan_als_plan(self):
        namen = [p["name"] for p in PlanMap(self.tmp).lijst()]
        self.assertEqual(namen, ["plan"])

    def test_een_plan_zonder_universes_blijft_een_leeg_plan(self):
        # Alleen een bestand dat cues heeft en geen universes is herkenbaar iets anders.
        leeg = self.tmp / "leeg.json"
        leeg.write_text('{"name": "Leeg"}', encoding="utf-8")
        self.assertEqual(patchlib.load_plan(leeg)["universes"], {})
        beide = self.tmp / "beide.json"
        beide.write_text('{"name": "Beide", "universes": {}, "cues": []}', encoding="utf-8")
        self.assertEqual(patchlib.load_plan(beide)["universes"], {})


class TestShowZonderSecties(MetPlan):
    def test_een_plan_op_de_plek_van_de_show_geeft_geen_lege_sequence(self):
        uit = self.tmp / "cues.json"
        r = self.cli("cue", "gen", str(self.plan), str(self.plan), "-o", str(uit))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("error: no sections in the show description", r.stderr)
        self.assertFalse(uit.exists())

    def test_een_show_met_een_lege_lijst_secties_ook_niet(self):
        show = self.tmp / "show.json"
        show.write_text('{"bpm": 120, "fps": 30, "sections": []}', encoding="utf-8")
        r = self.cli("cue", "gen", str(self.plan), str(show))
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("error: no sections in the show description", r.stderr)


class TestThrowZonderLumen(MetPlan):
    def test_de_bibliotheek_noemt_geen_vlag_van_de_opdrachtregel(self):
        # Dezelfde tekst gaat naar de web-UI en de MCP-server, waar `--lumen` niet bestaat.
        spot = find(load_library(), SPOT)
        assert spot is not None
        t = photometry.throw_tabel(spot, 9)
        self.assertEqual(t["lux_reason"], "no lumens in the data")

    def test_de_opdrachtregel_noemt_de_vlag_wel(self):
        r = self.cli("throw", SPOT, "--distance", "9")
        self.assertEqual(r.stdout.strip().splitlines()[-1], "lux: no lumens in the data; give the luminous flux with --lumen")

    def test_met_lumen_staat_de_rekenregel_in_de_regel(self):
        r = self.cli("throw", SPOT, "--distance", "9", "--lumen", "4000")
        self.assertEqual(r.stdout.strip().splitlines()[-1],
                         "lux: estimate for an even beam (lumens ÷ solid angle of the beam ÷ distance²), not a measurement")


class TestPoortBezet(unittest.TestCase):
    def test_bezette_poort_is_een_regel_en_exit_1(self):
        fout = io.StringIO()
        bezet = OSError(errno.EADDRINUSE, "Address already in use")
        with mock.patch.object(server, "_Server", side_effect=bezet), contextlib.redirect_stderr(fout), \
                contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as tmp:
            code = server.serve(port=8600, plannen=Path(tmp))
        self.assertEqual((code, fout.getvalue().strip()),
                         (1, "error: port 8600 is already in use; choose another with --port"))

    def test_een_andere_fout_bij_het_starten_blijft_zichtbaar(self):
        with mock.patch.object(server, "_Server", side_effect=PermissionError(errno.EACCES, "Permission denied")), \
                contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PermissionError):
                server.serve(port=80, plannen=Path(tmp))


class TestPoortBuitenBereik(unittest.TestCase):
    def test_een_poort_buiten_het_bereik_is_een_regel_en_exit_1(self):
        for poort in (-1, 70000):   # echt: bind() weigert ze met een OverflowError, en dat was een traceback
            fout = io.StringIO()
            with self.subTest(poort=poort), contextlib.redirect_stderr(fout), \
                    contextlib.redirect_stdout(io.StringIO()), tempfile.TemporaryDirectory() as tmp:
                code = server.serve(port=poort, plannen=Path(tmp))
                self.assertEqual((code, fout.getvalue().strip()),
                                 (1, f"error: port must be 1 to 65535 (or 0 for any free port), not {poort}"))

    def test_met_poort_0_staat_de_echte_poort_in_de_regel(self):
        class Nep:
            server_address = ("127.0.0.1", 54321)

            def serve_forever(self):
                raise KeyboardInterrupt

        uit = io.StringIO()
        with mock.patch.object(server, "_Server", return_value=Nep()), contextlib.redirect_stdout(uit), \
                tempfile.TemporaryDirectory() as tmp:
            code = server.serve(port=0, plannen=Path(tmp) / "nog-niet")
        self.assertEqual(code, 0)
        self.assertIn("showtools web UI: http://127.0.0.1:54321 ", uit.getvalue())
        self.assertIn("(not there yet: made when the first plan is saved)", uit.getvalue())


class TestTimecode(unittest.TestCase):
    def test_een_half_frame_gaat_altijd_omhoog(self):
        # 25 fps en maten van 2,5 s: 62,5 · 187,5 · 312,5 · 437,5 frames. Met round() werd dat :12, :13, :12, :13.
        self.assertEqual([cues.timecode(t, 25) for t in (2.5, 7.5, 12.5, 17.5)],
                         ["00:00:02:13", "00:00:07:13", "00:00:12:13", "00:00:17:13"])
        self.assertEqual(cues.timecode(1.875, 30), "00:00:01:26")   # 56,25 frames: naar beneden


class TestAndereFoutenVanEenNieuweGebruiker(MetPlan):
    """Een derde lezer probeerde andere fouten: de argumenten omgedraaid, een leeg bestand, een regeleinde in
    een label, een plannaam met .json, een mood met een tikfout, een sectienaam die een formule is."""

    def test_een_fixture_op_de_plek_van_het_plan_zegt_dat_het_plan_eerst_komt(self):
        r = self.cli("patch", "add", SPOT, "16ch", str(self.plan))
        self.assertEqual((r.returncode, r.stderr.strip()),
                         (1, f"error: plan not found: {SPOT}. That is a fixture: the plan file comes first,"
                             " as in 'showtools.py patch add <plan> …'"))

    def test_een_leeg_of_kapot_planbestand_wordt_bij_naam_genoemd(self):
        (self.tmp / "leeg.json").write_text("", encoding="utf-8")
        r = self.cli("patch", "show", "leeg.json")
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "error: leeg.json: the file is empty, not a patch plan"))
        (self.tmp / "kapot.json").write_text('{"universes": {', encoding="utf-8")
        r = self.cli("patch", "show", "kapot.json")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith("error: kapot.json: not a patch plan (not valid JSON: "), r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_een_label_met_een_regeleinde_wordt_geweigerd(self):
        voor = self.plan.read_bytes()
        r = self.cli("patch", "add", str(self.plan), SPOT, "16ch", "--label", "Regel1\nRegel2")
        self.assertEqual((r.returncode, r.stderr.strip()),
                         (1, "error: a label cannot contain a line break or another control character"))
        self.assertEqual(self.plan.read_bytes(), voor)

    def test_een_nieuw_plan_heeft_geen_extensie_in_zijn_naam(self):
        plannen = PlanMap(self.tmp / "plannen")
        with self.assertRaisesRegex(ValueError, r"a plan name has no extension: use 'nieuw' \(the file becomes nieuw\.json\)"):
            plannen.nieuw("nieuw.json")
        self.assertFalse((self.tmp / "plannen").exists())
        plannen.nieuw("nieuw")
        self.assertEqual([p.name for p in (self.tmp / "plannen").iterdir()], ["nieuw.json"])

    def test_een_onbekende_mood_is_een_fout_die_de_namen_noemt(self):
        show = self.tmp / "show.json"
        show.write_text(json.dumps({"bpm": 120, "sections": [{"name": "Drop", "bars": 2, "mood": "energic"}]}),
                        encoding="utf-8")
        r = self.cli("cue", "gen", str(self.plan), str(show), "-o", "c.json")
        self.assertEqual((r.returncode, r.stderr.strip()),
                         (1, 'error: section 1 (Drop): unknown mood "energic"; choose from calm, warm, energetic,'
                             ' cool, dark, festive'))
        self.assertFalse((self.tmp / "c.json").exists())

    def test_geen_mood_de_neutrale_en_een_oude_naam_blijven_werken(self):
        show = self.tmp / "show.json"
        for mood, wordt in ((None, "neutral"), ("neutral", "neutral"), ("kalm", "calm"), ("Calm", "calm")):
            sectie = {"name": "A", "bars": 1}
            if mood is not None:
                sectie["mood"] = mood
            show.write_text(json.dumps({"bpm": 120, "sections": [sectie]}), encoding="utf-8")
            with self.subTest(mood=mood):
                r = self.cli("cue", "gen", str(self.plan), str(show))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout)["sections"][0]["mood"], wordt)

    def test_een_sectienaam_wordt_in_de_cue_csv_geen_formule(self):
        show = self.tmp / "show.json"
        show.write_text(json.dumps({"bpm": 120, "sections": [{"name": "=SUM(1;2)", "bars": 1, "mood": "calm"}]}),
                        encoding="utf-8")
        self.assertEqual(self.cli("cue", "gen", str(self.plan), str(show), "-o", "c.json").returncode, 0)
        self.assertEqual(self.cli("cue", "csv", "c.json", "-o", "c.csv").returncode, 0)
        ruw = (self.tmp / "c.csv").read_bytes()
        self.assertNotIn(b"\r\r", ruw)
        rijen = list(csv.reader(io.StringIO(ruw.decode("utf-8"), newline="")))
        self.assertEqual({rij[3] for rij in rijen[1:]}, {"'=SUM(1;2)"})


class TestCsvRegeleinden(MetPlan):
    """De csv-module schrijft \\r\\n. In tekstmodus maakte Windows daar \\r\\r\\n van: wie het bestand
    inleest, ziet een lege rij tussen elke twee rijen. Gevonden doordat een test hierboven op Windows faalde."""

    def test_een_csv_bestand_heeft_op_elk_systeem_dezelfde_regeleinden(self):
        for naam, commando in (("patch.csv", ("patch", "csv", str(self.plan), "-o", "patch.csv")),
                               ("ma2.csv", ("export", "ma2", str(self.plan), "-o", "ma2.csv")),
                               ("hog.csv", ("export", "hog", str(self.plan), "-o", "hog.csv"))):
            with self.subTest(bestand=naam):
                self.assertEqual(self.cli(*commando).returncode, 0)
                ruw = (self.tmp / naam).read_bytes()
                self.assertNotIn(b"\r\r", ruw)
                self.assertEqual((ruw.count(b"\r\n"), ruw.count(b"\n")), (4, 4))   # de kop en drie spots

    def test_csv_naar_stdout_heeft_dezelfde_regeleinden_als_het_bestand(self):
        r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "patch", "csv", str(self.plan)],
                           capture_output=True, cwd=str(self.tmp))   # bytes, geen vertaling van regeleinden
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.cli("patch", "csv", str(self.plan), "-o", "patch.csv").returncode, 0)
        self.assertEqual(r.stdout, (self.tmp / "patch.csv").read_bytes())
        self.assertNotIn(b"\r\r", r.stdout)


class TestLezerStoptVroeg(MetPlan):
    def test_dichte_pijp_in_het_hoofdprogramma_geeft_exit_1_zonder_fout(self):
        with mock.patch.object(showtools, "main", side_effect=BrokenPipeError), \
                mock.patch.object(showtools.os, "dup2") as dup2:
            self.assertEqual(showtools._start(), 1)
        self.assertEqual(dup2.call_count, 1)

    def test_een_gewone_afloop_geeft_de_code_van_main_door(self):
        with mock.patch.object(showtools, "main", return_value=0):
            self.assertEqual(showtools._start(), 0)

    @unittest.skipUnless(os.name == "posix", "een pijp die de lezer sluit, gedraagt zich op Windows anders")
    def test_uitvoer_naar_een_lezer_die_na_een_regel_stopt_geeft_geen_traceback(self):
        # Genoeg uitvoer om de pijp (64 kB) een paar keer te vullen: het programma schrijft dus nog als de lezer stopt.
        self.assertEqual(self.cli("patch", "add", str(self.plan), SPOT, "16ch", "--count", "12").returncode, 0)
        seq = self.tmp / "cues.json"
        show = str(ROOT / "data" / "shows" / "example-show.json")
        self.assertEqual(self.cli("cue", "gen", str(self.plan), show, "-o", str(seq), "--per", "beat").returncode, 0)
        self.assertGreater(len(self.cli("cue", "csv", str(seq)).stdout), 300_000, "te weinig uitvoer om de pijp te vullen")
        p = subprocess.Popen([sys.executable, str(ROOT / "showtools.py"), "cue", "csv", str(seq)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(self.tmp))
        assert p.stdout is not None and p.stderr is not None
        eerste = p.stdout.readline()
        p.stdout.close()            # zoals `| head -1`
        fout = p.stderr.read().decode("utf-8", "replace")
        p.stderr.close()
        code = p.wait(timeout=30)
        self.assertTrue(eerste.startswith(b"cue,"), eerste)
        self.assertEqual((code, fout), (1, ""))


if __name__ == "__main__":
    unittest.main()
