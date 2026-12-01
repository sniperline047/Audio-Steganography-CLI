# Algorithms and file format

[Back to the README](../README.md)

| Name | Algorithm | Bits per sample | Largest change to a sample |
| --- | --- | --- | --- |
| `lsb` | `LSB` | 1 (lowest bit) | 1 |
| `lsb_2` | `LSB_2` | 2 (two lowest bits) | 3 |
| `lsb_4` | `LSB_4` | 4 (four lowest bits) | 15 |
| `lsb_matching` | `LSB_MATCHING` | 1 (lowest bit) | 1 |
| `lsb_parity` | `LSB_PARITY` | 1 in each group of 8 samples | 1 |
| `lsb_keyed` | `LSB_KEYED` | 1 (lowest bit) | 1 |
| `echo` | `ECHO` | 1 in each block of 1,024 frames | up to the loudness of the sound |
| `spread_spectrum` | `SPREAD_SPECTRUM` | 1 in each block of 1,024 frames | a fraction of the loudness of its block, at least 1 |
| `phase` | `PHASE` | 1 in each block of 256 frames | up to the loudness of some pitches |

`LSB` and `LSB_2` are in `algorithms/lsb.py`, `LSB_4` in `algorithms/lsb_four.py`, and each other one in a file with its name. The samples of all channels are used in the order in which they are stored, except by `LSB_KEYED`. All of them change only the lowest byte of a sample, except `LSB_MATCHING`.

`LSB_MATCHING` adds or subtracts 1 at random if the lowest bit of a sample is wrong. It counts the whole sample as one number (unsigned for 8 bits, signed and little-endian for more), so higher bytes can change too. The smallest number only moves up, and the largest only down. The lowest bits are the same as with `LSB`, so **a reader cannot tell them apart**: `inspect` and `reveal` call such a message `lsb`.

`LSB_PARITY` takes 8 samples in a row for each bit. The bit is 1 if an odd number of their lowest bits is 1, and 0 if not. If it is wrong, the lowest bit of one randomly chosen sample of the group is flipped. Samples left over at the end are not used.

`LSB_KEYED`, `ECHO`, `SPREAD_SPECTRUM`, and `PHASE` are described [below](#lsb_keyed). Everything on this page about samples and their lowest bytes is about the others; `ECHO`, `SPREAD_SPECTRUM`, and `PHASE` change whole blocks of sound.

## Other audio formats

Every algorithm works on samples as a PCM WAV file stores them: 8-bit samples unsigned, wider samples signed with the lowest byte first. A FLAC, AIFF, or MP3 file is decoded into exactly that form in memory first, so the algorithms and the container never see a difference. "The lowest byte" on this page always means the lowest byte in that form.

Writing goes the other way. A FLAC file stores the same numbers losslessly, and an AIFF file stores them signed with the highest byte first (an 8-bit sample `s` of a WAV file becomes `s - 128`). Both conversions are exact, so reading the file again gives the same bytes and the same message. MP3 keeps only an approximation of the numbers. That wipes out the lowest bits, and so every message of the `lsb` family, which is never saved as MP3. `ECHO`, `SPREAD_SPECTRUM`, and `PHASE` change the sound itself, and `hide` saves them as MP3 only after it reads the message back from the MP3 bytes: see [MP3 output](#mp3-output). See [Audio files](commands.md#audio-files) for what each format supports.

## Capacity

For an audio file with `n` samples (counting every channel), the largest message is:

| Algorithm | Plain | Encrypted |
| --- | --- | --- |
| `LSB` | `n / 8 - 14` bytes | `n / 8 - 54` bytes |
| `LSB_2` | `2n / 8 - 14` bytes | `2n / 8 - 54` bytes |
| `LSB_4` | `4n / 8 - 14` bytes | `4n / 8 - 54` bytes |
| `LSB_MATCHING` | `n / 8 - 14` bytes | `n / 8 - 54` bytes |
| `LSB_PARITY` | `n / 64 - 14` bytes | `n / 64 - 54` bytes |
| `LSB_KEYED` | none | `n / 8 - 54` bytes |
| `ECHO` | see [below](#echo) | see [below](#echo) |
| `SPREAD_SPECTRUM` | see [below](#spread_spectrum) | see [below](#spread_spectrum) |
| `PHASE` | see [below](#phase) | see [below](#phase) |

The division is rounded down. One character can take up to four UTF-8 bytes.

## Audio quality

These are signal-to-noise ratios for the included `sample` (higher is better). The plain rows hide the 43 characters `Hello Peter. I have been waiting for you...`, repeated without a space and cut to 43, 1,024, or 10,240 bytes. The numbers are rounded down. Encrypted messages are random, so their rows are averages of five runs and change a little every time, and so does `LSB_PARITY`.

| Algorithm | 43 B | 1 KB | 10 KB |
| --- | --- | --- | --- |
| `LSB`, plain | 101.4 dB | 88.9 dB | 79.0 dB |
| `LSB`, encrypted | 99.1 dB | 88.8 dB | 79.0 dB |
| `LSB_2`, plain | 97.9 dB | 85.5 dB | 75.5 dB |
| `LSB_2`, encrypted | 95.4 dB | 85.0 dB | 75.0 dB |
| `LSB_4`, plain | 88.2 dB | 75.9 dB | 66.0 dB |
| `LSB_4`, encrypted | 85.5 dB | 75.5 dB | 65.7 dB |
| `LSB_MATCHING`, plain | 101.4 dB | 88.9 dB | 79.0 dB |
| `LSB_MATCHING`, encrypted | 99.2 dB | 88.8 dB | 79.0 dB |
| `LSB_PARITY`, plain | 101.5 dB | 88.9 dB | does not fit |
| `LSB_PARITY`, encrypted | 99.2 dB | 88.8 dB | does not fit |
| `LSB_KEYED`, encrypted | 99.3 dB | 88.8 dB | 79.0 dB |

`LSB_PARITY` changes as many samples as `LSB` for the same message, but spreads them over 8 times as many. No algorithm is proven to resist detection by statistics.

## Container layout

The hidden bytes are written from the first sample on, except by `LSB_KEYED`, `ECHO`, `SPREAD_SPECTRUM`, and `PHASE`. Each byte starts with its most significant bit. `LSB_2` puts two bits into each sample: the first in the second lowest bit, the second in the lowest bit. `LSB_4` puts four bits into each sample, the first in the fourth lowest bit and the last in the lowest bit.

Every container starts with a 10-byte header:

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 4 | Marker: `ASTG` (`41 53 54 47`) |
| 4 | 1 | Version: 1 |
| 5 | 1 | Flags: bit 0 (value 1) means encrypted; all other bits are 0 |
| 6 | 4 | Message length `m` in bytes, before encryption, big-endian |

A plain container continues with:

| Offset | Size | Content |
| --- | --- | --- |
| 10 | `m` | Message as UTF-8 |
| 10 + `m` | 4 | CRC-32 (as in zlib) of the header and the message, big-endian |

An encrypted container continues with:

| Offset | Size | Content |
| --- | --- | --- |
| 10 | 16 | Salt |
| 26 | 12 | Nonce |
| 38 | `m` | Message as UTF-8, encrypted with AES-256-GCM |
| 38 + `m` | 16 | AES-GCM tag, which also covers the header (as associated data) |

The key is 32 bytes from scrypt with `n` = 131072, `r` = 8, and `p` = 1. Its input is the salt and the passphrase, normalized to Unicode NFC and stored as UTF-8. These values belong to version 1 and are never read from a file. The salt and nonce are random for every message. Making the key needs about 128 MiB of memory.

## lsb_keyed

A message of `LSB_KEYED` uses the encrypted container above, with two keys from the passphrase and another order of the samples. Everything that is needed to read it:

1. Let `n` be the number of samples, counting every channel. With `n` below 432, there is no message.
2. The lowest bits of samples 0 to 127 are the 16 bytes of the salt, most significant bit first.
3. The master key is 32 bytes from scrypt, with the same numbers and passphrase as above.
4. Two keys of 32 bytes come from the master key with HKDF-Expand (RFC 5869, SHA-256). The `info` of the **order key** is the ASCII text `audiosteg keyed 1: order`. That of the **encryption key** is `audiosteg keyed 1: encryption`. For 32 bytes, this is HMAC-SHA256 with the master key of the `info` followed by the byte 1.
5. The order key decides a permutation `P` of the numbers from 0 to `N - 1`, with `N = n - 128`, which is at most `2^32`, as described below.
6. The container without its salt (header, nonce, encrypted message, tag) is a row of bits, most significant bit of each byte first. Bit `i` is the lowest bit of sample `128 + P(i)`.
7. The header is the first 80 bits. If it does not start with the marker, the passphrase is wrong or there is no message. The version must be 1 and the flags must be 1 (encrypted, all other bits 0), and `m + 54` must be at most `n / 8`, rounded down.
8. The nonce (12 bytes), the encrypted message (`m` bytes), and the tag (16 bytes) follow. The encryption is AES-256-GCM with the encryption key and the header as associated data.

The permutation is a Feistel network with 10 rounds that walks in cycles:

- `w` is the smallest whole number, at least 1, with `4^w >= N`.
- Round `r` (from 0 to 9) has a table of `2^w` entries. It is made from the first `2 * 2^w` bytes of SHAKE-256 of the order key (32 bytes), `N` (8 bytes, big-endian), and `r` (1 byte). Each 2 bytes are one big-endian number, and its `w` lowest bits are the entry.
- To find `P(i)`, start with `x = i`. Split `x` into `left` (its upper `w` bits) and `right` (its lower `w` bits). In each round, the new `left` is the old `right`, and the new `right` is the old `left` XOR entry number `right` (the old one) of the table. After the last round, `x = left * 2^w + right`.
- If `x` is `N` or more, do all rounds again with this `x`. Otherwise it is `P(i)`.

The salt and the nonce are random for every message, so the places differ every time. The tables need at most 1.3 MB, however large the file is.

Without the passphrase, the salt looks like any other random bits and nothing else has a known place. **This only means that no marker, length, or text can be read.** Comparing with the original shows every change. Statistics can show that lowest bits were replaced, most of all in silence, in very clean audio, or with a long message, and the first 128 lowest bits are always random. Compared with the original, the number of changed samples shows roughly how long the message is: about half of its container bits change a sample. Adding or removing samples, even at the end, makes the message unreadable.

**Use a cover that never held a message.** `LSB_KEYED` changes only lowest bits. An old `LSB_4` message leaves its three upper bits of each sample behind, and about 1 time in 256 its marker too. Such a file would seem to hold an `LSB_4` message, so `LSB_KEYED` would not be tried. **`hide` therefore refuses any message that only a passphrase finds (`LSB_KEYED`, or `SPREAD_SPECTRUM` with a passphrase) if any algorithm still detects an older message in the result.** A file made before this check, or by other means, needs `-a lsb_keyed`.

## echo

`ECHO` adds an echo to each block of sound. The delay of the echo is the bit, so the message is in the sound itself and not in the lowest bits. It needs NumPy (the `signal` extra). **The echo can be heard**, like a small room or a slightly metallic sound, most of all in speech and clear tones.

### Blocks and bits

A frame is one sample of every channel. Block `k` is the frames from `1024 k` to `1024 k + 1023`, counted from 0. Blocks that are not complete carry nothing, and the sample rate does not matter. Block `k` carries bit `k` of the bytes below, most significant bit of each byte first.

| Bytes | Content |
| --- | --- |
| 10 | The header of the container above |
| 16 | Parity bytes of the header |
| `L` | The rest of the container: `L = m + 4`, or `m + 44` if it is encrypted |
| `C * P` | Parity bytes of the rest |

With `C = ceil(L / 120)` and `P = max(16, ceil(L / C))`, byte `i` of the rest (from 0) belongs to codeword `i mod C`. The parity bytes are stored in turns: the first one of every codeword, then the second one of every codeword, and so on. So neighbouring bytes belong to different codewords, and a lost part of the sound is spread over all of them.

### Error correction

A codeword is some data bytes followed by its parity bytes, at most 255 together. The code is a Reed-Solomon code over GF(256):

- Numbers are bytes. Adding is XOR. Multiplying is multiplying polynomials over GF(2), modulo `x^8 + x^4 + x^3 + x^2 + 1` (`0x11D`).
- The generator polynomial with `P` parity bytes is the product of `(x - 2^j)` for `j` from 0 to `P - 1`.
- The codeword is a polynomial, its first byte at the highest power. The parity bytes are the remainder after dividing the data, multiplied by `x^P`, by the generator.

`P` parity bytes correct up to `P / 2` wrong bytes, rounded down, wherever they are: 8 of the 26 bytes of the header, and about a quarter of every codeword of a long message. With more wrong bytes, correcting mostly fails. If it does not, the marker, and the CRC or the AES-GCM tag of the container, decide whether the message is accepted, so a wrong text is not shown as right.

A reader corrects the header first. If that fails, or the marker is wrong, there is no message. Random bytes pass the correction and the marker with a chance of about 1 in 5 * 10^22. The same rules as above apply to the version and the flags. The rest must fit in the complete blocks of the file.

### Hiding

Samples are numbers `x` where 0 is silence (128 is subtracted from 8-bit samples). With the bits `b`, each channel becomes

`y[n] = x[n] + a * (z[n] * x[n - 25] + o[n] * x[n - 50])`

where samples before the first one are 0. `o` is how much the echo for 1 is wanted, and `z` the same for 0:

- `w[0] = 0`, `w[k + 1] = b[k]` for `o` (`1 - b[k]` for `z`), and one 0 after the last bit.
- `k` and `t` are the quotient and the remainder of `(n + 128) / 1024`.
- `f = 0.5 - 0.5 cos(pi * min(t, 256) / 256)`, and the result is `w[k] * (1 - f) + w[k + 1] * f`.

So the echo changes smoothly within 256 frames around each edge of a block, and ends 128 frames after the last block. Everything else stays as it is, with two exceptions, the next one and old markers (below): if a result is too large for a sample, every sample of the file is multiplied by the same number below 1, and `hide` says so. Results are rounded to the nearest whole number.

The strength `a` is the first of 0.2, 0.3, 0.4, and 0.5 with which `hide` can read the message back from its own result with at most half of the wrong bytes that every codeword can correct. If there is none, 0.5 is used if the message can be read back at all. Otherwise the file is refused and nothing is saved. A reader does not need to know `a`.

If the result would still show the marker of an older `LSB`, `LSB_2`, `LSB_4`, or `LSB_PARITY` message (the first samples can be silent), the lowest bit of the first sample is flipped (or that of another of the first 8 samples, or of two of them, if that would show another such marker), so that the old message is not found first.

### Reading

The channels are added together. Each block is multiplied by the window `0.5 - 0.5 cos(2 pi i / 1024)` for `i` from 0 to 1023. With its discrete Fourier transform `X`, the cepstrum is the inverse transform of `ln(|X|^2 + 1)`. The bit is 1 if the cepstrum at 50 is larger than at 25, and 0 if not. Channels that cancel each other when added cannot be read and are refused when hiding.

### Capacity and quality

With `B` complete blocks, the largest message is the largest `m` with `8 * (26 + L + C * P) <= B`. This is what may fit; the sound decides whether it does.

| Sound | Plain | Encrypted |
| --- | --- | --- |
| `sample` (4.28 s at 22,050 Hz) | too short | too short |
| `sample_long` (38.4 s at 44,100 Hz) | 86 bytes | 46 bytes |
| The shortest for an empty message at 44,100 Hz | 8.5 s | 21.2 s |
| 1 minute at 44,100 Hz | 144 bytes | 104 bytes |
| 4 minutes at 44,100 Hz | 626 bytes | 586 bytes |

`sample` holds 92 blocks, and the smallest plain message needs 368. No choice of blocks and delays makes it useful: with blocks of 512 frames, which would give 184 bits, 3 to 20% of its bits were read wrong with the loud echo of 0.5, depending on the delays, because it is made of pure tones. `sample_long` holds 1,653 blocks. It is made of plucked strings and soft brushes, which have few steady tones, and is as long as it is so that 41 bytes fit also with encryption, which needs 1,568 blocks (36.4 s).

These numbers were measured with artificial sounds made by a program: 10 of each (1 tone, 1 silence), each just long enough for a plain message of 20 bytes, which differs in each. "Wrong bits" is the share of wrong bits before error correction, for the strengths 0.2, 0.3, 0.4, and 0.5. "Hidden" counts the files that were accepted.

| Sound | Format | Wrong bits (%) | Hidden | Strengths used |
| --- | --- | --- | --- | --- |
| White noise | 16-bit, 44,100 Hz | 0.3 / 0.0 / 0.0 / 0.0 | 10 of 10 | 0.2 |
| Pink noise | 16-bit, 44,100 Hz | 0.3 / 0.0 / 0.0 / 0.0 | 10 of 10 | 0.2 |
| Like speech | 16-bit, 44,100 Hz | 3.2 / 0.2 / 0.0 / 0.0 | 10 of 10 | 0.2 to 0.3 |
| Like speech | 16-bit, 8,000 Hz | 2.0 / 1.2 / 0.8 / 0.5 | 10 of 10 | 0.2 to 0.5 |
| Like speech | 8-bit, 44,100 Hz | 17.6 / 10.2 / 8.3 / 7.3 | 7 of 10 | 0.5 |
| Like music | 16-bit, 44,100 Hz | 2.1 / 0.6 / 0.3 / 0.2 | 10 of 10 | 0.2 to 0.3 |
| Like music | 24-bit, 48,000 Hz | 2.3 / 0.4 / 0.1 / 0.1 | 10 of 10 | 0.2 to 0.3 |
| Like music | 16-bit, 22,050 Hz | 7.2 / 2.2 / 0.5 / 0.1 | 10 of 10 | 0.3 to 0.4 |
| Like music | 16-bit, 8,000 Hz | 11.3 / 5.5 / 2.7 / 1.4 | 10 of 10 | 0.4 to 0.5 |
| Like music | 8-bit, 44,100 Hz | 4.7 / 1.0 / 0.2 / 0.2 | 10 of 10 | 0.3 to 0.4 |
| A steady chord | 16-bit, 44,100 Hz | 39.8 / 25.3 / 9.7 / 7.6 | 0 of 10 | none |
| A pure tone | 16-bit, 22,050 Hz | 49.2 / 49.2 / 48.8 / 49.2 | 0 of 1 | none |
| Silence | any | about 50 | 0 of 1 | none |
| `sample_long`, 5 random patterns of bits | 16-bit, 44,100 Hz | 0.8 / 0.0 / 0.0 / 0.0 | 41 bytes, plain and encrypted: 6 of 6 | 0.2 |
| `sample`, 5 times in a row | 16-bit, 22,050 Hz | 24.6 / 18.7 / 10.7 / 5.7 | 5 bytes: 1 of 1 | 0.5 |

Real recordings were not measured. The blocks, delays, and strengths were chosen by such measurements: blocks of 256 frames read music and the sample much worse; 2,048 frames are a little better and hold half as much. Delays of 25 and 50 frames were the best or close to it for speech and music at every rate. Strengths below 0.2 were not tried.

| Strength | SNR where the echo is |
| --- | --- |
| 0.2 | 14.1 dB |
| 0.3 | 10.6 dB |
| 0.4 | 8.1 dB |
| 0.5 | 6.2 dB |

The SNR was nearly the same for every sound, also for `sample` with random bits in its 92 blocks. So `compare` calls every such file Poor. SNR counts an echo as noise, although it follows the sound, so this is stricter than the ear, but the echo is far from hidden.

**Survival of editing and MP3 is measured, not promised:** see [What can the map survive?](robustness.md) and [MP3 output](#mp3-output). Anyone who looks for echoes can find and read a message that is not encrypted.

Hiding a short message in a file of 1 GiB needs about 2 GiB of memory, and filling such a file with a message about 3.3 GiB. Reading needs little memory, whatever the size of the file. Only the first 208 blocks are read to detect a message.

## spread_spectrum

`SPREAD_SPECTRUM` adds a very faint pattern of +1 and -1 to each block of sound, the pattern as it is for 1 and upside down for 0. This is direct-sequence spread spectrum: one bit is spread over 1,024 frames. It needs NumPy (the `signal` extra). Measured as noise, the change is 14 to 34 dB below the sound, depending on the strength. **Nobody has listened to it**, so it is not called inaudible: it is a soft hiss, which may be heard most of all in quiet parts and in 8-bit files.

### Blocks and bits

The blocks are those of [echo](#echo): block `k` is the frames from `1024 k` to `1024 k + 1023`, and incomplete blocks carry nothing. Without a passphrase, block `k` carries bit `k` of the same bytes, with the same error correction: the header, its 16 parity bytes, the rest of the container, and the parity bytes of the rest.

The **chips** of block `k` are 1,024 numbers `c[0]` to `c[1023]`: the first 128 bytes of SHAKE-256 of a seed followed by `k` as 4 bytes (big-endian), each byte most significant bit first, with bit 0 as +1 and bit 1 as -1. Without a passphrase the seed is the 18 ASCII bytes `audiosteg spread 1`, so anyone can make the patterns.

### Hiding

Samples are numbers `x` where 0 is silence (128 is subtracted from 8-bit samples). For each channel and each block `k` with bit `b`, `L` is the RMS of the block in that channel (the square root of the mean of `x^2` over its 1,024 frames), and

`y[1024 k + i] = x[1024 k + i] + max(a * L, 1) * c[i]` if `b` is 1, and `- max(a * L, 1) * c[i]` if `b` is 0.

So the pattern follows the loudness of each block, and is never smaller than 1 step of a sample: silence carries it too. Frames after the last block do not change. Results are rounded to the nearest whole number, and a file that would be too loud is made quieter as with `ECHO`.

The strength `a` is the first of 0.02, 0.05, 0.1, and 0.2 that `hide` can read back from its own result, with the rules of `ECHO`. If there is none, 0.2 is used if the message can be read back at all, and otherwise nothing is saved. Older markers of `LSB`, `LSB_2`, `LSB_4`, and `LSB_PARITY` are hidden as with `ECHO`. **If the result still holds a message that `ECHO` finds**, which would be found first, the file is refused: start from a file that never held a message.

### Reading

The channels are added together. For each block, `X` is the discrete Fourier transform of its 1,024 sums (`X[0]` to `X[512]`) and `C` that of its chips. The block matches its pattern by

`s = sum of Re(X[j] * conj(C[j])) / |X[j]|` over every `j` with `|X[j]| > 0`,

and the bit is 1 if `s > 0`, and 0 if not. Dividing by `|X[j]|` makes the spectrum flat, so that loud low notes count no more than the faint pattern. Measured with the strength 0.02 on the sounds below, reading without it gave 18 to 28% wrong bits, with a filter that subtracts the frame before 2 to 13%, and with the flat spectrum 1 to 3%.

**Upside down.** Turning the sound upside down (every sample `x` becomes `-x`) turns every `s` into `-s`, so every bit is read the other way round. If the header cannot be corrected or has no marker, a reader reads the same blocks again with the bit 1 if `s < 0`, and 0 if not, and uses that way for the whole message if it gives a header. Everything else is checked as before. With a passphrase, the salt decides the way instead: the way that gives a salt that can be corrected and is not all zeros is used for the header and the rest.

### With a passphrase

The pattern itself then comes from the passphrase, so the tool cannot find the message without it. Everything that is needed to read it:

1. With `B` complete blocks, a message needs `8 * (32 + 26 + L + C * P) <= B`, with `L = m + 28` and `C` and `P` as for `ECHO`. Otherwise there is no message.
2. Blocks 0 to 255 carry 32 bytes with the public patterns: the 16 bytes of the salt and its 16 Reed-Solomon parity bytes, the same code as for a header. They are read as the sound is, then upside down (see Reading). If they cannot be corrected, or are all zeros, which is what silence gives, there is no message.
3. The master key comes from scrypt with the salt, as above. Two keys of 32 bytes come from it with HKDF-Expand (RFC 5869, SHA-256), with the `info` `audiosteg spread 1: pattern` for the **pattern key** and `audiosteg spread 1: encryption` for the **encryption key**.
4. From block 256 on, the seed of the chips is the pattern key, and `k` is still counted from the first block of the file.
5. These blocks carry the header, its 16 parity bytes, the nonce, the encrypted message, and the tag (`L` bytes), and the parity bytes of these `L` bytes, as for `ECHO`. If the header cannot be corrected or has no marker, the passphrase is wrong or there is no message. The flags must be 1, and `m + 54`, which counts the salt, must fit.
6. The encryption is AES-256-GCM with the encryption key and the header as associated data.

The salt and the nonce are random for every message. **The salt is in the public patterns, so the presence of something can be seen:** anyone who compares the first 256 blocks with the public patterns finds matches far stronger than chance, and how strong they are hints at the strength that was used. This tool does not report that, and nothing can be read without the passphrase. **The length shows too:** the changes stop at the end of the message, so where they stop gives its length, exactly in silence and roughly elsewhere. Comparing with the original shows every change. Without a passphrase, `reveal -p` tries `LSB_KEYED` and then `SPREAD_SPECTRUM` if no message is detected. So `hide` refuses a file in which any algorithm still detects an older message after hiding, as for `LSB_KEYED`.

### Capacity and quality

The room is about that of `ECHO`, because the blocks are the same. With a passphrase, the salt and its parity bytes take the first 256 blocks.

| Sound | Plain | With a passphrase |
| --- | --- | --- |
| `sample` (4.28 s at 22,050 Hz) | too short | too short |
| `sample_long` (38.4 s at 44,100 Hz) | 86 bytes | 46 bytes |
| The shortest for an empty message at 44,100 Hz | 8.5 s | 21.2 s |
| 1 minute at 44,100 Hz | 144 bytes | 104 bytes |
| 4 minutes at 44,100 Hz | 626 bytes | 587 bytes |

These numbers were measured as for `ECHO`, with the same artificial sounds (stereo, both channels the same): 10 of each (1 tone, 1 silence), each just long enough for a plain message of 20 bytes, which differs in each. "Wrong bits" is the share before error correction, for the strengths 0.02 / 0.05 / 0.1 / 0.2 in that order.

| Sound | Format | Wrong bits (%) | Hidden | Strengths used |
| --- | --- | --- | --- | --- |
| White noise | 16-bit, 44,100 Hz | 29.1 / 8.5 / 0.3 / 0.0 | 10 of 10 | 0.1 |
| Pink noise | 16-bit, 44,100 Hz | 10.7 / 0.3 / 0.0 / 0.0 | 10 of 10 | 0.05 |
| Like speech | 16-bit, 44,100 Hz | 2.2 / 0.5 / 0.1 / 0.0 | 10 of 10 | 0.02 to 0.1 |
| Like speech | 16-bit, 8,000 Hz | 1.9 / 0.2 / 0.1 / 0.0 | 10 of 10 | 0.02 to 0.05 |
| Like speech | 8-bit, 44,100 Hz | 0.0 / 0.0 / 0.0 / 0.0 | 10 of 10 | 0.02 |
| Like music | 16-bit, 44,100 Hz | 2.1 / 0.1 / 0.0 / 0.0 | 10 of 10 | 0.02 to 0.05 |
| Like music | 24-bit, 48,000 Hz | 2.1 / 0.1 / 0.0 / 0.0 | 10 of 10 | 0.02 to 0.05 |
| Like music | 16-bit, 22,050 Hz | 2.8 / 0.0 / 0.0 / 0.0 | 10 of 10 | 0.05 |
| Like music | 16-bit, 8,000 Hz | 4.4 / 0.0 / 0.0 / 0.0 | 10 of 10 | 0.05 |
| Like music | 8-bit, 44,100 Hz | 0.1 / 0.1 / 0.0 / 0.0 | 10 of 10 | 0.02 |
| A steady chord | 16-bit, 44,100 Hz | 0.0 / 0.0 / 0.0 / 0.0 | 10 of 10 | 0.02 |
| A pure tone | 16-bit, 22,050 Hz | 0.0 / 0.0 / 0.0 / 0.0 | 1 of 1 | 0.02 |
| Silence | 16-bit and 8-bit, 44,100 Hz | 0.0 / 0.0 / 0.0 / 0.0 | 1 of 1 each | 0.02 |
| `sample_long`, 5 random patterns of bits | 16-bit, 44,100 Hz | 1.8 / 0.1 / 0.0 / 0.0 | 41 bytes, 5 plain and 1 with a passphrase: 6 of 6 | 0.02 to 0.05 |
| `sample`, its 92 blocks | 16-bit, 22,050 Hz | 0.0 / 0.0 / 0.0 / 0.0 | too short | none |

**White noise is the hardest sound**: it is already flat, so flattening does not help, and it needs the strength 0.1. Silence and 8-bit sound work only because of the smallest change of 1 step: in silence it is all there is, ±1 in every sample. Real recordings were not measured, and nothing failed in this set. Channels that cancel each other when added (one the negative of the other) still work, because the pattern is added to every channel the same way. The blocks and strengths were chosen by such measurements, with a prototype and 600 random bits per sound: at the strength 0.02, blocks of 512 frames read 0 to 35% of the bits wrong, blocks of 1,024 frames 0 to 28%, and blocks of 2,048 frames 0 to 20% with half the room.

| Strength | SNR, 16-bit and 24-bit | SNR, 8-bit speech / music |
| --- | --- | --- |
| 0.02 | 34.0 dB | 17.8 / 25.0 dB |
| 0.05 | 26.0 dB | 17.8 / 24.9 dB |
| 0.1 | 20.0 dB | 17.2 / 20.0 dB |
| 0.2 | 14.0 dB | 13.4 / 13.9 dB |

The SNR is set by the strength and is the same for every 16-bit and 24-bit sound. In 8-bit files the smallest change of 1 step is larger than the strength asks for in quiet parts, so the SNR is lower. **Survival of editing and MP3 is measured, not promised:** see [What can the map survive?](robustness.md) and [MP3 output](#mp3-output). Anyone with this tool can read a message without a passphrase.

## phase

`PHASE` hides a bit in the phases of 16 pitches of each block of 256 frames. It needs NumPy (the `signal` extra). A phase is where in its swing a wave of one pitch starts. Mostly the phases change, but the fades at the ends of each block change how loud the pitches are too, and **the change may be heard**: measured as noise, it is about 7 to 14 dB below `sample_long`. SNR counts a turned phase as noise, which is stricter than the ear, but nobody has listened to it.

Classic phase coding changes only the phases of the first segment of the sound and makes the later segments follow, so it holds very little. This is a variant where every block carries one bit, so it holds four times as much as `ECHO`.

### Blocks and bits

Block `k` is the frames from `256 k` to `256 k + 255`, counted from 0. Blocks that are not complete carry nothing, and the sample rate does not matter. The bytes and their error correction are those of [echo](#echo).

### Hiding

For each channel and each block with bit `b`, `X[j]` is the discrete Fourier transform of its 256 numbers (as for `ECHO`). Only `j` from 16 to 31 is used: 2,756 to 5,340 Hz at 44,100 Hz, and 500 to 969 Hz at 8,000 Hz.

1. Each of these pitches has a fixed **turn** `t[j]`, +1 or -1: the first 2 bytes of SHAKE-256 of the ASCII `audiosteg phase 1` followed by 4 zero bytes, most significant bit first, for `j` from 16 to 31, with bit 0 as +1 and bit 1 as -1.
2. The wanted direction is `w = i * t[j]` if `b` is 1 and `w = -i * t[j]` if `b` is 0, where `i` is the imaginary unit: a quarter turn forwards or backwards.
3. `d` is the angle of `X[j]` from `w`, from -180° to 180°. It is limited to the range from `-(90° - m)` to `90° - m`, and the new value is `|X[j]| * w * e^(i d)`. So a phase that already points within `90° - m` of `w` stays, the others turn only as far as needed, and before the fade every size stays the same.
4. `D[j]` is the new value minus `X[j]`, and 0 for every other `j`. The change is the inverse real transform of `D`, `2 / 256 * Re(sum of D[j] * e^(2 pi i j n / 256))` for frame `n` of the block, multiplied by the fade `0.5 - 0.5 cos(pi * e / 32)`, where `e` is the distance of the frame from the nearer end of the block (`min(n, 255 - n)`) if it is below 32, and 1 otherwise.
5. Results are rounded to the nearest whole number, and a file that would be too loud is made quieter as with `ECHO`.

The fade lets the blocks join without clicks. **Why the turns:** in the first prototype every used pitch was set to the same phase. These 16 waves add up to a sharp peak at the start of the block, a click, and the fade removed exactly that peak, so 50 to 90% of the bits were read wrong. With the fixed list of +1 and -1, the change is spread over the whole block.

The fade does change sizes. On `sample_long` with random bits, the size of a used pitch after hiding, divided by its size before, was 1.01 in the middle, and 0.59 to 2.67 for 98% of them at 5° (0.16 to 4.98 at 90°). About 1.5% of the energy of the change falls on other pitches.

The margin `m` is the first of 5°, 30°, 60°, and 90° (90° sets every phase exactly) that `hide` can read back from its own result, with the rules of `ECHO`. Older markers are hidden as with `ECHO`. **If the result still holds a message that `ECHO` or `SPREAD_SPECTRUM` finds**, the file is refused. An encrypted message uses the encrypted container, as with `ECHO`: its header says that it is encrypted.

### Reading

The channels are added together. For each block, with `X` as above, `s = sum of t[j] * Im(X[j]) / |X[j]|` over `j` from 16 to 31 with `|X[j]| > 0`, and the bit is 1 if `s > 0`, and 0 if not. Sound that was turned upside down is read the other way round, as for [`SPREAD_SPECTRUM`](#reading-1).

### Capacity and quality

| Sound | Plain | Encrypted |
| --- | --- | --- |
| `sample` (4.28 s at 22,050 Hz) | 0 bytes: an empty message only | too short |
| `sample_long` (38.4 s at 44,100 Hz) | 396 bytes | 356 bytes |
| The shortest for an empty message at 44,100 Hz | 2.1 s | 5.3 s |
| 1 minute at 44,100 Hz | 626 bytes | 586 bytes |
| 4 minutes at 44,100 Hz | 2,563 bytes | 2,523 bytes |

These numbers were measured as for `SPREAD_SPECTRUM`, for the margins 5° / 30° / 60° / 90°.

| Sound | Format | Wrong bits (%) | Hidden | Margins used | SNR (dB) |
| --- | --- | --- | --- | --- | --- |
| White noise | 16-bit, 44,100 Hz | 0.1 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 13.5 / 10.7 / 8.3 / 6.6 |
| Pink noise | 16-bit, 44,100 Hz | 0.1 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 17.0 / 14.3 / 11.9 / 10.2 |
| Like speech | 16-bit, 44,100 Hz | 0.2 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 17.6 / 15.0 / 12.7 / 11.1 |
| Like speech | 16-bit, 8,000 Hz | 0.3 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 8.5 / 5.8 / 3.4 / 1.7 |
| Like speech | 8-bit, 44,100 Hz | 17.0 / 11.9 / 9.3 / 8.0 | 5 of 10 | 90° | 17.5 / 14.9 / 12.6 / 11.0 |
| Like music | 16-bit, 44,100 Hz | 0.1 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 21.3 / 18.8 / 16.5 / 14.9 |
| Like music | 24-bit, 48,000 Hz | 0.3 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 21.6 / 19.2 / 17.0 / 15.5 |
| Like music | 16-bit, 22,050 Hz | 0.2 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 16.6 / 14.0 / 11.6 / 10.0 |
| Like music | 16-bit, 8,000 Hz | 0.2 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 11.1 / 8.4 / 6.0 / 4.4 |
| Like music | 8-bit, 44,100 Hz | 1.6 / 0.4 / 0.1 / 0.1 | 10 of 10 | 5° to 30° | 21.2 / 18.7 / 16.5 / 14.9 |
| A steady chord | 16-bit, 44,100 Hz | 0.0 / 0.0 / 0.0 / 0.0 | 10 of 10 | 5° | 27.1 / 25.3 / 24.0 / 23.2 |
| A pure tone | 16-bit, 22,050 Hz | 0.0 / 0.0 / 0.0 / 0.0 | 1 of 1 | 5° | 34.2 / 32.4 / 31.0 / 30.2 |
| Silence | 16-bit and 8-bit, 44,100 Hz | 48.6 / 48.6 / 48.6 / 48.6 | 0 of 1 each | none | none |
| `sample_long`, 5 random patterns of bits | 16-bit, 44,100 Hz | 0.1 / 0.0 / 0.0 / 0.0 | 41 bytes, 5 plain and 1 encrypted: 6 of 6 | 5° | 13.7 / 11.0 / 8.6 / 6.9 |
| `sample`, its 368 blocks | 16-bit, 22,050 Hz | 0.5 / 0.0 / 0.0 / 0.0 | an empty message only | none | 23.0 / 20.6 / 18.4 / 17.0 |

**What fails:** silence, which has no phase to turn, and quiet 8-bit sound, whose pauses round to silence: only 5 of 10 sounds like speech in 8 bits were accepted, and only with the strongest margin. Channels that cancel each other when added still work, because every channel is turned towards the same direction. The SNR depends on how loud the used pitches are: it is lowest where they are most of the sound, as in speech at 8,000 Hz. Real recordings were not measured. The parameters were chosen by such measurements with a prototype: using pitches 8 to 31 read slightly fewer bits wrong (none instead of up to 0.3%) but cost 1 to 7 dB of SNR, and blocks of 512 or 1,024 frames also read every bit but hold a half or a quarter as much.

**Survival of editing and MP3 is measured, not promised:** see [What can the map survive?](robustness.md) and [MP3 output](#mp3-output). Anyone who knows where to look can read a message that is not encrypted.

## MP3 output

`hide` saves a message of `ECHO`, `SPREAD_SPECTRUM`, or `PHASE` as MP3 when the output name ends in `.mp3`, and an MP3 input with one of them gets an MP3 copy by default. The `lsb` family is refused. It needs the `formats` extra, which bundles LAME (the encoder) and mpg123 (the decoder) inside libsndfile.

**Why some messages survive MP3 and others don't.** MP3 does not keep samples at all. It splits the sound into frequency bands, rounds each band as coarsely as ears allow, and rebuilds every sample from those rounded bands. On `sample_long` at 128 kbps, the rebuilt samples are a median of 84 steps away from the originals, so the lowest bit of a sample comes back right only 50% of the time, which is chance: an `lsb` map is written in ink that MP3 scrubs off. `SPREAD_SPECTRUM` survives because each bit is a vote of 1,024 samples against a pattern, and the rounding errors of so many samples mostly cancel out, like ink that soaked into the parchment. `PHASE` survives best because it lives in strong pitches between 2.8 and 5.3 kHz, which the encoder keeps precisely, phase included. `ECHO` needs a loud echo, because the encoder smooths a quiet copy of the sound away.

### Bitrate

The file has a constant bitrate (CBR): every second takes the same number of bits. Variable bitrates (VBR) are not offered. `--bitrate` chooses it. Without it, an MP3 input gives a copy at about its own bitrate: the average bitrate of the input (its size without a tag at the start, over its length), rounded up to the next bitrate below (allowing 5% for the tag frame and padding), and at least the lowest of the algorithm. So a 55 kbps input with `PHASE` gives 56 kbps, not a copy 3.5 times larger; `hide` says which bitrate it used and why. Any other input gets 192 kbps, or the highest below it where the sample rate cannot have 192. A `--bitrate` that no MP3 file can have, or that is not written in ASCII digits, is wrong usage (exit code 2). The bitrates are those of MP3 itself:

| Sample rate | Bitrates (kbps) |
| --- | --- |
| 32,000, 44,100, and 48,000 Hz | 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320 |
| 16,000, 22,050, and 24,000 Hz | 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160 |
| 8,000, 11,025, and 12,000 Hz | 8, 16, 24, 32, 40, 48, 56, 64 |

`hide` allows 96 kbps and up, and 64 kbps for `PHASE`, which survived it on every sound measured. So at 22,050 Hz it can use 96 to 160 kbps, and below 16,000 Hz only `PHASE` at 64: `ECHO` and `SPREAD_SPECTRUM` there are refused with the advice to use `PHASE` or a lossless output. A bitrate below the lowest of the algorithm, such as 56 or 64 with `SPREAD_SPECTRUM`, is refused with the advice to choose 96 or more, or `PHASE`. Other sample rates, such as 96,000 Hz, and more than 2 channels cannot be MP3 and are refused before the message is asked for. MP3 always decodes to 16-bit samples, whatever the input had.

libsndfile does not take a bitrate. It takes a compression level from 0 to 1 (1 itself is refused, so 0.99 is the top) and turns it into one of the bitrates above. `core/mpeg_file.py` keeps a level from the middle of the range that gives each bitrate, measured with libsndfile 1.2.2, and a test reads the bitrate back from the header of the first frame at every sample rate.

The included `sample_long` (38.4 s, mono, 44,100 Hz, 3.4 MB as WAV) with `PHASE`:

| Bitrate | 64 | 96 | 128 | 192 | 320 |
| --- | --- | --- | --- | --- | --- |
| Size | 308 KB | 461 KB | 615 KB | 923 KB | 1,538 KB |

### Checked before saving

MP3 decoders differ a little, and an encoder decides what to throw away from the whole sound, so the only way to know is to try. For each level, weakest first:

1. Hide the message at that level, as for a WAV file, including the check that the result reads back as WAV and the refusal of older messages.
2. Encode the result as MP3 in memory.
3. Decode those exact bytes from the start, without seeking, as `reveal` will.
4. Read the message with the same algorithm and passphrase. It counts only if it is read exactly, and its error correction was not strained: the hardest part needed less than half of what Reed-Solomon can correct (strain below 0.5). WAV accepts 0.5 itself; MP3 does not, because other decoders change a few samples and pushed messages read at exactly 0.5 to 0.59 to 0.68.

The first level that passes is saved, and `hide` says the bitrate, the level, and the SNR of the change for the message, measured before the encoder. If a level reads back exactly but only with strain of 0.5 or more, the strongest such level is saved with a warning that another decoder may fail. If no level reads back, nothing is saved.

A loud sound can be made quieter as a whole, so that the change does not clip, as for WAV. The SNR then compares the change with the original at that lower volume, so that the quieter file does not count as part of the message, and `hide` says separately by how many dB the volume was lowered. `compare` with the original shows a lower SNR than `hide`, because it also counts what MP3 itself changed; `hide` says so. The encoder can still overshoot the loudest samples by a little, so a few of them may clip when the MP3 file is decoded; the check above reads the decoded sound, so it covers that.

| Algorithm | Levels for MP3 |
| --- | --- |
| `ECHO` | 30%, 40%, 50% (not 20%: at 20% the encoder smooths the echo away on nearly every sound) |
| `SPREAD_SPECTRUM` | 2%, 5%, 10%, 20%, with or without a passphrase |
| `PHASE` | margins of 5°, 30°, 60°, 90° |

What `hide` chose for the oath on six sounds (`sample_long` and the five made-up sounds of [the robustness tables](robustness.md#measured-other-sounds)), with the SNR of the change. Every saved file read back with strain below 0.5, and none needed a lower volume:

| Algorithm | Bitrate | `sample_long` | speech | music | tone | quiet | white |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `phase` | 64 | 30° (18.8 dB) | 30° (24.3 dB) | 5° (29.0 dB) | 5° (34.0 dB) | 5° (25.6 dB) | 5° (22.2 dB) |
| `phase` | 128 | 5° (21.5 dB) | 30° (24.3 dB) | 5° (29.0 dB) | 5° (34.0 dB) | 5° (25.6 dB) | 5° (22.2 dB) |
| `phase` | 96, 192, 320 | 5° (21.5 dB) | 5° (27.0 dB) | 5° (29.0 dB) | 5° (34.0 dB) | 5° (25.6 dB) | 5° (22.2 dB) |
| `spread_spectrum` | 96 | 5% (28.5 dB) | 5% (29.1 dB) | 5% (28.7 dB) | 2% (36.7 dB) | 10% (22.9 dB) | 10% (22.7 dB) |
| `spread_spectrum` | 128 to 320 | 5% (28.5 dB) | 5% (29.1 dB) | 5% (28.7 dB) | 2% (36.7 dB) | 5% (29.0 dB) | 10% (22.7 dB) |
| `spread_spectrum` -p | 96 | 5% (26.2 dB) | 5% (26.4 dB) | 5% (26.4 dB) | 2% (34.4 dB) | 10% (20.4 dB) | 10% (20.4 dB) |
| `spread_spectrum` -p | 128 to 320 | 5% (26.2 dB) | 5% (26.4 dB) | 5% (26.4 dB) | 2% (34.4 dB) | 5% (26.4 dB) | 10% (20.4 dB) |
| `echo` | 96 | 40% (10.5 dB) | 50% (9.2 dB) | 40% (10.8 dB) | refused | 40% (11.0 dB) | 30% (13.3 dB) |
| `echo` | 128 | 40% (10.5 dB) | 40% (11.1 dB) | 40% (10.8 dB) | refused | 30% (13.4 dB) | 30% (13.3 dB) |
| `echo` | 192 | 30% (13.0 dB) | 40% (11.1 dB) | 40% (10.8 dB) | refused | 30% (13.4 dB) | 30% (13.3 dB) |
| `echo` | 320 | 30% (13.0 dB) | 40% (11.1 dB) | 30% (13.3 dB) | refused | 30% (13.4 dB) | 30% (13.3 dB) |

`ECHO` often lands exactly at strain 0.5 one level down, so it steps up to 40% or 50% where a weaker echo would have been read too. `ECHO` was refused on the steady tone at every bitrate: an echo of one pitch is that pitch again, a little later, and the encoder keeps too little of the difference. `SPREAD_SPECTRUM` usually needs 5% for MP3 where 2% was enough for WAV, and `PHASE` at low bitrates sometimes 30°.

A wider survival matrix from the experiments behind this page, with the weakest level of each algorithm that reads back as WAV (as `hide` chooses for WAV files), on up to 13 sounds: speech, music, pink and quiet noise, mono and stereo, at 44,100 and 48,000 Hz. Each cell is how many sounds read back exactly:

| Algorithm | 64 kbps | 96 kbps | 128 kbps | 160 kbps | 192 kbps | 256 kbps | 320 kbps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `lsb` family (4 algorithms) | 0 of 9 each | | 0 of 9 each | | | | 0 of 8 each |
| `echo` | 2 of 11 | 3 of 11 | 4 of 11 | 4 of 11 | 4 of 11 | 4 of 11 | 4 of 11 |
| `spread_spectrum` | 8 of 12 | 11 of 12 | 11 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 |
| `spread_spectrum` -p | 9 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 |
| `phase` | 13 of 13 | 13 of 13 | 13 of 13 | 13 of 13 | 12 of 12 | 12 of 12 | 12 of 12 |

That is why the lowest bitrate is 64 kbps for `PHASE` and 96 for the others, and why `ECHO` starts stronger: a message that does not survive is never saved, but a ladder that starts too weak would only waste tries.

### What keeps the bits in place

Every block starts at a fixed frame, so a shift of even 1 or 2 frames loses `SPREAD_SPECTRUM` and `PHASE`. An MP3 encoder adds silence at the start (its delay, 1,105 frames with LAME here) and pads the end. LAME writes both numbers into a tag in the first frame, and mpg123 removes exactly that much while decoding (gapless decoding), so the decoded sound has the same number of frames as the input and starts at the same frame. A test checks both, at 22,050 and 44,100 Hz, mono and stereo.

**Below about 56 kbps, that tag is missing.** The first frame of a low-bitrate file is too small for it, so libsndfile's LAME leaves it out, and the decoded sound comes back with the delay in front and padding behind: 1,105 frames late and thousands of frames longer. Every message is lost to that shift, not to the compression. It depends only on the sample rate, the channels, and the bitrate. The lowest bitrate that keeps the tag:

| Sample rate | Mono | Stereo |
| --- | --- | --- |
| 8,000 Hz | 24 | 24 |
| 11,025 and 12,000 Hz | 32 | 32 |
| 16,000 Hz | 40 | 40 |
| 22,050 Hz | 56 | 56 |
| 24,000 Hz | 64 | 64 |
| 32,000 Hz | 40 | 48 |
| 44,100 Hz | 56 | 64 |
| 48,000 Hz | 64 | 64 |

`hide` never goes that low (64 kbps for `PHASE`, 96 for the others), and it checks the length of every decoded file anyway. The `mp3` attack refuses those bitrates with the lowest one that works, instead of reporting a lost message. A test checks every bitrate at every rate, mono and stereo: each one keeps the length and the first frame, or is refused.

**Only gapless-aware decoders keep that alignment.** A player or converter that ignores the LAME tag gives the sound back about 1,105 frames late, and every message is lost. ffmpeg, the mpg123 program, and macOS (AudioToolbox) were checked on files made by `hide`: all three keep the alignment and read the messages. macOS adds about 1,152 frames of silence at the end, which do no harm. Share the MP3 file itself, not a copy that another program decoded and saved again.

Three more facts from the experiments, each kept by a test:

- libsndfile's MP3 writer garbles 16-bit stereo samples: the result was about half as loud, with an SNR of -1.3 dB. `audiosteg` always gives it floating point numbers (the sample divided by 2^(bits - 1)), which encode correctly at every sample width.
- Decoding after a seek back to the start gave different samples at 22,050 Hz, so the file is decoded once, from the start.
- Encoding the same sound twice gives the same bytes on one computer. Decoders differ, though never by more than 1 step: on a 192 kbps file of `sample_long`, ffmpeg gave about 1,000 samples that differed by 1 from audiosteg's decoder, the mpg123 program about 680, and macOS (AudioToolbox) 2.6% of all samples, about 1 in 40. That is why a saved file needs room to spare (strain below 0.5) and not just an exact read.

## Security

- Encryption hides what the message says, not that it exists. The marker makes a hidden message easy to find. The message length is not encrypted. With `LSB_KEYED`, the marker and the length have secret places, but statistics can still show that something is there. With `SPREAD_SPECTRUM` and a passphrase, they are in secret patterns, but the salt blocks show that something is there, and where the changes stop shows the length of the message.
- Anyone can find, read, change, or replace a message that has no passphrase. The CRC only detects accidents. It is not protection against tampering.
- An encrypted message cannot be changed without an error. It can still be removed, or replaced by a plain message. With a passphrase, `decode` refuses a plain message. Hiding another message in a file can destroy an earlier one, also one of `LSB_KEYED`.
- A short or common passphrase can be guessed. Use a long one that you use nowhere else.
- A lost passphrase cannot be recovered.
- Two messages that only a passphrase finds can live side by side in one file, each with its own passphrase: hide with `SPREAD_SPECTRUM` first and then with `LSB_KEYED`, which changes only lowest bits. Neither is detected without its passphrase.
- Editing the audio, or saving it in a lossy format such as MP3, destroys a message of the `lsb` family. Messages of `ECHO`, `SPREAD_SPECTRUM`, and `PHASE` may survive some of it, but nothing is promised. Saving as WAV, FLAC, or AIFF keeps every message exactly. [What can the map survive?](robustness.md) measures 20 kinds of damage on six sounds, MP3 among them.
- An MP3 file made by `hide` was read back on this computer before it was saved. Other decoders differ by 1 in some samples (up to about 1 in 40 with macOS), and a decoder that ignores the gapless tag loses the message (see [MP3 output](#mp3-output)).

This is a learning project and has not been audited.
