"""tools/verificatie/readme_toets.py: de aanroep zelf.

Wat het script vergelijkt, draait het zelf (het is een toets). Hier alleen de twee aanroepen die met een
traceback eindigden: `--help`, dat als bestandsnaam werd gelezen, en een README die er niet is.

Draaien:  python3 -m unittest discover -s tests
"""
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "verificatie" / "readme_toets.py"


class TestReadmeToetsAanroep(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, encoding="utf-8",
                              timeout=60)

    def test_help_zegt_hoe_het_moet(self):
        for vlag in ("--help", "-h"):
            with self.subTest(vlag=vlag):
                r = self._run(vlag)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("usage: python3 tools/verificatie/readme_toets.py [README.md]", r.stdout)
                self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_een_readme_die_er_niet_is_geeft_een_regel(self):
        r = self._run("bestaat-niet.md")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("file not found: bestaat-niet.md", r.stdout)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
