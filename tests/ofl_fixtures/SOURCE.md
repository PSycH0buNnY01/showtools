# Source of these test files

These files come from the [Open Fixture Library](https://github.com/OpenLightingProject/open-fixture-library).
License: MIT, copyright (c) 2017 Florian & Felix Edelmann; the license text is in `LICENSE` in this
directory.

- `5star-systems/spica-250m.json`, `adb/alc4.json`, `american-dj/mega-bar-rgba.json` and
  `chauvet-dj/megastrobe-fx12.json` are in the download format of the OFL website. That format adds
  the fields `fixtureKey`, `manufacturerKey` and `oflURL` and a versioned `$schema`; every other field
  equals the file in the master branch of the upstream repository.
- `cameo/auro-spot-100.json` is byte-identical to `fixtures/cameo/auro-spot-100.json` upstream (git
  blob `8fffacbef45fb0212240dabb47b8fa6165e6e749`, last changed upstream on 2021-08-20 in commit
  `62fb8e774035`).

Checked against the upstream repository on 2026-12-13.
