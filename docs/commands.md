# Commands

[Back to the README](../README.md)

```bash
audiosteg hide sample -m "Hello"
audiosteg reveal sample.stego.wav
audiosteg verify sample.stego.wav -m "Hello"
audiosteg inspect sample.stego.wav
audiosteg compare sample sample.stego.wav
audiosteg explain lsb
audiosteg attack sample.stego.wav --with noise:30dB
audiosteg attack sample_long --table
audiosteg algorithms
audiosteg --version
```

Add `--help` to any command to see its options and examples. Help is always text, even with `--json`.

The word `sample` as the input of `hide`, `inspect`, `compare`, `attack`, or `explain --file` means the tune that is included in the package, and `sample_long` means a longer one, which is long enough for `echo`, `spread_spectrum`, and `phase`. To use a file named `sample`, write `./sample`, and the same for `sample_long`.

## hide

Hides a message in a copy of an audio file: WAV, FLAC, AIFF, or MP3. The input file is never changed. See [Audio files](#audio-files).

```bash
audiosteg hide song.wav -m "Meet me at noon"
audiosteg hide song.wav -p
audiosteg hide song.wav -a lsb_2 -o secret.wav --message_file letter.txt
printf "Hello" | audiosteg hide song.wav
audiosteg hide song.flac -m "Hello"
audiosteg hide song.mp3 -m "Hello"
audiosteg hide sample_long -a phase -m "Hello" -o map.mp3 --bitrate 128
```

| Option | Meaning |
| --- | --- |
| `-m TEXT`, `--message TEXT` | The message. Other users of the computer and the shell history may see it. |
| `--message_file FILE` | Read the message from a UTF-8 text file |
| `-a`, `--algorithm` | `lsb` (default), `lsb_2`, `lsb_4`, `lsb_matching`, `lsb_parity`, `lsb_keyed`, `echo`, `spread_spectrum`, or `phase`. See [Algorithms](file_format.md). |
| `-p`, `--passphrase` | Ask for a passphrase, twice, and encrypt the message. With `spread_spectrum`, the passphrase also decides the patterns. `lsb_keyed` always asks in a terminal. Anywhere else it needs `--passphrase_file`. |
| `--passphrase_file FILE` | Read the passphrase from a file |
| `-o`, `--output` | The new file. A name that ends in `.flac` gives a FLAC file, `.aif`, `.aiff`, or `.aifc` an AIFF file, and `.mp3` an MP3 file with `echo`, `spread_spectrum`, or `phase` (the `lsb` family is refused, see [MP3 output](#mp3-output)). Any other name gives a WAV file, except other lossy formats, which are refused. The default is the name of the input with `.stego` in front of its ending, in the current folder: `song.stego.flac` for a FLAC file, `song.stego.aif` for `song.aif`, `song.stego.wav` for a WAV file, and for an MP3 file `song.stego.mp3` with `echo`, `spread_spectrum`, or `phase`, else `song.stego.wav`. |
| `--bitrate KBPS` | The constant bitrate of an MP3 output, such as `128` or `128kbps` (default: about the bitrate of an MP3 input, rounded up to one that MP3 files have, and `hide` says so; for other inputs 192, or the highest below it at a low sample rate). At least 96, or 64 with `phase`. Refused for any other output, and with an `lsb` algorithm, which cannot be saved as MP3. With a quieter file, `hide` also says by how many dB the volume was lowered |
| `--force` | Replace an existing output file |

An option with a value can also be written as one word, such as `--message=-text`. Do not join short options: `-p` must stand alone.

Without `-m` and `--message_file`, the message is typed in a terminal, or read from a pipe. Files and pipes are hidden exactly as they are, including a newline at the end. `echo` adds such a newline; `printf` does not. Many terminals limit how long a typed line can be, so use a file for a long message.

If the output file exists, a terminal asks before replacing it; anywhere else, such as when stdin or stderr is not a terminal, `--force` is needed. The program refuses to write to the input file, the message or passphrase file, an included sample, or a symbolic link, even with `--force`. Only the audio is copied; tags and other metadata are not.

`echo` needs the `signal` extra (`pip install ".[signal]"`). It holds very little, changes how the file sounds, and does not work with every sound: before anything is saved, `hide` reads the message back from its own result, and refuses the file if that fails. Then use another file or another algorithm. A sound that would become too loud is made quieter as a whole, and `hide` says by how much. `sample` is too short for it, so use `sample_long` to try it. With `echo`, a message of 5 bytes needs at least 9.5 seconds at 44,100 Hz, and an encrypted one about 23. See [echo](file_format.md#echo).

`spread_spectrum` and `phase` need the `signal` extra too, and `hide` reads their messages back in the same way. `spread_spectrum` holds as much as `echo` and changes the sound much less, as a faint hiss. `phase` holds four times as much, and changes the sound about as much as `echo` by the numbers. With `-p`, `spread_spectrum` takes its patterns from the passphrase, so its message is not detected without it. A file that already holds a message of `echo` (for `spread_spectrum` and `phase`) or of `spread_spectrum` (for `phase`), which would be found before the new one, is refused. A message that only a passphrase finds (`lsb_keyed`, or `spread_spectrum` with `-p`) is refused if any older message is still detected after hiding. See [spread_spectrum](file_format.md#spread_spectrum) and [phase](file_format.md#phase).

### MP3 output

With `-o map.mp3`, `echo`, `spread_spectrum`, and `phase` save an MP3 file at a constant bitrate. Before anything is saved, `hide` encodes the MP3 in memory, decodes those bytes from the start, and reads the message back with the same algorithm and passphrase, starting from the weakest level (`echo` from 30%). The first level that reads back exactly, with room to spare, is saved. If a level reads back only with little room to spare (strain of 0.5 or more), the strongest such one is saved with a warning that another decoder may fail. If none reads back, nothing is saved. `hide` then says the bitrate, the level, and the SNR of the change:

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
```

`hide` adds that `compare` with the original shows a lower SNR, because it also counts what MP3 itself changes. A message too long for the chosen algorithm only suggests algorithms that can be saved as MP3 at that bitrate, or, if none can hold it, a longer file, a shorter message, or a lossless output.

The `lsb` family is refused for MP3 output, before the message is asked for: `A message hidden with an lsb algorithm cannot be saved as MP3.`, with the advice to use `.wav`, `.flac`, or `.aiff`, or one of the three. So are a bitrate that the sample rate cannot have, such as 100 or 192 at 22,050 Hz, a sample rate that MP3 cannot have, and more than 2 channels. `spread_spectrum` (with or without `-p`) and `echo` at 64 kbps are refused with the advice to choose 96 kbps or more, or `phase`. `reveal`, `verify`, `inspect`, and `compare` read the result like any MP3 file. The bitrates, the measured levels, and why only gapless-aware decoders keep the message are in [MP3 output](file_format.md#mp3-output).

## reveal

Reads a hidden message. The algorithm is detected.

```bash
audiosteg reveal song.stego.wav
audiosteg reveal song.stego.wav > message.txt
audiosteg reveal song.stego.wav --passphrase_file key.txt
```

| Option | Meaning |
| --- | --- |
| `-a`, `--algorithm` | The algorithm, instead of detecting it |
| `-p`, `--passphrase` | Ask for the passphrase. A terminal asks without this option if the message is encrypted. |
| `--passphrase_file FILE` | Read the passphrase from a file |

Only the message goes to stdout. Everything else, such as whether the message was encrypted, goes to stderr. If you expect an encrypted message and the program says that it was not encrypted, do not trust the message. With a passphrase option, a message that is not encrypted is refused.

A message of `lsb_keyed`, or of `spread_spectrum` with a passphrase, cannot be detected. If no other message is detected and there is a passphrase option, the passphrase is tried on `lsb_keyed` and then on `spread_spectrum`. With `-a lsb_keyed`, nothing else is tried, and a terminal asks for the passphrase. With `-a spread_spectrum`, the same happens if no message without a passphrase is found. A wrong passphrase looks the same as a file without a message or an edited file, so the error is the same too.

A message of `echo`, `spread_spectrum`, or `phase` is detected only where NumPy is installed, and only if no other algorithm finds one. Elsewhere, the program says that it could not look for one. Detecting it comes before a passphrase is tried on `lsb_keyed`, so a `lsb_keyed` message in a file with an older `echo` message needs `-a lsb_keyed`, which the error suggests.

A message of `lsb_matching` is the same as one of `lsb` to a reader, so it is always reported as `lsb`, even with `-a lsb_matching`.

A message of `spread_spectrum` or `phase` is also found in sound that was turned upside down (every sample `x` became `-x`, which ears cannot hear): if no header is found as the sound is, the same blocks are read the other way round, with the same checks. With a passphrase, the way that gives the salt is used for the rest. Then `reveal` and `verify` add the line `The sound was upside down, so it was read the other way round.` A file without a message is still a file without a message. See [Robustness](robustness.md).

In a file or a pipe, the message is written exactly, as UTF-8, with nothing added at the end. A terminal shows characters that could control it as escape codes such as `\x1b`, adds a newline, and shows the line about encryption last. If only stderr is a terminal, that line starts with an empty line, so that the two do not run together. Invisible joiners are also escaped, so some combined emoji appear as separate emoji and a code such as `\u200d`.

## verify

Compares a hidden message with the expected one and changes nothing. It has the options `-m` and `--message_file` of `hide` and all options of `reveal`.

```bash
audiosteg verify song.stego.wav -m "Meet me at noon"
```

The score is the number of matching character positions divided by the longer message length, so missing and extra characters lower it. The exit code is 1 if the messages are not exactly the same.

## inspect

Describes an audio file: its format, how much each algorithm can hide in it, and whether it holds a message. It never reads or shows a message and never asks for a passphrase.

```bash
audiosteg hide sample -m "Hello"
audiosteg inspect sample.stego.wav
```

```
What this file holds
File: sample.stego.wav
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
Hidden message: lsb, not encrypted, 5 bytes
Only the header of the message was read, so damage further on is not detected. A message hidden with lsb_matching looks the same as one hidden with lsb.
```

The room of `echo`, `spread_spectrum`, and `phase` is what may fit. The sound decides whether it really does, so it is no promise.

`none detected` does not mean that a file has no hidden message: messages of `lsb_keyed`, of `spread_spectrum` with a passphrase, and of other tools cannot be detected. A message of `lsb_matching` is shown as `lsb`. Without NumPy, messages of `echo`, `spread_spectrum`, and `phase` are not looked for, and the program says so if it finds no other message. A message of `spread_spectrum` or `phase` in sound that was turned upside down is found too, and its line ends with `read from the sound upside down`. A header that is damaged or of an unknown version is reported. Because only the header is read, damage in the message itself is found by `reveal`, not here. The exit code is 0 in all these cases.

## compare

Measures how much a copy differs from the original. Both files need the same format and length.

```bash
audiosteg compare sample sample.stego.wav
```

```
Sounds the same? Very likely. The change is far quieter than the sound, but only listening can tell.
Quality:         Excellent (SNR: 106.2 dB)
Changed:         78 of 188,800 samples (0.04%), from 0.000 s to 0.00345 s
To see every number, add --details. To listen, add --play.
```

| Option | Meaning |
| --- | --- |
| `--details` | Every metric and the waveforms, each with an explanation |
| `--show NAMES` | Only these, separated by commas or with several `--show`: `snr`, `psnr`, `changes`, `where`, `waveform` |
| `--from`, `--to` | Only this part, in seconds. It also limits what is saved and played. The result then names the part. |
| `--width COLUMNS` | The width of the waveforms, from 20 to 500. A terminal never gets more than fits. |
| `--play [WHAT]` | Listen to `original`, `encoded`, or `difference`. Without a value, all three in this order. |
| `--gain N` | Amplify the difference `N` times (1 or more). The default is as much as is safe. |
| `--save_difference FILE` | Write the amplified difference to a WAV file, or a FLAC or AIFF file if `FILE` ends in `.flac` or `.aiff`. MP3 and other lossy formats are refused; the refusal says that only `hide` saves MP3 files. |
| `--force` | Replace an existing difference file |

`--play` never takes a file name as its value. For files named `original`, `encoded`, or `difference` after it, write `./original`.

The difference is the encoded audio minus the original. Its largest sample is at least 12 dB below the maximum (-12 dBFS), also with `--gain`, and a larger gain is capped. The program says how much it amplified or reduced the difference:

```
Difference saved: difference.wav
  It was amplified 8,230 times. Its loudest sample is at least 12 dB below the maximum.
```

A difference file follows the same rules as the output of `hide`: it never replaces an input, an included sample, or a link. If there is no difference, nothing is written.

Sound is played only with `--play`, by a player that the system already has: `afplay` on macOS, Windows itself, or `aplay`, `paplay`, or `ffplay` in `/usr/bin` or `/usr/local/bin` on Linux. It plays private temporary files, which are removed afterwards. Ctrl-C stops the sound and the program. If the program is asked to end while it plays (SIGTERM or SIGHUP), it stops the sound, removes the file, and exits with 143 or 129.

The numbers are explained in [What the metrics mean](metrics.md).

## explain

Lists the algorithms, or shows how one of them hides a character in real samples. Every number is computed with the real algorithm. No file is changed.

```bash
audiosteg explain
audiosteg explain lsb
audiosteg explain lsb_2 --letter A --file song.wav
```

This is the output of `audiosteg explain lsb`:

```
LSB (1 bit per sample)
Hides 1 bit in each sample. Best sound quality.

Step 1: turn the character into bits
The character 'h' is 1 byte in UTF-8:
  0x68 = 01101000

Step 2: take real samples
8 samples of the included tune, from 0.01175 s on (frame 259).
The hide command itself starts at the first sample and puts a header before the message.

Step 3: put the bits into the samples
These are the bits of the lowest byte of each sample. Changed bits are in [brackets].
  1. hide 0: 0010010[1] -> 0010010[0]  value 12581 -> 12580  -1
  2. hide 1: 1000110[0] -> 1000110[1]  value 9100 -> 9101    +1
  3. hide 1: 1001010[0] -> 1001010[1]  value 12436 -> 12437  +1
  4. hide 0: 1111000[1] -> 1111000[0]  value 8945 -> 8944    -1
  5. hide 1: 01000101   -> 01000101    value 12101 -> 12101  no change
  6. hide 0: 1110111[1] -> 1110111[0]  value 8687 -> 8686    -1
  7. hide 0: 01001000   -> 01001000    value 11592 -> 11592  no change
  8. hide 0: 1000111[1] -> 1000111[0]  value 8335 -> 8334    -1

Step 4: read the bits back
Reading the same bits gives 'h' again.
6 of 8 samples changed, by at most 1 here. This algorithm can change a sample by at most 1, out of 32,768.

Strengths
- The change is the smallest that a sample can have.
- The idea is easy to understand and fast.
Weaknesses
- It holds less than LSB_2.
- Editing the audio, or saving it as MP3 or in another lossy format, destroys the message.
- Anyone who looks at the lowest bits can find the message.
Try it
  audiosteg hide sample -m "Hello" -a lsb
  audiosteg compare sample sample.stego.wav --details
```

| Option | Meaning |
| --- | --- |
| `--letter CHARACTER` | The character to hide. The default is `h`. |
| `--file FILE` | Take the samples from this file instead of an included tune. The default is `sample`, or `sample_long` for `echo`, `spread_spectrum`, and `phase`. |
| `--step` | Wait for Enter after each step. It needs a terminal. |

In a terminal, sentences are broken between words to fit its width. Commands, rows of numbers, pictures, and file names are never broken, and output that goes to a file or another program keeps each sentence on one line.

`lsb_parity` shows the lowest bits of each group of 8 samples, their parity, and the sample that was chosen. `lsb_matching` shows how whole samples move by +1 or -1. Both choose at random, so the output differs from run to run. `lsb_keyed` shows scattered samples, counted from 0 across all channels. Their order comes from a fixed demo seed that is shown, never from a passphrase.

`echo` hides the character in blocks of sound. It shows the delay of each echo, and the numbers that the message is read from. The picture is the cepstrum of the block with the clearest echo, before and after. The weakest echo that gives every bit is used, or the strongest if none does, so bits can be shown as wrong. Real messages have error correction, which a single character does not. The last digits of the numbers can differ a little between computers. This is the output of `audiosteg explain echo`:

```
Echo (1 bit per 1,024 frames)
Hides 1 bit in each block as an echo. Audible.

Step 1: turn the character into bits
The character 'h' is 1 byte in UTF-8:
  0x68 = 01101000

Step 2: take real sound
8 blocks of 1,024 frames of the longer included tune, from 0.00096 s on (frame 42).
One block is 23.22 ms long and carries one bit.
The hide command itself starts at the first frame, and adds a header and error correction to the message.

Step 3: add an echo to each block
Each block gets a quiet echo of itself. A short delay means 0, and a longer one means 1.
  1. hide 0: echo after 25 frames (0.57 ms)
  2. hide 1: echo after 50 frames (1.13 ms)
  3. hide 1: echo after 50 frames (1.13 ms)
  4. hide 0: echo after 25 frames (0.57 ms)
  5. hide 1: echo after 50 frames (1.13 ms)
  6. hide 0: echo after 25 frames (0.57 ms)
  7. hide 0: echo after 25 frames (0.57 ms)
  8. hide 0: echo after 25 frames (0.57 ms)
The echo is 20% as strong as the sound. Between blocks it changes smoothly.

Step 4: look for the echoes
An echo makes waves in the spectrum, the list of how loud each pitch is. The cepstrum shows these waves: it is high at the delay of the echo.
The cepstrum of block 1 before, at delays from 15 to 60 frames:
  |                                              
  |                                              
  |             |.    :                   :  .   
  |        .:. :|| . :|  :.: .:    ||     | ||: .
             ^25                      ^50
The cepstrum of block 1 after, at delays from 15 to 60 frames:
  |          |                                   
  |          |                                   
  |          |  |.    :                   :  .   
  |       ...| :|| . :|  :.: .:    ||.    | ||: .
             ^25                      ^50
The higher of the two numbers decides the bit:
  1. at 25:  0.220   at 50: -0.147   read 0, right
  2. at 25:  0.050   at 50:  0.150   read 1, right
  3. at 25: -0.033   at 50:  0.116   read 1, right
  4. at 25:  0.133   at 50: -0.114   read 0, right
  5. at 25:  0.059   at 50:  0.128   read 1, right
  6. at 25:  0.143   at 50: -0.046   read 0, right
  7. at 25:  0.121   at 50: -0.080   read 0, right
  8. at 25:  0.208   at 50: -0.017   read 0, right
8 of 8 bits read right, which gives 'h'.
Every bit was read right. In a whole message, error correction repairs some wrong bits.

Strengths
- The bits are in the sound itself and not in the lowest bits of the samples.
- Error correction repairs some bits that are read wrong.
- It can be saved as MP3 with an echo of 30% or more, if hide reads it back first.
Weaknesses
- The echo can be heard, like a small room or a slightly metallic sound.
- It holds very little: a minute of CD audio holds about 140 bytes.
- It does not work with every sound, such as silence or pure tones.
- Anyone who looks for echoes can find the message.
Try it
  audiosteg hide sample_long -m "Hello" -a echo
  audiosteg compare sample_long sample_long.stego.wav --details
```

`spread_spectrum` adds a chip pattern to each block, the pattern as it is for 1 and upside down for 0, and shows how much each block matches its pattern before and after, from -1 to +1. The picture shows how much the block with the clearest result matches its pattern when the pattern is moved by up to 20 frames: only where it was added. This is the output of `audiosteg explain spread_spectrum`:

```
Spread spectrum (1 bit per 1,024 frames)
Hides 1 bit in each block as faint noise.

Step 1: turn the character into bits
The character 'h' is 1 byte in UTF-8:
  0x68 = 01101000

Step 2: take real sound
8 blocks of 1,024 frames of the longer included tune, from 0.00096 s on (frame 42).
One block is 23.22 ms long and carries one bit.
The hide command itself starts at the first frame, and adds a header and error correction to the message.

Step 3: add a chip pattern to each block
A chip pattern is a list of +1 and -1, one for each frame. It sounds like soft noise, and every block has its own.
Block 1 starts with: + - - - - - - - + - + + + - - + ...
The pattern as it is means 1. Turned upside down, every +1 becoming -1, it means 0.
  1. hide 0: the pattern upside down
  2. hide 1: the pattern as it is
  3. hide 1: the pattern as it is
  4. hide 0: the pattern upside down
  5. hide 1: the pattern as it is
  6. hide 0: the pattern upside down
  7. hide 0: the pattern upside down
  8. hide 0: the pattern upside down
The pattern is 2% as loud as its block, and never smaller than 1 step of a sample.
Without a passphrase, the patterns come from a public seed, so anyone with this tool can find them. With -p, they come from your passphrase and a random salt.
The salt itself is hidden first, in the public patterns of the first 256 blocks. Someone who analyses the file can see that these blocks carry something, and roughly how strongly, and where the changes stop shows how long the message is. This tool does not report it, and nothing can be read without the passphrase. Comparing with the original file shows every change.

Step 4: look for the patterns
To find a pattern, multiply the block by it, frame by frame, and add everything up. This is called a correlation.
Tiny example: +1 -1 +1 -1 against itself gives 1 + 1 + 1 + 1 = 4. Against -1 +1 -1 +1, its upside-down copy, it gives -4. Against noise it gives about 0.
First every pitch of the block is made equally loud (its spectrum is flattened), so that the loud notes of the tune do not drown the faint pattern.
How much block 6 matches its pattern, moved by -20 to 20 frames:
  |                    |                    
  |                    |:                   
  |    .. :   . :     :||  .            .   
  |:.:.||.|.|.|:|:.:|:||||:||:|:.::.:.|:|:::
                       ^0
It matches most where it was added. Moved by even one frame, it matches only by chance, about as much as noise does.
The sign of the match decides the bit, from -1 to +1: above 0 means 1.
  1. before: -0.059   after: -0.087   read 0, right
  2. before: -0.064   after:  0.024   read 1, right
  3. before:  0.060   after:  0.167   read 1, right
  4. before: -0.002   after: -0.162   read 0, right
  5. before: -0.011   after:  0.136   read 1, right
  6. before:  0.017   after: -0.182   read 0, right
  7. before:  0.007   after: -0.115   read 0, right
  8. before:  0.040   after: -0.093   read 0, right
8 of 8 bits read right, which gives 'h'.
Every bit was read right. In a whole message, error correction repairs some wrong bits.

Strengths
- The change is much quieter than an echo, and silence can carry it too.
- With a passphrase, the pattern comes from it, so the tool cannot find the message without it.
- Error correction repairs some bits that are read wrong.
- It can be saved as MP3 at 96 kbps or more, after hide reads it back.
Weaknesses
- It holds very little: a minute of CD audio holds about 140 bytes.
- The change is a faint hiss, 14 to 34 dB below the sound, which may be heard in quiet parts.
- Anyone who knows the public pattern can read a message that is not encrypted.
Try it
  audiosteg hide sample_long -m "Hello" -a spread_spectrum
  audiosteg hide sample_long -m "Hello" -a spread_spectrum -p
  audiosteg compare sample_long sample_long.stego.wav --details
```

`phase` explains what a phase is, turns the phases of 16 pitches of each block, and shows how far they point the way of 1 on average, before and after. This is the output of `audiosteg explain phase`:

```
Phase (1 bit per 256 frames)
Hides 1 bit in each block in its phases. Audible.

Step 1: turn the character into bits
The character 'h' is 1 byte in UTF-8:
  0x68 = 01101000

Step 2: take real sound
8 blocks of 256 frames of the longer included tune, from 0.00096 s on (frame 42).
One block is 5.80 ms long and carries one bit.
The hide command itself starts at the first frame, and adds a header and error correction to the message.

Step 3: what a phase is
A sound is a sum of waves of different pitches. Each wave has a size, how loud it is, and a phase: where in its swing it starts, like the hand of a clock.
Tiny example, a wave of 4 frames: 0, 1, 0, -1 starts in the middle and goes up. A quarter turn later it is 1, 0, -1, 0: just as loud, but it starts at its top.

Step 4: turn the phases of each block
Each block uses 16 pitches, from 2,756 Hz to 5,340 Hz here.
Each pitch gets a target: its phase pointing a quarter turn forwards for 1, or backwards for 0. Half of the pitches swap forwards and backwards, by a fixed list: if every pitch pointed the same way, they would add up to a click at the start of each block.
A phase that is already within 85° of its target stays as it is. Any other phase is turned until it is 85° from its target, so one that points far away turns by more than 85°, up to 95°.
  1. hide 0: 10 of 16 phases turned, by up to 72°
  2. hide 1: 8 of 16 phases turned, by up to 72°
  3. hide 1: 9 of 16 phases turned, by up to 88°
  4. hide 0: 9 of 16 phases turned, by up to 78°
  5. hide 1: 6 of 16 phases turned, by up to 88°
  6. hide 0: 8 of 16 phases turned, by up to 89°
  7. hide 0: 10 of 16 phases turned, by up to 91°
  8. hide 0: 9 of 16 phases turned, by up to 94°
Mostly the phases change: the sizes stay, except where the fades below change them somewhat.
The change fades in and out over 32 frames at each end of a block, so the blocks join without clicks.

Step 5: read the phases
For each pitch: how far its phase points the way of 1, from -1 (backwards) to +1 (forwards). The average decides: above 0 means 1.
The average of every block, before and after:
  1. before:  0.028   after: -0.322   read 0, right
  2. before:  0.126   after:  0.399   read 1, right
  3. before:  0.055   after:  0.215   read 1, right
  4. before:  0.095   after: -0.248   read 0, right
  5. before:  0.101   after:  0.477   read 1, right
  6. before: -0.159   after: -0.470   read 0, right
  7. before:  0.116   after: -0.249   read 0, right
  8. before:  0.140   after: -0.273   read 0, right
8 of 8 bits read right, which gives 'h'.
Every bit was read right. In a whole message, error correction repairs some wrong bits.

Strengths
- It holds four times as much as echo: a minute of CD audio holds about 620 bytes.
- Mostly where the waves start changes, though the fades change loudness somewhat too.
- Error correction repairs some bits that are read wrong.
- It survives MP3 best: hide can save it as MP3 down to 64 kbps.
Weaknesses
- The change may be heard: measured as noise, it is only 7 to 14 dB below the included tune.
- It does not work with silence, and badly with quiet 8-bit sound.
- Anyone who knows where to look can read a message that is not encrypted.
Try it
  audiosteg hide sample_long -m "Hello" -a phase
  audiosteg compare sample_long sample_long.stego.wav --details
```

## attack

Damages a copy of an audio file on purpose and checks whether its message survived, or, with `--table`, hides a message with every algorithm and shows which attacks each one survives. It needs the `signal` extra. The message is never shown.

```bash
audiosteg attack song.stego.wav --with noise:30dB
audiosteg attack song.stego.wav --with gain:-6dB --with echo -o worse.wav
audiosteg attack sample_long --table
audiosteg attack sample_long --table -a phase --with low_pass:4000Hz
```

| Option | Meaning |
| --- | --- |
| `--with ATTACK` | An attack and its value, such as `noise:30dB`, `gain:-6dB`, `bits:8`, `resample:22050Hz`, `cut_start:0.5s`, `cut_end:0.5s`, `shift:10ms`, `low_pass:4000Hz`, `high_pass:200Hz`, `echo:80ms`, `reverb:0.4s`, `invert`, `dc:1%`, `mono`, or `mp3:128kbps` (needs `[formats]`). Without a value, the default. Repeat it to apply several in order. With `--table`, only these |
| `--table` | Hide a message with every algorithm and try every attack on it. Writes no file |
| `-m TEXT`, `--message_file FILE` | With `--table`, the message (default: the oath, 41 bytes) |
| `-a`, `--algorithm` | With `--table`, only these algorithms (repeat it). Without it, the algorithm of the message, instead of detecting it |
| `-p`, `--passphrase_file FILE` | Read an encrypted or keyed message, or with `--table` add `lsb_keyed` and `spread_spectrum` with the passphrase |
| `--seed N` | The seed of `noise` and `reverb`, and with `--table` of the random choices of `lsb_matching` and `lsb_parity` (default: 7) |
| `-o`, `--output` | The damaged copy (default: `INPUT.damaged.wav`, or `.flac` or `.aiff` for such input, in this folder). MP3 is refused: to keep the result of `mp3`, save it as WAV |
| `--force` | Replace an existing output file |

See [What can the map survive?](robustness.md) for every attack, the measured tables, and what they mean.

## algorithms

Lists the names that `-a` accepts, each with the full name of the algorithm, such as `Enhanced LSB (2 bit)` for `lsb_2`, and one line about it.

## Passphrases

A passphrase is never a value on the command line. `-p` asks for it in the terminal without showing it. A passphrase file must be a regular UTF-8 file. Exactly one newline at its end is removed. `hide` refuses a passphrase that is empty or contains a line break or another control character, because it could not be typed later; `hide` also refuses a file that starts with a byte order mark (BOM). `reveal` and `verify` use what the file holds. If other users can read the file, the program shows a warning (not on Windows).

## Output for programs

Every command accepts these options:

- `--json` writes one JSON document to stdout.
- `--plain` uses no colour and no drawing. This also happens without a terminal, with `TERM=dumb`, and where the encoding cannot show the drawing. The environment variable `NO_COLOR` turns off colour only.

The JSON document has `ok` and `command`, and:

| Result | Other fields |
| --- | --- |
| `hide` | `input`, `output`, `algorithm`, `encrypted`, `gain` (below 1 if the whole file was made quieter, which only `echo`, `spread_spectrum`, and `phase` do), `mp3` (`null` for a lossless file, else `bitrate_kbps`, `level`, `strain` (from 0 to 1), `comfortable` (`false` if the warning about another decoder was shown), and `snr_db` (or `null` if nothing changed)) |
| `reveal` | `file`, `algorithm`, `encrypted`, `upside_down` (`true` if the sound was read upside down), `message` |
| `verify` | `file`, `algorithm`, `encrypted`, `upside_down`, `exact_match`, `percentage`, `expected_length`, `found_length` |
| `inspect` | `file`, `format` (`WAV`, `FLAC`, `AIFF`, `AIFF-C`, or `MP3`), `name_problem` (such as `the name ends in .wav` for a FLAC file, or `null`), `bits`, `channels`, `sample_rate`, `frames`, `seconds`, `cannot_hide` (a reason or `null`), `capacity` (a list of `algorithm`, `plain`, `encrypted`, `always_encrypted` (if it is `true`, `plain` is 0), `at_most` (if it is `true`, the sound decides how much really fits), and `empty_only` (`true` if `plain` is 0 but an empty plain message may still fit, for `echo`, `spread_spectrum`, and `phase`)), `messages` (a list of `algorithm`, `encrypted`, `size`, `problem`, `upside_down`; empty if none was detected), `not_checked` (the algorithms whose messages could not be looked for without NumPy) |
| `compare` | `original`, `encoded`, `first_frame`, `frames`, `total_frames`, `identical`, `quality`, the numbers below, `difference` (`file`, which is absolute, `gain`, and `capped`, or `null`) |
| `explain` | Without a name, like `algorithms`. With one, `key`, `name`, `bits_per_byte`, `explanation`, `samples_per_group`, `needs_passphrase`, `reads_like`, `frames_per_bit`, `letter`, `utf_8`, `file`, `first_frame`, `silent`, `how`, `demo_seed`, `samples`, `groups`, `read_back`, `largest_possible_change`, `strengths`, `weaknesses`. For `echo` also `delays`, `level`, `gain`, `blocks`. For `spread_spectrum` also `level`, `gain`, `blocks`, `chips`, `matches`. For `phase` also `level`, `gain`, `blocks`, `bins` |
| `attack` | See [Output for programs](robustness.md#output-for-programs) |
| `algorithms` | `algorithms`: a list of `key`, `name`, `bits_per_byte`, `explanation`, `samples_per_group`, `needs_passphrase`, `reads_like` (the algorithm that its messages are reported as, or `null`), and `frames_per_bit` (`null` unless whole blocks of sound carry the bits) |
| `--version` | `version` (`command` is `null`) |
| Error | `error`: `type`, `message`, `hint` (or `null`), `exit_code` |

The numbers of `compare` are `snr_db` and `snr_note`, `psnr_db` and `psnr_note`, then `samples`, `changed_samples`, `changed_percentage`, `largest_change`, `largest_change_percentage`, then `first_changed_frame`, `last_changed_frame`, `changed_by_tenth`. `--show` limits them to its names, in the order `snr`, `psnr`, `changes`, `where`. `waveform` needs `--details` or `--show waveform`; it has 80 columns, or `--width`, or fewer for very short audio, whatever the terminal is. Its numbers are shares of the largest possible sample: 0 to 1, and up to almost 2 for the difference. A number that does not exist is `null`, and its note says why: `identical` or `silent_original`. `--play` and `--step` cannot be used with `--json`.

`bits_per_byte` is the number of bits in each group of `samples_per_group` samples. In `explain`, every item of `samples` has `hidden_bits` (of its whole group), `low_byte_before`, `low_byte_after`, `value_before`, `value_after`, `change`, `position` (counted from 0 across all channels), and `group` (from 1). `groups` is empty unless the groups carry a parity (`lsb_parity`). Every item has `group`, `hidden_bits`, `lowest_bits_before`, `lowest_bits_after`, and `changed_sample` (its first changed sample, counted from 1 in the group, or `null`). `demo_seed` is `null` for algorithms without a passphrase. `first_frame` is the earliest frame used.

With `echo`, `samples_per_group` counts the samples of one channel, `samples` and `groups` are empty, and `demo_seed` and `largest_possible_change` are `null`. `read_back` is `null` if the bits that are read are no character. `delays` are the delays for 0 and 1 in frames, `level` is how strong the echo is, and `gain` is below 1 if everything was made quieter. Every item of `blocks` has `block` (from 1), `hidden_bit`, `delay`, `peaks_before` and `peaks_after` (the cepstrum at both delays), and `read_bit`.

With `spread_spectrum` and `phase`, the same fields are empty or `null`. `level` is the strength (`spread_spectrum`) or the margin in degrees (`phase`). Every item of `blocks` has `block`, `hidden_bit`, `score_before` and `score_after` (from -1 to +1, above 0 means 1), and `read_bit`, and with `phase` also `turned` (how many phases turned) and `largest_turn` (in degrees). `chips` are the first 16 chips of the pattern of block 1, `matches` how much the clearest block matches its pattern when it is moved by -20 to 20 frames, and `bins` the first and last frequency that `phase` uses.

`ok` says whether the command finished. If `verify` finds a difference, `ok` is `true`, `exact_match` is `false`, and the exit code is 1. Paths in these fields are as given, except `output` and the file of `difference`, which are absolute, and the inputs `sample` and `sample_long`, which are shown as the paths of the included files. Only `reveal` shows a message; `attack` never does. A passphrase is never shown.

The error types are `usage`, `cancelled`, `interrupted`, `input_ended`, `out_of_memory`, `file`, `file_exists`, `file_not_found`, `invalid_value`, `capacity`, `damaged_message`, `invalid_message`, `missing_library`, `no_message`, `not_encrypted`, `passphrase_required`, `unsafe_output`, `unsuitable_audio`, `unsupported_format`, and `wrong_passphrase`.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Failure, or `verify` found a difference |
| 2 | Wrong usage |
| 130 | Ctrl-C |

A value that is malformed or outside its general range is wrong usage (2): `--bitrate fast`, `--bitrate 100` (no MP3 file has 100 kbps), or `mp3:128.5kbps`. A value that is valid in general but not for this file or algorithm is a failure (1): `--bitrate 64` with `spread_spectrum`, `--bitrate 192` at 22,050 Hz, or `mp3:32kbps`, where the encoder cannot keep the sound in place.

If the output is closed (for example, by a pipe such as `| head`), the code is 1. A wrong command line is explained without repeating its words, because one of them may be a secret.

## Guided mode

`audiosteg` without a command shows a menu to hide, reveal, and verify messages, to inspect and compare files, to explain and list the algorithms, and to damage a copy to see what survives. It asks for everything it needs:

- The arrow keys and Enter choose from a menu. Enter at a text question accepts the default in brackets.
- Back, or the Esc key, returns to the question before.
- Ctrl-C leaves with code 130. Ctrl-D at the main menu leaves like Exit. Ctrl-D at any other question leaves with code 1; at a text question, only if nothing is typed yet.
- An empty message and replacing a file must be confirmed: type `y` and Enter.
- A message that does not fit is refused at once, and only algorithms that can hold it are offered.
- `lsb_keyed` always asks for a passphrase. If no message is detected in a file, Reveal and Verify offer to try a passphrase with each of them (as `reveal -p` does), another file, `lsb_keyed`, or `spread_spectrum` with a passphrase (only where NumPy is installed). Long notes and commands are broken into lines of at most 80 columns. For `spread_spectrum`, the encryption choice says that only the passphrase can then find the message. After a passphrase that finds nothing, try another or go back.
- If a passphrase does not open an `echo` or `phase` message, try another or look for a `lsb_keyed` or `spread_spectrum` message in the same file.
- After `echo`, `spread_spectrum`, or `phase`, Hide asks whether to save the copy losslessly or as MP3, if the sound can be MP3 and `[formats]` is installed, and then for the bitrate, with the usual one first. The `lsb` family is never offered MP3. After MP3 was chosen, a name without an ending gets `.mp3`, and a name with another ending is asked for again. A name typed with `.mp3` after choosing lossless gets the usual bitrate. The first bitrate offered is one like that of an MP3 input, else 192 (the usual) or, where the sample rate cannot have 192, the highest there.
- `echo`, `spread_spectrum`, and `phase` are offered if the file is long enough. If not, the program says that the sound is too short. Without NumPy, its hint in the menus starts with `Needs [signal].`, and choosing it says how to install it.
- Compare asks whether to show three lines, everything, or what you choose. It then offers to play the sounds, if the system has a player.
- After each action, it shows the command that does the same. The message and the passphrase are never part of it. A command is not shown if a file name or another answer has characters that a shell could change.

Spaces around a typed path are removed, and `~` means your home folder. The exit code is 1 if an action failed. The guided mode needs a terminal for stdin, stdout, and stderr; without one, the program shows the help and exits with code 2.

## Moving from the numbered menu

The numbered menu of earlier versions is gone, so scripts that typed its numbers must use the commands:

| Menu | Command |
| --- | --- |
| 1) Encode a message | `audiosteg hide` |
| 2) Decode a message | `audiosteg reveal` |
| 3) Calculate accuracy | `audiosteg verify` |
| `message_encoded.wav` | `INPUT.stego.wav` |

## Audio files

The format of a file is told by its first bytes, not its name, so a FLAC file named `song.wav` is read as FLAC. `inspect` then says so: `Format: 16-bit FLAC (the name ends in .wav)`. The end of the output name chooses the format of a new file. A file of no supported format is refused by what it is, such as `The input is an Ogg file (such as Vorbis or Opus), which is not supported.`

| Format | Read | Written | Needs |
| --- | --- | --- | --- |
| WAV | Uncompressed integer PCM, 8, 16, 24, or 32-bit | Yes | Nothing |
| FLAC | 8, 16, or 24-bit | Yes, up to 24-bit, 8 channels, and 655,350 Hz | `[formats]` |
| AIFF and AIFF-C | Integer PCM, 8, 16, 24, or 32-bit, in either byte order | Yes, as plain AIFF (also for a name that ends in `.aifc`), up to 32,767 channels and 1,073,741,823 Hz | `[formats]` |
| MP3 | Yes, decoded to 16-bit | By `hide` with `echo`, `spread_spectrum`, or `phase`, at a constant bitrate, after the message is read back; mono or stereo at 8,000 to 48,000 Hz | `[formats]` |

- WAV: the limit for encoding is 1 GiB. Streamed files with no stated audio size and files with padded samples are not supported. A truncated file (shorter than its header says) cannot be used for encoding; it can still be decoded if the whole message is there. Some PCM files use the "extensible" WAV header. Python 3.11 cannot read that header; Python 3.12 and newer can.
- FLAC and AIFF keep every sample exactly, so every algorithm works on them and a message survives being saved and read again. A sound that the chosen format cannot hold, such as a 32-bit sound or one with 9 channels as FLAC, is refused before the program asks for the message. Use `.wav` or `.aiff`.
- An AIFF file with two COMM chunks, or a sample rate that is not a usable number (below 1 Hz, 2³⁰ Hz or more, infinite), is refused rather than read with a guessed rate. A FLAC file that does not state its length (a streamed file) is refused too.
- An MP3 file may start with a tag (ID3). A WAV or AIFF file behind such a tag is refused.
- MP3 is lossy: it throws away details that ears do not notice. That wipes out a message of the `lsb` family, which lives in exactly such details, so it is never saved as MP3. Messages of `echo`, `spread_spectrum`, and `phase` live in the sound itself: `hide` saves them as MP3 only after reading them back from the MP3 bytes (see [MP3 output](#mp3-output)), and `attack --with mp3` measures how they survive. An MP3 file can be the cover: it is decoded to 16-bit samples, and the copy is a WAV file with the same sample rate and channels, or an MP3 file with `echo`, `spread_spectrum`, or `phase`. Decoders differ by at most 1 step, in some samples: on a 192 kbps file of `sample_long` (1.7 million samples), ffmpeg in about 1,000 samples, the mpg123 program in about 680, and macOS (AudioToolbox) in 2.6%, about 1 in 40. So two computers can make slightly different copies of the same MP3 file; messages in WAV copies still read back exactly. ffmpeg, the mpg123 program, and macOS keep the alignment of files that `hide` made and read their messages.
- Floating point samples, μ-law, A-law, and other compressed kinds of WAV or AIFF are not supported.
- The limit of 1 GiB holds for every file. A FLAC or MP3 file may hold at most 512 MiB of decoded sound, which is about 50 minutes of CD audio or 30 minutes of 48 kHz 24-bit stereo, and an AIFF file 1 GiB. The length is checked before anything is decoded, and again while an MP3 file is decoded, as MP3 files often only estimate it. A decoded file takes about as much memory as its decoded sound.
- Only the sound is copied. Tags and other metadata, such as a title or cover art, are not copied to the new file.
- Without `[formats]`, a FLAC, AIFF, or MP3 file is refused with `FLAC files need an optional library (soundfile). To install it, run: pip install ".[formats]"`. So is a FLAC, AIFF, or MP3 output, before the message is asked for, as such a file could not be read back. WAV files still work.
