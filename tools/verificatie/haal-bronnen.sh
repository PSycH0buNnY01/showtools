#!/bin/bash
# Haal de bestanden van buiten op die de controletoetsen van showtools gebruiken (sinds 13 okt 2026
# ook het GDTF-XSD voor de GDTF's die showtools uit OFL-data maakt).
# Ze gaan niet de repo in: de XSD's hebben geen licentie, en de rest is alleen voor de toets.
# Elk bestand staat vast op een commit, met de sha256 van de bestanden waartegen op
# 2026-10-02 (gdtf.xsd: 2026-10-13) getoetst is. Klopt een sha256 niet, dan stopt het script.
#
# Gebruik: tools/verificatie/haal-bronnen.sh [doelmap]
#   doelmap: standaard $SHOWTOOLS_BRONNEN (dezelfde variabele als de controles), anders .bronnen/
#   in de repo (gitignored).
set -euo pipefail
DOEL="${1:-${SHOWTOOLS_BRONNEN:-$(cd "$(dirname "$0")/../.." && pwd)/.bronnen}}"
mkdir -p "$DOEL/mvr-spec" "$DOEL/gdtf-spec" "$DOEL/mcp-spec"

MVRTOOLS=e199c6ed635de23cb5ebf9654ee54a358775a065   # mvrdevelopment/tools (main); geen licentie
PYMVR=9bbcabc101dd5981894bce1812f3365bc15f4b56       # open-stage/python-mvr; MIT
MCP=3098fe94caa1b9e0afaaa6d30e040b61d5802471         # modelcontextprotocol/modelcontextprotocol

haal() {  # url doel sha256
  curl -fsSL "$1" -o "$2"
  echo "$3  $2" | shasum -a 256 -c --quiet || { echo "sha256 mismatch: $2" >&2; exit 1; }
  echo "ok  $2"
}

haal "https://raw.githubusercontent.com/mvrdevelopment/tools/$MVRTOOLS/mvr.xsd" \
     "$DOEL/mvr-spec/mvr.xsd" 85bc42015b706b2ab2bcc2ce69649e7245272b3606217263c90126cda21cb86c
haal "https://raw.githubusercontent.com/mvrdevelopment/tools/$MVRTOOLS/gdtf.xsd" \
     "$DOEL/gdtf-spec/gdtf.xsd" 13a044d297f19d0437965657fb21d02f7b2b02541aabeba5f11e5000074ac2f2
haal "https://raw.githubusercontent.com/open-stage/python-mvr/$PYMVR/tests/basic_fixture.mvr" \
     "$DOEL/mvr-spec/basic_fixture.mvr" f78f6dcb7df1ed22c263577ae1a398e4ec3b2b2886bf2d964bd964d72e498549
haal "https://raw.githubusercontent.com/open-stage/python-mvr/$PYMVR/tests/scene_objects.mvr" \
     "$DOEL/mvr-spec/scene_objects.mvr" c1dba464dc6b6d29c3f5e5adc96a889ac82c651c462a92d7cd14c59af58d57ee
haal "https://raw.githubusercontent.com/open-stage/python-mvr/$PYMVR/tests/capture_demo_show.mvr" \
     "$DOEL/mvr-spec/capture_demo_show.mvr" 53b9e2baae20290362c2b40cadf65eed5d7004483c678f90aea21d67125ee3bd
haal "https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/$MCP/schema/2026-07-28/schema.json" \
     "$DOEL/mcp-spec/schema-2026-07-28.json" ef70b61f99b6d2e5e3b46863822eab08dff6a45bedc7a08914e0e5b133f40203
haal "https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/$MCP/schema/2025-11-25/schema.json" \
     "$DOEL/mcp-spec/schema-2025-11-25.json" 268a5f82ba70fd7e4b6dc4aa1e64f116f74b4d0edcb69dc046829c79dd4e97e7
haal "https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/$MCP/schema/2025-06-18/schema.json" \
     "$DOEL/mcp-spec/schema-2025-06-18.json" af845e7e5b9d27107d1690f0936022546177a1403e63ffb11470135b296a2e01
