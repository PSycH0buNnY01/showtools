"""Testdata van derden staat er met licentie en herkomst (tests/*/SOURCE.md).

tests/ofl_fixtures/ komt uit de Open Fixture Library, tests/gdtf_fixtures/ uit opengdtf; beide MIT.
Per map: LICENSE (de licentietekst) en SOURCE.md (waar elk bestand vandaan komt). Eén OFL-bestand is
byte voor byte het bestand uit de OFL-repo: dat is hier na te rekenen met zijn git-blob-id.

Draaien:  python3 -m unittest discover -s tests
"""
import hashlib
import json
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
OFL, GDTF = TESTS / "ofl_fixtures", TESTS / "gdtf_fixtures"


def _git_blob(data: bytes) -> str:
    data = data.replace(b"\r\n", b"\n")   # een checkout op Windows kan CRLF geven; git hasht LF
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


class TestHerkomst(unittest.TestCase):
    def test_elke_map_heeft_license_en_source(self):
        for map_ in (OFL, GDTF):
            with self.subTest(map_.name):
                self.assertTrue((map_ / "LICENSE").is_file())
                self.assertTrue((map_ / "SOURCE.md").is_file())
                self.assertFalse((map_ / "BRON.md").exists())
                self.assertIn("MIT License", (map_ / "LICENSE").read_text(encoding="utf-8"))

    def test_source_noemt_elk_ofl_bestand(self):
        tekst = (OFL / "SOURCE.md").read_text(encoding="utf-8")
        bestanden = sorted(p.relative_to(OFL).as_posix() for p in OFL.glob("*/*.json"))
        self.assertEqual(len(bestanden), 5)
        for rel in bestanden:
            self.assertIn(f"`{rel}`", tekst)
        self.assertIn("Copyright (c) 2017 Florian & Felix Edelmann", (OFL / "LICENSE").read_text(encoding="utf-8"))

    def test_het_downloadformaat_heeft_de_velden_die_source_noemt(self):
        for rel in ("5star-systems/spica-250m.json", "adb/alc4.json", "american-dj/mega-bar-rgba.json",
                    "chauvet-dj/megastrobe-fx12.json"):
            with self.subTest(rel):
                data = json.loads((OFL / rel).read_text(encoding="utf-8"))
                self.assertTrue({"fixtureKey", "manufacturerKey", "oflURL", "$schema"} <= set(data))
                self.assertEqual(data["manufacturerKey"] + "/" + data["fixtureKey"], rel[:-len(".json")])

    def test_auro_spot_is_het_genoemde_git_blob(self):
        self.assertEqual(_git_blob((OFL / "cameo" / "auro-spot-100.json").read_bytes()),
                         "8fffacbef45fb0212240dabb47b8fa6165e6e749")
        self.assertIn("8fffacbef45fb0212240dabb47b8fa6165e6e749", (OFL / "SOURCE.md").read_text(encoding="utf-8"))

    def test_source_noemt_elk_gdtf_bestand(self):
        tekst = (GDTF / "SOURCE.md").read_text(encoding="utf-8")
        bestanden = sorted(p.name for p in GDTF.iterdir() if p.suffix in (".gdtf", ".md") and p.name != "SOURCE.md")
        self.assertEqual(len(bestanden), 6)
        for naam in bestanden:
            # Drie varianten staan er afgekort: `….channel_clash.gdtf` voor Test@…@v1_first_try.channel_clash.gdtf.
            kort = "…" + naam.split("v1_first_try", 1)[1] if naam.count(".") > 1 else None
            self.assertTrue(f"`{naam}`" in tekst or (kort and f"`{kort}`" in tekst), naam)


if __name__ == "__main__":
    unittest.main()
