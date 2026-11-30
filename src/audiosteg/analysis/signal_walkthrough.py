"""Hide one character as faint patterns or turned phases in real sound, one step at a time."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from audiosteg.algorithms.phase import PhaseCoding
from audiosteg.algorithms.spread_spectrum import SpreadSpectrum
from audiosteg.analysis.echo_walkthrough import read_excerpt
from audiosteg.analysis.samples import SampleFormat
from audiosteg.core.message_codec import bits_to_bytes, bytes_to_bits, bytes_to_message, message_to_bytes
from audiosteg.core.signal_algorithm import SignalAlgorithm, load_numpy
from audiosteg.core.signal_file import embed_bits, sound_in_memory
from audiosteg.errors import DamagedMessageError

if TYPE_CHECKING:
    from audiosteg.core.signal_algorithm import Numbers

SHIFTS = range(-20, 21)
SHOWN_CHIPS = 16


@dataclass(frozen=True)
class ScoredBlock:
    """
    What happened to one block.

    :param number: Its number in the walkthrough, from 1 on
    :param hidden_bit: The bit that it carries
    :param score_before: How much it looked like a 1, from -1 (a clear 0) to +1, before the change
    :param score_after: The same after the change
    :param turned: How many phases had to turn (phase only)
    :param largest_turn: How far the phase that turned most had to turn, in degrees (phase only)
    """

    number: int
    hidden_bit: int
    score_before: float
    score_after: float
    turned: int = 0
    largest_turn: float = 0.0

    @property
    def read_bit(self) -> int:
        """Return the bit that is read from the changed block."""
        return int(self.score_after > 0)


@dataclass(frozen=True)
class SignalWalkthrough:
    """
    One character that was hidden in whole blocks of sound.

    :param letter: The character
    :param data: Its UTF-8 bytes
    :param format: The format of the file
    :param first_frame: The first frame that was used
    :param silent: Whether the whole file is silent
    :param level: The strength that was used
    :param gain: What the sound was multiplied by, so that the result is not too loud
    :param blocks: What happened to each block
    :param chips: The first chips of the pattern of block 1 (spread spectrum only)
    :param picture_block: The number of the block with the clearest result
    :param picture: How much that block matches its pattern when it is moved by each of SHIFTS frames,
        after the change (spread spectrum only)
    :param carried: Whether the sound could carry bits at all. Silent pitches have no phase to turn.
    """

    letter: str
    data: bytes
    format: SampleFormat
    first_frame: int
    silent: bool
    level: float
    gain: float
    blocks: tuple[ScoredBlock, ...]
    chips: tuple[int, ...] = ()
    picture_block: int = 1
    picture: tuple[float, ...] = ()
    carried: bool = True

    @property
    def right_bits(self) -> int:
        """Return how many bits are read as they were hidden."""
        return sum(block.read_bit == block.hidden_bit for block in self.blocks)

    @property
    def read_back(self) -> str | None:
        """Return the character that is read, or None if nothing was carried or the bits are no character."""
        if not self.carried:
            return None
        try:
            return bytes_to_message(bits_to_bytes(block.read_bit for block in self.blocks))
        except DamagedMessageError:
            return None


def spread_scores(blocks: Numbers, algorithm: SpreadSpectrum) -> list[float]:
    """Return how much each block matches its pattern, from -1 to +1."""
    np = load_numpy()
    largest = [float(np.abs(np.fft.rfft(algorithm.chips(number))).sum()) for number in range(len(blocks))]
    scores: list[float] = (algorithm.correlate(blocks, 0) / np.asarray(largest)).tolist()
    return scores


def phase_scores(blocks: Numbers, algorithm: PhaseCoding) -> list[float]:
    """Return how far the phases of each block point the way of 1 on average, from -1 to +1."""
    scores: list[float] = (algorithm.find_signs(blocks)[:, 1] / algorithm.bins).tolist()
    return scores


def shifted_matches(block: Numbers, algorithm: SpreadSpectrum, number: int) -> tuple[float, ...]:
    """Return how much a block matches its pattern when the pattern is moved, in either direction."""
    np = load_numpy()
    chips = algorithm.chips(number)
    spectrum = np.fft.rfft(block)
    sizes = np.abs(spectrum)
    weights = np.divide(1.0, sizes, out=np.zeros_like(sizes), where=sizes > 0)
    largest = float(np.abs(np.fft.rfft(chips)).sum())
    return tuple(
        abs(float(np.sum(np.real(spectrum * np.conj(np.fft.rfft(np.roll(chips, shift)))) * weights)))
        / largest
        for shift in SHIFTS
    )


def phase_turns(
    blocks: Numbers, bits: list[int], algorithm: PhaseCoding, level: float
) -> list[tuple[int, float]]:
    """Return how many phases of each block had to turn, and how far the one that turned most did."""
    np = load_numpy()
    used = np.fft.rfft(blocks, axis=1)[:, algorithm.used]
    wanted = 1j * (2 * np.asarray(bits, dtype=np.float64)[:, None] - 1) * algorithm.turns()
    apart = np.degrees(np.abs(np.angle(used * np.conj(wanted))))
    beyond = np.where(np.abs(used) > 0, np.maximum(apart - (90.0 - level), 0.0), 0.0)
    return [(int(np.count_nonzero(row)), float(row.max())) for row in beyond]


def hide_in_excerpt(
    path: str, letter: str, algorithm: SignalAlgorithm, score: Callable[[Numbers], list[float]]
) -> tuple[SignalWalkthrough, Numbers, Numbers]:
    """
    Hide a character with the weakest level that reads every bit right.

    :return: What happened, and the blocks before and after, with all channels added together
    """
    data = message_to_bytes(letter)
    bits = list(bytes_to_bits(data))
    audio, first_frame, silent = read_excerpt(path, algorithm, len(bits))
    original, sound = bytes(audio.frames), sound_in_memory(audio)
    frames = len(bits) * algorithm.block_frames
    before = sound.mix(0, frames).reshape(len(bits), -1)
    before_scores = score(before)
    for level in algorithm.levels:
        gain = embed_bits(audio, original, bits, algorithm, level)
        after = sound.mix(0, frames).reshape(len(bits), -1)
        after_scores = score(after)
        blocks = tuple(
            ScoredBlock(number, bit, old, new)
            for number, (bit, old, new) in enumerate(
                zip(bits, before_scores, after_scores, strict=True), start=1
            )
        )
        if all(block.read_bit == block.hidden_bit for block in blocks):
            break
    sample_format = SampleFormat(audio.channels, audio.sample_width, audio.frame_rate)
    walkthrough = SignalWalkthrough(letter, data, sample_format, first_frame, silent, level, gain, blocks)
    return walkthrough, before, after


def walk_through_spread(path: str, letter: str, algorithm: SpreadSpectrum) -> SignalWalkthrough:
    """Hide one character as faint patterns in a part of a WAV file that can be heard. No file is changed."""
    load_numpy()
    walkthrough, _, after = hide_in_excerpt(
        path, letter, algorithm, lambda blocks: spread_scores(blocks, algorithm)
    )
    clearest = max(walkthrough.blocks, key=lambda block: abs(block.score_after)).number
    return replace(
        walkthrough,
        chips=tuple(int(chip) for chip in algorithm.chips(0)[:SHOWN_CHIPS]),
        picture_block=clearest,
        picture=shifted_matches(after[clearest - 1], algorithm, clearest - 1),
    )


def walk_through_phase(path: str, letter: str, algorithm: PhaseCoding) -> SignalWalkthrough:
    """Hide one character in turned phases in a part of a WAV file that can be heard. No file is changed."""
    load_numpy()
    walkthrough, before, _ = hide_in_excerpt(
        path, letter, algorithm, lambda blocks: phase_scores(blocks, algorithm)
    )
    bits = [block.hidden_bit for block in walkthrough.blocks]
    turns = phase_turns(before, bits, algorithm, walkthrough.level)
    blocks = tuple(
        ScoredBlock(block.number, block.hidden_bit, block.score_before, block.score_after, turned, largest)
        for block, (turned, largest) in zip(walkthrough.blocks, turns, strict=True)
    )
    clearest = max(blocks, key=lambda block: abs(block.score_after)).number
    np = load_numpy()
    carried = bool(np.abs(np.fft.rfft(before, axis=1)[:, algorithm.used]).any())
    return replace(walkthrough, blocks=blocks, picture_block=clearest, carried=carried)
