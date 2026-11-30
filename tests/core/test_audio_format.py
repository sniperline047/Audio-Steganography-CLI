"""Tests for audiosteg/core/audio_format.py."""

from pathlib import Path

import pytest

from audiosteg.core.audio_format import (
    AIFF,
    AIFF_C,
    FLAC,
    MP3,
    WAV,
    AudioFormat,
    check_writable,
    copy_name,
    describe_name,
    detect_format,
    format_of_bytes,
    id3_size,
    is_mp3_frame,
    keeps_format,
    output_format,
)
from audiosteg.errors import UnsupportedFormatError

MP3_FRAME = bytes([0xFF, 0xFB, 0x90, 0x64])


def id3_tag(body: bytes, footer: bool = False) -> bytes:
    """Build an ID3v2 tag around a body."""
    size = len(body)
    synchsafe = bytes([(size >> 21) & 127, (size >> 14) & 127, (size >> 7) & 127, size & 127])
    flags = 0x10 if footer else 0
    return b"ID3\x04\x00" + bytes([flags]) + synchsafe + body + (b"3DI" + bytes(7) if footer else b"")


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (b"RIFF\0\0\0\0WAVE", WAV),
        (b"fLaC\0\0\0\x22", FLAC),
        (b"FORM\0\0\0\0AIFF", AIFF),
        (b"FORM\0\0\0\0AIFC", AIFF_C),
        (MP3_FRAME, MP3),
        (bytes([0xFF, 0xF3, 0x50, 0x00]), MP3),
        (b"RIFF\0\0\0\0AVI ", None),
        (b"FORM\0\0\0\08SVX", None),
        (b"OggS\0\x02", None),
        (b"", None),
    ],
)
def test_formats_are_known_by_their_first_bytes(head: bytes, expected: AudioFormat | None) -> None:
    assert format_of_bytes(head) == expected


@pytest.mark.parametrize(
    "head",
    [
        bytes([0xFF, 0xEB, 0x90, 0x00]),
        bytes([0xFF, 0xF9, 0x90, 0x00]),
        bytes([0xFF, 0xFB, 0xF0, 0x00]),
        bytes([0xFF, 0xFB, 0x9C, 0x00]),
        bytes([0xFF, 0x1B, 0x90, 0x00]),
        bytes([0xFE, 0xFB, 0x90, 0x00]),
        bytes([0xFF, 0xFB, 0x90]),
    ],
)
def test_reserved_values_are_no_mp3_frame(head: bytes) -> None:
    assert not is_mp3_frame(head)


def test_the_size_of_an_id3_tag_counts_its_header_and_footer() -> None:
    assert id3_size(id3_tag(bytes(300))) == 310
    assert id3_size(id3_tag(bytes(300), footer=True)) == 320
    assert id3_size(b"ID3\x04\x00\x00\x00\x00\x80\x00") == 0
    assert id3_size(b"ID3") == 0
    assert id3_size(MP3_FRAME) == 0


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (id3_tag(bytes(50)) + MP3_FRAME, MP3),
        (id3_tag(bytes(50)) + b"fLaC\0\0\0\x22", FLAC),
        (id3_tag(bytes(50)) + b"junk", MP3),
        (id3_tag(bytes(50), footer=True) + MP3_FRAME, MP3),
        (b"fLaC" + bytes(30), FLAC),
        (b"not audio at all", WAV),
        (b"", WAV),
    ],
)
def test_files_are_known_by_their_content(tmp_path: Path, content: bytes, expected: AudioFormat) -> None:
    path = tmp_path / "song.wav"
    path.write_bytes(content)
    assert detect_format(str(path)) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("out.wav", WAV),
        ("out.WAV", WAV),
        ("out.flac", FLAC),
        ("out.FLAC", FLAC),
        ("out.aif", AIFF),
        ("out.aiff", AIFF),
        ("out.aifc", AIFF),
        ("out", WAV),
        ("out.stego", WAV),
        ("folder.flac/out", WAV),
    ],
)
def test_the_end_of_a_name_chooses_the_format(name: str, expected: AudioFormat) -> None:
    assert output_format(name) == expected


@pytest.mark.parametrize("name", ["secret.mp3", "secret.MP3", "a/b/secret.mp3"])
def test_an_mp3_output_is_refused_with_a_reason(name: str) -> None:
    with pytest.raises(UnsupportedFormatError, match="cannot be saved as MP3") as caught:
        output_format(name)
    assert "tiny details" in str(caught.value)
    assert caught.value.__notes__ == [
        "Choose an output name that ends in .wav, .flac, or .aiff. They keep every sample exactly."
    ]


@pytest.mark.parametrize("extension", [".ogg", ".opus", ".m4a", ".aac", ".wma", ".mp2", ".oga"])
def test_other_lossy_outputs_are_refused(extension: str) -> None:
    with pytest.raises(UnsupportedFormatError, match=f"cannot be saved as \\{extension}"):
        output_format(f"secret{extension}")


@pytest.mark.parametrize("sample_width", [1, 2, 3])
def test_flac_holds_up_to_24_bits(sample_width: int) -> None:
    check_writable(FLAC, sample_width)


def test_flac_refuses_32_bits() -> None:
    with pytest.raises(
        UnsupportedFormatError, match="at most 24 bits per sample, and this audio has 32"
    ) as caught:
        check_writable(FLAC, 4)
    assert caught.value.__notes__ == ["Choose an output name that ends in .wav or .aiff."]


@pytest.mark.parametrize("audio_format", [WAV, AIFF])
def test_wav_and_aiff_hold_32_bits(audio_format: AudioFormat) -> None:
    check_writable(audio_format, 4)


@pytest.mark.parametrize(
    ("audio_format", "expected"), [(WAV, WAV), (FLAC, FLAC), (AIFF, AIFF), (AIFF_C, AIFF), (MP3, WAV)]
)
def test_lossless_formats_are_kept(audio_format: AudioFormat, expected: AudioFormat) -> None:
    assert keeps_format(audio_format) == expected


@pytest.mark.parametrize(
    ("name", "audio_format", "expected"),
    [
        ("song.wav", WAV, "song.stego.wav"),
        ("a folder/song.final.WAV", WAV, "song.final.stego.wav"),
        ("no_extension", WAV, "no_extension.stego.wav"),
        ("song.flac", FLAC, "song.stego.flac"),
        ("song.FLAC", FLAC, "song.stego.flac"),
        ("song.aif", AIFF, "song.stego.aif"),
        ("song.aiff", AIFF, "song.stego.aiff"),
        ("song.aifc", AIFF_C, "song.stego.aifc"),
        ("song.mp3", MP3, "song.stego.wav"),
        ("song.wav", FLAC, "song.stego.flac"),
        ("song.wav", MP3, "song.stego.wav"),
        ("song.flac", MP3, "song.flac.stego.wav"),
        ("song.data", FLAC, "song.data.stego.flac"),
        ("song.mp3", WAV, "song.mp3.stego.wav"),
    ],
)
def test_a_copy_is_named_after_the_input(name: str, audio_format: AudioFormat, expected: str) -> None:
    assert copy_name(name, audio_format, "stego") == expected


@pytest.mark.parametrize(
    ("name", "audio_format", "expected"),
    [
        ("song.wav", WAV, None),
        ("song.flac", FLAC, None),
        ("song.aif", AIFF_C, None),
        ("song", FLAC, None),
        ("song.data", FLAC, None),
        ("song.wav", FLAC, "the name ends in .wav"),
        ("song.MP3", WAV, "the name ends in .mp3"),
        ("song.flac", AIFF, "the name ends in .flac"),
    ],
)
def test_a_name_of_another_format_is_described(
    name: str, audio_format: AudioFormat, expected: str | None
) -> None:
    assert describe_name(name, audio_format) == expected
