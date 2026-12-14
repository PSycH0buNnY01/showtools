"""Tests voor tools/tafeltoets.py: de tafeltoets met grandMA3 onPC in één commando.

Wat MA zelf zegt (help.malighting.com, grandMA3 2.5, opgehaald 8 okt 2026):
  * systeemeisen onPC: macOS 14 Sonoma of nieuwer; Apple M1 met minstens 8 CPU- en 8 GPU-kernen;
    8 GB geheugen (16 aangeraden); 32 GB vrij; 1920 x 1080; "Admin rights are required for all
    operating systems". Oudere macOS: tot 2.4.2.2 (12/13), 2.1.1.5 (10.15/11), 1.8.8.2 (10.13/14);
  * de hoofdmap op macOS is ~/MALightingTechnology, met de bibliotheek gma3_library/mvr;
  * MVR erin: Show Creator → Partial Show Read → MVR; eruit: Patch → Export (MVR).
De toets stuurt zes OFL-fixtures, sinds 13 okt 2026 met het GDTF dat showtools uit de OFL-data maakt
(met --geen-gdtf zonder, zoals op 8 en 11 okt), en vergelijkt wat onPC terugschrijft. De verwachte
getallen hieronder staan er met de hand, niet uit de code.

Draaien:  python3 -m unittest discover -s tests
"""
import io
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import tafeltoets  # noqa: E402
from gdtf_maker import mvr_bytes, mvr_fixture, scene_xml  # noqa: E402

RECHT = "{1,0,0}{0,1,0}{0,0,1}"
KWARTSLAG = "{0,1,0}{-1,0,0}{0,0,1}"
# Wat de toets verstuurt, met de hand: (naam, fixture-ID, universe, adres, offset in mm of None).
HEEN = [
    ("Spot 1", 1, 1, 1, (-3000, 0, 6000)),
    ("Spot 2", 2, 1, 17, (-1000, 0, 6000)),
    ("Spot 3", 3, 1, 33, (1000, 0, 6000)),
    ("Spot 4", 4, 1, 49, (3000, 0, 6000)),
    ("Spot 5 rotated", 5, 2, 1, (0, 2000, 4000)),
    ("Spot 6 no position", 6, 2, 17, None),
]
GOEDE_MAC = {"macos": "27.2", "machine": "arm64", "chip": "Apple M1", "cpu_kernen": 8, "gpu_kernen": 8,
             "geheugen_gb": 8.0, "vrij_gb": 120.0, "scherm": (2560, 1600), "beheerder": True}


def matrix(naam, mm):
    assen = KWARTSLAG if "rotated" in naam else RECHT
    return f"{assen}{{{mm[0]},{mm[1]},{mm[2]}}}"


def export_van_ma3(map_: Path, naam="showtools-return.mvr", wijzig=None, weg=(), extra="", uuids=None,
                   fids=None, laag_matrix=None, spec=None, zonder_adres=()) -> Path:
    """Een export zoals onPC hem zou kunnen schrijven: eigen uuids, eventueel andere ID's of een laag-Matrix.

    `zonder_adres`: deze fixtures komen terug met een lege <Addresses/>, zoals onPC 2.5.1.0 een fixture
    zonder type terugschrijft (gemeten 8 okt 2026: type '1 MISSING', geen patch).
    """
    kinderen = []
    for i, (fx_naam, fid, uni, adr, mm) in enumerate(HEEN):
        if fx_naam in weg:
            continue
        adres = str((uni - 1) * 512 + adr)
        m = matrix(fx_naam, mm) if mm is not None else matrix(fx_naam, (0, 0, 0))
        if wijzig and fx_naam in wijzig:
            adres, m = wijzig[fx_naam].get("adres", adres), wijzig[fx_naam].get("matrix", m)
        uuid = (uuids or {}).get(fx_naam, f"aaaaaaaa-0000-4000-8000-00000000000{i}")
        fid_tekst = str((fids or {}).get(fx_naam, fid))
        adressen = [] if fx_naam in zonder_adres else [(0, adres)]
        kinderen.append(mvr_fixture(fx_naam, fid_tekst, spec, "Mode 1" if spec else "", adressen, uuid, matrix=m))
    pad = map_ / naam
    pad.write_bytes(mvr_bytes(scene_xml("".join(kinderen) + extra, laag_matrix=laag_matrix), {}))
    return pad


class TestEisen(unittest.TestCase):
    def test_deze_mac_voldoet_aan_de_minimumeisen_van_ma(self):
        regels = tafeltoets.toets_eisen(GOEDE_MAC)
        self.assertTrue(all(ok is not False for ok, _ in regels), regels)
        tekst = "\n".join(t for _, t in regels)
        for stuk in ("27.2", "Apple M1", "8 CPU cores", "GPU 8 cores", "8 GB", "120 GB free", "2560 x 1600",
                     "administrator"):
            self.assertIn(stuk, tekst)

    def test_een_te_oude_macos_noemt_de_hoogste_versie_die_nog_kan(self):
        for macos, versie in (("13.6", "2.4.2.2"), ("12.7.4", "2.4.2.2"), ("11.7", "2.1.1.5"),
                              ("10.15.7", "2.1.1.5"), ("10.14.6", "1.8.8.2"), ("10.13", "1.8.8.2")):
            with self.subTest(macos=macos):
                ok, tekst = tafeltoets.toets_eisen(dict(GOEDE_MAC, macos=macos))[0]
                self.assertIs(ok, False)
                self.assertIn(versie, tekst)
        ok, tekst = tafeltoets.toets_eisen(dict(GOEDE_MAC, macos="14.0"))[0]
        self.assertIs(ok, True)

    def test_te_weinig_kernen_geheugen_schijf_of_scherm_is_een_fout(self):
        # De MacBook Air M1 in de basisversie had een GPU met 7 kernen: te weinig volgens MA.
        for veld, waarde in (("gpu_kernen", 7), ("cpu_kernen", 4), ("geheugen_gb", 4.0), ("vrij_gb", 20.0),
                             ("scherm", (1440, 900))):
            with self.subTest(veld=veld):
                regels = tafeltoets.toets_eisen(dict(GOEDE_MAC, **{veld: waarde}))
                self.assertEqual(sum(1 for ok, _ in regels if ok is False), 1, regels)

    def test_onbekend_is_geen_fout(self):
        regels = tafeltoets.toets_eisen({})
        self.assertFalse([t for ok, t in regels if ok is False])
        self.assertTrue(all("unknown" in t or ok is None for ok, t in regels if ok is None))

    def test_geen_beheerder_is_een_fout(self):
        regels = tafeltoets.toets_eisen(dict(GOEDE_MAC, beheerder=False))
        self.assertEqual(len([t for ok, t in regels if ok is False and "administrator" in t]), 1, regels)


class TestOnPC(unittest.TestCase):
    def test_de_map_van_onpc_op_macos(self):
        self.assertEqual(tafeltoets.ma_map(Path("/x")), Path("/x/MALightingTechnology/gma3_library/mvr"))

    def test_onpc_gevonden_met_versie_nieuwste_eerst(self):
        with tempfile.TemporaryDirectory() as tmp:
            apps = Path(tmp)
            for naam, versie in (("grandMA3 2.4.2.2.app", "2.4.2.2"), ("grandMA3 2.5.1.0.app", "2.5.1.0"),
                                 ("Something Else.app", "9.9")):
                (apps / naam / "Contents").mkdir(parents=True)
                with open(apps / naam / "Contents" / "Info.plist", "wb") as f:
                    plistlib.dump({"CFBundleShortVersionString": versie}, f)
            (apps / "MA Lighting" / "grandMA3 Launcher.app").mkdir(parents=True)
            gevonden = tafeltoets.onpc_installaties(apps)
        self.assertEqual([(p.name, v) for p, v in gevonden],
                         [("grandMA3 2.5.1.0.app", "2.5.1.0"), ("grandMA3 2.4.2.2.app", "2.4.2.2"),
                          ("grandMA3 Launcher.app", None)])

    def test_geen_onpc(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(tafeltoets.onpc_installaties(Path(tmp)), [])
            self.assertEqual(tafeltoets.onpc_installaties(Path(tmp) / "bestaat-niet"), [])

    def test_de_terminal_app_is_geen_onpc(self):
        # Zo staat het na de installatie van 2.5.1.0 in /Applications (gezien 8 en 11 okt 2026).
        with tempfile.TemporaryDirectory() as tmp:
            apps = Path(tmp)
            for naam in ("grandMA3 Terminal 2.5.1.0.app", "grandMA3 onPC 2.5.1.0.app"):
                (apps / naam / "Contents").mkdir(parents=True)
                with open(apps / naam / "Contents" / "Info.plist", "wb") as f:
                    plistlib.dump({"CFBundleShortVersionString": "2.5.1"}, f)
            gevonden = tafeltoets.onpc_installaties(apps)
        self.assertEqual([(p.name, v) for p, v in gevonden], [("grandMA3 onPC 2.5.1.0.app", "2.5.1")])


class NepOpen:
    """Een `open` die meteen klaar is (rc), of blijft hangen tot hij gestopt wordt (rc=None)."""

    def __init__(self, rc):
        self.rc, self.gestopt = rc, False

    def wait(self, timeout=None):
        if self.rc is None:
            if timeout is None:   # een echte hangende `open` zou hier nooit terugkomen
                raise AssertionError("waiting for `open` without a time limit hangs forever")
            raise subprocess.TimeoutExpired("open", timeout)
        return self.rc

    def kill(self):
        self.gestopt = True


class TestStarten(unittest.TestCase):
    """onPC starten mag de toets nooit laten hangen (gemeten 11 okt 2026: `open` bleef hangen)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.app = Path(self._tmp.name) / "grandMA3 onPC 2.5.1.0.app"
        (self.app / "Contents" / "MacOS").mkdir(parents=True)
        with open(self.app / "Contents" / "Info.plist", "wb") as f:
            plistlib.dump({"CFBundleExecutable": "grandMA3onPC", "CFBundleShortVersionString": "2.5.1"}, f)
        (self.app / "Contents" / "MacOS" / "grandMA3onPC").write_bytes(b"")
        self.starts, self.open = [], None

    def tearDown(self):
        self._tmp.cleanup()

    def popen(self, rc_open, fout=None):
        def nep(cmd, **kw):
            self.starts.append((cmd, kw))
            if cmd[0] == "open":
                if fout:
                    raise fout
                self.open = NepOpen(rc_open)
                return self.open
            return NepOpen(0)
        return nep

    @staticmethod
    def pgrep(rc):
        return lambda cmd, **kw: subprocess.CompletedProcess(cmd, rc)

    def test_draait_al_dan_niets_starten(self):
        hoe = tafeltoets.start_onpc(self.app, popen=self.popen(0), run=self.pgrep(0))
        self.assertEqual((hoe, self.starts), ("draait al", []))

    def test_open_werkt(self):
        hoe = tafeltoets.start_onpc(self.app, popen=self.popen(0), run=self.pgrep(1))
        self.assertEqual(hoe, "open")
        self.assertEqual([c for c, _ in self.starts], [["open", str(self.app)]])

    def test_open_hangt_dan_stoppen_en_de_starter_in_de_app(self):
        hoe = tafeltoets.start_onpc(self.app, popen=self.popen(None), run=self.pgrep(1), wacht=0.01)
        self.assertEqual(hoe, "direct")
        assert self.open is not None
        self.assertTrue(self.open.gestopt)
        (cmd, kw), = self.starts[1:]
        self.assertEqual(cmd, [str(self.app / "Contents" / "MacOS" / "grandMA3onPC")])
        self.assertTrue(kw.get("start_new_session"))        # los van de toets, blijft draaien na afloop
        self.assertIs(kw.get("stdin"), subprocess.DEVNULL)

    def test_open_faalt_of_ontbreekt_dan_ook_de_starter(self):
        for popen in (self.popen(1), self.popen(0, fout=OSError("no open"))):
            with self.subTest():
                self.starts = []
                self.assertEqual(tafeltoets.start_onpc(self.app, popen=popen, run=self.pgrep(1)), "direct")
                self.assertEqual(self.starts[-1][0], [str(self.app / "Contents" / "MacOS" / "grandMA3onPC")])

    def test_zonder_starter_niet(self):
        (self.app / "Contents" / "MacOS" / "grandMA3onPC").unlink()
        hoe = tafeltoets.start_onpc(self.app, popen=self.popen(None), run=self.pgrep(1), wacht=0.01)
        self.assertEqual(hoe, "niet")
        self.assertEqual(len(self.starts), 1)

    def test_pgrep_kijkt_naar_deze_app(self):
        gezien = []

        def run(cmd, **kw):
            gezien.append(cmd)
            return subprocess.CompletedProcess(cmd, 1)

        tafeltoets.start_onpc(self.app, popen=self.popen(0), run=run)
        self.assertEqual(gezien, [["pgrep", "-f", str(self.app / "Contents" / "MacOS")]])


class TestToetsbestand(unittest.TestCase):
    def _bestand(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            pad = Path(tmp) / "toets.mvr"
            tafeltoets.maak_toetsbestand(pad, **kw)
            scene, meldingen = tafeltoets.lees_scene(pad)
            with zipfile.ZipFile(pad) as z:
                namen = z.namelist()
                xml = z.read("GeneralSceneDescription.xml").decode("utf-8")
        return scene, meldingen, namen, xml

    def test_zes_fixtures_met_het_gemaakte_gdtf(self):
        # Sinds 13 okt 2026 gaat het GDTF mee dat showtools uit de OFL-data maakt (lib/ofl_gdtf.py).
        scene, meldingen, namen, xml = self._bestand()
        gdtf = f"Generic@{tafeltoets.TYPE_NAAM}@showtools-ofl.gdtf"
        self.assertEqual(namen, ["GeneralSceneDescription.xml", gdtf])
        self.assertEqual(xml.count(f"<GDTFSpec>{gdtf}</GDTFSpec>"), 6)
        self.assertEqual(xml.count("<GDTFMode>16-channel</GDTFMode>"), 6)
        self.assertEqual(meldingen, [])
        self.assertEqual([(o["naam"], o["fid"], o["adressen"], o["gdtf"]) for o in scene],
                         [(n, str(f), [(0, (u, a))], gdtf) for n, f, u, a, _ in HEEN])

    def test_het_type_heet_zoals_de_fixture(self):
        fx = tafeltoets.load_library()
        namen = [f.name for f in fx if f.key == tafeltoets.FIXTURE]
        self.assertEqual(namen, [tafeltoets.TYPE_NAAM])

    def test_de_namen_in_het_toetsbestand_zijn_engels(self):
        # De laag heet naar het plan; de labels worden de fixturenamen in onPC.
        scene, _, _, xml = self._bestand()
        self.assertEqual(tafeltoets.PLAN_NAAM, "showtools-console-test")
        self.assertEqual(xml.count(' name="showtools-console-test"'), 1)
        self.assertEqual([o["naam"] for o in scene][4:], ["Spot 5 rotated", "Spot 6 no position"])
        for woord in ("gedraaid", "zonder positie", "tafeltoets"):
            self.assertNotIn(woord, xml)

    def test_zes_fixtures_zonder_gdtf_met_de_bedoelde_adressen_en_posities(self):
        scene, meldingen, namen, xml = self._bestand(gdtf_maken=False)
        self.assertEqual(namen, ["GeneralSceneDescription.xml"])
        self.assertNotIn("GDTFSpec", xml)
        self.assertIn('<Address break="0">513</Address>', xml)    # universe 2, adres 1: (2 − 1) · 512 + 1
        self.assertEqual(meldingen, [])
        self.assertEqual([(o["naam"], o["fid"], o["adressen"]) for o in scene],
                         [(n, str(f), [(0, (u, a))]) for n, f, u, a, _ in HEEN])
        for o, (naam, _, _, _, mm) in zip(scene, HEEN):
            with self.subTest(naam=naam):
                if mm is None:
                    self.assertFalse(o["eigen_matrix"])
                    continue
                self.assertTrue(o["eigen_matrix"])
                self.assertEqual(o["matrix"][3], tuple(float(x) for x in mm))
                assen = ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)) if "rotated" in naam else \
                    ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
                self.assertEqual(o["matrix"][:3], assen)

    def test_de_verwachting_klopt_met_het_eigen_bestand(self):
        with tempfile.TemporaryDirectory() as tmp:
            pad = Path(tmp) / "toets.mvr"
            verwacht = tafeltoets.maak_toetsbestand(pad)
            goed, regels = tafeltoets.vergelijk(verwacht, tafeltoets.lees_scene(pad)[0])
        self.assertTrue(goed, regels)
        self.assertEqual([v["naam"] for v in verwacht], [h[0] for h in HEEN])

    def test_een_export_die_iets_anders_schrijft_dan_de_bedoeling_stopt_de_toets(self):
        # Zelfcontrole: schrijft de export (na een wijziging) iets anders dan TOETS, dan geen toets op de tafel.
        echt = tafeltoets.export.plan_naar_mvr

        def scheef(plan, doel, **kw):
            plan["universes"]["1"][1]["address"] = 18
            return echt(plan, doel, **kw)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tafeltoets.export, "plan_naar_mvr", scheef):
            with self.assertRaisesRegex(RuntimeError, "1.017 → 1.018"):
                tafeltoets.maak_toetsbestand(Path(tmp) / "toets.mvr")


class TestVergelijk(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.map = Path(self._tmp.name)
        self.verwacht = tafeltoets.maak_toetsbestand(self.map / tafeltoets.TOETS_NAAM)

    def tearDown(self):
        self._tmp.cleanup()

    def uitslag(self, **kw):
        terug, _ = tafeltoets.lees_scene(export_van_ma3(self.map, **kw))
        return tafeltoets.vergelijk(self.verwacht, terug)

    def test_dezelfde_adressen_en_posities_is_goed_ook_met_eigen_uuids_van_ma3(self):
        goed, regels = self.uitslag()
        self.assertTrue(goed, regels)
        self.assertIn("fixture-ID", "\n".join(regels))     # gekoppeld op ID, want de uuids zijn anders

    def test_koppelt_op_naam_als_ma3_de_ids_vernummert(self):
        goed, regels = self.uitslag(fids={n: 100 + f for n, f, *_ in HEEN})
        self.assertTrue(goed, regels)
        self.assertIn("fixture-ID 2 → 102", "\n".join(regels))

    def test_een_dubbel_fixture_id_wordt_niet_gegokt(self):
        # Twee objecten met ID 2 in de export: dan niet de eerste de beste nemen, maar op naam koppelen.
        dubbel = mvr_fixture("Something else", "2", None, "", [(0, "300")], "bbbbbbbb-0000-4000-8000-000000000002",
                             matrix=RECHT + "{0,0,0}")
        terug, _ = tafeltoets.lees_scene(export_van_ma3(self.map, extra=dubbel))
        terug.insert(0, terug.pop())                     # het dubbele object vooraan
        goed, regels = tafeltoets.vergelijk(self.verwacht, terug)
        self.assertTrue(goed, regels)
        self.assertIn("· extra in the export: Something else (address 1.300)", regels)

    def test_een_verschoven_adres_is_een_afwijking(self):
        goed, regels = self.uitslag(wijzig={"Spot 2": {"adres": "18"}})
        self.assertFalse(goed)
        fout = [r for r in regels if r.startswith("✗")]
        self.assertEqual(len(fout), 1, regels)
        self.assertIn("Spot 2", fout[0])
        self.assertIn("1.017 → 1.018", fout[0])

    def test_universe_punt_adres_is_ook_goed(self):
        goed, regels = self.uitslag(wijzig={"Spot 5 rotated": {"adres": "2.1"}})
        self.assertTrue(goed, regels)

    def test_meter_in_plaats_van_millimeter_is_een_afwijking(self):
        goed, regels = self.uitslag(wijzig={"Spot 1": {"matrix": RECHT + "{-3,0,6}"}})
        self.assertFalse(goed)
        self.assertIn("(-3.000, 0.000, 6.000) m → (-0.003, 0.000, 0.006) m", "\n".join(regels))

    def test_afronding_tot_een_millimeter_mag(self):
        goed, regels = self.uitslag(wijzig={"Spot 3": {"matrix": RECHT + "{1000.4,-0.6,5999.2}"}})
        self.assertTrue(goed, regels)
        goed, regels = self.uitslag(wijzig={"Spot 3": {"matrix": RECHT + "{1001.5,0,6000}"}})
        self.assertFalse(goed, regels)

    def test_een_andere_draaiing_is_een_afwijking(self):
        # Gespiegeld: de rijen als kolommen gelezen (de klassieke fout bij matrices).
        goed, regels = self.uitslag(wijzig={"Spot 5 rotated": {"matrix": "{0,-1,0}{1,0,0}{0,0,1}{0,2000,4000}"}})
        self.assertFalse(goed)
        self.assertIn("orientation", "\n".join(r for r in regels if r.startswith("✗")))

    def test_een_laag_met_een_eigen_matrix_telt_mee(self):
        # MA3 mag de rig in een laag met een verschuiving zetten; de plek in de zaal moet gelijk blijven.
        verschoven = {n: {"matrix": matrix(n, (mm[0] - 500, mm[1], mm[2] - 1000))} for n, *_, mm in HEEN if mm}
        goed, regels = self.uitslag(wijzig=verschoven, laag_matrix="{1,0,0}{0,1,0}{0,0,1}{500,0,1000}")
        self.assertTrue(goed, regels)

    def test_een_ontbrekende_fixture_is_een_afwijking(self):
        goed, regels = self.uitslag(weg=("Spot 4",))
        self.assertFalse(goed)
        self.assertIn("Spot 4", "\n".join(r for r in regels if r.startswith("✗")))

    def test_de_fixture_zonder_positie_is_alleen_informatie(self):
        goed, regels = self.uitslag(wijzig={"Spot 6 no position": {"matrix": RECHT + "{250,500,0}"}})
        self.assertTrue(goed, regels)
        self.assertIn("(0.250, 0.500, 0.000) m", "\n".join(regels))

    def test_extra_fixtures_en_het_type_van_ma3_worden_genoemd(self):
        extra = mvr_fixture("Something from MA3", "99", None, "", [(0, "400")], "bbbbbbbb-0000-4000-8000-000000000001",
                            matrix=RECHT + "{0,0,0}")
        goed, regels = self.uitslag(extra=extra, spec="Generic@Dimmer.gdtf")
        self.assertTrue(goed, regels)
        tekst = "\n".join(regels)
        self.assertIn("Something from MA3", tekst)
        self.assertIn("Generic@Dimmer.gdtf", tekst)

    def test_een_kapotte_export_geeft_een_nette_fout(self):
        pad = self.map / "kapot.mvr"
        pad.write_bytes(b"not a zip")
        with self.assertRaises(ValueError):
            tafeltoets.lees_scene(pad)

    def test_zonder_type_geen_adressen_en_dan_een_aanwijzing(self):
        # Zo kwam het op 8 okt 2026 terug uit onPC 2.5.1.0: type "1 MISSING", <GDTFSpec></GDTFSpec>,
        # <Addresses/> bij alle zes, en de posities wel goed.
        goed, regels = self.uitslag(spec="", zonder_adres=[n for n, *_ in HEEN])
        tekst = "\n".join(regels)
        self.assertFalse(goed)
        self.assertEqual(sum(1 for r in regels if r.startswith("✗")), 6)
        self.assertIn("address 2.001 → none", tekst)
        self.assertNotIn("position (", tekst)             # de posities zelf kwamen goed terug
        self.assertEqual(regels[-1], f"· {tafeltoets.GEEN_TYPE}")
        self.assertIn("1 MISSING", tafeltoets.GEEN_TYPE)
        self.assertIn("step e", tafeltoets.GEEN_TYPE)

    def test_de_aanwijzing_alleen_als_alles_zonder_adres_en_type_terugkomt(self):
        for kw in ({}, {"spec": "ADJ@Inno Spot Pro.gdtf"}, {"zonder_adres": ["Spot 2"]},
                   {"spec": "ADJ@Inno Spot Pro.gdtf", "zonder_adres": [n for n, *_ in HEEN]}):
            with self.subTest(kw=kw):
                _, regels = self.uitslag(**kw)
                self.assertNotIn(tafeltoets.GEEN_TYPE, "\n".join(regels))

    def test_met_een_type_uit_prepare_alles_goed(self):
        # Zo kwam het op 11 okt 2026 terug, na Insert New Fixture Type (ADJ Inno Spot Pro) in Prepare:
        # alle adressen, posities en de stand gelijk, de uuids gelijk, het type van MA erbij.
        uuids = {o["naam"]: o["uuid"] for o in self.verwacht}
        goed, regels = self.uitslag(spec="ADJ@Inno Spot Pro.gdtf", uuids=uuids)
        tekst = "\n".join(regels)
        self.assertTrue(goed, regels)
        self.assertEqual(sum(1 for r in regels if r.startswith("✓")), 6)
        self.assertNotIn("matched on", tekst)             # gekoppeld op uuid
        self.assertIn("✓ Spot 5 rotated: address 2.001, position (0.000, 2.000, 4.000) m", tekst)
        self.assertIn("type from onPC: ADJ@Inno Spot Pro.gdtf (Mode 1)", tekst)


class TestWachten(unittest.TestCase):
    def test_neemt_een_nieuwe_export_en_niet_het_toetsbestand_of_een_oude(self):
        with tempfile.TemporaryDirectory() as tmp:
            map_ = Path(tmp)
            oud = map_ / "oud.mvr"
            oud.write_bytes(b"oud")
            os.utime(oud, (1000, 1000))
            (map_ / tafeltoets.TOETS_NAAM).write_bytes(b"eigen")
            klok = [2000.0]
            gemaakt = []

            def slaap(s):
                klok[0] += s
                if not gemaakt:
                    pad = map_ / "showtools-return.mvr"
                    pad.write_bytes(b"from ma3")
                    os.utime(pad, (klok[0], klok[0]))
                    gemaakt.append(pad)

            gevonden = tafeltoets.wacht_op_export(map_, sinds=1500.0, slaap=slaap, nu=lambda: klok[0], max_s=60)
            self.assertEqual(gevonden, map_ / "showtools-return.mvr")
            self.assertGreaterEqual(klok[0], 2004.0)    # pas na een tweede blik met dezelfde grootte

    def test_stopt_na_de_maximale_tijd(self):
        with tempfile.TemporaryDirectory() as tmp:
            klok = [0.0]

            def slaap(s):
                klok[0] += s

            self.assertIsNone(tafeltoets.wacht_op_export(Path(tmp), sinds=0.0, slaap=slaap, nu=lambda: klok[0],
                                                         max_s=10))


class TestOpdrachtregel(unittest.TestCase):
    def run_tool(self, *args, home):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, str(ROOT / "tools" / "tafeltoets.py"), "--home", str(home), *args],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120,
                              stdin=subprocess.DEVNULL)

    def test_controleer_een_export_goed_en_fout(self):
        with tempfile.TemporaryDirectory() as tmp:
            map_ = Path(tmp)
            goed = export_van_ma3(map_)
            fout = export_van_ma3(map_, naam="fout.mvr", wijzig={"Spot 2": {"adres": "18"}})
            uitslag = map_ / "uitslag.txt"
            r = self.run_tool("--check", str(goed), "--result", str(uitslag), home=map_)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout)
            self.assertIn("PASS", uitslag.read_text(encoding="utf-8"))
            r = self.run_tool("--check", str(fout), "--result", str(uitslag), home=map_)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("MISMATCH", r.stdout)

    def test_zonder_onpc_de_installatiestappen_en_niets_aangemaakt(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            r = self.run_tool("--apps", str(home / "Applications"), "--no-system-check", home=home)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            for stuk in ("https://www.malighting.com/downloads/", "Accept and download", "administrator",
                         "again"):
                self.assertIn(stuk, r.stdout)
            self.assertEqual(list(home.iterdir()), [])     # geen nep-installatie, geen map

    def test_met_onpc_het_bestand_klaar_en_dan_vergelijken(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            map_ = tafeltoets.ma_map(home)
            map_.mkdir(parents=True)
            uitslag = home / "uitslag.txt"
            # Geen onPC om te starten en geen wachttijd: de export staat er al niet, dus na 1 s stoppen.
            r = self.run_tool("--apps", str(home / "Applications"), "--no-system-check", "--result", str(uitslag),
                              "--max-wait", "1", home=home)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertTrue((map_ / tafeltoets.TOETS_NAAM).is_file())
            for stuk in ("Show Creator", "Partial Show Read", "Use MVR Only", "Finish", "Export",
                         "showtools-return", "--check", "with the GDTF that showtools made from the OFL data",
                         f'should show the type from the MVR, "{tafeltoets.TYPE_NAAM}"', "Do not choose anything",
                         "Export Stage If Drive 1 /File 'showtools-return' /MVR"):
                self.assertIn(stuk, r.stdout)
            self.assertNotIn("Select fixture type to import from library", r.stdout)

    def test_zonder_gdtf_de_stappen_van_11_okt(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            map_ = tafeltoets.ma_map(home)
            map_.mkdir(parents=True)
            r = self.run_tool("--apps", str(home / "Applications"), "--no-system-check", "--result",
                              str(home / "uitslag.txt"), "--max-wait", "1", "--no-gdtf", home=home)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            with zipfile.ZipFile(map_ / tafeltoets.TOETS_NAAM) as z:
                self.assertEqual(z.namelist(), ["GeneralSceneDescription.xml"])
            for stuk in ("without GDTF (--no-gdtf)",
                         # stap e zoals op 11 okt 2026 gemeten in onPC 2.5.1.0
                         "1 MISSING", "and press Enter", "Select fixture type to import from library"):
                self.assertIn(stuk, r.stdout)


class TestOudeVlaggen(unittest.TestCase):
    """De Nederlandse vlaggen van vroeger werken nog, maar --help toont alleen de Engelse."""

    NIEUW = ["--check", "a.mvr", "--result", "u.txt", "--max-wait", "5", "--no-start", "--no-gdtf",
             "--no-system-check"]
    OUD = ["--controleer", "a.mvr", "--uitslag", "u.txt", "--max-wachten", "5", "--niet-starten", "--geen-gdtf",
           "--geen-systeemcheck"]

    def test_oude_vlaggen_geven_hetzelfde_als_de_nieuwe(self):
        nieuw, oud = tafeltoets._argumenten(self.NIEUW), tafeltoets._argumenten(self.OUD)
        self.assertEqual(vars(oud), vars(nieuw))
        self.assertEqual((nieuw.controleer, nieuw.uitslag, nieuw.max_wachten), ("a.mvr", "u.txt", 5.0))
        self.assertIsInstance(oud.max_wachten, float)
        self.assertTrue(oud.niet_starten and oud.geen_gdtf and oud.geen_systeemcheck)

    def test_zonder_vlaggen_dezelfde_standaardwaarden(self):
        a = tafeltoets._argumenten([])
        self.assertEqual((a.controleer, a.uitslag, a.max_wachten, a.niet_starten, a.geen_gdtf, a.geen_systeemcheck),
                         (None, None, 3600, False, False, False))

    def test_help_toont_alleen_de_engelse_vlaggen(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as uit, self.assertRaises(SystemExit) as stop:
            tafeltoets._argumenten(["--help"])
        self.assertEqual(stop.exception.code, 0)
        hulp = uit.getvalue()
        for vlag in ("--check PATH", "--result PATH", "--max-wait SEC", "--no-start", "--no-gdtf"):
            self.assertIn(vlag, hulp)
        for vlag in self.OUD[::2] + ["--niet-starten", "--geen-gdtf", "--geen-systeemcheck", "--no-system-check"]:
            if vlag.startswith("--"):
                self.assertNotIn(vlag, hulp)

    def test_een_hele_ronde_met_de_oude_vlaggen(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            tafeltoets.ma_map(home).mkdir(parents=True)
            env = dict(os.environ, PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "tafeltoets.py"), "--home", str(home),
                                "--apps", str(home / "Applications"), "--geen-systeemcheck", "--uitslag",
                                str(home / "uitslag.txt"), "--max-wachten", "1", "--geen-gdtf", "--niet-starten"],
                               capture_output=True, text=True, encoding="utf-8", env=env, timeout=120,
                               stdin=subprocess.DEVNULL)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("without GDTF (--no-gdtf)", r.stdout)
            self.assertIn("No export seen", r.stdout)
            with zipfile.ZipFile(tafeltoets.ma_map(home) / tafeltoets.TOETS_NAAM) as z:
                self.assertEqual(z.namelist(), ["GeneralSceneDescription.xml"])


class TestVeilig(unittest.TestCase):
    def test_het_script_vraagt_nooit_om_beheerdersrechten(self):
        bron = (ROOT / "tools" / "tafeltoets.py").read_text(encoding="utf-8")
        for woord in ("sudo", "installer -pkg", "osascript"):
            self.assertNotIn(woord, bron)


class TestHeleRonde(unittest.TestCase):
    def test_de_waarneming_uit_prepare(self):
        def antwoorden(*lijst):
            it = iter(lijst)
            return lambda _vraag: next(it)

        type_ = f"the type from the MVR ({tafeltoets.TYPE_NAAM})"
        self.assertEqual(tafeltoets._vraag(antwoorden("1", "")), type_)
        self.assertEqual(tafeltoets._vraag(antwoorden("2")), "1 MISSING")
        self.assertEqual(tafeltoets._vraag(antwoorden("3", "No fixture type")), "an error message: No fixture type")
        self.assertEqual(tafeltoets._vraag(antwoorden("4", "red frame")), "something else: red frame")
        # Zonder GDTF (--geen-gdtf) de vraag van 8 en 11 okt 2026.
        self.assertEqual(tafeltoets._vraag(antwoorden("2"), met_gdtf=False), "nothing (empty)")
        self.assertEqual(tafeltoets._vraag(antwoorden("1", ""), met_gdtf=False), "a type that onPC chose itself")
        self.assertIsNone(tafeltoets._vraag(antwoorden("")))

        def eof(_vraag):
            raise EOFError

        self.assertIsNone(tafeltoets._vraag(eof))

    def test_van_klaarzetten_tot_uitslag(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            map_ = tafeltoets.ma_map(home)
            map_.mkdir(parents=True)
            uitslag = home / "uitslag.txt"

            def onpc_exporteert(map_arg, sinds, **_kw):
                self.assertEqual(map_arg, map_)
                self.assertTrue((map_ / tafeltoets.TOETS_NAAM).is_file())   # eerst klaargezet, dan gewacht
                return export_van_ma3(map_, spec="Generic@Dimmer.gdtf")

            antwoorden = iter(["3", "no GDTF"])
            stdin = mock.Mock(isatty=lambda: True)
            with mock.patch.object(tafeltoets, "wacht_op_export", onpc_exporteert), \
                    mock.patch.object(tafeltoets.sys, "stdin", stdin), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as uit:
                code = tafeltoets.main(["--home", str(home), "--apps", str(home / "Applications"),
                                        "--no-system-check", "--result", str(uitslag)],
                                       invoer=lambda _v: next(antwoorden))
            tekst = uitslag.read_text(encoding="utf-8")
        self.assertEqual(code, 0, uit.getvalue())
        self.assertIn("Fixture Type in Prepare (observed): an error message: no GDTF", tekst)
        self.assertIn("type from onPC: Generic@Dimmer.gdtf", tekst)
        self.assertIn("PASS", tekst)


if __name__ == "__main__":
    unittest.main()
