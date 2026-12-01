"""Damage a sound on purpose, in the ways that files are often changed, to see which messages survive."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from audiosteg.core import mpeg_file
from audiosteg.core.audio_format import MP3, check_writable
from audiosteg.core.signal_algorithm import load_numpy
from audiosteg.core.signal_samples import largest_number, sample_bytes, to_numbers, to_stored
from audiosteg.core.wav_io import AudioData
from audiosteg.errors import UnsuitableAudioError, UnsupportedFormatError

if TYPE_CHECKING:
    from audiosteg.core.signal_algorithm import Numbers

DEFAULT_SEED = 7
FILTER_ORDER = 4
FILTER_RINGING = 50
RESAMPLE_LIMIT = 4
ECHO_LEVEL = 0.3
REVERB_MIX = 0.25
REVERB_DECAY = 6.9
UNITS = {
    "dB": {"dB": 1.0},
    "Hz": {"Hz": 1.0, "kHz": 1000.0},
    "s": {"s": 1.0, "ms": 0.001},
    "ms": {"ms": 1.0, "s": 1000.0},
    "%": {"%": 1.0},
    "bits": {"bits": 1.0},
    "kbps": {"kbps": 1.0},
}
MP3_LOWEST = 32
MP3_WIDTH = 2
VALUE = re.compile(r"(?P<number>[+-]?\d+(?:\.\d+)?)\s*(?P<unit>[a-zA-Z%]*)", re.ASCII)
EXAMPLES = {"resample": "resample:22050Hz"}


class Change:
    """What an attack works on: the samples as numbers, one column per channel, and how they are stored."""

    def __init__(self, numbers: Numbers, frame_rate: int, sample_width: int, seed: int) -> None:
        """Keep the sound."""
        self.numbers = numbers
        self.frame_rate = frame_rate
        self.sample_width = sample_width
        self.seed = seed

    @property
    def full_scale(self) -> int:
        """Return the size of the loudest sample."""
        return largest_number(self.sample_width) + 1

    def frames(self, seconds: float) -> int:
        """Return how many frames last this long."""
        return round(seconds * self.frame_rate)


@dataclass(frozen=True)
class Attack:
    """
    One way to damage a sound.

    :param name: The word on the command line
    :param unit: The unit of its value, or "" if it takes none
    :param default: The value without one, or None to choose it from the sound
    :param lowest: The smallest value
    :param highest: The largest value
    :param explanation: One line that says what it does
    :param why: One line that says which messages survive it, and why
    :param change: Function that returns the damaged numbers
    :param signed: Whether its value is written with a sign, because both signs mean something
    """

    name: str
    unit: str
    default: float | None
    lowest: float
    highest: float
    explanation: str
    why: str
    change: Callable[[Change, float], Numbers]
    signed: bool = False


@dataclass(frozen=True)
class Spell:
    """An attack and its value."""

    attack: Attack
    value: float | None

    @property
    def label(self) -> str:
        """Return the spell as it is written on the command line."""
        if self.value is None:
            return self.attack.name
        number = f"{self.value:+g}" if self.attack.signed else f"{self.value:g}"
        unit = "" if self.attack.unit == "bits" else self.attack.unit
        return f"{self.attack.name}:{number}{unit}"


def noise(change: Change, snr: float) -> Numbers:
    """Add random noise that is this many decibels quieter than the sound."""
    np = load_numpy()
    power = float(np.mean(change.numbers**2)) if change.numbers.size else 0.0
    spread = (power / 10 ** (snr / 10)) ** 0.5
    added: Numbers = np.random.default_rng(change.seed).normal(0, spread, change.numbers.shape)
    return change.numbers + added


def gain(change: Change, decibels: float) -> Numbers:
    """Make the sound louder or quieter. Samples that would be too loud stay at the loudest."""
    return change.numbers * 10 ** (decibels / 20)


def keep_bits(change: Change, bits: float) -> Numbers:
    """Keep only the highest bits of every sample, as in a file with fewer bits."""
    np = load_numpy()
    stored_bits = 8 * change.sample_width
    if bits >= stored_bits:
        raise UnsuitableAudioError(
            f"These samples have {stored_bits} bits, so keeping {bits:g} would change nothing. "
            f"Choose fewer than {stored_bits}."
        )
    step = 2 ** (stored_bits - int(bits))
    kept: Numbers = np.rint(change.numbers / step) * step
    return kept


def stretch(numbers: Numbers, frames: int) -> Numbers:
    """Change how many frames a sound has without changing how it sounds, by keeping its frequencies."""
    np = load_numpy()
    spectrum = np.fft.rfft(numbers, axis=0)
    kept = frames // 2 + 1
    resized = np.zeros((kept, numbers.shape[1]), dtype=complex)
    shared = min(kept, spectrum.shape[0])
    resized[:shared] = spectrum[:shared]
    stretched: Numbers = np.fft.irfft(resized, frames, axis=0) * frames / len(numbers)
    return stretched


def resample(change: Change, rate: float) -> Numbers:
    """
    Convert the sound to another frame rate, store it, and convert it back, as a brick-wall resampler.

    Up to a second of the sound is mirrored at both ends first, so that its end does not wrap around into
    its start. The rate may be at most four times the rate of the sound, which keeps the memory it needs
    bounded.
    """
    np = load_numpy()
    if rate == change.frame_rate:
        raise UnsuitableAudioError(
            f"The sound is already at {change.frame_rate:,} Hz, so converting to it would change nothing."
        )
    if rate > RESAMPLE_LIMIT * change.frame_rate:
        raise UnsuitableAudioError(
            f"resample can go up to {RESAMPLE_LIMIT} times the rate of the sound, "
            f"{RESAMPLE_LIMIT * change.frame_rate:,} Hz here."
        )
    frames = len(change.numbers)
    if frames == 0:
        return change.numbers
    pad = min(frames, change.frame_rate)
    padded = np.concatenate([change.numbers[pad - 1 :: -1], change.numbers, change.numbers[: -pad - 1 : -1]])
    middle = max(round(len(padded) * rate / change.frame_rate), 1)
    limit = largest_number(change.sample_width)
    stored = np.clip(np.rint(stretch(padded, middle)), -limit - 1, limit)
    back: Numbers = stretch(stored, len(padded))[pad : pad + frames]
    return back


def cut_start(change: Change, seconds: float) -> Numbers:
    """Remove the start of the sound."""
    return change.numbers[check_cut(change, seconds) :]


def cut_end(change: Change, seconds: float) -> Numbers:
    """Remove the end of the sound."""
    return change.numbers[: len(change.numbers) - check_cut(change, seconds)]


def check_cut(change: Change, seconds: float) -> int:
    """Return how many frames a cut removes, and refuse to remove all of them."""
    frames = change.frames(seconds)
    if frames >= len(change.numbers):
        raise UnsuitableAudioError("The cut is as long as the sound, so nothing would be left.")
    return frames


def shift(change: Change, milliseconds: float) -> Numbers:
    """Put silence before the sound, so that everything starts later."""
    np = load_numpy()
    silence = np.zeros((change.frames(milliseconds / 1000), change.numbers.shape[1]))
    shifted: Numbers = np.concatenate([silence, change.numbers])
    return shifted


def filter_sound(change: Change, cutoff: float, high: bool) -> Numbers:
    """
    Weaken low or high frequencies with a causal fourth-order Butterworth filter, as hardware would.

    The filter is the analog one moved to these samples by the bilinear transform. Its frequency response
    is applied with zero padding long enough for its impulse response to die out, which gives the same
    result as running the recursive filter sample by sample.
    """
    np = load_numpy()
    rate = change.frame_rate
    if cutoff >= rate / 2:
        raise UnsuitableAudioError(
            f"At {rate:,} Hz, a sound has no frequencies above {rate // 2:,} Hz, "
            "so the frequency must be lower."
        )
    frames = len(change.numbers)
    ringing = round(FILTER_RINGING * rate / cutoff)
    size = 1 << max(frames + ringing - 1, 1).bit_length()
    angles = 2 * np.pi * np.fft.rfftfreq(size)
    analog = 2j * rate * np.tan(np.minimum(angles, np.pi * (1 - 1e-9)) / 2)
    edge = 2 * rate * np.tan(np.pi * cutoff / rate)
    poles = np.exp(1j * np.pi * (2 * np.arange(1, FILTER_ORDER + 1) + FILTER_ORDER - 1) / (2 * FILTER_ORDER))
    scaled = edge / np.where(analog == 0, 1, analog) if high else analog / edge
    response = 1 / np.prod(scaled[:, None] - poles[None, :], axis=1)
    if high:
        response[0] = 0
    spectrum = np.fft.rfft(change.numbers, size, axis=0) * response[:, None]
    filtered: Numbers = np.fft.irfft(spectrum, size, axis=0)[:frames]
    return filtered


def low_pass(change: Change, cutoff: float) -> Numbers:
    """Keep the frequencies below the cutoff."""
    return filter_sound(change, cutoff, high=False)


def high_pass(change: Change, cutoff: float) -> Numbers:
    """Keep the frequencies above the cutoff."""
    return filter_sound(change, cutoff, high=True)


def echo(change: Change, milliseconds: float) -> Numbers:
    """Add one quieter copy of the sound, this much later."""
    delay = change.frames(milliseconds / 1000)
    echoed = change.numbers.copy()
    if 0 < delay < len(echoed):
        echoed[delay:] += ECHO_LEVEL * change.numbers[:-delay]
    return echoed


def reverb(change: Change, seconds: float) -> Numbers:
    """Add many random echoes that fade away over this time, like a room."""
    np = load_numpy()
    length = max(change.frames(seconds), 1)
    rng = np.random.default_rng(change.seed)
    response = rng.normal(size=length) * np.exp(-REVERB_DECAY * np.arange(length) / length)
    response *= REVERB_MIX / np.sqrt(np.sum(response**2))
    response[0] = 1.0
    frames = len(change.numbers)
    size = 1 << max(frames + length - 1, 1).bit_length()
    spectrum = np.fft.rfft(change.numbers, size, axis=0) * np.fft.rfft(response, size)[:, None]
    reverberant: Numbers = np.fft.irfft(spectrum, size, axis=0)[:frames]
    return reverberant


def invert(change: Change, _: float) -> Numbers:
    """Turn the sound upside down. It sounds the same."""
    return -change.numbers


def dc_offset(change: Change, percent: float) -> Numbers:
    """Add the same number to every sample, a share of the loudest sample."""
    return change.numbers + round(change.full_scale * percent / 100)


def mp3(change: Change, kbps: float) -> Numbers:
    """
    Save the sound as an MP3 file at a constant bitrate, and read it back as 16-bit samples.

    A sound that no MP3 file can hold is refused with a note, because no other value would help.
    """
    channels, rate = change.numbers.shape[1], change.frame_rate
    try:
        check_writable(MP3, change.sample_width, channels, rate)
    except UnsupportedFormatError as error:
        refusal = UnsuitableAudioError(str(error))
        refusal.add_note("The mp3 attack cannot be used on this file.")
        raise refusal from error
    stored = to_stored(change.numbers, change.sample_width)
    audio = AudioData(channels, change.sample_width, rate, bytearray(stored.tobytes()))
    try:
        mpeg_file.check_bitrate(int(kbps), rate, MP3_LOWEST)
        decoded = mpeg_file.round_trip(audio, int(kbps), MP3_LOWEST)[1]
    except UnsupportedFormatError as error:
        raise UnsuitableAudioError(str(error)) from error
    numbers = to_numbers(sample_bytes(decoded.frames, decoded.channels, MP3_WIDTH))
    scaled: Numbers = numbers * 2.0 ** (8 * (change.sample_width - MP3_WIDTH))
    return scaled


def mono(change: Change, _: float) -> Numbers:
    """Mix all channels into one."""
    mixed: Numbers = change.numbers.mean(axis=1, keepdims=True)
    return mixed


ATTACKS = {
    attack.name: attack
    for attack in (
        Attack(
            "noise",
            "dB",
            30,
            -20,
            120,
            "Add hiss this many dB below the average power of the file.",
            "Noise changes the lowest bits at random, so every lsb message is lost. echo and spread_spectrum "
            "spread each bit over 1,024 frames and phase over 256, so faint noise averages away.",
            noise,
        ),
        Attack(
            "gain",
            "dB",
            -6,
            -60,
            60,
            "Louder (+) or quieter (-). Too loud is cut off (clipping).",
            "A new volume rewrites the lowest bit of nearly every sample, so lsb messages are lost. The "
            "sound methods read a pattern, not a level, so louder or quieter rarely matters to them.",
            gain,
            signed=True,
        ),
        Attack(
            "bits",
            "bits",
            8,
            1,
            31,
            "Round each sample to this many bits (no dither; peaks may clip).",
            "Fewer bits set the lowest bits to zero, so lsb messages are lost. The sound methods survive "
            "until the rounding is as loud as their own change.",
            keep_bits,
        ),
        Attack(
            "resample",
            "Hz",
            None,
            1000,
            384_000,
            "Convert to another frame rate and back (default: half the rate).",
            "Every sample is rounded on the way, so lsb is lost or, through a higher rate, found damaged. A "
            "higher rate keeps every frequency, so the sound methods survive it. Half the rate drops the "
            "top half: phase uses only 2.8 to 5.3 kHz and keeps it, spread_spectrum usually reads the "
            "bottom half of its pattern, and echo hiding was lost on every sound measured.",
            resample,
        ),
        Attack(
            "cut_start",
            "s",
            0.5,
            0,
            86_400,
            "Remove the start.",
            "No algorithm searches for where its message starts, so a cut at the start almost always loses "
            "the message. echo hiding may survive a cut much shorter than its 1,024-frame blocks, because "
            "reading an echo needs only most of each block.",
            cut_start,
        ),
        Attack(
            "cut_end",
            "s",
            0.5,
            0,
            86_400,
            "Remove the end.",
            "Messages start at the beginning, so a short one survives a cut at the end. That is luck, not "
            "strength: lsb_keyed scatters its bits over the whole file and is lost.",
            cut_end,
        ),
        Attack(
            "shift",
            "ms",
            10,
            0,
            60_000,
            "Put silence before the sound, so everything starts later.",
            "Nothing searches for where its message starts, so a shift almost always loses the message. echo "
            "hiding may survive a shift much shorter than its 1,024-frame blocks, because reading an echo "
            "needs only most of each block.",
            shift,
        ),
        Attack(
            "low_pass",
            "Hz",
            4000,
            20,
            200_000,
            "Weaken the frequencies above this one, like an old telephone.",
            "A real filter delays and turns each frequency a little, which acts like a tiny shift, so "
            "spread_spectrum and phase read their patterns in the wrong place and are lost, even at 8 kHz. "
            "echo hiding sometimes survives. lsb is lost to any change of every sample.",
            low_pass,
        ),
        Attack(
            "high_pass",
            "Hz",
            200,
            20,
            200_000,
            "Weaken the frequencies below this one, like a small speaker.",
            "It changes every sample, so lsb is lost. Far above the cutoff the delay is tiny, so echo and "
            "spread_spectrum usually survive; phase is often damaged or lost by the small turn that is left.",
            high_pass,
        ),
        Attack(
            "echo",
            "ms",
            80,
            1,
            10_000,
            f"Add one copy of the sound at {ECHO_LEVEL:.0%} of its level, this much later.",
            "lsb survives only because a short message ends before the first echo arrives. echo hiding "
            "reads echoes, so an added one can confuse it.",
            echo,
        ),
        Attack(
            "reverb",
            "s",
            0.4,
            0.001,
            10,
            "Add many random echoes that fade away, like a room.",
            "Reverb changes every sample from the start, so lsb is lost. The sound methods usually survive "
            "a small room.",
            reverb,
        ),
        Attack(
            "invert",
            "",
            None,
            0,
            0,
            "Turn the sound upside down. Ears cannot hear it; compare can.",
            "-x has the same lowest bit as x, so lsb, lsb_matching, and lsb_parity survive (only the "
            "lowest sample, which has no opposite, changes its bit). spread_spectrum and phase read every "
            "bit flipped, find nothing, and then read the sound the other way round.",
            invert,
        ),
        Attack(
            "dc",
            "%",
            1,
            -100,
            100,
            "Add this share of the loudest sample to every sample.",
            "Adding a number keeps every bit below its lowest 1 bit. 1% is 328 for 16-bit sound, so lsb and "
            "lsb_2 survive but lsb_4 is lost; 1 for 8-bit sound, so lsb is lost; 83,886 for 24-bit sound, "
            "so lsb survives but lsb_2 is lost. The sound methods ignore a constant.",
            dc_offset,
            signed=True,
        ),
        Attack(
            "mono",
            "",
            None,
            0,
            0,
            "Mix the channels of a stereo sound into one.",
            "lsb reads the channels in turn, so a file with fewer channels loses it.",
            mono,
        ),
        Attack(
            "mp3",
            "kbps",
            128,
            MP3_LOWEST,
            320,
            "Save as MP3 at this constant bitrate (CBR) and read it back.",
            "MP3 rebuilds every sample from rounded frequencies, so the lowest bits come out at random and "
            "no lsb message is ever read (in 8-bit sound few bits change, but it is found damaged). "
            "phase survived every sound measured, down to 64 kbps. "
            "spread_spectrum survived nearly every sound from 96 kbps, and echo hiding only some sounds. "
            "Below about 56 kbps the encoder cannot write the tag that keeps the sound in place, and those "
            "bitrates are refused.",
            mp3,
        ),
    )
}


def unit_scale(attack: Attack, unit: str) -> float:
    """Return what a value in this unit is multiplied by to be in the unit of the attack."""
    if not unit:
        return 1.0
    scales = {name.lower(): scale for name, scale in UNITS[attack.unit].items()}
    if unit.lower() not in scales:
        raise ValueError(f"{attack.name} takes a value in {' or '.join(UNITS[attack.unit])}.")
    return scales[unit.lower()]


def example(attack: Attack) -> str:
    """Return the attack with its default value, as it is written on the command line."""
    return EXAMPLES.get(attack.name) or Spell(attack, attack.default).label


def parse_spell(text: str) -> Spell:
    """Read an attack and its value, such as noise:30dB, or an attack alone for its default value."""
    name, colon, written = text.strip().partition(":")
    attack = ATTACKS.get(name.strip().lower())
    if attack is None:
        similar = difflib.get_close_matches(name.strip().lower(), ATTACKS, n=1)
        guess = f" Did you mean {similar[0]}?" if similar else ""
        raise ValueError(f"Unknown attack.{guess} Choose from: {', '.join(ATTACKS)}. Example: noise:30dB")
    if not colon:
        return Spell(attack, attack.default)
    if not attack.unit:
        raise ValueError(f"{attack.name} takes no value.")
    found = VALUE.fullmatch(written.strip())
    if found is None:
        raise ValueError(f"{attack.name} needs a number, such as {example(attack)}.")
    value = float(found["number"]) * unit_scale(attack, found["unit"])
    if attack.unit in ("bits", "kbps") and value != int(value):
        raise ValueError(f"{attack.name} needs a whole number, such as {example(attack)}.")
    if (
        attack.unit == "kbps"
        and attack.lowest <= value <= attack.highest
        and value not in mpeg_file.EVERY_BITRATE
    ):
        usable = [kbps for kbps in mpeg_file.EVERY_BITRATE if kbps >= attack.lowest]
        raise ValueError(
            f"{attack.name} takes a bitrate of MP3 files: {mpeg_file.list_numbers(usable)} kbps."
        )
    if not attack.lowest <= value <= attack.highest:
        unit = "" if attack.unit == "bits" else f" {attack.unit}"
        raise ValueError(f"{attack.name} takes a value from {attack.lowest:g} to {attack.highest:g}{unit}.")
    return Spell(attack, value)


def damage(audio: AudioData, spells: list[Spell], seed: int = DEFAULT_SEED) -> AudioData:
    """Apply attacks in their order, each to the stored result of the one before."""
    np = load_numpy()
    numbers = to_numbers(sample_bytes(audio.frames, audio.channels, audio.sample_width))
    limit = largest_number(audio.sample_width)
    for position, spell in enumerate(spells):
        value = spell.value if spell.value is not None else audio.frame_rate // 2
        change = Change(numbers, audio.frame_rate, audio.sample_width, seed + position)
        numbers = np.clip(np.rint(spell.attack.change(change, value)), -limit - 1, limit)
    stored = to_stored(numbers, audio.sample_width)
    return AudioData(numbers.shape[1], audio.sample_width, audio.frame_rate, bytearray(stored.tobytes()))
