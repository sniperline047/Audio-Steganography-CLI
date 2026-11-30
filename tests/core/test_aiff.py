"""Tests for audiosteg/core/aiff.py."""

import io
import random
import struct

import pytest

from audiosteg.core.aiff import pack_extended, to_big_endian, write_aiff


def unpack_extended(data: bytes) -> float:
    """Read an 80-bit floating point number, as the AIFF specification describes it."""
    exponent, mantissa = struct.unpack(">HQ", data)
    return mantissa * 2.0 ** ((exponent & 0x7FFF) - 16383 - 63)


@pytest.mark.parametrize("rate", [1, 8000, 11025, 22050, 44100, 48000, 96000, 192000, 2**32 - 1])
def test_rates_are_80_bit_numbers(rate: int) -> None:
    packed = pack_extended(rate)
    assert len(packed) == 10
    assert unpack_extended(packed) == rate


def test_44100_matches_the_bytes_that_other_programs_write() -> None:
    assert pack_extended(44100) == bytes.fromhex("400eac44000000000000")


def test_8_bit_samples_get_a_sign() -> None:
    assert to_big_endian(bytes([0, 127, 128, 255]), 1) == bytes([0x80, 0xFF, 0x00, 0x7F])


@pytest.mark.parametrize(
    ("sample_width", "frames", "expected"),
    [
        (2, bytes.fromhex("0180ff7f"), bytes.fromhex("80017fff")),
        (3, bytes.fromhex("010203aabbcc"), bytes.fromhex("030201ccbbaa")),
        (4, bytes.fromhex("0102030405060708"), bytes.fromhex("0403020108070605")),
    ],
)
def test_wider_samples_start_with_the_highest_byte(sample_width: int, frames: bytes, expected: bytes) -> None:
    assert to_big_endian(frames, sample_width) == expected


def chunks(data: bytes) -> dict[bytes, bytes]:
    """Split an AIFF file into its chunks, checking the sizes on the way."""
    name, size, kind = struct.unpack(">4sI4s", data[:12])
    assert (name, kind, size) == (b"FORM", b"AIFF", len(data) - 8)
    found, position = {}, 12
    while position < len(data):
        name, size = struct.unpack(">4sI", data[position : position + 8])
        found[name] = data[position + 8 : position + 8 + size]
        position += 8 + size + size % 2
    assert position == len(data)
    return found


@pytest.mark.parametrize("sample_width", [1, 2, 3, 4])
@pytest.mark.parametrize("channels", [1, 2, 3])
@pytest.mark.parametrize("frame_count", [0, 1, 5, 6])
def test_the_header_describes_the_samples(sample_width: int, channels: int, frame_count: int) -> None:
    frames = random.Random(5).randbytes(sample_width * channels * frame_count)
    destination = io.BytesIO()
    write_aiff(destination, channels, sample_width, 22050, frames)
    found = chunks(destination.getvalue())
    comm = struct.unpack(">hIh", found[b"COMM"][:8])
    assert comm == (channels, frame_count, 8 * sample_width)
    assert unpack_extended(found[b"COMM"][8:]) == 22050
    assert found[b"SSND"] == bytes(8) + to_big_endian(frames, sample_width)


def test_an_odd_size_gets_a_padding_byte_that_is_not_a_frame() -> None:
    destination = io.BytesIO()
    write_aiff(destination, 1, 1, 8000, bytes([128, 129, 0, 254, 255]))
    data = destination.getvalue()
    assert data.endswith(bytes([0x00, 0x01, 0x80, 0x7E, 0x7F, 0x00]))
    assert struct.unpack(">I", data[42:46]) == (8 + 5,)
    assert struct.unpack(">I", data[22:26]) == (5,)
    assert len(data) % 2 == 0


@pytest.mark.needs_formats
@pytest.mark.parametrize("sample_width", [1, 2, 3, 4])
@pytest.mark.parametrize("channels", [1, 2, 3])
@pytest.mark.parametrize("frame_count", [1, 5, 1001])
def test_soundfile_reads_every_sample_back(sample_width: int, channels: int, frame_count: int) -> None:
    import soundfile

    frames = random.Random(9).randbytes(sample_width * channels * frame_count)
    destination = io.BytesIO()
    write_aiff(destination, channels, sample_width, 44100, frames)
    with soundfile.SoundFile(io.BytesIO(destination.getvalue())) as written:
        assert (written.format, written.channels, written.samplerate) == ("AIFF", channels, 44100)
        assert written.frames == frame_count
        values = written.read(dtype="int32", always_2d=True)
    shifted = values.astype("<i4") >> (32 - 8 * sample_width)
    if sample_width == 1:
        read_back = (shifted + 128).astype("u1").tobytes()
    else:
        read_back = shifted.view("u1").reshape(-1, 4)[:, :sample_width].tobytes()
    assert read_back == frames
