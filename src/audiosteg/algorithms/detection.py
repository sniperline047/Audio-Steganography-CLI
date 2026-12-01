"""Find out which algorithm hid a message, read the message, and hide one that nothing older hides."""

from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.core import stego_file
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.crypto import passphrase_to_bytes
from audiosteg.core.header import Header
from audiosteg.core.signal_algorithm import SignalAlgorithm, has_numpy
from audiosteg.core.signal_file import old_message_error
from audiosteg.core.stego_file import Revealed
from audiosteg.core.wav_io import AudioData
from audiosteg.errors import NoMessageError

PASSPHRASE_ONLY = tuple(
    key
    for key, known in ALGORITHMS.items()
    if known.keyed or (isinstance(known, SignalAlgorithm) and known.pattern_from_passphrase)
)


def can_detect(algorithm: Algorithm | SignalAlgorithm) -> bool:
    """Say whether messages of an algorithm can be detected here without a passphrase."""
    return algorithm.detectable and can_search(algorithm)


def undetectable_here() -> tuple[str, ...]:
    """Return the names of the algorithms whose messages could be detected if NumPy was installed."""
    return tuple(key for key, known in ALGORITHMS.items() if known.detectable and not can_detect(known))


def detect(path: str) -> tuple[Algorithm | SignalAlgorithm, Header] | None:
    """Return the first algorithm that finds a message without a passphrase, with its header, or None."""
    for algorithm in ALGORITHMS.values():
        if not can_detect(algorithm):
            continue
        header = stego_file.read_header(path, algorithm)
        if header is not None:
            return algorithm, header
    return None


def can_search(algorithm: Algorithm | SignalAlgorithm) -> bool:
    """Say whether an algorithm can look for a message here."""
    return not isinstance(algorithm, SignalAlgorithm) or has_numpy()


def passphrase_only_here() -> tuple[str, ...]:
    """Return the names of the algorithms whose messages only a passphrase finds, and that can look here."""
    return tuple(key for key in PASSPHRASE_ONLY if can_search(ALGORITHMS[key]))


def reveal_with_passphrase(path: str, passphrase: str) -> tuple[str, Revealed]:
    """
    Look for a message that only a passphrase finds, with every algorithm that hides one in turn.

    :return: The name of the algorithm that found it, and the message
    """
    error = NoMessageError("No hidden message was found.")
    for key in passphrase_only_here():
        try:
            return key, stego_file.reveal(path, ALGORITHMS[key], passphrase=passphrase)
        except NoMessageError as missing:
            error = missing
    raise error


def reveal(
    path: str,
    algorithm: Algorithm | SignalAlgorithm | None = None,
    *,
    passphrase: str | None = None,
) -> Revealed:
    """Do what decode does, and also say whether the message was read from the sound upside down."""
    if passphrase is not None:
        passphrase_to_bytes(passphrase)
    if algorithm is None:
        detected = detect(path)
        if detected is None and passphrase is not None:
            return reveal_with_passphrase(path, passphrase)[1]
        if detected is None:
            raise NoMessageError("No hidden message was found.")
        algorithm = detected[0]
    return stego_file.reveal(path, algorithm, passphrase=passphrase)


def decode(
    path: str,
    algorithm: Algorithm | SignalAlgorithm | None = None,
    *,
    passphrase: str | None = None,
) -> str:
    """
    Read a hidden message from a WAV file.

    A message of SPREAD_SPECTRUM or PHASE is also read from the sound turned upside down.

    :param path: Path to the encoded audio file
    :param algorithm: The algorithm that hid the message, or None to detect it
    :param passphrase: The passphrase of an encrypted message. It is refused if the message
        is not encrypted. If no message is detected, it is also tried on every algorithm whose
        messages only a passphrase finds: LSB_KEYED, and SPREAD_SPECTRUM if NumPy is installed.
    :return: The hidden message
    """
    return reveal(path, algorithm, passphrase=passphrase).message


def refuse_detectable(audio: AudioData) -> None:
    """Refuse frames in which any algorithm detects a message, because only a passphrase finds the new one."""
    for algorithm in ALGORITHMS.values():
        if can_detect(algorithm) and stego_file.finds_message(audio, algorithm):
            raise old_message_error(algorithm.name)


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

    A message that only the passphrase finds is refused if an older message would still be detected,
    because that one would be found instead.

    :param input_path: Path to the original audio file
    :param output_path: Path to the new audio file
    :param message: The message to hide
    :param algorithm: The algorithm that hides the bits
    :param passphrase: The passphrase that encrypts the message, or None for no encryption
    :param overwrite: Whether an existing output file may be replaced
    :param bitrate: The bitrate of an MP3 file in kbps, or None for the usual one. MP3 files can be saved
        with ECHO, SPREAD_SPECTRUM, and PHASE, after the message is read back from their bytes.
    """
    stego_file.hide_message(
        input_path, output_path, message, algorithm, passphrase, overwrite, refuse_detectable, bitrate
    )
