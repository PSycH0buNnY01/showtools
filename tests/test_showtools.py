"""Unit tests (stdlib unittest — geen dependencies).

Draaien:  python3 -m unittest discover -s tests -v
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.library import load_library, find, RESERVED, _parse_fixture
from lib.search import search
from lib import patch as patchlib
from lib import cues as cuelib

OFL_DIR = Path(__file__).resolve().parent / "ofl_fixtures"


def _real(rel: str):
    """Laad een meegeleverde ECHTE OFL-fixture (map = fabrikant)."""
    path = OFL_DIR / rel
    return _parse_fixture(path, path.parent.name)


class TestLibrary(unittest.TestCase):
    def setUp(self):
        self.lib = load_library()

    def test_samples_geladen(self):
        self.assertGreaterEqual(len(self.lib), 6)

    def test_find_op_key_en_naam(self):
        self.assertIsNotNone(find(self.lib, "samples/generic-spot"))
        self.assertIsNotNone(find(self.lib, "Generic Dimmer Pack 6ch"))

    def test_mode_footprint(self):
        fx = find(self.lib, "samples/generic-spot")
        self.assertEqual(fx.mode("16ch").footprint, 16)
        self.assertEqual(fx.mode("8-channel").footprint, 8)

    def test_voorbeeldfixtures_zeggen_in_het_engels_dat_ze_geen_echt_product_zijn(self):
        bestanden = sorted((ROOT / "data" / "samples").glob("*.json"))
        self.assertEqual(len(bestanden), 6)
        for pad in bestanden:
            with self.subTest(pad.name):
                comment = json.loads(pad.read_text(encoding="utf-8"))["comment"]
                verwacht = "Example fixture (not a real product)"
                if pad.name == "generic-spot.json":
                    verwacht += " — run fetch for the real OFL data set"
                self.assertEqual(comment, verwacht)


class TestKapotBestandInDeBibliotheek(unittest.TestCase):
    """Eén onleesbaar fixturebestand liet elk commando vallen.

    `_parse_fixture` ving alleen JSONDecodeError en OSError, en nam aan dat de JSON een object met
    een lijst modes is. Nu wordt zo'n bestand overgeslagen, zoals een kapot GDTF al werd.
    """

    KAPOT = {
        "latin1.json": '{"name": "Caf\xe9", "modes": []}'.encode("latin-1"),
        "getal.json": b"42",
        "lijst.json": b'[{"name": "x"}]',
        "modes-null.json": b'{"name": "x", "modes": null}',
        "mode-geen-object.json": b'{"name": "x", "modes": [1]}',
        "naam-getal.json": b'{"name": 5, "modes": []}',
        "physical-lijst.json": b'{"name": "x", "modes": [], "physical": [1]}',
        "categories-getal.json": b'{"name": "x", "modes": [], "categories": 3}',
    }

    def setUp(self):
        import lib.library as libmod
        self.libmod = libmod
        self._oud = libmod.DATA_DIRS
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        samples = Path(self._tmp.name) / "samples"
        samples.mkdir()
        (samples / "goed.json").write_text(json.dumps(
            {"name": "Goed", "categories": ["Dimmer"], "modes": [{"name": "1ch", "channels": ["Dimmer"]}]}),
            encoding="utf-8")
        for naam, inhoud in self.KAPOT.items():
            (samples / naam).write_bytes(inhoud)
        libmod.DATA_DIRS = [samples]

    def tearDown(self):
        self.libmod.DATA_DIRS = self._oud

    def test_alleen_het_goede_bestand_telt(self):
        lib = self.libmod.load_library()
        self.assertEqual([fx.key for fx in lib], ["samples/goed"])
        self.assertEqual([fx.key for fx in search(lib, "goed")], ["samples/goed"])


class TestSearch(unittest.TestCase):
    def setUp(self):
        self.lib = load_library()

    def test_filter_gewicht(self):
        hits = search(self.lib, max_weight=5)
        self.assertTrue(all(f.weight_kg <= 5 for f in hits))
        self.assertTrue(any("PAR" in f.name for f in hits))

    def test_filter_categorie(self):
        hits = search(self.lib, category="Moving Head")
        self.assertGreaterEqual(len(hits), 2)

    def test_filter_kanalen(self):
        hits = search(self.lib, max_channels=2)
        for f in hits:
            self.assertLessEqual(min(m.footprint for m in f.modes), 2)


class TestPatch(unittest.TestCase):
    def setUp(self):
        self.lib = load_library()
        self.plan = patchlib.new_plan("test")

    def test_auto_adressen_zijn_aaneengesloten(self):
        patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", count=3, library=self.lib)
        adressen = [e["address"] for e in self.plan["universes"]["1"]]
        self.assertEqual(adressen, [1, 17, 33])

    def test_gat_wordt_opgevuld(self):
        patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", address=1, library=self.lib)
        patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", address=101, library=self.lib)
        added = patchlib.add_fixture(self.plan, "samples/generic-ledpar", "8ch", library=self.lib)
        self.assertEqual(added[0]["address"], 17)  # in het gat tussen 16 en 101

    def test_overlap_wordt_geweigerd(self):
        patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", address=1, library=self.lib)
        with self.assertRaises(ValueError):
            patchlib.add_fixture(self.plan, "samples/generic-ledpar", "8ch", address=10, library=self.lib)

    def test_universe_vol(self):
        patchlib.add_fixture(self.plan, "samples/generic-dimmer", "6ch", count=85, library=self.lib)
        with self.assertRaises(ValueError):
            patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", library=self.lib)

    def test_csv_en_summary(self):
        patchlib.add_fixture(self.plan, "samples/generic-wash-rgbw", "basic", count=2, library=self.lib)
        csv_out = patchlib.to_csv(self.plan)
        self.assertIn("universe,address,end,label", csv_out.splitlines()[0])
        self.assertEqual(len(csv_out.strip().splitlines()), 3)
        self.assertIn("Universe 1", patchlib.plan_summary(self.plan))

    def test_plan_opslaan_en_laden(self):
        patchlib.add_fixture(self.plan, "samples/generic-strobe", "3ch", library=self.lib)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "plan.json"
            patchlib.save_plan(self.plan, p)
            geladen = patchlib.load_plan(p)
            self.assertEqual(geladen, self.plan)
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["name"], "test")


class TestRealOFL(unittest.TestCase):
    """Regressietests op ECHTE OFL-fixtures (de footprint-resolutie).

    Dekt de drie structuren die de oude naïeve parser fout deed:
    matrix-inserts, null-slots en verwijzingen naar availableChannels.
    """

    def test_matrix_insert_pixelkeys(self):
        # adb/alc4: matrix met pixelKeys [[["4","3","2","1"]]] = 4 pixels.
        fx = _real("adb/alc4.json")
        fp = {m.short_name: m.footprint for m in fx.modes}
        # 5 templateChannels × 4 pixels = 20 (oude parser gaf 1).
        self.assertEqual(fp["matrix-lin"], 20)
        self.assertEqual(fp["matrix-presets"], 20)
        # 1 losse kanaal ("Master") + 20 matrixkanalen = 21.
        self.assertEqual(fp["ext-lin"], 21)
        # Niet-matrix modes blijven ongewijzigd.
        self.assertEqual(fp["std-lin"], 5)

    def test_matrix_pixelkey_substitutie(self):
        # $pixelKey moet vervangen zijn door de echte pixelsleutels (4,3,2,1).
        fx = _real("adb/alc4.json")
        chans = fx.mode("matrix-lin").channels
        self.assertEqual(len(chans), 20)
        self.assertIn("Dimmer 4", chans)
        self.assertIn("Blue 1", chans)
        self.assertTrue(all("$pixelKey" not in c for c in chans))

    def test_matrix_pixelcount_en_groepen(self):
        # american-dj/mega-bar-rgba: pixelCount [8,1,1], array- en groep-inserts.
        fx = _real("american-dj/mega-bar-rgba.json")
        fp = {m.short_name: m.footprint for m in fx.modes}
        self.assertEqual(fp["10ch"], 10)  # Halves: 2 groepen × 4 + 2
        self.assertEqual(fp["18ch"], 18)  # Fourths: 4 groepen × 4 + 2
        self.assertEqual(fp["34ch"], 34)  # Eighths: 8 pixels × 4 + 2

    def test_each_pixel_group(self):
        # chauvet-dj/megastrobe-fx12: eachPixelGroup over 6 pixelgroepen.
        fx = _real("chauvet-dj/megastrobe-fx12.json")
        fp = {m.short_name: m.footprint for m in fx.modes}
        self.assertEqual(fp["8ch"], 8)   # 6 groepen × 1 + 2 vaste kanalen
        self.assertEqual(fp["2ch"], 2)   # geen matrix, ongewijzigd

    def test_null_slot_telt_mee(self):
        # 5star-systems/spica-250m: null-slots = gereserveerde DMX-adressen.
        fx = _real("5star-systems/spica-250m.json")
        fp = {m.short_name: m.footprint for m in fx.modes}
        self.assertEqual(fp["16bit"], 16)  # incl. 2 gereserveerde slots
        self.assertEqual(fp["8bit"], 14)   # incl. 2 gereserveerde slots
        labels = fx.mode("16bit").channel_labels()
        self.assertEqual(labels.count(RESERVED), 2)
        # Kanaal ná een null-slot behoudt zijn positie (geen adresverschuiving).
        self.assertIsNone(fx.mode("16bit").channels[7])
        self.assertEqual(fx.mode("16bit").channels[8], "Prism")

    def test_patchplan_reserveert_volledige_matrix_footprint(self):
        # Kern van de footprint-bug: de planner mag geen adressen laten botsen.
        lib = [_real("adb/alc4.json")]
        plan = patchlib.new_plan("regressie")
        patchlib.add_fixture(plan, "adb/alc4", "matrix-lin", count=2, library=lib)
        entries = sorted(plan["universes"]["1"], key=lambda e: e["address"])
        self.assertEqual([e["address"] for e in entries], [1, 21])
        self.assertEqual(entries[0]["footprint"], 20)
        # Geen overlap tussen de twee blokken (1-20 en 21-40).
        self.assertEqual(patchlib.overlaps(plan["universes"]["1"]), [])


class TestCues(unittest.TestCase):
    """Lichtpatroon-generator + show-control-sync (lib/cues.py)."""

    def setUp(self):
        self.lib = load_library()
        # Klein patchplan: een movinghead-spot en twee LED-pars.
        self.plan = patchlib.new_plan("cue-test")
        patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", library=self.lib)
        patchlib.add_fixture(self.plan, "samples/generic-ledpar", "8ch", count=2, library=self.lib)
        self.show = {
            "name": "Testshow", "bpm": 120, "fps": 30, "beats_per_bar": 4,
            "sections": [
                {"name": "A", "bars": 1, "mood": "calm"},
                {"name": "B", "bars": 1, "mood": "energetic"},
            ],
        }

    def test_channel_role_classificatie(self):
        self.assertEqual(cuelib.channel_role("Pan"), "pan")
        self.assertEqual(cuelib.channel_role("Tilt"), "tilt")
        self.assertEqual(cuelib.channel_role("Dimmer"), "dimmer")
        self.assertEqual(cuelib.channel_role("Red"), "red")
        self.assertEqual(cuelib.channel_role("Shutter / Strobe"), "strobe")
        # Fijn-kanalen en snelheids-/onbekende kanalen worden niet gestuurd.
        self.assertIsNone(cuelib.channel_role("Red fine"))
        self.assertIsNone(cuelib.channel_role("Pan/Tilt Speed"))
        self.assertIsNone(cuelib.channel_role("Gobo Wheel"))
        self.assertIsNone(cuelib.channel_role(None))

    def test_deterministisch(self):
        a = cuelib.generate(self.plan, self.show, library=self.lib)
        b = cuelib.generate(self.plan, self.show, library=self.lib)
        self.assertEqual(a, b)

    def test_cue_aantal_en_duur(self):
        # 2 secties × 1 maat × 4 tellen = 8 tellen; per maat → 2 cues.
        seq = cuelib.generate(self.plan, self.show, per="bar", library=self.lib)
        self.assertEqual(len(seq["cues"]), 2)
        self.assertAlmostEqual(seq["duration_s"], 8 * 0.5)  # 8 tellen × 0,5s
        # Per tel → 8 cues.
        seq_beat = cuelib.generate(self.plan, self.show, per="beat", library=self.lib)
        self.assertEqual(len(seq_beat["cues"]), 8)

    def test_kanaal_offsets_kloppen(self):
        # generic-spot 16ch op adres 1: Pan=1, Tilt=3, Dimmer=5, Strobe=7.
        seq = cuelib.generate(self.plan, self.show, per="bar", library=self.lib)
        lvl = seq["cues"][0]["levels"]["1"]
        self.assertIn("1", lvl)   # Pan
        self.assertIn("3", lvl)   # Tilt
        self.assertIn("5", lvl)   # Dimmer
        self.assertIn("7", lvl)   # Shutter/Strobe
        # Fijn-kanaal (adres 2 = Pan fine) blijft ongestuurd.
        self.assertNotIn("2", lvl)
        # Dimmer krijgt de moods-intensiteit (calm = 90).
        self.assertEqual(lvl["5"], cuelib.MOODS["calm"].intensity)

    def test_adressen_binnen_footprint(self):
        seq = cuelib.generate(self.plan, self.show, library=self.lib)
        fixtures = cuelib.resolve_fixtures(self.plan, self.lib)
        toegestaan = set()
        for pf in fixtures:
            for off in range(pf.footprint):
                toegestaan.add((pf.universe, pf.address + off))
        for c in seq["cues"]:
            for uni, chans in c["levels"].items():
                for addr, val in chans.items():
                    self.assertIn((uni, int(addr)), toegestaan)
                    self.assertTrue(0 <= val <= 255)

    def test_timecode(self):
        self.assertEqual(cuelib.timecode(0, 30), "00:00:00:00")
        self.assertEqual(cuelib.timecode(1.5, 30), "00:00:01:15")
        self.assertEqual(cuelib.timecode(61, 25), "00:01:01:00")

    def test_csv_export(self):
        seq = cuelib.generate(self.plan, self.show, library=self.lib)
        csv_out = cuelib.to_csv(seq)
        eerste = csv_out.splitlines()[0]
        self.assertEqual(eerste, "cue,t_seconds,timecode,section,universe,address,value")
        # Minstens de kop + alle actieve kanalen van cue 1.
        actief = sum(len(v) for v in seq["cues"][0]["levels"].values())
        self.assertGreaterEqual(len(csv_out.strip().splitlines()) - 1, actief)

    def test_opslaan_en_laden(self):
        seq = cuelib.generate(self.plan, self.show, library=self.lib)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cues.json"
            cuelib.save_sequence(seq, p)
            self.assertEqual(cuelib.load_sequence(p), seq)

    def test_html_preview(self):
        seq = cuelib.generate(self.plan, self.show, library=self.lib)
        out = cuelib.to_html(seq, titel="Testshow")
        self.assertIn("<!DOCTYPE html>", out)
        self.assertIn("Testshow", out)
        self.assertIn("prefers-color-scheme:dark", out)  # dark/light-bewust
        self.assertIn("data-thema", out)
        self.assertEqual(out.count("<table"), out.count("</table>"))

    def test_onbekende_fixture_valt_terug_op_dimmer(self):
        plan = patchlib.new_plan("terugval")
        plan["universes"]["1"] = [
            {"label": "X", "fixture": "bestaat/niet", "mode": "?", "address": 10, "footprint": 4}
        ]
        seq = cuelib.generate(plan, self.show, library=self.lib)
        # Kanaal 0 (adres 10) wordt als dimmer gestuurd; rest ongestuurd.
        lvl = seq["cues"][0]["levels"]["1"]
        self.assertIn("10", lvl)
        self.assertEqual(set(lvl), {"10"})

    def test_key_die_er_niet_is_wordt_geen_andere_fixture(self):
        # 'samples/generic-spo' werd via find() de generic-spot, en kreeg diens
        # pan, tilt, dimmer en strobe (kanaal 1, 3, 5, 7). Een onbekende key valt terug op een dimmer.
        plan = patchlib.new_plan("geen gok")
        plan["universes"]["1"] = [
            {"label": "X", "fixture": "samples/generic-spo", "mode": "16ch", "address": 1, "footprint": 16}
        ]
        seq = cuelib.generate(plan, self.show, library=self.lib)
        self.assertEqual(set(seq["cues"][0]["levels"]["1"]), {"1"})


class TestNederlandseStemmingen(unittest.TestCase):
    """De stemmingen heten Engels (calm, warm, energetic, cool, dark, festive); de Nederlandse namen
    van daarvoor betekenen hetzelfde, en een sequence van voor de Engelse namen laadt en rendert."""

    PAREN = {"kalm": "calm", "warm": "warm", "energiek": "energetic", "koel": "cool", "donker": "dark",
             "feestelijk": "festive"}

    def setUp(self):
        self.lib = load_library()
        self.plan = patchlib.new_plan("stemmingen")
        patchlib.add_fixture(self.plan, "samples/generic-spot", "16ch", library=self.lib)
        patchlib.add_fixture(self.plan, "samples/generic-ledpar", "8ch", count=2, library=self.lib)

    def _show(self, moods):
        return {"name": "Friday show", "bpm": 128, "sections": [
            {"name": f"S{i}", "bars": 2, "mood": m} for i, m in enumerate(moods)]}

    def test_elke_nederlandse_naam_is_de_engelse(self):
        for nl, en in self.PAREN.items():
            with self.subTest(nl=nl):
                self.assertIs(cuelib._mood(nl), cuelib.MOODS[en])
                self.assertIs(cuelib._mood(nl.upper() + " "), cuelib.MOODS[en])
        self.assertEqual(set(cuelib.MOODS), set(self.PAREN.values()))

    def test_een_show_met_nederlandse_stemmingen_geeft_dezelfde_sequence(self):
        nl = cuelib.generate(self.plan, self._show(list(self.PAREN)), per="beat", library=self.lib)
        en = cuelib.generate(self.plan, self._show(list(self.PAREN.values())), per="beat", library=self.lib)
        self.assertEqual(nl, en)
        self.assertEqual([s["mood"] for s in nl["sections"]], list(self.PAREN.values()))

    def test_geen_stemming_is_de_neutrale_en_een_onbekende_is_een_fout(self):
        seq = cuelib.generate(self.plan, self._show([None]), library=self.lib)
        self.assertEqual(seq["sections"][0]["mood"], "neutral")
        # Een onbekende naam werd stil de neutrale stemming: een tikfout gaf een andere show zonder melding.
        with self.assertRaisesRegex(ValueError, 'section 1 \\(S0\\): unknown mood "onbekend"; choose from calm, warm'):
            cuelib.generate(self.plan, self._show(["onbekend"]), library=self.lib)

    def test_een_oude_sequence_laadt_en_rendert(self):
        # Zo schreef `cue gen` een sequence voor de Engelse namen: de Nederlandse in sections en cues.
        seq = cuelib.generate(self.plan, self._show(list(self.PAREN.values()) + [None]), library=self.lib)
        terug = {en: nl for nl, en in self.PAREN.items()}
        terug["neutral"] = "neutraal"
        oud = json.loads(json.dumps(seq))
        for deel in oud["sections"] + oud["cues"]:
            deel["mood"] = terug[deel["mood"]]
        with tempfile.TemporaryDirectory() as td:
            pad = Path(td) / "oud.json"
            pad.write_text(json.dumps(oud), encoding="utf-8")
            geladen = cuelib.load_sequence(pad)
            for sub in ("show", "csv"):
                r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "cue", sub, str(pad)],
                                   capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(geladen, oud)
        self.assertIn("[kalm]", cuelib.sequence_summary(geladen))
        self.assertEqual(cuelib.to_csv(geladen), cuelib.to_csv(seq))
        # Dezelfde kleuren per sectie als bij de Engelse namen.
        kleur = lambda html: re.findall(r"background:(#[0-9a-f]{6})", html)  # noqa: E731
        self.assertEqual(kleur(cuelib.to_html(geladen)), kleur(cuelib.to_html(seq)))
        self.assertIn("#3a6ea5", kleur(cuelib.to_html(geladen)))

    def test_het_voorbeeld_in_data_shows(self):
        voorbeeld = ROOT / "data" / "shows" / "example-show.json"
        show = json.loads(voorbeeld.read_text(encoding="utf-8"))
        self.assertTrue(all(s["mood"] in cuelib.MOODS for s in show["sections"]), show)
        with tempfile.TemporaryDirectory() as td:
            plan = Path(td) / "plan.json"
            patchlib.save_plan(self.plan, plan)
            r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "cue", "gen", str(plan), str(voorbeeld)],
                               capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([s["mood"] for s in json.loads(r.stdout)["sections"]],
                         ["calm", "warm", "energetic", "cool", "festive"])


class TestCuesLezenDeOflCapabilities(unittest.TestCase):
    """channel_role() las alleen de kanaalnaam.

    Zo ging bij de Spica 250M de sluiter dicht in de rustige stemmingen (strobe 0 = 'Closed' in de
    OFL-data), en kregen bij de Auro Spot 100 'Dimmer Curve' (Maintenance) en 'Pan/Tilt Macro'
    (Effect) dimmer- en panwaarden. Waar de OFL-data zegt wat een kanaal doet, telt dat nu.
    """

    SHOW = {"bpm": 120, "fps": 30, "beats_per_bar": 4, "sections": [
        {"name": "Rustig", "bars": 1, "mood": "calm"}, {"name": "Drop", "bars": 1, "mood": "energetic"}]}

    def _cues(self, fx, mode: str, show=None):
        plan = patchlib.new_plan("ofl")
        patchlib.add_fixture(plan, fx.key, mode, library=[fx])
        seq = cuelib.generate(plan, show or self.SHOW, per="section", library=[fx])
        kanalen = fx.mode(mode).channels
        return [c["levels"]["1"] for c in seq["cues"]], (lambda naam: str(kanalen.index(naam) + 1))

    def test_sluiter_open_in_rust_en_strobe_in_de_drop(self):
        # OFL-data van kanaal 'Shutter / Strobe': 0–31 Closed, 32–63 Open, 64–95 Strobe, …
        (rust, drop), nr = self._cues(_real("5star-systems/spica-250m.json"), "8bit")
        self.assertTrue(32 <= rust[nr("Shutter / Strobe")] <= 63, rust)
        self.assertTrue(64 <= drop[nr("Shutter / Strobe")] <= 95, drop)

    def test_onderhouds_en_macrokanalen_blijven_ongemoeid(self):
        (rust, drop), nr = self._cues(_real("cameo/auro-spot-100.json"), "22-channel")
        for levels in (rust, drop):
            self.assertNotIn(nr("Dimmer Curve"), levels)     # Maintenance: dimmercurve
            self.assertNotIn(nr("Pan/Tilt Macro"), levels)   # Effect: een macro
            self.assertIn(nr("Dimmer"), levels)
            self.assertIn(nr("Pan"), levels)
        self.assertTrue(0 <= rust[nr("Strobe Functions")] <= 5, rust)      # 0–5 Open, 6–10 Closed
        self.assertTrue(80 <= drop[nr("Strobe Functions")] <= 102, drop)   # 80–102 Strobe

    def test_een_waarde_blijft_binnen_het_bereik_van_de_rol(self):
        # 16-bit (een fijnkanaal): 0–51199 is Intensity, daarboven strobe; grof dus 0–199.
        with tempfile.TemporaryDirectory() as td:
            pad = Path(td) / "acme" / "mix.json"
            pad.parent.mkdir()
            pad.write_text(json.dumps({"name": "Mix", "availableChannels": {"Dimmer": {
                "fineChannelAliases": ["Dimmer fine"], "capabilities": [
                    {"dmxRange": [0, 51199], "type": "Intensity"},
                    {"dmxRange": [51200, 65535], "type": "ShutterStrobe", "shutterEffect": "Strobe"}]}},
                "modes": [{"name": "2ch", "channels": ["Dimmer", "Dimmer fine"]}]}), encoding="utf-8")
            show = {"bpm": 120, "fps": 30, "sections": [{"name": "Drop", "bars": 1, "mood": "energetic"}]}
            (drop,), nr = self._cues(_parse_fixture(pad, "acme"), "2ch", show)
        self.assertEqual(drop[nr("Dimmer")], 199)   # energetic = 255 (eerste stap, geen puls), geschaald naar 0–199


class TestShowEnSequenceInvoer(unittest.TestCase):
    """Een verkeerde show of sequence gaf een traceback, of stil iets anders.

    fps 0 gaf ZeroDivisionError, sections als tekst AttributeError, bpm 0 werd stil 120 BPM, fps 29.97
    stil 29, en `cue show <plan>` KeyError. Nu: één regel "error: …" met het veld, exit 1.
    """

    SECTIE = [{"name": "A", "bars": 1, "mood": "calm"}]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.plan = self.tmp / "plan.json"
        st = [sys.executable, str(ROOT / "showtools.py")]
        subprocess.run([*st, "patch", "new", str(self.plan)], capture_output=True, check=True)
        subprocess.run([*st, "patch", "add", str(self.plan), "samples/generic-spot", "16ch"],
                       capture_output=True, check=True)

    def _cue(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), "cue", *args],
                              capture_output=True, encoding="utf-8")

    def _gen(self, show) -> subprocess.CompletedProcess:
        pad = self.tmp / "show.json"
        pad.write_text(json.dumps(show), encoding="utf-8")
        return self._cue("gen", str(self.plan), str(pad))

    def test_verkeerde_show_geeft_een_regel_met_het_veld(self):
        gevallen = {
            "fps 0": ({"fps": 0, "sections": self.SECTIE}, "fps"),
            "fps 29.97": ({"fps": 29.97, "sections": self.SECTIE}, "fps"),
            "bpm 0": ({"bpm": 0, "sections": self.SECTIE}, "bpm"),
            "bpm tekst": ({"bpm": "snel", "sections": self.SECTIE}, "bpm"),
            "beats_per_bar 0": ({"beats_per_bar": 0, "sections": self.SECTIE}, "beats_per_bar"),
            "sections object": ({"sections": {"name": "A"}}, "sections"),
            "sections tekst": ({"sections": "intro"}, "sections"),
            "sectie geen object": ({"sections": ["intro"]}, "section 1"),
            "bars tekst": ({"sections": [{"name": "A", "bars": "acht"}]}, "bars"),
            "bars negatief": ({"sections": [{"name": "A", "bars": -2}]}, "bars"),
            "mood getal": ({"sections": [{"name": "A", "bars": 1, "mood": 5}]}, "mood"),
            "mood lijst": ({"sections": [{"name": "A", "bars": 1, "mood": ["calm"]}]}, "mood"),
            "show geen object": ([1, 2], "show"),
        }
        for naam, (show, veld) in gevallen.items():
            with self.subTest(naam):
                r = self._gen(show)
                self.assertEqual(r.returncode, 1, r.stdout[:200])
                self.assertNotIn("Traceback", r.stderr)
                self.assertTrue(r.stderr.startswith("error: "), r.stderr)
                self.assertIn(veld, r.stderr)

    def test_een_mood_die_geen_tekst_is_noemt_de_sectie_en_het_veld(self):
        r = self._gen({"sections": [{"name": "Intro", "bars": 1, "mood": "calm"},
                                    {"name": "Drop", "bars": 1, "mood": 5}]})
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertEqual(r.stderr, 'error: section 2 (Drop): mood must be text, such as "calm", not 5\n')

    def test_een_mood_null_blijft_de_neutrale_stemming(self):
        r = self._gen({"sections": [{"name": "A", "bars": 1, "mood": None}]})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["sections"][0]["mood"], "neutral")

    def test_een_goede_show_blijft_werken(self):
        r = self._gen({"fps": 30.0, "bpm": 128, "sections": self.SECTIE})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["fps"], 30)

    def test_cue_show_csv_en_html_met_een_plan(self):
        for sub in ("show", "csv", "html"):
            with self.subTest(sub):
                r = self._cue(sub, str(self.plan), *(["-o", str(self.tmp / "x.html")] if sub == "html" else []))
                self.assertEqual(r.returncode, 1, r.stdout[:200])
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("not a cue sequence", r.stderr)
        self.assertFalse((self.tmp / "x.html").exists())


class TestCliBestandsfouten(unittest.TestCase):
    """Een ontbrekend of kapot plan gaf een traceback.

    `export` deed het al goed (één regel "error: …", exit 1); `patch` en `cue` nu ook.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        (self.tmp / "kapot.json").write_text("{kapot", encoding="utf-8")
        (self.tmp / "lijst.json").write_text("[1, 2]", encoding="utf-8")
        (self.tmp / "show.json").write_text("{}", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def test_een_regel_fout_en_exit_1(self):
        weg = str(self.tmp / "weg.json")
        gevallen = [
            ["patch", "show", weg], ["patch", "csv", weg], ["patch", "pos", weg, "1", "1", "--clear"],
            ["patch", "add", weg, "samples/generic-spot", "16ch"],
            ["patch", "show", str(self.tmp / "kapot.json")], ["patch", "show", str(self.tmp / "lijst.json")],
            ["cue", "gen", weg, str(self.tmp / "show.json")], ["cue", "show", weg],
            ["cue", "show", str(self.tmp / "kapot.json")], ["cue", "csv", str(self.tmp / "lijst.json")],
        ]
        for args in gevallen:
            with self.subTest(args=args[:2] + [Path(args[2]).name]):
                r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), *args],
                                   capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertTrue(r.stderr.startswith("error: "), r.stderr)

    def test_load_plan_weigert_een_plan_dat_geen_object_is(self):
        with self.assertRaises(ValueError):
            patchlib.load_plan(self.tmp / "lijst.json")
        with self.assertRaises(ValueError):
            cuelib.load_sequence(self.tmp / "lijst.json")

    def test_een_plan_met_een_verkeerde_vorm_geeft_ook_een_regel(self):
        # Geldige JSON, maar universes is een lijst. Dat gaf in patch,
        # export en cue een AttributeError met traceback; nu weigert load_plan het met de reden.
        vorm = str(self.tmp / "vorm.json")
        Path(vorm).write_text('{"name": "x", "universes": []}', encoding="utf-8")
        gevallen = [["patch", "show", vorm], ["patch", "csv", vorm], ["patch", "pos", vorm, "1", "1", "--clear"],
                    ["patch", "add", vorm, "samples/generic-spot", "16ch"],
                    ["export", "ma2", vorm, "-o", str(self.tmp / "uit.csv")],
                    ["export", "mvr", vorm, "-o", str(self.tmp / "uit.mvr")],
                    ["cue", "gen", vorm, str(self.tmp / "show.json")]]
        for args in gevallen:
            with self.subTest(args=args[:2]):
                r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), *args],
                                   capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertIn("invalid patch plan", r.stderr)


class TestPatchNieuwOverschrijftNiet(unittest.TestCase):
    """`patch new` op een bestaand plan wiste het, met exit 0.

    De web-UI en de MCP-server weigeren dat al (lib/plannen.py); de CLI nu ook.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.plan = Path(self._tmp.name) / "zaal-a.json"

    def _cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "showtools.py"), *args],
                              capture_output=True, encoding="utf-8")

    def test_bestaand_plan_blijft_heel(self):
        self.assertEqual(self._cli("patch", "new", str(self.plan), "--name", "Zaal A").returncode, 0)
        self.assertEqual(self._cli("patch", "add", str(self.plan), "samples/generic-spot", "16ch",
                                   "--count", "4").returncode, 0)
        voor = self.plan.read_text(encoding="utf-8")
        r = self._cli("patch", "new", str(self.plan), "--name", "Zaal A")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stderr.startswith("error: "), r.stderr)
        self.assertIn("already exists", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(self.plan.read_text(encoding="utf-8"), voor)
        self.assertEqual(len(patchlib.load_plan(self.plan)["universes"]["1"]), 4)

    def test_nieuw_plan_maken_werkt_nog(self):
        r = self._cli("patch", "new", str(self.plan), "--name", "Zaal A")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(patchlib.load_plan(self.plan), {"name": "Zaal A", "universes": {}})


class TestPlanVoorbijKanaal512(unittest.TestCase):
    """Een regel van adres 505 met 16 kanalen (tot 520) kwam door controleer_plan.

    `patch add`, het verplaatsen en `import mvr` weigeren zo'n adres al; een plan van buiten of met
    de hand bewerkt ging zo de export in, en het dashboard tekende voorbij de balk.
    """

    def _plan(self, adres: int) -> dict:
        return {"name": "x", "universes": {"1": [{"label": "Spot 1", "fixture": "samples/generic-spot",
                                                 "mode": "16-channel", "address": adres, "footprint": 16}]}}

    def test_load_plan_weigert_met_de_plek(self):
        with tempfile.TemporaryDirectory() as td:
            pad = Path(td) / "voorbij.json"
            pad.write_text(json.dumps(self._plan(505)), encoding="utf-8")
            with self.assertRaises(ValueError) as fout:
                patchlib.load_plan(pad)
            self.assertIn("universe 1, entry 1", str(fout.exception))
            self.assertIn("520", str(fout.exception))
            r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "patch", "show", str(pad)],
                               capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("invalid patch plan", r.stderr)

    def test_tot_en_met_kanaal_512_mag(self):
        self.assertEqual(patchlib.controleer_plan(self._plan(497))["universes"]["1"][0]["address"], 497)


class TestPlanZonderLabel(unittest.TestCase):
    """controleer_plan liet een ontbrekend label toe, de rest van de code niet.

    `patch show`, `patch add` en `patch csv` gaven een KeyError met traceback, `export` "fout: 'label'",
    de web-UI een 500 en de MCP-server een interne fout. Zonder label geldt nu de key als label.
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.map = Path(self._tmp.name)
        self.pad = self.map / "zonder-label.json"
        self.pad.write_text(json.dumps({"name": "zonder label", "universes": {"1": [
            {"fixture": "samples/generic-spot", "mode": "16-channel", "address": 1, "footprint": 16},
            {"label": None, "fixture": "samples/generic-ledpar", "mode": "4-channel", "address": 17,
             "footprint": 4},
        ]}}), encoding="utf-8")

    def test_de_key_wordt_het_label(self):
        regels = patchlib.load_plan(self.pad)["universes"]["1"]
        self.assertEqual([e["label"] for e in regels], ["samples/generic-spot", "samples/generic-ledpar"])

    def test_cli_valt_niet_om(self):
        uit = str(self.map / "uit")
        for args in (["patch", "show", str(self.pad)], ["patch", "csv", str(self.pad)],
                     ["export", "ma2", str(self.pad), "-o", uit + ".csv"],
                     ["export", "mvr", str(self.pad), "-o", uit + ".mvr"],
                     ["patch", "add", str(self.pad), "samples/generic-ledpar", "4ch"]):
            with self.subTest(args=args[:2]):
                r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), *args],
                                   capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_web_ui_en_mcp_lezen_het_plan(self):
        from lib.plannen import PlanMap, weergave
        plan = PlanMap(self.map).lees("zonder-label")
        self.assertEqual(len(weergave("zonder-label", plan)["universes"][0]["entries"]), 2)


class TestOudeVlaggen(unittest.TestCase):
    """De Engelse vlaggen zijn de gedocumenteerde; elke Nederlandse naam van daarvoor blijft werken.

    Per paar: dezelfde Namespace voor het commando (dus hetzelfde gedrag), en de oude naam staat niet
    in --help. Een paar oude vlaggen draaien ook echt, van begin tot eind.
    """

    COMMANDOS = ("cmd_search", "cmd_show", "cmd_patch", "cmd_cue", "cmd_throw", "cmd_import",
                 "cmd_export", "cmd_fetch", "cmd_serve", "cmd_mcp")

    def _args(self, *argv) -> dict:
        """Wat main() aan het commando geeft, zonder het commando uit te voeren."""
        import showtools
        from unittest import mock
        gezien = []

        def vang(args):
            gezien.append(vars(args))
            return 0
        with mock.patch.multiple(showtools, **{naam: vang for naam in self.COMMANDOS}), \
                mock.patch.object(sys, "argv", ["showtools.py", *argv]):
            self.assertEqual(showtools.main(), 0)
        args = dict(gezien[0])
        args.pop("fn")
        return args

    PAREN = [
        (["patch", "add", "p.json", "spot", "16ch", "--position", "1", "2", "3"],
         ["patch", "add", "p.json", "spot", "16ch", "--positie", "1", "2", "3"]),
        (["patch", "add", "p.json", "spot", "16ch", "--count", "2", "--position", "0", "0", "6",
          "--step", "1.5", "0", "0"],
         ["patch", "add", "p.json", "spot", "16ch", "--count", "2", "--positie", "0", "0", "6",
          "--stap", "1.5", "0", "0"]),
        (["patch", "pos", "p.json", "1", "1", "--clear"], ["patch", "pos", "p.json", "1", "1", "--wis"]),
        (["cue", "html", "c.json", "--title", "Friday show"], ["cue", "html", "c.json", "--titel", "Friday show"]),
        (["throw", "spot", "--distance", "10"], ["throw", "spot", "--afstand", "10"]),
        (["throw", "spot", "--distance", "10", "--angle", "20", "--angle", "30"],
         ["throw", "spot", "--afstand", "10", "--hoek", "20", "--hoek", "30"]),
        (["import", "gdtf", "a.gdtf", "--to", "map"], ["import", "gdtf", "a.gdtf", "--naar", "map"]),
        (["import", "mvr", "a.mvr", "-o", "p.json", "--name", "Hall A", "--gdtf-to", "map"],
         ["import", "mvr", "a.mvr", "-o", "p.json", "--naam", "Hall A", "--gdtf-naar", "map"]),
        (["export", "ma2", "p.json", "-o", "x.csv", "--first-id", "11"],
         ["export", "ma2", "p.json", "-o", "x.csv", "--eerste-id", "11"]),
        (["export", "mvr", "p.json", "-o", "x.mvr", "--no-gdtf"], ["export", "mvr", "p.json", "-o", "x.mvr", "--geen-gdtf"]),
        (["serve", "--plans", "map"], ["serve", "--plannen", "map"]),
        (["mcp", "--plans", "map"], ["mcp", "--plannen", "map"]),
    ]

    def test_oude_naam_geeft_hetzelfde_als_de_nieuwe(self):
        for nieuw, oud in self.PAREN:
            with self.subTest(oud=" ".join(oud[:2])):
                self.assertEqual(self._args(*oud), self._args(*nieuw))

    def test_de_engelse_vlaggen_komen_aan(self):
        a = self._args("patch", "add", "p.json", "spot", "16ch", "--position", "0", "0", "6", "--step", "1.5", "0", "0")
        self.assertEqual((a["positie"], a["stap"]), ([0.0, 0.0, 6.0], [1.5, 0.0, 0.0]))
        a = self._args("throw", "spot", "--distance", "10", "--angle", "20", "--hoek", "30")
        self.assertEqual((a["afstand"], a["hoek"]), (10.0, [20.0, 30.0]))
        a = self._args("export", "ma2", "p.json", "-o", "x.csv")
        self.assertEqual((a["eerste_id"], a["geen_gdtf"]), (1, False))
        a = self._args("import", "gdtf", "a.gdtf")
        self.assertEqual(Path(a["naar"]), ROOT / "data" / "gdtf")

    def test_help_noemt_alleen_de_engelse_namen(self):
        oud = {("patch", "add"): ["--positie", "--stap"], ("patch", "pos"): ["--wis"], ("cue", "html"): ["--titel"],
               ("throw",): ["--afstand", "--hoek"], ("import", "gdtf"): ["--naar"],
               ("import", "mvr"): ["--naam", "--gdtf-naar"], ("export",): ["--eerste-id", "--geen-gdtf"],
               ("serve",): ["--plannen"], ("mcp",): ["--plannen"]}
        for cmd, vlaggen in oud.items():
            with self.subTest(cmd=cmd):
                r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), *cmd, "--help"],
                                   capture_output=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stderr)
                for vlag in vlaggen:
                    self.assertNotIn(vlag, r.stdout)

    def test_throw_zonder_afstand_blijft_een_gebruiksfout(self):
        r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "throw", "samples/generic-spot"],
                           capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2)
        self.assertIn("--distance", r.stderr)
        self.assertNotIn("--afstand", r.stderr)

    def test_oude_vlaggen_van_begin_tot_eind(self):
        with tempfile.TemporaryDirectory() as td:
            plan = Path(td) / "plan.json"
            st = [sys.executable, str(ROOT / "showtools.py")]
            subprocess.run([*st, "patch", "new", str(plan)], check=True, capture_output=True)
            r = subprocess.run([*st, "patch", "add", str(plan), "samples/generic-spot", "16ch", "--count", "2",
                                "--positie", "0", "0", "6", "--stap", "1.5", "0", "0"], capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            regels = patchlib.load_plan(plan)["universes"]["1"]
            self.assertEqual([len(regels), regels[1]["address"]], [2, 17])
            r = subprocess.run([*st, "patch", "pos", str(plan), "1", "1", "--wis"], capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([*st, "export", "hog", str(plan), "-o", str(Path(td) / "hog.csv"), "--eerste-id", "11"],
                               capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Fixture 11 @ 1/1", (Path(td) / "hog.csv").read_text(encoding="utf-8"))
            r = subprocess.run([*st, "throw", "samples/generic-spot", "--afstand", "10", "--hoek", "20", "--json"],
                               capture_output=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["distance_m"], 10.0)

    def test_version(self):
        from lib.export import VERSIE
        r = subprocess.run([sys.executable, str(ROOT / "showtools.py"), "--version"], capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, f"showtools {VERSIE}\n")
        self.assertEqual(r.stdout, "showtools 0.4.0\n")


if __name__ == "__main__":
    unittest.main()
