"""Tests for audiosteg/core/aiff.py."""

import io
import math
import random
import struct

import pytest

from audiosteg.core import aiff
from audiosteg.core.aiff import check_aiff_header, pack_extended, to_big_endian, unpack_extended, write_aiff
from audiosteg.errors import UnsupportedFormatError

INFINITY = struct.pack(">HQ", 0x7FFF, 0)
NAN = struct.pack(">HQ", 0x7FFF, 0xC000000000000000)
DENORMAL = struct.pack(">HQ", 0, 1)
NEGATIVE = struct.pack(">HQ", 0x8000 | (16383 + 15), 44100 << 48)
HUGE = struct.pack(">HQ", 16383 + 996, 1 << 63)
HALF = struct.pack(">HQ", 16383 - 1, 1 << 63)
FRACTION = struct.pack(">HQ", 16383 + 14, int(22254.545454 * 2 ** (63 - 14)))


def chunk(name: bytes, body: bytes) -> bytes:
    """Build one AIFF chunk, with a pad byte after an odd body."""
    return name + struct.pack(">I", len(body)) + body + b"\0" * (len(body) % 2)


def comm(rate: bytes = pack_extended(44100), channels: int = 1, bits: int = 16) -> bytes:
    """Build a COMM chunk."""
    return chunk(b"COMM", struct.pack(">hIh", channels, 4, bits) + rate)


def aiff_file(*chunks: bytes, kind: bytes = b"AIFF") -> io.BytesIO:
    """Build an AIFF file from chunks."""
    body = kind + b"".join(chunks)
    return io.BytesIO(b"FORM" + struct.pack(">I", len(body)) + body)


@pytest.mark.parametrize("rate", [1, 8000, 11025, 22050, 44100, 48000, 96000, 192000, 2**30 - 1, 2**32 - 1])
def test_rates_are_80_bit_numbers(rate: int) -> None:
    packed = pack_extended(rate)
    assert len(packed) == 10
    assert unpack_extended(packed) == rate


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (DENORMAL, 2.0**-16445),
        (NEGATIVE, -44100.0),
        (HALF, 0.5),
        (struct.pack(">HQ", 16383 + 64, 1 << 63), 2.0**64),
    ],
)
def test_80_bit_numbers_are_read(data: bytes, expected: float) -> None:
    assert unpack_extended(data) == expected


@pytest.mark.parametrize("data", [INFINITY, NAN, HUGE, struct.pack(">HQ", 0x7FFE, 1 << 63)])
def test_numbers_that_cannot_be_rates_are_not_a_number(data: bytes) -> None:
    assert math.isnan(unpack_extended(data))


@pytest.mark.parametrize("rate", [pack_extended(8000), pack_extended(2**30 - 1), FRACTION])
@pytest.mark.parametrize("kind", [b"AIFF", b"AIFC"])
def test_a_usable_header_is_accepted(rate: bytes, kind: bytes) -> None:
    check_aiff_header(aiff_file(chunk(b"NAME", b"odd"), comm(rate), chunk(b"SSND", bytes(16)), kind=kind))


@pytest.mark.parametrize(
    "rate", [INFINITY, NAN, DENORMAL, NEGATIVE, HUGE, HALF, bytes(10), pack_extended(2**32)]
)
def test_a_rate_that_libsndfile_would_change_is_refused(rate: bytes) -> None:
    with pytest.raises(UnsupportedFormatError, match=r"^The AIFF file has an invalid sample rate\.$"):
        check_aiff_header(aiff_file(comm(rate), chunk(b"SSND", bytes(16))))


def test_two_comm_chunks_are_refused() -> None:
    with pytest.raises(UnsupportedFormatError, match="more than one COMM chunk"):
        check_aiff_header(aiff_file(comm(), chunk(b"SSND", bytes(16)), comm(pack_extended(8000), 2, 24)))


def test_a_short_comm_chunk_is_left_to_libsndfile() -> None:
    check_aiff_header(aiff_file(b"COMM" + struct.pack(">I", 18) + bytes(4)))


def test_endless_chunks_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aiff, "MAX_CHUNKS", 3)
    check_aiff_header(aiff_file(comm(), chunk(b"NAME", b""), chunk(b"SSND", bytes(16))))
    with pytest.raises(UnsupportedFormatError, match="^The AIFF file has more than 3 chunks\\.$"):
        check_aiff_header(aiff_file(comm(), *[chunk(b"NAME", b"")] * 3))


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


def test_large_sounds_are_written_a_block_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aiff, "WRITE_BLOCK_BYTES", 7)
    frames = random.Random(2).randbytes(3 * 2 * 11)
    destination = io.BytesIO()
    write_aiff(destination, 2, 3, 8000, frames)
    assert chunks(destination.getvalue())[b"SSND"] == bytes(8) + to_big_endian(frames, 3)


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


def test_the_padding_of_an_odd_chunk_is_skipped_before_comm() -> None:
    with pytest.raises(UnsupportedFormatError, match="invalid sample rate"):
        check_aiff_header(aiff_file(chunk(b"NAME", b"odd"), comm(INFINITY), chunk(b"SSND", bytes(16))))
