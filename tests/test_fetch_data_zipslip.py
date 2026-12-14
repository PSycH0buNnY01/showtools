# -*- coding: utf-8 -*-
"""Regressietest voor de zip-slip in fetch_data.via_zip().

Achtergrond: de padnamen kwamen ongefilterd uit `zipfile.namelist()` en werden
direct aan de doelmap geplakt. Twee ontsnappingsroutes:

  1. `../`-stappen klimmen uit de doelmap;
  2. een absoluut pad wint in pathlib volledig — `Path("data") / Path("/tmp/x.json")`
     is gewoon `/tmp/x.json`.

Een kwaadaardig (of gecompromitteerd) archief kon zo elk `.json`-pad op de schijf
overschrijven. Deze test bouwt zo'n archief en eist dat er niets buiten de doelmap
belandt.
"""

import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import fetch_data  # noqa: E402


def _zip_met(namen_en_inhoud) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for naam, inhoud in namen_en_inhoud:
            zf.writestr(naam, inhoud)
    buf.seek(0)
    return zipfile.ZipFile(buf)


class TestZipSlip(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.doel = self.tmp / "fixtures"
        self.doel.mkdir()
        self.addCleanup(self._tmp.cleanup)

    def test_relatieve_ontsnapping_wordt_geweigerd(self):
        zf = _zip_met([("../ontsnapt.json", b'{"pwned": true}')])
        ok = fetch_data._veilig_uitpakken(zf, "../ontsnapt.json", self.doel)
        self.assertFalse(ok, "an entry outside the target directory must be refused")
        self.assertFalse((self.tmp / "ontsnapt.json").exists(),
                         "nothing may be written next to the target directory")

    def test_absoluut_pad_wordt_geweigerd(self):
        buiten = self.tmp / "absoluut.json"
        naam = str(buiten)  # absoluut pad in de zip-entry
        zf = _zip_met([(naam, b'{"pwned": true}')])
        ok = fetch_data._veilig_uitpakken(zf, naam, self.doel)
        self.assertFalse(ok, "an absolute path must be refused")
        self.assertFalse(buiten.exists(), "an absolute path must not be written")

    def test_diep_klimmen_wordt_geweigerd(self):
        naam = "../../../../ontsnapt-diep.json"
        zf = _zip_met([(naam, b"{}")])
        ok = fetch_data._veilig_uitpakken(zf, naam, self.doel)
        self.assertFalse(ok)

    def test_gewone_entry_wordt_gewoon_uitgepakt(self):
        naam = "fixtures/merk/lamp.json"
        zf = _zip_met([(naam, b'{"naam": "lamp"}')])
        ok = fetch_data._veilig_uitpakken(zf, naam, self.doel)
        self.assertTrue(ok, "a normal relative path must work")
        geschreven = self.doel / naam
        self.assertTrue(geschreven.exists())
        self.assertEqual(geschreven.read_bytes(), b'{"naam": "lamp"}')


if __name__ == "__main__":
    unittest.main()
