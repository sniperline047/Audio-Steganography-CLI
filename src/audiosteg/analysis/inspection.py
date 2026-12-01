"""Find out what an audio file is, how much it can hold, and whether it holds a message."""

import wave
from dataclasses import dataclass

from audiosteg.algorithms.detection import can_detect, undetectable_here
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.analysis.samples import BLOCK_BYTES, SampleFormat, is_complete, read_format
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.audio_format import WAV, describe_name
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.core.stego_file import count_message_bytes, message_fits, read_found_header
from audiosteg.core.wav_io import AudioSize, format_of, measure_input, open_audio
from audiosteg.errors import DamagedMessageError, UnsupportedFormatError


@dataclass(frozen=True)
class Capacity:
    """
    The size of the largest message that one algorithm can hide, in bytes.

    :param always_encrypted: Whether the algorithm cannot hide a plain message, so that plain is 0
    :param at_most: Whether the sound decides how much really fits, so that this is no promise
    :param empty_only: Whether only an empty plain message may fit, for an algorithm for blocks
    """

    algorithm: str
    plain: int
    encrypted: int
    always_encrypted: bool = False
    at_most: bool = False
    empty_only: bool = False


@dataclass(frozen=True)
class FoundMessage:
    """
    A hidden message that was detected. With a problem, its header could not be used.

    :param upside_down: Whether its header was read from the sound turned upside down
    """

    algorithm: str
    encrypted: bool | None = None
    size: int | None = None
    problem: str | None = None
    upside_down: bool = False


@dataclass(frozen=True)
class Inspection:
    """
    What is known about an audio file.

    :param not_checked: The algorithms whose messages could not be looked for, because NumPy is missing
    :param file_format: The name of the format of the file, such as WAV or FLAC
    :param name_problem: What is odd about the name of the file, such as an end that belongs to another format
    """

    format: SampleFormat
    frames: int
    cannot_hide: str | None
    capacities: tuple[Capacity, ...]
    messages: tuple[FoundMessage, ...]
    not_checked: tuple[str, ...] = ()
    file_format: str = WAV.name
    name_problem: str | None = None


def count_present_frames(audio: wave.Wave_read) -> int:
    """Return how many whole frames the file really holds, even if its header promises more."""
    if is_complete(audio):
        return audio.getnframes()
    frame_size = read_format(audio).frame_size
    audio.rewind()
    present = 0
    while block := audio.readframes(max(BLOCK_BYTES // frame_size, 1)):
        present += len(block) // frame_size
    return present


def find_message(path: str, key: str, algorithm: Algorithm | SignalAlgorithm) -> FoundMessage | None:
    """Look for a message of one algorithm. Only its header is read."""
    try:
        found = read_found_header(path, algorithm)
    except (DamagedMessageError, UnsupportedFormatError) as error:
        return FoundMessage(key, problem=str(error))
    if found is None:
        return None
    return FoundMessage(
        key, found.header.encrypted, found.header.message_length, upside_down=found.upside_down
    )


def inspect(path: str) -> Inspection:
    """Describe an audio file without reading any hidden message."""
    with open_audio(path) as audio:
        sample_format = read_format(audio)
        frames = count_present_frames(audio)
        file_format = format_of(audio)
    try:
        size, cannot_hide = measure_input(path), None
    except UnsupportedFormatError as error:
        size, cannot_hide = AudioSize(0, *sample_format[::2]), str(error)
    samples, channels = size.samples, size.channels
    capacities = [
        Capacity(
            key,
            0 if algorithm.keyed else count_message_bytes(samples, algorithm, False, channels),
            count_message_bytes(samples, algorithm, True, channels),
            algorithm.keyed,
            isinstance(algorithm, SignalAlgorithm),
            isinstance(algorithm, SignalAlgorithm)
            and count_message_bytes(samples, algorithm, False, channels) == 0
            and message_fits(0, samples, algorithm, False, channels),
        )
        for key, algorithm in ALGORITHMS.items()
    ]
    found = [
        find_message(path, key, algorithm) for key, algorithm in ALGORITHMS.items() if can_detect(algorithm)
    ]
    return Inspection(
        sample_format,
        frames,
        cannot_hide,
        () if cannot_hide else tuple(capacities),
        tuple(message for message in found if message is not None),
        undetectable_here(),
        file_format.name,
        describe_name(path, file_format),
    )
