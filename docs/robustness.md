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
| found, but damaged, so it is not shown | The start of a message is still there, but its checksum or error correction says that it changed |
| read without an error, but the text is different | The checks passed, yet the text changed. This would be the dangerous case, so it has its own name; no measurement below ever produced it |
| not found | Nothing that looks like a message is left |
| still found, but not checked | The message is encrypted and there is no passphrase, or it could not be read before the attack either |
| unknown: a message of lsb_keyed can only be found with its passphrase | `-a lsb_keyed`, or `-a spread_spectrum` where no message is detected, without a passphrase: only the passphrase could tell whether there is a message at all, so "Message before" says the same |

A damaged or different message is never shown, because it could look right and be wrong.

**Hidden bits changed** compares the bits where the message was hidden, before and after, without correcting any. About 50% is what random bits give: nothing is left. Much more than 50% means the bits were read the other way round. For `spread_spectrum` and `phase`, the bits are counted the way a reader reads them: as the sound is, or upside down if only that way finds the message. It is not shown for `lsb_keyed`, or for `spread_spectrum` with a passphrase, because only the passphrase says where their bits are.

A message of `lsb_keyed`, or of `spread_spectrum` with a passphrase, cannot be detected, so without a passphrase `attack` says that it cannot check one, not that there is none. Add `-p` or `--passphrase_file` to check it; a wrong passphrase is an error, as with `reveal`. The note appears only where it fits: when no algorithm was named with `-a`, nothing was detected, and the sound is long enough for such a message. Without the `crypto` extra, it says how to install it instead. `-a` names the algorithm instead of detecting it.

## The table

`audiosteg attack SOUND --table` hides a message with every algorithm, damages each copy in every way below, reads each copy again, and shows a table: `ok` for read exactly, `dmg` for found but damaged, `WRONG` for read without an error but with other text, and `--` for not found, each with the share of hidden bits that changed. Short "why" lines follow, one for each attack. The copies are made in a temporary folder and removed; nothing is written where you are.

| Option | Meaning |
| --- | --- |
| `-m TEXT`, `--message_file FILE` | The message (default: `I solemnly swear that I am up to no good.`, 41 bytes) |
| `--with ATTACK` | Only these attacks, instead of the usual list |
| `-a ALGORITHM` | Only these algorithms; repeat it |
| `-p`, `--passphrase_file FILE` | Add `lsb_keyed` and `spread_spectrum` with that passphrase. Without one, the table says how to add them. There is no built-in passphrase: a passphrase that everyone knows protects nothing |
| `--seed N` | The seed of `noise`, `reverb`, and the random choices of `lsb_matching` and `lsb_parity` (default: 7) |

`sample` (4.28 s) is too short for `echo`, `spread_spectrum`, and `phase`, which the table says, so use `sample_long`. The oath fits every algorithm on `sample_long`: `echo` and `spread_spectrum` hold 86 bytes there (46 encrypted), and `phase` 396. A message too long for an algorithm leaves its column out, with the reason. An attack that cannot be used on a sound, such as `low_pass:4000Hz` at 8,000 Hz or a cut as long as the sound, leaves its row empty, with the reason. `mono` is left out for a sound with one channel. Two MP3 rows, `mp3:128kbps` and `mp3:64kbps`, and two lossless rows, `flac` and `aiff`, which save each copy as FLAC and AIFF and read it back, need the `formats` extra and are left out without it, with a note that says so.

The guided mode has the same two choices under **Damage a copy: what spells can the map survive?** Its table always uses the oath. To damage a file, it asks for the passphrase of an encrypted message, and, if no message is detected, whether to check one that only a passphrase finds. A damaged copy cannot be saved as MP3 or another lossy format, which is refused with the reason: only `hide` saves MP3 files, after it checks that the message survives. The `mp3` attack is last in its menu, and asks for its value in kbps.

## The attacks

A value without a unit uses the unit in the table. `noise:30` and `noise:30dB` are the same, and `shift:0.5s` is `shift:500ms`. Names and units may be written in capitals, and spaces around the value are allowed. A value must be a plain number (`1e3` is refused), and `bits` a whole one. A problem with the value, such as a cut as long as the sound or a filter above the highest frequency, says to choose another value.

| Attack | Unit | Default | What it does |
| --- | --- | --- | --- |
| `noise` | dB | 30 | Adds random hiss this many dB below the average power of the whole file (from -20 to 120) |
| `gain` | dB | -6 | Makes it louder (+) or quieter (-). Samples that would be too loud stay at the loudest (clipping) |
| `bits` | bits | 8 | Rounds every sample to the nearest value that this many bits can store, as a file with fewer bits would, without dither. Rounding up can clip the loudest peaks |
| `resample` | Hz (or kHz) | half the rate | Converts to another frame rate and back again |
| `cut_start` | s (or ms) | 0.5 | Removes the start |
| `cut_end` | s (or ms) | 0.5 | Removes the end |
| `shift` | ms (or s) | 10 | Puts silence before the sound |
| `low_pass` | Hz (or kHz) | 4,000 | Weakens the frequencies above this one, like an old telephone |
| `high_pass` | Hz (or kHz) | 200 | Weakens the frequencies below this one, like a small speaker |
| `echo` | ms (or s) | 80 | Adds one copy of the sound at 30% of its level, this much later |
| `reverb` | s (or ms) | 0.4 | Adds many random echoes that fade away over this time, like a room |
| `invert` | none | | Turns the sound upside down: every sample `x` becomes `-x`, except the lowest, which has no opposite and becomes the highest. Ears cannot hear it, though `compare` counts every sample as changed, because it compares numbers |
| `dc` | % | 1 | Adds this share of the loudest sample to every sample, rounded: 1 for 8-bit sound, 328 for 16-bit, 83,886 for 24-bit |
| `mono` | none | | Mixes the channels into one; the copy has one channel |
| `mp3` | kbps | 128 | Saves the sound as an MP3 file at this constant bitrate (from 32 to 320) and reads it back as 16-bit samples, as a converter would. Needs the `formats` extra |

How they work: every sample becomes a number where 0 is silence, as on the [Algorithms](file_format.md) page. After every attack, the numbers are rounded and clipped to what the samples can store.

- `noise` measures the signal-to-noise ratio against the average power of the whole file, all channels and quiet parts included. So loud parts get a higher signal-to-noise ratio than the number says, and quiet parts a lower one; silence gets hiss too.
- `bits` keeps fewer bits than the file has: `bits:8` on an 8-bit file would change nothing, so it is refused with that reason.
- `mono` on a sound with one channel changes nothing, and says so. A table with only `--with mono` on such a sound is refused before anything is hidden.
- The filters are what hardware and most editors use: a causal fourth-order Butterworth filter, made from the analog one by the bilinear transform, so the cutoff is exactly where you ask and the power there is half. It is applied through its frequency response, with enough silence added after the sound for its ringing to die out, which gives the same numbers as running it sample by sample. Like any real filter, it delays the sound a little and turns the phase of each frequency by a different amount, most near the cutoff.
- `resample` is a brick-wall resampler: it keeps every frequency below the lower rate's limit exactly and drops the rest, rounds to whole samples at the new rate, and converts back the same way. Up to a second of the sound is mirrored at both ends first, so that its end does not wrap around into its start. Sharp changes ring a little, as with any brick-wall filter. The new rate may be at most 4 times the rate of the sound (176,400 Hz for `sample_long`), which keeps the memory it needs bounded, and the sound's own rate is refused, because it would change nothing.
- `reverb` is a random, fading response that starts with the sound itself.
- `mp3` encodes with LAME inside libsndfile at a constant bitrate (CBR), and decodes with mpg123 from the start. The bitrate must be one that MP3 files can have at the sound's rate: 32 to 320 kbps at 32,000 Hz and above, up to 160 kbps at 16,000 to 24,000 Hz, and up to 64 kbps below that. Other rates, such as 96,000 Hz, and more than 2 channels are refused with the reason. From the lowest bitrate that keeps the gapless tag (56 kbps for mono at 44,100 Hz, 64 for stereo; the table is in [MP3 output](file_format.md#mp3-output)), the decoded sound has the same length and starts at the same frame, so nothing moves. Below it, the encoder cannot write that tag and the sound would come back 1,105 frames late, which loses every message to the shift rather than to MP3; such a bitrate is refused with the lowest one that works. A bitrate that is not a whole number or not an MP3 bitrate at all, such as `mp3:100kbps`, is a usage error.

**Why a rate change is a round trip.** Every algorithm counts frames: `lsb` uses samples in order, and the others use blocks of 256 or 1,024 frames. A copy at another rate has a different number of frames for the same sound, so every bit is in another place, and nothing would be found. That is not a damaged message but a different file; converting it back is what a reader would have to do, and that is the round trip that `resample` tests. `mp3` is a round trip too: it keeps the rate, so it changes only the sound.

**Randomness.** `noise` and `reverb` take their random numbers from `--seed` (default 7), and so do the random choices of `lsb_matching` and `lsb_parity` in the table. The same input, attacks, and seed give the same copy, byte for byte, on one computer, and the same table. The copies with a passphrase differ from run to run, because their salt and nonce are always new, so `lsb_keyed` and `spread_spectrum` with a passphrase are the only cells that could change; in the runs below, they did not. On another computer, or with another version of NumPy, the Fourier transforms may round differently in their last digits, so a sample can come out 1 step different now and then, and a cell of a table near its limit can change. The tables below were measured on macOS with NumPy 2.5, each twice, with the same results.

## Measured: `sample_long`

`audiosteg attack sample_long --table --passphrase_file key.txt`, with the oath. The last two columns are `lsb_keyed` and `spread_spectrum` with the passphrase, which show no bits.

| Attack | `lsb` | `lsb_2` | `lsb_4` | `lsb_matching` | `lsb_parity` | `echo` | `spread_spectrum` | `phase` | `lsb_keyed` -p | `spread_spectrum` -p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `noise:40dB` | -- 42% | -- 48% | -- 48% | -- 42% | -- 48% | ok 1% | ok 0% | ok 1% | -- | ok |
| `noise:20dB` | -- 48% | -- 49% | -- 52% | -- 48% | -- 50% | -- 10% | ok 1% | ok 3% | -- | ok |
| `gain:-6dB` | -- 54% | -- 46% | -- 55% | -- 54% | -- 50% | ok 0% | ok 0% | ok 0% | -- | ok |
| `gain:+6dB` | -- 51% | -- 51% | -- 48% | -- 51% | -- 48% | ok 0% | ok 0% | ok 0% | -- | ok |
| `bits:12` | -- 43% | -- 43% | -- 43% | -- 43% | -- 43% | ok 0% | ok 0% | ok 0% | -- | ok |
| `bits:8` | -- 43% | -- 43% | -- 43% | -- 43% | -- 43% | ok 1% | ok 0% | ok 1% | -- | ok |
| `resample` (22,050 Hz) | -- 52% | -- 48% | -- 50% | -- 47% | -- 48% | -- 41% | ok 2% | ok 0% | -- | ok |
| `resample:48000Hz` | -- 5% | -- 4% | dmg 2% | -- 5% | -- 29% | ok 0% | ok 0% | ok 0% | -- | ok |
| `cut_start:0.5s` | -- 50% | -- 49% | -- 49% | -- 50% | -- 50% | -- 51% | -- 49% | -- 48% | -- | -- |
| `cut_end:0.5s` | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | -- | ok |
| `shift:10ms` | -- 43% | -- 43% | -- 43% | -- 43% | -- 44% | -- 9% | -- 49% | -- 52% | -- | -- |
| `low_pass:4000Hz` | -- 53% | -- 48% | -- 52% | -- 49% | -- 50% | -- 4% | -- 61% | -- 81% | -- | -- |
| `low_pass:8000Hz` | -- 50% | -- 51% | -- 49% | -- 51% | -- 48% | ok 1% | -- 86% | -- 26% | -- | -- |
| `high_pass:200Hz` | -- 50% | -- 51% | -- 51% | -- 50% | -- 50% | ok 1% | ok 1% | dmg 5% | -- | ok |
| `echo:80ms` | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | -- 5% | ok 0% | dmg 5% | -- | ok |
| `reverb:0.4s` | -- 51% | -- 51% | -- 52% | -- 51% | -- 53% | ok 2% | ok 1% | ok 2% | -- | ok |
| `invert` | ok 0% | -- 24% | -- 47% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok | ok |
| `dc:+1%` | ok 0% | ok 0% | -- 25% | ok 0% | ok 0% | ok 0% | ok 1% | ok 0% | ok | ok |
| `mp3:128kbps` | -- 49% | -- 48% | -- 49% | -- 49% | -- 50% | dmg 8% | ok 1% | ok 1% | -- | ok |
| `mp3:64kbps` | -- 50% | -- 45% | -- 47% | -- 50% | -- 52% | -- 10% | ok 1% | ok 2% | -- | ok |
| `flac` (lossless) | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok | ok |
| `aiff` (lossless) | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok 0% | ok | ok |

`sample` has two channels, so its table has a `mono` row: every algorithm of the `lsb` family lost the message (43 to 51% of the bits changed), because the copy has half as many samples and they are mixed.

## Measured: other sounds

The same table on five made-up sounds, each 40 s of 16-bit mono at 44,100 Hz, and `sample_long`: **speech** (bursts with the resonances of a voice, and pauses), **music** (notes with overtones every quarter second, and short drum hits), **tone** (one steady 440 Hz sine), **quiet** (soft pink noise, 2% of full scale), and **white** (white noise). How many of the 18 attacks each algorithm survived exactly, without the MP3 and lossless rows (MP3 has [its own table](#mp3)):

| Sound | `lsb` | `lsb_2` | `lsb_4` | `lsb_matching` | `lsb_parity` | `echo` | `spread_spectrum` | `phase` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `sample_long` | 4 | 3 | 2 | 4 | 4 | 12 | 14 | 12 |
| speech | 4 | 3 | 2 | 4 | 4 | 12 | 14 | 9 |
| music | 4 | 3 | 2 | 4 | 4 | 8 | 14 | 13 |
| tone | 4 | 3 | 2 | 4 | 4 | 5 | 14 | 10 |
| quiet | 4 | 3 | 2 | 4 | 4 | 13 | 12 | 13 |
| white | 4 | 3 | 2 | 4 | 4 | 15 | 13 | 14 |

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
| `low_pass:4000Hz` | -- / -- / -- | dmg / -- / -- | -- / -- / -- | -- / -- / -- | -- / -- / -- | ok / -- / -- |
| `low_pass:8000Hz` | ok / -- / -- | ok / -- / -- | dmg / -- / -- | -- / -- / -- | ok / -- / -- | ok / -- / -- |
| `high_pass:200Hz` | ok / ok / dmg | ok / ok / -- | ok / ok / dmg | dmg / ok / -- | ok / ok / ok | ok / ok / ok |
| `echo:80ms` | -- / ok / dmg | ok / ok / dmg | -- / ok / ok | -- / ok / -- | ok / ok / ok | ok / ok / ok |
| `reverb:0.4s` | ok / ok / ok | ok / ok / -- | -- / ok / ok | -- / ok / -- | ok / ok / ok | ok / ok / ok |
| `invert` | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok |
| `dc:+1%` | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok | ok / ok / ok |

The whole table for `sample_long` takes a few seconds; with a passphrase longer, because each keyed message needs its key made with scrypt.

## What the numbers say

**The `lsb` family survives almost nothing.** It lives in the lowest bits, and nearly every change to the sound rewrites them: noise, any change of volume, fewer bits, resampling, filters, and reverb all leave about half of the bits wrong, which is the same as random. It survives only:

- `invert`, for `lsb`, `lsb_matching`, and `lsb_parity`: `-x` has the same lowest bit as `x`. Higher bits change, so `lsb_2` and `lsb_4` are lost. One sample is the exception: the lowest, -32,768 in 16-bit sound, has no opposite, so it becomes 32,767 and its lowest bit flips. A message lost only to that would need such a sample in its first few hundred.
- `dc`, as far as the offset allows: adding a number keeps every bit below its lowest 1 bit. 328 (1% at 16 bits) keeps the lowest 3 bits, so `lsb` and `lsb_2` survive and `lsb_4` is lost; 83,886 (1% at 24 bits) keeps only the lowest bit, so `lsb_2` is lost too. An odd offset flips the lowest bit of every sample: `dc:0.4%` (131) loses `lsb` with 100% of its bits changed, but `lsb_parity` survives it, because flipping all 8 bits of a group keeps their parity. On 8-bit sound, even `dc:1%` is odd.
- `cut_end` and `echo:80ms`, **by luck, not strength**. A message sits at the start of the file: the oath and its container need 440 samples with `lsb`, 10 ms at 44,100 Hz. A cut at the end, or an echo that starts 80 ms in, never reaches it. `lsb_parity` needs 3,520 samples, just before the echo arrives at sample 3,528. A longer message, a longer cut, or a shorter echo would lose them. `lsb_keyed` scatters its bits over the whole file, so it is lost to both.

`resample:48000Hz` is a near miss: the round trip changes only a few lowest bits (2 to 5% for `lsb`, `lsb_2`, `lsb_4`, and `lsb_matching`). That is enough: a changed bit in the marker hides the message, and one anywhere else fails the checksum, so on `sample_long` only `lsb_4` is still found, damaged. This brick-wall resampler keeps every frequency that both rates can hold; others filter less sharply and may change more.

**The sound methods survive much more, and differently for each sound.** `echo` and `spread_spectrum` spread each bit over a block of 1,024 frames, and `phase` over 256, and all three read it back with error correction, so a little noise or rounding averages away. On these sounds they survived 5 to 15 of the 18 attacks exactly:

- Volume (`gain`), `dc`, `bits:12`, and `resample:48000Hz` were survived by all three on almost every sound.
- `spread_spectrum` varies least from sound to sound (12 to 14), but it is lost to every low-pass filter here, even at 8 kHz. It also failed `bits:8` on the quiet sound, where the rounding is as loud as its pattern. At half the rate, it loses the top half of its pattern but usually reads the bottom half; on the quiet sound and on white noise, that was not enough.
- `phase` uses only 2,756 to 5,340 Hz at 44,100 Hz. Half the rate keeps that band, so it survived on every sound. Every low-pass filter here broke it, and `high_pass:200Hz` damaged or lost it on 4 of the 6 sounds. An added echo or reverb can turn its pitches too.
- `echo` varies most: 5 of 18 on the steady tone, 15 on white noise. It reads echoes, so `echo:80ms` and `reverb` confuse it on some sounds, and it failed half the rate on every sound. On the tone, noise, a quieter copy, or fewer bits were enough. It is the one that most often survives a low-pass filter (5 of 12 here, and damaged in 2 more): an echo changes every frequency, so the ones below the cutoff still carry it, and echo hiding reads the delay, not the phase of each pitch.

**Why a filter breaks `spread_spectrum` and `phase`.** A real filter is not just a volume knob for some frequencies. It also delays the sound, and turns the phase of each frequency by a different amount, most near the cutoff. To `spread_spectrum` and `phase`, that works like a tiny shift that is different for each pitch: `spread_spectrum` compares each block with its pattern of +1 and -1, frequency by frequency, and `phase` reads which way some pitches are turned. With the turns, many of those comparisons point the wrong way, which is why more than half of the bits can come out wrong (on `sample_long`, 61% and 86% for `spread_spectrum`, and 81% for `phase` at 4 kHz). `phase` has a second problem at 4 kHz: its band, 2.8 to 5.3 kHz, straddles the cutoff. A filter that only weakened frequencies, without turning them (a "linear-phase" filter whose delay is taken back out), would look much kinder to both. Real equipment, a telephone line or a small speaker, does turn them.

**A cut at the start or a shift almost always loses the message.** No algorithm searches for where its message starts: they all count from the first frame. Removing 0.5 s, or adding 10 ms of silence, moves every bit, and in the tables every message is lost, except that `echo` still finds the start of its message, damaged, on two sounds. `echo` is the exception that can survive: its blocks are 1,024 frames wide, and reading an echo needs only most of each block, so a cut or a shift much shorter than a block can leave it readable. In a separate check, `echo` read the oath exactly after a cut of 1 or 5 ms and a shift of 1 ms on the quiet, white, and music sounds, while `spread_spectrum` and `phase` lost it every time. Searching for the start would be a bigger project.

**`invert` is read both ways by `spread_spectrum` and `phase`.** Both read a bit as the sign of a sum: `spread_spectrum` how well a block matches its pattern of +1 and -1, and `phase` which way some pitches are turned. Turning the sound upside down flips that sign in every block, so every bit is read the other way round, including the marker. Ears cannot hear the difference, and some editors invert a channel by accident. So when the header cannot be found as the sound is, a reader reads the same blocks the other way round, without measuring them again, and keeps that way for the whole message if it gives a header; with a passphrase, the salt decides the way. The marker, the error correction, and the checksum or the encryption check it as before, so a file without a message is still a file without one. `reveal` says when it read the sound upside down. On every sound here, the message came back exactly, with 0% of the bits changed. `echo` and the `lsb` family do not care which way up the sound is.

**A wrong message is never shown, and none was ever read.** No cell in any table here is `WRONG`: every message was read exactly, recognized as damaged, or not found. The checksum and the error correction catch the changes, and `attack` never shows the text of a damaged message.

## MP3

`--with mp3:64kbps`, `96kbps`, `128kbps`, `160kbps`, `192kbps`, and `320kbps` on the same six sounds, with the oath, hidden as `hide` hides it in a WAV file (`echo` from its weakest level, 20%). The table is measured twice on `sample_long` with the same results. Each cell says `echo` / `spread_spectrum` / `phase`, and the share of hidden bits that changed is in brackets for `echo`:

| Bitrate | `sample_long` | speech | music | tone | quiet | white |
| --- | --- | --- | --- | --- | --- | --- |
| 64 kbps | -- (10%) / ok / ok | dmg (4%) / ok / ok | -- (11%) / ok / ok | -- (17%) / ok / ok | -- (7%) / -- / ok | ok (2%) / ok / ok |
| 96 kbps | -- (7%) / ok / ok | dmg (5%) / ok / ok | dmg (5%) / ok / ok | -- (15%) / ok / ok | -- (12%) / ok / ok | ok (2%) / ok / ok |
| 128 kbps | dmg (8%) / ok / ok | dmg (5%) / ok / ok | dmg (8%) / ok / ok | -- (15%) / ok / ok | -- (8%) / ok / ok | ok (2%) / ok / ok |
| 160 kbps | -- (6%) / ok / ok | dmg (5%) / ok / ok | -- (7%) / ok / ok | -- (12%) / ok / ok | dmg (6%) / ok / ok | ok (1%) / ok / ok |
| 192 kbps | dmg (7%) / ok / ok | dmg (5%) / ok / ok | dmg (6%) / ok / ok | -- (14%) / ok / ok | dmg (7%) / ok / ok | ok (1%) / ok / ok |
| 320 kbps | dmg (5%) / ok / ok | dmg (5%) / ok / ok | -- (6%) / ok / ok | -- (12%) / ok / ok | dmg (6%) / ok / ok | ok (2%) / ok / ok |

`spread_spectrum` with a passphrase gave the same answers as without one. Every `lsb` message was lost at every bitrate on every sound, with 42 to 58% of its bits changed: as good as random. So was every `lsb_keyed` message. These sounds have 16 bits. In 8-bit sound, one step is 256 times larger than MP3's rounding, so only a few hidden bits may change (2% in a check), and the message is found damaged; it is still never read.

**What the numbers say.** MP3 rebuilds every sample from rounded frequency bands: on `sample_long` at 128 kbps the samples come back a median of 84 steps off, so the lowest bit is right only half the time, which is chance, and every `lsb` message is lost. `phase` survived every sound at every bitrate, with at most 2% of its bits changed. `spread_spectrum` survived every sound from 96 kbps; at 64 kbps it lost the quiet sound, whose faint pattern sinks under what the encoder discards. `spread_spectrum` survives because each bit is a vote of 1,024 samples, and the rounding of so many samples averages out. `phase` survives best because its strong pitches between 2.8 and 5.3 kHz are kept precisely, phase included. `echo` at its weakest level survived only white noise. Its echo is quiet enough that the encoder smooths most of it away, and 5 to 17% of its bits change, which is more than its error correction can repair. A stronger echo survives more often, which is why `hide` starts `echo` at 30% for MP3 output; see [MP3 output](file_format.md#mp3-output).

A different encoder, or a different bitrate mode such as VBR, can give different answers. These are LAME's, at a constant bitrate.

## Output for programs

With `--json`, a copy gives `mode` (`file`), `input` and `output` (both absolute), `attacks`, `seed`, `algorithm` (or `null` if no message was found before), `encrypted` (`null` if only the passphrase could tell), `only_with_passphrase` (with `unknown`, the algorithm that cannot look without its passphrase, else `null`), `outcome` (`exact`, `damaged`, `wrong`, `not_found`, `unchecked`, `unknown`, or `null`), `wrong_bits` (from 0 to 1, or `null`), and `upside_down` (`true` if the copy was read upside down). A table gives `mode` (`table`), `cover`, `message_length`, `seed`, `columns` (a list of `algorithm`, `passphrase`, and `problem`, or `null`), `rows` (a list of `attack`, `problem`, and `results`: one item for each column, `null` or `outcome` and `wrong_bits`), and `left_out` (the rows left out without the `formats` extra: `flac`, `aiff`, and `mp3`). No field ever holds the message.
