# Changelog

All notable changes to showtools are listed here. The layout follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 0.4.0 (2026-12-14)

The first public release. No earlier version was released; the version number in the code was
0.3.0 from 2026-10-01, and an MVR exported in that period says `providerVersion="0.3.0"`.

### Changed

- The interface is in English: command output and error messages, `--help`, the web UI, the MCP
  tool descriptions, the dashboard and the cue preview.
- Flags are English: `--position`, `--step`, `--clear`, `--title`, `--distance`, `--angle`,
  `--to`, `--name`, `--gdtf-to`, `--first-id`, `--no-gdtf`, `--plans`. The old Dutch flags
  (`--positie`, `--stap`, `--wis`, `--titel`, `--afstand`, `--hoek`, `--naar`, `--naam`,
  `--gdtf-naar`, `--eerste-id`, `--geen-gdtf`, `--plannen`) still work and are hidden from `--help`.
  The same holds for `tools/tafeltoets.py` and `dashboard/render.py`. An abbreviation that matches
  only a flag and its old Dutch name means that flag (`--pos` is `--position`).
- Plan files are written with the keys `position` and `orientation`. A plan with the old keys
  `positie` and `orientatie` still loads, and is saved with the new keys.
- Mood names in a show description are `calm`, `warm`, `energetic`, `cool`, `dark` and `festive`.
  The Dutch names (`kalm`, `energiek`, `koel`, `donker`, `feestelijk`) are still accepted and mean
  the same, and a cue sequence written before this change still loads. The example show is
  `data/shows/example-show.json`.
- JSON keys are English in the output of `throw --json`, in the web API and in MCP results (for
  example `distance_m`, `rows`, `warnings`, `created`, `without_gdtf`).
- MCP argument names are English (`distance`, `angle`, `position`, `step`, `new_address`,
  `new_universe`, `console`, `first_id`), and so are the request parameters of the web API. Neither
  has aliases for the old names: an MCP client reads the names from the tool schema, and the web UI
  is the only client of the web API.
- The columns of the grandMA2 and Hog patch sheet are English (`manufacturer`, `channels`,
  `address`, `command`, `note`).
- The default directory for plans of `serve` and `mcp` is `plans`. When `plans` does not exist and
  `plannen` does, `plannen` is used.
- A GDTF without a manufacturer is listed under manufacturer `Unknown`, with key `unknown/…` (it was
  `Onbekend`, key `onbekend/…`). A plan with the old key and a file that was installed under the old
  name still find the fixture.
- Supported Python versions are 3.9 to 3.14. CI runs every one of them on Linux, and 3.9 and 3.14 on
  macOS and Windows.

### Fixed

- `patch new` refuses an existing file instead of replacing it with an empty plan.
- `import mvr -o` refuses an existing plan file, like `patch new`.
- A patch plan entry finds its fixture by its exact key. The MVR export, the patch sheets and
  `cue gen` took a different fixture whose name or key looked like a key that was not in the library.
- A stale footprint (the mode in the library now has a different number of channels than the plan
  entry) no longer goes to the console unnoticed: the MVR export and the patch sheets refuse the plan
  with the entry and the reason, and `patch show` warns.
- `patch add`, moving an entry, `patch csv` and `cue gen` also refuse a plan with a stale footprint.
- A plan entry that runs past channel 512 is reported as an invalid patch plan instead of going into
  an export.
- A plan entry without a label gets its fixture key as label; `patch show`, `patch csv`, the export,
  the web UI and the MCP server failed on it.
- `fetch` keeps the existing data set until the new download is complete; a broken or empty download
  left half a data set or none.
- An unreadable fixture file (not UTF-8, or not a fixture) is skipped; it stopped every command.
- `import gdtf` and `import mvr` refuse to replace a different GDTF file with the same name. Importing
  the same file again still works.
- `throw` skips a zoom limit of 0° or of 180° and more in the OFL data, and says which one it skipped,
  instead of ending with an error.
- `cue gen` keeps the shutter open in calm moods. It reads what the OFL data says a channel does, and
  DMX 0 on a shutter channel can mean "closed".
- `cue gen` no longer sends a dimmer, pan or strobe value to a channel that the OFL data describes as
  something else, such as a dimmer curve, a pan/tilt macro, continuous pan or a framing shutter.
- An error in a show description or a cue sequence file gives one error line that names the field,
  instead of a traceback or a different value without a warning (`bpm` 0 became 120 BPM, `fps`
  29.97 became 29).
- `cue gen` with a mood that is not text (for example `5`) gives one error line instead of a
  traceback.
- An old OFL key that OFL redirects to another fixture (renamed, or the same fixture under another
  brand) finds that fixture, also in a plan.
- Searching by the manufacturer's name works (`search --manufacturer "Clay Paky"`); it only matched
  the directory name (`clay-paky`).
- One idle connection no longer blocks the web UI: the server handles connections in parallel and
  closes idle ones after 60 seconds.
- One invalid address in an MVR no longer stops the import: that fixture is reported and not patched,
  and the rest is patched.
- `python3 fetch_data.py --help` prints the usage. It started a download that replaced the data set.
- An unused slot inside a pixel matrix (a `null` in the `templateChannels` of a mode) is an unused
  slot. It was read as a channel called "None", and no GDTF could be made for such a fixture
  (`venue/tetra-bar` in the OFL data).
- A search without results no longer says to run `fetch` when the OFL data set is there, and an
  unknown `--category` lists the categories.
- A cue sequence is refused as a patch plan. `patch add` wrote a patch into it, and the web UI listed
  it as an empty plan.
- `patch add --count 0`, or a negative count, is an error. It added nothing and said nothing.
- `show --mode` with a mode the fixture does not have is an error. It printed the fixture without a
  mark.
- A file that is not there gives `file not found`, `plan not found` or `the directory … does not
  exist` instead of `[Errno 2]`.
- `serve` on a port that is in use gives one error line instead of a traceback.
- Output piped into a command that stops reading early (`search wash | head -1`) ends without a
  traceback (tested on Linux and macOS).
- A start address that runs past channel 512 names the highest start address for that number of
  channels, and the fixture in a series that does not fit; adding more fixtures than fit says how
  many fit, instead of calling the universe full.
- A term in the shape of a key (`manufacturer/fixture`) must be a key that exists, in `show`, `throw`,
  `patch add`, the web UI and the MCP server. A key that did not exist but was part of exactly one
  other key was taken for that fixture: `patch add … eurolite/led-par-56` patched an
  `eurolite/led-par-56-tcl`. Searching by name, or by part of a name, works as before.
- `cue gen` refuses a show description without sections. A patch plan given as show description gave
  a sequence with no cues.
- A file that is not text, such as an MVR, is refused as a patch plan with a message that says so.
- `patch show theater` next to a file `theater.json` asks whether that file was meant, and the MCP
  server and the web UI say that a plan goes by its name without `.json`.
- A GDTF whose zoom has the default physical range of 0 to 1 no longer gets a beam angle of 0–1° in
  `show`, `search` and `throw`.
- An unknown mood in a show description is an error that names the moods. It became the neutral mood
  without a remark.
- `cue csv` writes a section name that starts with `=`, `+`, `-` or `@` with a `'` in front, as the
  patch CSV does.
- A timecode that falls exactly between two frames is rounded up. It was rounded to the even frame,
  so equal steps could give alternating frame numbers.
- An empty or broken plan file gives a message with the name of the file.
- A label with a line break or another control character is refused.
- A new plan whose name ends in `.json` is refused in the web UI and through MCP. It became a file
  that ends in `.json.json`.
- `patch add` with the fixture where the plan belongs says that the plan file comes first.
- `serve --port` outside 0 to 65535 gives one error line instead of a traceback; with `--port 0` the
  address that is printed has the port that was chosen; and `serve` says so when the plans directory
  is not there yet.
- In the web UI an empty field under "move to" gives a message; it sent address 0.
- In the web UI an empty count or an empty universe in the add form gives a message; it was taken
  as 1.
- The web API takes a field that is `null` as left out, and says which field is missing when a move
  has no `new_address` or a request names no universe or address. `"count": null`, `"universe":
  null` and a move without `new_address` gave a 500 and a traceback in the terminal of `serve`.
- On Windows a CSV from `patch csv`, `cue csv` or `export ma2|hog` ends every line with `\r\n`, in a
  file and on standard output, as on Linux and macOS. It was `\r\r\n`, which reads back as an empty
  row after every row.
- A fixed beam angle is printed as `80°` instead of `80–80°`, also in the web UI.
- The web UI and the MCP server no longer name the `--lumen` flag of the command line, and the
  command line says how the lux estimate is calculated.
- `--help` explains `--category`, `--manufacturer`, `--max-weight`, `--max-power`, `--count`,
  `--universe`, `--label`, `--per` and `--port`.
- The unit suite removes the temporary directories it makes. It left 108 of them behind in the
  system's temporary directory on every run.

### Added

- `patch move` and `patch remove`: moving and removing a fixture was only possible in the web UI and
  through MCP.
- `tools/verificatie/readme_toets.py` runs every command that the README shows with its output and
  compares what it prints.
- `showtools.py --version`.
- `docs/TESTING.md`: how showtools is tested, what was tested on a console, and known issues.
- `tests/ofl_fixtures/SOURCE.md` and `tests/gdtf_fixtures/SOURCE.md`: where the third-party test
  files come from.

## Development before the first release

Dated by the day the change reached the main branch.

- **2026-10-13** — The MVR export includes, for every OFL fixture, a GDTF made from the OFL data, so
  that grandMA3 onPC 2.5.1.0 patches the fixtures on Partial Show Read without a step in Prepare.
  `--no-gdtf` exports without it; the import maps such a GDTF back to the OFL fixture.
- **2026-10-12** — Console test `tools/tafeltoets.py` for grandMA3 onPC on macOS. Result in onPC
  2.5.1.0: addresses, positions and orientation come back correctly once the fixtures have a type in
  Prepare.
- **2026-10-07** — An invalid plan file is refused with the reason and the place in the file instead
  of breaking the web UI, the CLI or the MCP server. The web server sends headers against framing and
  MIME sniffing; the web UI only draws the answer to the latest request.
- **2026-10-04** — Fixture positions (meters in the plan, `Matrix` in the MVR), in export and import.
  An MCP server over stdio (`showtools.py mcp`) with eleven tools. Verification scripts in
  `tools/verificatie/`.
- **2026-10-02** — Editing patch plans in the web UI; GDTF and MVR import; `throw` (beam diameter and
  estimated lux at a distance); export to MVR 1.6 for grandMA3 and to patch sheets for grandMA2 and
  Hog; MIT license, contributing guide and CI on Linux, macOS and Windows.
- **2026-10-01** — The fixture library is cached until a data file changes; a name that matches more
  than one fixture lists the candidates instead of choosing one; the web UI pages search results;
  beam-angle filters `--max-beam` and `--min-beam`.
- **2026-07-23** — `fetch` refuses zip entries that point outside the target directory.
- **2026-07-20** — Cue generator (`cue gen`, `show`, `csv`, `html`): a DMX cue sequence from a patch
  plan and a show description with BPM, fps and sections with a mood. Output no longer fails on a
  Windows console that uses cp1252.
- **2026-07-14** — First version: `fetch`, `search`, `show` and `patch` on Open Fixture Library data,
  with matrix modes, reserved channels and `availableChannels` expanded to the real DMX footprint; a
  local web UI (`serve`); `dashboard/render.py`, which renders a patch plan as an HTML page.
