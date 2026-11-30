"""Write AIFF files with the standard library alone."""

import struct
from typing import BinaryIO

FLIP_HIGHEST_BIT = bytes(byte ^ 128 for byte in range(256))
COMM_SIZE = 18
SSND_HEADER_SIZE = 8


def pack_extended(value: int) -> bytes:
    """Return a positive whole number as the 80-bit floating point number that AIFF uses for rates."""
    exponent = value.bit_length() - 1
    return struct.pack(">HQ", 16383 + exponent, value << (63 - exponent))


def to_big_endian(frames: bytes | bytearray, sample_width: int) -> bytes:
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
    data = to_big_endian(frames, sample_width)
    frame_count = len(data) // (channels * sample_width)
    padding = b"\0" * (len(data) % 2)
    ssnd_size = SSND_HEADER_SIZE + len(data)
    form_size = 4 + 8 + COMM_SIZE + 8 + ssnd_size + len(padding)
    destination.write(struct.pack(">4sI4s", b"FORM", form_size, b"AIFF"))
    destination.write(struct.pack(">4sIhIh", b"COMM", COMM_SIZE, channels, frame_count, 8 * sample_width))
    destination.write(pack_extended(frame_rate))
    destination.write(struct.pack(">4sIII", b"SSND", ssnd_size, 0, 0))
    destination.write(data)
    destination.write(padding)
