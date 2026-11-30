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
    check_sound,
    check_writable,
    copy_name,
    describe_name,
    detect_format,
    format_of_bytes,
    has_soundfile,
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
    ("content", "message"),
    [
        (b"", "The input file is empty."),
        (b"not audio at all", "The input is not a WAV, FLAC, AIFF, or MP3 file."),
        (
            b"OggS\0\x02" + bytes(20),
            "The input is an Ogg file (such as Vorbis or Opus), which is not supported.",
        ),
        (b"\0\0\0\x20ftypM4A " + bytes(20), "The input is an MP4 or M4A file, which is not supported."),
        (b"RIFF\0\0\0\0AVI LIST", "The input is a RIFF file that is not a WAV file, such as an AVI video,"),
        (b"RF64\xff\xff\xff\xffWAVE", "The input is an RF64 file (a WAV file for very large sounds),"),
        (b"caff\0\x01\0\0" + bytes(8), "The input is a CAF file,"),
    ],
)
def test_files_of_no_supported_format_are_refused(tmp_path: Path, content: bytes, message: str) -> None:
    path = tmp_path / "song.wav"
    path.write_bytes(content)
    with pytest.raises(UnsupportedFormatError) as caught:
        detect_format(str(path))
    assert str(caught.value).startswith(message)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (id3_tag(bytes(50)) + MP3_FRAME, MP3),
        (id3_tag(bytes(50)) + b"junk", MP3),
        (id3_tag(bytes(50)) + b"fLaC\0\0\0\x22", FLAC),
        (id3_tag(bytes(50), footer=True) + MP3_FRAME, MP3),
        (b"fLaC" + bytes(30), FLAC),
        (b"RIFF\0\0", WAV),
    ],
)
def test_files_are_known_by_their_content(tmp_path: Path, content: bytes, expected: AudioFormat) -> None:
    path = tmp_path / "song.wav"
    path.write_bytes(content)
    assert detect_format(str(path)) == expected


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (b"RIFF\0\0\0\0WAVE", "WAV"),
        (b"FORM\0\0\0\0AIFC", "AIFF-C"),
    ],
)
def test_a_tag_before_audio_that_is_not_mp3_is_refused(tmp_path: Path, content: bytes, name: str) -> None:
    path = tmp_path / "song.mp3"
    path.write_bytes(id3_tag(bytes(50)) + content)
    with pytest.raises(
        UnsupportedFormatError, match=rf"^The file starts with a tag \(ID3\).* holds a {name} file\."
    ):
        detect_format(str(path))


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
@pytest.mark.needs_formats
def test_an_mp3_output_is_refused_with_a_reason(name: str) -> None:
    with pytest.raises(UnsupportedFormatError) as caught:
        output_format(name)
    assert str(caught.value) == (
        "A message hidden with an lsb algorithm cannot be saved as MP3. The lsb algorithms hide bits in the "
        "tiniest details of the samples, and MP3 makes files small by throwing away exactly those details."
    )
    assert caught.value.__notes__ == [
        "Choose an output name that ends in .wav, .flac, or .aiff, or hide with phase, spread_spectrum, "
        "or echo, which can be saved as MP3."
    ]


@pytest.mark.usefixtures("no_soundfile")
def test_without_the_library_only_wav_is_advised() -> None:
    with pytest.raises(UnsupportedFormatError) as caught:
        output_format("secret.mp3")
    assert caught.value.__notes__ == [
        "Choose an output name that ends in .wav. "
        'FLAC and AIFF need an optional library: pip install ".[formats]"'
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


@pytest.mark.parametrize(
    ("channels", "sample_width", "rate", "problem"),
    [
        (0, 2, 44100, "has no channels"),
        (1, 2, 0, "has an invalid sample rate"),
        (8, 2, 2_000_000_000, "has too high a sample rate"),
        (1, 4, 2**30, "has too high a sample rate"),
    ],
)
def test_impossible_sounds_are_refused(channels: int, sample_width: int, rate: int, problem: str) -> None:
    with pytest.raises(UnsupportedFormatError, match=f"^The AIFF file {problem}\\.$"):
        check_sound("AIFF", channels, sample_width, rate)


def test_the_largest_possible_sound_is_allowed() -> None:
    check_sound("WAV", 1, 1, 2**32 - 1)


@pytest.mark.parametrize(
    ("audio_format", "channels", "rate", "problem", "advice"),
    [
        (FLAC, 9, 44100, "FLAC files hold at most 8 channels, and this audio has 9.", ".wav or .aiff"),
        (
            FLAC,
            1,
            655_351,
            "FLAC files hold sample rates up to 655,350 Hz, and this audio has 655,351 Hz.",
            ".wav or .aiff",
        ),
        (AIFF, 32_768, 8000, "AIFF files hold at most 32,767 channels, and this audio has 32,768.", ".wav."),
        (
            AIFF,
            1,
            2**30,
            "AIFF files hold sample rates up to 1,073,741,823 Hz, and this audio has 1,073,741,824 Hz.",
            ".wav.",
        ),
    ],
)
def test_channels_and_rates_a_format_cannot_hold_are_refused(
    audio_format: AudioFormat, channels: int, rate: int, problem: str, advice: str
) -> None:
    with pytest.raises(UnsupportedFormatError) as caught:
        check_writable(audio_format, 2, channels, rate)
    assert str(caught.value) == problem
    assert advice in caught.value.__notes__[0]


@pytest.mark.parametrize(
    ("audio_format", "channels", "rate"), [(FLAC, 8, 655_350), (AIFF, 32_767, 2**30 - 1), (WAV, 40_000, 1)]
)
def test_the_largest_channels_and_rates_are_allowed(
    audio_format: AudioFormat, channels: int, rate: int
) -> None:
    check_writable(audio_format, 2, channels, rate)


@pytest.mark.needs_formats
def test_the_library_is_found() -> None:
    assert has_soundfile()


@pytest.mark.usefixtures("no_soundfile")
def test_the_library_is_missing() -> None:
    assert not has_soundfile()


@pytest.mark.parametrize("name", [".flac", ".WAV", "folder/.aiff", ".mp3", ".aif"])
def test_a_name_that_is_only_an_ending_is_refused(name: str) -> None:
    with pytest.raises(UnsupportedFormatError, match=r"^The output name is only an ending: .*such as song\."):
        output_format(name)


@pytest.mark.parametrize("name", [".secret", "folder/.hidden.wav", ".flac.flac"])
def test_a_hidden_name_with_a_stem_is_allowed(name: str) -> None:
    output_format(name)


@pytest.mark.parametrize("name", ["i.flac ", "i.wav\t", "song "])
def test_a_name_that_ends_with_a_space_is_refused(name: str) -> None:
    with pytest.raises(
        UnsupportedFormatError, match="^The output name ends with a space, which is easy to miss"
    ):
        output_format(name)


@pytest.mark.parametrize(
    ("second_byte", "expected"), [(0xE2, True), (0xF2, True), (0xD2, False), (0xC2, False), (0x62, False)]
)
def test_the_frame_sync_needs_eleven_bits(second_byte: int, expected: bool) -> None:
    assert is_mp3_frame(bytes([0xFF, second_byte, 0x90, 0x00])) == expected


def test_every_byte_of_the_tag_size_counts() -> None:
    assert id3_size(b"ID3\x04\x00\x00\x01\x00\x00\x00") == 10 + (1 << 21)
    assert id3_size(b"ID3\x04\x00\x00\x00\x02\x03\x04") == 10 + (2 << 14) + (3 << 7) + 4
    for position in range(6, 10):
        unsafe = bytearray(b"ID3\x04\x00\x00\x00\x00\x00\x00")
        unsafe[position] = 0x80
        assert id3_size(bytes(unsafe)) == 0


@pytest.mark.parametrize("name", ["map.mp3", "MAP.MP3"])
def test_an_mp3_output_is_allowed_when_the_message_survives_it(name: str) -> None:
    assert output_format(name, mp3=True) == MP3
    with pytest.raises(UnsupportedFormatError):
        output_format(name)


def test_mp3_is_never_allowed_for_other_lossy_formats() -> None:
    with pytest.raises(UnsupportedFormatError, match="cannot be saved as .ogg"):
        output_format("map.ogg", mp3=True)
    assert output_format("map.flac", mp3=True) == FLAC


@pytest.mark.needs_formats
def test_an_mp3_refusal_of_another_sound_says_where_mp3_works() -> None:
    with pytest.raises(UnsupportedFormatError) as caught:
        output_format("difference.mp3", holds_message=False)
    assert str(caught.value).startswith("This file cannot be saved as MP3.")
    assert caught.value.__notes__ == [
        "Choose an output name that ends in .wav, .flac, or .aiff. They keep every sample exactly. "
        "Only hide saves MP3 files: with phase, spread_spectrum, or echo, after it checks that the message "
        "survives."
    ]


@pytest.mark.parametrize(
    "frame_rate", [8_000, 11_025, 12_000, 16_000, 22_050, 24_000, 32_000, 44_100, 48_000]
)
def test_mp3_holds_its_own_sample_rates(frame_rate: int) -> None:
    check_writable(MP3, 2, 2, frame_rate)
    check_writable(MP3, 3, 1, frame_rate)


def test_mp3_refuses_other_sample_rates_and_more_channels() -> None:
    with pytest.raises(UnsupportedFormatError) as caught:
        check_writable(MP3, 2, 1, 96_000)
    assert str(caught.value) == (
        "MP3 files hold only the sample rates 8,000, 11,025, 12,000, 16,000, 22,050, 24,000, 32,000, "
        "44,100, and 48,000 Hz. This audio has 96,000 Hz."
    )
    with pytest.raises(
        UnsupportedFormatError, match="^MP3 files hold at most 2 channels, and this audio has 6"
    ):
        check_writable(MP3, 2, 6, 44_100)


@pytest.mark.parametrize(
    ("name", "audio_format", "mp3", "expected"),
    [
        ("song.mp3", MP3, True, "song.stego.mp3"),
        ("song.MP3", MP3, True, "song.stego.mp3"),
        ("song.mp3", MP3, False, "song.stego.wav"),
        ("song.wav", WAV, True, "song.stego.wav"),
        ("song.flac", FLAC, True, "song.stego.flac"),
        ("song", MP3, True, "song.stego.mp3"),
    ],
)
def test_an_mp3_copy_keeps_its_format_if_it_may(
    name: str, audio_format: AudioFormat, mp3: bool, expected: str
) -> None:
    assert copy_name(name, audio_format, "stego", mp3) == expected
