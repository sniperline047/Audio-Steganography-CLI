"""Tests for audiosteg/algorithms/phase.py."""

import cmath
import hashlib
import math
import random
import zlib
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import pack

from audiosteg import decode, encode
from audiosteg.algorithms.phase import PHASE
from audiosteg.core.protection import protect

pytestmark = pytest.mark.needs_signal

BLOCK = 256
USED = range(16, 32)


def noise(frames: int, seed: int = 1, loudness: int = 6000) -> list[int]:
    chooser = random.Random(seed)
    return [chooser.randint(-loudness, loudness) for _ in range(frames)]


def independent_turns() -> list[int]:
    """Return +1 or -1 for each used frequency, as the documentation says."""
    data = hashlib.shake_256(b"audiosteg phase 1" + bytes(4)).digest(2)
    return [1 - 2 * int(digit) for byte in data for digit in f"{byte:08b}"]


def fourier(part: list[float], index: int) -> complex:
    """Return one value of the discrete Fourier transform."""
    return sum(value * cmath.exp(-2j * math.pi * index * frame / BLOCK) for frame, value in enumerate(part))


def fade(frame: int) -> float:
    """Return how much of the change is kept at a frame of a block."""
    position = min(frame, BLOCK - 1 - frame)
    return 0.5 - 0.5 * math.cos(math.pi * position / 32) if position < 32 else 1.0


def independent_phase(samples: list[int], bits: list[int], margin: float) -> list[int]:
    """Turn phases as the documentation says, without the package."""
    result = list(samples)
    limit = math.radians(90 - margin)
    for block, bit in enumerate(bits):
        part = samples[block * BLOCK : (block + 1) * BLOCK]
        differences = {}
        for index, turn in zip(USED, independent_turns(), strict=True):
            old = fourier(part, index)
            wanted = 1j * (1 if bit else -1) * turn
            apart = max(-limit, min(limit, cmath.phase(old * wanted.conjugate())))
            differences[index] = abs(old) * wanted * cmath.exp(1j * apart) - old
        for frame in range(BLOCK):
            change = sum(
                2 * (difference * cmath.exp(2j * math.pi * index * frame / BLOCK)).real
                for index, difference in differences.items()
            )
            result[block * BLOCK + frame] = round(part[frame] + change / BLOCK * fade(frame))
    return result


def independent_bits(samples: list[int], blocks: int) -> list[int]:
    """Read bits as the documentation says, without the package."""
    bits = []
    for block in range(blocks):
        part = [float(value) for value in samples[block * BLOCK : (block + 1) * BLOCK]]
        total = 0.0
        for index, turn in zip(USED, independent_turns(), strict=True):
            value = fourier(part, index)
            if abs(value) > 0:
                total += turn * value.imag / abs(value)
        bits.append(int(total > 0))
    return bits


def container(message: bytes) -> bytes:
    content = b"ASTG\x01\x00" + len(message).to_bytes(4, "big") + message
    return content + zlib.crc32(content).to_bytes(4, "big")


def bits_of(data: bytes) -> list[int]:
    return [int(digit) for byte in data for digit in f"{byte:08b}"]


def test_the_parameters_are_the_documented_ones() -> None:
    assert PHASE.levels == (5.0, 30.0, 60.0, 90.0)
    assert (PHASE.block_frames, PHASE.first_bin, PHASE.bins, PHASE.fade_frames) == (256, 16, 16, 32)
    assert PHASE.turns().tolist() == independent_turns()
    assert sorted(set(independent_turns())) == [-1, 1]


def test_a_file_of_another_program_is_read(make_samples: Callable[..., Path]) -> None:
    bits = bits_of(protect(container(b"Hey")))
    changed = independent_phase(noise(len(bits) * BLOCK), bits, 30)
    path = str(make_samples("other.wav", changed))
    assert decode(path, PHASE) == "Hey"
    assert decode(path) == "Hey"


def test_another_program_reads_and_makes_the_same(
    make_samples: Callable[..., Path], read_frames: Callable[[Path], bytes], tmp_path: Path
) -> None:
    bits = bits_of(protect(container(b"")))
    samples = noise(len(bits) * BLOCK + 100, seed=2)
    output = tmp_path / "output.wav"
    encode(str(make_samples("input.wav", samples)), str(output), "", PHASE)
    expected = independent_phase(samples, bits, 5)
    assert read_frames(output) == pack(expected, 16)
    assert independent_bits(expected, 24) == bits[:24]


def test_blocks_are_read_like_another_program_reads_them() -> None:
    import numpy as np

    samples = noise(6 * BLOCK, seed=3, loudness=200)
    samples[:BLOCK] = [0] * BLOCK
    blocks = np.array(samples, dtype=np.float64).reshape(6, BLOCK)
    assert PHASE.read_bits(blocks) == independent_bits(samples, 6)
    assert PHASE.find_signs(np.zeros((0, BLOCK))).shape == (0, 2)


def test_upside_down_sound_swaps_the_two_numbers_of_each_block() -> None:
    import numpy as np

    blocks = np.array(noise(6 * BLOCK, seed=4, loudness=200), dtype=np.float64).reshape(6, BLOCK)
    assert PHASE.reads_a_sign
    assert PHASE.find_signs(-blocks).tolist() == PHASE.find_signs(blocks)[:, ::-1].tolist()


def test_a_change_turns_each_phase_only_to_its_limit_and_keeps_every_size() -> None:
    import numpy as np

    unfaded = replace(PHASE, fade_frames=0)
    sound = np.array(noise(4 * BLOCK, seed=4), dtype=np.float64)
    shared = PHASE.prepare(0, 4 * BLOCK, np.array([1.0, 0.0, 1.0, 0.0]))
    assert shared.tolist() == [1.0, -1.0, 1.0, -1.0]
    before = np.fft.rfft(sound.reshape(4, BLOCK), axis=1)
    wanted = 1j * shared[:, None] * PHASE.turns()
    for margin in PHASE.levels:
        after = np.fft.rfft((sound + unfaded.change(sound, shared, margin)).reshape(4, BLOCK), axis=1)
        assert np.abs(after) == pytest.approx(np.abs(before))
        apart = np.degrees(np.abs(np.angle(after[:, PHASE.used] * np.conj(wanted))))
        assert apart.max() <= 90 - margin + 1e-6
        untouched = np.degrees(np.abs(np.angle(before[:, PHASE.used] * np.conj(wanted)))) <= 90 - margin
        assert after[:, PHASE.used][untouched] == pytest.approx(before[:, PHASE.used][untouched])
    assert PHASE.make_change(sound, shared).tolist() == PHASE.change(sound, shared, 90.0).tolist()


def test_the_change_fades_out_at_the_edges_of_every_block() -> None:
    import numpy as np

    sound = np.array(noise(2 * BLOCK, seed=5), dtype=np.float64)
    change = PHASE.change(sound, PHASE.prepare(0, 2 * BLOCK, np.array([1.0, 1.0])), 90.0)
    assert change[0] == change[BLOCK] == 0
    assert PHASE.fade()[[0, 16, 32, 128, 223, 255]].tolist() == pytest.approx([0, 0.5, 1, 1, 1, fade(255)])


def test_silence_cannot_carry_anything(make_samples: Callable[..., Path], tmp_path: Path) -> None:
    from audiosteg.errors import UnsuitableAudioError

    source = make_samples("silence.wav", [0] * (60 * 8 * BLOCK))
    with pytest.raises(UnsuitableAudioError):
        encode(str(source), str(tmp_path / "output.wav"), "", PHASE)


@pytest.mark.parametrize("old", ["echo", "spread_spectrum"])
def test_an_older_message_that_would_be_found_first_is_refused(
    make_samples: Callable[..., Path], tmp_path: Path, old: str
) -> None:
    from audiosteg.algorithms.registry import ALGORITHMS
    from audiosteg.errors import UnsuitableAudioError

    assert ALGORITHMS[old] in PHASE.earlier
    source, first = make_samples("input.wav", noise(500 * 1024, seed=5)), tmp_path / "first.wav"
    encode(str(source), str(first), "old", ALGORITHMS[old])
    with pytest.raises(UnsuitableAudioError, match=ALGORITHMS[old].name.split(" (")[0]):
        encode(str(first), str(tmp_path / "output.wav"), "new", PHASE)
