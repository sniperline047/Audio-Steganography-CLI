"""Save a sound as an MP3 file at a constant bitrate, and read those bytes back as a reader would."""

from __future__ import annotations

import io
import os
from functools import cache

from audiosteg.core.audio_format import ID3_HEADER_SIZE, MP3, MP3_RATES, detect_format, id3_size
from audiosteg.core.wav_io import MAX_DECODED_SIZE, AudioData, measure_input
from audiosteg.errors import UnsupportedFormatError

DEFAULT_BITRATE = 192
LOWEST_BITRATE = 96
PHASE_LOWEST_BITRATE = 64
BLOCK_FRAMES = 1 << 16
FULL_SCALE = 2.0**31
PROBE_FRAMES = 4096
ROUNDING = 1.05
MPEG1_LEVELS = {
    320: 0.05,
    256: 0.2,
    224: 0.33,
    192: 0.45,
    160: 0.55,
    128: 0.65,
    112: 0.72,
    96: 0.78,
    80: 0.83,
    64: 0.88,
    56: 0.91,
    48: 0.94,
    40: 0.97,
    32: 0.99,
}
MPEG2_LEVELS = {
    160: 0.02,
    144: 0.1,
    128: 0.2,
    112: 0.31,
    96: 0.42,
    80: 0.52,
    64: 0.62,
    56: 0.68,
    48: 0.73,
    40: 0.78,
    32: 0.84,
    24: 0.9,
    16: 0.94,
    8: 0.98,
}
MPEG25_LEVELS = {64: 0.03, 56: 0.13, 48: 0.27, 40: 0.41, 32: 0.56, 24: 0.7, 16: 0.84, 8: 0.96}
EVERY_BITRATE = tuple(sorted({*MPEG1_LEVELS, *MPEG2_LEVELS, *MPEG25_LEVELS}))


def compression_levels(frame_rate: int) -> dict[int, float]:
    """
    Return the bitrates of MP3 files at a sample rate, each with the compression level that gives it.

    libsndfile turns a compression level into a constant bitrate. These levels sit in the middle of the
    range of levels that give each bitrate, as measured with libsndfile 1.2.2.
    """
    if frame_rate >= 32_000:
        return MPEG1_LEVELS
    if frame_rate >= 16_000:
        return MPEG2_LEVELS
    return MPEG25_LEVELS


def allowed_bitrates(frame_rate: int, lowest: int = 0) -> list[int]:
    """Return the bitrates of MP3 files at a sample rate, from the lowest that is allowed, rising."""
    return sorted(kbps for kbps in compression_levels(frame_rate) if kbps >= lowest)


def measured_bitrate(path: str) -> float | None:
    """
    Return the average bitrate of an MP3 file in kbps, without a tag at its start, or None for other files.

    It is measured from the size of the file and the length of its sound, so it works for variable bitrates
    too.
    """
    if detect_format(path) != MP3:
        return None
    with open(path, "rb") as source:
        head = source.read(ID3_HEADER_SIZE)
    size = measure_input(path)
    seconds = size.samples / size.channels / size.frame_rate
    if not seconds:
        return None
    return (os.path.getsize(path) - id3_size(head)) * 8 / seconds / 1000


def bitrate_like(kbps: float, frame_rate: int, lowest: int = 0) -> int:
    """
    Return the lowest allowed bitrate at or above a measured one, or the highest allowed one.

    A measured bitrate counts the tag frame and the padding of the encoder too, so it may be up to 5% above
    the bitrate of the file.
    """
    usable = allowed_bitrates(frame_rate, lowest)
    return next((rate for rate in usable if rate * ROUNDING >= kbps), usable[-1])


def default_bitrate(frame_rate: int) -> int:
    """Return the usual bitrate, or the highest one if a sample rate cannot have it."""
    return max(kbps for kbps in compression_levels(frame_rate) if kbps <= DEFAULT_BITRATE)


def list_numbers(numbers: list[int]) -> str:
    """Return numbers in words, such as 96, 112, and 128."""
    words = [f"{number:,}" for number in numbers]
    if len(words) < 3:
        return " and ".join(words)
    return f"{', '.join(words[:-1])}, and {words[-1]}"


def check_bitrate(kbps: int, frame_rate: int, lowest: int = 0, who: str = "MP3 files") -> None:
    """
    Refuse a bitrate that an MP3 file at this sample rate cannot have, or that is lower than allowed.

    :param who: What is saved, for the message, such as "phase"
    """
    if frame_rate not in MP3_RATES:
        raise UnsupportedFormatError(f"MP3 files cannot have a sample rate of {frame_rate:,} Hz.")
    usable = allowed_bitrates(frame_rate, lowest)
    if not usable:
        refusal = UnsupportedFormatError(
            f"At {frame_rate:,} Hz, MP3 files have at most {max(compression_levels(frame_rate))} kbps, "
            f"and {who} needs at least {lowest} kbps."
        )
        if lowest > PHASE_LOWEST_BITRATE:
            refusal.add_note(
                f"Hide with phase, which can be saved at {PHASE_LOWEST_BITRATE} kbps, or choose an output "
                "name that ends in .wav, .flac, or .aiff."
            )
        raise refusal
    if kbps not in usable:
        refusal = UnsupportedFormatError(
            f"At {frame_rate:,} Hz, {who} can be saved at {list_numbers(usable)} kbps, not {kbps:,}."
        )
        if kbps < lowest and lowest > PHASE_LOWEST_BITRATE:
            refusal.add_note(
                f"Choose {lowest} kbps or more, or hide with phase, which can be saved at "
                f"{PHASE_LOWEST_BITRATE} kbps."
            )
        raise refusal


def encode(audio: AudioData, kbps: int) -> bytes:
    """
    Return the bytes of an MP3 file of a sound, at a constant bitrate.

    The samples are given as floating point numbers, because libsndfile turns 16-bit stereo samples into
    a garbled MP3 file.
    """
    from audiosteg.core.other_formats import from_wav_bytes, load_soundfile

    soundfile = load_soundfile(MP3.name)
    check_bitrate(kbps, audio.frame_rate)
    frame_size = audio.channels * audio.sample_width
    block = BLOCK_FRAMES * frame_size
    buffer = io.BytesIO()
    try:
        with (
            soundfile.SoundFile(
                buffer,
                "w",
                audio.frame_rate,
                audio.channels,
                "MPEG_LAYER_III",
                format="MP3",
                compression_level=compression_levels(audio.frame_rate)[kbps],
                bitrate_mode="CONSTANT",
            ) as target,
            memoryview(audio.frames) as view,
        ):
            for start in range(0, len(audio.frames) // frame_size * frame_size, block):
                values = from_wav_bytes(view[start : start + block], audio.sample_width)
                target.write(values.reshape(-1, audio.channels) / FULL_SCALE)
    except soundfile.LibsndfileError as error:
        raise UnsupportedFormatError(f"The MP3 file could not be written: {error.error_string}") from error
    return buffer.getvalue()


def decode(data: bytes) -> AudioData:
    """Read the bytes of an MP3 file from start to end, as the commands read a saved one."""
    from audiosteg.core.other_formats import decode as decode_sound

    info, frames = decode_sound(io.BytesIO(data), MP3, MAX_DECODED_SIZE)
    return AudioData(info.channels, info.sample_width, info.frame_rate, frames)


@cache
def keeps_place(frame_rate: int, channels: int, kbps: int) -> bool:
    """
    Say whether the encoder writes the gapless tag (LAME) at this bitrate, so a decoded sound stays in place.

    At low bitrates, the first frame is too small for the tag. The sound then comes back with the delay of
    the encoder in front of it and padding behind it. Short silence shows it as well as any sound.
    """
    silence = AudioData(channels, 2, frame_rate, bytearray(PROBE_FRAMES * channels * 2))
    return len(decode(encode(silence, kbps)).frames) == len(silence.frames)


def lowest_in_place(frame_rate: int, channels: int, lowest: int = 0) -> int | None:
    """Return the lowest bitrate from the lowest allowed that keeps a decoded sound in place, or None."""
    return next(
        (kbps for kbps in allowed_bitrates(frame_rate, lowest) if keeps_place(frame_rate, channels, kbps)),
        None,
    )


def round_trip(audio: AudioData, kbps: int, lowest: int = 0) -> tuple[bytes, AudioData]:
    """
    Encode a sound, decode those bytes, and refuse a result that is not in the place of the sound.

    :param lowest: The lowest bitrate that may be suggested instead
    :return: The bytes of the MP3 file, and the decoded sound
    """
    data = encode(audio, kbps)
    decoded = decode(data)
    frames = len(audio.frames) // (audio.channels * audio.sample_width)
    extra = len(decoded.frames) // (decoded.channels * decoded.sample_width) - frames
    if extra:
        usable = lowest_in_place(audio.frame_rate, audio.channels, max(lowest, kbps))
        advice = f" Use {usable} kbps or more." if usable is not None else ""
        raise UnsupportedFormatError(
            f"At {kbps} kbps, the MP3 encoder cannot write the tag that keeps the sound in place, so it "
            f"would come back {abs(extra):,} frames {'longer' if extra > 0 else 'shorter'} and shifted, "
            f"and every message would be lost.{advice}"
        )
    return data, decoded
