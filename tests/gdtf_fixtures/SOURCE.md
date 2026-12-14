# Source of these test files

Unmodified copies from [opengdtf](https://github.com/Firionus/opengdtf) by Johannes Fried
(Firionus), directory `tests/example_files/examples/channel_layout_test/`, at commit
`8103c30d7ba60a739cf5e880052f0a7eedae1191`. License: MIT, see `LICENSE` in this directory.

- `Test@Channel_Layout_Test_v1-2@replicated_v1-1_channel_layout_test.gdtf` and
  `Test@Channel_Layout_Test@v1_first_try.gdtf`: the same test fixture, as GDTF 1.2 and as GDTF 1.1.
- `Test@Channel_Layout_Test@v1_first_try.channel_clash.gdtf`,
  `….missing_break_in_geometry_reference.gdtf` and `….empty.gdtf`: invalid variants.
- `expected_channel_layout.md`: the expected channel layout of the test fixture.

`tests/test_gdtf_echt.py` reads `expected_channel_layout.md` and compares the import with it slot
by slot. The layout therefore comes from outside showtools, not from our own reading of the spec.
