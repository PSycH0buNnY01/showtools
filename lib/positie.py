"""positie.py — waar een fixture hangt, gelezen en geschreven als MVR-Matrix.

Bron: MVR 1.6 (DIN SPEC 15801, mvrdevelopment/spec @098d379), "Node Definition: Matrix":
  * rechtshandig, Z omhoog, 1 eenheid = 1 mm;
  * een 4x3-matrix, geschreven als {u1,u2,u3}{v1,v2,v3}{w1,w2,w3}{o1,o2,o3} (het patroon
    `matrixtype` in mvr.xsd);
  * een object ligt in het coördinatenstelsel van zijn ouder (groep, truss, laag).
Zo rekent libMVRgdtf ook (VWTransformMatrix::TransformPoint): een punt p van het object ligt
in de ouder op p·[u; v; w] + o. Een kind in de zaal is dus kind × ouder × … × laag.

In een plan staat de positie in meter, [x, y, z], net als de afstand in de throw-calculator.
De stand staat in `orientation`: de drie assen van de fixture in de zaal, [u, v, w]. Zonder
stand hangt de fixture recht (assen gelijk aan de zaal). Waar het nulpunt ligt kiest de
gebruiker; de spec legt dat niet vast.
"""
from __future__ import annotations

import math
import re

Matrix = tuple  # ((u1,u2,u3), (v1,v2,v3), (w1,w2,w3), (o1,o2,o3)), offset in mm

IDENTITEIT = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
# Eerst de vier groepen (lineair), dan per getal een eenduidig patroon. De eerste versie deed
# alles in één regex met twaalf keer \d+\.?\d* ("123" past als "1"+"23", "12"+"3", …): op een
# lange string met één fout teken aan het eind backtrackte die catastrofaal (ReDoS); zie
# test_geen_regex_valkuil_bij_lange_getallen. ASCII: het XSD-patroon `matrixtype` zegt [0-9].
_GETAL = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", re.ASCII)
_VIER_GROEPEN = re.compile(r"\{([^{}]*)\}\{([^{}]*)\}\{([^{}]*)\}\{([^{}]*)\}")


def _nul(x: float) -> float:
    """Geen -0.0 in een plan of een MVR."""
    return 0.0 if x == 0 else x


def lees_matrix(tekst: str | None) -> Matrix | None:
    """Een MVR-matrix als vier rijen van drie getallen, of None als de tekst geen matrix is.

    Witruimte rond haakjes en komma's telt niet mee, binnen een getal wel: "1 0" is geen 10 maar
    geen getal (nooit gokken). Een exponent mag (Capture schrijft 8.53590478e-08).
    """
    schoon = "".join(deel.strip() for deel in re.split(r"([{},])", tekst or ""))
    groepen = _VIER_GROEPEN.fullmatch(schoon)
    if not groepen:
        return None
    rijen = []
    for groep in groepen.groups():
        delen = groep.split(",")
        if len(delen) != 3 or not all(_GETAL.fullmatch(d) for d in delen):
            return None
        rijen.append(tuple(float(d) for d in delen))
    if not all(math.isfinite(x) for rij in rijen for x in rij):
        return None
    return tuple(rijen)


def matrix_tekst(m: Matrix) -> str:
    """Een matrix zoals de MVR hem schrijft: zes decimalen, geen exponent (past op het XSD-patroon)."""
    return "".join("{" + ",".join(f"{_nul(round(x, 6)):.6f}" for x in rij) + "}" for rij in m)


def _rij_maal(rij, m: Matrix) -> tuple:
    """Een rijvector maal de 3x3 van `m` (de assen u, v, w)."""
    return tuple(rij[0] * m[0][k] + rij[1] * m[1][k] + rij[2] * m[2][k] for k in range(3))


def samenstellen(ouder: Matrix, kind: Matrix) -> Matrix:
    """De matrix van `kind` in het stelsel waar `ouder` in ligt (kind × ouder)."""
    assen = tuple(_rij_maal(kind[i], ouder) for i in range(3))
    oorsprong = tuple(a + b for a, b in zip(_rij_maal(kind[3], ouder), ouder[3]))
    return assen + (oorsprong,)


def naar_plan(m: Matrix) -> dict:
    """{"position": [x, y, z] in meter} en, als de fixture niet recht hangt, "orientation"."""
    velden = {"position": [_nul(round(x / 1000, 9)) for x in m[3]]}
    assen = [[_nul(round(x, 9)) for x in rij] for rij in m[:3]]
    if any(abs(a - b) > 1e-9 for rij, ident in zip(assen, IDENTITEIT) for a, b in zip(rij, ident)):
        velden["orientation"] = assen
    return velden


def uit_plan(positie, orientatie=None) -> Matrix:
    """De MVR-matrix (offset in mm) bij een positie in meter en een optionele stand."""
    assen = tuple(tuple(float(x) for x in rij) for rij in orientatie) if orientatie else IDENTITEIT
    return assen + (tuple(float(x) * 1000 for x in positie),)


def _getal(x) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise ValueError(f"{x!r} is not a finite number")
    return _nul(float(x))


def controleer_xyz(waarde) -> list[float]:
    """Een positie uit JSON of een plan: precies drie eindige getallen (meter)."""
    if not isinstance(waarde, (list, tuple)) or len(waarde) != 3:
        raise ValueError(f"position must be [x, y, z] in meters, not {waarde!r}")
    try:
        return [_getal(x) for x in waarde]
    except ValueError as e:
        raise ValueError(f"position must be [x, y, z] in meters: {e}") from None


def controleer_orientatie(waarde) -> list[list[float]]:
    """Een stand uit een plan: drie assen van drie eindige getallen."""
    fout = ValueError(f"orientation must be three axes [u, v, w] of three numbers, not {waarde!r}")
    if not isinstance(waarde, (list, tuple)) or len(waarde) != 3:
        raise fout
    assen = []
    for rij in waarde:
        if not isinstance(rij, (list, tuple)) or len(rij) != 3:
            raise fout
        try:
            assen.append([_getal(x) for x in rij])
        except ValueError:
            raise fout from None
    return assen


def tekst_m(positie) -> str:
    """'2, 0, 6.5 m' voor een overzicht (millimeters nauwkeurig)."""
    def kort(x: float) -> str:
        s = f"{x:.3f}".rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s
    return ", ".join(kort(x) for x in positie) + " m"


def afronden(x: float) -> float:
    """Op een micrometer: 0.1 + 0.2 wordt 0.3 in een plan, niet 0.30000000000000004."""
    return _nul(round(x, 6))
