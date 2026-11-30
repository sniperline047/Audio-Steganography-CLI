"""Tests for audiosteg/analysis/signal_walkthrough.py."""

import random
from collections.abc import Callable
from pathlib import Path

import pytest

from audiosteg.algorithms.phase import PHASE
from audiosteg.algorithms.spread_spectrum import SPREAD_SPECTRUM
from audiosteg.analysis.samples import SampleFormat
from audiosteg.analysis.signal_walkthrough import (
    SHIFTS,
    SHOWN_CHIPS,
    ScoredBlock,
    SignalWalkthrough,
    walk_through_phase,
    walk_through_spread,
)

pytestmark = pytest.mark.needs_signal


def noise(frames: int, loudness: int = 8000) -> list[int]:
    chooser = random.Random(1)
    return [chooser.randint(-loudness, loudness) for _ in range(frames)]


def digits_of(letter: str) -> list[int]:
    return [int(digit) for byte in letter.encode() for digit in f"{byte:08b}"]


@pytest.mark.parametrize("letter", ["h", "é", "🎵"])
def test_a_character_is_hidden_as_patterns_and_read(make_samples: Callable[..., Path], letter: str) -> None:
    path = make_samples("input.wav", [0] * 5000 + noise(40 * 1024))
    before = path.read_bytes()
    walkthrough = walk_through_spread(str(path), letter, SPREAD_SPECTRUM)
    assert path.read_bytes() == before
    digits = digits_of(letter)
    assert walkthrough.read_back == letter
    assert [block.hidden_bit for block in walkthrough.blocks] == digits
    assert [block.read_bit for block in walkthrough.blocks] == digits
    assert walkthrough.right_bits == len(digits)
    assert walkthrough.level in SPREAD_SPECTRUM.levels
    assert walkthrough.chips == tuple(int(chip) for chip in SPREAD_SPECTRUM.chips(0)[:SHOWN_CHIPS])
    assert len(walkthrough.picture) == len(SHIFTS)
    assert max(walkthrough.picture) == walkthrough.picture[SHIFTS.index(0)]
    clearest = max(walkthrough.blocks, key=lambda block: abs(block.score_after))
    assert walkthrough.picture_block == clearest.number
    assert walkthrough.picture[SHIFTS.index(0)] == pytest.approx(abs(clearest.score_after))
    assert all(-1 <= block.score_before <= 1 and -1 <= block.score_after <= 1 for block in walkthrough.blocks)


@pytest.mark.parametrize("letter", ["h", "🎵"])
def test_a_character_is_hidden_in_phases_and_read(make_samples: Callable[..., Path], letter: str) -> None:
    path = make_samples("input.wav", noise(40 * 256))
    walkthrough = walk_through_phase(str(path), letter, PHASE)
    digits = digits_of(letter)
    assert walkthrough.read_back == letter
    assert [block.read_bit for block in walkthrough.blocks] == digits
    assert walkthrough.level == PHASE.levels[0]
    assert (walkthrough.chips, walkthrough.picture) == ((), ())
    for block in walkthrough.blocks:
        assert 0 < block.turned <= PHASE.bins
        assert 0 < block.largest_turn <= 180
    clearest = max(walkthrough.blocks, key=lambda block: abs(block.score_after))
    assert walkthrough.picture_block == clearest.number


def test_the_weakest_level_that_reads_every_bit_is_used(make_samples: Callable[..., Path]) -> None:
    quiet_then_loud = [0] * (8 * 1024)
    walkthrough = walk_through_spread(str(make_samples("silent.wav", quiet_then_loud)), "h", SPREAD_SPECTRUM)
    assert walkthrough.silent
    assert walkthrough.read_back == "h"
    assert walkthrough.level == SPREAD_SPECTRUM.levels[0]


def test_silence_cannot_carry_phases(make_samples: Callable[..., Path]) -> None:
    walkthrough = walk_through_phase(str(make_samples("silent.wav", [0] * 4096)), "h", PHASE)
    assert walkthrough.level == PHASE.levels[-1]
    assert walkthrough.right_bits < 8
    assert walkthrough.read_back != "h"
    assert all(block.turned == 0 and block.largest_turn == 0 for block in walkthrough.blocks)


def test_bits_that_are_no_character_read_as_nothing() -> None:
    blocks = tuple(ScoredBlock(number, 1, 0.0, 0.5) for number in range(1, 9))
    walkthrough = SignalWalkthrough("h", b"h", SampleFormat(1, 2, 8000), 0, False, 0.02, 1.0, blocks)
    assert walkthrough.read_back is None
    assert walkthrough.right_bits == 8
