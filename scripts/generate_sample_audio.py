"""Generate the two original tunes in src/audiosteg/data.

Every calculation uses whole numbers, so the files are identical on every computer.
"""

from __future__ import annotations

import wave
from array import array
from collections.abc import Iterator
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent.parent / "src" / "audiosteg" / "data"
OUTPUT_PATH = DATA_PATH / "sample.wav"
LONG_OUTPUT_PATH = DATA_PATH / "sample_long.wav"
SAMPLE_RATE = 22050
STEP_SAMPLES = 2950
FADE_SAMPLES = 180
HALF_CYCLE = 1 << 15
CYCLE = HALF_CYCLE * 2

MELODY_MILLIHERTZ = [
    440000, 659255, 587330, 493883, 739989, 659255, 880000, 554365,
    587330, 440000, 739989, 493883, 659255, 554365, 493883, 440000,
    659255, 440000, 739989, 880000, 587330, 659255, 493883, 739989,
    554365, 659255, 440000, 587330, 493883, 554365, 440000, 440000,
]  # fmt: skip
BASS_MILLIHERTZ = [110000, 146832, 123471, 92499, 110000, 164814, 123471, 110000]

LONG_RATE = 44100
LONG_STEP = 13230
RING_STEPS = 3
BRUSH_SAMPLES = 1323
LOWEST_PERIOD = 168
SEMITONE = (10595, 10000)
LONG_MELODY = [
    4, 7, 9, 12, 11, 7, 9, 4, 2, 5, 9, 11, 7, 9, 5, 2,
    0, 4, 7, 11, 9, 7, 4, 5, 2, 7, 11, 14, 12, 11, 7, 9,
    9, 12, 16, 14, 12, 9, 11, 7, 5, 9, 12, 11, 9, 5, 7, 4,
    2, 4, 7, 9, 11, 14, 12, 9, 7, 5, 4, 2, 7, 4, 2, 0,
    4, 7, 9, 12, 14, 12, 9, 7, 5, 9, 11, 14, 12, 9, 7, 5,
    0, 7, 4, 9, 7, 12, 11, 7, 2, 5, 7, 11, 9, 7, 5, 4,
    9, 7, 12, 9, 14, 12, 16, 12, 5, 7, 9, 12, 11, 9, 7, 5,
    4, 5, 7, 11, 9, 7, 4, 2, 0, 4, 7, 12, 16, 12, 7, 0,
]  # fmt: skip
LONG_BASS = [0, 5, 0, 7, 9, 5, 2, 7, 0, 5, 0, 7, 9, 5, 7, 0]


def sine(phase: int) -> int:
    """Approximate a sine wave (Bhaskara's formula), from -10000 to 10000."""
    position = phase % CYCLE
    x = position % HALF_CYCLE
    product = x * (HALF_CYCLE - x)
    value = 10000 * 16 * product // (5 * HALF_CYCLE * HALF_CYCLE - 4 * product)
    return value if position < HALF_CYCLE else -value


def tone(millihertz: int, sample: int) -> int:
    """Return one sample of a soft tone with one overtone."""
    phase = millihertz * sample * CYCLE // (SAMPLE_RATE * 1000)
    return (sine(phase) * 3 + sine(phase * 2)) // 4


def envelope(sample: int, length: int) -> int:
    """Fade a note in and let it decay, from 0 to 1000."""
    remaining = length - sample
    attack = min(sample, FADE_SAMPLES) * 1000 // FADE_SAMPLES
    release = min(remaining, FADE_SAMPLES) * 1000 // FADE_SAMPLES
    decay = 300 + 700 * remaining // length
    return attack * release * decay // 1_000_000


def note(millihertz: int, sample: int, length: int) -> int:
    """Return one sample of a note with its envelope applied."""
    return tone(millihertz, sample) * envelope(sample, length) // 1000


def generate_samples() -> array[int]:
    """Create interleaved left and right samples."""
    samples = array("h")
    bass_length = STEP_SAMPLES * 4
    for index in range(STEP_SAMPLES * len(MELODY_MILLIHERTZ)):
        step, offset = divmod(index, STEP_SAMPLES)
        bass_step, bass_offset = divmod(index, bass_length)
        melody = note(MELODY_MILLIHERTZ[step], offset, STEP_SAMPLES)
        bass = note(BASS_MILLIHERTZ[bass_step], bass_offset, bass_length)
        pan = 35 + 10 * (step % 4)
        samples.append((melody * (100 - pan) + bass * 60) // 70)
        samples.append((melody * pan + bass * 60) // 70)
    return samples


def noise(seed: int) -> Iterator[int]:
    """Yield numbers from -32768 to 32767 that look random, always the same ones for a seed."""
    state = seed
    while True:
        state = (state * 1103515245 + 12345) % (1 << 31)
        yield (state >> 15) - HALF_CYCLE


def pluck(period: int, length: int, random: Iterator[int], decay: int) -> Iterator[int]:
    """Yield a plucked string: noise that goes round and round, and gets softer each time."""
    string = [next(random) // 2 for _ in range(period)]
    for sample in range(length):
        position = sample % period
        value = string[position]
        string[position] = ((value + string[(position + 1) % period]) * decay + 1000) // 2000
        yield value * min(length - sample, FADE_SAMPLES) // FADE_SAMPLES


def period_of(semitones: int) -> int:
    """Return how many samples one swing of a string takes, some semitones above the lowest note."""
    period: int = LOWEST_PERIOD * SEMITONE[1] ** semitones // SEMITONE[0] ** semitones
    return period


def add_note(samples: list[int], start: int, notes: Iterator[int], percent: int) -> None:
    """Add a note to the samples, up to their end."""
    for index, value in zip(range(start, len(samples)), notes, strict=False):
        samples[index] += value * percent // 100


def generate_long_samples() -> array[int]:
    """Create the samples of plucked strings and soft brushes."""
    samples = [0] * (LONG_STEP * len(LONG_MELODY))
    random = noise(7)
    for step, semitones in enumerate(LONG_MELODY):
        start = step * LONG_STEP
        add_note(
            samples,
            start,
            pluck(period_of(semitones), min(RING_STEPS * LONG_STEP, len(samples) - start), random, 998),
            55,
        )
        if step % 8 == 0:
            bass = 2 * period_of(LONG_BASS[step // 8])
            add_note(samples, start, pluck(bass, 8 * LONG_STEP, random, 999), 55)
        for half in range(2):
            brush = start + half * LONG_STEP // 2
            for index in range(LONG_STEP // 2):
                fade = min(index, 100) * BRUSH_SAMPLES * 10 // (BRUSH_SAMPLES + index)
                samples[brush + index] += next(random) * fade // 25000 // (1 + half)
    return array("h", [max(min(value, 32767), -32768) for value in samples])


def write(path: Path, channels: int, rate: int, samples: array[int]) -> None:
    """Write a tune as 16-bit PCM."""
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(samples.tobytes())
    print(f"Wrote {path}")


def main() -> None:
    """Write both tunes."""
    write(OUTPUT_PATH, 2, SAMPLE_RATE, generate_samples())
    write(LONG_OUTPUT_PATH, 1, LONG_RATE, generate_long_samples())


if __name__ == "__main__":
    main()
