"""Tests for audiosteg/core/wav_io.py."""

import io
import os
import random
import struct
import sys
import tracemalloc
import wave
from collections.abc import Callable
from pathlib import Path

import pytest

from audiosteg.core import wav_io
from audiosteg.core.audio_format import AIFF, AIFF_C, FLAC, MP3, WAV, AudioFormat
from audiosteg.core.wav_io import (
    AudioData,
    AudioSize,
    check_output_format,
    check_regular_file,
    converted_output,
    count_sample_bytes,
    format_of,
    measure_input,
    open_audio,
    read_audio,
    read_first_bytes,
    read_low_bytes,
    read_sound_format,
    stored_size,
    write_audio,
)
from audiosteg.errors import MissingLibraryError, UnsupportedFormatError

PCM, ADPCM, FLOAT, MU_LAW, EXTENSIBLE = 1, 2, 3, 7, 0xFFFE
PCM_SUBTYPE = bytes.fromhex("0100000000001000800000aa00389b71")
FLOAT_SUBTYPE = bytes.fromhex("0300000000001000800000aa00389b71")


def chunk(name: bytes, body: bytes, size: int | None = None) -> bytes:
    """Build one RIFF chunk, with a pad byte after an odd body."""
    return name + struct.pack("<I", len(body) if size is None else size) + body + b"\0" * (len(body) % 2)


def build_wav(
    audio_format: int = PCM,
    channels: int = 1,
    frame_rate: int = 8000,
    block_align: int = 2,
    bits: int = 16,
    extension: bytes = b"",
    before_format: bytes = b"",
    before_data: bytes = b"",
    data: bytes = bytes(range(200)),
    data_size: int | None = None,
) -> bytes:
    """Build the bytes of a WAV file with any header values."""
    bytes_per_second = frame_rate * block_align % 2**32
    fields = struct.pack("<HHIIHH", audio_format, channels, frame_rate, bytes_per_second, block_align, bits)
    format_chunk = chunk(b"fmt ", fields + extension)
    chunks = b"WAVE" + before_format + format_chunk + before_data + chunk(b"data", data, data_size)
    return chunk(b"RIFF", chunks)


def extensible(valid_bits: int, subtype: bytes) -> bytes:
    return struct.pack("<HHI", 22, valid_bits, 0) + subtype


@pytest.fixture
def save(tmp_path: Path) -> Callable[[bytes], str]:
    """Return a function that saves bytes as a file and returns its path."""

    def save_bytes(content: bytes) -> str:
        path = tmp_path / "input.wav"
        path.write_bytes(content)
        return str(path)

    return save_bytes


def test_a_valid_file_is_read_exactly(save: Callable[[bytes], str]) -> None:
    path = save(build_wav(channels=2, frame_rate=22050, block_align=4))
    assert read_audio(path) == AudioData(2, 2, 22050, bytearray(range(200)))


def test_other_chunks_are_skipped_even_with_odd_sizes(save: Callable[[bytes], str]) -> None:
    extra = chunk(b"LIST", b"odd") + chunk(b"JUNK", b"data" * 3) + chunk(b"PEAK", b"")
    path = save(build_wav(before_format=extra, before_data=extra) + chunk(b"id3 ", b"tags"))
    assert read_audio(path).frames == bytes(range(200))


def test_sample_bits_are_rounded_up_to_whole_bytes(save: Callable[[bytes], str]) -> None:
    assert read_audio(save(build_wav(bits=12))).sample_width == 2


@pytest.mark.parametrize("data_size", [2**32 - 2, 1000, 202])
def test_audio_shorter_than_its_header_says_is_refused(save: Callable[[bytes], str], data_size: int) -> None:
    with pytest.raises(UnsupportedFormatError):
        read_audio(save(build_wav(data_size=data_size)))


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"", "^The input file is empty\\.$"),
        (b"RIFF", "ends too early"),
        (b"This is a text file, not audio.\n" * 20, "^The input is not a WAV, FLAC, AIFF, or MP3 file\\.$"),
        (chunk(b"RIFF", b"AVI " + bytes(100)), "a RIFF file that is not a WAV file"),
        (build_wav(audio_format=FLOAT, block_align=4, bits=32), "(?i)float|unknown format"),
        (build_wav(audio_format=FLOAT, block_align=8, bits=64), "(?i)float|unknown format"),
        (build_wav(audio_format=MU_LAW, block_align=1, bits=8), "unknown format"),
        (build_wav(block_align=4, bits=24), "padded"),
        (build_wav(block_align=2, bits=8), "padded"),
        (build_wav(block_align=4, bits=24, before_format=chunk(b"LIST", b"odd")), "padded"),
        (build_wav(before_format=chunk(b"LIST", b"even", size=10000)), "not a valid PCM WAV"),
        (build_wav(channels=2, block_align=2, bits=16), "padded"),
        (build_wav(data_size=2**32 - 1), "streamed"),
        (build_wav(channels=0, block_align=0), "channels"),
        (build_wav(block_align=0, bits=0), "sample width"),
        (build_wav(channels=0, block_align=2), "channels"),
        (build_wav(block_align=2, bits=0), "sample width"),
        (build_wav(audio_format=ADPCM, block_align=256, bits=4), "unknown format: 2"),
        (build_wav(block_align=8, bits=64), "8, 16, 24, and 32-bit"),
        (build_wav(block_align=5, bits=40), "8, 16, 24, and 32-bit"),
        (build_wav(frame_rate=0), "sample rate"),
        (build_wav(channels=40000, block_align=80000 % 2**16), "padded"),
        (build_wav(frame_rate=2**31), "too high a sample rate"),
        (chunk(b"RIFF", b"WAVE" + chunk(b"data", bytes(8))), "not a valid PCM WAV"),
        (chunk(b"RIFF", b"WAVE" + chunk(b"fmt ", bytes(4)) + chunk(b"data", b"")), "ends too early"),
        (build_wav()[:30], "ends too early"),
        (build_wav()[:40], "not a valid PCM WAV"),
    ],
    ids=[
        "empty", "four_bytes", "text", "other_riff", "float_32", "float_64", "mu_law", "padded_24_in_32",
        "padded_8_in_16", "padded_after_odd_chunk", "chunk_too_long", "block_too_small", "streamed",
        "no_channels", "no_bits", "no_channels_padded", "no_bits_padded", "adpcm",
        "64_bit", "40_bit", "no_rate", "too_many_channels", "rate_too_high",
        "no_format", "short_format", "cut_in_format", "no_data",
    ],
)  # fmt: skip
def test_unsupported_input_is_refused_with_a_reason(
    save: Callable[[bytes], str], content: bytes, reason: str
) -> None:
    with pytest.raises(UnsupportedFormatError, match=reason):
        read_audio(save(content))


def test_every_cut_of_a_valid_file_is_refused(save: Callable[[bytes], str]) -> None:
    content = build_wav(data=bytes(40))
    for length in range(len(content)):
        with pytest.raises(UnsupportedFormatError):
            read_audio(save(content[:length]))


@pytest.mark.skipif(sys.version_info >= (3, 12), reason="Python 3.12 and newer read extensible headers")
def test_extensible_files_are_refused_on_python_3_11(save: Callable[[bytes], str]) -> None:
    content = build_wav(audio_format=EXTENSIBLE, extension=extensible(16, PCM_SUBTYPE))
    with pytest.raises(UnsupportedFormatError, match="65534"):
        read_audio(save(content))


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Python 3.11 cannot read extensible headers")
def test_extensible_pcm_files_are_read(save: Callable[[bytes], str]) -> None:
    content = build_wav(audio_format=EXTENSIBLE, extension=extensible(16, PCM_SUBTYPE))
    assert read_audio(save(content)) == AudioData(1, 2, 8000, bytearray(range(200)))


@pytest.mark.skipif(sys.version_info < (3, 12), reason="Python 3.11 cannot read extensible headers")
def test_extensible_float_files_are_refused(save: Callable[[bytes], str]) -> None:
    content = build_wav(
        audio_format=EXTENSIBLE, block_align=4, bits=32, extension=extensible(32, FLOAT_SUBTYPE)
    )
    with pytest.raises(UnsupportedFormatError):
        read_audio(save(content))


def test_input_over_the_size_limit_is_refused_before_it_is_read(
    save: Callable[[bytes], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    content = build_wav()
    path = save(content)
    monkeypatch.setattr(wav_io, "MAX_INPUT_SIZE", len(content))
    assert len(read_audio(path).frames) == 200
    monkeypatch.setattr(wav_io, "MAX_INPUT_SIZE", len(content) - 1)
    with pytest.raises(UnsupportedFormatError, match="too large"):
        read_audio(path)


def test_the_size_limit_is_one_gibibyte(tmp_path: Path) -> None:
    path = tmp_path / "huge.wav"
    path.write_bytes(build_wav(data_size=2**30))
    os.truncate(path, 2**30 + 1)
    with pytest.raises(UnsupportedFormatError, match="too large"):
        read_audio(str(path))


@pytest.mark.parametrize("check", [check_regular_file, read_audio])
def test_a_folder_is_not_an_input(tmp_path: Path, check: Callable[[str], object]) -> None:
    with pytest.raises(UnsupportedFormatError, match="not a regular file"):
        check(str(tmp_path))


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="this system has no named pipes")
def test_a_named_pipe_is_refused_without_waiting(tmp_path: Path) -> None:
    path = tmp_path / "pipe"
    os.mkfifo(path)
    with pytest.raises(UnsupportedFormatError, match="not a regular file"), open_audio(str(path)):
        pass


def test_a_missing_file_is_reported_as_missing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_audio(str(tmp_path / "missing.wav"))


@pytest.mark.parametrize("count", [0, 1, 5, 6, 7, 200, 900])
def test_first_bytes_restart_and_stop_inside_a_frame(save: Callable[[bytes], str], count: int) -> None:
    path = save(build_wav(channels=2, block_align=4))
    with open_audio(path) as audio:
        read_first_bytes(audio, 13)
        assert read_first_bytes(audio, count) == bytes(range(200))[:count]


def test_a_header_that_claims_too_much_audio_is_limited_by_the_file_size(
    save: Callable[[bytes], str],
) -> None:
    content = build_wav(data_size=2**31)
    path = save(content)
    with open_audio(path) as audio:
        assert 200 <= count_sample_bytes(audio, path) <= len(content)


@pytest.mark.parametrize("frames", [b"", b"abc"], ids=["no_audio", "odd_size"])
def test_written_audio_is_read_back_and_replaces_nothing_else(
    tmp_path: Path, save: Callable[[bytes], str], frames: bytes
) -> None:
    audio = AudioData(1, 1, 44100, bytearray(frames))
    output = tmp_path / "output.wav"
    write_audio(save(build_wav()), str(output), audio, overwrite=False)
    assert read_audio(str(output)) == audio
    assert sorted(os.listdir(tmp_path)) == ["input.wav", "output.wav"]


def test_the_output_is_a_plain_pcm_file(tmp_path: Path, save: Callable[[bytes], str]) -> None:
    output = tmp_path / "output.wav"
    write_audio(save(build_wav()), str(output), AudioData(1, 2, 8000, bytearray(range(200))), overwrite=False)
    assert output.read_bytes() == build_wav()


@pytest.mark.parametrize(("channels", "width"), [(1, 1), (1, 3), (2, 2), (3, 4)])
@pytest.mark.parametrize("batch", [1, 2, 100])
def test_scattered_samples_are_read_in_the_order_that_was_asked_for(
    make_wav: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, channels: int, width: int, batch: int
) -> None:
    monkeypatch.setattr(wav_io, "SCATTERED_BATCH", batch)
    count = 6 * channels
    frames = b"".join(bytes([index]) + b"x" * (width - 1) for index in range(count))
    path = make_wav(frames=frames, channels=channels, sample_width=width)
    asked = [count - 1, 0, 3, 1, 3, 5]
    with open_audio(str(path)) as audio:
        assert list(read_low_bytes(audio, asked)) == asked
        assert list(read_low_bytes(audio, [])) == []


def test_reading_scattered_samples_ends_at_the_first_that_is_missing(make_wav: Callable[..., Path]) -> None:
    path = make_wav(frames=bytes(range(10)))
    path.write_bytes(path.read_bytes()[:-2])
    with open_audio(str(path)) as audio:
        assert list(read_low_bytes(audio, [7, 1, 8, 2])) == [7, 1]


@pytest.mark.parametrize("block", [1, 5, 8, 1024])
@pytest.mark.parametrize(("channels", "width"), [(1, 1), (2, 2), (3, 3), (5, 4)])
def test_the_size_of_a_block_changes_nothing(
    make_wav: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, block: int, channels: int, width: int
) -> None:
    monkeypatch.setattr(wav_io, "SCATTERED_BLOCK", block)
    frames = random.Random(3).randbytes(700 * channels * width)
    path = make_wav(frames=frames, channels=channels, sample_width=width)
    asked = list(range(700 * channels))
    random.Random(4).shuffle(asked)
    with open_audio(str(path)) as audio:
        assert bytes(read_low_bytes(audio, asked)) == bytes(frames[sample * width] for sample in asked)


def test_scattered_samples_that_are_close_share_one_read(
    make_wav: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_wav(frames=bytes(8192))
    with open_audio(str(path)) as audio:
        reads: list[int] = []
        readframes = audio.readframes
        monkeypatch.setattr(audio, "readframes", lambda count: reads.append(count) or readframes(count))
        assert len(list(read_low_bytes(audio, range(8192)))) == 8192
    assert reads == [1024] * 8


def noise(sample_width: int, channels: int, frames: int = 500) -> bytes:
    """Return random samples."""
    return random.Random(11).randbytes(sample_width * channels * frames)


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("name", "audio_format"), [("a.flac", FLAC), ("a.aiff", AIFF), ("a.aifc", AIFF), ("a.mp3", MP3)]
)
def test_other_formats_are_opened_as_wav_files(
    make_sound: Callable[..., Path], name: str, audio_format: AudioFormat
) -> None:
    path = str(make_sound(name, noise(2, 2), 2, 2, 22050))
    with open_audio(path) as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (2, 2, 22050)
        assert format_of(audio).name.startswith(audio_format.name)
        frames = audio.readframes(audio.getnframes())
        assert stored_size(audio, path) == 44 + len(frames)
        assert count_sample_bytes(audio, path) == len(frames)
    assert read_audio(path).frames == frames
    assert measure_input(path) == AudioSize(len(frames) // 2, 2, 22050)
    assert read_sound_format(path)[1] == 2


@pytest.mark.needs_formats
def test_a_lossless_file_is_read_exactly(make_sound: Callable[..., Path]) -> None:
    frames = noise(3, 2)
    path = str(make_sound("a.flac", frames, 2, 3, 48000))
    assert read_audio(path) == AudioData(2, 3, 48000, bytearray(frames))


@pytest.mark.needs_formats
def test_the_content_decides_and_not_the_name(make_sound: Callable[..., Path], tmp_path: Path) -> None:
    frames = noise(2, 1)
    flac = make_sound("a.flac", frames, 1, 2)
    disguised = tmp_path / "disguised.wav"
    disguised.write_bytes(flac.read_bytes())
    with open_audio(str(disguised)) as audio:
        assert format_of(audio) == FLAC
    assert read_audio(str(disguised)).frames == frames


def test_a_wav_file_is_not_decoded(save: Callable[[bytes], str]) -> None:
    path = save(build_wav())
    with open_audio(path) as audio:
        assert format_of(audio) == WAV
        assert stored_size(audio, path) == os.path.getsize(path)
    assert read_sound_format(path)[1] == 2


@pytest.mark.usefixtures("no_soundfile")
def test_other_formats_need_the_library(tmp_path: Path) -> None:
    path = tmp_path / "song.flac"
    path.write_bytes(b"fLaC" + bytes(40))
    for reader in (read_audio, measure_input, read_sound_format):
        with pytest.raises(MissingLibraryError, match=r'^FLAC files need .*pip install "\.\[formats\]"'):
            reader(str(path))


@pytest.mark.needs_formats
def test_a_damaged_flac_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "song.flac"
    path.write_bytes(b"fLaC" + bytes(40))
    with pytest.raises(UnsupportedFormatError, match="^The input is not a valid FLAC file"):
        read_audio(str(path))


@pytest.mark.needs_formats
def test_a_decoded_sound_must_fit_in_memory(
    make_sound: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(make_sound("a.flac", bytes(10000), 1, 2))
    assert os.path.getsize(path) < 5000
    monkeypatch.setattr(wav_io, "MAX_DECODED_SIZE", 5000)
    with pytest.raises(UnsupportedFormatError, match="decoded sound is too large"):
        read_audio(path)


@pytest.mark.needs_formats
def test_a_floating_point_aiff_file_is_refused_like_wav(make_sound: Callable[..., Path]) -> None:
    path = str(make_sound("a.aifc", noise(2, 1), 1, 2, subtype="FLOAT"))
    with pytest.raises(UnsupportedFormatError, match="floating point samples are not supported"):
        read_audio(path)


@pytest.mark.parametrize(
    ("name", "sample_width", "expected"),
    [
        pytest.param("out.flac", 2, FLAC, marks=pytest.mark.needs_formats),
        pytest.param("out.aiff", 4, AIFF, marks=pytest.mark.needs_formats),
        ("out.wav", 4, WAV),
        ("out", 3, WAV),
    ],
)
def test_the_output_format_comes_from_the_name(
    make_wav: Callable[..., Path], name: str, sample_width: int, expected: AudioFormat
) -> None:
    source = make_wav(sample_width=sample_width, frames=bytes(sample_width * 10))
    assert check_output_format(str(source), name) == expected


@pytest.mark.needs_formats
def test_32_bits_are_refused_for_flac_before_anything_is_written(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    source = make_wav(sample_width=4, frames=bytes(40))
    with pytest.raises(UnsupportedFormatError, match="FLAC files hold at most 24 bits"):
        check_output_format(str(source), str(tmp_path / "out.flac"))
    with pytest.raises(UnsupportedFormatError, match="FLAC files hold at most 24 bits"):
        write_audio(str(source), str(tmp_path / "out.flac"), read_audio(str(source)), overwrite=False)
    assert sorted(os.listdir(tmp_path)) == ["input.wav"]


def test_mp3_output_is_refused_before_anything_is_written(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    source = str(make_wav())
    with pytest.raises(UnsupportedFormatError, match="cannot be saved as MP3"):
        write_audio(source, str(tmp_path / "out.mp3"), read_audio(source), overwrite=False)
    assert sorted(os.listdir(tmp_path)) == ["input.wav"]


@pytest.mark.needs_formats
@pytest.mark.parametrize("sample_width", [1, 2, 3, 4])
@pytest.mark.parametrize("channels", [1, 2, 3])
def test_aiff_output_reads_back_exactly(
    tmp_path: Path, save: Callable[[bytes], str], sample_width: int, channels: int
) -> None:
    audio = AudioData(channels, sample_width, 11025, bytearray(noise(sample_width, channels, 501)))
    output = tmp_path / "out.aiff"
    write_audio(save(build_wav()), str(output), audio, overwrite=False)
    assert output.read_bytes()[8:12] == b"AIFF"
    assert read_audio(str(output)) == audio


@pytest.mark.needs_formats
@pytest.mark.parametrize("sample_width", [1, 2, 3])
@pytest.mark.parametrize("channels", [1, 2, 3])
def test_flac_output_reads_back_exactly(
    tmp_path: Path, save: Callable[[bytes], str], sample_width: int, channels: int
) -> None:
    audio = AudioData(channels, sample_width, 96000, bytearray(noise(sample_width, channels, 501)))
    output = tmp_path / "out.flac"
    write_audio(save(build_wav()), str(output), audio, overwrite=False)
    assert output.read_bytes()[:4] == b"fLaC"
    assert read_audio(str(output)) == audio


def test_a_wav_output_is_not_converted() -> None:
    destination = io.BytesIO()
    with converted_output(destination, "out.wav") as target:
        assert target is destination


@pytest.mark.needs_formats
@pytest.mark.parametrize(("name", "magic"), [("out.flac", b"fLaC"), ("out.aif", b"FORM")])
def test_a_wav_stream_is_converted_for_other_names(name: str, magic: bytes, tmp_path: Path) -> None:
    destination = io.BytesIO()
    with converted_output(destination, name) as target, wave.open(target, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(bytes(range(200)))
    output = tmp_path / name
    output.write_bytes(destination.getvalue())
    assert output.read_bytes()[:4] == magic
    assert read_audio(str(output)) == AudioData(1, 2, 8000, bytearray(range(200)))


def test_a_prefixed_file_reads_like_one_file() -> None:
    whole = b"HEADER" + bytes(range(20))
    memory = wav_io.PrefixedFile(b"HEADER", bytearray(range(20)))
    assert memory.read(4) == whole[:4]
    assert memory.read(5) == whole[4:9]
    assert memory.tell() == 9
    assert memory.seek(-3, os.SEEK_END) == len(whole) - 3
    assert memory.read() == whole[-3:]
    assert memory.read(10) == b""
    assert memory.seek(2) == 2
    assert memory.seek(3, os.SEEK_CUR) == 5
    assert memory.read(-1) == whole[5:]
    assert memory.seek(-100, os.SEEK_CUR) == 0
    assert memory.seek(100) == 100
    assert memory.read(5) == b""


def test_odd_samples_are_followed_by_a_padding_byte() -> None:
    memory = wav_io.PrefixedFile(b"HEAD", bytearray(b"abc"))
    assert memory.size == 8
    assert memory.read() == b"HEADabc\0"
    memory.seek(6)
    assert memory.read(1) == b"c"
    assert memory.read(5) == b"\0"
    memory.seek(7)
    assert memory.read() == b"\0"


@pytest.mark.parametrize(
    ("channels", "sample_width", "rate", "data_size"),
    [(1, 1, 8000, 7), (1, 1, 8000, 8), (2, 3, 44100, 6 * 7), (5, 4, 96000, 20 * 7), (1, 3, 22050, 3 * 5)],
)
def test_the_header_of_a_decoded_sound_follows_the_riff_rules(
    channels: int, sample_width: int, rate: int, data_size: int
) -> None:
    frame_size = channels * sample_width
    expected = (
        b"RIFF"
        + struct.pack("<I", 36 + data_size + data_size % 2)
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * frame_size, frame_size, 8 * sample_width)
        + b"data"
        + struct.pack("<I", data_size)
    )
    assert wav_io.wave_header(channels, sample_width, rate, data_size) == expected


@pytest.mark.parametrize("frame_count", [7, 8])
def test_a_decoded_sound_reads_back_as_a_wav_file(frame_count: int) -> None:
    frames = bytearray(range(frame_count))
    with wav_io.DecodedWave(wav_io.wave_header(1, 1, 8000, frame_count), frames, FLAC) as audio:
        assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 1, 8000)
        assert audio.readframes(audio.getnframes()) == frames
        assert audio.size == 44 + frame_count + frame_count % 2


def test_the_cache_keeps_the_last_two_sounds() -> None:
    cache = wav_io.DecodedCache()
    sounds = {key: (None, bytearray([key])) for key in range(3)}
    for key, sound in sounds.items():
        cache.keep((key,), sound)  # type: ignore[arg-type]
    assert cache.take((0,)) is None
    assert cache.take((1,)) == sounds[1]
    assert cache.take((1,)) is None
    cache.forget()
    assert cache.take((2,)) is None


@pytest.mark.needs_formats
def test_a_file_is_decoded_once_for_many_readers(
    make_sound: Callable[..., Path], count_decodes: list[str]
) -> None:
    path = str(make_sound("a.flac", noise(2, 1), 1, 2))
    for _ in range(3):
        with open_audio(path) as audio:
            frames = audio.readframes(audio.getnframes())
    assert count_decodes == [path]
    copy = read_audio(path)
    assert copy.frames == frames
    copy.frames[0] ^= 1
    with open_audio(path) as audio:
        assert audio.readframes(audio.getnframes()) == frames
    assert count_decodes == [path, path]


@pytest.mark.needs_formats
def test_a_changed_file_is_decoded_again(make_sound: Callable[..., Path], count_decodes: list[str]) -> None:
    first = make_sound("a.flac", noise(2, 1), 1, 2)
    with open_audio(str(first)) as audio:
        before = audio.readframes(audio.getnframes())
    second = make_sound("b.flac", bytes(1000), 1, 2)
    os.replace(second, first)
    with open_audio(str(first)) as audio:
        assert audio.readframes(audio.getnframes()) == bytes(1000) != before
    assert len(count_decodes) == 2


def test_compressed_formats_have_a_smaller_limit_than_aiff() -> None:
    assert wav_io.decoded_limit(FLAC) == wav_io.decoded_limit(MP3) == 2**29
    assert wav_io.decoded_limit(AIFF) == wav_io.decoded_limit(AIFF_C) == wav_io.MAX_INPUT_SIZE == 2**30


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("name", "channels", "rate", "problem"),
    [
        ("out.flac", 9, 8000, "FLAC files hold at most 8 channels"),
        ("out.flac", 1, 700_000, "FLAC files hold sample rates up to 655,350 Hz"),
        ("out.aiff", 40_000, 8000, "AIFF files hold at most 32,767 channels"),
        ("out.aiff", 1, 2**30, "AIFF files hold sample rates up to 1,073,741,823 Hz"),
    ],
)
def test_sounds_a_format_cannot_hold_are_refused_before_anything_is_written(
    make_wav: Callable[..., Path], tmp_path: Path, name: str, channels: int, rate: int, problem: str
) -> None:
    source = str(make_wav(channels=channels, frame_rate=rate, frames=bytes(channels * 4)))
    with pytest.raises(UnsupportedFormatError, match=problem):
        check_output_format(source, str(tmp_path / name))
    with pytest.raises(UnsupportedFormatError, match=problem):
        write_audio(source, str(tmp_path / name), read_audio(source), overwrite=False)
    assert sorted(os.listdir(tmp_path)) == ["input.wav"]


@pytest.mark.needs_formats
def test_opening_a_decoded_file_needs_little_more_memory_than_the_sound(
    make_sound: Callable[..., Path],
) -> None:
    path = str(make_sound("a.flac", noise(2, 2, 2_000_000), 2, 2))
    tracemalloc.start()
    try:
        with open_audio(path) as audio:
            size = audio.getnframes() * 4
            audio.readframes(1000)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1.5 * size


@pytest.mark.parametrize(
    ("audio_format", "rate", "problem"),
    [
        (FLAC, 0, "The FLAC file has an invalid sample rate."),
        (MP3, 2**31, "The MP3 file has too high a sample rate."),
    ],
)
def test_the_checks_of_a_decoded_file_name_its_format(
    audio_format: AudioFormat, rate: int, problem: str
) -> None:
    header = bytearray(wav_io.wave_header(1, 2, 8000, 0))
    header[24:28] = struct.pack("<I", rate)
    with (
        wav_io.DecodedWave(header, bytearray(), audio_format) as audio,
        pytest.raises(UnsupportedFormatError) as caught,
    ):
        wav_io.check_pcm(audio)
    assert str(caught.value) == problem
