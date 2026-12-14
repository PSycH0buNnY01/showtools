# Verification

Checks next to the unit tests. They test showtools against things that are not ours: official
schemas, real files made by others, a real MCP client. This directory also holds mutation tests,
which check that the tests really catch a deliberate fault. What they gave at the last measurement
is in `docs/TESTING.md`.

They are not part of `python3 -m unittest`. Some need internet (once), `xmllint` or a Python
package outside the standard library. That package comes through `uv` in a throwaway environment,
never in the repository.

## First: the files from outside

```bash
tools/verificatie/haal-bronnen.sh        # → .bronnen/ (gitignored)
```

The script fetches everything at a fixed commit and checks the sha256 of every file: the MVR and
GDTF XSDs, three real MVRs from python-mvr (MIT) and the JSON schemas of MCP. The XSDs have no
license, so they do not go into the repository. If the files are somewhere else, set
`SHOWTOOLS_BRONNEN` to that directory; the checks and `haal-bronnen.sh` both read that variable.

## The checks

| Script | What | Needs |
|---|---|---|
| `xsd_toets.py` | The MVR export in six forms against the MVR XSD, every GDTF that showtools makes from OFL data on the way against the GDTF XSD, plus a broken `Matrix` and a dot in a GDTF name that must be rejected | `xmllint` |
| `ofl_gdtf_alle.py` | The generated GDTF of every fixture in the library: read back, footprint per mode, the rules the XSD does not see, the GDTF XSD, and the same bytes in a second process | `xmllint`, the full OFL set |
| `echt_mvr.py` | Real MVRs through the import; every position next to an oracle that follows the spec by hand | — |
| `echt_alle.py` | The same for all objects, also unpatched ones, position and axes | — |
| `mcp_schema_toets.py` | Every answer of the MCP server against the official JSON schema of its protocol version | `jsonschema` |
| `mcp_sdk_toets.py` | The MCP server as a real process, driven by the official Python SDK | `mcp` |
| `mutatie_posities.py` | Deliberate faults in the positions; the tests must catch all of them | — |
| `mutatie_mcp.py` | The same for the MCP server and the throw validation | — |
| `mutatie_tafeltoets.py` | The same for `tools/tafeltoets.py`, the console test with grandMA3 onPC | — |
| `mutatie_ofl_gdtf.py` | The same for the GDTF from OFL data (`lib/ofl_gdtf.py`) and what export, CLI and import do with it | — |
| `readme_toets.py` | Every command that the README shows with its output, run again in a throwaway copy and compared line by line | the full OFL set |
| `ui_toets.py` | The web UI in a real browser, at 390 and 1280 px: overflow, keyboard, messages, 404 page, favicon, answers that come back in a different order, and editing a plan, empty fields included | `playwright` |

```bash
python3 tools/verificatie/xsd_toets.py
python3 tools/verificatie/ofl_gdtf_alle.py
python3 tools/verificatie/echt_mvr.py
python3 tools/verificatie/echt_alle.py
python3 tools/verificatie/readme_toets.py
uv run --no-project --with 'jsonschema==4.26.0' python tools/verificatie/mcp_schema_toets.py
uv run --no-project --with 'mcp==1.30.0' python tools/verificatie/mcp_sdk_toets.py   # 1.x: initialize
uv run --no-project --with 'mcp==2.3.0' python tools/verificatie/mcp_sdk_toets.py    # 2.x: server/discover
python3 tools/verificatie/mutatie_posities.py
python3 tools/verificatie/mutatie_mcp.py
python3 tools/verificatie/mutatie_tafeltoets.py
python3 tools/verificatie/mutatie_ofl_gdtf.py
uv run --no-project --with 'playwright==1.63.0' playwright install chromium          # once
uv run --no-project --with 'playwright==1.63.0' python tools/verificatie/ui_toets.py
```

Every script exits with 0 when everything is right. The packages from outside are pinned to a
fixed version; a new version is a deliberate step, not a surprise at the
next run. A mutation test works on a throwaway copy in the temporary directory, never on the
repository itself. It does not delete an existing directory it did not create itself. As a
mutation it changes a piece of code that must occur exactly once. After a refactoring such a piece
can be gone; the test then reports `??`. Update the list when that happens.
