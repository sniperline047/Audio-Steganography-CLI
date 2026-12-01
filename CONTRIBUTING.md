# Contributing

Thanks for helping! Start with the [README](README.md) to see what the project does.

## Send a change

1. Fork the repository.
2. Create a branch (`git checkout -b my_new_feature`).
3. Set up the project and run the checks in [Development](#development).
4. Commit your changes.
5. Push the branch and open a pull request.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements_dev.txt -e ".[crypto,signal,formats]"
ruff check .
ruff format --check .
mypy
pip-audit --skip-editable
pytest --cov
python -m build
```

On Windows, activate the environment with `.venv\Scripts\activate`.

Mark a test that needs the `crypto` extra with `@pytest.mark.needs_crypto`, one that needs the `signal` extra (NumPy) with `@pytest.mark.needs_signal`, and one that needs the `formats` extra (soundfile) with `@pytest.mark.needs_formats`. It is skipped when the library is missing, unless the environment variable `AUDIOSTEG_REQUIRE_CRYPTO`, `AUDIOSTEG_REQUIRE_SIGNAL`, or `AUDIOSTEG_REQUIRE_FORMATS` is set. The `make_sound` fixture makes FLAC, AIFF, and MP3 files for a test with soundfile itself, so no audio files are kept in the repository. The automated checks run the tests with all extras and without any, and set these variables when the extras are installed. Each extra alone is tried with the built package. They run on Linux and Windows for every pull request, and on macOS once a week or when started by hand.

Test coverage must stay at 90% or more. A code file has at most one test file, in the same folder under `tests/` as under `src/audiosteg/`. Some tests compare the examples in `docs/` with the real output.

### Audio formats

`core/wav_io.py` opens every file as a WAV file: `open_audio` reads a WAV file directly and decodes any other format into a WAV file in memory first, so the algorithms never see the difference. Only `core/other_formats.py` imports soundfile, inside a function, so that WAV files work without the `formats` extra.

A file is decoded into one buffer of its final size (MP3 files grow theirs, as their length is often only estimated), and the WAV header in front of it is never copied together with it, so decoding needs little more memory than the decoded sound. `DECODED` in `core/wav_io.py` keeps the last two decoded files, so that `inspect`, `reveal`, and `compare` decode each file once although every algorithm opens it again. `read_audio` takes the sound out of it, because `hide` changes the frames. A test fixture empties it between tests.

AIFF is read with soundfile but written by `core/aiff.py` with the standard library. libsndfile 1.2.2, which soundfile includes, writes a wrong AIFF file for 8-bit sound with an odd number of samples: it counts the padding byte at the end as one more frame, so the file reads back one sample longer. Our own writer leaves that byte out of the count, and a test reads every width and channel count back through soundfile. libsndfile also quietly changes AIFF sample rates that are not usable numbers: infinity becomes 67,108,864 Hz, 2³⁰ Hz or more becomes 800,000,000 Hz, and anything below 1 becomes 1 Hz. `check_aiff_header` reads the COMM chunk first and refuses such files, and we never write a rate of 2³⁰ Hz or more.

libmpg123, inside libsndfile, prints lines of its own to stderr for some damaged MP3 files. `quiet_errors` in `core/other_formats.py` points file descriptor 2 at the null device while an MP3 file is opened and decoded, and then restores it, so only our explanation is shown. libsndfile must be 1.2.2 or newer, which every soundfile wheel includes; an older libsndfile of the system is refused.

MP3 is decoded once, from the start, without seeking. A seek to the start changes what libsndfile decodes, and other decoders differ by 1 in some samples (macOS in about 1 in 40), so a test only compares an MP3 file with soundfile's decoding on the same computer, never with a stored hash.

`core/mpeg_file.py` writes MP3 files for `hide` and the `mp3` attack, and decodes them in memory with the same reader as a saved file. Three things to know before changing it:

- libsndfile's MP3 writer garbles 16-bit stereo samples (about half as loud, SNR -1.3 dB). Always give it floating point numbers, the sample divided by 2^(bits - 1), as `encode` does; a test checks stereo.
- libsndfile takes a compression level, not a bitrate, and refuses 1.0. The table of levels gives the middle of the range of levels for each bitrate, measured with libsndfile 1.2.2. A test reads the bitrate back from the first frame header at every MP3 sample rate, so a new libsndfile that maps levels differently fails it.
- Never seek. The decoded sound has the same length and first frame as the input only because LAME writes its delay into a tag and mpg123 removes it while reading from the start; a test checks the length and that the offset is 0.
- Below about 56 kbps the first frame is too small for that tag, and the sound comes back 1,105 frames late. `round_trip` compares the decoded length with the input and refuses such a bitrate, and `lowest_in_place` finds the lowest that works by encoding a little silence (the result depends only on the rate, the channels, and the bitrate). A test covers every bitrate at every rate.

The verify loop of `hide` lives in `hide_in_mp3` in `core/stego_file.py`: each level of `mp3_levels` is hidden, encoded, decoded, and read, and only a level that reads back exactly is saved. For MP3, strain must be below 0.5, not at it as for WAV, so `Mp3Check.comfortable` has its own comparison and WAV outputs stay the same bytes. Tests never compare MP3 bytes with a stored hash.

### The demo

`docs/demo.py` records `docs/demo.cast` by running real commands in a terminal of their own, and draws `docs/demo.gif` from it. Run it again after a change to what those commands show; its docstring has the command. It needs a POSIX system, and with `--from_cast` it only draws the GIF again.

## Project layout

```
Audio-Steganography-CLI/
├── .github/                Automated checks
├── docs/                   Reference pages, the logo, and the demo (demo.py records it)
├── scripts/
│   └── generate_sample_audio.py
├── src/audiosteg/
│   ├── algorithms/
│   │   ├── detection.py    Detection and decode
│   │   ├── echo.py         Short echoes in blocks of sound
│   │   ├── lsb.py          lsb and lsb_2
│   │   ├── lsb_four.py     Four bits per sample
│   │   ├── lsb_keyed.py    Scattered by a passphrase
│   │   ├── lsb_matching.py Whole samples by +1 or -1
│   │   ├── lsb_parity.py   One bit per 8 samples
│   │   ├── phase.py        Turned phases in blocks of sound
│   │   ├── registry.py     The names of the algorithms
│   │   └── spread_spectrum.py Faint patterns in blocks of sound
│   ├── analysis/
│   │   ├── attacks.py      Damage to a sound on purpose
│   │   ├── difference.py   The amplified difference
│   │   ├── echo_walkthrough.py One character as echoes
│   │   ├── inspection.py   What a file is and holds
│   │   ├── quality.py      The metrics
│   │   ├── robustness.py   Which messages survive which attack
│   │   ├── samples.py      Samples as numbers, block by block
│   │   ├── signal_walkthrough.py One character as patterns or phases
│   │   ├── walkthrough.py  One character in real samples
│   │   └── waveform.py     The numbers behind a waveform
│   ├── cli/
│   │   ├── commands/       One file per command
│   │   ├── accuracy.py     Message comparison
│   │   ├── attack_view.py  Text and JSON of attack
│   │   ├── change_view.py  Changed samples of explain
│   │   ├── compare_view.py Text and JSON of compare
│   │   ├── echo_view.py    Text and JSON of explain echo
│   │   ├── explain_view.py Text and JSON of explain
│   │   ├── guided/         Guided mode: menu, forms, questions
│   │   ├── errors.py       Plain explanations of errors
│   │   ├── inspect_view.py Text and JSON of inspect
│   │   ├── logo.py         The logo
│   │   ├── main.py         Program entry point
│   │   ├── message_input.py Messages from options, files, and pipes
│   │   ├── options.py      Options that commands share
│   │   ├── parser.py       The command line
│   │   ├── passphrase.py   Passphrases from prompts and files
│   │   ├── player.py       Playing sound
│   │   ├── questions.py    Questions of the commands
│   │   ├── results.py      What the commands found or did
│   │   ├── signal_view.py  Text and JSON of explain spread_spectrum and phase
│   │   ├── views.py        Text and JSON output
│   │   └── waveform_view.py Drawing a waveform
│   ├── core/
│   │   ├── aiff.py         AIFF writing
│   │   ├── algorithm.py    The Algorithm type
│   │   ├── audio_format.py Telling audio formats apart
│   │   ├── crypto.py       Optional encryption
│   │   ├── header.py       The container around a message
│   │   ├── keyed.py        Containers scattered by a key
│   │   ├── message_codec.py Message and bit conversion
│   │   ├── mpeg_file.py    Write MP3 at a constant bitrate, decode it in memory
│   │   ├── other_formats.py FLAC, AIFF, and MP3 with soundfile
│   │   ├── protection.py   Error correction around a container
│   │   ├── reed_solomon.py Correcting wrong bytes
│   │   ├── scatter.py      A random order of numbers
│   │   ├── signal_algorithm.py The SignalAlgorithm type
│   │   ├── signal_file.py  Hiding and reading in blocks of sound
│   │   ├── signal_keyed.py Blocks whose patterns a passphrase decides
│   │   ├── signal_samples.py Samples as numbers with NumPy
│   │   ├── stego_file.py   Hiding and reading with one algorithm
│   │   └── wav_io.py       Audio reading and writing, as WAV
│   ├── data/
│   │   ├── sample.wav
│   │   └── sample_long.wav
│   ├── utils/
│   │   ├── output_path.py  Output path checks
│   │   ├── safe_write.py   One-step file writing
│   │   └── text.py         Safe terminal text
│   ├── __main__.py         Runs python -m audiosteg
│   └── errors.py           Error types
├── tests/                  Same folders as src/audiosteg/
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE
├── README.md
├── pyproject.toml
└── requirements_dev.txt
```

Imports point one way: `cli` uses `analysis`, `analysis` uses `algorithms`, `algorithms` uses `core`, and `core` uses `utils`. A folder may also use any folder further along that chain, but never one before it.

`src/audiosteg/data/sample.wav` and `sample_long.wav` are original tunes, under the same licence as the code. Run `python scripts/generate_sample_audio.py` to create them again. Both must stay identical, byte for byte.

## Add an algorithm

A normal `pip install .` copies the code, so later edits have no effect. While you work on the code, install the project in editable mode, or run it with `uv run audiosteg`:

```bash
pip install -e .
```

1. Create `src/audiosteg/algorithms/my_new_algorithm.py`:

   ```python
   """Hide one bit in the second lowest bit of each sample."""

   from audiosteg.core.algorithm import Algorithm


   def embed_bits(byte: int, bits: tuple[int, ...]) -> int:
       """Replace the second lowest bit of a byte."""
       return (byte & 253) | (bits[0] << 1)


   def extract_bits(byte: int) -> tuple[int, ...]:
       """Read the second lowest bit of a byte."""
       return ((byte >> 1) & 1,)


   MY_NEW_ALGORITHM = Algorithm(
       name="My New Algorithm",
       bits_per_byte=1,
       embed_bits=embed_bits,
       extract_bits=extract_bits,
       explanation="Explains the idea in one line.",
       strengths=("Says what it is good at.",),
       weaknesses=("Says what it is bad at.",),
   )
   ```

   The functions get only the lowest byte of each sample. `bits_per_byte` must be 1, 2, 4, or 8. `strengths` and `weaknesses` are optional and shown by `explain`, which computes everything else with the two functions. `how` is optional too: `explain` shows it where the bits are changed.

2. Import it in `src/audiosteg/algorithms/registry.py` and add one line to `ALGORITHMS`, with the name for the command line:

   ```python
   "my_new_algorithm": MY_NEW_ALGORITHM,
   ```

If an algorithm needs more than the lowest byte of one sample, make a subclass of `Algorithm` and replace its methods:

- `embed_group(samples, sample_width, bits)` gets whole samples as they are stored and returns as many changed bytes. `lsb_matching.py` uses it to move whole samples.
- `extract_group(low_bytes)` gets the lowest byte of each sample of a group and returns the bits.
- `samples_per_group` says how many samples carry `bits_per_byte` bits together. `lsb_parity.py` uses 8 and both methods.
- `parity=True` makes `explain` show the parity of the lowest bits of each group. Without it, `explain` shows the lowest byte of every sample.

Random choices use `secrets` through a field that tests can replace, such as `choose`. Two more fields need no subclass:

- `keyed=True` encrypts every message and scatters it over the samples by the passphrase. It needs groups of one sample. Such a message is not detected, and the program tries only one keyed algorithm by itself: `lsb_keyed`. Name any other with `-a`, or pass it to `decode`.
- `reads_like=LSB` says that another algorithm reads the messages, so that they are not detected twice.

The commands, the guided mode, detection, the capacity check, and the file handling need no changes.

### Add an algorithm for whole blocks of sound

An algorithm that has to see the sound as numbers is a subclass of `SignalAlgorithm` (in `core/signal_algorithm.py`) instead. It gets the error correction, the samples of every format, the read-back before saving, and the commands for free:

- `prepare(first_frame, frames, bits)` returns what all channels of a piece have in common, such as how loud each echo is.
- `make_change(sound, shared)` gets one channel as floating point numbers, with `history_frames` earlier frames at its start, and the result of `prepare`. It returns what to add to every frame after them. The engine calls both with a few whole blocks at a time, multiplies the result by the level, and takes care of loud sounds. Their results must depend only on the arguments, because they are called twice for each piece.
- `change(sound, shared, level)` does the multiplying. Override it when the level is not a factor, such as the margin of `phase`, or the smallest change of `spread_spectrum`.
- `find_signs(blocks, first_block)` gets one row for each block, with all channels added together, and the number of the first block in the file. It returns two numbers for each: how much it looks like a hidden 0 and like a hidden 1.
- `block_frames` is how many frames carry a bit, `tail_frames` how many change after the last block, and `levels` are the strengths to try, the weakest first.
- `earlier` names the algorithms that are detected before it. Old markers of the ones for samples are hidden, and a file in which one for blocks still finds a message is refused.
- `pattern_from_passphrase`, `with_pattern(key)`, `prefix_size`, and `stored_size` let a passphrase decide the patterns, as in `spread_spectrum.py` and `core/signal_keyed.py`.

`echo.py` is an example, and `spread_spectrum.py` and `phase.py` are two more. Only such a module may use NumPy, and only through `load_numpy()` inside a function, so that everything else works without it. `explain` needs its own walkthrough and view, like `echo_walkthrough.py` and `echo_view.py` or `signal_walkthrough.py` and `signal_view.py`, and one branch in `cli/commands/explain.py`.

Detection tries the algorithms in order and stops at the first message. If the input audio already holds a message from an algorithm earlier in the list, that old message can be found instead of the new one. To avoid this, pass the algorithm to `decode`, or use `-a`.
