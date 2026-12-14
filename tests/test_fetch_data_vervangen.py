# -*- coding: utf-8 -*-
"""`fetch` gooide de oude OFL-set weg voordat de nieuwe binnen was.

`via_zip()` wiste `data/ofl/fixtures` vóór het uitpakken en ving fouten tijdens het uitpakken niet
af: een download met een kapot bestand liet een halve set achter (en een traceback), een download
zonder fixtures een lege set met "klaar: 0". `via_git()` wiste de map ook vóór de `move`.
Nu komt de nieuwe set eerst helemaal binnen, naast de oude, en wisselt hij pas als er fixtures in
zitten. Geen netwerk: de download en `git` zijn nagebootst.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fetch_data  # noqa: E402


def _zip(bestanden: dict, kapot: str | None = None) -> bytes:
    """Een zip met `bestanden`; met `kapot` klopt de CRC van dat bestand niet meer."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for naam, inhoud in bestanden.items():
            zf.writestr(naam, inhoud)
    data = bytearray(buf.getvalue())
    if kapot is not None:
        i = data.find(bestanden[kapot].encode("utf-8"))
        data[i] ^= 0x01
    return bytes(data)


class TestFetchVervangtPasAlsAllesBinnenIs(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.dest = self.root / "data" / "ofl"
        oud = self.dest / "fixtures" / "oud"
        oud.mkdir(parents=True)
        for i in range(3):
            (oud / f"fixture-{i}.json").write_text('{"name": "oud"}', encoding="utf-8")
        for naam, waarde in (("ROOT", self.root), ("DEST", self.dest)):
            p = mock.patch.object(fetch_data, naam, waarde)
            p.start()
            self.addCleanup(p.stop)

    def _bestanden(self):
        # as_posix: op Windows geeft str() backslashes, en de verwachtingen hieronder gebruiken "/".
        return sorted(p.relative_to(self.dest).as_posix() for p in self.dest.rglob("*") if p.is_file())

    def _zip_route(self, payload: bytes) -> int:
        with mock.patch.object(fetch_data, "via_git", lambda: False), \
                mock.patch.object(fetch_data.urllib.request, "urlopen",
                                  lambda url, timeout=0: io.BytesIO(payload)), \
                mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()) as err:
            rc = fetch_data.main()
        self.stderr = err.getvalue()
        return rc

    def test_kapotte_zip_laat_de_oude_set_staan(self):
        rc = self._zip_route(_zip({"acme/nieuw-1.json": '{"name": "n1"}',
                                   "acme/nieuw-2.json": '{"name": "n2-xxxxxxxx"}'}, kapot="acme/nieuw-2.json"))
        self.assertEqual(rc, 1)
        self.assertEqual(self._bestanden(), [f"fixtures/oud/fixture-{i}.json" for i in range(3)])
        self.assertIn("the existing set stays in place", self.stderr)

    def test_zip_zonder_fixtures_laat_de_oude_set_staan(self):
        rc = self._zip_route(_zip({"index.html": "<html>onderhoud</html>"}))
        self.assertEqual(rc, 1)
        self.assertIn("no fixture files in the download; the existing set stays in place", self.stderr)
        self.assertEqual(self._bestanden(), [f"fixtures/oud/fixture-{i}.json" for i in range(3)])

    def test_goede_zip_vervangt_de_set_en_laat_niets_achter(self):
        rc = self._zip_route(_zip({"manufacturers.json": "{}", "acme/nieuw-1.json": '{"name": "n1"}',
                                   "acme/nieuw-2.json": '{"name": "n2"}'}))
        self.assertEqual(rc, 0)
        self.assertEqual(self._bestanden(), ["fixtures/acme/nieuw-1.json", "fixtures/acme/nieuw-2.json",
                                             "fixtures/manufacturers.json"])

    def _git_route(self, met_fixtures: bool) -> bool:
        def nep_run(cmd, **_):
            if cmd[1] == "clone":
                kloon = Path(cmd[-1])
                kloon.mkdir(parents=True)
                if met_fixtures:
                    (kloon / "fixtures" / "acme").mkdir(parents=True)
                    (kloon / "fixtures" / "acme" / "nieuw.json").write_text('{"name": "n"}', encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0)

        with mock.patch.object(fetch_data.shutil, "which", lambda naam: "/usr/bin/git"), \
                mock.patch.object(fetch_data.subprocess, "run", nep_run), \
                mock.patch("sys.stderr", io.StringIO()):
            return fetch_data.via_git()

    def test_git_kloon_zonder_fixtures_laat_de_oude_set_staan(self):
        self.assertFalse(self._git_route(met_fixtures=False))
        self.assertEqual(self._bestanden(), [f"fixtures/oud/fixture-{i}.json" for i in range(3)])
        self.assertFalse((self.root / "data" / "_ofl_clone").exists())

    def test_git_kloon_met_fixtures_vervangt_de_set(self):
        self.assertTrue(self._git_route(met_fixtures=True))
        self.assertEqual(self._bestanden(), ["fixtures/acme/nieuw.json"])
        self.assertFalse((self.root / "data" / "_ofl_clone").exists())


if __name__ == "__main__":
    unittest.main()
