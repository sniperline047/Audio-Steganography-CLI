"""Tests for audiosteg/core/mpeg_file.py."""

import io
import math
import random
from typing import Any

import pytest

from audiosteg.core import mpeg_file
from audiosteg.core.audio_format import MP3_RATES
from audiosteg.core.mpeg_file import (
    allowed_bitrates,
    check_bitrate,
    compression_levels,
    decode,
    default_bitrate,
    encode,
    list_numbers,
)
from audiosteg.core.wav_io import AudioData
from audiosteg.errors import MissingLibraryError, UnsupportedFormatError

pytestmark = pytest.mark.needs_formats

MPEG1_KBPS = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
MPEG2_KBPS = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)


def frame_bitrate(data: bytes) -> int:
    """Return the bitrate in the header of the first MPEG frame, after an ID3 tag, without the package."""
    start = 0
    if data[:3] == b"ID3":
        start = 10 + sum(byte << (7 * (3 - place)) for place, byte in enumerate(data[6:10]))
    while not (data[start] == 0xFF and data[start + 1] & 0xE0 == 0xE0):
        start += 1
    version, index = (data[start + 1] >> 3) & 3, data[start + 2] >> 4
    return (MPEG1_KBPS if version == 3 else MPEG2_KBPS)[index]


def tone(frame_rate: int, channels: int, frames: int, sample_width: int = 2) -> AudioData:
    """Return a sound with a different tone in each channel, which slowly gets louder and quieter."""
    loudest = 2 ** (8 * sample_width - 1) * 0.3
    data = bytearray()
    for frame in range(frames):
        for channel in range(channels):
            value = loudest * math.sin(2 * math.pi * 440 * (channel + 1) * frame / frame_rate)
            value *= 0.5 + 0.5 * math.sin(2 * math.pi * 3 * frame / frame_rate)
            number = round(value)
            if sample_width == 1:
                data.append(number + 128)
            else:
                data += number.to_bytes(sample_width, "little", signed=True)
    return AudioData(channels, sample_width, frame_rate, data)


def numbers(audio: AudioData) -> list[list[int]]:
    """Return the 16-bit samples of each channel."""
    values = [
        int.from_bytes(audio.frames[at : at + 2], "little", signed=True)
        for at in range(0, len(audio.frames), 2)
    ]
    return [values[channel :: audio.channels] for channel in range(audio.channels)]


def snr(before: list[int], after: list[int]) -> float:
    """Return how much louder a sound is than what changed, in dB."""
    power = sum(value * value for value in before)
    noise = sum((new - old) ** 2 for old, new in zip(before, after, strict=True))
    return 10 * math.log10(power / noise)


@pytest.mark.parametrize("frame_rate", MP3_RATES)
def test_each_bitrate_is_what_the_mp3_file_says(frame_rate: int) -> None:
    import numpy as np

    sound = np.random.default_rng(1).normal(0, 3000, frame_rate // 4).astype("<i2")
    audio = AudioData(1, 2, frame_rate, bytearray(sound.tobytes()))
    for kbps in compression_levels(frame_rate):
        assert frame_bitrate(encode(audio, kbps)) == kbps, (frame_rate, kbps)


def test_the_bitrates_of_each_kind_of_mp3_file() -> None:
    assert allowed_bitrates(44_100) == list(MPEG1_KBPS[1:])
    assert allowed_bitrates(22_050) == list(MPEG2_KBPS[1:])
    assert allowed_bitrates(11_025) == [8, 16, 24, 32, 40, 48, 56, 64]
    assert allowed_bitrates(48_000, 96) == [96, 112, 128, 160, 192, 224, 256, 320]


def test_every_compression_level_is_below_one_which_libsndfile_refuses() -> None:
    import soundfile

    for frame_rate in MP3_RATES:
        assert all(0 <= level < 1 for level in compression_levels(frame_rate).values())
    with pytest.raises(soundfile.LibsndfileError):
        soundfile.write(
            io.BytesIO(),
            [0.0] * 1000,
            44_100,
            format="MP3",
            subtype="MPEG_LAYER_III",
            compression_level=1.0,
            bitrate_mode="CONSTANT",
        )


@pytest.mark.parametrize(
    ("frame_rate", "expected"), [(44_100, 192), (48_000, 192), (22_050, 160), (8_000, 64)]
)
def test_the_usual_bitrate_is_192_or_the_highest_below_it(frame_rate: int, expected: int) -> None:
    assert default_bitrate(frame_rate) == expected


@pytest.mark.parametrize("channels", [1, 2])
@pytest.mark.parametrize("frame_rate", [22_050, 44_100])
def test_the_decoded_sound_has_the_same_length_and_starts_at_the_same_frame(
    channels: int, frame_rate: int
) -> None:
    import numpy as np

    audio = tone(frame_rate, channels, frame_rate + 123)
    decoded = decode(encode(audio, 128))
    assert (decoded.channels, decoded.sample_width, decoded.frame_rate) == (channels, 2, frame_rate)
    assert len(decoded.frames) == len(audio.frames)
    before, after = (np.array(numbers(sound)[0], dtype=float) for sound in (audio, decoded))
    middle = slice(2000, len(before) - 2000)
    shifts = range(-20, 21)
    scores = [float(np.dot(before[middle], np.roll(after, -shift)[middle])) for shift in shifts]
    assert shifts[scores.index(max(scores))] == 0


def test_16_bit_stereo_is_encoded_from_floating_point_numbers() -> None:
    audio = tone(44_100, 2, 44_100)
    decoded = decode(encode(audio, 192))
    for before, after in zip(numbers(audio), numbers(decoded), strict=True):
        assert snr(before, after) > 20


@pytest.mark.parametrize("sample_width", [1, 3, 4])
def test_other_sample_widths_are_encoded_at_their_level(sample_width: int) -> None:
    audio = tone(44_100, 1, 22_050, sample_width)
    decoded = decode(encode(audio, 192))
    assert decoded.sample_width == 2
    expected = numbers(decode(encode(tone(44_100, 1, 22_050), 192)))[0]
    assert snr(expected, numbers(decoded)[0]) > 20


def test_the_same_sound_gives_the_same_bytes() -> None:
    audio = tone(44_100, 2, 30_000)
    assert encode(audio, 128) == encode(audio, 128)


def test_a_long_sound_is_encoded_a_block_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mpeg_file, "BLOCK_FRAMES", 1000)
    audio = tone(22_050, 1, 5500)
    data = encode(audio, 64)
    monkeypatch.setattr(mpeg_file, "BLOCK_FRAMES", 1 << 16)
    assert data == encode(audio, 64)


def test_decoding_reads_from_the_start_without_jumping(monkeypatch: pytest.MonkeyPatch) -> None:
    import soundfile

    data = encode(tone(22_050, 2, 30_000), 96)
    seek = soundfile.SoundFile.seek

    def stay(self: Any, frames: int, whence: int = io.SEEK_SET) -> int:
        here: int = seek(self, 0, io.SEEK_CUR)
        assert (frames, whence) in ((0, io.SEEK_CUR), (here, io.SEEK_SET))
        position: int = seek(self, frames, whence)
        return position

    monkeypatch.setattr(soundfile.SoundFile, "seek", stay)
    assert len(decode(data).frames) == 30_000 * 4


def test_an_encoder_error_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    import soundfile

    class Broken(soundfile.SoundFile):  # type: ignore[misc]
        def write(self, data: Any) -> None:
            raise soundfile.LibsndfileError(1, "")

    monkeypatch.setattr(soundfile, "SoundFile", Broken)
    with pytest.raises(UnsupportedFormatError, match="^The MP3 file could not be written: "):
        encode(tone(44_100, 1, 100), 128)


@pytest.mark.parametrize(
    ("kbps", "frame_rate", "lowest", "message"),
    [
        (100, 44_100, 0, "At 44,100 Hz, MP3 files can be saved at 32, 40, 48, 56, 64, 80, 96, 112, 128, "),
        (
            192,
            22_050,
            96,
            "At 22,050 Hz, MP3 files can be saved at 96, 112, 128, 144, and 160 kbps, not 192.",
        ),
        (64, 8_000, 96, "At 8,000 Hz, MP3 files have at most 64 kbps, and MP3 files needs at least 96"),
        (64, 44_000, 0, "MP3 files cannot have a sample rate of 44,000 Hz."),
    ],
)
def test_a_bitrate_that_cannot_be_used_is_refused(
    kbps: int, frame_rate: int, lowest: int, message: str
) -> None:
    with pytest.raises(UnsupportedFormatError) as caught:
        check_bitrate(kbps, frame_rate, lowest)
    assert str(caught.value).startswith(message)


def test_the_refusal_names_what_is_saved() -> None:
    with pytest.raises(UnsupportedFormatError, match="^At 44,100 Hz, echo can be saved at 96, ") as caught:
        check_bitrate(64, 44_100, 96, "echo")
    assert caught.value.__notes__ == [
        "Choose 96 kbps or more, or hide with phase, which can be saved at 64 kbps."
    ]
    with pytest.raises(UnsupportedFormatError) as unknown:
        check_bitrate(100, 44_100, 96, "spread_spectrum")
    assert not hasattr(unknown.value, "__notes__")
    check_bitrate(64, 44_100, 64, "phase")


def test_numbers_are_listed_in_words() -> None:
    assert list_numbers([64]) == "64"
    assert list_numbers([64, 96]) == "64 and 96"
    assert list_numbers([1000, 2000, 3000]) == "1,000, 2,000, and 3,000"


@pytest.mark.usefixtures("no_soundfile")
def test_encoding_needs_the_library() -> None:
    with pytest.raises(MissingLibraryError, match="^MP3 files need an optional library"):
        encode(AudioData(1, 2, 44_100, bytearray(random.Random(1).randbytes(200))), 128)


def test_only_a_low_bitrate_loses_the_place_of_the_sound() -> None:
    assert not mpeg_file.keeps_place(44_100, 1, 48)
    assert mpeg_file.keeps_place(44_100, 1, 56)
    assert mpeg_file.lowest_in_place(44_100, 2, 96) == 96


def test_a_shorter_decoded_sound_is_refused_with_the_lowest_bitrate_that_works(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    audio = tone(44_100, 1, 4000)
    decode_bytes = mpeg_file.decode

    def shorter(data: bytes) -> AudioData:
        decoded = decode_bytes(data)
        return decoded._replace(frames=decoded.frames[:-20])

    monkeypatch.setattr(mpeg_file, "decode", shorter)
    with pytest.raises(UnsupportedFormatError) as caught:
        mpeg_file.round_trip(audio, 128)
    assert str(caught.value) == (
        "At 128 kbps, the MP3 encoder cannot write the tag that keeps the sound in place, so it would come "
        "back 10 frames shorter and shifted, and every message would be lost."
    )


def test_a_low_bitrate_names_the_lowest_that_keeps_the_place() -> None:
    with pytest.raises(UnsupportedFormatError, match="frames longer and shifted.* Use 56 kbps or more.$"):
        mpeg_file.round_trip(tone(44_100, 1, 4000), 32)


def test_encoding_refuses_a_bitrate_that_the_rate_cannot_have() -> None:
    with pytest.raises(UnsupportedFormatError, match="^At 22,050 Hz, MP3 files can be saved at "):
        encode(tone(22_050, 1, 1000), 192)


@pytest.mark.parametrize(
    ("measured", "lowest", "expected"),
    [(64.5, 0, 64), (55.0, 0, 56), (55.0, 96, 96), (70.0, 0, 80), (400.0, 0, 320)],
)
def test_a_measured_bitrate_rounds_up_to_one_that_mp3_files_have(
    measured: float, lowest: int, expected: int
) -> None:
    assert mpeg_file.bitrate_like(measured, 44_100, lowest) == expected


def test_the_bitrate_of_an_mp3_file_is_measured_without_its_tag(tmp_path: Any, make_sound: Any) -> None:
    import wave

    path = make_sound("song.mp3", bytes(2 * 44_100 * 4), sample_width=2, frame_rate=44_100)
    plain = path.read_bytes()
    measured = mpeg_file.measured_bitrate(str(path))
    assert measured is not None and measured > 0
    tagged = tmp_path / "tagged.mp3"
    tagged.write_bytes(b"ID3\x04\x00\x00\x00\x00\x10\x00" + bytes(2048) + plain)
    assert mpeg_file.measured_bitrate(str(tagged)) == pytest.approx(measured)
    other = tmp_path / "other.wav"
    with wave.open(str(other), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(bytes(100))
    assert mpeg_file.measured_bitrate(str(other)) is None


def test_the_note_about_phase_only_comes_when_phase_could_help() -> None:
    with pytest.raises(UnsupportedFormatError) as low:
        check_bitrate(56, 44_100, 96, "spread_spectrum")
    assert low.value.__notes__ == [
        "Choose 96 kbps or more, or hide with phase, which can be saved at 64 kbps."
    ]
    with pytest.raises(UnsupportedFormatError) as phase:
        check_bitrate(56, 44_100, 64, "phase")
    assert not hasattr(phase.value, "__notes__")
    with pytest.raises(UnsupportedFormatError) as rate:
        check_bitrate(64, 8_000, 96, "echo")
    assert rate.value.__notes__ == [
        "Hide with phase, which can be saved at 64 kbps, or choose an output name that ends in .wav, "
        ".flac, or .aiff."
    ]


def test_an_mp3_file_without_sound_has_no_bitrate(
    tmp_path: Any, make_sound: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.wav_io import AudioSize

    path = make_sound("song.mp3", bytes(2000), sample_width=2, frame_rate=44_100)
    monkeypatch.setattr(mpeg_file, "measure_input", lambda path: AudioSize(0, 1, 44_100))
    assert mpeg_file.measured_bitrate(str(path)) is None
