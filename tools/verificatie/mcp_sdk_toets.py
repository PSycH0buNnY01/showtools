#!/usr/bin/env python3
"""De showtools-MCP-server als echt proces, aangestuurd door de officiële Python-SDK van MCP.

Onafhankelijk orakel: de client is niet van ons. Draai met twee SDK-versies, elk op een vaste versie
(een nieuwe versie is een bewuste stap: ophogen en opnieuw draaien):
  uv run --no-project --with 'mcp==1.30.0' python tools/verificatie/mcp_sdk_toets.py  # 1.x: alleen initialize (legacy)
  uv run --no-project --with 'mcp==2.3.0'  python tools/verificatie/mcp_sdk_toets.py  # 2.x: server/discover-probe (modern)
Met 2.x ook mode="legacy" (expliciet initialize), zodat beide tijdperken via één SDK getoetst zijn.
"""
from __future__ import annotations

import asyncio
import importlib.metadata
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
SDK = importlib.metadata.version("mcp")
GROOT = int(SDK.split(".")[0])

from mcp import StdioServerParameters  # noqa: E402

fouten: list[str] = []


def eis(voorwaarde: bool, tekst: str) -> None:
    print(("  ok   " if voorwaarde else "  FAIL ") + tekst)
    if not voorwaarde:
        fouten.append(tekst)


def structured(r):
    return getattr(r, "structured_content", None) or getattr(r, "structuredContent", None)


def is_fout(r) -> bool:
    return bool(getattr(r, "is_error", None) or getattr(r, "isError", None))


def verwacht_uit_ruwe_json(woord: str, min_beam: float) -> set[str]:
    """Onafhankelijk van lib/: de OFL-JSON zelf lezen en het filter met de hand toepassen."""
    keys = set()
    for map_ in (REPO / "data" / "ofl" / "fixtures", REPO / "data" / "samples"):
        for pad in map_.rglob("*.json"):
            if pad.name == "manufacturers.json":
                continue
            try:
                raw = json.loads(pad.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if "name" not in raw or "modes" not in raw:
                continue
            fabrikant = pad.parent.name if pad.parent != map_ else "samples"
            tekst = [raw["name"].lower(), fabrikant.lower(), *(c.lower() for c in raw.get("categories", []))]
            deg = ((raw.get("physical") or {}).get("lens") or {}).get("degreesMinMax")
            if any(woord in t for t in tekst) and deg and len(deg) == 2 and float(deg[1]) >= min_beam:
                keys.add(f"{fabrikant}/{pad.stem}")
    return keys


async def scenario(sessie_of_client, naam: str, plannen: Path, versie_verwacht: str) -> None:
    print(f"== {naam}")
    s = sessie_of_client
    versie = getattr(s, "protocol_version", None)
    if versie is None and hasattr(s, "session"):
        versie = getattr(s.session, "protocol_version", None)
    eis(versie == versie_verwacht, f"protocol version {versie!r} (expected {versie_verwacht})")

    tools = (await s.list_tools()).tools
    namen = [t.name for t in tools]
    eis(len(namen) == 11 and "patch_add" in namen and "throw" in namen, f"{len(namen)} tools: {', '.join(namen)}")

    r = await s.call_tool("search", {"query": "wash", "min_beam": 40, "limit": 500})
    sc = structured(r)
    verwacht = verwacht_uit_ruwe_json("wash", 40)
    eis(not is_fout(r) and sc and {f["key"] for f in sc["fixtures"]} == verwacht and sc["total"] == len(verwacht),
        f"search wash, zoom up to ≥40°: {sc and sc['total']} hits, the raw OFL JSON says {len(verwacht)}")
    eis(json.loads(r.content[0].text) == sc, "same data as the text block")
    r = await s.call_tool("search", {"query": "wash", "min_beam": 40, "limit": 3})
    eis(structured(r)["shown"] == 3 and len(structured(r)["fixtures"]) == 3, "limit 3 gives 3")

    r = await s.call_tool("throw", {"fixture": "samples/generic-spot", "distance": 12, "diameter": 4})
    sc = structured(r)
    # 2 · atan(2/12) = 18,92°, binnen 12–30°.
    eis(not is_fout(r) and abs(sc["for_diameter"]["angle"] - 18.925) < 0.01 and sc["for_diameter"]["fits"],
        f"throw 4 m at 12 m: {sc and round(sc['for_diameter']['angle'], 3)}°")

    r = await s.call_tool("show", {"fixture": "Generic"})
    sc = structured(r)
    samples = {f"samples/{p.stem}" for p in (REPO / "data" / "samples").glob("*.json")}
    eis(is_fout(r) and samples <= {k["key"] for k in sc["candidates"]} and sc["count"] >= len(samples),
        f"show 'Generic': error with {sc and sc['count']} candidates, the {len(samples)} samples among them")

    r = await s.call_tool("search", {"kleur": "rood"})
    eis(is_fout(r) and "kleur" in r.content[0].text, "unknown argument: isError with the reason")

    plan = f"SDK {GROOT}"
    eis(not is_fout(await s.call_tool("patch_new", {"plan": plan})), f"patch_new {plan!r}")
    r = await s.call_tool("patch_add", {"plan": plan, "fixture": "samples/generic-spot", "mode": "16ch",
                                        "count": 4, "position": [-3, 0, 6], "step": [2, 0, 0]})
    sc = structured(r)
    eis(not is_fout(r) and [e["address"] for e in sc["added"]] == [1, 17, 33, 49]
        and sc["added"][3]["position"] == [3, 0, 6], "4 spots at 1/17/33/49, the fourth at x = 3 m")
    r = await s.call_tool("patch_add", {"plan": plan, "fixture": "samples/generic-ledpar", "mode": "8ch",
                                        "address": 60})
    eis(is_fout(r) and "overlap" in r.content[0].text, "overlap refused")
    r = await s.call_tool("export", {"plan": plan, "console": "mvr"})
    sc = structured(r)
    eis(not is_fout(r) and Path(sc["file"]).is_file() and sc["fixtures"] == 4 and sc["warnings"] == [],
        f"export mvr: {sc and Path(sc['file']).name}")
    eis(Path(sc["file"]).resolve().parent == plannen.resolve(), "the file is in the plans directory")


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        params = StdioServerParameters(command=sys.executable,
                                       args=[str(REPO / "showtools.py"), "mcp", "--plans", tmp])
        if GROOT == 1:
            from mcp import ClientSession
            from mcp.client.stdio import stdio_client
            async with stdio_client(params) as (lees, schrijf):
                async with ClientSession(lees, schrijf) as sessie:
                    init = await sessie.initialize()
                    eis(init.serverInfo.name == "showtools", f"serverInfo {init.serverInfo.name} {init.serverInfo.version}")
                    sessie.protocol_version = init.protocolVersion
                    await sessie.send_ping()
                    print("  ok   ping")
                    await scenario(sessie, f"SDK {SDK}: initialize", Path(tmp), "2025-11-25")
        else:
            from mcp import Client
            async with Client(params) as client:  # mode="auto": server/discover-probe
                await scenario(client, f"SDK {SDK}: auto (server/discover)", Path(tmp), "2026-07-28")
            with tempfile.TemporaryDirectory() as tmp2:
                params2 = StdioServerParameters(command=sys.executable,
                                                args=[str(REPO / "showtools.py"), "mcp", "--plans", tmp2])
                async with Client(params2, mode="legacy") as client:
                    await scenario(client, f"SDK {SDK}: legacy (initialize)", Path(tmp2), "2025-11-25")
    print(f"{'ALL PASSED' if not fouten else str(len(fouten)) + ' ERROR(S)'} (SDK {SDK})")
    sys.exit(1 if fouten else 0)


asyncio.run(main())
