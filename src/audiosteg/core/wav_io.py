"""Read and write PCM WAV files. Other formats are read and written as if they were WAV files."""

from __future__ import annotations

import io
import os
import stat
import struct
import wave
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from itertools import islice
from typing import TYPE_CHECKING, BinaryIO, NamedTuple

from audiosteg.core.aiff import write_aiff
from audiosteg.core.audio_format import (
    AIFF,
    AIFF_C,
    FLAC,
    WAV,
    AudioFormat,
    check_sound,
    check_writable,
    detect_format,
    output_format,
)
from audiosteg.errors import UnsupportedFormatError
from audiosteg.utils.safe_write import safe_output

if TYPE_CHECKING:
    from audiosteg.core.other_formats import SoundInfo

WAVE_FORMAT_IEEE_FLOAT = 3
WAVE_FORMAT_PCM = 1
UNKNOWN_DATA_SIZE = 2**32 - 1
MAX_INPUT_SIZE = 2**30
MAX_DECODED_SIZE = 2**29
SCATTERED_BATCH = 2**18
SCATTERED_BLOCK = 1024


class AudioData(NamedTuple):
    """The properties and raw sample bytes of a PCM WAV file."""

    channels: int
    sample_width: int
    frame_rate: int
    frames: bytearray


class PrefixedFile:
    """
    A WAV file in memory, read without copying its samples first.

    It is the header, the samples, and a padding byte after an odd number of sample bytes, as RIFF wants.
    """

    def __init__(self, header: bytes, body: bytearray) -> None:
        self.header = header
        self.body = memoryview(body)
        self.padding_start = len(header) + len(body)
        self.size = self.padding_start + len(body) % 2
        self.position = 0

    def read(self, size: int = -1) -> bytes:
        """Read up to size bytes, or everything that is left."""
        end = self.size if size < 0 else min(self.position + size, self.size)
        start, self.position = self.position, max(end, self.position)
        length = len(self.header)
        data = self.header[start:end] + bytes(self.body[max(start - length, 0) : max(end - length, 0)])
        return data + b"\0" * max(end - max(start, self.padding_start), 0)

    def seek(self, position: int, whence: int = os.SEEK_SET) -> int:
        """Move to a position, counted from the start, the current position, or the end."""
        base = {os.SEEK_SET: 0, os.SEEK_CUR: self.position, os.SEEK_END: self.size}[whence]
        self.position = max(base + position, 0)
        return self.position

    def tell(self) -> int:
        """Return the current position."""
        return self.position


class DecodedWave(wave.Wave_read):
    """A file of another format, decoded into a WAV file in memory."""

    def __init__(self, header: bytes, frames: bytearray, audio_format: AudioFormat) -> None:
        memory = PrefixedFile(header, frames)
        super().__init__(memory)  # type: ignore[arg-type]
        self.audio_format = audio_format
        self.size = memory.size


class DecodedCache:
    """
    The files that were decoded last, so that a command decodes each file only once.

    Two are kept, as compare reads two files at a time.
    """

    def __init__(self, size: int = 2) -> None:
        self.size = size
        self.sounds: dict[tuple[object, ...], tuple[SoundInfo, bytearray]] = {}

    def take(self, key: tuple[object, ...]) -> tuple[SoundInfo, bytearray] | None:
        """Return the decoded sound of a file and forget it, or return None."""
        return self.sounds.pop(key, None)

    def keep(self, key: tuple[object, ...], sound: tuple[SoundInfo, bytearray]) -> None:
        """Remember a decoded sound."""
        self.sounds[key] = sound
        self.make_room(self.size)

    def make_room(self, size: int) -> None:
        """Forget the oldest sounds until at most this many are left."""
        while len(self.sounds) > size:
            del self.sounds[next(iter(self.sounds))]

    def forget(self) -> None:
        """Let the memory of every decoded sound go."""
        self.sounds.clear()


DECODED = DecodedCache()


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


def decoded_limit(audio_format: AudioFormat) -> int:
    """Return the largest decoded sound of a format: AIFF is not compressed, so it gets the limit of WAV."""
    return MAX_INPUT_SIZE if audio_format in (AIFF, AIFF_C) else MAX_DECODED_SIZE


def file_key(path: str) -> tuple[object, ...]:
    """Return what changes when a file is replaced or changed."""
    stats = os.stat(path)
    return (os.path.realpath(path), stats.st_ino, stats.st_size, stats.st_mtime_ns, stats.st_ctime_ns)


def decode_sound(path: str, audio_format: AudioFormat, keep: bool) -> tuple[SoundInfo, bytearray]:
    """
    Decode a file of another format, or take its sound if it was decoded before and is unchanged.

    :param keep: Whether to remember the sound for the next reader, who must not change it
    """
    from audiosteg.core.other_formats import decode

    check_input_size(path)
    key = file_key(path)
    sound = DECODED.take(key)
    if sound is None:
        DECODED.make_room(DECODED.size - 1)
        sound = decode(path, audio_format, decoded_limit(audio_format))
    info, frames = sound
    if keep:
        DECODED.keep(key, (info, frames))
    return info, frames


def wave_header(channels: int, sample_width: int, frame_rate: int, data_size: int) -> bytes:
    """Return the 44 bytes at the start of a PCM WAV file. The RIFF size counts the padding of odd data."""
    frame_size = channels * sample_width
    fields = (WAVE_FORMAT_PCM, channels, frame_rate, frame_rate * frame_size, frame_size, 8 * sample_width)
    return (
        struct.pack("<4sI4s", b"RIFF", 36 + data_size + data_size % 2, b"WAVE")
        + struct.pack("<4sIHHIIHH", b"fmt ", 16, *fields)
        + struct.pack("<4sI", b"data", data_size)
    )


@contextmanager
def decode_to_wave(path: str, audio_format: AudioFormat) -> Iterator[wave.Wave_read]:
    """Decode a file of another format into a WAV file in memory, and remember it for the next reader."""
    info, frames = decode_sound(path, audio_format, keep=True)
    header = wave_header(info.channels, info.sample_width, info.frame_rate, len(frames))
    with DecodedWave(header, frames, audio_format) as audio:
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
    name = format_of(audio).name
    if not 1 <= audio.getsampwidth() <= 4:
        raise UnsupportedFormatError(f"Only 8, 16, 24, and 32-bit {name} files are supported.")
    check_sound(name, audio.getnchannels(), audio.getsampwidth(), audio.getframerate())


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

        found = describe(path, audio_format, decoded_limit(audio_format))
        return AudioSize(found.frame_count * found.channels, found.channels, found.frame_rate)
    with open_audio(path) as audio:
        frames = audio.getnframes()
        if frames:
            audio.setpos(frames - 1)
            if len(audio.readframes(1)) < audio.getnchannels() * audio.getsampwidth():
                raise UnsupportedFormatError("The WAV file is shorter than its header says.")
        return AudioSize(frames * audio.getnchannels(), audio.getnchannels(), audio.getframerate())


def read_sound_format(path: str) -> tuple[int, int, int]:
    """Return the channels, bytes per sample, and sample rate of a file, without reading all of it."""
    check_regular_file(path)
    audio_format = detect_format(path)
    if audio_format != WAV:
        from audiosteg.core.other_formats import describe

        found = describe(path, audio_format, decoded_limit(audio_format))
        return found.channels, found.sample_width, found.frame_rate
    with open_audio(path) as audio:
        return audio.getnchannels(), audio.getsampwidth(), audio.getframerate()


def count_input_samples(path: str) -> int:
    """Check that an audio file can be copied, without reading all of it, and return its number of samples."""
    return measure_input(path).samples


def read_audio(path: str) -> AudioData:
    """Read a whole audio file. The frames belong to the caller, who may change them."""
    check_regular_file(path)
    audio_format = detect_format(path)
    if audio_format != WAV:
        info, frames = decode_sound(path, audio_format, keep=False)
        return AudioData(info.channels, info.sample_width, info.frame_rate, frames)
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


def check_output_library(audio_format: AudioFormat) -> None:
    """Refuse FLAC, AIFF, or MP3 output without soundfile, which writes FLAC and MP3 and reads all three."""
    if audio_format != WAV:
        from audiosteg.core.other_formats import load_soundfile

        load_soundfile(audio_format.name)


def check_output_format(
    input_path: str, output_path: str, holds_message: bool = True, mp3: bool = False
) -> AudioFormat:
    """
    Return the format of a new file by its name, and refuse one that cannot hold these samples exactly.

    :param holds_message: Whether the file is a copy with a hidden message, or another sound
    :param mp3: Whether an MP3 file may be saved, because the message is hidden in a way that survives it
    """
    audio_format = output_format(output_path, holds_message, mp3)
    check_output_library(audio_format)
    channels, sample_width, frame_rate = read_sound_format(input_path)
    check_writable(audio_format, sample_width, channels, frame_rate)
    return audio_format


def write_frames(destination: BinaryIO, audio_format: AudioFormat, audio: AudioData) -> None:
    """Write frames in the format of a file of this format."""
    check_writable(audio_format, audio.sample_width, audio.channels, audio.frame_rate)
    if audio_format == FLAC:
        from audiosteg.core.other_formats import write_flac

        write_flac(destination, audio.channels, audio.sample_width, audio.frame_rate, audio.frames)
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
    check_writable(audio_format, audio.sample_width, audio.channels, audio.frame_rate)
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
