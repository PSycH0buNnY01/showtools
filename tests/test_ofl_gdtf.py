"""Tests voor lib/ofl_gdtf.py: een GDTF-fixturetype (GDTF 1.2) uit OFL-data, sinds 13 okt 2026.

Waarom: grandMA3 patcht een fixture uit een MVR pas als die een type heeft (onPC 2.5.1.0, 8 en 11
okt 2026: zonder GDTF "1 MISSING" in Prepare). De export stuurt daarom bij elke OFL-fixture dit
GDTF mee.

De verwachte kanalen hieronder staan er met de hand, afgeleid uit de OFL-bestanden en de regels
in de moduledoc, niet uit de uitvoer gekopieerd:
  - per OFL-mode een DMXMode met dezelfde footprint; de fijne bytes in dezelfde DMXChannel ("1,2");
  - een gereserveerd slot (null, of alleen NoFunction) is een gat; een gat achteraan krijgt één
    NoFeature-kanaal, zodat de footprint gelijk blijft;
  - Geometry_Attribute is uniek per mode, en een kanaal heeft in elke mode dezelfde toewijzing.
De XSD-toets over alle 647 OFL-fixtures staat in tools/verificatie/ofl_gdtf_alle.py: het XSD heeft
geen licentie en komt dus niet in de repo.

Draaien:  python3 -m unittest discover -s tests
"""
import dataclasses
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import gdtf as gdtflib  # noqa: E402
from lib import ofl_gdtf  # noqa: E402
from lib.library import _parse_fixture  # noqa: E402

OFL_DIR = Path(__file__).resolve().parent / "ofl_fixtures"
SAMPLES = ROOT / "data" / "samples"


def _echt(rel: str):
    """Een meegeleverde echte OFL-fixture (map = fabrikant)."""
    pad = OFL_DIR / rel
    return _parse_fixture(pad, pad.parent.name)


def _voorbeeld(naam: str):
    return _parse_fixture(SAMPLES / f"{naam}.json", "samples")


def _xml(g) -> ET.Element:
    # Stdlib-parser op bytes die we zelf net maakten (geen DTD, geen entiteiten): veilig.
    with zipfile.ZipFile(io.BytesIO(g.data)) as z:
        return ET.fromstring(z.read("description.xml"))


def _kanalen(root: ET.Element, mode: str) -> list:
    """[(Offset, Geometry, Attribute)] van een DMXMode."""
    el = next(m for m in root.iter("DMXMode") if m.get("Name") == mode)
    return [(c.get("Offset"), c.get("Geometry"), c.find("LogicalChannel").get("Attribute"))
            for c in el.iter("DMXChannel")]


def _alle_fixtures() -> list:
    return [_echt(r) for r in ("5star-systems/spica-250m.json", "adb/alc4.json", "american-dj/mega-bar-rgba.json",
                               "chauvet-dj/megastrobe-fx12.json")] + \
        [_voorbeeld(n) for n in ("generic-dimmer", "generic-hazer", "generic-ledpar", "generic-spot",
                                 "generic-strobe", "generic-wash-rgbw")]


# Een eigen OFL-fixture voor de randgevallen; de naam test Annex C en de bestandsnaam.
PROEF = {
    "name": "Proef 250°, mk.2: A/B",
    "shortName": "Proef",
    "categories": ["Moving Head"],
    "meta": {"authors": ["showtools"], "createDate": "2026-10-01", "lastModifyDate": "2026-10-13"},
    "physical": {"dimensions": [300, 400, 500], "weight": 12.5, "power": 400, "lens": {"degreesMinMax": [10, 40]}},
    "wheels": {"Gobo Wheel": {"slots": [{"type": "Open"}, {"type": "Gobo", "name": "Ster"}]},
               "Gobo Wheel 2": {"slots": [{"type": "Open"}, {"type": "Gobo", "name": "Ring"}]}},
    "availableChannels": {
        "Pan": {"fineChannelAliases": ["Pan fine"], "capability": {"type": "Pan", "angleStart": "0deg", "angleEnd": "540deg"}},
        "Tilt": {"capability": {"type": "Tilt", "angleStart": "0deg", "angleEnd": "270deg"}},
        "Dimmer": {"fineChannelAliases": ["Dimmer fine"], "capability": {"type": "Intensity"}},
        "Dimmer 2": {"capability": {"type": "Intensity"}},
        "Gobo Wheel": {"capabilities": [{"dmxRange": [0, 127], "type": "WheelSlot", "slotNumber": 1},
                                        {"dmxRange": [128, 255], "type": "WheelSlot", "slotNumber": 2}]},
        "Gobo Wheel 2": {"capabilities": [{"dmxRange": [0, 127], "type": "WheelSlot", "slotNumber": 1},
                                          {"dmxRange": [128, 255], "type": "WheelSlot", "slotNumber": 2}]},
        "Leeg": {"capability": {"type": "NoFunction"}},
    },
    "modes": [
        {"name": "Groot", "channels": ["Pan", "Pan fine", "Tilt", "Dimmer", "Dimmer fine", "Gobo Wheel",
                                       "Gobo Wheel 2", "Dimmer 2", "Leeg", None]},
        {"name": "Klein", "channels": ["Dimmer fine", "Gobo Wheel 2", None]},
        {"name": "Midden", "channels": ["Dimmer 2", "Gobo Wheel"]},
    ],
}


class TestEchteOfl(unittest.TestCase):
    def test_elke_mode_met_dezelfde_footprint(self):
        verwacht = {  # met de hand geteld uit de modes in de OFL-bestanden
            "5star-systems/spica-250m": {"16bit": 16, "8bit": 14},
            "adb/alc4": {"Standard Linear": 5, "Matrix Linear": 20, "Extended Linear": 21,
                         "Standard 7 Presets": 5, "Matrix 7 Presets": 20, "Extended 7 Presets": 21},
            "american-dj/mega-bar-rgba": {"RGBA": 4, "RGBA + Strobe/Dimmer": 6, "Color macro": 7, "Program": 9,
                                          "Halves": 10, "Fourths": 18, "Eighths": 34},
            "chauvet-dj/megastrobe-fx12": {"2-channel": 2, "5-channel": 5, "8-channel": 8},
            "samples/generic-spot": {"8-channel": 8, "16-channel": 16},
        }
        for fx in _alle_fixtures():
            with self.subTest(fx=fx.key):
                g = ofl_gdtf.maak_gdtf(fx)
                terug = gdtflib.lees_gdtf(g.data, naam=g.bestandsnaam)
                per_naam = {m.name: m.footprint for m in terug.modes}
                self.assertEqual({m.name: per_naam[g.modes[m.name]] for m in fx.modes},
                                 {m.name: m.footprint for m in fx.modes})
                if fx.key in verwacht:
                    self.assertEqual({m.name: per_naam[g.modes[m.name]] for m in fx.modes}, verwacht[fx.key])

    def test_spica_kanalen(self):
        # 5star-systems/spica-250m: Pan en Tilt met fijn in 16bit; slot 8 en 13 zijn null (gaten).
        root = _xml(ofl_gdtf.maak_gdtf(_echt("5star-systems/spica-250m.json")))
        hoofd = [("Head", "PositionMSpeed"), ("Head", "Control1"), ("Head", "Color1"), ("Head", "Prism1"),
                 ("Head", "Prism1PosRotate"), ("Head", "Gobo1"), ("Head", "Gobo1Pos"), ("Head", "Focus1"),
                 ("Head", "Shutter1"), ("Head", "Dimmer")]
        self.assertEqual(_kanalen(root, "16bit"), [("1,2", "Yoke", "Pan"), ("3,4", "Head", "Tilt")] + [
            (str(o), geo, attr) for o, (geo, attr) in zip((5, 6, 7, 9, 10, 11, 12, 14, 15, 16), hoofd)])
        self.assertEqual(_kanalen(root, "8bit"), [("1", "Yoke", "Pan"), ("2", "Head", "Tilt")] + [
            (str(o), geo, attr) for o, (geo, attr) in zip((3, 4, 5, 7, 8, 9, 10, 12, 13, 14), hoofd)])

    def test_spica_fijn_bereik_en_fysiek(self):
        root = _xml(ofl_gdtf.maak_gdtf(_echt("5star-systems/spica-250m.json")))
        pan = next(c for c in root.iter("DMXChannel") if c.get("Offset") == "1,2")
        functie = pan.find("LogicalChannel/ChannelFunction")
        # 16 bit: DMXFrom en Default in twee bytes; Pan 0..530 graden rond het midden.
        self.assertEqual((functie.get("DMXFrom"), functie.get("PhysicalFrom"), functie.get("PhysicalTo")),
                         ("0/2", "-265.000000", "265.000000"))
        self.assertTrue(functie.get("Default").endswith("/2"))
        # Bundel: wat OFL weet (500 W, 8900 K, 18 graden), op de Beam onder Body › Yoke › Head.
        geo = root.find("FixtureType/Geometries")
        body = geo.find("Geometry")
        self.assertEqual((body.get("Name"), body.find("Axis").get("Name"), body.find("Axis/Axis").get("Name")),
                         ("Body", "Yoke", "Head"))
        beam = body.find("Axis/Axis/Beam")
        self.assertEqual((beam.get("PowerConsumption"), beam.get("ColorTemperature"), beam.get("BeamAngle")),
                         ("500.000000", "8900.000000", "18.000000"))
        self.assertEqual(root.find("FixtureType/PhysicalDescriptions/Properties/Weight").get("Value"), "18.000000")

    def test_kleurwiel_met_slotnamen(self):
        root = _xml(ofl_gdtf.maak_gdtf(_echt("5star-systems/spica-250m.json")))
        kanaal = next(c for c in root.iter("DMXChannel") if c.find("LogicalChannel").get("Attribute") == "Color1")
        sets = kanaal.findall("LogicalChannel/ChannelFunction/ChannelSet")
        # De eerste capabilities van "Color Wheel": open (0), open/geel (7), geel (14).
        self.assertEqual([(s.get("Name"), s.get("DMXFrom")) for s in sets[:3]],
                         [("Open", "0/1"), ("Open / Yellow", "7/1"), ("Yellow", "14/1")])

    def test_matrix_pixels_en_groepen(self):
        # adb/alc4: vier pixels, pixelKeys [["4","3","2","1"]], geen matrixPixels: steek 5 cm.
        root = _xml(ofl_gdtf.maak_gdtf(_echt("adb/alc4.json")))
        self.assertEqual(_kanalen(root, "Matrix Linear")[:6], [
            ("1", "Pixel 1", "Dimmer"), ("2", "Pixel 1", "CTC"), ("3", "Pixel 1", "ColorAdd_R"),
            ("4", "Pixel 1", "ColorAdd_G"), ("5", "Pixel 1", "ColorAdd_B"), ("6", "Pixel 2", "Dimmer")])
        plek = {b.get("Name"): b.get("Position") for b in root.iter("Beam") if b.get("Name").startswith("Pixel")}
        self.assertEqual(plek["Pixel 4"], "{1,0,0,-0.075000}{0,1,0,0.000000}{0,0,1,-0.050000}{0,0,0,1}")
        self.assertEqual(plek["Pixel 1"], "{1,0,0,0.075000}{0,1,0,0.000000}{0,0,1,-0.050000}{0,0,0,1}")
        # american-dj/mega-bar-rgba: groepen worden Geometry, de acht pixels Beams met 12,5 cm steek
        # (matrixPixels.dimensions 125 mm + spacing 0).
        root = _xml(ofl_gdtf.maak_gdtf(_echt("american-dj/mega-bar-rgba.json")))
        self.assertEqual(_kanalen(root, "Halves"), [
            ("1", "Group 1/2", "ColorAdd_R"), ("2", "Group 1/2", "ColorAdd_G"), ("3", "Group 1/2", "ColorAdd_B"),
            ("4", "Group 1/2", "ColorAdd_RY"), ("5", "Group 2/2", "ColorAdd_R"), ("6", "Group 2/2", "ColorAdd_G"),
            ("7", "Group 2/2", "ColorAdd_B"), ("8", "Group 2/2", "ColorAdd_RY"), ("9", "Body", "Shutter1"),
            ("10", "Body", "Dimmer")])
        groepen = [g.get("Name") for g in root.iter("Geometry") if g.get("Name").startswith("Group")]
        self.assertEqual(groepen, ["Group 1/2", "Group 2/2", "Group 1/4", "Group 2/4", "Group 3/4", "Group 4/4"])
        x = [float(b.get("Position").split("}")[0].split(",")[3]) for b in root.iter("Beam")
             if b.get("Name").startswith("Pixel")]
        self.assertEqual(x, [-0.4375, -0.3125, -0.1875, -0.0625, 0.0625, 0.1875, 0.3125, 0.4375])

    def test_kanalen_die_nooit_samen_zitten_delen_een_attribuut(self):
        # adb/alc4: "Color Temperature Master (Linear)" en "(7 Presets)" zitten nooit in dezelfde
        # mode: allebei Body_CTC, zodat de tafel in beide modes dezelfde kleurtemperatuur ziet.
        root = _xml(ofl_gdtf.maak_gdtf(_echt("adb/alc4.json")))
        self.assertEqual(_kanalen(root, "Standard Linear")[1], ("2", "Body", "CTC"))
        self.assertEqual(_kanalen(root, "Standard 7 Presets")[1], ("2", "Body", "CTC"))
        # chauvet-dj/megastrobe-fx12: Control1 en StrobeFrequency per mode op Body.
        root = _xml(ofl_gdtf.maak_gdtf(_echt("chauvet-dj/megastrobe-fx12.json")))
        self.assertEqual(_kanalen(root, "5-channel")[2:4], [("3", "Body", "StrobeFrequency"), ("4", "Body", "Control1")])
        self.assertEqual(_kanalen(root, "8-channel")[5:], [("6", "Group 6", "Dimmer"), ("7", "Body", "Control1"),
                                                            ("8", "Body", "StrobeFrequency")])


class TestVoorbeeldfixtures(unittest.TestCase):
    """Voorbeeldfixtures hebben geen capabilities: het attribuut komt uit de kanaalnaam."""

    def test_spot_16_kanalen(self):
        g = ofl_gdtf.maak_gdtf(_voorbeeld("generic-spot"))
        self.assertEqual(g.bestandsnaam, "Generic@Generic Moving Head Spot 250@showtools-ofl.gdtf")
        self.assertEqual(_kanalen(_xml(g), "16-channel"), [
            ("1,2", "Yoke", "Pan"), ("3,4", "Head", "Tilt"), ("5,6", "Head", "Dimmer"), ("7", "Head", "Shutter1"),
            ("8", "Head", "Color1"), ("9", "Head", "Gobo1"), ("10", "Head", "Gobo1PosRotate"),
            ("11", "Head", "Prism1"), ("12,13", "Head", "Focus1"), ("14", "Head", "Iris"),
            ("15", "Head", "PositionMSpeed"), ("16", "Head", "Control1")])

    def test_ledpar_hazer_strobe_dimmer(self):
        self.assertEqual([a for _, _, a in _kanalen(_xml(ofl_gdtf.maak_gdtf(_voorbeeld("generic-ledpar"))), "8-channel")],
                         ["Dimmer", "ColorAdd_R", "ColorAdd_G", "ColorAdd_B", "ColorAdd_W", "Shutter1", "ColorMacro1",
                          "Effects1"])
        self.assertEqual(_kanalen(_xml(ofl_gdtf.maak_gdtf(_voorbeeld("generic-hazer"))), "2-channel"),
                         [("1", "Body", "Haze1"), ("2", "Body", "Fan1")])
        self.assertEqual(_kanalen(_xml(ofl_gdtf.maak_gdtf(_voorbeeld("generic-strobe"))), "3-channel"),
                         [("1", "Body", "Dimmer"), ("2", "Body", "StrobeFrequency"), ("3", "Body", "StrobeDuration")])
        # Zes dimmerkanalen in één mode: elk een eigen geometrie, want Body_Dimmer kan er maar één zijn.
        self.assertEqual(_kanalen(_xml(ofl_gdtf.maak_gdtf(_voorbeeld("generic-dimmer"))), "6-channel"),
                         [("1", "Body", "Dimmer")] + [(str(i), f"Channel {i}", "Dimmer") for i in range(2, 7)])


# Een matrix-insert met ongebruikte slots, zoals OFL hem sinds 26 oktober 2026 heeft bij venue/tetra-bar
# (mode "Tetra Control 28-channel": vier pixelgroepen van R, G, B, Amber en drie lege slots). Hier een
# eigen, kleinere fixture met dezelfde vorm: twee pixels van rood, een leeg slot, groen en een leeg slot.
LEGE_SLOTS = {
    "name": "Proef lege slots",
    "categories": ["Pixel Bar"],
    "matrix": {"pixelCount": [2, 1, 1]},
    "templateChannels": {
        "Red $pixelKey": {"capability": {"type": "ColorIntensity", "color": "Red"}},
        "Green $pixelKey": {"capability": {"type": "ColorIntensity", "color": "Green"}},
    },
    "modes": [
        {"name": "per pixel", "shortName": "pp", "channels": [
            {"insert": "matrixChannels", "repeatFor": "eachPixelXYZ", "channelOrder": "perPixel",
             "templateChannels": ["Red $pixelKey", None, "Green $pixelKey", None]}]},
        {"name": "per kanaal", "shortName": "pk", "channels": [
            {"insert": "matrixChannels", "repeatFor": "eachPixelXYZ", "channelOrder": "perChannel",
             "templateChannels": ["Red $pixelKey", None, "Green $pixelKey"]}]},
    ],
}


class TestLegeSlotsInEenMatrix(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "acme").mkdir()
        pad = self.tmp / "acme" / "lege-slots.json"
        pad.write_text(json.dumps(LEGE_SLOTS), encoding="utf-8")
        self.fx = _parse_fixture(pad, "acme")

    def test_een_leeg_slot_is_geen_kanaal_dat_none_heet(self):
        per_mode = {m.name: m.channels for m in self.fx.modes}
        self.assertEqual(per_mode["per pixel"], ["Red 1", None, "Green 1", None, "Red 2", None, "Green 2", None])
        self.assertEqual(per_mode["per kanaal"], ["Red 1", "Red 2", None, None, "Green 1", "Green 2"])
        self.assertEqual({m.name: m.footprint for m in self.fx.modes}, {"per pixel": 8, "per kanaal": 6})
        for m in self.fx.modes:
            self.assertNotIn("None", m.channel_labels())

    def test_er_komt_een_gdtf_met_dezelfde_footprint_en_alleen_de_echte_kanalen(self):
        g = ofl_gdtf.maak_gdtf(self.fx)
        terug = gdtflib.lees_gdtf(g.data, naam=g.bestandsnaam)
        per_naam = {m.name: m.footprint for m in terug.modes}
        self.assertEqual({m.name: per_naam[g.modes[m.name]] for m in self.fx.modes}, {"per pixel": 8, "per kanaal": 6})
        root = _xml(g)
        # Met de hand uit LEGE_SLOTS: per pixel staan rood en groen op 1, 3, 5 en 7 en zijn 2, 4, 6 en 8 leeg;
        # per kanaal staat rood op 1 en 2, groen op 5 en 6, en zijn 3 en 4 leeg. Een leeg slot heeft geen
        # kanaal in het GDTF. Alleen het laatste slot van een mode krijgt er een zonder functie
        # (NoFeature), omdat een GDTF-mode zo lang is als zijn hoogste offset.
        def kanalen(mode):
            return sorted((int(offset), attribuut) for offset, _, attribuut in _kanalen(root, g.modes[mode]))
        self.assertEqual(kanalen("per pixel"), [(1, "ColorAdd_R"), (3, "ColorAdd_G"), (5, "ColorAdd_R"),
                                                (7, "ColorAdd_G"), (8, "NoFeature")])
        self.assertEqual(kanalen("per kanaal"), [(1, "ColorAdd_R"), (2, "ColorAdd_R"), (5, "ColorAdd_G"),
                                                 (6, "ColorAdd_G")])


class TestRandgevallen(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "acme").mkdir()
        (self.tmp / "manufacturers.json").write_text(json.dumps({"acme": {"name": "Acme Licht"}}), encoding="utf-8")
        self.pad = self.tmp / "acme" / "proef.json"
        self.pad.write_text(json.dumps(PROEF), encoding="utf-8")
        self.fx = _parse_fixture(self.pad, "acme")
        self.g = ofl_gdtf.maak_gdtf(self.fx)
        self.root = _xml(self.g)

    def test_gaten_fijn_zonder_grof_en_dubbel_attribuut(self):
        self.assertEqual(_kanalen(self.root, "Groot"), [
            ("1,2", "Yoke", "Pan"), ("3", "Head", "Tilt"), ("4,5", "Head", "Dimmer"), ("6", "Head", "Gobo1"),
            ("7", "Head", "Gobo2"),
            ("8", "Dimmer 2", "Dimmer"),      # tweede dimmer in deze mode: eigen geometrie
            # slot 9 (alleen NoFunction) is een gat; slot 10 (null) ook, en dat houdt NoFeature vast
            ("10", "Head", "NoFeature")])
        # "Dimmer fine" zonder "Dimmer" wordt een eigen kanaal; Gobo Wheel 2 blijft Gobo2.
        self.assertEqual(_kanalen(self.root, "Klein"), [("1", "Head", "Control1"), ("2", "Head", "Gobo2"),
                                                        ("3", "Head", "NoFeature")])
        self.assertEqual(_kanalen(self.root, "Midden"), [("1", "Dimmer 2", "Dimmer"), ("2", "Head", "Gobo1")])
        terug = gdtflib.lees_gdtf(self.g.data, naam=self.g.bestandsnaam)
        self.assertEqual([(m.name, m.footprint) for m in terug.modes], [("Groot", 10), ("Klein", 3), ("Midden", 2)])

    def test_namen_bestandsnaam_en_herkomst(self):
        self.assertEqual(ofl_gdtf.naam("Proef 250°, mk.2: A/B"), "Proef 250deg_ mk_2: A/B")   # Annex C + XSD
        self.assertEqual(ofl_gdtf.naam("€"), "Unnamed")
        self.assertEqual(ofl_gdtf.naam("Café [Ø] 1|2"), "Cafe (O) 1/2")
        # In de bestandsnaam ook geen tekens die Windows weigert.
        self.assertEqual(self.g.bestandsnaam, "Acme Licht@Proef 250deg_ mk_2- A-B@showtools-ofl.gdtf")
        ft = self.root.find("FixtureType")
        self.assertEqual((self.root.get("DataVersion"), ft.get("Name"), ft.get("LongName"), ft.get("Manufacturer"),
                          ft.get("ShortName")),
                         ("1.2", "Proef 250deg_ mk_2: A/B", "Proef 250°, mk.2: A/B", "Acme Licht", "Proef"))
        self.assertIn("Open Fixture Library", ft.get("Description"))
        self.assertEqual(uuid.UUID(ft.get("FixtureTypeID")).version, 5)
        revisie = ft.find("Revisions/Revision")
        self.assertEqual((revisie.get("Text"), revisie.get("Date")),
                         ("showtools-ofl-gdtf 1: generated from OFL acme/proef", "2026-10-13T00:00:00"))
        self.assertEqual(self.g.modes, {"Groot": "Groot", "Klein": "Klein", "Midden": "Midden"})

    def test_een_naam_zonder_ascii_wordt_unnamed(self):
        pad = self.tmp / "acme" / "euro.json"
        pad.write_text(json.dumps(dict(PROEF, name="€")), encoding="utf-8")
        g = ofl_gdtf.maak_gdtf(_parse_fixture(pad, "acme"))
        self.assertEqual((g.bestandsnaam, g.type_naam), ("Acme Licht@Unnamed@showtools-ofl.gdtf", "Unnamed"))
        self.assertEqual(_xml(g).find("FixtureType").get("Name"), "Unnamed")

    def test_attributen_compleet(self):
        # Elk gebruikt attribuut is gedefinieerd, met bestaande Feature, ActivationGroup en MainAttribute.
        for fx in _alle_fixtures() + [self.fx]:
            with self.subTest(fx=fx.key):
                root = _xml(ofl_gdtf.maak_gdtf(fx))
                ad = root.find("FixtureType/AttributeDefinitions")
                attrs = {a.get("Name"): a for a in ad.iter("Attribute")}
                features = {f"{fg.get('Name')}.{f.get('Name')}" for fg in ad.iter("FeatureGroup") for f in fg}
                groepen = {g.get("Name") for g in ad.iter("ActivationGroup")}
                for a in attrs.values():
                    self.assertIn(a.get("Feature"), features)
                    if a.get("ActivationGroup"):
                        self.assertIn(a.get("ActivationGroup"), groepen)
                    if a.get("MainAttribute"):
                        self.assertIn(a.get("MainAttribute"), attrs)
                for mode in root.iter("DMXMode"):
                    gezien = [(c.get("Geometry"), c.find("LogicalChannel").get("Attribute")) for c in mode.iter("DMXChannel")]
                    self.assertEqual(len(gezien), len(set(gezien)), f"{mode.get('Name')}: Geometry_Attribute dubbel")
                    self.assertTrue(all(a in attrs for _, a in gezien))

    def test_proef_fysiek(self):
        beam = next(b for b in self.root.iter("Beam") if b.get("Name") == "Beam")
        self.assertEqual((beam.get("PowerConsumption"), beam.get("BeamAngle")), ("400.000000", "10.000000"))
        tilt = next(c for c in self.root.iter("DMXChannel") if c.find("LogicalChannel").get("Attribute") == "Tilt")
        functie = tilt.find("LogicalChannel/ChannelFunction")
        self.assertEqual((functie.get("PhysicalFrom"), functie.get("PhysicalTo")), ("-135.000000", "135.000000"))

    def test_geen_ofl_bestand(self):
        gdtf_pad = self.tmp / "acme@spot.gdtf"
        gdtf_pad.write_bytes(b"geen zip")
        with self.assertRaisesRegex(ValueError, "not an OFL file"):
            ofl_gdtf.maak_gdtf(dataclasses.replace(self.fx, source_file=gdtf_pad))
        self.pad.write_text("{kapot", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unreadable"):
            ofl_gdtf.maak_gdtf(self.fx)


class TestDeterministisch(unittest.TestCase):
    def test_dezelfde_bytes_ook_in_een_ander_proces(self):
        # Ook met een andere PYTHONHASHSEED: een set in de verkeerde volgorde zou de bytes veranderen.
        fixtures = _alle_fixtures()
        hier = {fx.key: hashlib.sha256(ofl_gdtf.maak_gdtf(fx).data).hexdigest() for fx in fixtures}
        self.assertEqual(hier, {fx.key: hashlib.sha256(ofl_gdtf.maak_gdtf(fx).data).hexdigest() for fx in fixtures})
        code = (
            "import hashlib, json, sys\n"
            f"sys.path.insert(0, {str(ROOT)!r}); sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
            "import test_ofl_gdtf as t\n"
            "from lib import ofl_gdtf\n"
            "print(json.dumps({fx.key: hashlib.sha256(ofl_gdtf.maak_gdtf(fx).data).hexdigest()"
            " for fx in t._alle_fixtures()}))\n")
        for seed in ("0", "4242"):
            with self.subTest(seed=seed):
                r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8",
                                   env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(r.stdout), hier)

    def test_zip_vast(self):
        g = ofl_gdtf.maak_gdtf(_voorbeeld("generic-spot"))
        with zipfile.ZipFile(io.BytesIO(g.data)) as z:
            info = z.infolist()
        self.assertEqual([(i.filename, i.date_time) for i in info], [("description.xml", (2026, 1, 1, 0, 0, 0))])


if __name__ == "__main__":
    unittest.main()
