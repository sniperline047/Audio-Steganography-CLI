"""Hide a message in an audio file and read it back, one group of samples at a time."""

import math
import wave
from collections.abc import Callable, Iterable
from dataclasses import replace
from itertools import count
from typing import NamedTuple, TypeGuard

from audiosteg.core import crypto, keyed, mpeg_file, signal_file, signal_keyed
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.audio_format import MP3, check_writable, output_format
from audiosteg.core.header import (
    HEADER_SIZE,
    Header,
    build_container,
    check_passphrase_use,
    container_overhead,
    open_container,
    parse_header,
)
from audiosteg.core.message_codec import (
    bits_to_bytes,
    bytes_to_bits,
    bytes_to_message,
    extract_groups,
    message_to_bytes,
)
from audiosteg.core.signal_algorithm import SignalAlgorithm, check_library, load_numpy
from audiosteg.core.signal_file import COMFORTABLE_STRAIN
from audiosteg.core.signal_samples import sample_bytes, to_numbers
from audiosteg.core.wav_io import (
    AudioData,
    check_output_library,
    count_sample_bytes,
    open_audio,
    read_audio,
    read_first_bytes,
    write_audio,
)
from audiosteg.errors import (
    CapacityError,
    DamagedMessageError,
    NoMessageError,
    PassphraseRequiredError,
    StegoError,
    UnsuitableAudioError,
    UnsupportedFormatError,
)
from audiosteg.utils.output_path import check_output_path, normalize_output_path
from audiosteg.utils.safe_write import safe_output

NO_MESSAGE = "No hidden message was found. Check the file and the algorithm."


class Mp3Check(NamedTuple):
    """
    How a message was saved in an MP3 file, after it was read back from the bytes of that file.

    :param bitrate: The constant bitrate, in kbps
    :param level: The level of the algorithm that was used
    :param strain: How hard the hardest part was to correct, from 0 to 1
    :param snr: How much louder the sound is than the change that hides the message, in dB, before the
        MP3 encoder, or None if nothing changed
    """

    bitrate: int
    level: float
    strain: float
    snr: float | None

    @property
    def comfortable(self) -> bool:
        """
        Say whether the message was read back with room to spare, so that other decoders read it too.

        MP3 asks for strain below the limit, not at it: other decoders differ by 1 in some samples, and
        that pushed messages read at exactly the limit above it.
        """
        return self.strain < COMFORTABLE_STRAIN


class Hidden(NamedTuple):
    """
    A message was hidden.

    :param gain: What every sample was multiplied by: 1, or less to prevent clipping
    :param mp3: How the message was saved in an MP3 file, or None for a lossless file
    """

    gain: float
    mp3: Mp3Check | None = None


def saves_mp3(algorithm: Algorithm | SignalAlgorithm) -> bool:
    """Say whether a message of an algorithm may be saved as MP3, because it can survive that."""
    return isinstance(algorithm, SignalAlgorithm) and bool(algorithm.mp3_levels)


def check_algorithm(algorithm: object) -> None:
    """Refuse anything that is not an algorithm, such as its name."""
    if not isinstance(algorithm, (Algorithm, SignalAlgorithm)):
        raise TypeError(f"The algorithm must be an Algorithm, not {type(algorithm).__name__}.")


def has_passphrase_pattern(algorithm: Algorithm | SignalAlgorithm) -> TypeGuard[SignalAlgorithm]:
    """Say whether a passphrase decides where an algorithm hides an encrypted message."""
    return isinstance(algorithm, SignalAlgorithm) and algorithm.pattern_from_passphrase


def is_encrypted(algorithm: Algorithm | SignalAlgorithm, encrypted: bool) -> bool:
    """Say whether a message is encrypted, which an algorithm can demand."""
    return encrypted or algorithm.keyed


def count_container_bytes(
    samples: int, algorithm: Algorithm | SignalAlgorithm, channels: int, encrypted: bool = False
) -> int:
    """Return the size of the largest container that fits in this many samples."""
    if isinstance(algorithm, SignalAlgorithm):
        return algorithm.largest_container(samples // channels, encrypted)
    return algorithm.count_bytes(samples)


def count_message_bytes(
    samples: int, algorithm: Algorithm | SignalAlgorithm, encrypted: bool, channels: int = 1
) -> int:
    """Return the size of the largest message that fits in this many samples, counting every channel."""
    encrypted = is_encrypted(algorithm, encrypted)
    return max(
        count_container_bytes(samples, algorithm, channels, encrypted) - container_overhead(encrypted), 0
    )


def message_fits(
    message_length: int,
    samples: int,
    algorithm: Algorithm | SignalAlgorithm,
    encrypted: bool,
    channels: int = 1,
) -> bool:
    """Say whether a message and its container fit in this many samples, counting every channel."""
    encrypted = is_encrypted(algorithm, encrypted)
    return message_length + container_overhead(encrypted) <= count_container_bytes(
        samples, algorithm, channels, encrypted
    )


def check_capacity(
    message_length: int,
    samples: int,
    algorithm: Algorithm | SignalAlgorithm,
    encrypted: bool,
    channels: int = 1,
) -> None:
    """Make sure the message and its container fit in the audio."""
    if not message_fits(message_length, samples, algorithm, encrypted, channels):
        if isinstance(algorithm, SignalAlgorithm) and not message_fits(
            0, samples, algorithm, encrypted, channels
        ):
            kind = "empty encrypted message" if encrypted else "empty message"
            raise CapacityError(f"The audio file is too short for this algorithm, even for an {kind}.")
        room = count_message_bytes(samples, algorithm, encrypted, channels)
        raise CapacityError(
            f"The message is too large: it needs {count_bytes(message_length)} and the audio file "
            f"can hold {count_bytes(room)}."
        )


def count_bytes(count: int) -> str:
    """Return a number of bytes in words, such as 1 byte or 2 bytes."""
    return f"{count:,} byte" if count == 1 else f"{count:,} bytes"


def check_key(algorithm: Algorithm | SignalAlgorithm, passphrase: str | None) -> None:
    """Make sure that a keyed algorithm gets a passphrase."""
    if algorithm.keyed and passphrase is None:
        raise PassphraseRequiredError("This algorithm always encrypts the message. A passphrase is needed.")


def embed_container(audio: AudioData, container: bytes, algorithm: Algorithm, order: Iterable[int]) -> None:
    """Put a container into groups of samples, in the given order."""
    bits = bytes_to_bits(container)
    groups = zip(*[bits] * algorithm.bits_per_byte, strict=True)
    size = algorithm.samples_per_group * audio.sample_width
    with memoryview(audio.frames) as frames:
        for group, number in zip(groups, order, strict=False):
            part = slice(number * size, (number + 1) * size)
            frames[part] = algorithm.embed_group(bytes(frames[part]), audio.sample_width, group)


def encode(
    input_path: str,
    output_path: str,
    message: str,
    algorithm: Algorithm | SignalAlgorithm,
    *,
    passphrase: str | None = None,
    overwrite: bool = False,
    bitrate: int | None = None,
) -> None:
    """
    Hide a message in a copy of an audio file. The end of the output name chooses its format.

    :param input_path: Path to the original audio file
    :param output_path: Path to the new audio file
    :param message: The message to hide
    :param algorithm: The algorithm that hides the bits
    :param passphrase: The passphrase that encrypts the message, or None for no encryption
    :param overwrite: Whether an existing output file may be replaced
    :param bitrate: The bitrate of an MP3 file in kbps, or None for the usual one
    """
    hide_message(input_path, output_path, message, algorithm, passphrase, overwrite, bitrate=bitrate)


def hides_from_detection(algorithm: Algorithm | SignalAlgorithm, passphrase: str | None) -> bool:
    """Say whether only the passphrase can find the message that is hidden."""
    return algorithm.keyed or (passphrase is not None and has_passphrase_pattern(algorithm))


def finds_message(audio: AudioData, algorithm: Algorithm | SignalAlgorithm) -> bool:
    """Say whether an algorithm would detect a message, or a damaged one, in frames in memory."""
    try:
        if isinstance(algorithm, SignalAlgorithm):
            return signal_file.find_header(signal_file.sound_in_memory(audio), algorithm) is not None
        samples = HEADER_SIZE * 8 // algorithm.bits_per_byte * algorithm.samples_per_group
        low_bytes = bytes(audio.frames[: samples * audio.sample_width : audio.sample_width])
        header = parse_header(bits_to_bytes(extract_groups(low_bytes, algorithm)))
    except StegoError:
        return True
    return header is not None


def hide_message(
    input_path: str,
    output_path: str,
    message: str,
    algorithm: Algorithm | SignalAlgorithm,
    passphrase: str | None,
    overwrite: bool,
    check_result: Callable[[AudioData], None] | None = None,
    bitrate: int | None = None,
) -> Hidden:
    """
    Do what encode does, and say how the message was hidden.

    :param check_result: Function that may refuse the changed frames before they are saved, called only
        if the message can be found with the passphrase alone
    :param bitrate: The bitrate of an MP3 file in kbps, or None for the usual one
    """
    check_algorithm(algorithm)
    check_key(algorithm, passphrase)
    check_library(algorithm)
    passphrase_bytes = None
    if passphrase is not None:
        passphrase_bytes = crypto.passphrase_to_bytes(passphrase)
        crypto.check_available()
    message_bytes = message_to_bytes(message)
    output_path = normalize_output_path(output_path)
    check_output_path(input_path, output_path, overwrite)
    audio_format = output_format(output_path, mp3=saves_mp3(algorithm))
    if bitrate is not None and audio_format != MP3:
        raise UnsupportedFormatError("A bitrate can only be chosen for an MP3 file.")
    check_output_library(audio_format)
    audio = read_audio(input_path)
    kbps = 0
    if audio_format == MP3 and isinstance(algorithm, SignalAlgorithm):
        check_writable(audio_format, audio.sample_width, audio.channels, audio.frame_rate)
        kbps = mpeg_file.default_bitrate(audio.frame_rate) if bitrate is None else bitrate
        mpeg_file.check_bitrate(kbps, audio.frame_rate, algorithm.mp3_lowest_bitrate, algorithm.name)
    else:
        check_writable(audio_format, audio.sample_width)
    samples = len(audio.frames) // audio.sample_width
    check_capacity(len(message_bytes), samples, algorithm, passphrase is not None, audio.channels)
    check = check_result if hides_from_detection(algorithm, passphrase) else None
    if isinstance(algorithm, SignalAlgorithm) and audio_format == MP3:
        data, hidden = hide_in_mp3(audio, message_bytes, algorithm, passphrase_bytes, kbps, check)
        with safe_output(input_path, output_path, overwrite) as destination:
            destination.write(data)
        return hidden
    gain = embed_message(audio, message_bytes, algorithm, passphrase_bytes)
    if check is not None:
        check(audio)
    write_audio(input_path, output_path, audio, overwrite)
    return Hidden(gain)


def embed_message(
    audio: AudioData,
    message_bytes: bytes,
    algorithm: Algorithm | SignalAlgorithm,
    passphrase_bytes: bytes | None,
) -> float:
    """Hide a message in frames in memory. Return what every sample was multiplied by."""
    if passphrase_bytes is not None and has_passphrase_pattern(algorithm):
        return signal_keyed.hide_message(audio, message_bytes, passphrase_bytes, algorithm)
    if isinstance(algorithm, SignalAlgorithm):
        return signal_file.embed_container(audio, build_container(message_bytes, passphrase_bytes), algorithm)
    if algorithm.keyed and passphrase_bytes is not None:
        samples = len(audio.frames) // audio.sample_width
        container, order = keyed.build_container(message_bytes, passphrase_bytes, algorithm, samples)
        embed_container(audio, container, algorithm, order)
    else:
        embed_container(audio, build_container(message_bytes, passphrase_bytes), algorithm, count())
    return 1.0


def hide_in_mp3(
    original: AudioData,
    message_bytes: bytes,
    algorithm: SignalAlgorithm,
    passphrase_bytes: bytes | None,
    kbps: int,
    check: Callable[[AudioData], None] | None,
) -> tuple[bytes, Hidden]:
    """
    Hide a message with the weakest level that is read back well from the bytes of an MP3 file.

    Each level is hidden, encoded, decoded from the start, and read. If no level is read back with room to
    spare, the strongest one that is read back exactly is used. If none is, nothing is returned.

    :return: The bytes of the MP3 file, and how the message was hidden
    """
    chosen: tuple[bytes, Hidden] | None = None
    refusal: UnsuitableAudioError | None = None
    embedded = False
    for level in algorithm.mp3_levels:
        audio = original._replace(frames=bytearray(original.frames))
        try:
            gain = embed_message(audio, message_bytes, replace(algorithm, levels=(level,)), passphrase_bytes)
        except UnsuitableAudioError as error:
            refusal = refusal or error
            continue
        embedded = True
        if check is not None:
            check(audio)
        data, decoded = mpeg_file.round_trip(audio, kbps, algorithm.mp3_lowest_bitrate)
        strain = read_back_mp3(decoded, message_bytes, algorithm, passphrase_bytes)
        if strain is None:
            continue
        check_result = Mp3Check(kbps, level, strain, change_snr(original, audio, gain))
        chosen = data, Hidden(gain, check_result)
        if check_result.comfortable:
            break
    if chosen is not None:
        return chosen
    if refusal is not None and not embedded:
        if not getattr(refusal, "__notes__", None):
            others = " or ".join(other_mp3_algorithms(algorithm))
            refusal.add_note(f"Use another audio file, or {others}, which can be saved as MP3 too.")
        raise refusal
    unreadable = UnsuitableAudioError(
        f"The message could not be read back from the MP3 file at {kbps} kbps, even at the strongest "
        "level, so nothing was saved."
    )
    unreadable.add_note(unreadable_advice(original.frame_rate, kbps, algorithm))
    raise unreadable


def is_phase(algorithm: SignalAlgorithm) -> bool:
    """Say whether an algorithm is the one that MP3 files keep best, which reaches the lowest bitrate."""
    return algorithm.mp3_lowest_bitrate <= mpeg_file.PHASE_LOWEST_BITRATE


def other_mp3_algorithms(algorithm: SignalAlgorithm) -> list[str]:
    """Return the names of the other algorithms that may carry a message in an MP3 file."""
    others = []
    if not is_phase(algorithm):
        others.append("phase")
    if not algorithm.pattern_from_passphrase:
        others.append("spread_spectrum")
    return others


def unreadable_advice(frame_rate: int, kbps: int, algorithm: SignalAlgorithm) -> str:
    """Say what may help when no level of a message is read back from an MP3 file."""
    higher = [rate for rate in mpeg_file.allowed_bitrates(frame_rate) if rate > kbps]
    tries = [f"a higher bitrate (--bitrate {higher[-1]})"] if higher else []
    tries.append("a longer or louder sound")
    if not is_phase(algorithm):
        tries.append("phase (which survives MP3 best)")
    tries.append("an output name that ends in .wav, .flac, or .aiff")
    return f"Try {', '.join(tries[:-1])}, or {tries[-1]}."


def read_back_mp3(
    decoded: AudioData, message_bytes: bytes, algorithm: SignalAlgorithm, passphrase_bytes: bytes | None
) -> float | None:
    """Return how hard a message was to correct in decoded sound, or None if it is not read back exactly."""
    sound = signal_file.sound_in_memory(decoded)
    try:
        if passphrase_bytes is not None and has_passphrase_pattern(algorithm):
            found, strain, _ = signal_keyed.read_message(sound, passphrase_bytes, algorithm)
        else:
            header_found = signal_file.find_header(sound, algorithm)
            if header_found is None:
                return None
            header, header_strain, upside_down = header_found
            restored = signal_file.read_container(sound, algorithm, header, upside_down)
            found = open_container(restored.data, passphrase_bytes)
            strain = max(header_strain, restored.strain)
    except StegoError:
        return None
    return strain if found == message_bytes else None


def change_snr(original: AudioData, changed: AudioData, gain: float = 1.0) -> float | None:
    """
    Return how much louder a sound is than the change that hides the message, in dB, or None if nothing
    changed.

    :param gain: What every sample was multiplied by. The change is measured against the original at that
        volume, so that a quieter file does not count as part of the message.
    """
    np = load_numpy()
    before = gain * to_numbers(sample_bytes(original.frames, original.channels, original.sample_width))
    after = to_numbers(sample_bytes(changed.frames, changed.channels, changed.sample_width))
    noise = float(np.sum((after - before) ** 2))
    power = float(np.sum(before**2))
    if noise == 0 or power == 0:
        return None
    return 10 * math.log10(power / noise)


def read_hidden_bytes(audio: wave.Wave_read, algorithm: Algorithm, size: int) -> bytes:
    """Read the first hidden bytes from the lowest byte of each sample."""
    samples = size * 8 // algorithm.bits_per_byte * algorithm.samples_per_group
    sample_width = audio.getsampwidth()
    sample_bytes = read_first_bytes(audio, samples * sample_width)
    return bits_to_bytes(extract_groups(sample_bytes[::sample_width], algorithm))


def find_header(
    audio: wave.Wave_read, path: str, algorithm: Algorithm | SignalAlgorithm
) -> signal_file.FoundHeader | None:
    """Read the container header, and refuse a length that does not fit in the audio."""
    if isinstance(algorithm, SignalAlgorithm):
        return signal_file.find_header(signal_file.sound_in_file(audio, path), algorithm)
    header = parse_header(read_hidden_bytes(audio, algorithm, HEADER_SIZE))
    if header is None:
        return None
    samples = count_sample_bytes(audio, path) // audio.getsampwidth()
    if header.container_size > algorithm.count_bytes(samples):
        raise DamagedMessageError("The hidden message is damaged: it is longer than the audio file.")
    return signal_file.FoundHeader(header, 0.0, False)


def read_found_header(path: str, algorithm: Algorithm | SignalAlgorithm) -> signal_file.FoundHeader | None:
    """Return the header of a hidden message and how it was read, or None if this algorithm finds none."""
    with open_audio(path) as audio:
        return find_header(audio, path, algorithm)


def read_header(path: str, algorithm: Algorithm | SignalAlgorithm) -> Header | None:
    """Return the header of a hidden message, or None if this algorithm finds no message."""
    found = read_found_header(path, algorithm)
    return None if found is None else found.header


class Revealed(NamedTuple):
    """
    A message that was read.

    :param upside_down: Whether it was read from the sound turned upside down
    """

    message: str
    upside_down: bool = False


def reveal_in_sound(
    sound: signal_file.Sound,
    algorithm: SignalAlgorithm,
    passphrase: str | None,
    passphrase_bytes: bytes | None,
) -> Revealed:
    """Read a message hidden in whole blocks of sound, as the sound is or upside down."""
    found = signal_file.find_header(sound, algorithm)
    if found is None and passphrase_bytes is not None and has_passphrase_pattern(algorithm):
        opened = signal_keyed.read_message(sound, passphrase_bytes, algorithm)
        return Revealed(bytes_to_message(opened.message), opened.upside_down)
    if found is None:
        raise NoMessageError(NO_MESSAGE)
    check_passphrase_use(found.header, passphrase)
    restored = signal_file.read_container(sound, algorithm, found.header, found.upside_down)
    return Revealed(bytes_to_message(open_container(restored.data, passphrase_bytes)), found.upside_down)


def reveal(path: str, algorithm: Algorithm | SignalAlgorithm, *, passphrase: str | None = None) -> Revealed:
    """
    Read a hidden message from an audio file, and say how it was read.

    :param path: Path to the encoded audio file
    :param algorithm: The algorithm that was used to hide the message
    :param passphrase: The passphrase of an encrypted message
    """
    check_algorithm(algorithm)
    check_key(algorithm, passphrase)
    passphrase_bytes = None if passphrase is None else crypto.passphrase_to_bytes(passphrase)
    with open_audio(path) as audio:
        if isinstance(algorithm, SignalAlgorithm):
            sound = signal_file.sound_in_file(audio, path)
            return reveal_in_sound(sound, algorithm, passphrase, passphrase_bytes)
        if algorithm.keyed and passphrase_bytes is not None:
            samples = count_sample_bytes(audio, path) // audio.getsampwidth()
            return Revealed(bytes_to_message(keyed.read_message(audio, samples, passphrase_bytes, algorithm)))
        found = find_header(audio, path, algorithm)
        if found is None:
            raise NoMessageError(NO_MESSAGE)
        header = found.header
        check_passphrase_use(header, passphrase)
        container = read_hidden_bytes(audio, algorithm, header.container_size)
    if len(container) < header.container_size:
        raise DamagedMessageError("The audio file ends before the hidden message does.")
    return Revealed(bytes_to_message(open_container(container, passphrase_bytes)))


def decode(path: str, algorithm: Algorithm | SignalAlgorithm, *, passphrase: str | None = None) -> str:
    """
    Read a hidden message from an audio file.

    :param path: Path to the encoded audio file
    :param algorithm: The algorithm that was used to hide the message
    :param passphrase: The passphrase of an encrypted message
    :return: The hidden message
    """
    return reveal(path, algorithm, passphrase=passphrase).message
