"""Hide one bit in each block of sound as very faint noise that only the right pattern finds."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from audiosteg.algorithms.echo import ECHO
from audiosteg.algorithms.lsb import LSB, LSB_2
from audiosteg.algorithms.lsb_four import LSB_4
from audiosteg.algorithms.lsb_parity import LSB_PARITY
from audiosteg.core.crypto import SALT_SIZE
from audiosteg.core.protection import FEWEST_PARITY, largest_container, protected_size
from audiosteg.core.signal_algorithm import SignalAlgorithm, load_numpy

if TYPE_CHECKING:
    from audiosteg.core.signal_algorithm import Numbers

BLOCK_FRAMES = 1024
PUBLIC_SEED = b"audiosteg spread 1"
SMALLEST_CHANGE = 1.0
PREFIX_SIZE = SALT_SIZE + FEWEST_PARITY
PREFIX_BLOCKS = PREFIX_SIZE * 8


def chip_pattern(seed: bytes, number: int, count: int) -> Numbers:
    """
    Return the chips of one block: +1 or -1, from SHAKE-256 of the seed and the block number.

    :param seed: The bytes that decide every pattern
    :param number: The number of the block, from 0, stored as 4 bytes, most significant first
    :param count: How many chips, a multiple of 8. Bit 0 is +1 and bit 1 is -1, most significant first.
    """
    np = load_numpy()
    data = hashlib.shake_256(seed + number.to_bytes(4, "big")).digest(count // 8)
    chips: Numbers = 1.0 - 2.0 * np.unpackbits(np.frombuffer(data, dtype=np.uint8)).astype(np.float64)
    return chips


@dataclass(frozen=True)
class SpreadSpectrum(SignalAlgorithm):
    """
    Add a faint pattern of +1 and -1 to every block, or the same pattern turned upside down.

    :param seed: The bytes that decide the pattern of every block after the public ones
    :param public_blocks: How many first blocks use the public pattern, which hold the salt of a passphrase
    """

    seed: bytes = PUBLIC_SEED
    public_blocks: int = 0

    pattern_from_passphrase = True
    reads_a_sign = True

    @property
    def keyed_layout(self) -> bool:
        """Say whether a passphrase decides the pattern after the salt."""
        return self.public_blocks > 0

    @property
    def prefix_size(self) -> int:
        """Return the size of the salt and its parity bytes, if a passphrase decides the pattern."""
        return PREFIX_SIZE if self.keyed_layout else 0

    def stored_size(self, container_size: int) -> int:
        """Return the size of a container without the salt, which is hidden before it."""
        return container_size - SALT_SIZE if self.keyed_layout else container_size

    def needed_frames(self, container_size: int, encrypted: bool = False) -> int:
        """Return how many frames a container of this size needs. An encrypted one has its salt first."""
        if not (encrypted or self.keyed_layout):
            return super().needed_frames(container_size)
        return (PREFIX_SIZE + protected_size(container_size - SALT_SIZE)) * 8 * self.block_frames

    def largest_container(self, frames: int, encrypted: bool = False) -> int:
        """Return the size of the largest container that may fit, or 0. Encrypted, its salt comes first."""
        if not (encrypted or self.keyed_layout):
            return super().largest_container(frames)
        stored = largest_container(frames // self.block_frames // 8 - PREFIX_SIZE)
        return stored + SALT_SIZE if stored else 0

    def with_pattern(self, key: bytes) -> SpreadSpectrum:
        """Return the same algorithm, with patterns that a key decides after the blocks of the salt."""
        return replace(self, seed=key, public_blocks=PREFIX_BLOCKS)

    def chips(self, number: int) -> Numbers:
        """Return the pattern of one block."""
        seed = PUBLIC_SEED if number < self.public_blocks else self.seed
        return chip_pattern(seed, number, self.block_frames)

    def prepare(self, first_frame: int, frames: int, bits: Numbers) -> Numbers:
        """Return the pattern of every block, turned upside down where the block carries 0."""
        np = load_numpy()
        first = first_frame // self.block_frames
        patterns = [
            self.chips(number) * (2 * bits[number] - 1)
            for number in range(first, first + frames // self.block_frames)
        ]
        shared: Numbers = np.concatenate([np.zeros(0), *patterns])
        return shared

    def loudness(self, sound: Numbers) -> Numbers:
        """Return how loud the sound of each block is (its RMS), at every frame of the block."""
        np = load_numpy()
        blocks = sound.reshape(-1, self.block_frames)
        loudness: Numbers = np.repeat(np.sqrt(np.mean(blocks**2, axis=1)), self.block_frames)
        return loudness

    def make_change(self, sound: Numbers, shared: Numbers) -> Numbers:
        """Return the patterns, as loud as the sound of their block."""
        change: Numbers = self.loudness(sound) * shared
        return change

    def change(self, sound: Numbers, shared: Numbers, level: float) -> Numbers:
        """Return the patterns at the level, but never smaller than 1, so that silence carries them too."""
        np = load_numpy()
        change: Numbers = np.maximum(level * self.loudness(sound), SMALLEST_CHANGE) * shared
        return change

    def correlate(self, blocks: Numbers, first_block: int) -> Numbers:
        """
        Return how much each block looks like its pattern, after making its spectrum flat.

        Every frequency of the block is divided by its own size, so that loud low notes do not drown the
        pattern. A frequency that is silent counts as 0.
        """
        np = load_numpy()
        spectra = np.fft.rfft(blocks, axis=1)
        patterns = np.stack([self.chips(first_block + row) for row in range(len(blocks))])
        sizes = np.abs(spectra)
        weights = np.divide(1.0, sizes, out=np.zeros_like(sizes), where=sizes > 0)
        alike: Numbers = np.sum(np.real(spectra * np.conj(np.fft.rfft(patterns, axis=1))) * weights, axis=1)
        return alike

    def find_signs(self, blocks: Numbers, first_block: int = 0) -> Numbers:
        """Return minus and plus how much each block looks like its pattern."""
        np = load_numpy()
        if not len(blocks):
            nothing: Numbers = np.zeros((0, 2))
            return nothing
        alike = self.correlate(blocks, first_block)
        signs: Numbers = np.stack([-alike, alike], axis=1)
        return signs


SPREAD_SPECTRUM = SpreadSpectrum(
    name="Spread spectrum (1 bit per 1,024 frames)",
    block_frames=BLOCK_FRAMES,
    history_frames=0,
    tail_frames=0,
    levels=(0.02, 0.05, 0.1, 0.2),
    explanation="Hides 1 bit in each block as faint noise.",
    strengths=(
        "The change is much quieter than an echo, and silence can carry it too.",
        "With a passphrase, the pattern comes from it, so the tool cannot find the message without it.",
        "Error correction repairs some bits that are read wrong.",
        "It can be saved as MP3 at 96 kbps or more, after hide reads it back.",
    ),
    weaknesses=(
        "It holds very little: a minute of CD audio holds about 140 bytes.",
        "The change is a faint hiss, 14 to 34 dB below the sound, which may be heard in quiet parts.",
        "Anyone who knows the public pattern can read a message that is not encrypted.",
    ),
    how="Each block gets a faint noise pattern. The pattern means 1, and the pattern upside down means 0.",
    earlier=(LSB, LSB_2, LSB_4, LSB_PARITY, ECHO),
    mp3_levels=(0.02, 0.05, 0.1, 0.2),
)
