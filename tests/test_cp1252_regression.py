"""Regressietest voor de Windows cp1252-crash.

Achtergrond: `showtools.py patch add` print een succesregel met '→' (U+2192).
Op een Windows-console (cp1252) bestaat dat teken niet, waardoor het commando
crashte met een UnicodeEncodeError. De fix bovenin showtools.py herconfigureert
stdout/stderr naar UTF-8 zodra de module wordt geladen.

Deze test reproduceert de cp1252-omgeving via PYTHONIOENCODING en controleert dat
het printen van de '→'-succesregel — na het laden van showtools — niet crasht.
Bewust lichtgewicht (geen fixture-library laden), zodat hij overal snel draait.

Draaien:  python3 -m unittest discover -s tests -v
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class TestCp1252Regressie(unittest.TestCase):
    def test_arrow_print_crasht_niet_op_cp1252(self):
        env = os.environ.copy()
        # Forceer een cp1252-console zoals op Windows; zonder de UTF-8-guard in
        # showtools.py crasht het printen van '→' hierdoor met UnicodeEncodeError.
        env["PYTHONIOENCODING"] = "cp1252"
        env.pop("PYTHONUTF8", None)  # de guard moet het werk doen, niet deze knop
        # Importeren van showtools draait de module-level guard; daarna moet de
        # exacte succesregel-vorm van 'patch add' (met '→') printbaar zijn.
        code = (
            "import showtools; "
            "print('gepatcht: par1 \\u2192 universe 1, adres 1-16')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO),
            env=env,
            capture_output=True,
            # De child forceert UTF-8-uitvoer (dat is de guard die we testen), dus
            # decodeer hier expliciet als UTF-8. Zonder dit valt de parent terug op
            # de platform-encoding (cp1252 op Windows) en mis-decodeert hij '→' →
            # de assertie faalde alleen op Windows, precies waar de guard telt.
            encoding="utf-8",
        )
        self.assertNotIn("UnicodeEncodeError", proc.stderr)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("→", proc.stdout)


if __name__ == "__main__":
    unittest.main()
