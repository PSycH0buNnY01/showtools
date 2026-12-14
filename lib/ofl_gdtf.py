"""ofl_gdtf.py — een GDTF-fixturetype (GDTF 1.2, DIN SPEC 15800) maken uit een OFL-fixture.

Waarom: grandMA3 patcht een fixture uit een MVR pas als die een type heeft. Getoetst in onPC
2.5.1.0 (8 en 11 okt 2026, tools/tafeltoets.py): zonder GDTF staat hij in Prepare op "1 MISSING".
export.py stuurt daarom bij elke OFL-fixture het GDTF van deze module mee.

Bronnen: de GDTF 1.2-spec (github.com/mvrdevelopment/spec: gdtf-spec.md, Annex B voor de
attributen en Annex C voor de tekens in namen), het XSD in github.com/mvrdevelopment/tools, en de
GDTF die grandMA3 zelf in een MVR schrijft (11 okt 2026).

Wat erin staat:
  * Per OFL-mode een DMXMode met dezelfde footprint. Elk slot is een DMXChannel; de fijne kanalen
    van een kanaal zitten in dezelfde DMXChannel (Offset "3,4"). Een gereserveerd slot (null, of
    een kanaal met alleen NoFunction) blijft een gat. Staat dat gat achteraan, dan houdt één
    NoFeature-kanaal de footprint gelijk.
  * Per kanaal het attribuut uit de OFL-capability met het grootste DMX-bereik: Intensity →
    Dimmer, ColorIntensity Red → ColorAdd_R, WheelSlot op een gobowiel → Gobo1, enzovoort. Een
    voorbeeldfixture zonder capabilities krijgt het attribuut uit de kanaalnaam. Wat nergens bij
    past, wordt Control(n), de algemene bediening uit de spec.
  * Geometry_Attribute moet per mode uniek zijn (spec, "DMX Channel"). Een tweede kanaal met
    hetzelfde attribuut in dezelfde mode krijgt het volgende nummer (Gobo2) of, zonder nummer, een
    eigen geometrie met de naam van het kanaal. Een kanaal houdt in elke mode dezelfde toewijzing;
    twee kanalen die nooit samen in een mode zitten, mogen hetzelfde attribuut delen.
  * Geometrie: Body met een Beam; met Pan of Tilt een Yoke en een Head (Axis). Een matrixpixel is
    een eigen Beam, een pixelgroep een eigen Geometry.
  * Per kanaal één ChannelFunction over het hele bereik. Heeft het kanaal meer capabilities, dan
    komen die als ChannelSets (naam en begin), in de resolutie die het kanaal in die mode heeft.
  * Fysiek alleen wat OFL weet: gewicht, vermogen, bundelhoek, lumen, kleurtemperatuur en de
    buitenmaat. Defaults schrijven we niet, want lees_gdtf neemt Beam-waarden als meting over.
    De verdeling van de buitenmaat over voet, juk en kop is een benadering, alleen voor het 3D-beeld.
  * Namen volgen Annex C én het XSD: alleen ASCII, zonder punt en komma. De echte naam staat in
    OriginalAttribute, LongName en Description.
Dezelfde OFL-data geeft dezelfde bytes: vaste uuid5 (uit de key, de data en GENERATOR), vaste
zip-tijd. Een tafel herkent zo bij een tweede import hetzelfde type.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .library import Fixture, _matrix_pixel_coords, _repeat_keys

GENERATOR = "showtools-ofl-gdtf 1"   # ophogen als dezelfde OFL-data een ander GDTF moet geven
NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/PSycH0buNnY01/showtools/ofl-gdtf")
ZIP_TIJD = (2026, 1, 1, 0, 0, 0)
IDENTITEIT = "{1,0,0,0}{0,1,0,0}{0,0,1,0}{0,0,0,1}"

# GDTF 1.2, Annex B (gdtf_attributes_with_description.json in de spec-repo, opgehaald 13 okt 2026).
# naam: (Pretty, Feature, PhysicalUnit, ActivationGroup, MainAttribute, Color). (n) wordt een nummer.
ATTRIBUTEN = {
    "Dimmer": ("Dim", "Dimmer.Dimmer", "", "", "", ""),
    "Pan": ("P", "Position.PanTilt", "Angle", "PanTilt", "", ""),
    "Tilt": ("T", "Position.PanTilt", "Angle", "PanTilt", "", ""),
    "PanRotate": ("P Rotate", "Position.PanTilt", "AngularSpeed", "", "", ""),
    "TiltRotate": ("T Rotate", "Position.PanTilt", "AngularSpeed", "", "", ""),
    "PositionMSpeed": ("Pos MSpeed", "Control.Control", "", "", "", ""),
    "ColorAdd_R": ("R", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.64,0.33,21.3"),
    "ColorAdd_G": ("G", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.3,0.6,71.5"),
    "ColorAdd_B": ("B", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.15,0.06,7.2"),
    "ColorAdd_C": ("C", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.225,0.329,78.7"),
    "ColorAdd_M": ("M", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.321,0.154,28.5"),
    "ColorAdd_Y": ("Y", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.419,0.505,92.8"),
    "ColorAdd_RY": ("Amber", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.477,0.460,57.0"),
    "ColorAdd_GY": ("Lime", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.372,0.543,82.1"),
    "ColorAdd_W": ("White", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.313,0.329,100.0"),
    "ColorAdd_WW": ("WW", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.319,0.340,99.3"),
    "ColorAdd_CW": ("CW", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.306,0.329,97.9"),
    "ColorAdd_UV": ("UV", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.176,0.005,0.6"),
    "ColorAdd_BM": ("Purple", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.254,0.117,17.9"),
    "ColorSub_C": ("C", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.225,0.329,78.7"),
    "ColorSub_M": ("M", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.321,0.154,28.5"),
    "ColorSub_Y": ("Y", "Color.RGB", "ColorComponent", "ColorRGB", "", "0.419,0.505,92.8"),
    "Color(n)": ("C(n)", "Color.Color", "", "ColorRGB", "", ""),
    "Color(n)WheelSpin": ("Wheel Spin", "Color.Color", "AngularSpeed", "ColorRGB", "Color(n)", ""),
    "ColorMacro(n)": ("Color Macro(n)", "Color.RGB", "", "", "", ""),
    "CTC": ("CTC", "Color.Color", "Temperature", "", "", ""),
    "CTO": ("CTO", "Color.Color", "Temperature", "", "", ""),
    "CTB": ("CTB", "Color.Color", "Temperature", "", "", ""),
    "Gobo(n)": ("G(n)", "Gobo.Gobo", "", "Gobo(n)", "", ""),
    "Gobo(n)WheelSpin": ("Wheel Spin", "Gobo.Gobo", "AngularSpeed", "Gobo(n)", "Gobo(n)", ""),
    "Gobo(n)Pos": ("G(n) <>", "Gobo.Gobo", "Angle", "Gobo(n)Pos", "", ""),
    "Gobo(n)PosRotate": ("Rotate", "Gobo.Gobo", "AngularSpeed", "Gobo(n)Pos", "Gobo(n)Pos", ""),
    "AnimationWheel(n)": ("Anim(n)", "Gobo.Gobo", "", "AnimationWheel(n)", "", ""),
    "AnimationWheel(n)SelectSpin": ("Anim Select Spin", "Gobo.Gobo", "AngularSpeed", "AnimationWheel(n)",
                                    "AnimationWheel(n)", ""),
    "AnimationWheel(n)Pos": ("Anim Pos", "Gobo.Gobo", "Angle", "AnimationWheel(n)Pos", "", ""),
    "AnimationWheel(n)PosRotate": ("Anim Rotate", "Gobo.Gobo", "AngularSpeed", "AnimationWheel(n)Pos",
                                   "AnimationWheel(n)Pos", ""),
    "Prism(n)": ("Prism(n)", "Beam.Beam", "", "Prism", "", ""),
    "Prism(n)Pos": ("Prism(n) Pos", "Beam.Beam", "AngularSpeed", "", "", ""),
    "Prism(n)PosRotate": ("Rotate(n)", "Beam.Beam", "AngularSpeed", "Prism", "Prism(n)Pos", ""),
    "Effects(n)": ("FX(n)", "Beam.Beam", "", "", "", ""),
    "Effects(n)Rate": ("FX(n) Rate", "Beam.Beam", "Frequency", "", "", ""),
    "Effects(n)Adjust(m)": ("FX(n) Adjust(m)", "Beam.Beam", "", "", "", ""),
    "Zoom": ("Zoom", "Focus.Focus", "Angle", "", "", ""),
    "Focus(n)": ("Focus(n)", "Focus.Focus", "", "", "", ""),
    "Iris": ("Iris", "Beam.Beam", "", "", "", ""),
    "IrisStrobe": ("Strobe", "Beam.Beam", "Frequency", "", "Iris", ""),
    "Frost(n)": ("Frost(n)", "Beam.Beam", "", "", "", ""),
    "Shutter(n)": ("Sh(n)", "Beam.Beam", "", "", "", ""),
    "StrobeFrequency": ("Strobe Frequency", "Beam.Beam", "Frequency", "", "", ""),
    "StrobeDuration": ("Strobe Duration", "Beam.Beam", "Time", "", "", ""),
    "Blade(n)A": ("Blade(n)A", "Shapers.Shapers", "", "Shaper", "", ""),
    "Blade(n)B": ("Blade(n)B", "Shapers.Shapers", "", "Shaper", "", ""),
    "Blade(n)Rot": ("Blade(n) Rot", "Shapers.Shapers", "Angle", "Shaper", "", ""),
    "ShaperRot": ("Shaper Rot", "Shapers.Shapers", "Angle", "Shaper", "", ""),
    "Fog(n)": ("Fog(n)", "Control.Control", "", "", "", ""),
    "Haze(n)": ("Haze(n)", "Control.Control", "", "", "", ""),
    "Fan(n)": ("Fan(n)", "Control.Control", "", "", "", ""),
    "Control(n)": ("Ctrl(n)", "Control.Control", "", "", "", ""),
    "NoFeature": ("NoFeature", "Control.Control", "", "", "", ""),
}
POSITIE = {"Pan", "Tilt", "PanRotate", "TiltRotate"}
KLEUREN = {"Red": "ColorAdd_R", "Green": "ColorAdd_G", "Blue": "ColorAdd_B", "Cyan": "ColorAdd_C",
           "Magenta": "ColorAdd_M", "Yellow": "ColorAdd_Y", "Amber": "ColorAdd_RY", "Lime": "ColorAdd_GY",
           "White": "ColorAdd_W", "Warm White": "ColorAdd_WW", "Cold White": "ColorAdd_CW", "UV": "ColorAdd_UV",
           "Indigo": "ColorAdd_BM"}
CMY = {"ColorAdd_C": "ColorSub_C", "ColorAdd_M": "ColorSub_M", "ColorAdd_Y": "ColorSub_Y"}
WIELTYPE = {"Color": "kleur", "Gobo": "gobo", "AnimationGoboStart": "gobo", "AnimationGoboEnd": "gobo",
            "Prism": "prisma", "Iris": "iris", "Frost": "frost"}
WIEL = {  # (soort wiel, OFL-type) → attribuutsjabloon; None = geen wielattribuut
    ("kleur", "WheelSlot"): "Color(n)", ("gobo", "WheelSlot"): "Gobo(n)", ("prisma", "WheelSlot"): "Prism(n)",
    ("animatie", "WheelSlot"): "AnimationWheel(n)", ("iris", "WheelSlot"): "Iris", ("frost", "WheelSlot"): "Frost(n)",
    ("kleur", "WheelRotation"): "Color(n)WheelSpin", ("gobo", "WheelRotation"): "Gobo(n)WheelSpin",
    ("animatie", "WheelRotation"): "AnimationWheel(n)SelectSpin", ("prisma", "WheelRotation"): "Prism(n)PosRotate",
    ("gobo", "pos"): "Gobo(n)Pos", ("gobo", "rot"): "Gobo(n)PosRotate",
    ("prisma", "pos"): "Prism(n)Pos", ("prisma", "rot"): "Prism(n)PosRotate",
    ("animatie", "pos"): "AnimationWheel(n)Pos", ("animatie", "rot"): "AnimationWheel(n)PosRotate",
}
TYPE = {  # OFL-capabilitytype → attribuutsjabloon (wielen, kleuren en mist apart)
    "Intensity": "Dimmer", "ColorPreset": "ColorMacro(n)", "ColorTemperature": "CTC", "Pan": "Pan",
    "PanContinuous": "PanRotate", "Tilt": "Tilt", "TiltContinuous": "TiltRotate", "PanTiltSpeed": "PositionMSpeed",
    "Effect": "Effects(n)", "EffectSpeed": "Effects(n)Rate", "EffectDuration": "Effects(n)Adjust(m)",
    "EffectParameter": "Effects(n)Adjust(m)", "BeamAngle": "Zoom", "Zoom": "Zoom", "Focus": "Focus(n)",
    "Iris": "Iris", "IrisEffect": "IrisStrobe", "Frost": "Frost(n)", "FrostEffect": "Frost(n)",
    "Prism": "Prism(n)", "PrismRotation": "Prism(n)PosRotate", "BladeInsertion": "Blade(n)A",
    "BladeRotation": "Blade(n)Rot", "BladeSystemRotation": "ShaperRot", "ShutterStrobe": "Shutter(n)",
    "StrobeSpeed": "StrobeFrequency", "StrobeDuration": "StrobeDuration",
}
BLAD = {"Top": 1, "Left": 2, "Bottom": 3, "Right": 4}   # spec: in de lens kijkend 1 boven, 2 links, 3 onder, 4 rechts
# Voor voorbeeldfixtures zonder capabilities: de eerste regel die bij de kanaalnaam past.
NAAMREGELS = tuple((re.compile(p, re.IGNORECASE), a) for p, a in (
    (r"pan\s*/?\s*tilt.*speed|p/t\s*speed", "PositionMSpeed"),
    (r"\bpan\b", "Pan"), (r"\btilt\b", "Tilt"),
    (r"\bdim(mer)?\b|intensit", "Dimmer"),
    (r"shutter", "Shutter(n)"),
    (r"(flash|strobe)\s*(rate|speed)", "StrobeFrequency"), (r"(flash|strobe)\s*duration", "StrobeDuration"),
    (r"strobe|flash", "Shutter(n)"),
    (r"colou?r\s*temp|\bcct\b|\bcto\b", "CTC"), (r"colou?r\s*(macro|preset)", "ColorMacro(n)"),
    (r"colou?r", "Color(n)"),
    (r"gobo.*(rot|index)", "Gobo(n)PosRotate"), (r"gobo", "Gobo(n)"),
    (r"prism.*rot", "Prism(n)PosRotate"), (r"prism", "Prism(n)"),
    (r"focus", "Focus(n)"), (r"zoom", "Zoom"), (r"\biris\b", "Iris"), (r"frost", "Frost(n)"),
    (r"\bhaze", "Haze(n)"), (r"\bfog|smoke", "Fog(n)"), (r"\bfan\b", "Fan(n)"),
    (r"warm\s*white", "ColorAdd_WW"), (r"(cold|cool)\s*white", "ColorAdd_CW"), (r"\bred\b", "ColorAdd_R"),
    (r"\bgreen\b", "ColorAdd_G"), (r"\bblue\b", "ColorAdd_B"), (r"\bwhite\b", "ColorAdd_W"),
    (r"\bamber\b", "ColorAdd_RY"), (r"\buv\b", "ColorAdd_UV"), (r"\blime\b", "ColorAdd_GY"),
    (r"\bcyan\b", "ColorAdd_C"), (r"\bmagenta\b", "ColorAdd_M"), (r"\byellow\b", "ColorAdd_Y"),
    (r"^r$", "ColorAdd_R"), (r"^g$", "ColorAdd_G"), (r"^b$", "ColorAdd_B"), (r"^w$", "ColorAdd_W"),
    (r"^a$", "ColorAdd_RY"),
    (r"program|macro|effect|\bauto\b|\bshow\b", "Effects(n)"),
))
_FIJN = re.compile(r"^(?P<basis>.+?) fine(?:\^(?P<n>\d+))?$")
_VERVANG = str.maketrans({"&": "+", "[": "(", "]": ")", "{": "(", "}": ")", "|": "/", "~": "-", "–": "-",
                          "—": "-", "×": "x", "°": "deg", "²": "2", "³": "3",
                          # letters zonder NFKD-ontleding, die anders wegvallen
                          "Ø": "O", "ø": "o", "Æ": "AE", "æ": "ae", "Œ": "OE", "œ": "oe", "ß": "ss",
                          "Ł": "L", "ł": "l", "Đ": "D", "đ": "d", "Þ": "Th", "þ": "th"})
_TOEGESTAAN = re.compile(r"[^a-zA-Z0-9#%()*+\-/:;<=>@_` \"']")


def naam(tekst, reserve: str = "Unnamed") -> str:
    """Een GDTF-naam: Annex C én het XSD, dus ASCII zonder punt en komma (die scheiden nodes)."""
    t = unicodedata.normalize("NFKD", str(tekst).translate(_VERVANG)).encode("ascii", "ignore").decode()
    t = re.sub(r"\s+", " ", _TOEGESTAAN.sub("_", t)).strip()
    return t or reserve


def _uniek(kandidaat: str, bezet: set) -> str:
    uit, n = kandidaat, 2
    while uit.lower() in bezet:
        uit, n = f"{kandidaat} {n}", n + 1
    bezet.add(uit.lower())
    return uit


def _getal(x: float) -> str:
    return f"{round(x, 6) + 0.0:.6f}"   # + 0.0: geen "-0.000000"


def _inst(sjabloon: str, n: int) -> str:
    return sjabloon.replace("(n)", str(n)).replace("(m)", "1")


def _caps(definitie: dict) -> list:
    if "capabilities" in definitie:
        return list(definitie["capabilities"] or [])
    return [definitie["capability"]] if "capability" in definitie else []


def _graden(waarde) -> float | None:
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*deg\s*", str(waarde)) if waarde is not None else None
    return float(m[1]) if m else None


@dataclass
class _Kanaal:
    """Eén slot in een mode: van welk kanaal (sleutel), welke byte, en de OFL-definitie (of None)."""
    naam: str
    sleutel: str | None          # None = gereserveerd slot
    byte: int = 0                # 0 = grof, 1 = fijn, 2 = fijn^2 …
    definitie: dict | None = None
    pixel: str | None = None     # pixel- of groepsleutel van een matrixkanaal
    resolutie: int = 1           # bytes waarin de OFL-waarden van dit kanaal staan


@dataclass
class GemaaktGdtf:
    bestandsnaam: str
    data: bytes
    modes: dict = field(default_factory=dict)    # OFL-modenaam → DMXMode-naam in het GDTF
    type_naam: str = ""
    fabrikant: str = ""


class _Bouwer:
    def __init__(self, fx: Fixture, raw: dict, fabrikant: str):
        self.fx, self.raw, self.fabrikant = fx, raw, fabrikant
        self.beschikbaar = dict(raw.get("availableChannels") or {})
        self.sjablonen = dict(raw.get("templateChannels") or {})
        self.matrix = raw.get("matrix")
        self.fijn = {}                      # alias → (grof kanaal, byte)
        for k, ch in self.beschikbaar.items():
            for i, alias in enumerate(ch.get("fineChannelAliases") or [], start=1):
                self.fijn[alias] = (k, i)
        self.fijn_sjabloon = {}
        for k, ch in self.sjablonen.items():
            for i, alias in enumerate(ch.get("fineChannelAliases") or [], start=1):
                self.fijn_sjabloon[alias] = (k, i)
        self.schakel = self._schakelkanalen()
        self.wielen = {}                    # wielnaam → (soort, nummer binnen die soort)
        tellers: dict = {}
        for wnaam, wiel in (raw.get("wheels") or {}).items():
            soorten = [WIELTYPE.get(s.get("type")) for s in wiel.get("slots", [])]
            soorten = [s for s in soorten if s]
            soort = "animatie" if "anim" in wnaam.lower() else (
                max(dict.fromkeys(soorten), key=soorten.count) if soorten else None)  # bij gelijkspel de eerste
            if soort:
                tellers[soort] = tellers.get(soort, 0) + 1
                self.wielen[wnaam] = (soort, tellers[soort])
        self.groepen = set(((self.matrix or {}).get("pixelGroups") or {}).keys())
        # Plek van elke pixel (meter, rond het midden), alleen voor het 3D-beeld van een tafel. In OFL is
        # matrixPixels.dimensions de maat van één pixel en spacing de ruimte ertussen (mm): samen de steek.
        self.pixelplek = {}
        coords = _matrix_pixel_coords(self.matrix) or []
        if coords:
            mp = (fx.physical or {}).get("matrixPixels") or {}

            def _xyz(waarde) -> list:
                goed = isinstance(waarde, list) and len(waarde) == 3 and \
                    all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in waarde)
                return [float(x) / 1000 for x in waarde] if goed else [0.0, 0.0, 0.0]

            stap = [m + t if m + t > 0 else 0.05 for m, t in zip(_xyz(mp.get("dimensions")), _xyz(mp.get("spacing")))]
            midden = [sum(c[i] for c in coords) / len(coords) for i in range(3)]
            for c in coords:
                self.pixelplek[str(c[3])] = tuple((c[i] - midden[i]) * stap[i] for i in range(3))

    # ---------------------------------------------------------------- slots per mode

    def _schakelkanalen(self) -> dict:
        """Schakelalias → het kanaal dat hij is bij de standaardwaarde van het kanaal dat schakelt."""
        uit = {}
        for k, ch in self.beschikbaar.items():
            caps = _caps(ch)
            if not any(c.get("switchChannels") for c in caps):
                continue
            standaard = self._dmx(ch.get("defaultValue", 0), self._resolutie(ch))
            actief = next((c for c in caps if "dmxRange" in c and c["dmxRange"][0] <= standaard <= c["dmxRange"][1]),
                          caps[0])
            for c in [actief] + caps:
                for alias, doel in (c.get("switchChannels") or {}).items():
                    uit.setdefault(alias, doel)
        return uit

    def _resolutie(self, ch: dict) -> int:
        res = {"8bit": 1, "16bit": 2, "24bit": 3, "32bit": 4}.get(ch.get("dmxValueResolution"))
        return res or 1 + len(ch.get("fineChannelAliases") or [])

    @staticmethod
    def _dmx(waarde, resolutie: int) -> int:
        maximum = 256 ** resolutie - 1
        if isinstance(waarde, str) and waarde.strip().endswith("%"):
            return round(float(waarde.strip()[:-1]) / 100 * maximum)
        try:
            return max(0, min(maximum, int(waarde)))
        except (TypeError, ValueError):
            return 0

    def _kanaal(self, naam_in_mode: str, pixel=None) -> _Kanaal:
        if naam_in_mode in self.beschikbaar:
            ch = self.beschikbaar[naam_in_mode]
            return _Kanaal(naam_in_mode, naam_in_mode, 0, ch, resolutie=self._resolutie(ch))
        if naam_in_mode in self.fijn:
            grof, i = self.fijn[naam_in_mode]
            ch = self.beschikbaar[grof]
            return _Kanaal(naam_in_mode, grof, i, ch, resolutie=self._resolutie(ch))
        if pixel is not None:
            sleutel, sjabloon = pixel
            if sjabloon in self.sjablonen:
                ch = self.sjablonen[sjabloon]
                return _Kanaal(naam_in_mode, naam_in_mode, 0, ch, sleutel, self._resolutie(ch))
            if sjabloon in self.fijn_sjabloon:
                grof, i = self.fijn_sjabloon[sjabloon]
                ch = self.sjablonen[grof]
                return _Kanaal(naam_in_mode, grof.replace("$pixelKey", str(sleutel)), i, ch, sleutel,
                               self._resolutie(ch))
        if naam_in_mode in self.schakel:
            doel = self.schakel[naam_in_mode]
            if doel is None:
                return _Kanaal(naam_in_mode, None)
            ch = self.beschikbaar.get(doel)
            return _Kanaal(naam_in_mode, naam_in_mode, 0, ch, resolutie=self._resolutie(ch) if ch else 1)
        return _Kanaal(naam_in_mode, naam_in_mode)

    def slots(self, mode_raw: dict) -> list:
        """De slots van een OFL-mode, uitgevouwen zoals library._resolve_mode_channels dat doet."""
        uit = []
        for entry in mode_raw.get("channels") or []:
            if entry is None:
                uit.append(_Kanaal("", None))
            elif isinstance(entry, str):
                uit.append(self._kanaal(entry))
            elif isinstance(entry, dict) and entry.get("insert") == "matrixChannels":
                sleutels = _repeat_keys(entry.get("repeatFor"), self.matrix) or ["1"]
                sjablonen = entry.get("templateChannels") or []
                paren = ([(k, t) for t in sjablonen for k in sleutels] if entry.get("channelOrder") == "perChannel"
                         else [(k, t) for k in sleutels for t in sjablonen])
                for k, t in paren:
                    if t is None:   # ongebruikt slot in de matrix (OFL-schema), zoals een null in de mode zelf
                        uit.append(_Kanaal("", None))
                        continue
                    uit.append(self._kanaal(str(t).replace("$pixelKey", str(k)), (str(k), str(t))))
            else:
                uit.append(_Kanaal("", None))
        if not self.beschikbaar:   # voorbeeldfixture: "Pan fine" hoort bij "Pan" als die in de mode staat
            namen = {k.naam for k in uit if k.sleutel}
            for k in uit:
                m = _FIJN.match(k.naam) if k.sleutel else None
                if m and m["basis"] in namen:
                    k.sleutel, k.byte, k.resolutie = m["basis"], int(m["n"] or 1), 1
        return uit

    # ---------------------------------------------------------------- attributen

    def _wiel(self, cap: dict, kanaalnaam: str) -> tuple:
        w = cap.get("wheel") or kanaalnaam
        if isinstance(w, list):
            w = w[0] if w else kanaalnaam
        if w in self.wielen:
            return self.wielen[w]
        laag = kanaalnaam.lower()
        for woord, soort in (("colo", "kleur"), ("gobo", "gobo"), ("prism", "prisma"), ("anim", "animatie")):
            if woord in laag:
                return soort, 1
        return None, None

    def _cap_attribuut(self, cap: dict, kanaalnaam: str) -> tuple:
        """(attribuutsjabloon, voorkeursnummer) voor één OFL-capability."""
        t = cap.get("type")
        if t == "ColorIntensity":
            return KLEUREN.get(cap.get("color"), "Control(n)"), None
        if t in ("WheelSlot", "WheelShake", "WheelSlotRotation", "WheelRotation"):
            soort, n = self._wiel(cap, kanaalnaam)
            if t == "WheelSlotRotation":
                hoek = any(k in cap for k in ("angle", "angleStart"))
                return WIEL.get((soort, "pos" if hoek else "rot"), "Control(n)"), n
            return WIEL.get((soort, "WheelRotation" if t == "WheelRotation" else "WheelSlot"), "Control(n)"), n
        if t in ("Fog", "FogOutput"):
            return ("Haze(n)" if cap.get("fogType") == "Haze" else "Fog(n)"), None
        if t == "ColorTemperature":   # een CTO- of CTB-vlag heet meestal zo; anders kleurcorrectie
            laag = kanaalnaam.lower()
            return ("CTO" if "cto" in laag else "CTB" if "ctb" in laag else "CTC"), None
        if t in ("BladeInsertion", "BladeRotation"):
            blad = cap.get("blade")
            return TYPE[t], BLAD.get(blad) if isinstance(blad, str) else (blad if isinstance(blad, int) else None)
        return TYPE.get(t, "Control(n)"), None

    def cap_naam(self, c: dict, kanaalnaam: str) -> str:
        """Een korte naam voor een OFL-capability; OFL geeft er geen, dus uit de velden afgeleid."""
        if c.get("comment"):
            return str(c["comment"])
        t = c.get("type", "")
        if t in ("WheelSlot", "WheelShake") and isinstance(c.get("slotNumber"), (int, float)):
            w = c.get("wheel") or kanaalnaam
            if isinstance(w, list):
                w = w[0] if w else kanaalnaam
            slots = ((self.raw.get("wheels") or {}).get(w) or {}).get("slots") or []

            def slotnaam(i: int) -> str:
                s = slots[i - 1] if 1 <= i <= len(slots) else {}
                if s.get("name"):
                    return str(s["name"])
                return s.get("type") if s.get("type") in ("Open", "Closed") else f"{s.get('type') or 'Slot'} {i}"

            n = c["slotNumber"]
            basis = slotnaam(int(n)) if float(n).is_integer() else f"{slotnaam(int(n))} / {slotnaam(int(n) + 1)}"
            return basis + (" shake" if t == "WheelShake" else "")
        basis = next((str(c[v]) for v in ("effectName", "effectPreset", "shutterEffect") if c.get(v)), None)
        if basis is None and t == "ColorIntensity" and c.get("color"):
            basis = str(c["color"])
        if basis is None and c.get("colors"):
            basis = "Color " + "/".join(str(x) for x in c["colors"][:3])
        if basis is None:
            basis = re.sub(r"(?<!^)(?=[A-Z])", " ", t).capitalize() or "Range"
        for veld in ("speed", "angle", "brightness", "colorTemperature", "duration", "openPercent", "insertion"):
            if f"{veld}Start" in c and f"{veld}End" in c:
                return f"{basis} {c[veld + 'Start']} - {c[veld + 'End']}"
            if veld in c:
                return f"{basis} {c[veld]}"
        return basis

    def attribuut(self, k: _Kanaal) -> tuple | None:
        """(attribuutsjabloon, voorkeursnummer) voor een kanaal; None als het gereserveerd is."""
        alle = _caps(k.definitie) if k.definitie else []
        if not alle:   # geen definitie of geen capabilities: op de kanaalnaam, zoals bij een voorbeeldfixture
            for patroon, sjabloon in NAAMREGELS:
                if patroon.search(k.naam):
                    return sjabloon, None
            return ("Dimmer" if "Dimmer" in (self.fx.categories or []) else "Control(n)"), None
        caps = [c for c in alle if c.get("type") != "NoFunction"]
        if not caps:
            return None
        maximum = 256 ** k.resolutie - 1
        gewicht, eerste = {}, {}
        for i, c in enumerate(caps):
            lo, hi = c.get("dmxRange", [0, maximum])
            sleutel = self._cap_attribuut(c, k.naam)
            gewicht[sleutel] = gewicht.get(sleutel, 0) + (hi - lo + 1)
            eerste.setdefault(sleutel, i)
        gekozen = max(gewicht, key=lambda s: (gewicht[s], -eerste[s]))
        # Spec (Annex A bij o.a. Color(n)WheelSpin): het attribuut van de LogicalChannel is het hoofdattribuut
        # als dat in hetzelfde kanaal zit. Een kleurwiel met slots en draaien blijft dus Color1.
        hoofd = ATTRIBUTEN.get(gekozen[0], ("",) * 6)[4]
        return next((s for s in gewicht if s[0] == hoofd and s[1] == gekozen[1]), gekozen) if hoofd else gekozen


class _Gdtf:
    """De XML van één fixturetype, opgebouwd terwijl de modes worden doorlopen."""

    def __init__(self, b: _Bouwer, beweegt: bool):
        self.b, self.beweegt = b, beweegt
        self.geo_namen: set = set()
        self.kinderen: dict = {}             # geometrienaam → lijst (soort, naam, model, positie, extra)
        self.bezet: dict = {}                # geometrienaam → {attribuut: set mode-indexen ("*" = alle)}
        self.modes_van: dict = {}            # kanaalsleutel → set mode-indexen waarin het kanaal zit
        self.toewijzing: dict = {}           # kanaalsleutel → (geometrie, attribuut)
        self.attributen: set = set()
        self.modellen: dict = {}
        self.top = self._geometrie("Body", None, "Geometry", "Base" if beweegt else "Body")
        if beweegt:
            self.juk = self._geometrie("Yoke", self.top, "Axis", "Yoke", z=-0.2)
            self.kop = self._geometrie("Head", self.juk, "Axis", "Head", z=-0.4)
        else:
            self.juk = self.kop = self.top
        self._geometrie("Beam", self.kop, "Beam", "Beam", z=-0.1, beam=True)

    def _geometrie(self, gewenst: str, ouder: str | None, soort: str, model: str | None, z: float = 0.0,
                   beam: bool = False, x: float = 0.0, y: float = 0.0) -> str:
        g = _uniek(naam(gewenst), self.geo_namen)
        positie = IDENTITEIT if (x, y, z) == (0.0, 0.0, 0.0) else (
            "{1,0,0," + _getal(x) + "}{0,1,0," + _getal(y) + "}{0,0,1," + _getal(z) + "}{0,0,0,1}")
        self.kinderen.setdefault(ouder, []).append((soort, g, model, positie, beam))
        self.kinderen.setdefault(g, [])
        self.bezet[g] = {}
        return g

    def standaard_geometrie(self, k: _Kanaal, sjabloon: str) -> str:
        if k.pixel is not None:
            gewenst = ("Group " if k.pixel in self.b.groepen else "Pixel ") + k.pixel
            bestaand = next((g for (_, g, _, _, _) in self.kinderen.get(self.kop, []) if g == naam(gewenst)), None)
            if bestaand:
                return bestaand
            if k.pixel in self.b.groepen:
                return self._geometrie(gewenst, self.kop, "Geometry", None)
            x, y, z = self.b.pixelplek.get(k.pixel, (0.0, 0.0, 0.0))
            return self._geometrie(gewenst, self.kop, "Beam", "Pixel", x=x, y=y, z=z - 0.05, beam=True)
        if self.beweegt and sjabloon in ("Pan", "PanRotate"):
            return self.juk
        return self.kop

    def wijs_toe(self, k: _Kanaal, sjabloon: str, voorkeur) -> tuple:
        """(geometrie, attribuut) voor een kanaalsleutel; per fixture, dus in elke mode gelijk.

        Uniek hoeft een attribuut alleen per geometrie binnen één mode (de DMXChannel-naam is
        Geometrie_Attribuut en moet in de mode uniek zijn): twee kanalen die nooit samen in een mode
        zitten, mogen hetzelfde krijgen, zoals een lineair en een preset-kanaal voor kleurtemperatuur."""
        if k.sleutel in self.toewijzing:
            return self.toewijzing[k.sleutel]
        modes = self.modes_van.get(k.sleutel, set())

        def vrij(geo: str, attribuut: str) -> bool:
            al = self.bezet[geo].get(attribuut, set())
            return not al if not modes or "*" in al else not (al & modes)

        geo = self.standaard_geometrie(k, sjabloon)
        if "(n)" in sjabloon:
            n = voorkeur or 1
            while True:
                attribuut = _inst(sjabloon, n)
                if vrij(geo, attribuut):
                    break
                if sjabloon == "Blade(n)A" and vrij(geo, _inst("Blade(n)B", n)):
                    # OFL kent geen hoek A of B; een tweede mes aan dezelfde kant is de tweede hoek.
                    sjabloon, attribuut = "Blade(n)B", _inst("Blade(n)B", n)
                    break
                n += 1
        else:
            attribuut = _inst(sjabloon, 1)
            if not vrij(geo, attribuut):
                geo = self._geometrie(k.sleutel, geo, "Geometry", None)
        self.bezet[geo].setdefault(attribuut, set()).update(modes or {"*"})
        self.attributen.add((sjabloon, attribuut))
        self.toewijzing[k.sleutel] = (geo, attribuut)
        return geo, attribuut


def _kanaal_xml(kanalen_el, offsets: list, geo: str, attribuut: str, k: _Kanaal | None, b: _Bouwer,
                gebruikte_naam: str, fx_physical: dict) -> None:
    """Eén DMXChannel met één LogicalChannel en één ChannelFunction (met ChannelSets)."""
    bytes_ = len(offsets)
    definitie = (k.definitie or {}) if k else {}
    res_ofl = k.resolutie if k else 1

    def schaal(waarde: int) -> int:
        verschil = bytes_ - res_ofl
        return waarde << (8 * verschil) if verschil >= 0 else waarde >> (-8 * verschil)

    hoogtepunt = definitie.get("highlightValue")
    kanaal = ET.SubElement(kanalen_el, "DMXChannel", DMXBreak="1", Offset=",".join(str(o) for o in offsets),
                           Highlight=(f"{schaal(b._dmx(hoogtepunt, res_ofl))}/{bytes_}" if hoogtepunt is not None
                                      else "None"),
                           Geometry=geo)
    logisch = ET.SubElement(kanaal, "LogicalChannel", Attribute=attribuut, Snap="No", Master="None",
                            MibFade="0", DMXChangeTimeLimit="0")
    van, tot = 0.0, 1.0
    caps = _caps(definitie)
    graden = [g for c in caps for g in (_graden(c.get("angleStart", c.get("angle"))),
                                        _graden(c.get("angleEnd", c.get("angle")))) if g is not None]
    if attribuut in ("Pan", "Tilt") and graden:
        span = max(graden) - min(graden)
        van, tot = -span / 2, span / 2
    elif attribuut == "Zoom":
        if graden:
            van, tot = graden[0], graden[-1]
        elif (fx_physical.get("lens") or {}).get("degreesMinMax"):
            van, tot = (float(x) for x in fx_physical["lens"]["degreesMinMax"][:2])
    functie = ET.SubElement(logisch, "ChannelFunction", Name=naam(gebruikte_naam), Attribute=attribuut,
                            OriginalAttribute=gebruikte_naam, DMXFrom=f"0/{bytes_}",
                            Default=f"{schaal(b._dmx(definitie.get('defaultValue', 0), res_ofl))}/{bytes_}",
                            PhysicalFrom=_getal(van), PhysicalTo=_getal(tot), RealFade="0", RealAcceleration="0")
    if len(caps) > 1:
        namen: set = set()
        for c in caps:
            lo = c.get("dmxRange", [0])[0]
            ET.SubElement(functie, "ChannelSet", Name=_uniek(naam(b.cap_naam(c, k.naam if k else ""), "Range"), namen),
                          DMXFrom=f"{schaal(int(lo))}/{bytes_}")


def _fabrikant(fx: Fixture) -> str:
    if fx.manufacturer == "samples":
        return "Generic"
    bestand = Path(fx.source_file).parent.parent / "manufacturers.json"
    try:
        gegevens = json.loads(bestand.read_text(encoding="utf-8"))
        return str(gegevens.get(fx.manufacturer, {}).get("name") or fx.manufacturer)
    except (OSError, ValueError, AttributeError):
        return fx.manufacturer


def maak_gdtf(fx: Fixture) -> GemaaktGdtf:
    """Het GDTF voor een OFL-fixture (of voorbeeldfixture); ValueError als dat niet eenduidig kan."""
    bron = Path(fx.source_file)
    if bron.suffix.lower() != ".json":
        raise ValueError(f"{fx.key}: not an OFL file")
    data = bron.read_bytes()
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as fout:
        raise ValueError(f"{fx.key}: OFL file unreadable ({fout})") from None
    fabrikant = _fabrikant(fx)
    b = _Bouwer(fx, raw, fabrikant)
    modes_raw = raw.get("modes") or []
    if len(modes_raw) != len(fx.modes):
        raise ValueError(f"{fx.key}: {len(modes_raw)} modes in the file, {len(fx.modes)} in the library")
    per_mode = [b.slots(m) for m in modes_raw]
    for m_raw, m, slots in zip(modes_raw, fx.modes, per_mode):
        if len(slots) != m.footprint:   # moet gelijk lopen met library._resolve_mode_channels
            raise ValueError(f"{fx.key}, mode {m.name}: {len(slots)} slots, footprint {m.footprint}")
    attrs = {}
    for slots in per_mode:
        for k in slots:
            if k.sleutel and k.byte == 0 and k.sleutel not in attrs:
                attrs[k.sleutel] = b.attribuut(k)
    beweegt = any(a and a[0] in POSITIE for a in attrs.values())
    kleuren = {a[0] for a in attrs.values() if a}
    cmy = {"ColorAdd_C", "ColorAdd_M", "ColorAdd_Y"} & kleuren and not {"ColorAdd_R", "ColorAdd_G", "ColorAdd_B"} & kleuren
    g = _Gdtf(b, beweegt)

    # Ronde 1: per mode de kanalen (offsets, kanaal, attribuutsjabloon); welk kanaal in welke modes zit.
    plannen = []
    for mi, (m, slots) in enumerate(zip(fx.modes, per_mode)):
        bytes_per: dict = {}
        for slot, k in enumerate(slots, start=1):
            if k.sleutel:
                bytes_per.setdefault(k.sleutel, {})
                if k.byte in bytes_per[k.sleutel]:
                    raise ValueError(f"{fx.key}, mode {m.name}: channel {k.naam} is in the mode twice")
                bytes_per[k.sleutel][k.byte] = (slot, k)
        kanalen = []   # (offsets, _Kanaal met de sleutel als identiteit, definitie-kanaal of None, sjabloon, voorkeur)
        for slot, k in enumerate(slots, start=1):
            if not k.sleutel:
                continue
            per_byte = bytes_per[k.sleutel]
            if 0 not in per_byte:   # een fijn slot zonder het grove: een eigen kanaal
                kanalen.append(([slot], _Kanaal(k.naam, k.naam, 0, None), None, "Control(n)", None))
                continue
            if k.byte != 0:
                continue   # komt mee met het grove slot
            offsets, i = [], 0
            while i in per_byte:
                offsets.append(per_byte[i][0])
                i += 1
            for extra in sorted(set(per_byte) - set(range(i))):   # fijn^2 zonder fijn: ook een eigen kanaal
                s, kk = per_byte[extra]
                kanalen.append(([s], _Kanaal(kk.naam, kk.naam, 0, None), None, "Control(n)", None))
            gekozen = attrs.get(k.sleutel)
            if gekozen is None:
                continue   # gereserveerd (alleen NoFunction): een gat
            sjabloon, voorkeur = gekozen
            kanalen.append((offsets, k, k, CMY.get(sjabloon, sjabloon) if cmy else sjabloon, voorkeur))
        for _, k, _, _, _ in kanalen:
            g.modes_van.setdefault(k.sleutel, set()).add(mi)
        plannen.append(kanalen)

    # Ronde 2: attributen toewijzen (per kanaal, dus in elke mode gelijk) en de XML schrijven.
    modes_el = ET.Element("DMXModes")
    mode_namen: set = set()
    mode_map = {}
    for m, slots, kanalen in zip(fx.modes, per_mode, plannen):
        mode_naam = _uniek(naam(m.name, "Mode"), mode_namen)
        mode_map[m.name] = mode_naam
        omschrijving = m.name + (f" ({m.short_name})" if m.short_name and m.short_name != m.name else "")
        mode_el = ET.SubElement(modes_el, "DMXMode", Name=mode_naam, Description=omschrijving, Geometry=g.top)
        kanalen_el = ET.SubElement(mode_el, "DMXChannels")
        gedekt = set()   # slots met een DMXChannel
        for offsets, k, definitie_k, sjabloon, voorkeur in kanalen:
            geo, attribuut = g.wijs_toe(k, sjabloon, voorkeur)
            _kanaal_xml(kanalen_el, offsets, geo, attribuut, definitie_k, b, k.sleutel, fx.physical)
            gedekt.update(offsets)
        if max(gedekt | {0}) < len(slots):
            # Gat achteraan (of alleen gaten): één NoFeature-kanaal op het laatste slot houdt de footprint
            # gelijk. Geen enkel kanaal krijgt NoFeature als attribuut, dus dit blijft uniek in de mode.
            ET.SubElement(ET.SubElement(ET.SubElement(kanalen_el, "DMXChannel", DMXBreak="1", Offset=str(len(slots)),
                                                      Highlight="None", Geometry=g.kop),
                                        "LogicalChannel", Attribute="NoFeature", Snap="No", Master="None",
                                        MibFade="0", DMXChangeTimeLimit="0"),
                          "ChannelFunction", Name="Reserved", Attribute="NoFeature", OriginalAttribute="",
                          DMXFrom="0/1", Default="0/1", PhysicalFrom=_getal(0), PhysicalTo=_getal(1),
                          RealFade="0", RealAcceleration="0")
            g.attributen.add(("NoFeature", "NoFeature"))
        ET.SubElement(mode_el, "Relations")
        ET.SubElement(mode_el, "FTMacros")

    root = _fixturetype(fx, raw, data, fabrikant, g, modes_el)
    ET.indent(root, space="  ")
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo("description.xml", date_time=ZIP_TIJD)
        info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
        z.writestr(info, xml)
    bestandsnaam = re.sub(r'[\\/:*?"<>|]', "-", f"{naam(fabrikant)}@{naam(fx.name)}@showtools-ofl.gdtf")  # ook Windows
    return GemaaktGdtf(bestandsnaam=bestandsnaam, data=buf.getvalue(), modes=mode_map,
                       type_naam=naam(fx.name), fabrikant=fabrikant)


def _fixturetype(fx: Fixture, raw: dict, data: bytes, fabrikant: str, g: _Gdtf, modes_el) -> ET.Element:
    root = ET.Element("GDTF", DataVersion="1.2")
    vingerafdruk = hashlib.sha256(data).hexdigest()
    ft = ET.SubElement(root, "FixtureType", Name=naam(fx.name), ShortName=str(raw.get("shortName") or fx.name),
                       LongName=fx.name, Manufacturer=fabrikant,
                       Description=(f"Generated by showtools from Open Fixture Library data ({fx.key}; OFL is "
                                    "MIT-licensed). Not a manufacturer file: the attributes are mapped from the "
                                    "OFL capabilities."),
                       FixtureTypeID=str(uuid.uuid5(NAMESPACE, f"{fx.key}#{vingerafdruk}#{GENERATOR}")).upper(),
                       Thumbnail="", RefFT="", CanHaveChildren="Yes")

    # Attributen: de gebruikte, plus hun MainAttribute (die moet bestaan, het XSD controleert dat).
    definities = {}
    wachtrij = sorted(g.attributen, key=lambda x: x[1])
    while wachtrij:
        sjabloon, attribuut = wachtrij.pop(0)
        if attribuut in definities:
            continue
        n = re.search(r"\d+", attribuut[len(sjabloon.split("(")[0]):]) if "(n)" in sjabloon else None
        nummer = int(n.group()) if n else 1
        pretty, feature, eenheid, groep, hoofd, kleur = ATTRIBUTEN[sjabloon]
        definities[attribuut] = (_inst(pretty, nummer), feature, eenheid, _inst(groep, nummer),
                                 _inst(hoofd, nummer), kleur)
        if hoofd:
            wachtrij.append((hoofd, _inst(hoofd, nummer)))
    ad = ET.SubElement(ft, "AttributeDefinitions")
    groepen = ET.SubElement(ad, "ActivationGroups")
    for groep in sorted({d[3] for d in definities.values() if d[3]}):
        ET.SubElement(groepen, "ActivationGroup", Name=groep)
    features: dict = {}
    for d in definities.values():
        fg, f = d[1].split(".")
        features.setdefault(fg, set()).add(f)
    fgs = ET.SubElement(ad, "FeatureGroups")
    for fg in sorted(features):
        el = ET.SubElement(fgs, "FeatureGroup", Name=fg, Pretty=fg)
        for f in sorted(features[fg]):
            ET.SubElement(el, "Feature", Name=f)
    attrs_el = ET.SubElement(ad, "Attributes")
    for attribuut in sorted(definities):
        pretty, feature, eenheid, groep, hoofd, kleur = definities[attribuut]
        velden = {"Name": attribuut, "Pretty": pretty}
        if groep:
            velden["ActivationGroup"] = groep
        velden["Feature"] = feature
        if hoofd:
            velden["MainAttribute"] = hoofd
        velden["PhysicalUnit"] = eenheid or "None"
        if kleur:
            velden["Color"] = kleur
        ET.SubElement(attrs_el, "Attribute", velden)

    ET.SubElement(ft, "Wheels")
    fysiek = fx.physical or {}
    pd = ET.SubElement(ft, "PhysicalDescriptions")
    if isinstance(fysiek.get("weight"), (int, float)) and fysiek["weight"] > 0:
        ET.SubElement(ET.SubElement(pd, "Properties"), "Weight", Value=_getal(float(fysiek["weight"])))

    maat = fysiek.get("dimensions") if isinstance(fysiek.get("dimensions"), list) and len(fysiek.get("dimensions")) == 3 else None
    b_, h_, d_ = ((float(x) / 1000 for x in maat) if maat else (0.3, 0.3, 0.3))
    modellen = ET.SubElement(ft, "Models")
    if g.beweegt:
        maten = {"Base": (b_, d_, h_ * 0.25, "Base1_1"), "Yoke": (b_, d_ * 0.3, h_ * 0.45, "Yoke"),
                 "Head": (b_ * 0.7, d_ * 0.7, h_ * 0.5, "Head")}
    else:
        maten = {"Body": (b_, d_, h_, "Cube")}
    maten["Beam"] = (min(b_, d_) * 0.5, min(b_, d_) * 0.5, 0.01, "Cylinder")
    maten["Pixel"] = (0.02, 0.02, 0.01, "Cube")
    for mnaam, (lengte, breedte, hoogte, primitief) in maten.items():
        ET.SubElement(modellen, "Model", Name=mnaam, Length=_getal(lengte), Width=_getal(breedte),
                      Height=_getal(hoogte), PrimitiveType=primitief)

    geometrieen = ET.SubElement(ft, "Geometries")
    lamp = {"LED": "LED", "Halogen": "Halogen", "Tungsten": "Tungsten", "Incandescent": "Tungsten"}
    bulb, lens = fysiek.get("bulb") or {}, fysiek.get("lens") or {}

    def bouw(ouder_el, ouder_naam):
        for soort, gnaam, model, positie, beam in g.kinderen.get(ouder_naam, []):
            velden = {"Name": gnaam, "Position": positie}
            if model:
                velden["Model"] = model
            if beam and gnaam == "Beam":
                # Alleen wat OFL weet; lees_gdtf neemt Beam-waarden als meting over.
                if isinstance(fysiek.get("power"), (int, float)) and fysiek["power"] > 0:
                    velden["PowerConsumption"] = _getal(float(fysiek["power"]))
                if isinstance(bulb.get("lumens"), (int, float)) and bulb["lumens"] > 0:
                    velden["LuminousFlux"] = _getal(float(bulb["lumens"]))
                if isinstance(bulb.get("colorTemperature"), (int, float)) and bulb["colorTemperature"] > 0:
                    velden["ColorTemperature"] = _getal(float(bulb["colorTemperature"]))
                if lamp.get(bulb.get("type")):
                    velden["LampType"] = lamp[bulb["type"]]
                hoeken = lens.get("degreesMinMax")
                if isinstance(hoeken, list) and hoeken and all(isinstance(x, (int, float)) for x in hoeken):
                    velden["BeamAngle"] = _getal(float(min(hoeken)))
            el = ET.SubElement(ouder_el, soort, velden)
            bouw(el, gnaam)

    bouw(geometrieen, None)
    ft.append(modes_el)
    revisies = ET.SubElement(ft, "Revisions")
    meta = raw.get("meta") or {}
    datum = str(meta.get("lastModifyDate") or meta.get("createDate") or "2026-01-01")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", datum):
        datum = "2026-01-01"
    ET.SubElement(revisies, "Revision", Text=f"{GENERATOR}: generated from OFL {fx.key}", Date=f"{datum}T00:00:00",
                  UserID="0")
    ET.SubElement(ft, "FTPresets")
    ET.SubElement(ft, "Protocols")
    return root
