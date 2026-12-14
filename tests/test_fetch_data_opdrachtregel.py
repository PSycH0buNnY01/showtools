# -*- coding: utf-8 -*-
"""`python3 fetch_data.py --help` startte een echte download en verving de dataset.

fetch_data.py las geen argumenten. Nu heeft het een opdrachtregel: --help toont het gebruik en stopt,
een onbekend argument is een gebruiksfout (exit 2), en zonder argumenten begint de download zoals
voorheen. `showtools.py fetch` roept main() zonder argv aan en blijft hetzelfde.

Geen netwerk: de subprocess draait een kopie van fetch_data.py in een tijdelijke map (dus nooit in
data/ van de repo) met een proxy die niets doorlaat, en de routes in-process zijn nagebootst.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fetch_data  # noqa: E402


class TestOpdrachtregel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.map = Path(self._tmp.name)
        shutil.copy(ROOT / "fetch_data.py", self.map / "fetch_data.py")

    def _draai(self, *args) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("no_proxy", "http_proxy", "https_proxy")}
        env.update(http_proxy="http://127.0.0.1:9", https_proxy="http://127.0.0.1:9", GIT_TERMINAL_PROMPT="0",
                   PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, str(self.map / "fetch_data.py"), *args], capture_output=True,
                              encoding="utf-8", env=env, timeout=120, stdin=subprocess.DEVNULL)

    def test_help_toont_het_gebruik_en_haalt_niets(self):
        r = self._draai("--help")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertTrue(r.stdout.startswith("usage: fetch_data.py [-h]\n"), r.stdout)
        self.assertIn("\nDownload the full Open Fixture Library data set to data/ofl/fixtures:\n"
                      "with a shallow git clone of the OFL repository, or else as a zip from\n"
                      "open-fixture-library.org. The existing set is only replaced once the new\n"
                      "one contains fixture files. Without arguments the download starts.\n"
                      "The same as: showtools.py fetch\n", r.stdout)
        self.assertEqual(sorted(p.name for p in self.map.iterdir()), ["fetch_data.py"])

    def test_een_onbekend_argument_is_een_gebruiksfout(self):
        r = self._draai("--to", "x")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("fetch_data.py: error: unrecognized arguments: --to x", r.stderr)
        self.assertEqual(sorted(p.name for p in self.map.iterdir()), ["fetch_data.py"])


class TestMain(unittest.TestCase):
    def _main(self, *argv):
        gezien = []

        def route(naam):
            return lambda: gezien.append(naam) or False
        with mock.patch.object(fetch_data, "via_git", route("git")), \
                mock.patch.object(fetch_data, "via_zip", route("zip")), \
                mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()) as err:
            rc = fetch_data.main(*argv)
        return rc, gezien, err.getvalue()

    def test_zonder_argumenten_begint_de_download_zoals_voorheen(self):
        for argv in ((), ([],)):   # showtools.py fetch: main(); het script zonder argumenten: main([])
            with self.subTest(argv=argv):
                rc, gezien, err = self._main(*argv)
                self.assertEqual((rc, gezien), (1, ["git", "zip"]))
                self.assertIn("Both download routes failed.", err)

    def test_help_raakt_geen_route_aan(self):
        git, zip_ = mock.Mock(return_value=False), mock.Mock(return_value=False)
        with mock.patch.object(fetch_data, "via_git", git), mock.patch.object(fetch_data, "via_zip", zip_), \
                mock.patch("sys.stdout", io.StringIO()) as uit, self.assertRaises(SystemExit) as stop:
            fetch_data.main(["--help"])
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual((git.call_count, zip_.call_count), (0, 0))
        self.assertTrue(uit.getvalue().startswith("usage: fetch_data.py"), uit.getvalue())


if __name__ == "__main__":
    unittest.main()
