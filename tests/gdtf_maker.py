"""Bouwt synthetische GDTF- en MVR-bestanden voor de tests, naar de spec-voorbeelden.

Geen echte fabrikantbestanden: die hebben een onduidelijke licentie.
De structuur volgt GDTF 1.2 (DIN SPEC 15800) en MVR 1.6 (DIN SPEC 15801).
"""
from __future__ import annotations

import io
import zipfile


def gdtf_xml(name="Test Spot", manufacturer="Acme", geometries="", modes="", physical="",
             version="1.2") -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<GDTF DataVersion="{version}">
  <FixtureType Name="{name}" ShortName="TS" LongName="{name} long" Manufacturer="{manufacturer}"
               Description="test" FixtureTypeID="00000000-0000-0000-0000-000000000001">
    <AttributeDefinitions/>
    <PhysicalDescriptions>{physical}</PhysicalDescriptions>
    <Geometries>{geometries}</Geometries>
    <DMXModes>{modes}</DMXModes>
  </FixtureType>
</GDTF>"""


def kanaal(geometry: str, attribute: str, offset: str | None = "1", dmx_break: str = "1",
           zoom: tuple[float, float] | None = None) -> str:
    """Een DMXChannel met één LogicalChannel; offset None = virtueel (geen Offset-attribuut)."""
    off = f' Offset="{offset}"' if offset is not None else ""
    functie = (f'<ChannelFunction Name="{attribute} 1" Attribute="{attribute}" DMXFrom="0/1"'
               + (f' PhysicalFrom="{zoom[0]}" PhysicalTo="{zoom[1]}"' if zoom else "") + "/>")
    return (f'<DMXChannel DMXBreak="{dmx_break}"{off} Geometry="{geometry}">'
            f'<LogicalChannel Attribute="{attribute}">{functie}</LogicalChannel></DMXChannel>')


def mode(name: str, geometry: str, kanalen: str) -> str:
    return f'<DMXMode Name="{name}" Geometry="{geometry}"><DMXChannels>{kanalen}</DMXChannels></DMXMode>'


def gdtf_bytes(xml: str, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("description.xml", xml)
        for naam, data in (extra or {}).items():
            z.writestr(naam, data)
    return buf.getvalue()


def mvr_bytes(scene_xml: str, bestanden: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("GeneralSceneDescription.xml", scene_xml)
        for naam, data in bestanden.items():
            z.writestr(naam, data)
    return buf.getvalue()


def scene_xml(children: str, ver_minor: int = 6, laag_matrix: str | None = None) -> str:
    matrix_xml = f"<Matrix>{laag_matrix}</Matrix>" if laag_matrix is not None else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<GeneralSceneDescription verMajor="1" verMinor="{ver_minor}" provider="showtools-test" providerVersion="1">
  <Scene>
    <Layers>
      <Layer uuid="00000000-0000-0000-0000-0000000000aa" name="Rig">{matrix_xml}
        <ChildList>{children}</ChildList>
      </Layer>
    </Layers>
  </Scene>
</GeneralSceneDescription>"""


def mvr_fixture(name: str, fixture_id: str, spec: str | None, mode_naam: str,
                adressen: list[tuple[int, str]], uuid: str, children: str = "",
                matrix: str | None = None) -> str:
    spec_xml = f"<GDTFSpec>{spec}</GDTFSpec>" if spec is not None else ""
    matrix_xml = f"<Matrix>{matrix}</Matrix>" if matrix is not None else ""
    adres_xml = "".join(f'<Address break="{b}">{a}</Address>' for b, a in adressen)
    kind = f"<ChildList>{children}</ChildList>" if children else ""
    return (f'<Fixture uuid="{uuid}" name="{name}">{matrix_xml}{spec_xml}<GDTFMode>{mode_naam}</GDTFMode>'
            f'<FixtureID>{fixture_id}</FixtureID><FixtureIDNumeric>0</FixtureIDNumeric><UnitNumber>0</UnitNumber>'
            f'<Addresses>{adres_xml}</Addresses>{kind}</Fixture>')
