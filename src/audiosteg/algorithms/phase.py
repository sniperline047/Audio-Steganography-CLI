"""Hide one bit in each short block of sound in the phases of some of its pitches."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from audiosteg.algorithms.echo import ECHO
from audiosteg.algorithms.lsb import LSB, LSB_2
from audiosteg.algorithms.lsb_four import LSB_4
from audiosteg.algorithms.lsb_parity import LSB_PARITY
from audiosteg.algorithms.spread_spectrum import SPREAD_SPECTRUM, chip_pattern
from audiosteg.core.signal_algorithm import SignalAlgorithm, load_numpy

if TYPE_CHECKING:
    from audiosteg.core.signal_algorithm import Numbers

BLOCK_FRAMES = 256
FIRST_BIN = 16
BINS = 16
FADE_FRAMES = 32
TURNS_SEED = b"audiosteg phase 1"


@dataclass(frozen=True)
class PhaseCoding(SignalAlgorithm):
    """
    Turn the phases of some pitches of every block towards a quarter turn forwards or backwards.

    The level is a margin in degrees: each phase ends at most 90 degrees minus the margin from where it
    should point. 90 sets every phase exactly.

    :param first_bin: The first frequency that is used, as a number of the discrete Fourier transform
    :param bins: How many frequencies after it are used
    :param fade_frames: How many frames at each end of a block the change takes to fade in and out
    """

    first_bin: int = FIRST_BIN
    bins: int = BINS
    fade_frames: int = FADE_FRAMES

    reads_a_sign = True

    @property
    def used(self) -> slice:
        """Return the frequencies that carry the bit."""
        return slice(self.first_bin, self.first_bin + self.bins)

    def turns(self) -> Numbers:
        """Return +1 or -1 for each frequency, so that their phases do not all point the same way."""
        return chip_pattern(TURNS_SEED, 0, -(-self.bins // 8) * 8)[: self.bins]

    def fade(self) -> Numbers:
        """Return how much of the change is kept at each frame of a block."""
        np = load_numpy()
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(self.fade_frames) / self.fade_frames)
        fade: Numbers = np.ones(self.block_frames)
        fade[: self.fade_frames] = ramp
        fade[self.block_frames - self.fade_frames :] = ramp[::-1]
        return fade

    def prepare(self, first_frame: int, frames: int, bits: Numbers) -> Numbers:
        """Return +1 for each block that carries 1 and -1 for each that carries 0."""
        first = first_frame // self.block_frames
        signs: Numbers = 2 * bits[first : first + frames // self.block_frames] - 1
        return signs

    def make_change(self, sound: Numbers, shared: Numbers) -> Numbers:
        """Return the change that sets every phase exactly."""
        return self.change(sound, shared, 90.0)

    def describe_level(self, level: float) -> str:
        """Return a margin in words, such as 30 degrees."""
        return f"{level:g} degrees"

    def change(self, sound: Numbers, shared: Numbers, level: float) -> Numbers:
        """Return what turns the phases far enough, faded in and out at the ends of each block."""
        np = load_numpy()
        spectra = np.fft.rfft(sound.reshape(-1, self.block_frames), axis=1)
        wanted = 1j * shared[:, None] * self.turns()
        old = spectra[:, self.used]
        limit = np.radians(90.0 - level)
        apart = np.clip(np.angle(old * np.conj(wanted)), -limit, limit)
        difference = np.zeros_like(spectra)
        difference[:, self.used] = np.abs(old) * wanted * np.exp(1j * apart) - old
        change: Numbers = (np.fft.irfft(difference, n=self.block_frames, axis=1) * self.fade()).ravel()
        return change

    def find_signs(self, blocks: Numbers, first_block: int = 0) -> Numbers:
        """Return minus and plus how far the phases point a quarter turn forwards, on average."""
        np = load_numpy()
        if not len(blocks):
            nothing: Numbers = np.zeros((0, 2))
            return nothing
        used = np.fft.rfft(blocks, axis=1)[:, self.used]
        sizes = np.abs(used)
        forwards = np.divide(used.imag, sizes, out=np.zeros_like(sizes), where=sizes > 0)
        alike = np.sum(forwards * self.turns(), axis=1)
        signs: Numbers = np.stack([-alike, alike], axis=1)
        return signs


PHASE = PhaseCoding(
    name="Phase (1 bit per 256 frames)",
    block_frames=BLOCK_FRAMES,
    history_frames=0,
    tail_frames=0,
    levels=(5.0, 30.0, 60.0, 90.0),
    explanation="Hides 1 bit in each block in its phases. Audible.",
    strengths=(
        "It holds four times as much as echo: a minute of CD audio holds about 620 bytes.",
        "Mostly where the waves start changes, though the fades change loudness somewhat too.",
        "Error correction repairs some bits that are read wrong.",
        "It survives MP3 best: hide can save it as MP3 down to 64 kbps.",
    ),
    weaknesses=(
        "The change may be heard: measured as noise, it is only 7 to 14 dB below the included tune.",
        "It does not work with silence, and badly with quiet 8-bit sound.",
        "Anyone who knows where to look can read a message that is not encrypted.",
    ),
    how="Each block gets some phases pointed a quarter turn forwards for 1, or backwards for 0.",
    earlier=(LSB, LSB_2, LSB_4, LSB_PARITY, ECHO, SPREAD_SPECTRUM),
    mp3_levels=(5.0, 30.0, 60.0, 90.0),
    mp3_lowest_bitrate=64,
)
