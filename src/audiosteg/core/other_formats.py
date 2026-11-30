"""Read FLAC, AIFF, and MP3 files, and write FLAC files, with the optional library soundfile."""

from __future__ import annotations

import io
from collections.abc import Iterator
from contextlib import contextmanager
from types import ModuleType
from typing import TYPE_CHECKING, Any, BinaryIO, NamedTuple

from audiosteg.core.audio_format import MP3, AudioFormat
from audiosteg.errors import MissingLibraryError, UnsupportedFormatError

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

BLOCK_FRAMES = 1 << 16
MP3_SAMPLE_WIDTH = 2
SAMPLE_WIDTHS = {"PCM_S8": 1, "PCM_U8": 1, "PCM_16": 2, "PCM_24": 3, "PCM_32": 4}
FLAC_SUBTYPES = {1: "PCM_S8", 2: "PCM_16", 3: "PCM_24"}
FLOATS = ("FLOAT", "DOUBLE")


class DecodedAudio(NamedTuple):
    """The properties and the samples of a file, as a PCM WAV file stores them."""

    channels: int
    sample_width: int
    frame_rate: int
    frames: bytes
    frame_count: int


def load_soundfile(format_name: str) -> ModuleType:
    """Import soundfile only when it is needed."""
    try:
        import soundfile
    except (ImportError, OSError) as error:
        missing = MissingLibraryError(
            f"{format_name} files need an optional library (soundfile). "
            'To install it, run: pip install ".[formats]"'
        )
        missing.add_note("Without it, WAV files can still be used.")
        raise missing from error
    module: ModuleType = soundfile
    return module


def has_soundfile() -> bool:
    """Say whether FLAC, AIFF, and MP3 files can be used here."""
    try:
        load_soundfile("")
    except MissingLibraryError:
        return False
    return True


def find_sample_width(subtype: str, audio_format: AudioFormat) -> int:
    """Return how many bytes a sample gets, and refuse samples that are not whole numbers."""
    if audio_format == MP3:
        return MP3_SAMPLE_WIDTH
    if subtype in FLOATS:
        raise UnsupportedFormatError(
            f"{audio_format.name} files with floating point samples are not supported. "
            "Use a file with 8, 16, 24, or 32-bit samples."
        )
    if subtype not in SAMPLE_WIDTHS:
        raise UnsupportedFormatError(f"This kind of {audio_format.name} file is not supported: {subtype}.")
    return SAMPLE_WIDTHS[subtype]


def to_wav_bytes(values: NDArray[np.int32], sample_width: int) -> bytes:
    """Return samples that fill all 32 bits as the bytes of a WAV file, lowest byte first."""
    import numpy as np

    shifted = values.astype("<i4") >> (32 - 8 * sample_width)
    if sample_width == 1:
        return (shifted + 128).astype(np.uint8).tobytes()
    if sample_width == 3:
        return shifted.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    return shifted.astype(f"<i{sample_width}").tobytes()


def from_wav_bytes(frames: bytes | bytearray, sample_width: int) -> NDArray[np.int32]:
    """Return the samples of a WAV file as numbers that fill all 32 bits."""
    import numpy as np

    if sample_width == 1:
        values = np.frombuffer(frames, np.uint8).astype("<i4") - 128
    elif sample_width == 3:
        wide = np.zeros((len(frames) // 3, 4), np.uint8)
        wide[:, 1:] = np.frombuffer(frames, np.uint8).reshape(-1, 3)
        return wide.view("<i4").reshape(-1).astype(np.int32)
    else:
        values = np.frombuffer(frames, f"<i{sample_width}").astype("<i4")
    shifted: NDArray[np.int32] = (values << (32 - 8 * sample_width)).astype(np.int32)
    return shifted


@contextmanager
def open_sound(path: str, audio_format: AudioFormat, limit: int) -> Iterator[tuple[Any, DecodedAudio]]:
    """
    Open a file and describe it without decoding it. Its frames are left empty.

    :param limit: The largest number of sample bytes
    """
    soundfile = load_soundfile(audio_format.name)
    try:
        with soundfile.SoundFile(path) as source:
            if source.format != audio_format.name.removesuffix("-C"):
                raise UnsupportedFormatError(f"The input is not a valid {audio_format.name} file.")
            sample_width = find_sample_width(source.subtype, audio_format)
            if source.frames * source.channels * sample_width > limit:
                raise UnsupportedFormatError("The decoded sound is too large. The limit is 1 GiB.")
            yield source, DecodedAudio(source.channels, sample_width, source.samplerate, b"", source.frames)
    except soundfile.LibsndfileError as error:
        detail = error.error_string or "the file is damaged"
        message = f"The input is not a valid {audio_format.name} file: {detail}"
        raise UnsupportedFormatError(message) from error


def describe(path: str, audio_format: AudioFormat, limit: int) -> DecodedAudio:
    """Describe a file without decoding it. Its frames are left empty."""
    with open_sound(path, audio_format, limit) as (_, description):
        return description


def decode(path: str, audio_format: AudioFormat, limit: int) -> DecodedAudio:
    """
    Read a whole file and return its samples as a PCM WAV file stores them.

    :param limit: The largest number of sample bytes, checked before anything is decoded
    """
    with open_sound(path, audio_format, limit) as (source, description):
        if audio_format == MP3:
            frames = source.read(dtype="int16").astype("<i2").tobytes()
        else:
            frames = b"".join(
                to_wav_bytes(block, description.sample_width)
                for block in source.blocks(BLOCK_FRAMES, dtype="int32", always_2d=True)
            )
    frame_size = description.channels * description.sample_width
    return description._replace(frames=frames, frame_count=len(frames) // frame_size)


def write_flac(
    destination: BinaryIO, channels: int, sample_width: int, frame_rate: int, frames: bytes
) -> None:
    """Write PCM samples in WAV order as a FLAC file."""
    soundfile = load_soundfile("FLAC")
    values = from_wav_bytes(frames, sample_width).reshape(-1, channels)
    encoded = io.BytesIO()
    with soundfile.SoundFile(
        encoded, "w", frame_rate, channels, FLAC_SUBTYPES[sample_width], format="FLAC"
    ) as target:
        target.write(values)
    destination.write(encoded.getbuffer())
