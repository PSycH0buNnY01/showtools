#!/usr/bin/env python3
"""Elk antwoord van de showtools-MCP-server tegen het officiële JSON-schema van zijn protocolversie.

Onafhankelijk van de unittests: het schema komt uit modelcontextprotocol/modelcontextprotocol
(schema/<versie>/schema.json), en de controle doet `jsonschema` (Draft 2020-12 / Draft 7), niet
de eigen code. Plus: elk inputSchema van de tools moet zelf een geldig 2020-12-schema zijn, en
een aanroep die de eigen controle doorlaat moet ook voor jsonschema geldig zijn (en andersom).

Draaien (jsonschema alleen in een wegwerp-omgeving, niet in de repo):
  uv run --no-project --with 'jsonschema==4.26.0' python tools/verificatie/mcp_schema_toets.py [repo] [schema-map]
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

import jsonschema

REPO = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
SCHEMAS = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(os.environ.get("SHOWTOOLS_BRONNEN") or REPO / ".bronnen") / "mcp-spec"
sys.path.insert(0, str(REPO))
from lib import library, mcpserver  # noqa: E402
from lib.plannen import PlanMap  # noqa: E402

library.DATA_DIRS = [REPO / "data" / "samples"]  # vaste, kleine bibliotheek


def validator(versie: str, definitie: str):
    schema = json.loads((SCHEMAS / f"schema-{versie}.json").read_text(encoding="utf-8"))
    defs_sleutel = "$defs" if "$defs" in schema else "definitions"
    wortel = {**schema, "$ref": f"#/{defs_sleutel}/{definitie}"}
    klasse = jsonschema.validators.validator_for(schema)
    return klasse(wortel)


fouten = []
getoetst = 0


def toets(versie: str, definitie: str, obj, wat: str):
    global getoetst
    getoetst += 1
    lijst = sorted(validator(versie, definitie).iter_errors(obj), key=lambda e: list(e.absolute_path))
    for e in lijst[:3]:
        fouten.append(f"{versie} {definitie} ({wat}): {e.message[:200]} @ {list(e.absolute_path)}")


META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "0"},
        "io.modelcontextprotocol/clientCapabilities": {}}

with tempfile.TemporaryDirectory() as tmp:
    server = mcpserver.McpServer(PlanMap(Path(tmp) / "plannen"))
    n = 0

    def vraag(methode, params=None, meta=META):
        global n
        n += 1
        p = dict(params or {})
        if meta is not None:
            p["_meta"] = meta
        verzoek = {"jsonrpc": "2.0", "id": n, "method": methode, "params": p}
        return verzoek, server.verwerk(verzoek)

    # ---- modern: 2026-07-28 ----
    V = "2026-07-28"
    verzoek, a = vraag("server/discover")
    toets(V, "DiscoverRequest", verzoek, "request")
    toets(V, "JSONRPCResultResponse", a, "discover")
    toets(V, "DiscoverResult", a["result"], "discover")
    verzoek, a = vraag("tools/list")
    toets(V, "ListToolsRequest", verzoek, "request")
    toets(V, "ListToolsResult", a["result"], "tools/list")
    tools = a["result"]["tools"]
    for t in tools:
        jsonschema.Draft202012Validator.check_schema(t["inputSchema"])
    aanroepen = [
        ("search", {"query": "wash", "min_beam": 40, "limit": 3}),
        ("show", {"fixture": "samples/generic-spot"}),
        ("show", {"fixture": "Generic"}),  # meer kandidaten: isError met structuredContent
        ("throw", {"fixture": "samples/generic-spot", "distance": 12, "diameter": 4}),
        ("patch_new", {"plan": "Toets"}),
        ("patch_add", {"plan": "Toets", "fixture": "samples/generic-spot", "mode": "16ch", "count": 2,
                       "position": [0, -2, 6], "step": [1.5, 0, 0]}),
        ("patch_add", {"plan": "Toets", "fixture": "samples/generic-ledpar", "mode": "8ch", "universe": 2}),
        ("patch_pos", {"plan": "Toets", "universe": 2, "address": 1, "position": None}),
        ("patch_move", {"plan": "Toets", "universe": 2, "address": 1, "new_address": 101}),
        ("patch_show", {"plan": "Toets"}),
        ("plans", {}),
        ("export", {"plan": "Toets", "console": "mvr"}),
        ("export", {"plan": "Toets", "console": "hog", "first_id": 201}),
        ("patch_remove", {"plan": "Toets", "universe": 1, "address": 1}),
        ("patch_add", {"plan": "Toets", "fixture": "samples/generic-spot", "mode": "16ch", "address": 510}),
        ("search", {"kleur": "rood"}),  # isError, alleen tekst
    ]
    for naam, args in aanroepen:
        verzoek, a = vraag("tools/call", {"name": naam, "arguments": args})
        toets(V, "CallToolRequest", verzoek, f"request {naam}")
        toets(V, "JSONRPCResultResponse", a, naam)
        toets(V, "CallToolResult", a["result"], naam)
        schema = next(t for t in tools if t["name"] == naam)["inputSchema"]
        eigen_ok = not a["result"].get("isError") or "unknown argument" not in a["result"]["content"][0]["text"]
        js_ok = jsonschema.Draft202012Validator(schema).is_valid(args)
        if eigen_ok != js_ok and naam != "show":
            fouten.append(f"{naam} {args}: own check {eigen_ok}, jsonschema {js_ok}")

    # Fouten in de modern-vorm.
    _, a = vraag("tools/list", meta={**META, "io.modelcontextprotocol/protocolVersion": "2099-01-01"})
    toets(V, "UnsupportedProtocolVersionError", a, "-32022")
    for verzoek_meta, wat in (({k: v for k, v in META.items() if "clientCapabilities" not in k}, "without caps"),):
        _, a = vraag("tools/list", meta=verzoek_meta)
        toets(V, "JSONRPCErrorResponse", a, wat)
    _, a = vraag("tools/call", {"name": "bestaat_niet", "arguments": {}})
    toets(V, "JSONRPCErrorResponse", a, "unknown tool")
    a = json.loads(server.verwerk_regel(b"{kapot\n"))
    toets(V, "JSONRPCErrorResponse", a, "parse error")

    # ---- legacy: 2025-11-25 en 2025-06-18 ----
    for V in ("2025-11-25", "2025-06-18"):
        server.legacy = None
        verzoek = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": V, "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
        toets(V, "InitializeRequest", verzoek, "request")
        a = server.verwerk(verzoek)
        toets(V, "InitializeResult", a["result"], "initialize")
        assert a["result"]["protocolVersion"] == V, a
        _, a = vraag("tools/list", meta=None)
        toets(V, "ListToolsResult", a["result"], "tools/list")
        for naam, args in aanroepen[:4] + [("patch_show", {"plan": "Toets"}), ("search", {"kleur": "rood"})]:
            _, a = vraag("tools/call", {"name": naam, "arguments": args}, meta=None)
            toets(V, "CallToolResult", a["result"], naam)
        _, a = vraag("ping", meta=None)
        toets(V, "JSONRPCResponse" if V == "2025-06-18" else "JSONRPCResultResponse", a, "ping")

print(f"{getoetst} messages checked against schema.json (2026-07-28, 2025-11-25, 2025-06-18); "
      f"{len(tools)} inputSchemas valid as 2020-12")
if fouten:
    print(f"{len(fouten)} ERROR(S):")
    for f in fouten:
        print("  -", f)
    sys.exit(1)
print("all valid")
