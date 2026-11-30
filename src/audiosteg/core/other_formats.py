"""Read FLAC, AIFF, and MP3 files, and write FLAC files, with the optional library soundfile."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.util import find_spec
from types import ModuleType
from typing import TYPE_CHECKING, Any, BinaryIO, NamedTuple

from audiosteg.core.aiff import check_aiff_header
from audiosteg.core.audio_format import AIFF, AIFF_C, MP3, AudioFormat, check_sound
from audiosteg.errors import MissingLibraryError, UnsupportedFormatError

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

BLOCK_FRAMES = 1 << 16
MP3_SAMPLE_WIDTH = 2
SAMPLE_WIDTHS = {"PCM_S8": 1, "PCM_U8": 1, "PCM_16": 2, "PCM_24": 3, "PCM_32": 4}
FLAC_SUBTYPES = {1: "PCM_S8", 2: "PCM_16", 3: "PCM_24"}
FLOATS = ("FLOAT", "DOUBLE")
OLDEST_LIBSNDFILE = (1, 2, 2)
UNKNOWN_LENGTH = 2**63 - 1
NOT_READABLE = 7
INSTALL_HINT = 'To install it, run: pip install ".[formats]"'


class SoundInfo(NamedTuple):
    """The properties of a file, with samples as a PCM WAV file stores them."""

    channels: int
    sample_width: int
    frame_rate: int
    frame_count: int


def version_numbers(version: str) -> tuple[int, ...]:
    """Return the numbers at the start of a version, such as (1, 2, 2) for 1.2.2-exp."""
    found = re.match(r"\d+(\.\d+)*", version)
    return tuple(int(number) for number in found[0].split(".")) if found else ()


def load_soundfile(format_name: str) -> ModuleType:
    """Import soundfile only when it is needed, and refuse a libsndfile that is too old."""
    try:
        import soundfile
    except (ImportError, OSError) as error:
        missing = MissingLibraryError(
            f"{format_name} files need an optional library (soundfile). {INSTALL_HINT}"
        )
        missing.add_note("Without it, WAV files can still be used.")
        raise missing from error
    version = str(getattr(soundfile, "__libsndfile_version__", ""))
    if version_numbers(version) < OLDEST_LIBSNDFILE:
        old = MissingLibraryError(
            f"{format_name} files need libsndfile 1.2.2 or newer, but soundfile uses libsndfile "
            f"{version or 'of an unknown version'}, probably an old one of this system."
        )
        old.add_note(
            "Update libsndfile, or install soundfile with its own libsndfile: "
            "pip install --force-reinstall --only-binary soundfile soundfile"
        )
        raise old
    module: ModuleType = soundfile
    return module


def has_soundfile() -> bool:
    """Say whether soundfile is installed, without importing it."""
    return find_spec("soundfile") is not None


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


def from_wav_bytes(frames: bytes | bytearray | memoryview, sample_width: int) -> NDArray[np.int32]:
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


def describe_size(limit: int) -> str:
    """Return a limit in words, such as 512 MiB or 1 GiB."""
    return f"{limit >> 30} GiB" if limit % (1 << 30) == 0 else f"{limit >> 20} MiB"


def too_large(limit: int) -> UnsupportedFormatError:
    """Return the error for a decoded sound above the limit."""
    return UnsupportedFormatError(f"The decoded sound is too large. The limit is {describe_size(limit)}.")


def explain_failure(error: Any, audio_format: AudioFormat) -> UnsupportedFormatError:
    """Explain why libsndfile could not read a file."""
    if error.code == NOT_READABLE:
        kind = "MPEG" if audio_format == MP3 else audio_format.name
        detail = f"it is damaged or holds no {kind} audio"
    else:
        detail = (error.error_string or "the file is damaged").removesuffix(".")
    return UnsupportedFormatError(f"The input is not a valid {audio_format.name} file: {detail}.")


@contextmanager
def open_sound(path: str, audio_format: AudioFormat, limit: int) -> Iterator[tuple[Any, SoundInfo]]:
    """
    Open a file and describe it without decoding it, refusing anything that could not be decoded safely.

    :param limit: The largest number of sample bytes
    """
    soundfile = load_soundfile(audio_format.name)
    if audio_format in (AIFF, AIFF_C):
        with open(path, "rb") as header:
            check_aiff_header(header)
    try:
        with soundfile.SoundFile(path) as source:
            if source.format != audio_format.name.removesuffix("-C"):
                raise UnsupportedFormatError(f"The input is not a valid {audio_format.name} file.")
            sample_width = find_sample_width(source.subtype, audio_format)
            if source.frames == UNKNOWN_LENGTH:
                raise UnsupportedFormatError(
                    f"The {audio_format.name} file does not state its length (a streamed file). "
                    "Save it again as a normal file."
                )
            check_sound(audio_format.name, source.channels, sample_width, source.samplerate)
            if audio_format != MP3 and source.frames * source.channels * sample_width > limit:
                raise too_large(limit)
            yield source, SoundInfo(source.channels, sample_width, source.samplerate, source.frames)
    except soundfile.LibsndfileError as error:
        raise explain_failure(error, audio_format) from error


def describe(path: str, audio_format: AudioFormat, limit: int) -> SoundInfo:
    """Describe a file without decoding it."""
    with open_sound(path, audio_format, limit) as (_, info):
        return info


def decode(path: str, audio_format: AudioFormat, limit: int) -> tuple[SoundInfo, bytearray]:
    """
    Read a whole file and return its samples as a PCM WAV file stores them, in one buffer.

    The buffer has its final size from the start, except for MP3, whose length is often only estimated.

    :param limit: The largest number of sample bytes, checked before decoding and again while decoding
    """
    mp3 = audio_format == MP3
    with open_sound(path, audio_format, limit) as (source, info):
        frame_size = info.channels * info.sample_width
        frames = bytearray(0 if mp3 else info.frame_count * frame_size)
        filled = 0
        for block in source.blocks(BLOCK_FRAMES, dtype="int16" if mp3 else "int32", always_2d=True):
            end = filled + len(block) * frame_size
            if end > limit:
                raise too_large(limit)
            frames[filled:end] = (
                memoryview(block.astype("<i2", copy=False)).cast("B")
                if mp3
                else to_wav_bytes(block, info.sample_width)
            )
            filled = end
        del frames[filled:]
    return info._replace(frame_count=filled // frame_size), frames


def write_flac(
    destination: BinaryIO, channels: int, sample_width: int, frame_rate: int, frames: bytes | bytearray
) -> None:
    """Write PCM samples in WAV order as a FLAC file, a block at a time."""
    soundfile = load_soundfile("FLAC")
    frame_size = channels * sample_width
    block = BLOCK_FRAMES * frame_size
    try:
        with (
            soundfile.SoundFile(
                destination, "w", frame_rate, channels, FLAC_SUBTYPES[sample_width], format="FLAC"
            ) as target,
            memoryview(frames) as view,
        ):
            for start in range(0, len(frames) // frame_size * frame_size, block):
                target.write(from_wav_bytes(view[start : start + block], sample_width).reshape(-1, channels))
    except soundfile.LibsndfileError as error:
        raise UnsupportedFormatError(f"The FLAC file could not be written: {error.error_string}") from error
