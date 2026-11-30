"""Write AIFF files, and check the headers of AIFF files, with the standard library alone."""

import math
import struct
from typing import BinaryIO

from audiosteg.errors import UnsupportedFormatError

FLIP_HIGHEST_BIT = bytes(byte ^ 128 for byte in range(256))
COMM_SIZE = 18
SSND_HEADER_SIZE = 8
EXTENDED_BIAS = 16383
EXTENDED_SPECIAL = 0x7FFF
MAX_RATE = 2**30 - 1
MAX_CHUNKS = 1024
WRITE_BLOCK_BYTES = 1 << 20


def pack_extended(value: int) -> bytes:
    """Return a positive whole number as the 80-bit floating point number that AIFF uses for rates."""
    exponent = value.bit_length() - 1
    return struct.pack(">HQ", 16383 + exponent, value << (63 - exponent))


def unpack_extended(data: bytes) -> float:
    """Return an 80-bit floating point number, or NaN for infinity, NaN, and numbers too large to use."""
    sign_and_exponent, mantissa = struct.unpack(">HQ", data)
    exponent = sign_and_exponent & EXTENDED_SPECIAL
    if exponent == EXTENDED_SPECIAL or exponent - EXTENDED_BIAS > 64:
        return math.nan
    value = math.ldexp(mantissa, exponent - EXTENDED_BIAS - 63)
    return -value if sign_and_exponent & 0x8000 else value


def check_aiff_header(source: BinaryIO) -> None:
    """
    Refuse what libsndfile would quietly change: a second COMM chunk, or a rate that is no usable number.

    libsndfile turns an infinite rate into 67,108,864 Hz, a rate of 2**30 Hz or more into 800,000,000 Hz,
    and a rate below 1 into 1 Hz.
    """
    source.seek(12)
    comm_chunks, rates, count = 0, [], 0
    while len(header := source.read(8)) == 8:
        start = source.tell() - 8
        count += 1
        if count > MAX_CHUNKS:
            raise UnsupportedFormatError(f"The AIFF file has more than {MAX_CHUNKS:,} chunks.")
        name, size = struct.unpack(">4sI", header)
        if name == b"COMM":
            comm_chunks += 1
            body = source.read(COMM_SIZE)
            if len(body) == COMM_SIZE:
                rates.append(unpack_extended(body[8:]))
        source.seek(start + 8 + size + size % 2)
    if comm_chunks > 1:
        raise UnsupportedFormatError(
            "The AIFF file has more than one COMM chunk, so its format is not clear."
        )
    if rates and not 1 <= rates[0] <= MAX_RATE:
        raise UnsupportedFormatError("The AIFF file has an invalid sample rate.")


def to_big_endian(frames: bytes | bytearray | memoryview, sample_width: int) -> bytes:
    """
    Return WAV samples in the order AIFF stores them.

    WAV stores the lowest byte first and 8-bit samples without a sign. AIFF stores the highest byte first
    and every sample with a sign.
    """
    if sample_width == 1:
        return bytes(frames).translate(FLIP_HIGHEST_BIT)
    swapped = bytearray(len(frames))
    for position in range(sample_width):
        swapped[position::sample_width] = frames[sample_width - 1 - position :: sample_width]
    return bytes(swapped)


def write_aiff(
    destination: BinaryIO, channels: int, sample_width: int, frame_rate: int, frames: bytes | bytearray
) -> None:
    """
    Write PCM samples in WAV order as an AIFF file.

    An odd number of sample bytes is followed by one padding byte, which the frame count leaves out.
    """
    frame_size = channels * sample_width
    frame_count = len(frames) // frame_size
    size = frame_count * frame_size
    padding = b"\0" * (size % 2)
    ssnd_size = SSND_HEADER_SIZE + size
    form_size = 4 + 8 + COMM_SIZE + 8 + ssnd_size + len(padding)
    destination.write(struct.pack(">4sI4s", b"FORM", form_size, b"AIFF"))
    destination.write(struct.pack(">4sIhIh", b"COMM", COMM_SIZE, channels, frame_count, 8 * sample_width))
    destination.write(pack_extended(frame_rate))
    destination.write(struct.pack(">4sIII", b"SSND", ssnd_size, 0, 0))
    block = WRITE_BLOCK_BYTES // frame_size * frame_size or frame_size
    with memoryview(frames) as view:
        for start in range(0, size, block):
            destination.write(to_big_endian(view[start : start + block], sample_width))
    destination.write(padding)
