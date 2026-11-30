"""Find out which algorithm hid a message, and read the message."""

from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.core import stego_file
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.crypto import passphrase_to_bytes
from audiosteg.core.header import Header
from audiosteg.core.signal_algorithm import SignalAlgorithm, has_numpy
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


def decode_with_passphrase(path: str, passphrase: str) -> tuple[str, str]:
    """
    Look for a message that only a passphrase finds, with every algorithm that hides one in turn.

    :return: The name of the algorithm that found it, and the message
    """
    error = NoMessageError("No hidden message was found.")
    for key in PASSPHRASE_ONLY:
        if not can_search(ALGORITHMS[key]):
            continue
        try:
            return key, stego_file.decode(path, ALGORITHMS[key], passphrase=passphrase)
        except NoMessageError as missing:
            error = missing
    raise error


def decode(
    path: str,
    algorithm: Algorithm | SignalAlgorithm | None = None,
    *,
    passphrase: str | None = None,
) -> str:
    """
    Read a hidden message from a WAV file.

    :param path: Path to the encoded audio file
    :param algorithm: The algorithm that hid the message, or None to detect it
    :param passphrase: The passphrase of an encrypted message. It is refused if the message
        is not encrypted. If no message is detected, it is also tried on every algorithm whose
        messages only a passphrase finds: LSB_KEYED, and SPREAD_SPECTRUM if NumPy is installed.
    :return: The hidden message
    """
    if passphrase is not None:
        passphrase_to_bytes(passphrase)
    if algorithm is None:
        detected = detect(path)
        if detected is None and passphrase is not None:
            return decode_with_passphrase(path, passphrase)[1]
        if detected is None:
            raise NoMessageError("No hidden message was found.")
        algorithm = detected[0]
    return stego_file.decode(path, algorithm, passphrase=passphrase)
