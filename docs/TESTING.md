# How showtools is tested

This page says what is tested, how, and with what result. Each result carries the date it was
measured. The unit suite, continuous integration, the verification scripts and the runs on Linux were
measured on the code of version 0.4.0 as it is in this repository. The readings under "First use" and
the console test were done on the code as it was on their dates. The page ends with what was not
tested and with the known issues.

## The unit suite

```bash
python3 -m unittest discover -s tests
python3 -W error::EncodingWarning -X warn_default_encoding -m unittest discover -s tests   # strict
```

- **495 tests**, all passing and none skipped, on 2026-12-14 (Python 3.9.6 on macOS on Apple
  silicon; Python 3.9 to 3.14 in "Runs on Linux" below). On Windows one test is skipped: it closes a
  pipe while the program is still writing, and Windows reports that in another way. The strict form makes
  every text read or write that relies on the default encoding an error, because that encoding is not
  UTF-8 on Windows. Python 3.9 does not have this warning; it prints a notice about the `-W` option
  and runs the suite as usual.
- **No internet.** The web tests start the server on the local machine; the downloads in the
  `fetch` tests are simulated.
- **What the run prints.** Between the dots there are log lines of the web server
  (`127.0.0.1 - - … "GET /api/plan…" 400 -`) and lines such as `skipped — path points outside the
  target directory`. They come from the code under test; no test is skipped.
- **Temporary files.** A test removes the directory it made. Until 2026-12-14 the suite left 108
  directories behind in the system's temporary directory on every run;
  `tests/test_tijdelijke_mappen.py` now checks that every `tempfile.mkdtemp()` in the tests is
  followed by its cleanup. Run with an empty temporary directory of its own, the suite left nothing
  behind on macOS (Python 3.9.6) and in each of the Linux runs below. On Windows this was not
  measured.
- **Data.** The six example fixtures in `data/samples/` (not real products), five real OFL fixture
  files in `tests/ofl_fixtures/`, the GDTF files from opengdtf in `tests/gdtf_fixtures/`, and GDTF and
  MVR files that `tests/gdtf_maker.py` builds after the examples in the specifications. The suite
  passes with and without the full OFL data set in `data/ofl/`.
- In the tests of the GDTF import, the GDTF made from OFL data, the positions, `throw` and the
  console test, the expected values are written out by hand from the source (the specification, the
  OFL file, the formula), not copied from the output of the code.

`bash dashboard/test.sh` checks the dashboard renderer separately (it is a shell script, not part of
the unit suite): 21 of 21 checks passed on 2026-12-14 (macOS, Python 3.9.6).

## Continuous integration

`.github/workflows/tests.yml` runs `python -m unittest discover -s tests -v` on every push to the
main branch, on every pull request, and by hand:

| Runner | Python |
|---|---|
| `ubuntu-latest` | 3.10, 3.11, 3.12, 3.13, 3.14 |
| `ubuntu-24.04` | 3.9 (there is no Python 3.9 build for the newer Ubuntu image) |
| `macos-latest` | 3.9, 3.14 |
| `windows-latest` | 3.9, 3.14 |

Windows is in the matrix because an encoding fault (cp1252 on the Windows console) only showed up
there. The workflow has read-only permissions, uses no secrets, pins its actions to a commit, and
runs without the full OFL data set.

Last result, on 2026-12-14: all ten jobs passed. Each ran 495 tests; the two Windows jobs skipped the
one test named above. Two earlier runs of this matrix failed, and what they showed is fixed since.
The first run, a day earlier: five tests of `fetch` compared paths with `/` and failed on Windows,
and there is no Python 3.9 for the newest Ubuntu image. A later run, on 2026-12-14: on Windows a CSV
file from `patch csv`, `cue csv` or `export` had `\r\r\n` at the end of every line instead of
`\r\n`, which reads back as an empty row after every row. The tests until then checked the CSV text
before it was written, or looked for a single line in the file.

## Third-party test data

| Directory | What | Source and license |
|---|---|---|
| `tests/ofl_fixtures/` | five OFL fixture files | Open Fixture Library, MIT; see `SOURCE.md` and `LICENSE` there |
| `tests/gdtf_fixtures/` | a GDTF test fixture (GDTF 1.1 and 1.2), three invalid variants, and its expected channel layout | opengdtf at commit `8103c30d7ba6`, MIT; see `SOURCE.md` and `LICENSE` there |

`tests/test_gdtf_echt.py` reads the expected channel layout from `tests/gdtf_fixtures/` and compares
the GDTF import with it slot by slot, so that layout comes from outside showtools.
`tests/test_herkomst.py` checks that each of these directories has a license and a source note that
names every file, and that `cameo/auro-spot-100.json` is the git blob its source note names.

The verification scripts below also use files that are not in the repository.
`tools/verificatie/haal-bronnen.sh` downloads them, each at a fixed commit and checked against a
fixed sha256: the MVR and GDTF XSDs (mvrdevelopment/tools; they have no license, so they stay out of
the repository), three real MVR files from python-mvr (MIT, one of them a show exported from
Capture), and the JSON schemas of three MCP protocol versions. The copies used on 2026-12-14 matched
all eight sha256 values.

## Verification scripts

`tools/verificatie/` holds checks that are not part of the unit suite, because they need files from
outside, `xmllint`, a package outside the standard library, or a long run. Its `README.md` says how
to run each one.

Run on 2026-12-14 on macOS on Apple silicon, Python 3.9.6, `xmllint` with libxml 2.9.13, with the
OFL data as `fetch` downloaded it on 2026-12-13:

| Script | What it shows | Needs | Result |
|---|---|---|---|
| `xsd_toets.py` | The MVR export in six forms is valid against the MVR XSD (fixtures with and without position, a GDTF fixture with an orientation, a fixture with two DMX breaks, an orientation as Capture writes it, all example fixtures); the GDTF that showtools makes for each example fixture is valid against the GDTF XSD; a broken `Matrix` and a dot in a GDTF name are rejected | `xmllint`, the XSDs | 14 of 14 |
| `ofl_gdtf_alle.py` | For every fixture in the library: the GDTF made from the OFL data reads back with the same footprint in every mode, follows the rules the XSD does not check, is valid against the GDTF XSD, and has the same bytes when made in a second process | the full OFL data set, `xmllint`, the GDTF XSD | 659 fixtures (653 from the OFL data set and the 6 examples), 2914 modes: 659 valid, 0 errors, 659 equal in the second process |
| `echt_mvr.py` | Real MVR files go through the import; every position is compared with an oracle that applies the MVR specification by hand | the real MVR files | 76 of 76 positions equal |
| `echt_alle.py` | The same for every object, also the ones without a DMX address, in position and axes | the real MVR files | 149 of 149 objects equal |
| `readme_toets.py` | Every command that the README shows with its output prints the same again, in the order of the README, in a throwaway copy of the repository | the full OFL set | 15 of 15 commands equal |

On the first run with that OFL data, `ofl_gdtf_alle.py` reported one fixture without a GDTF:
`venue/tetra-bar`, in OFL since 2026-10-26, has unused slots inside a pixel matrix. showtools read
those as channels called "None". That is fixed in this release; the export had sent the fixture
without a GDTF and said so.

## Runs on Linux

The rest was run on 2026-12-14 on a Linux machine, with the same files from outside and an older
copy of the OFL data. All steps passed.

| Step | Python | Result |
|---|---|---|
| unit suite, strict form, with the full OFL data set | 3.9.25, 3.10.22, 3.11.17, 3.12.3, 3.13.16, 3.14.8 | 495 tests OK on each |
| unit suite, strict form, without the OFL data set | 3.9.25, 3.14.8 | 495 tests OK on each |
| `mutatie_posities.py`: deliberate faults in positions, MVR matrices and the plan file checks | 3.12 | 22 of 22 caught |
| `mutatie_mcp.py`: deliberate faults in the MCP server and the `throw` input checks | 3.12 | 37 of 37 caught |
| `mutatie_tafeltoets.py`: deliberate faults in the console test | 3.12 | 25 of 25 caught |
| `mutatie_ofl_gdtf.py`: deliberate faults in the GDTF made from OFL data, and in what export, CLI and import do with it | 3.12 | 19 of 19 caught |
| `mcp_schema_toets.py`: every answer of the MCP server against the official JSON schema of its protocol version (jsonschema 4.26.0) | 3.12 | all valid |
| `mcp_sdk_toets.py`: the MCP server as a separate process, driven by the official Python SDK, version 1.30.0 (`initialize`) and 2.3.0 (`server/discover`) | 3.12 | all passed with both |
| `ui_toets.py`: the web UI in Chromium (playwright 1.63.0) at 390 and 1280 px wide, and editing a plan in it, empty fields included | 3.12 | all passed |

A mutation test changes one piece of code at a time in a throwaway copy and runs the unit tests that
cover it; a fault is caught when a test fails. Each piece of code it changes must occur exactly once;
`tests/test_mutatie_fragmenten.py` checks that in the unit suite.

## First use, from the README alone

On 2026-12-14 an AI agent (Claude) that had not seen the program, its code or its history got a
clone and one task: prepare a small show as a lighting technician with the README as the only guide,
repair nothing, and write down where it got stuck. It did not read the source. It went through ten
tasks: the first run, a search, `throw`, a plan of sixteen fixtures in two universes, export and
import, cues, the web UI, the MCP server (over stdio and registered in Claude Code, without a model
asking questions), and the unit suite. It also tried 33 mistakes a new user could make, to judge the
messages.

It finished every task. It lost time in three places: a fixture could only be moved or removed in
the web UI, a plan made on the command line did not show up in the web UI, and `--category` had no
documented values. Of the 33 mistakes, by its own judgement, 15 gave a message that told it what to
do, 11 a message that said what was wrong but not what to do, 6 a misleading message or none, and
one was accepted as valid input.

Changed after that reading:

- `patch move` and `patch remove` exist on the command line.
- A search without results no longer says to run `fetch` when the OFL data is there, and an unknown
  `--category` lists the categories.
- A missing file gives "file not found", "plan not found" or "the directory … does not exist"
  instead of `[Errno 2]`.
- A cue sequence is refused as a patch plan. `patch add` wrote a patch into it, and the web UI
  listed it as an empty plan.
- `patch add --count 0` and `show --mode` with an unknown mode are errors; both did nothing and said
  nothing.
- `serve` on a port in use, and output piped into a command that stops reading early, end with one
  line or none instead of a traceback. The port message was tried with a real second server on
  macOS; the pipe on macOS and Linux.
- A start address that runs past channel 512 names the highest start address for that number of
  channels, and more fixtures than fit says how many do.
- The README says what it left out: the categories, the lux formula, what the cue table is for, how
  a plan gets into the web UI, where MCP differs from the command line.

Later that day a second agent did the same on the changed code, with another show: a moving-head
spot, a hazer, three universes. Every block of output that the README shows was equal to what it got
(ten of ten), and the figures it could check were right. It tried 38 mistakes: 19 gave a message that
told it what to do, 8 a message that said what was wrong but not what to do, 7 a misleading or
useless one, and 4 were accepted as valid input. Changed after that reading:

- A term in the shape of a key (`manufacturer/fixture`) must be a key that exists. A key that did not
  exist but was part of exactly one other key was taken for that fixture, also by `patch add`:
  `eurolite/led-par-56` patched an `eurolite/led-par-56-tcl`. The message now names the keys that
  contain the term.
- `cue gen` with a file without sections as show description (a patch plan, for example) is an error;
  it wrote a sequence with no cues.
- A binary file given as a plan, such as an MVR, is refused as such, with the command that does read
  an MVR; the message was `'utf-8' codec can't decode byte 0x87`.
- `patch show theater` next to a file `theater.json` asks whether that file was meant; it advised to
  make a new plan called `theater`.
- The message for an address past channel 512 no longer reads as advice to take the highest start
  address, which can be in use, and names the fixture in a series that does not fit.
- The README says what it left out again: what a GDTF made from OFL data lacks, that OFL has no
  category for a spot or a wash, what a missing channel in the cue table means, and that fixture IDs
  follow the addresses.

A third agent then took other ground, on the code as it was after those changes: a band show with
pixel bars, `import gdtf` with the GDTF test files in this repository, a show description of its own,
editing a plan in the web UI, the MCP server by hand over stdio, and 87 mistakes with numbers,
labels, file names and broken input files. Every task could be done, and every block of output in
the README was equal to what it got. Of the 87 mistakes, by its own judgement, 47 gave a message that
told it what to do, 22 a message that said what was wrong but not what to do, 4 a misleading message
or a traceback, and 14 were accepted as valid input. Changed after that reading:

- A GDTF whose zoom has the default physical range of 0 to 1 no longer gets a beam angle of 0–1°.
- An unknown mood in a show description is an error that names the moods; it became the neutral
  mood. The README names the defaults for what a description leaves out.
- `cue csv` writes a section name that starts with `=` with a `'` in front, as the patch CSV does.
- A timecode that falls exactly between two frames is rounded up. It was rounded to the even frame,
  so equal steps of 2.5 s at 25 frames per second gave frame 12 and frame 13 in turn.
- An empty or broken plan file gives a message with the name of the file.
- A label with a line break is refused.
- A new plan whose name ends in `.json` is refused in the web UI and through MCP; it became a file
  that ends in `.json.json`.
- `patch add` with the fixture where the plan belongs says that the plan file comes first; it
  advised to make a plan named after the fixture.
- `serve --port 70000` gives one error line instead of a traceback, and with `--port 0` the address
  that is printed has the port that was chosen.

These last changes were checked with tests that fail without them, and not by a fourth reader.

After the third reading, every mistake that one of the three readers had judged misleading or
accepted as valid input was run again on the changed code, with the same command or an equivalent
one: 44 in all. 27 no longer happen, 12 are unchanged and listed under "Known issues", and 3 are as
intended: a mode name is matched without regard to case, and a show description without `bpm` or
`bars` gets the defaults that the README names. The last 2 were still open and are changed: in the
web UI an empty count or an empty universe in the add form gives a message; it was taken as 1.

The same check sent every field of the web API and of the eleven MCP tools a value that does not
belong there: left out, null, empty, text, a fraction, a negative number, zero, true, a list, an
object, a number of thirty digits, a number as text. The MCP server answered each of 499 calls with
a result or with a message. The web API answered four combinations with a 500 and a traceback in the
terminal of `serve`: `"count": null` and `"universe": null` in an add, and a move with `new_address`
left out or null. The web UI sends none of the four. Now null counts as left out, and a move says
which field is missing. `tests/test_web_patch.py` repeats the sweep over the web API in the unit
suite, 464 calls.

What the three found and was not changed is under "Known issues". Two more agents each got only the
text of the README, one before and one after the changes of the second reading, and answered eight
questions about it (what is this, for whom, what does it cost, what would make you hesitate, what
was unclear); their remarks went into the README. No person outside the project has tried the
program yet.

## Console test in grandMA3 onPC

`tools/tafeltoets.py` writes a test MVR into the MVR folder of grandMA3 onPC (macOS), shows the steps
to read it in with Partial Show Read and to export the patch as MVR again, and compares what onPC
wrote back with what was sent. The test file has six fixtures `samples/generic-spot` in the
16-channel mode:

| Fixture | Address | Position |
|---|---|---|
| Spot 1 to 4 | 1.001, 1.017, 1.033, 1.049 | x = −3, −1, 1, 3 m; y = 0; z = 6 m |
| Spot 5 | 2.001 | (0, 2, 4) m, rotated 90° about Z |
| Spot 6 | 2.017 | none |

A missing fixture, another address, a position more than 1 mm off, or an axis more than 0.001 off
counts as a mismatch. It was run three times, with grandMA3 onPC 2.5.1.0 on macOS on Apple silicon:

- **2026-10-08**, MVR without GDTF, no type chosen in Prepare. Prepare showed "1 MISSING" for all
  six fixtures, and onPC did not patch them: its export had no address for any of them (mismatch for
  6 of 6). Positions and orientation came back to the millimeter; uuids and names were unchanged.
- **2026-10-11**, the same file, with a fixture type from the MA library chosen in Prepare. All six
  came back on their address, also the two in universe 2; Spot 1 to 5 on their position, Spot 5 with
  its orientation; Spot 6 without position. onPC kept the uuids of showtools. Result: pass.
- **2026-10-13**, with the GDTF that showtools makes from the OFL data in the MVR. Prepare already
  showed that type for all six fixtures; nothing was chosen. Patch Summary said "6 fixtures used from
  PSR patch". The export of onPC had all six on their address, Spot 1 to 5 on their position, Spot 5
  with its orientation, Spot 6 without position, and the uuids of showtools. onPC rewrote the GDTF but
  kept its revision text and `FixtureTypeID`, and `showtools.py import mvr` mapped that export back
  to `samples/generic-spot` in the 16-channel mode, with the same addresses and positions. Result:
  pass.

Not tested on a console: onPC on Windows; onPC versions other than 2.5.1.0; the positions by eye in
the 3D view of onPC (only through the export); the test file as this release writes it (after
2026-10-13 the fixture labels, the plan name, `providerVersion` and the GDTF of the example fixture
changed); grandMA2 and Hog.

## Limits

- The patch sheets for grandMA2 and Hog were not tested on a console.
- Lux from `throw` is an estimate for an even beam (all lumens spread evenly over the beam angle),
  not a measurement.
- The MVR import pairs the DMX addresses of a fixture with the DMX breaks of its GDTF in order. The
  MVR specification does not say how they pair; the reference implementations pair them in order.
- A GDTF that showtools makes from OFL data is not a manufacturer file: its attributes are mapped from
  the OFL capabilities. It has no wheels (slot names are only channel sets), one channel function per
  channel, and physical ranges only for pan, tilt and zoom.
- CI runs only the unit suite, without the full OFL data set. The checks of the MCP server against its
  schema and the official SDK, the web UI in a browser, and the mutation tests run outside CI.

## Known issues

Open on 2026-12-14; each was reproduced on 2026-12-13 or 2026-12-14.

- `import mvr` labels each fixture with its fixture ID and names the plan after the file. A plan
  that showtools exported comes back with the same fixtures, modes, addresses and positions, and
  without its labels and its name.
- `cue gen` recognizes a colour channel by a name that starts with the colour. In the OFL data of
  2026-12-13, 103 of the 1228 channels for red, green, blue or white have another name, such as
  "Beam red" on the MAC Aura, and get no colour.
- In the output of `search`, a fixture key longer than 40 characters pushes the other columns to the
  right.
- The web UI and the MCP server name a plan after its file; the name given with `patch new --name`
  only shows in `patch show` and in the MVR.
- On Windows, output piped into a command that stops reading early was not tried, and `serve` was
  not tried on a port in use.
- `throw` needs a beam angle in the OFL data, also when `--angle` is given, and an `--angle` outside
  the zoom range of the fixture is calculated without a remark.
- The example fixtures have the categories `Spot`, `Wash` and `PAR`, which OFL does not have, and
  they stay in the results after `fetch`: `search --category spot` returns only an example. The MCP
  server takes the OFL categories and `GDTF`; the list in the message of `search` comes from the
  library, examples included.
- The web UI opens the plan that was open the last time, by a name kept in the browser. When that
  plan is gone, the tab shows its name until the first click.
- At a window width of about 800 px the plan table of the web UI needs horizontal scrolling to reach
  the last buttons.
- A mode without channels can be patched, and the plan is invalid afterwards.
- `search --max-weight nan` is accepted, and a negative limit finds nothing without a remark.
- `cue gen` with a plan entry whose fixture is not in the library says nothing about it.
- `search --max-beam 1` also returns fixtures whose OFL data gives 0° as the narrowest beam angle.
- `throw` gives no warning when the lumen value in the OFL data is impossible.
- A GDTF fixture type whose mode uses more than one DMX break appears as one mode per break.
  `patch add` patches one break as a fixture of its own, and the MVR export then warns that the
  fixture comes in wrong. Only `import mvr` makes a plan in which the breaks of one fixture belong
  together.
- There is no upper limit on a universe, a fixture ID, a position or the BPM: universe 100000,
  `--first-id` with twenty digits and a position of 1e300 m are accepted and written as they are.
- A plan saved by the web UI or the MCP server can be read by its owner only (file mode 0600); a
  plan saved from the command line follows the umask.
- A section with a length of 0 gives no cues, and an unknown key in a show description (`mod` for
  `mood`) is ignored; neither gives a remark.
- An invalid plan file is not listed in the web UI, but its name stays taken.
- `dashboard/test.sh` does not run in CI.
- Of two installed GDTF files with the same manufacturer and fixture name, only one is shown.
- A strobe channel inside a pixel matrix still gets a strobe value in calm moods.
- A dimmer channel whose OFL data runs from bright to off is driven the wrong way round by `cue gen`.
