# showtools

showtools finds lighting fixtures in [Open Fixture Library](https://open-fixture-library.org) data,
plans their DMX patch, and writes that patch as an MVR file for grandMA3 or as a patch sheet for
grandMA2 and Hog.

It is for lighting technicians and programmers who prepare a patch before they stand at the console.
It works from the command line, in a local web page, and as an MCP server for an LLM client. It also
estimates beam size and lux at a distance, and makes a cue sequence from a show description.
It does not send DMX, and it does not draw or visualize a rig.

It began as a proof of concept for one idea: the core of patch and planning software is fixture data
plus arithmetic (addresses, channel counts, overlaps), and both are freely available.

![The search tab of the web UI: the query "wash" with a weight limit of 10 kg, and fixture cards with weight, power, beam angle and modes](docs/img/web-ui-search.png)

## Try it

```bash
git clone https://github.com/PSycH0buNnY01/showtools && cd showtools && python3 showtools.py fetch && python3 showtools.py search wash --max-weight 10
```

That needs git, Python 3.9 or newer, and an internet connection for `fetch`. There are no packages
to install and there is no build step. On Windows the command is `python` where this page says
`python3`.

`fetch` downloads the Open Fixture Library data into `data/ofl`. On 13 December 2026 that was 8.5 MB
with 653 fixtures from 138 manufacturers; `fetch` reported 667 files, which are those fixtures, 13
old fixture names that redirect to a new one, and the list of manufacturers. The search then printed:

```text
28 fixture(s):
  american-dj/cob-cannon-wash                  4.1 kg   132.0 W  beam 80°  modes: 3ch(3), 4ch(4), 5ch(5), 6ch(6), 7ch(7), 9ch(9), 10ch(10)
  american-dj/vizi-q-wash7                     8.5 kg   280.0 W  beam 7–58°  modes: 17ch(17), 19ch(19), 23ch(23)
  cameo/thunder-wash-100-rgb                   1.0 kg    30.0 W  beam 75°  modes: 1ch(1), 2ch1(2), 2ch2(2), 3ch1(3), 3ch2(3), 3ch3(3), 4ch(4), 6ch1(6), 6ch2(6)
  …
```

The repository comes with six example fixtures in `data/samples`. They are not real products. Every
command works on them without `fetch`, and they stay in the results after it, under `samples/…`: one
of the 28 results above is such an example.

## From the command line

`python3 showtools.py --help` lists the commands, and every command has its own `--help`.

### Find a fixture

```bash
python3 showtools.py search wash --max-weight 10 --min-beam 50
python3 showtools.py search --category "moving head" --max-weight 15 --min-beam 40
python3 showtools.py show stairville/led-par-56
```

The search word is looked up in the name, the manufacturer and the categories. The filters are
`--category`, `--manufacturer`, `--max-weight`, `--max-power`, `--max-channels`, `--max-beam` and
`--min-beam`. A limit includes the value itself: `--max-weight 15` also returns a fixture of 15.0 kg.
`--max-beam 10` finds fixtures that can go as narrow as 10°, `--min-beam 50` fixtures that can go as
wide as 50°. `show` prints weight, power, beam angle and every mode with its channels in order.

`--category` takes an OFL category or part of one, such as `Moving Head`, `Color Changer`, `Blinder`
or `Strobe`. OFL has no category for a spot or a wash: both are `Moving Head`, and telling them apart
is up to the name. `Spot`, `Wash` and `PAR` exist only on the example fixtures, so `--category spot`
finds nothing but an example.

A name that fits more than one fixture is not resolved by a guess, and a term in the shape of a key
(`manufacturer/fixture`) has to be a key that exists:

```text
$ python3 showtools.py show "LED Par 56"
several fixtures match 'LED Par 56' (2):
  lightmaxx/led-par-56                      LED Par 56
  stairville/led-par-56                     LED PAR 56
use the key, for example: showtools.py show lightmaxx/led-par-56
$ python3 showtools.py show cameo/auro-spot-z30
not found: cameo/auro-spot-z30 (a key must be exact; keys that contain it: cameo/auro-spot-z300)
```

### Beam size and lux at a distance

```text
$ python3 showtools.py throw martin/mac-aura --distance 12 --diameter 4
MAC Aura (martin/mac-aura) — zoom 11–58°, 3850 lm (OFL)
at 12 m:
    angle   diameter        area   lux (estimate)
      11°     2.31 m       4.2 m²              924
      58°    13.30 m     139.0 m²               34
for 4 m at 12 m: 18.9° needed — within the zoom range
lux: estimate for an even beam (lumens ÷ solid angle of the beam ÷ distance²), not a measurement
```

The diameter is 2 × distance × tan(angle ÷ 2). The lux figure assumes the beam is equally bright in
every direction and gives the value in the middle. The edge of a flat circle is further from the
fixture and lit at an angle, so the middle gets more than the lumens divided by the area in the
table. The figure is good for comparing two fixtures and wrong as a light-meter reading. OFL gives
one range of angles per fixture and does not say whether that is the beam angle or the field angle.
On 13 December 2026 the OFL data had both an angle and a lumen value for 116 of the 653 fixtures;
`--lumen` supplies your own value. `throw` only works for a fixture with an angle in the OFL data,
also when you give `--angle`.

### Patch

```text
$ python3 showtools.py patch new hall-a.json --name "Hall A"
new plan: hall-a.json
$ python3 showtools.py patch add hall-a.json martin/mac-aura std --count 4 --label Aura --position -3 0 6 --step 2 0 0
patched: Aura 1 → universe 1, address 1-14 @ -3, 0, 6 m
patched: Aura 2 → universe 1, address 15-28 @ -1, 0, 6 m
patched: Aura 3 → universe 1, address 29-42 @ 1, 0, 6 m
patched: Aura 4 → universe 1, address 43-56 @ 3, 0, 6 m
$ python3 showtools.py patch add hall-a.json eurolite/led-par-56-tcl 5ch --count 8 --universe 2 --label Par
patched: Par 1 → universe 2, address 1-5
…
patched: Par 8 → universe 2, address 36-40
$ python3 showtools.py patch add hall-a.json eurolite/led-par-56-tcl 5ch --universe 2 --address 38 --label Spare
error: address overlap in universe 2: Par 8 ↔ Spare 1
$ python3 showtools.py patch move hall-a.json 2 36 101
moved: Par 8 → universe 2, address 101-105
$ python3 showtools.py patch remove hall-a.json 2 31
removed: Par 7 (universe 2, address 31-35)
```

Without `--address` each fixture takes the first free address, so a series can end up in more than
one block. An overlap, or an address outside 1–512, is refused and the plan file stays as it was.
`patch move` and `patch remove` take the universe and the start address of the fixture;
`--to-universe` moves it to another universe. Positions are optional, in meters, with z as the
height; `--step` is the distance from one fixture to the next, and `patch pos` sets or clears a
position afterwards. `patch show` prints the plan and `patch csv` writes it as a table.

The number of addresses a fixture takes comes from its mode as OFL describes it. That includes a
mode that repeats its channels for every pixel, and a mode with addresses it does not use.

### To the console

```text
$ python3 showtools.py export mvr hall-a.json -o hall-a.mvr
MVR written: hall-a.mvr — 11 fixtures, 2 GDTF type(s) embedded
  warning: 7 of the 11 fixtures have no position (Par 1, Par 2, Par 3, Par 4, Par 5, …): they go into the MVR without a Matrix, and the MVR specification does not say where a console places them
2 GDTF type(s) made from the OFL data (not a manufacturer file):
  Martin@MAC Aura@showtools-ofl.gdtf
  Eurolite@LED PAR-56 TCL@showtools-ofl.gdtf
  With these, grandMA3 patches the fixtures right away on Partial Show Read. Prefer a type from the MA library? Choose it in Prepare, or export with --no-gdtf.
$ python3 showtools.py export ma2 hall-a.json -o hall-a-ma2.csv --first-id 101
patch sheet written: hall-a-ma2.csv — one command line per fixture for grandMA2; the fixtures must already exist on the console, with this ID and the right type
```

| Target | File | What it carries |
|---|---|---|
| grandMA3 | MVR 1.6, read with Partial Show Read | addresses, positions, orientation and the GDTF fixture types |
| grandMA2 | patch sheet (CSV) | one row per fixture with the command that sets its address, such as `Assign Dmx 1.15 At Fixture 102` |
| Hog | patch sheet (CSV) | one row per fixture with the command that sets its address, such as `Fixture 2 @ 1/15` |

The command in a row of a patch sheet is for the command line of the console. It only sets an
address: the fixture must already exist there, with that ID and the right type. Fixture IDs follow
the order of universe and address and start at `--first-id`, in the MVR as well. `export` replaces a
file that is already there.

An OFL fixture definition is not a GDTF file, so for an OFL fixture showtools makes a GDTF 1.2 from
the OFL data and puts it in the MVR; `--no-gdtf` leaves it out. That file maps the OFL channels to
GDTF attributes. It has no wheels (the slots of a colour or gobo wheel are only names on the
channel), one function per channel, and physical ranges only for pan, tilt and zoom. It is not the
manufacturer's GDTF: for a real show, install that one with `import gdtf` and patch with it.

`import mvr` turns an MVR from a console or a drawing program into a patch plan. It labels each
fixture with its fixture ID, the number a console knows it by, and names the plan after the file. A
plan that showtools exported comes back with the same addresses, modes and positions, and without
its labels and its name.

### Cues

```text
$ python3 showtools.py cue gen hall-a.json data/shows/example-show.json -o cues.json
cue sequence written: cues.json  (48 cues, 90s)
$ python3 showtools.py cue csv cues.json -o cues.csv
written: cues.csv
$ python3 showtools.py cue html cues.json -o cues.html
preview written: cues.html
```

`cue gen` turns a patch plan and a show description into a DMX cue sequence. The description gives
the BPM, the frames per second, and sections with a length in bars and a mood: `calm`, `warm`,
`energetic`, `cool`, `dark` or `festive`. Another mood name is an error. What the description leaves
out gets a default: 120 BPM, 30 frames per second, four beats in a bar, four bars for a section, and
a neutral look for a section without a mood. By default there is one cue per bar; `--per beat` and
`--per section` change that. Each cue has a timecode and a value for every channel the generator
recognizes. The same input always gives the same sequence.

The generator recognizes a channel by its name and checks that against what the OFL data says the
channel does. A dimmer, pan, tilt, zoom, shutter, haze or fan channel gets a value. So does a colour
channel whose name starts with the colour, such as "Red"; "Beam red", as on the MAC Aura above, is
not recognized and gets none. Fine channels, speed channels and macros are left out as well.

`cue csv` writes one row per cue and channel (cue, time, timecode, section, universe, address,
value) and `cue html` writes a page that lists the cues. Nothing in showtools plays the sequence, and
no console reads the CSV as it is: it is input for a program of your own. A channel that is not in
the table gets nothing from showtools, and what your program sends on it is yours to decide; on some
fixtures 0 on such a channel is a closed shutter.

## In the browser

```bash
python3 showtools.py serve --plans .      # http://127.0.0.1:8600, with the plans in this directory
```

![The patch tab of the web UI: the plan "hall-a" with four MAC Auras on universe 1 with their addresses and positions, seven pars on universe 2, and the export buttons for CSV, MVR, grandMA2 and Hog](docs/img/web-ui-plan.png)

The page searches, shows the throw table per fixture, and edits plans: add, move, set a position,
remove, export. A plan is a JSON file in the plans directory and goes by its file name; without
`--plans` that directory is `./plans`. The server listens on 127.0.0.1 only: it cannot be reached
from another machine, and it refuses a request that arrives under another host name.

## In plain language, through MCP

`showtools.py mcp` is an [MCP](https://modelcontextprotocol.io) server over stdio with eleven tools:
`search`, `show`, `throw`, `plans`, `patch_show`, `patch_new`, `patch_add`, `patch_pos`,
`patch_move`, `patch_remove` and `export`. They call the same functions as the command line and
refuse the same things. Three things differ: a plan goes by its file name without `.json` in the
plans directory, `export` writes into that directory, and `category` takes the exact OFL name. In
Claude Code:

```bash
claude mcp add showtools -- python3 /path/to/showtools/showtools.py mcp --plans ~/patches
```

The plans directory is made when the first plan is saved.

![A Claude Code session. The question: which wash lights under 10 kg have a real zoom that opens to 50 degrees or wider, and patch four of the lightest on universe 2. The answer names the two fixtures with a zoom range, and gives the addresses and positions of the four Vizi Q Wash7 it patched.](docs/img/mcp-question.png)

The image is the screen of one session on 13 December 2026 (Claude Code 2.1.284), with the session
header and the input line cut off. A model words its answer differently each time and can misread a
result; `patch_show` and the plan file say what was patched.

## How it is tested

- More than 450 unit tests, without network access, on Python 3.9 to 3.14
  (`python3 -m unittest discover -s tests`). CI runs every version on Linux and the oldest and newest
  on macOS and Windows.
- Outside the unit suite: the MVR and GDTF output against the official XSDs, real MVR files from
  other programs through the import, the MCP server against its JSON schema and the official Python
  SDK, the web UI in a real browser, mutation tests that check whether the tests catch a deliberate
  fault, and a script that runs every command on this page and compares what it prints.
- On a console: in October 2026 a test MVR with six fixtures went through grandMA3 onPC 2.5.1.0.
  The addresses in two universes, the positions and the orientation came back as sent. With the GDTF
  that showtools makes, onPC patched all six without a fixture type being chosen by hand.
- From this page alone: in December 2026 three AI agents that had not seen the program each
  prepared a small show with nothing but this page as it then was, and tried the mistakes a new user
  makes. What they ran into is fixed or listed in docs/TESTING.md.

[docs/TESTING.md](docs/TESTING.md) has every result with its date, and how to repeat it.

## Limits

- The patch sheets for grandMA2 and Hog were never tried on a console.
- The console test predates this release. The fixture labels in the test file, the version number
  and the GDTF of the example fixture changed since, and that file has not been back on a console.
- Tested with grandMA3 onPC on macOS only, and with one onPC version.
- A GDTF fixture type that uses more than one DMX break is patched one break at a time, and the MVR
  export warns that such a fixture comes in wrong.
- `import mvr` does not keep the labels of a plan, and `cue gen` gives no colour to a colour channel
  whose name does not start with the colour. docs/TESTING.md lists these and the other known issues.
- Comments, internal names and some file names in the code are Dutch. What the programs print is
  English.

## Data and license

showtools is a project by Ole Coenraad, MIT-licensed; see [LICENSE](LICENSE). The fixture
definitions come from the
[Open Fixture Library](https://github.com/OpenLightingProject/open-fixture-library), which is
MIT-licensed too. The data set is not part of this repository: `fetch` downloads it. The few OFL and
GDTF files under `tests/` are there with their own license and a note on where each one comes from.

Most of the code and the tests were written by AI coding agents (Anthropic's Claude) under his
direction; docs/TESTING.md says what was tested, how, and what was not.

Changes per version are in [CHANGELOG.md](CHANGELOG.md); how to contribute is in
[CONTRIBUTING.md](CONTRIBUTING.md).
