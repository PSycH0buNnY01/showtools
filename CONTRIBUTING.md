# Contributing to showtools

showtools is a small toolkit without dependencies for lighting and show technicians: a fixture
finder, DMX patch planner and cue generator on [Open Fixture Library](https://open-fixture-library.org)
data.

## Principles

- **Python standard library only.** No dependencies, no build step. Runs on Python 3.9 to 3.14.
- **A test first, then the code.** A bug fix starts with a test that shows the fault; a new
  feature starts with a test that pins the behavior. Test through the public functions, the CLI
  or the web API, not through internal details.
- **Never guess with a patch.** A fixture that cannot be found unambiguously gives a list of
  candidates, not a silent choice. A format (GDTF, MVR, console export) follows the published
  specification; write down the source.
- **English** in the interface, the messages and the documentation. Comments and internal names
  in the code are still Dutch; a contribution may use English there.

## Running locally

```bash
python3 -m unittest discover -s tests        # all tests, without internet
python3 showtools.py fetch                   # optional: the full OFL set (gitignored)
python3 showtools.py serve                   # web UI on http://127.0.0.1:8600
```

The tests run on the example fixtures in `data/samples/` and on a few real OFL files in
`tests/ofl_fixtures/`. They pass with and without the full OFL set. How showtools is tested,
including the checks outside the unit suite, is described in [docs/TESTING.md](docs/TESTING.md).

## Sending a change

1. Fork the repository and create a branch (`fix/…` or `feat/…`).
2. Write the test, see it fail, make it pass.
3. Run the full suite; it must pass on Linux, macOS and Windows (CI runs all three).
4. Open a pull request with what changed and why, and how you tested it.

## Reporting a bug

Give the command, the complete output, your operating system and Python version, and for a
fixture problem the key (`manufacturer/model`) or the fixture file.

## Data and licenses

- showtools itself is under the MIT license (`LICENSE`).
- The OFL fixture definitions are under the MIT license of the Open Fixture Library project.
  The full set is not included (`showtools.py fetch` downloads it); the few real files in
  `tests/ofl_fixtures/` are there with their license (`LICENSE`) and their source (`SOURCE.md`)
  in that directory. The same goes for the GDTF test files in `tests/gdtf_fixtures/`.
- Do not add fixture files whose license is unclear.
