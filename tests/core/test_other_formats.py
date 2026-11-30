"""Tests for audiosteg/core/other_formats.py."""

import builtins
import io
import os
import random
import sys
import tracemalloc
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from audiosteg.core import other_formats
from audiosteg.core.aiff import write_aiff
from audiosteg.core.audio_format import AIFF, AIFF_C, FLAC, MP3, AudioFormat
from audiosteg.core.other_formats import (
    decode,
    describe,
    find_sample_width,
    from_wav_bytes,
    load_soundfile,
    to_wav_bytes,
    write_flac,
)
from audiosteg.errors import MissingLibraryError, UnsupportedFormatError

LIMIT = 2**30
EXTREMES = {
    1: bytes([0, 1, 127, 128, 129, 255]),
    2: bytes.fromhex("0080ffff00000100ff7f0180"),
    3: bytes.fromhex("000080ffffff000000010000ffff7f010080"),
    4: bytes.fromhex("00000080ffffffff0000000001000000ffffff7f01000080"),
}

pytestmark = pytest.mark.needs_formats


def noise(sample_width: int, channels: int, frames: int = 1001) -> bytes:
    """Return random samples, starting with the largest and smallest values."""
    data = EXTREMES[sample_width] + random.Random(3).randbytes(sample_width * channels * frames)
    return data[: len(data) // (sample_width * channels) * sample_width * channels]


@pytest.mark.usefixtures("no_soundfile")
def test_a_missing_library_is_explained() -> None:
    with pytest.raises(
        MissingLibraryError, match=r"^FLAC files need an optional library \(soundfile\)"
    ) as caught:
        load_soundfile("FLAC")
    assert 'pip install ".[formats]"' in str(caught.value)
    assert caught.value.__notes__ == ["Without it, WAV files can still be used."]


@pytest.mark.parametrize("sample_width", [1, 2, 3, 4])
def test_samples_fill_32_bits_and_come_back(sample_width: int) -> None:
    frames = noise(sample_width, 1)
    values = from_wav_bytes(frames, sample_width)
    assert values.dtype.name == "int32"
    assert to_wav_bytes(values, sample_width) == frames


def test_the_extremes_fill_32_bits() -> None:
    assert from_wav_bytes(bytes([0, 128, 255]), 1).tolist() == [-(2**31), 0, 127 << 24]
    assert from_wav_bytes(bytes.fromhex("000080ffff7f"), 3).tolist() == [-(2**31), 0x7FFFFF << 8]


@pytest.mark.parametrize(
    ("subtype", "expected"), [("PCM_S8", 1), ("PCM_U8", 1), ("PCM_16", 2), ("PCM_24", 3), ("PCM_32", 4)]
)
def test_whole_number_samples_have_a_width(subtype: str, expected: int) -> None:
    assert find_sample_width(subtype, FLAC) == expected


def test_mp3_is_decoded_to_16_bits() -> None:
    assert find_sample_width("MPEG_LAYER_III", MP3) == 2


@pytest.mark.parametrize("subtype", ["FLOAT", "DOUBLE"])
def test_floating_point_samples_are_refused(subtype: str) -> None:
    with pytest.raises(
        UnsupportedFormatError, match="^AIFF files with floating point samples are not supported"
    ):
        find_sample_width(subtype, AIFF)


def test_other_kinds_of_samples_are_refused() -> None:
    with pytest.raises(UnsupportedFormatError, match=r"^This kind of AIFF-C file is not supported: ULAW\.$"):
        find_sample_width("ULAW", AIFF_C)


@pytest.mark.parametrize(
    ("name", "subtype", "endian", "audio_format", "sample_width"),
    [
        ("a.flac", "PCM_S8", "FILE", FLAC, 1),
        ("a.flac", "PCM_16", "FILE", FLAC, 2),
        ("a.flac", "PCM_24", "FILE", FLAC, 3),
        ("a.aiff", "PCM_S8", "FILE", AIFF, 1),
        ("a.aiff", "PCM_U8", "FILE", AIFF_C, 1),
        ("a.aiff", "PCM_16", "FILE", AIFF, 2),
        ("a.aiff", "PCM_24", "FILE", AIFF, 3),
        ("a.aiff", "PCM_32", "FILE", AIFF, 4),
        ("a.aifc", "PCM_16", "LITTLE", AIFF_C, 2),
        ("a.aifc", "PCM_24", "LITTLE", AIFF_C, 3),
        ("a.aifc", "PCM_32", "LITTLE", AIFF_C, 4),
    ],
)
@pytest.mark.parametrize("channels", [1, 2, 3])
def test_lossless_files_are_decoded_exactly(
    make_sound: Callable[..., Path],
    name: str,
    subtype: str,
    endian: str,
    audio_format: AudioFormat,
    sample_width: int,
    channels: int,
) -> None:
    frames = noise(sample_width, channels, 1000)
    path = make_sound(name, frames, channels, sample_width, 44100, subtype=subtype, endian=endian)
    if audio_format != FLAC:
        assert path.read_bytes()[8:12] == (b"AIFC" if audio_format == AIFF_C else b"AIFF")
    info, decoded = decode(str(path), audio_format, LIMIT)
    assert info == (channels, sample_width, 44100, len(frames) // (channels * sample_width))
    assert decoded == frames
    assert describe(str(path), audio_format, LIMIT) == info


def test_an_mpeg_file_is_decoded_as_soundfile_decodes_it_here(make_sound: Callable[..., Path]) -> None:
    import soundfile

    frames = noise(2, 2, 2000)
    path = make_sound("a.mp3", frames, 2, 2, 22050)
    info, decoded = decode(str(path), MP3, LIMIT)
    with soundfile.SoundFile(str(path)) as source:
        expected = source.read(dtype="int16")
    assert decoded == expected.astype("<i2").tobytes()
    assert info[:3] == (2, 2, 22050)
    assert info.frame_count == len(expected) == describe(str(path), MP3, LIMIT).frame_count


def test_a_sound_too_large_is_refused_before_decoding(make_sound: Callable[..., Path]) -> None:
    frames = noise(2, 1, 100)
    path = make_sound("a.flac", frames, 1, 2)
    limit = len(frames)
    with pytest.raises(UnsupportedFormatError) as caught:
        decode(str(path), FLAC, limit - 1)
    assert str(caught.value) == (
        f"The decoded sound is too large: {limit} bytes, "
        f"and FLAC files may decode to at most {limit - 1} bytes."
    )
    assert caught.value.__notes__ == [
        "Use a shorter file, or convert it to WAV or AIFF, which may hold up to 1 GiB."
    ]
    assert decode(str(path), FLAC, limit)[1] == frames


@pytest.mark.parametrize("subtype", ["FLOAT", "ULAW"])
def test_aiff_c_files_that_are_not_pcm_are_refused(make_sound: Callable[..., Path], subtype: str) -> None:
    path = make_sound("a.aifc", noise(2, 1), 1, 2, subtype=subtype)
    with pytest.raises(UnsupportedFormatError, match="AIFF-C"):
        decode(str(path), AIFF_C, LIMIT)


def test_a_damaged_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "a.flac"
    path.write_bytes(b"fLaC" + bytes(40))
    with pytest.raises(UnsupportedFormatError, match="^The input is not a valid FLAC file: "):
        decode(str(path), FLAC, LIMIT)


def test_a_file_of_another_format_is_refused(make_sound: Callable[..., Path]) -> None:
    path = make_sound("a.aiff", noise(2, 1), 1, 2)
    with pytest.raises(UnsupportedFormatError, match=r"^The input is not a valid FLAC file\.$"):
        decode(str(path), FLAC, LIMIT)


@pytest.mark.parametrize("sample_width", [1, 2, 3])
@pytest.mark.parametrize("channels", [1, 2, 3])
def test_flac_files_are_written_exactly(sample_width: int, channels: int) -> None:
    import soundfile

    frames = noise(sample_width, channels)
    destination = io.BytesIO()
    write_flac(destination, channels, sample_width, 32000, frames)
    data = destination.getvalue()
    assert data[:4] == b"fLaC"
    with soundfile.SoundFile(io.BytesIO(data)) as written:
        assert (written.channels, written.samplerate) == (channels, 32000)
        assert written.subtype == {1: "PCM_S8", 2: "PCM_16", 3: "PCM_24"}[sample_width]
        values = written.read(dtype="int32", always_2d=True)
    assert to_wav_bytes(values, sample_width) == frames


@pytest.mark.parametrize("version", ["1.0.31", "1.2.0", "1.1.0", "", "unknown"])
def test_an_old_libsndfile_is_refused(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    import soundfile

    monkeypatch.setattr(soundfile, "__libsndfile_version__", version)
    with pytest.raises(MissingLibraryError, match="^MP3 files need libsndfile 1.2.2 or newer") as caught:
        load_soundfile("MP3")
    assert "pip install --force-reinstall --only-binary soundfile soundfile" in caught.value.__notes__[0]


@pytest.mark.parametrize("version", ["1.2.2", "1.2.2-exp", "1.3.0", "2.0"])
def test_a_new_libsndfile_is_accepted(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    import soundfile

    monkeypatch.setattr(soundfile, "__libsndfile_version__", version)
    assert load_soundfile("MP3") is soundfile


@pytest.mark.parametrize(
    "content",
    [
        b"\xff\xfb\x90\x00" + bytes(1000),
        b"\xff\xfb\x90\x00" + random.Random(1).randbytes(20000),
        b"ID3\x04\x00\x00\x00\x00\x02\x00" + bytes(256),
    ],
)
def test_a_broken_mpeg_file_is_explained(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "broken.mp3"
    path.write_bytes(content)
    with pytest.raises(UnsupportedFormatError) as caught:
        decode(str(path), MP3, LIMIT)
    assert str(caught.value) == "The input is not a valid MP3 file: it is damaged or holds no MPEG audio."


def test_a_flac_file_behind_an_empty_tag_is_explained(
    make_sound: Callable[..., Path], tmp_path: Path
) -> None:
    flac = make_sound("a.flac", noise(2, 1), 1, 2)
    path = tmp_path / "tagged.flac"
    path.write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00" + flac.read_bytes())
    with pytest.raises(
        UnsupportedFormatError,
        match=r"^The input is not a valid FLAC file: ",
    ):
        decode(str(path), FLAC, LIMIT)


def test_a_streamed_flac_file_without_a_length_is_explained(
    make_sound: Callable[..., Path], tmp_path: Path
) -> None:
    data = bytearray(make_sound("a.flac", noise(2, 1), 1, 2).read_bytes())
    data[21] &= 0xF0
    data[22:26] = bytes(4)
    path = tmp_path / "streamed.flac"
    path.write_bytes(data)
    with pytest.raises(
        UnsupportedFormatError, match=r"^The FLAC file does not state its length \(a streamed file\)\."
    ):
        decode(str(path), FLAC, LIMIT)


@pytest.mark.parametrize(
    ("channels", "rate", "problem"),
    [
        (8, 2**29, "too high a sample rate"),
        (3, 2**30 - 1, "too high a sample rate"),
        (1, 2**30, "an invalid sample rate"),
    ],
)
def test_an_aiff_rate_that_no_wav_file_can_hold_is_refused(
    tmp_path: Path, channels: int, rate: int, problem: str
) -> None:
    path = tmp_path / "fast.aiff"
    with open(path, "wb") as destination:
        write_aiff(destination, channels, 2, rate, bytes(channels * 2 * 4))
    with pytest.raises(UnsupportedFormatError, match=f"^The AIFF file has {problem}\\.$"):
        describe(str(path), AIFF, LIMIT)


def test_an_mpeg_file_is_measured_while_it_is_decoded(make_sound: Callable[..., Path]) -> None:
    path = str(make_sound("a.mp3", noise(2, 1, 4000), 1, 2, 22050))
    info, frames = decode(path, MP3, LIMIT)
    with pytest.raises(UnsupportedFormatError, match="^The decoded sound is too large"):
        decode(path, MP3, len(frames) - 1)
    assert describe(path, MP3, 1).frame_count == info.frame_count


@pytest.mark.parametrize(("channels", "rate"), [(9, 8000), (1, 700_000)])
def test_a_flac_file_that_libsndfile_cannot_write_is_explained(channels: int, rate: int) -> None:
    with pytest.raises(UnsupportedFormatError, match="^The FLAC file could not be written: "):
        write_flac(io.BytesIO(), channels, 2, rate, bytes(channels * 2 * 10))


def test_flac_is_written_a_block_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    import soundfile

    monkeypatch.setattr(other_formats, "BLOCK_FRAMES", 7)
    frames = noise(3, 2, 100)
    destination = io.BytesIO()
    write_flac(destination, 2, 3, 8000, frames)
    with soundfile.SoundFile(io.BytesIO(destination.getvalue())) as written:
        assert to_wav_bytes(written.read(dtype="int32", always_2d=True), 3) == frames


@pytest.mark.parametrize(
    ("name", "sample_width", "frames"),
    [("a.flac", 2, 3_000_000), ("a.flac", 3, 2_000_000), ("a.mp3", 2, 400_000)],
)
def test_decoding_needs_little_more_memory_than_the_sound(
    make_sound: Callable[..., Path], name: str, sample_width: int, frames: int
) -> None:
    path = str(make_sound(name, noise(sample_width, 2, frames), 2, sample_width, 44100))
    audio_format = FLAC if name.endswith(".flac") else MP3
    tracemalloc.start()
    try:
        _, decoded = decode(path, audio_format, LIMIT)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 1.5 * len(decoded)


@pytest.mark.parametrize(
    ("size", "words"),
    [
        (0, "0 bytes"),
        (300, "300 bytes"),
        (1 << 20, "1 MiB"),
        (529 << 20, "529 MiB"),
        (1 << 29, "512 MiB"),
        (1 << 30, "1 GiB"),
        (3 << 30, "3 GiB"),
    ],
)
def test_sizes_are_described_in_words(size: int, words: str) -> None:
    assert other_formats.describe_size(size) == words


def test_an_aiff_file_too_large_is_told_to_be_shorter(tmp_path: Path) -> None:
    path = tmp_path / "long.aiff"
    with open(path, "wb") as destination:
        write_aiff(destination, 1, 2, 8000, bytes(2000))
    with pytest.raises(UnsupportedFormatError) as caught:
        decode(str(path), AIFF, 1999)
    assert str(caught.value).endswith("AIFF files may decode to at most 1,999 bytes.")
    assert caught.value.__notes__ == ["Use a shorter file."]


def test_an_mpeg_file_too_large_says_more_than_the_limit(make_sound: Callable[..., Path]) -> None:
    path = str(make_sound("a.mp3", noise(2, 1, 4000), 1, 2, 22050))
    with pytest.raises(
        UnsupportedFormatError, match="^The decoded sound is too large: more than 100 bytes, and MP3"
    ):
        decode(path, MP3, 100)


def test_every_channel_counts_before_anything_is_decoded(
    make_sound: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = noise(2, 3, 100)
    path = str(make_sound("a.flac", frames, 3, 2))

    def never(*args: object) -> bytes:
        raise AssertionError("Decoding started.")

    monkeypatch.setattr(other_formats, "to_wav_bytes", never)
    with pytest.raises(UnsupportedFormatError, match="too large"):
        decode(path, FLAC, len(frames) - 1)


@pytest.mark.parametrize("sample_width", [1, 2, 3])
def test_a_single_frame_is_written_as_flac(sample_width: int) -> None:
    import soundfile

    frames = noise(sample_width, 2, 1)[: 2 * sample_width]
    destination = io.BytesIO()
    write_flac(destination, 2, sample_width, 8000, frames)
    with soundfile.SoundFile(io.BytesIO(destination.getvalue())) as written:
        assert written.frames == 1
        assert to_wav_bytes(written.read(dtype="int32", always_2d=True), sample_width) == frames


def test_a_library_that_cannot_be_loaded_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def broken(name: str, *args: Any, **options: Any) -> Any:
        if name == "soundfile":
            raise OSError("cannot load library 'libsndfile.so'")
        return real_import(name, *args, **options)

    monkeypatch.delitem(sys.modules, "soundfile", raising=False)
    monkeypatch.setattr(builtins, "__import__", broken)
    with pytest.raises(MissingLibraryError, match=r"^AIFF files need an optional library \(soundfile\)"):
        load_soundfile("AIFF")


@pytest.mark.parametrize(
    "content",
    [
        b"FORM\0\0\0\x2eAIFFCOMM\0\0\0\x12\0\x01\0\0\0\x04\0\x10\x40\x0e\xac\x44" + bytes(6),
        b"FORM\0\0\0\x04AIFF",
    ],
)
def test_libsndfile_errors_are_explained_in_plain_words(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "broken.aiff"
    path.write_bytes(content)
    with pytest.raises(UnsupportedFormatError) as caught:
        decode(str(path), AIFF, LIMIT)
    assert str(caught.value) in (
        "The input is not a valid AIFF file: "
        "it is damaged, or it is a kind of AIFF file that cannot be read.",
        "The input is not a valid AIFF file: it is damaged or holds no AIFF audio.",
    )


def test_libmpg123_says_nothing_of_its_own(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "junk.mp3"
    path.write_bytes(b"\xff\xfb\x90\x00" + random.Random(1).randbytes(200_000))
    with pytest.raises(UnsupportedFormatError, match="holds no MPEG audio"):
        decode(str(path), MP3, LIMIT)
    sys.stderr.write("still heard\n")
    assert capfd.readouterr().err == "still heard\n"


def test_errors_are_still_shown_where_they_cannot_be_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_copy(descriptor: int) -> int:
        raise OSError("no more file descriptors")

    monkeypatch.setattr(os, "dup", no_copy)
    with other_formats.quiet_errors():
        entered = True
    assert entered
