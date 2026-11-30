# What can the map survive?

[Back to the README](../README.md)

A file with a hidden message rarely stays as it was. Someone turns it down, trims the silence at the start, adds a little reverb, or plays it through a filter. `attack` does those things on purpose, to a copy, so that you can see which messages survive. It needs the `signal` extra (`pip install ".[signal]"`): every attack works with NumPy. Without it, the command explains what to install, and the guided mode says `Needs [signal].`

```bash
audiosteg hide sample -m "I solemnly swear that I am up to no good." -o map.wav
audiosteg attack map.wav --with noise:30dB
audiosteg attack sample_long --table
```

## Damage a copy

`audiosteg attack FILE --with ATTACK` writes a damaged copy, `FILE.damaged.wav` in the current folder unless `-o` says otherwise (a FLAC or AIFF file stays FLAC or AIFF). The input is never changed. Repeat `--with` to apply several attacks in order, each to the stored result of the one before: `--with gain:+6dB --with gain:-6dB` clips first and then makes it quieter, so the loud parts stay flattened.

Then the message of the copy is read again and compared with the message before the attack, **without showing either**:

```
Damaged copy written
Output: map.damaged.wav
Attacks: noise:30dB
Seed: 7
Message before: lsb, not encrypted
Message after: not found
Hidden bits changed: 52%
```

| Message after | Meaning |
| --- | --- |
| read exactly, the same as before | Every character came back |
| found, but damaged, so it is not shown | The start of a message is still there, but its checksum or error correction says that it changed. A damaged message is never shown, because it could look right and be wrong |
| not found | Nothing that looks like a message is left |
| still found, but not checked | The message is encrypted and there is no passphrase, or it could not be read before the attack either |

**Hidden bits changed** compares the bits where the message was hidden, before and after, without correcting any. About 50% is what random bits give: nothing is left. It is not shown for `lsb_keyed`, or for `spread_spectrum` with a passphrase, because only the passphrase says where their bits are.

A message of `lsb_keyed`, or of `spread_spectrum` with a passphrase, cannot be detected, so without a passphrase `attack` says that it cannot check one, not that there is none. Add `-p` or `--passphrase_file` to check it; a wrong passphrase is an error, as with `reveal`. `-a` names the algorithm instead of detecting it.

## The table

`audiosteg attack SOUND --table` hides a message with every algorithm, damages each copy in every way below, reads each copy again, and shows a table: `ok` for read exactly, `dmg` for found but damaged, and `--` for not found, each with the share of hidden bits that changed. Short "why" lines follow, one for each attack. The copies are made in a temporary folder and removed; nothing is written where you are.

| Option | Meaning |
| --- | --- |
| `-m TEXT`, `--message_file FILE` | The message (default: `I solemnly swear that I am up to no good.`, 41 bytes) |
| `--with ATTACK` | Only these attacks, instead of the usual list |
| `-a ALGORITHM` | Only these algorithms; repeat it |
| `-p`, `--passphrase_file FILE` | Add `lsb_keyed` and `spread_spectrum` with that passphrase. Without one, the table says how to add them. There is no built-in passphrase: a passphrase that everyone knows protects nothing |
| `--seed N` | The seed of `noise` and `reverb` (default: 7) |

`sample` (4.28 s) is too short for `echo`, `spread_spectrum`, and `phase`, which the table says, so use `sample_long`. The oath fits every algorithm on `sample_long`: `echo` and `spread_spectrum` hold 86 bytes there (46 encrypted), and `phase` 396. A message too long for an algorithm leaves its column out, with the reason. An attack that cannot be used on a sound, such as `low_pass:4000Hz` at 8,000 Hz or a cut as long as the sound, leaves its row empty, with the reason. `mono` is left out for a sound with one channel. Two lossless rows, `flac` and `aiff`, save each copy as FLAC and AIFF and read it back; they need the `formats` extra and are left out without it.

The guided mode has the same two choices under **Damage a copy: what spells can the map survive?** Its table always uses the oath.

## The attacks

A value without a unit uses the unit in the table. `noise:30` and `noise:30dB` are the same, and `shift:0.5s` is `shift:500ms`.

| Attack | Unit | Default | What it does |
| --- | --- | --- | --- |
| `noise` | dB | 30 | Adds random hiss this many dB quieter than the sound (the signal-to-noise ratio, from -20 to 120). Silence stays silent |
| `gain` | dB | -6 | Makes it louder (+) or quieter (-). Samples that would be too loud stay at the loudest (clipping) |
| `bits` | bits | 8 | Keeps only this many of the highest bits of every sample, as a file with fewer bits would |
| `resample` | Hz (or kHz) | half the rate | Converts to another frame rate and back again |
| `cut_start` | s (or ms) | 0.5 | Removes the start |
| `cut_end` | s (or ms) | 0.5 | Removes the end |
| `shift` | ms (or s) | 10 | Puts silence before the sound |
| `low_pass` | Hz (or kHz) | 4,000 | Weakens the frequencies above this one, like an old telephone |
| `high_pass` | Hz (or kHz) | 200 | Weakens the frequencies below this one, like a small speaker |
| `echo` | ms (or s) | 80 | Adds one copy of the sound at 30% of its level, this much later |
| `reverb` | s (or ms) | 0.4 | Adds many random echoes that fade away over this time, like a room |
| `invert` | none | | Turns the sound upside down: every sample `x` becomes `-x`. Ears cannot hear it |
| `dc` | % | 1 | Adds this share of the loudest sample to every sample (1% of 16-bit sound is 328) |
| `mono` | none | | Mixes the channels into one; the copy has one channel |

How they work: every sample becomes a number where 0 is silence, as on the [Algorithms](file_format.md) page. The filters weaken frequencies smoothly (a fourth-order Butterworth curve, applied to the whole sound at once with a Fourier transform, so nothing moves in time). `resample` keeps the frequencies that both rates can hold, rounds the result to whole samples at the new rate, and converts back the same way. `reverb` is a random, fading response that starts with the sound itself. After every attack, the numbers are rounded and clipped to what the samples can store.

**Why a rate change is a round trip.** Every algorithm counts frames: `lsb` uses samples in order, and the others use blocks of 256 or 1,024 frames. A copy at another rate has a different number of frames for the same sound, so every bit is in another place, and nothing would be found. That is not a damaged message but a different file; converting it back is what a reader would have to do, and that is the round trip that `resample` tests. MP3 is not one of the attacks; see [MP3](#mp3).

**Randomness.** `noise` and `reverb` take their random numbers from `--seed` (default 7). The same input, attacks, and seed give the same copy, byte for byte, on one computer. On another computer, or with another version of NumPy, the Fourier transforms may round differently in their last digits, so a sample can come out 1 step different now and then, and a cell of a table near its limit can change. The tables below were measured on macOS with NumPy 2.5.

## Measured: `sample_long`

`audiosteg attack sample_long --table --passphrase_file key.txt`, with the oath. The last two columns are `lsb_keyed` and `spread_spectrum` with the passphrase, which show no bits.

| Attack | `lsb` | `lsb_2` | `lsb_4` | `lsb_matching` | `lsb_parity` | `echo` | `spread_spectrum` | `phase` | `lsb_keyed` -p | `spread_spectrum` -p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `noise:40dB` | -- 42% | -- 48% | -- 48% | -- 42% | -- 48% | ok 1% | ok 0% | ok 1% | -- | ok |
| `noise:20dB` | -- 48% | -- 49% | -- 52% | -- 48% | -- 50% | -- 10% | ok 1% | ok 3% | -- | ok |
| `gain:-6dB` | -- 54% | -- 46% | -- 55% | -- 52% | -- 52% | ok 0% | ok 0% | ok 0% | -- | ok |
| `gain:+6dB` | -- 51% | -- 51% | -- 48% | -- 50% | -- 48% | ok 0% | ok 0% | ok 0% | -- | ok |
| `bits:12` | -- 43% | -- 43% | -- 43% | -- 43% | -- 43% | ok 0% | ok 0% | ok 0% | -- | ok |
| `bits:8` | -- 43% | -- 43% | -- 43% | -- 43% | -- 43% | ok 1% | ok 0% | ok 1% | -- | ok |
| `resample` (22,050 Hz) | -- 48% | -- 51% | -- 51% | -- 49% | -- 51% | -- 41% | ok 2% | ok 0% | -- | ok |
| `resample:48000Hz` | dmg 6% | dmg 5% | dmg 2% | -- 7% | -- 33% | ok 0% | ok 0% | ok 0% | -- | ok |
| `cut_start:0.5s` | -- 50% | -- 49% | -- 49% | -- 50% | -- 50% | -- 51% | -- 49% | -- 48% | -- | -- |
| `cut_end:0.5s` | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | -- | ok |
| `shift:10ms` | -- 43% | -- 43% | -- 43% | -- 43% | -- 43% | -- 9% | -- 49% | -- 52% | -- | -- |
| `low_pass:4000Hz` | -- 50% | -- 50% | -- 47% | -- 52% | -- 53% | ok 1% | -- 11% | dmg 5% | -- | -- |
| `high_pass:200Hz` | -- 49% | -- 46% | -- 54% | -- 50% | -- 44% | ok 1% | ok 1% | ok 1% | -- | ok |
| `echo:80ms` | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | -- 5% | ok 0% | dmg 5% | -- | ok |
| `reverb:0.4s` | -- 51% | -- 51% | -- 52% | -- 49% | -- 50% | ok 2% | ok 1% | ok 2% | -- | ok |
| `invert` | ok 0% | -- 24% | -- 47% | ok 0% | ok 0% | ok 0% | -- 100% | -- 100% | ok | -- |
| `dc:+1%` | ok 0% | ok 0% | -- 25% | ok 0% | ok 0% | ok 0% | ok 1% | ok 0% | ok | ok |
| `flac` (lossless) | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok | ok |
| `aiff` (lossless) | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok | ok |

`sample` has two channels, so its table has a `mono` row: every algorithm of the `lsb` family lost the message (44 to 52% of the bits changed), because the copy has half as many samples and they are mixed.

## Measured: other sounds

The same table on five made-up sounds, each 40 s of 16-bit mono at 44,100 Hz, and `sample_long`: **speech** (bursts with the resonances of a voice, and pauses), **music** (notes with overtones every quarter second, and short drum hits), **tone** (one steady 440 Hz sine), **quiet** (soft pink noise, 2% of full scale), and **white** (white noise). How many of the 17 attacks each algorithm survived exactly, without the lossless rows:

| Sound | `lsb` | `lsb_2` | `lsb_4` | `lsb_matching` | `lsb_parity` | `echo` | `spread_spectrum` | `phase` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `sample_long` | 4 | 3 | 2 | 4 | 4 | 12 | 13 | 12 |
| speech | 4 | 3 | 2 | 4 | 4 | 12 | 13 | 9 |
| music | 4 | 3 | 2 | 4 | 4 | 8 | 13 | 14 |
| tone | 4 | 3 | 2 | 4 | 4 | 5 | 13 | 10 |
| quiet | 4 | 3 | 2 | 4 | 4 | 12 | 11 | 13 |
| white | 4 | 3 | 2 | 4 | 4 | 14 | 13 | 14 |

The `lsb` family gives the same answer for every sound, and those few survivals are not strength (see below). For the three that hide in the sound, each cell says `echo` / `spread_spectrum` / `phase`:

| Attack | `sample_long` | speech | music | tone | quiet | white |
| --- | --- | --- | --- | --- | --- | --- |
| `noise:40dB` | ok / ok / ok | ok / ok / ok | -- / ok / ok | -- / ok / ok | ok / ok / ok | ok / ok / ok |
| `noise:20dB` | -- / ok / ok | -- / ok / -- | -- / ok / ok | -- / ok / -- | ok / ok / ok | ok / ok / ok |
| `gain:-6dB` | ok / ok / ok | ok / ok / ok | ok / ok / ok | -- / ok / ok | ok / ok / ok | ok / ok / ok |
| `gain:+6dB` | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok |
| `bits:12` | ok / ok / ok | ok / ok / ok | ok / ok / ok | -- / ok / ok | ok / ok / ok | ok / ok / ok |
| `bits:8` | ok / ok / ok | -- / ok / -- | -- / ok / ok | -- / ok / ok | -- / -- / -- | ok / ok / ok |
| `resample` | -- / ok / ok | -- / ok / ok | -- / ok / ok | -- / ok / ok | -- / -- / ok | -- / -- / ok |
| `resample:48000Hz` | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok |
| `cut_start:0.5s` | -- / -- / -- | -- / -- / -- | -- / -- / -- | -- / -- / -- | -- / -- / -- | -- / -- / -- |
| `cut_end:0.5s` | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok |
| `shift:10ms` | -- / -- / -- | -- / -- / -- | -- / -- / -- | -- / -- / -- | dmg / -- / -- | dmg / -- / -- |
| `low_pass:4000Hz` | ok / -- / dmg | ok / -- / -- | -- / -- / ok | -- / -- / -- | dmg / -- / ok | ok / ok / ok |
| `high_pass:200Hz` | ok / ok / ok | ok / ok / ok | ok / ok / ok | -- / ok / ok | ok / ok / ok | ok / ok / ok |
| `echo:80ms` | -- / ok / dmg | ok / ok / dmg | -- / ok / ok | -- / ok / -- | ok / ok / ok | ok / ok / ok |
| `reverb:0.4s` | ok / ok / ok | ok / ok / -- | -- / ok / ok | -- / ok / -- | ok / ok / ok | ok / ok / ok |
| `invert` | ok / -- / -- | ok / -- / -- | ok / -- / -- | ok / -- / -- | ok / -- / -- | ok / -- / -- |
| `dc:+1%` | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok |

The whole table for `sample_long` takes a few seconds; with a passphrase longer, because each keyed message needs its key made with scrypt.

## What the numbers say

**The `lsb` family survives almost nothing.** It lives in the lowest bits, and nearly every change to the sound rewrites them: noise, any change of volume, fewer bits, resampling, filters, and reverb all leave about half of the bits wrong, which is the same as random. It survives only:

- `invert`, for `lsb`, `lsb_matching`, and `lsb_parity`: `-x` has the same lowest bit as `x`. Higher bits change, so `lsb_2` and `lsb_4` are lost.
- `dc` with an even offset: adding 328 keeps the lowest bit, but changes a higher one, so `lsb_4` is lost. An odd offset flips the lowest bit of every sample: `dc:0.4%` (131) loses `lsb` with 100% of its bits changed, but `lsb_parity` survives it, because flipping all 8 bits of a group keeps their parity.
- `cut_end` and `echo:80ms`, **by luck, not strength**. A message sits at the start of the file: the oath and its container need 440 samples with `lsb`, 10 ms at 44,100 Hz. A cut at the end, or an echo that starts 80 ms in, never reaches it. `lsb_parity` needs 3,520 samples, just before the echo arrives at sample 3,528. A longer message, a longer cut, or a shorter echo would lose them. `lsb_keyed` scatters its bits over the whole file, so it is lost to both.

`resample:48000Hz` is a near miss: the round trip changes only a few lowest bits (2 to 7% for `lsb`, `lsb_2`, `lsb_4`, and `lsb_matching`), so the start of the message is often still found, but the checksum says it is damaged. This resampler is ideal: it keeps every frequency that both rates can hold. Others filter less sharply and may change more.

**The sound methods survive much more, and differently for each sound.** `echo`, `spread_spectrum`, and `phase` spread each bit over a block of 256 or 1,024 frames and read it back with error correction, so a little noise or rounding averages away. On these sounds they survived 5 to 14 of the 17 attacks exactly:

- Volume (`gain`), `high_pass:200Hz`, `dc`, `bits:12`, and `resample:48000Hz` were survived by all three on almost every sound.
- `spread_spectrum` is the steadiest: 11 to 13 everywhere. It breaks on `low_pass:4000Hz` on 5 of the 6 sounds: its pattern covers every frequency, and reading counts each frequency the same, so when most of them are filtered away, they read as noise. It also failed `bits:8` on the quiet sound, where the rounding is as loud as its pattern, and half the rate on the quiet sound and on white noise.
- `phase` uses only 2,756 to 5,340 Hz at 44,100 Hz, so `low_pass:4000Hz` cuts into its pitches (damaged or lost on 3 of 6 sounds). An added echo or reverb can turn those pitches too.
- `echo` reads echoes, so `echo:80ms` and `reverb` confuse it on some sounds. It also failed half the rate on every sound. On a steady tone it is fragile: noise, a quieter copy, or fewer bits were enough. It is the one that most often survives `low_pass:4000Hz` (3 of 6 sounds): an echo changes every frequency, so the ones below 4,000 Hz still carry it.

**Nothing survives a cut at the start or a shift.** No algorithm searches for where its message starts: they all count from the first frame. Removing 0.5 s, or adding 10 ms of silence, moves every bit, and every message is lost. (`echo` sometimes still finds the start of its message after a shift, but always damaged.) Searching for the start would be a bigger project.

**`invert` is a weakness of `spread_spectrum` and `phase`.** Both read a bit as the sign of a sum: `spread_spectrum` how well a block matches its pattern of +1 and -1, and `phase` which way some pitches are turned. Turning the sound upside down flips that sign in every block, so every bit is read the other way round (100% of the bits changed), including the marker, and nothing is found. Ears cannot hear the difference, and some editors invert a channel by accident. `echo` and the `lsb` family do not care. A reader could try both signs; this one does not.

**A wrong message is never shown.** In every measurement here, a message was read exactly, recognized as damaged, or not found: of the 372 messages that passed the checks, none had different text. The checksum and the error correction catch it, and `attack` never shows the text of a damaged message.

## MP3

There is no MP3 attack: `audiosteg` does not encode MP3 at all. Measuring how messages survive MP3 conversion is [issue #15](https://github.com/sniperline047/Audio-Steganography-CLI/issues/15), open for contributors.

## Output for programs

With `--json`, a copy gives `mode` (`file`), `input`, `output` (absolute), `attacks`, `seed`, `algorithm` (or `null` if no message was found before), `encrypted`, `outcome` (`exact`, `damaged`, `not_found`, `unchecked`, or `null`), and `wrong_bits` (from 0 to 1, or `null`). A table gives `mode` (`table`), `cover`, `message_length`, `seed`, `columns` (a list of `algorithm`, `passphrase`, and `problem`, or `null`), `rows` (a list of `attack`, `problem`, and `results`: one item for each column, `null` or `outcome` and `wrong_bits`), and `left_out` (the lossless rows left out without the `formats` extra). No field ever holds the message.
