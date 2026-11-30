"""Read and write PCM WAV files. Other formats are read and written as if they were WAV files."""

import io
import os
import stat
import struct
import wave
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from itertools import islice
from typing import BinaryIO, NamedTuple

from audiosteg.core.aiff import write_aiff
from audiosteg.core.audio_format import (
    AIFF,
    FLAC,
    WAV,
    AudioFormat,
    check_writable,
    detect_format,
    output_format,
)
from audiosteg.errors import UnsupportedFormatError
from audiosteg.utils.safe_write import safe_output

WAVE_FORMAT_IEEE_FLOAT = 3
MAX_BYTES_PER_SECOND = 2**32 - 1
UNKNOWN_DATA_SIZE = 2**32 - 1
MAX_INPUT_SIZE = 2**30
SCATTERED_BATCH = 2**18
SCATTERED_BLOCK = 1024


class AudioData(NamedTuple):
    """The properties and raw sample bytes of a PCM WAV file."""

    channels: int
    sample_width: int
    frame_rate: int
    frames: bytearray


class DecodedWave(wave.Wave_read):
    """A file of another format, decoded into a WAV file in memory."""

    def __init__(self, data: bytes, audio_format: AudioFormat) -> None:
        super().__init__(io.BytesIO(data))
        self.audio_format = audio_format
        self.size = len(data)


class AudioSize(NamedTuple):
    """How many samples a WAV file holds, counting every channel, and how fast they are played."""

    samples: int
    channels: int
    frame_rate: int


def check_regular_file(path: str) -> None:
    """Reject directories, pipes, devices, and other files that are not regular files."""
    if not stat.S_ISREG(os.stat(path).st_mode):
        raise UnsupportedFormatError(f"The input is not a regular file: {path}")


def check_header(source: BinaryIO) -> None:
    """Check fields that the wave module ignores. Stop at the start of the audio, as that module does."""
    expected_size = 0
    stored_size = 0
    source.seek(12)
    name, size = struct.unpack("<4sI", source.read(8))
    while name != b"data":
        chunk_start = source.tell()
        if name == b"fmt ":
            channels, stored_size, bits = struct.unpack("<2xH8xHH", source.read(16))
            expected_size = channels * ((bits + 7) // 8)
        source.seek(chunk_start + size + size % 2)
        name, size = struct.unpack("<4sI", source.read(8))
    if size == UNKNOWN_DATA_SIZE:
        raise UnsupportedFormatError("The WAV file does not state its audio size (a streamed file).")
    if stored_size != expected_size:
        raise UnsupportedFormatError("WAV files with padded samples are not supported.")


@contextmanager
def open_audio(path: str) -> Iterator[wave.Wave_read]:
    """Open an audio file for reading. A file that is not a WAV file is decoded into one in memory."""
    check_regular_file(path)
    audio_format = detect_format(path)
    if audio_format != WAV:
        with decode_to_wave(path, audio_format) as audio:
            check_pcm(audio)
            yield audio
        return
    with open(path, "rb") as source:
        try:
            with wave.open(source, "rb") as audio:
                check_pcm(audio)
                check_header(source)
                yield audio
        except (wave.Error, EOFError, RuntimeError, struct.error) as error:
            detail = str(error) or "the file is damaged or ends too early"
            raise UnsupportedFormatError(f"The input is not a valid PCM WAV file: {detail}") from error


@contextmanager
def decode_to_wave(path: str, audio_format: AudioFormat) -> Iterator[wave.Wave_read]:
    """Decode a file of another format into a WAV file in memory."""
    from audiosteg.core.other_formats import decode

    check_input_size(path)
    decoded = decode(path, audio_format, MAX_INPUT_SIZE)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as new_audio:
        new_audio.setnchannels(decoded.channels)
        new_audio.setsampwidth(decoded.sample_width)
        new_audio.setframerate(decoded.frame_rate)
        new_audio.writeframes(decoded.frames)
    with DecodedWave(buffer.getvalue(), audio_format) as audio:
        yield audio


def format_of(audio: wave.Wave_read) -> AudioFormat:
    """Return the format of the file that an open WAV file came from."""
    return audio.audio_format if isinstance(audio, DecodedWave) else WAV


def stored_size(audio: wave.Wave_read, path: str) -> int:
    """Return the size of the file, or of the WAV file in memory that it was decoded into."""
    return audio.size if isinstance(audio, DecodedWave) else os.path.getsize(path)


def check_pcm(audio: wave.Wave_read) -> None:
    """Reject audio that is not 8, 16, 24, or 32-bit integer PCM."""
    get_format = getattr(audio, "getformat", None)
    if get_format is not None and get_format() == WAVE_FORMAT_IEEE_FLOAT:
        raise UnsupportedFormatError("Floating point WAV files are not supported. Use a PCM WAV file.")
    if not 1 <= audio.getsampwidth() <= 4:
        raise UnsupportedFormatError("Only 8, 16, 24, and 32-bit PCM WAV files are supported.")
    if audio.getframerate() < 1:
        raise UnsupportedFormatError("The WAV file has an invalid sample rate.")
    frame_size = audio.getnchannels() * audio.getsampwidth()
    if frame_size * audio.getframerate() > MAX_BYTES_PER_SECOND:
        raise UnsupportedFormatError("The WAV file has too high a sample rate.")


def count_frames(audio: wave.Wave_read, file_size: int) -> int:
    """Return the number of frames, ignoring a header that claims more than the file can hold."""
    frame_size = audio.getnchannels() * audio.getsampwidth()
    return min(audio.getnframes(), file_size // frame_size)


def check_input_size(path: str) -> None:
    """Refuse a file that is too large to hold in memory."""
    if os.path.getsize(path) > MAX_INPUT_SIZE:
        raise UnsupportedFormatError("The input file is too large. The limit is 1 GiB.")


def measure_input(path: str) -> AudioSize:
    """Check that an audio file can be copied, without reading all of it, and return its size."""
    check_regular_file(path)
    check_input_size(path)
    audio_format = detect_format(path)
    if audio_format != WAV:
        from audiosteg.core.other_formats import describe

        found = describe(path, audio_format, MAX_INPUT_SIZE)
        return AudioSize(found.frame_count * found.channels, found.channels, found.frame_rate)
    with open_audio(path) as audio:
        frames = audio.getnframes()
        if frames:
            audio.setpos(frames - 1)
            if len(audio.readframes(1)) < audio.getnchannels() * audio.getsampwidth():
                raise UnsupportedFormatError("The WAV file is shorter than its header says.")
        return AudioSize(frames * audio.getnchannels(), audio.getnchannels(), audio.getframerate())


def read_sample_width(path: str) -> int:
    """Return how many bytes each sample of an audio file has, without reading all of it."""
    check_regular_file(path)
    audio_format = detect_format(path)
    if audio_format != WAV:
        from audiosteg.core.other_formats import describe

        return describe(path, audio_format, MAX_INPUT_SIZE).sample_width
    with open_audio(path) as audio:
        return audio.getsampwidth()


def count_input_samples(path: str) -> int:
    """Check that an audio file can be copied, without reading all of it, and return its number of samples."""
    return measure_input(path).samples


def read_audio(path: str) -> AudioData:
    """Read a whole audio file."""
    check_input_size(path)
    with open_audio(path) as audio:
        frame_size = audio.getnchannels() * audio.getsampwidth()
        frames = bytearray(audio.readframes(count_frames(audio, stored_size(audio, path))))
        if len(frames) < audio.getnframes() * frame_size:
            raise UnsupportedFormatError("The WAV file is shorter than its header says.")
        return AudioData(audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), frames)


def count_sample_bytes(audio: wave.Wave_read, path: str) -> int:
    """Return how many sample bytes the file holds."""
    frame_size = audio.getnchannels() * audio.getsampwidth()
    return count_frames(audio, stored_size(audio, path)) * frame_size


def read_first_bytes(audio: wave.Wave_read, count: int) -> bytes:
    """Read only the frames that contain the first sample bytes."""
    frame_size = audio.getnchannels() * audio.getsampwidth()
    frames_needed = -(-count // frame_size)
    audio.rewind()
    return audio.readframes(frames_needed)[:count]


def read_low_bytes(audio: wave.Wave_read, samples: Iterable[int]) -> Iterator[int]:
    """
    Yield the lowest byte of each of these samples, up to the first that is missing.

    Many samples at a time are read in the order of the file, which is much faster than jumping around.
    """
    remaining = iter(samples)
    while batch := list(islice(remaining, SCATTERED_BATCH)):
        found = dict(read_sorted_low_bytes(audio, sorted(batch)))
        for sample in batch:
            if sample not in found:
                return
            yield found[sample]


def read_sorted_low_bytes(audio: wave.Wave_read, samples: Iterable[int]) -> Iterator[tuple[int, int]]:
    """Yield rising sample numbers that are not missing, each with the lowest byte of the sample."""
    channels, sample_width = audio.getnchannels(), audio.getsampwidth()
    block_samples = max(SCATTERED_BLOCK // (channels * sample_width), 1) * channels
    start, block = -block_samples, b""
    for sample in samples:
        if sample >= start + block_samples:
            start = sample - sample % block_samples
            audio.setpos(start // channels)
            block = audio.readframes(block_samples // channels)
        offset = (sample - start) * sample_width
        if offset + sample_width <= len(block):
            yield sample, block[offset]


def check_output_format(input_path: str, output_path: str) -> AudioFormat:
    """Return the format of a new file by its name, and refuse one that cannot hold these samples exactly."""
    audio_format = output_format(output_path)
    check_writable(audio_format, read_sample_width(input_path))
    return audio_format


def write_frames(destination: BinaryIO, audio_format: AudioFormat, audio: AudioData) -> None:
    """Write frames in the format of a file of this format."""
    check_writable(audio_format, audio.sample_width)
    if audio_format == FLAC:
        from audiosteg.core.other_formats import write_flac

        write_flac(destination, audio.channels, audio.sample_width, audio.frame_rate, bytes(audio.frames))
    elif audio_format == AIFF:
        write_aiff(destination, audio.channels, audio.sample_width, audio.frame_rate, audio.frames)
    else:
        with wave.open(destination, "wb") as new_audio:
            new_audio.setnchannels(audio.channels)
            new_audio.setsampwidth(audio.sample_width)
            new_audio.setframerate(audio.frame_rate)
            new_audio.writeframes(audio.frames)


def write_audio(input_path: str, output_path: str, audio: AudioData, overwrite: bool) -> None:
    """
    Write an audio file safely. The end of its name chooses the format, and WAV is the default.

    The output path must come from normalize_output_path.
    """
    audio_format = output_format(output_path)
    check_writable(audio_format, audio.sample_width)
    with safe_output(input_path, output_path, overwrite) as destination:
        write_frames(destination, audio_format, audio)


@contextmanager
def converted_output(destination: BinaryIO, output_path: str) -> Iterator[BinaryIO]:
    """Take a WAV file and write it in the format that the end of a name chooses."""
    audio_format = output_format(output_path)
    if audio_format == WAV:
        yield destination
        return
    buffer = io.BytesIO()
    yield buffer
    buffer.seek(0)
    with wave.open(buffer, "rb") as audio:
        frames = bytearray(audio.readframes(audio.getnframes()))
        data = AudioData(audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), frames)
    write_frames(destination, audio_format, data)
