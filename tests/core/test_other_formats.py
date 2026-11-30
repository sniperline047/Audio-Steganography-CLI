"""Tests for audiosteg/core/other_formats.py."""

import io
import random
from collections.abc import Callable
from pathlib import Path

import pytest

from audiosteg.core.audio_format import AIFF, AIFF_C, FLAC, MP3, AudioFormat
from audiosteg.core.other_formats import (
    decode,
    describe,
    find_sample_width,
    from_wav_bytes,
    has_soundfile,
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
    assert not has_soundfile()


def test_the_library_is_found() -> None:
    assert has_soundfile()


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
    decoded = decode(str(path), audio_format, LIMIT)
    assert decoded == (channels, sample_width, 44100, frames, len(frames) // (channels * sample_width))
    assert describe(str(path), audio_format, LIMIT) == decoded._replace(frames=b"")


def test_an_mp3_file_is_decoded_as_soundfile_decodes_it_here(make_sound: Callable[..., Path]) -> None:
    import soundfile

    frames = noise(2, 2, 2000)
    path = make_sound("a.mp3", frames, 2, 2, 22050)
    decoded = decode(str(path), MP3, LIMIT)
    with soundfile.SoundFile(str(path)) as source:
        expected = source.read(dtype="int16")
    assert decoded.frames == expected.astype("<i2").tobytes()
    assert decoded[:3] == (2, 2, 22050)
    assert decoded.frame_count == len(expected) == describe(str(path), MP3, LIMIT).frame_count


def test_a_sound_too_large_is_refused_before_decoding(make_sound: Callable[..., Path]) -> None:
    frames = noise(2, 1, 100)
    path = make_sound("a.flac", frames, 1, 2)
    limit = len(frames)
    with pytest.raises(
        UnsupportedFormatError, match=r"^The decoded sound is too large\. The limit is 1 GiB\.$"
    ):
        decode(str(path), FLAC, limit - 1)
    assert decode(str(path), FLAC, limit).frames == frames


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
