# Changelog

All notable changes to this project are written down here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## 2.0.0 - 2026-12-01

The first tagged release, after the 2019 college project, rebuilt as the installable `audiosteg` package.

### Added

- Algorithms: `lsb`, Enhanced LSB (2 bit) and (4 bit) as `lsb_2` and `lsb_4`, `lsb_matching`, `lsb_parity`, and `lsb_keyed`, which scatters the bits with a passphrase.
- Algorithms that hide in the sound itself, with the `[signal]` extra: `echo`, `spread_spectrum`, and `phase`. Their messages carry Reed-Solomon error correction, and the longer tune `sample_long` suits them.
- The ASTG message format: a header with a CRC-32 that catches damage, and optional encryption with AES-256-GCM and a key from scrypt (`-p`, with the `[crypto]` extra).
- A guided menu: run `audiosteg` with nothing after it. It shows the command that does the same after most actions.
- The commands `hide`, `reveal`, `verify`, `inspect`, `compare`, `explain`, `algorithms`, and `attack`, with `--json` and `--plain` for each.
- `attack`, which damages a copy on purpose and checks whether the message survives, and [What can the map survive?](docs/robustness.md) with the measured results.
- FLAC, AIFF, and MP3 files as input, and FLAC and AIFF as output, with the `[formats]` extra.
- MP3 output for `phase`, `spread_spectrum`, and `echo`: `hide` reads the message back from the encoded MP3 before saving it.
- `spread_spectrum` and `phase` messages are also read from sound that was turned upside down (the `invert` attack), with or without a passphrase. `reveal` and `verify` say so, and `--json` gives `upside_down`.
- `explain` breaks its sentences to fit the terminal.
- Tests on Linux, Windows, and macOS with Python 3.11 to 3.15, and documentation in `docs/`.

### Changed

- The code moved into the `audiosteg` package with a Python API (`from audiosteg import encode, decode`). See [Moving from the old layout](docs/python_api.md#moving-from-the-old-layout).
- A new file is saved next to where you are, as `INPUT.stego.wav` by default, and an existing file is replaced only with `--force`.

### Removed

- The 2019 algorithms `basic`, `enhanced`, and `enhanced_flip`. Files that only they could read are reported as holding no message.
