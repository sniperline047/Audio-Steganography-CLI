"""Tests for audiosteg/algorithms/spread_spectrum.py."""

import hashlib
import math
import random
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import pack

from audiosteg import decode, encode
from audiosteg.algorithms.spread_spectrum import PUBLIC_SEED, SPREAD_SPECTRUM, chip_pattern
from audiosteg.core.protection import protect

pytestmark = pytest.mark.needs_signal

BLOCK = 1024


def noise(frames: int, seed: int = 1, loudness: int = 6000) -> list[int]:
    chooser = random.Random(seed)
    return [chooser.randint(-loudness, loudness) for _ in range(frames)]


def independent_chips(seed: bytes, block: int) -> list[int]:
    """Return the chips of a block as the documentation says, without the package."""
    data = hashlib.shake_256(seed + block.to_bytes(4, "big")).digest(BLOCK // 8)
    return [1 - 2 * int(digit) for byte in data for digit in f"{byte:08b}"]


def independent_spread(samples: list[int], bits: list[int], level: float) -> list[int]:
    """Add the patterns as the documentation says, without the package."""
    result = list(samples)
    for block, bit in enumerate(bits):
        part = samples[block * BLOCK : (block + 1) * BLOCK]
        loudness = math.sqrt(sum(value * value for value in part) / BLOCK)
        size = max(level * loudness, 1.0) * (1 if bit else -1)
        for index, chip in enumerate(independent_chips(PUBLIC_SEED, block)):
            frame = block * BLOCK + index
            result[frame] = round(samples[frame] + size * chip)
    return result


def independent_bits(samples: list[int], blocks: int) -> list[int]:
    """Read bits as the documentation says, with NumPy for the Fourier transform only."""
    import numpy as np

    bits = []
    for block in range(blocks):
        spectrum = np.fft.rfft(np.array(samples[block * BLOCK : (block + 1) * BLOCK], dtype=float))
        pattern = np.fft.rfft(np.array(independent_chips(PUBLIC_SEED, block), dtype=float))
        total = sum(
            (value * pattern_value.conjugate()).real / abs(value)
            for value, pattern_value in zip(spectrum, pattern, strict=True)
            if abs(value) > 0
        )
        bits.append(int(total > 0))
    return bits


def container(message: bytes) -> bytes:
    content = b"ASTG\x01\x00" + len(message).to_bytes(4, "big") + message
    return content + zlib.crc32(content).to_bytes(4, "big")


def bits_of(data: bytes) -> list[int]:
    return [int(digit) for byte in data for digit in f"{byte:08b}"]


def test_the_chips_are_the_documented_ones() -> None:
    assert chip_pattern(PUBLIC_SEED, 3, BLOCK).tolist() == independent_chips(PUBLIC_SEED, 3)
    assert chip_pattern(b"key", 0, 16).tolist() == independent_chips(b"key", 0)[:16]
    assert PUBLIC_SEED == b"audiosteg spread 1"
    assert chip_pattern(PUBLIC_SEED, 0, BLOCK).tolist() != chip_pattern(PUBLIC_SEED, 1, BLOCK).tolist()


def test_the_strengths_and_blocks_are_the_documented_ones() -> None:
    assert SPREAD_SPECTRUM.levels == (0.02, 0.05, 0.1, 0.2)
    assert (SPREAD_SPECTRUM.block_frames, SPREAD_SPECTRUM.history_frames, SPREAD_SPECTRUM.tail_frames) == (
        1024,
        0,
        0,
    )


def test_a_file_of_another_program_is_read(make_samples: Callable[..., Path]) -> None:
    bits = bits_of(protect(container(b"Hello")))
    changed = independent_spread(noise(len(bits) * BLOCK), bits, 0.1)
    path = str(make_samples("other.wav", changed))
    assert decode(path, SPREAD_SPECTRUM) == "Hello"
    assert decode(path) == "Hello"


def test_another_program_reads_and_makes_the_same(
    make_samples: Callable[..., Path], read_frames: Callable[[Path], bytes], tmp_path: Path
) -> None:
    bits = bits_of(protect(container(b"Hi")))
    samples = noise(len(bits) * BLOCK + 500, seed=2)
    output = tmp_path / "output.wav"
    encode(str(make_samples("input.wav", samples)), str(output), "Hi", SPREAD_SPECTRUM)
    expected = independent_spread(samples, bits, 0.1)
    assert read_frames(output) == pack(expected, 16)
    assert independent_bits(expected, 40) == bits[:40]


def test_blocks_are_read_like_another_program_reads_them() -> None:
    import numpy as np

    samples = independent_spread(noise(12 * BLOCK, seed=3, loudness=200), [1, 0] * 6, 0.02)
    samples[:BLOCK] = [0] * BLOCK
    blocks = np.array(samples, dtype=np.float64).reshape(12, BLOCK)
    assert SPREAD_SPECTRUM.read_bits(blocks) == independent_bits(samples, 12)


def test_upside_down_sound_swaps_the_two_numbers_of_each_block() -> None:
    import numpy as np

    samples = independent_spread(noise(6 * BLOCK, seed=4, loudness=200), [1, 0, 0, 1, 1, 0], 0.02)
    blocks = np.array(samples, dtype=np.float64).reshape(6, BLOCK)
    assert SPREAD_SPECTRUM.reads_a_sign
    assert (
        SPREAD_SPECTRUM.find_signs(-blocks).tolist() == SPREAD_SPECTRUM.find_signs(blocks)[:, ::-1].tolist()
    )
    assert SPREAD_SPECTRUM.read_bits(-blocks) == [1 - bit for bit in SPREAD_SPECTRUM.read_bits(blocks)]


def test_silence_carries_the_smallest_change(make_samples: Callable[..., Path], tmp_path: Path) -> None:
    source = make_samples("silence.wav", [0] * (52 * 8 * BLOCK))
    encode(str(source), str(tmp_path / "output.wav"), "Quiet", SPREAD_SPECTRUM)
    assert decode(str(tmp_path / "output.wav")) == "Quiet"


def test_silence_without_any_change_has_no_bits() -> None:
    import numpy as np

    signs = SPREAD_SPECTRUM.find_signs(np.zeros((2, BLOCK)), 5)
    assert signs.tolist() == [[0.0, 0.0], [0.0, 0.0]]
    assert SPREAD_SPECTRUM.find_signs(np.zeros((0, BLOCK))).shape == (0, 2)


def test_the_change_follows_the_loudness_of_each_block() -> None:
    import numpy as np

    sound = np.concatenate([np.full(BLOCK, 1000.0), np.zeros(BLOCK)])
    shared = SPREAD_SPECTRUM.prepare(0, 2 * BLOCK, np.array([1.0, 0.0]))
    change = SPREAD_SPECTRUM.change(sound, shared, 0.05)
    assert np.abs(change[:BLOCK]).tolist() == [50.0] * BLOCK
    assert np.abs(change[BLOCK:]).tolist() == [1.0] * BLOCK
    assert change[BLOCK:].tolist() == (-chip_pattern(PUBLIC_SEED, 1, BLOCK)).tolist()
    assert (
        SPREAD_SPECTRUM.make_change(sound, shared).tolist()
        == (1000 * shared[:BLOCK]).tolist() + [0.0] * BLOCK
    )


def test_a_passphrase_decides_the_patterns_after_the_salt() -> None:
    keyed = SPREAD_SPECTRUM.with_pattern(b"key")
    assert (keyed.prefix_size, keyed.stored_size(100), keyed.public_blocks) == (32, 84, 256)
    assert (SPREAD_SPECTRUM.prefix_size, SPREAD_SPECTRUM.stored_size(100)) == (0, 100)
    assert keyed.chips(255).tolist() == independent_chips(PUBLIC_SEED, 255)
    assert keyed.chips(256).tolist() == independent_chips(b"key", 256)


@pytest.mark.parametrize(
    ("blocks", "plain", "encrypted"), [(1653, 86 + 14, 46 + 54), (368, 14, 0), (911, 53, 53), (912, 54, 54)]
)
def test_the_room_with_and_without_a_passphrase(blocks: int, plain: int, encrypted: int) -> None:
    frames = blocks * BLOCK
    assert SPREAD_SPECTRUM.largest_container(frames) == plain
    assert SPREAD_SPECTRUM.largest_container(frames, encrypted=True) == encrypted
    assert SPREAD_SPECTRUM.with_pattern(b"").largest_container(frames) == encrypted
    if encrypted:
        needed = SPREAD_SPECTRUM.needed_frames(encrypted, encrypted=True)
        assert needed <= frames
        assert SPREAD_SPECTRUM.largest_container(needed - 1, encrypted=True) < encrypted
    if plain:
        assert SPREAD_SPECTRUM.needed_frames(plain) <= frames


def test_flattening_the_spectrum_reads_a_faint_pattern_under_loud_low_notes() -> None:
    import numpy as np

    chooser = np.random.default_rng(4)
    blocks = 200
    walk = np.cumsum(chooser.normal(0, 30, blocks * BLOCK))
    cover = walk - np.convolve(walk, np.ones(4096) / 4096, "same")
    bits = chooser.integers(0, 2, blocks).astype(np.float64)
    changed = np.rint(
        cover + SPREAD_SPECTRUM.change(cover, SPREAD_SPECTRUM.prepare(0, blocks * BLOCK, bits), 0.02)
    )
    rows = changed.reshape(blocks, BLOCK)
    flattened = np.array(SPREAD_SPECTRUM.read_bits(rows))
    patterns = np.stack([SPREAD_SPECTRUM.chips(number) for number in range(blocks)])
    unflattened = (rows * patterns).sum(axis=1) > 0
    assert np.mean(flattened != bits) <= 0.02
    assert np.mean(unflattened != bits) >= 0.15


def test_an_encrypted_container_counts_its_salt_apart() -> None:
    from audiosteg.core.protection import protected_size

    keyed = (32 + protected_size(131 - 16)) * 8 * BLOCK
    assert SPREAD_SPECTRUM.needed_frames(131, encrypted=True) == keyed
    assert SPREAD_SPECTRUM.needed_frames(131) == protected_size(131) * 8 * BLOCK != keyed


def test_an_older_echo_message_that_would_be_found_first_is_refused(
    make_samples: Callable[..., Path], tmp_path: Path
) -> None:
    from audiosteg.algorithms.echo import ECHO
    from audiosteg.errors import UnsuitableAudioError

    assert ECHO in SPREAD_SPECTRUM.earlier
    source, echoed = make_samples("input.wav", noise(500 * BLOCK, seed=5)), tmp_path / "echo.wav"
    encode(str(source), str(echoed), "old", ECHO)
    with pytest.raises(UnsuitableAudioError, match="Echo"):
        encode(str(echoed), str(tmp_path / "output.wav"), "new", SPREAD_SPECTRUM)
