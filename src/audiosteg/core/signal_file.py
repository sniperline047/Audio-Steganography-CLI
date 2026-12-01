"""Hide a container in whole blocks of sound and read it back, a few blocks at a time."""

from __future__ import annotations

import wave
from collections.abc import Callable, Iterator
from itertools import chain, combinations
from typing import TYPE_CHECKING, NamedTuple

from audiosteg.core.algorithm import Algorithm
from audiosteg.core.header import HEADER_SIZE, MARKER, Header, parse_header
from audiosteg.core.message_codec import bits_to_bytes, bytes_to_bits, extract_groups
from audiosteg.core.protection import (
    FEWEST_PARITY,
    PROTECTED_HEADER_SIZE,
    Restored,
    protect,
    protected_size,
    restore,
    restore_body,
    restore_header,
)
from audiosteg.core.signal_algorithm import SignalAlgorithm, decide_bits, load_numpy
from audiosteg.core.signal_samples import largest_number, mix_channels, sample_bytes, to_numbers, to_stored
from audiosteg.core.wav_io import AudioData, count_sample_bytes
from audiosteg.errors import DamagedMessageError, StegoError, UnsuitableAudioError

if TYPE_CHECKING:
    from audiosteg.core.signal_algorithm import Numbers
    from audiosteg.core.signal_samples import Bytes

BLOCKS_AT_A_TIME = 64
BYTES_AT_A_TIME = 1 << 20
COMFORTABLE_STRAIN = 0.5
FLIPPED_SAMPLES = 8


class Sound:
    """Frames of an open file or in memory, and how they are stored."""

    def __init__(
        self, channels: int, sample_width: int, frames: int, read: Callable[[int, int], bytes | memoryview]
    ) -> None:
        """
        Describe the frames.

        :param read: Function that returns stored frames, given the first one and how many
        """
        self.channels = channels
        self.sample_width = sample_width
        self.frames = frames
        self.read = read

    def mix(self, first: int, count: int) -> Numbers:
        """Add all channels of these frames together. Missing frames are left out."""
        np = load_numpy()
        piece = max(BYTES_AT_A_TIME // (self.channels * self.sample_width), 1)
        end = min(first + count, self.frames)
        parts = [np.zeros(0)]
        for start in range(first, end, piece):
            data = self.read(start, min(piece, end - start))
            parts.append(mix_channels(data, self.channels, self.sample_width))
        mixed: Numbers = np.concatenate(parts)
        return mixed


def sound_in_memory(audio: AudioData) -> Sound:
    """Describe the frames of a WAV file that was read."""
    size = audio.channels * audio.sample_width
    view = memoryview(audio.frames)
    return Sound(
        audio.channels,
        audio.sample_width,
        len(audio.frames) // size,
        lambda first, count: view[first * size : (first + count) * size],
    )


def sound_in_file(audio: wave.Wave_read, path: str) -> Sound:
    """Describe the frames of an open WAV file."""
    size = audio.getnchannels() * audio.getsampwidth()

    def read(first: int, count: int) -> bytes:
        audio.setpos(first)
        data = audio.readframes(count)
        return data[: len(data) // size * size]

    return Sound(audio.getnchannels(), audio.getsampwidth(), count_sample_bytes(audio, path) // size, read)


def read_hidden_signs(sound: Sound, algorithm: SignalAlgorithm, first: int, size: int) -> Numbers:
    """Measure the blocks that carry hidden bytes, as find_signs does. Incomplete blocks are left out."""
    np = load_numpy()
    parts = [np.zeros((0, 2))]
    end = (first + size) * 8
    for block in range(first * 8, end, BLOCKS_AT_A_TIME):
        wanted = min(BLOCKS_AT_A_TIME, end - block)
        mixed = sound.mix(block * algorithm.block_frames, wanted * algorithm.block_frames)
        complete = len(mixed) // algorithm.block_frames
        blocks = mixed[: complete * algorithm.block_frames].reshape(complete, algorithm.block_frames)
        parts.append(algorithm.find_signs(blocks, block))
    signs: Numbers = np.concatenate(parts)
    return signs


def signs_to_bytes(signs: Numbers, upside_down: bool = False) -> bytes:
    """Return the bytes that measured blocks carry, read as the sound is or upside down."""
    return bits_to_bytes(decide_bits(signs, upside_down))


def read_hidden_bytes(
    sound: Sound, algorithm: SignalAlgorithm, first: int, size: int, upside_down: bool = False
) -> bytes:
    """Read hidden bytes from the blocks that carry them. Incomplete blocks are left out."""
    return signs_to_bytes(read_hidden_signs(sound, algorithm, first, size), upside_down)


def ways_up(algorithm: SignalAlgorithm, upside_down: bool | None) -> tuple[bool, ...]:
    """
    Return the ways to read a sound in turn: False for as it is, True for upside down.

    :param upside_down: The one way to read it, or None for as it is, then upside down if the algorithm
        reads a sign, which turning the sound upside down flips
    """
    if upside_down is not None:
        return (upside_down,)
    return (False, True) if algorithm.reads_a_sign else (False,)


class FoundHeader(NamedTuple):
    """
    A header that was read.

    :param strain: How hard it was to correct, from 0 to 1
    :param upside_down: Whether it was read from the sound turned upside down
    """

    header: Header
    strain: float
    upside_down: bool = False


def find_header(
    sound: Sound, algorithm: SignalAlgorithm, upside_down: bool | None = None
) -> FoundHeader | None:
    """
    Read the header and how hard it was to correct. Refuse a length that does not fit in the sound.

    The blocks of the header are measured once and read each way in turn, until one gives a header.

    :param upside_down: As for ways_up
    """
    signs = read_hidden_signs(sound, algorithm, algorithm.prefix_size, PROTECTED_HEADER_SIZE)
    for way in ways_up(algorithm, upside_down):
        restored = restore_header(signs_to_bytes(signs, way))
        header = None if restored is None else parse_header(restored.data)
        if restored is None or header is None:
            continue
        if header.container_size > algorithm.largest_container(sound.frames, header.encrypted):
            raise DamagedMessageError("The hidden message is damaged: it is longer than the audio file.")
        return FoundHeader(header, restored.strain, way)
    return None


def read_container(
    sound: Sound, algorithm: SignalAlgorithm, header: Header, upside_down: bool = False
) -> Restored:
    """Read and correct the container that a header describes, without what the prefix holds."""
    stored = algorithm.stored_size(header.container_size)
    size = protected_size(stored) - PROTECTED_HEADER_SIZE
    first = algorithm.prefix_size + PROTECTED_HEADER_SIZE
    protected = read_hidden_bytes(sound, algorithm, first, size, upside_down)
    if len(protected) < size:
        raise DamagedMessageError("The audio file ends before the hidden message does.")
    body = restore_body(protected, stored - HEADER_SIZE)
    return Restored(header.to_bytes() + body.data, body.strain)


def channel_pieces(stored: Bytes, frames: int) -> Iterator[Bytes]:
    """Yield a few frames at a time, one channel after the other."""
    for first in range(0, len(stored), frames):
        for channel in range(stored.shape[1]):
            yield stored[first : first + frames, channel]


def changed_pieces(
    original: Bytes, bits: Numbers, algorithm: SignalAlgorithm, level: float
) -> Iterator[Numbers]:
    """Yield the changed numbers, in the order of channel_pieces."""
    np = load_numpy()
    history, frames = algorithm.history_frames, BLOCKS_AT_A_TIME * algorithm.block_frames
    for first in range(0, len(original), frames):
        end = min(first + frames, len(original))
        shared = algorithm.prepare(first, end - first, bits)
        start = max(first - history, 0)
        for channel in range(original.shape[1]):
            known = to_numbers(original[start:end, channel])
            sound = np.concatenate([np.zeros(history - (first - start)), known])
            changed: Numbers = sound[history:] + algorithm.change(sound, shared, level)
            yield changed


def find_gain(original: Bytes, bits: Numbers, algorithm: SignalAlgorithm, level: float) -> float:
    """Return 1, or less if the changed sound would be too loud to store."""
    np = load_numpy()
    limit = largest_number(original.shape[-1])
    pieces = changed_pieces(original, bits, algorithm, level)
    peak = max((float(np.abs(piece).max()) for piece in pieces), default=0.0)
    return min(1.0, limit / peak) if peak else 1.0


def embed_bits(
    audio: AudioData, original: bytes, bits: list[int], algorithm: SignalAlgorithm, level: float
) -> float:
    """
    Put bits into the start of the sound.

    :param audio: The sound to change
    :param original: The unchanged frames that the bits need
    :param bits: The bits, one for each block
    :param algorithm: The algorithm
    :param level: How strong the change is
    :return: What every sample of the file has to be multiplied by. Here it was already done.
    """
    np = load_numpy()
    used = algorithm.changed_frames(len(bits))
    before = sample_bytes(original, audio.channels, audio.sample_width)[:used]
    after = sample_bytes(audio.frames, audio.channels, audio.sample_width)[: len(before)]
    numbers = np.asarray(bits, dtype=np.float64)
    gain = find_gain(before, numbers, algorithm, level)
    frames = BLOCKS_AT_A_TIME * algorithm.block_frames
    changed = changed_pieces(before, numbers, algorithm, level)
    for piece, new in zip(channel_pieces(after, frames), changed, strict=True):
        piece[:] = to_stored(gain * new, audio.sample_width)
    return gain


def make_quieter(audio: AudioData, first_frame: int, gain: float) -> None:
    """Multiply every sample from a frame on."""
    stored = sample_bytes(audio.frames, audio.channels, audio.sample_width)[first_frame:]
    for piece in channel_pieces(stored, BYTES_AT_A_TIME):
        piece[:] = to_stored(gain * to_numbers(piece), audio.sample_width)


def samples_algorithms(earlier: tuple[Algorithm | SignalAlgorithm, ...]) -> tuple[Algorithm, ...]:
    """Return the algorithms that hide bits in samples."""
    return tuple(algorithm for algorithm in earlier if isinstance(algorithm, Algorithm))


def has_old_marker(audio: AudioData, earlier: tuple[Algorithm, ...]) -> bool:
    """Say whether a message of an earlier algorithm would be detected."""
    for algorithm in earlier:
        samples = len(MARKER) * 8 // algorithm.bits_per_byte * algorithm.samples_per_group
        low_bytes = bytes(audio.frames[: samples * audio.sample_width : audio.sample_width])
        if bits_to_bytes(extract_groups(low_bytes, algorithm)) == MARKER:
            return True
    return False


def hide_old_markers(audio: AudioData, earlier: tuple[Algorithm, ...]) -> None:
    """Flip the lowest bit of one or two of the first samples, so that no older message is detected first."""
    if not has_old_marker(audio, earlier):
        return
    samples = range(FLIPPED_SAMPLES)
    for chosen in chain(combinations(samples, 1), combinations(samples, 2)):
        positions = [sample * audio.sample_width for sample in chosen]
        for position in positions:
            audio.frames[position] ^= 1
        if not has_old_marker(audio, earlier):
            return
        for position in positions:
            audio.frames[position] ^= 1


def read_prefix(sound: Sound, algorithm: SignalAlgorithm, prefix: bytes) -> float | None:
    """Return how hard it is to read the prefix back, or None if it does not come back the same."""
    if not prefix:
        return 0.0
    restored = restore(read_hidden_bytes(sound, algorithm, 0, len(prefix)), FEWEST_PARITY)
    if restored is None or restored.data != prefix[:-FEWEST_PARITY]:
        return None
    return restored.strain


def read_back(
    audio: AudioData, container: bytes, algorithm: SignalAlgorithm, prefix: bytes = b""
) -> float | None:
    """Return how hard the prefix and container are to read from the changed sound, or None if impossible."""
    sound = sound_in_memory(audio)
    try:
        prefix_strain = read_prefix(sound, algorithm, prefix)
        found = find_header(sound, algorithm)
        if prefix_strain is None or found is None:
            return None
        restored = read_container(sound, algorithm, found.header, found.upside_down)
    except StegoError:
        return None
    return max(prefix_strain, found.strain, restored.strain) if restored.data == container else None


def find_old_message(audio: AudioData, earlier: tuple[Algorithm | SignalAlgorithm, ...]) -> str | None:
    """Return the name of an earlier algorithm for blocks that would still find a message, or None."""
    sound = sound_in_memory(audio)
    for algorithm in earlier:
        if not isinstance(algorithm, SignalAlgorithm):
            continue
        try:
            found = find_header(sound, algorithm) is not None
        except StegoError:
            found = True
        if found:
            return algorithm.name
    return None


def old_message_error(name: str) -> UnsuitableAudioError:
    """Return the error for a result in which an older message would be found before the new one."""
    error = UnsuitableAudioError(
        f"This file already holds a message hidden with {name}, and it would still be found "
        "before the new one, so nothing was saved."
    )
    error.add_note("Start from a file that never held a message, such as the original recording.")
    return error


def refuse_old_message(audio: AudioData, earlier: tuple[Algorithm | SignalAlgorithm, ...]) -> None:
    """Refuse a result in which an older message would be found before the new one."""
    name = find_old_message(audio, earlier)
    if name is not None:
        raise old_message_error(name)


def embed_container(
    audio: AudioData, container: bytes, algorithm: SignalAlgorithm, prefix: bytes = b""
) -> float:
    """
    Put a container into the sound with the weakest level that can be read back well.

    If no level is comfortable, the strongest one is used if it can be read back at all.

    :param container: The container, without what the prefix holds
    :param prefix: Bytes hidden before it, as many as the algorithm says: data, then its 16 parity bytes
    :return: What every sample was multiplied by: 1, or less if the result would be too loud
    """
    if len(prefix) != algorithm.prefix_size:
        raise ValueError(f"The prefix must have {algorithm.prefix_size} bytes, not {len(prefix)}.")
    bits = list(bytes_to_bits(prefix + protect(container)))
    size = algorithm.changed_frames(len(bits)) * audio.channels * audio.sample_width
    original = bytes(audio.frames[:size])
    for level in algorithm.levels:
        gain = embed_bits(audio, original, bits, algorithm, level)
        hide_old_markers(audio, samples_algorithms(algorithm.earlier))
        strain = read_back(audio, container, algorithm, prefix)
        if strain is not None and (strain <= COMFORTABLE_STRAIN or level == algorithm.levels[-1]):
            break
    else:
        raise UnsuitableAudioError(
            "The message could not be read back from this sound, so nothing was saved. "
            "The sound may be too quiet or too simple, such as silence or pure tones, it may already hold "
            "a message of this kind, or its channels may cancel each other."
        )
    if gain < 1:
        make_quieter(audio, len(original) // (audio.channels * audio.sample_width), gain)
    refuse_old_message(audio, algorithm.earlier)
    return gain
