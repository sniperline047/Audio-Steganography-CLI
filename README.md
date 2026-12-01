<div align="center">

<img src="docs/logo.svg" alt="An 8-bit cassette with a key hidden in its tape" width="300">

# Audio Steganography CLI

**Hide messages in sound, and see how it works.**

[![Test coverage](https://github.com/sniperline047/Audio-Steganography-CLI/raw/coverage_badge/coverage.svg)](https://github.com/sniperline047/Audio-Steganography-CLI/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-ee6c4d.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-2a9d8f.svg)](https://www.python.org/)

[Install](#install) · [Interactive mode](#interactive-mode) · [Commands](#commands) · [Arguments](#arguments) · [Explain mode](#explain-mode) · [What can the map survive?](#10-what-spells-can-the-map-survive) · [Go deeper](#go-deeper) · [Changelog](CHANGELOG.md)

</div>

> *"I solemnly swear that I am up to no good."*

Say that to the Marauder's Map and blank parchment turns into a secret map of Hogwarts. This project does something similar with sound: to most ears it's a little tune, but you know it's hiding a message.

```bash
audiosteg hide sample -m "I solemnly swear that I am up to no good." -o map.wav
audiosteg reveal map.wav
```

```
I solemnly swear that I am up to no good.
```

<p align="center">
  <img src="docs/demo.gif" alt="A terminal: audiosteg hides the oath in the included tune, reveals it, compares the two sounds, and explains how the letter M is hidden" width="800">
</p>

**How is that possible?** Digital sound is a long list of numbers, called samples. Changing a number from 12,581 to 12,580 makes a difference so small that you are very unlikely to hear it. Make many of those tiny changes and you can spell out a message. Hiding a message inside something ordinary is called **steganography**. No wand needed.

With it you can:

- 🤫 **Hide** a message in a WAV, FLAC, AIFF, or MP3 file, and **reveal** it again
- 🔐 **Lock** it with a passphrase
- 🔍 **Inspect** a file for hidden messages
- 🎧 **Compare** the original with the copy, by numbers or by ear
- 💥 **Attack** a copy on purpose, and see which messages survive
- 🎓 **Learn** how it works, bit by bit

> [!WARNING]
> **Without a passphrase, anyone can read, change, or replace your message.** This is a learning project that has not been audited, so don't trust it with real secrets. See [Security](docs/file_format.md#security).

## Install

You need [Git](https://git-scm.com/) and [Python](https://www.python.org/downloads/) 3.11 or newer. Download the project first:

```bash
git clone https://github.com/sniperline047/Audio-Steganography-CLI.git
cd Audio-Steganography-CLI
```

Then pick **one** way to install it.

### With uv (easiest)

With [uv](https://docs.astral.sh/uv/getting-started/installation/), the `audiosteg` command works from any folder:

```bash
uv tool install --editable ".[crypto]"
audiosteg --version
```

It answers `audiosteg 2.0.0`. What changed since the 2019 version is in the [changelog](CHANGELOG.md).

If your terminal can't find `audiosteg`, run `uv tool update-shell` and open a new terminal. Keep the downloaded folder: the command runs from it.

### With pip

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install ".[crypto]"
audiosteg --version
```

On Windows, use `py -m venv .venv` and `.venv\Scripts\activate` for the first two lines. With pip, activate the environment again in every new terminal.

<details>
<summary><b>Good to know</b></summary>

- `".[crypto,signal]"` adds the `echo`, `spread_spectrum`, and `phase` algorithms too, through [NumPy](https://numpy.org/). `[formats]` brings NumPy as well, so it adds them too. Everything else works without NumPy.
- `".[crypto,formats]"` adds FLAC, AIFF, and MP3 files, through [soundfile](https://python-soundfile.readthedocs.io/). WAV files work without it. Want everything? `".[crypto,signal,formats]"`.
- `[crypto]` adds encryption through the [cryptography](https://cryptography.io/) library. If it won't install, for example on a Mac with an Intel processor, use `.` instead of `".[crypto]"`. Everything except passphrases still works.
- To try it without installing, from the project folder: `uv run --extra crypto audiosteg`.
- With pip, `python -m audiosteg` does the same as `audiosteg`.

</details>

## Interactive mode

New here? Start with this. No spells to memorise:

```bash
audiosteg
```

A menu opens and asks for everything it needs:

```
What would you like to do?
  Hide a message
  Reveal a message
  Verify a message
  Inspect a file
  Compare two files
  Explain an algorithm
  List the algorithms
  Damage a copy: what spells can the map survive?
  Exit
```

| Key | What it does |
| --- | --- |
| ↑ ↓ | Move through the menu |
| Enter | Choose, or accept the answer in brackets |
| Esc | Go back one question |
| Ctrl-C | Leave (mischief managed) |

After most actions, the menu shows **the command that does the same**, so you learn the commands as you go. Your message and passphrase are never part of it.

To see the cassette on the welcome screen, use a terminal with 24-bit colour and at least 80 columns.

## Commands

Know what you want? Skip the menu. Each command does one job and exits.

`sample` is a tune that comes with the project. There's a longer one too, `sample_long`, made for the algorithms that hide in the sound itself: `echo`, `spread_spectrum`, and `phase`. Use your own `.wav` file in their place whenever you like.

### 1. Hide a message

```bash
audiosteg hide sample -m "I solemnly swear that I am up to no good." -o map.wav
```

`map.wav` is a new file in the folder you are in. The original is never changed.

### 2. Reveal it

```bash
audiosteg reveal map.wav
```

```
I solemnly swear that I am up to no good.
```

The program also reminds you that the message was not encrypted.

### 3. Lock it with a passphrase

Now anyone who tries your map without the passphrase is turned away:

```bash
audiosteg hide sample -m "I solemnly swear that I am up to no good." -o locked.wav -p
audiosteg reveal locked.wav
```

Both commands ask for the passphrase and don't show it while you type. `mischief-managed` is fun for practice, but pick a long one of your own for anything else: the whole internet knows that one. A lost passphrase can't be recovered.

The passphrase hides what the message says, not that there is one. Anyone can still find it with `inspect`, remove it, or replace it with another. (`inspect` can't find messages hidden with `-a lsb_keyed`.)

### 4. Check it arrived unchanged

```bash
audiosteg verify map.wav -m "I solemnly swear that I am up to no good."
```

### 5. Look for a hidden message

```bash
audiosteg inspect map.wav
```

```
What this file holds
File: map.wav
Format: 16-bit PCM WAV
Channels: 2 (stereo)
Sample rate: 22,050 Hz
Duration: 4.2812 s (94,400 frames)
Room with lsb: 23,586 bytes, or 23,546 encrypted
Room with lsb_2: 47,186 bytes, or 47,146 encrypted
Room with lsb_4: 94,386 bytes, or 94,346 encrypted
Room with lsb_matching: 23,586 bytes, or 23,546 encrypted
Room with lsb_parity: 2,936 bytes, or 2,896 encrypted
Room with lsb_keyed: 23,546 bytes, always encrypted
Room with echo: none, the sound is too short
Room with spread_spectrum: none, the sound is too short
Room with phase: an empty message only. Not every sound works.
Hidden message: lsb, not encrypted, 41 bytes
Only the header of the message was read, so damage further on is not detected. A message hidden with lsb_matching looks the same as one hidden with lsb.
```

### 6. Compare the two sounds

```bash
audiosteg compare sample map.wav
```

```
Sounds the same? Very likely. The change is far quieter than the sound, but only listening can tell.
Quality:         Excellent (SNR: 101.7 dB)
Changed:         218 of 188,800 samples (0.11%), from 0.000 s to 0.010 s
To see every number, add --details. To listen, add --play.
```

Want to hear it? `--play` plays the original, the copy, and then the difference between them, made louder:

```bash
audiosteg compare sample map.wav --play
```

### 7. Make the map sing

`echo` hides the message in the sound itself, as tiny echoes. It needs the `[signal]` extra and a longer sound, so use `sample_long`:

```bash
audiosteg hide sample_long -a echo -m "I solemnly swear that I am up to no good." -o echo_map.wav
audiosteg reveal echo_map.wav
```

```
Message hidden
Output: echo_map.wav
Algorithm: echo
Encrypted: no, anyone can read the message
I solemnly swear that I am up to no good.
```

One honest warning: unlike the others, this echo can be heard, and `compare sample_long echo_map.wav` calls the copy Poor.

Two more ways to hide in the sound itself. `spread_spectrum` whispers each bit as faint noise that only the right pattern finds, and `phase` nudges where some of the sound's waves start, which holds four times as much:

```bash
audiosteg hide sample_long -a spread_spectrum -m "Mischief managed." -o whisper_map.wav
audiosteg hide sample_long -a phase -m "Messrs Moony, Wormtail, Padfoot, and Prongs are proud to present the Marauder's Map." -o phase_map.wav
```

`reveal` finds both on its own. Add `-p` to `spread_spectrum`, and even the pattern comes from your passphrase, so `inspect` can't find the map. Honest again: nobody has listened closely. By the numbers, the whisper is much quieter than the echo, but it is still a soft hiss, and `phase` changes about as much as the echo does.

### 8. Fold the map smaller with FLAC

WAV files are big. FLAC squeezes the same sound into a smaller file, like folding the map, and unfolds it to exactly the same numbers. Every sample comes back, so the message does too. It needs the `[formats]` extra:

```bash
audiosteg hide sample -m "I solemnly swear that I am up to no good." -o map.flac
audiosteg reveal map.flac
```

```
Message hidden
Output: map.flac
Algorithm: lsb
Encrypted: no, anyone can read the message
I solemnly swear that I am up to no good.
```

The included tune is 378 KB as a WAV file and `map.flac` is 114 KB, with the same samples. AIFF, Apple's cousin of WAV, keeps every sample too: use `-o map.aiff`. Give `hide` a FLAC or AIFF file and the copy stays FLAC or AIFF.

### 9. Soak the map into an MP3

Saving an MP3 needs the `[formats]` extra, which includes NumPy too. MP3 makes files small in another way: it doesn't keep the samples at all. It splits the sound into bands of pitches, rounds each band as much as ears allow, and rebuilds every sample from those rounded bands. On the longer tune at 128 kbps, the rebuilt samples are a median of 84 steps off, so the lowest bit is right only half the time, which is pure chance. The `lsb` family writes in exactly those lowest bits, like ink in the margins, so MP3 scrubs that map clean. `audiosteg` refuses, with the reason:

```bash
audiosteg hide sample -m "I solemnly swear that I am up to no good." -o map.mp3
```

```
Error: A message hidden with an lsb algorithm cannot be saved as MP3. The lsb algorithms hide bits in the tiniest details of the samples, and MP3 makes files small by throwing away exactly those details.
Choose an output name that ends in .wav, .flac, or .aiff, or hide with phase, spread_spectrum, or echo, which can be saved as MP3.
```

`phase`, `spread_spectrum`, and `echo` write in the sound itself, like ink that soaked into the parchment, so their map can survive. `spread_spectrum` lets 1,024 samples vote on each bit, so the rounding mostly cancels out, and `phase` hides in strong pitches that MP3 keeps carefully. Before anything is saved, `hide` encodes the MP3 in memory, decodes those exact bytes, and reads the map back. If the weakest level doesn't survive, it tries a stronger one, and if none does, it saves nothing:

```bash
audiosteg hide sample_long -a phase -m "Mischief managed." -o map.mp3
audiosteg reveal map.mp3
```

```
Message hidden
Output: map.mp3
Algorithm: phase
Encrypted: no, anyone can read the message
MP3: 192 kbps, read back before saving
Level: 5 degrees, the weakest that survived
SNR: 23.7 dB (the change for the message)
Keep the MP3 file as it is. A decoder that ignores its gapless tag (LAME) shifts
the sound by about 1,105 samples and loses the message.
The compare command also counts what MP3 itself changes, so it shows a lower SNR
than this.
Mischief managed.
```

`map.mp3` is 923 KB; the same map as a WAV file is 3.4 MB. `compare sample_long map.mp3` shows a lower SNR than `hide` does, because it also counts what MP3 itself changed. Choose the bitrate with `--bitrate 128`: 96 kbps or more, or 64 for `phase`. Start from an MP3 file and the copy gets about its bitrate, so it doesn't grow. Honest again: `phase` survived MP3 on every sound measured, `spread_spectrum` on nearly every one, and `echo` needs a loud echo and still fails on some sounds, such as a steady tone. Details: [MP3 output](docs/file_format.md#mp3-output).

An MP3 file can also be the tune you start from: `audiosteg hide song.mp3 -m "Hi"` reads it and saves `song.stego.wav`, and with `-a phase` it saves `song.stego.mp3`.

> [!TIP]
> Share the file as it was saved. WAV, FLAC, and AIFF keep every sample, and the map, exactly. Converting it to MP3 again, editing it, or sending it through an app that compresses audio wipes an `lsb` map clean, and may smudge the others. Tags such as the title or artist are not copied to the new file.

### 10. What spells can the map survive?

A real map gets rained on, folded, and dropped in the lake. `attack` does that to a copy of your file, on purpose, and then checks whether the message is still there, **without ever showing the message**. It needs the `[signal]` extra:

```bash
audiosteg attack map.wav --with noise:30dB
```

```
Damaged copy written
Output: map.damaged.wav
Attacks: noise:30dB
Seed: 7
Message before: lsb, not encrypted
Message after: not found
Hidden bits changed: 52%
To try reading it yourself, use reveal on the damaged copy.
```

A whisper of hiss, 30 dB quieter than the tune, and the `lsb` map is gone: about half of its bits are wrong, which is as good as random. Try `--with invert` (the sound upside down) and the same map survives, because `-x` has the same lowest bit as `x`. Chain spells with more `--with`, such as `--with gain:-6dB --with echo:80ms`.

Want the whole duel at once? `--table` hides the oath with every algorithm, casts 20 spells on each copy, and shows what survived, with a line on why. Four rows of it, for the three that hide in the sound itself:

```bash
audiosteg attack sample_long --table
```

```
Hidden in the sound  echo    spread_spectrum  phase
noise:20dB           -- 10%  ok 1%            ok 3%
gain:-6dB            ok 0%   ok 0%            ok 0%
low_pass:4000Hz      -- 4%   -- 61%           -- 81%
invert               ok 0%   ok 0%            ok 0%
```

The honest scorecard, measured on six sounds:

- The `lsb` family survives almost nothing: 2 to 4 of 18 spells. Noise, any change of volume, resampling, filters, and reverb all wipe it. It survives `invert` and an even `dc` offset, and a cut at the end or an 80 ms echo only by luck, because a short message sits in the first few milliseconds.
- `echo`, `spread_spectrum`, and `phase` survive 5 to 15 of 18, depending on the sound. A real low-pass filter, like an old telephone, breaks `spread_spectrum` and `phase` even at 8 kHz: it delays and turns each pitch a little, which to them is like a tiny shift. `echo` survives it more often.
- A cut at the start or a little added silence almost always wipes the map: no algorithm searches for where its message starts. Only `echo` may survive a cut or a shift of a few milliseconds, much shorter than its blocks.
- `invert` turns the sound upside down, which ears cannot hear. `spread_spectrum` and `phase` read every bit the wrong way round at first, so when they find nothing, they read the sound the other way round, and the map comes back exactly. `reveal` and `verify` say when that happened.
- A damaged map is never read out as the wrong words: checksums and error correction catch it.

- `--with mp3:128kbps` turns a copy into an MP3 file and back. Every `lsb` map is gone; `phase` and `spread_spectrum` maps came back exactly on all six sounds measured, down to 96 kbps.

Every table, every spell, and why: [What can the map survive?](docs/robustness.md)

## Arguments

These are the ones you'll use most. Add `--help` to any command to see them all, or read the [full command reference](docs/commands.md).

| Command | Argument | What it does |
| --- | --- | --- |
| `hide`, `verify` | `-m "TEXT"` | The message, or the one you expect |
| `hide`, `verify` | `--message_file FILE` | Take the message from a text file |
| `hide` | `-o FILE` | The name of the new file. Ending it in `.flac`, `.aiff`, or `.mp3` chooses that format. MP3 works with `phase`, `spread_spectrum`, and `echo`. |
| `hide` | `--bitrate 128` | The bitrate of an MP3 file, in kbps |
| `hide` | `--force` | Replace a file that already exists |
| `hide`, `reveal`, `verify` | `-a lsb` | Choose the algorithm, by a name from the table below. `reveal` and `verify` usually find it themselves. |
| `hide`, `reveal`, `verify` | `-p` | Ask for a passphrase |
| `hide`, `reveal`, `verify` | `--passphrase_file FILE` | Take the passphrase from a file |
| `compare` | `--details` | Show and explain every number, with waveforms |
| `compare` | `--show snr,where` | Show only what you choose |
| `compare` | `--from 0 --to 0.2` | Look at one part, in seconds |
| `compare` | `--play` | Listen |
| `compare` | `--save_difference FILE` | Save the difference as a sound |
| `explain` | `--letter M` | The character to hide |
| `explain` | `--file FILE` | Use samples from your own file |
| `explain` | `--step` | Go one step at a time |
| `attack` | `--with noise:30dB` | Damage a copy in one way; repeat it for more |
| `attack` | `--table` | Every algorithm against every attack |
| any | `--json` | Output for other programs |
| any | `--plain` | No colour, no drawing |

`-m` can end up in your shell history. For anything private, leave it out, and `hide` asks you to type the message instead.

**Which algorithm?**

| Name | What it does | Choose it for |
| --- | --- | --- |
| `lsb` (default) | Hides 1 bit in each sample | The best sound |
| `lsb_2`: Enhanced LSB (2 bit) | Hides 2 bits in each sample | Longer messages, with a little more noise |
| `lsb_4`: Enhanced LSB (4 bit) | Hides 4 bits in each sample | The longest messages, with the most noise |
| `lsb_matching` | Adds or subtracts 1 instead of replacing a bit | Leaving less of a pattern. It is read as `lsb`. |
| `lsb_parity` | Hides 1 bit in each group of 8 samples | Short messages, with the changes spread out |
| `lsb_keyed` | Encrypts the message and scatters its bits with your passphrase | A map that `inspect` can't even find. Add `-p` to read it. |
| `echo` | Hides 1 bit in each block of 1,024 frames, as a short echo you can hear | Seeing how sound itself can carry a message. Very little room; needs `[signal]` and uses `sample_long`, the longer tune. |
| `spread_spectrum` | Hides 1 bit in each block of 1,024 frames, as faint noise that only its pattern finds | A much quieter change than `echo`, as a soft hiss. With `-p`, a map that `inspect` can't find. Same little room; needs `[signal]`. |
| `phase` | Hides 1 bit in each block of 256 frames, by turning where some waves start | Four times the room of `echo`, but about as audible. Fails on silence; needs `[signal]`. |

## Explain mode

Welcome to class. `explain` takes one letter and hides it in real samples in front of you. Let's use **M**, for Marauder:

```bash
audiosteg explain lsb --letter M --step
```

Press Enter to move to the next step. The letter first becomes eight bits, `01001101`, and then each bit goes into a sample:

```
Step 3: put the bits into the samples
These are the bits of the lowest byte of each sample. Changed bits are in [brackets].
  1. hide 0: 0010010[1] -> 0010010[0]  value 12581 -> 12580  -1
  2. hide 1: 1000110[0] -> 1000110[1]  value 9100 -> 9101    +1
  3. hide 0: 10010100   -> 10010100    value 12436 -> 12436  no change
  4. hide 0: 1111000[1] -> 1111000[0]  value 8945 -> 8944    -1
  5. hide 1: 01000101   -> 01000101    value 12101 -> 12101  no change
  6. hide 1: 11101111   -> 11101111    value 8687 -> 8687    no change
  7. hide 0: 01001000   -> 01001000    value 11592 -> 11592  no change
  8. hide 1: 10001111   -> 10001111    value 8335 -> 8335    no change

Step 4: read the bits back
Reading the same bits gives 'M' again.
3 of 8 samples changed, by at most 1 here. This algorithm can change a sample by at most 1, out of 32,768.
```

Read line 1 like this: the bit to hide is `0`, but the sample ends in `1`. So its last bit changes to `0`, and the value drops from 12,581 to 12,580. In line 3 the last bit is already right, so nothing changes.

**Homework:**

```bash
audiosteg explain
audiosteg explain lsb_2 --letter M
audiosteg explain lsb_parity --letter M
```

They list every algorithm, show how two bits fit in each sample, and show how one bit is spread over 8 samples. In a terminal, the sentences are broken to fit its width; commands and rows of numbers are never broken.

## Go deeper

| Page | What's in it |
| --- | --- |
| [Commands](docs/commands.md) | Every option, the menu, JSON, exit codes, supported audio files |
| [Metrics](docs/metrics.md) | What SNR and the other numbers mean, and what they can't tell you |
| [Algorithms and file format](docs/file_format.md) | How much fits, sound quality, every byte of the format, security |
| [What can the map survive?](docs/robustness.md) | Every attack, measured tables of what survives, and why |
| [Use from Python](docs/python_api.md) | The Python API, moving from the old layout |
| [Changelog](CHANGELOG.md) | What changed in each version |
| [Contributing](CONTRIBUTING.md) | Project layout, development, adding your own algorithm |

## License

[MIT](LICENSE) © 2019-2026 sniperline047. This is a learning project with no connection to Harry Potter or its owners.

*Mischief managed.*
