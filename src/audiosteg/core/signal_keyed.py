"""Hide an encrypted container in blocks whose pattern comes from a passphrase, and read it back."""

from typing import NamedTuple

from audiosteg.core import crypto
from audiosteg.core.header import HEADER_SIZE, Header
from audiosteg.core.keyed import DAMAGED, NOT_FOUND
from audiosteg.core.protection import FEWEST_PARITY, Restored, restore
from audiosteg.core.reed_solomon import make_parity
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.core.signal_file import (
    Sound,
    embed_container,
    find_header,
    read_container,
    read_hidden_signs,
    signs_to_bytes,
    ways_up,
)
from audiosteg.core.wav_io import AudioData
from audiosteg.errors import DamagedMessageError, NoMessageError, WrongPassphraseError

PATTERN_PURPOSE = b"audiosteg spread 1: pattern"
ENCRYPTION_PURPOSE = b"audiosteg spread 1: encryption"


class Keys(NamedTuple):
    """The two keys that come from one passphrase and one salt."""

    pattern: bytes
    encryption: bytes


def split_key(key: bytes) -> Keys:
    """Make a key for the patterns and an independent one for the encryption."""
    return Keys(crypto.derive_subkey(key, PATTERN_PURPOSE), crypto.derive_subkey(key, ENCRYPTION_PURPOSE))


def hide_message(audio: AudioData, message: bytes, passphrase: bytes, algorithm: SignalAlgorithm) -> float:
    """
    Encrypt a message and hide it. The salt comes first, in the public pattern, and the rest in its own.

    :param audio: The sound to change
    :param message: The message bytes
    :param passphrase: The bytes from passphrase_to_bytes
    :param algorithm: An algorithm whose patterns a passphrase can decide
    :return: What every sample was multiplied by: 1, or less if the result would be too loud
    """
    crypto.load_aes_gcm()
    salt = crypto.new_salt()
    keys = split_key(crypto.derive_key(passphrase, salt))
    header = Header(True, len(message)).to_bytes()
    stored = header + crypto.seal(message, header, keys.encryption)
    prefix = salt + make_parity(salt, FEWEST_PARITY)
    return embed_container(audio, stored, algorithm.with_pattern(keys.pattern), prefix)


class Opened(NamedTuple):
    """
    A message that was found and decrypted.

    :param strain: How hard the hardest part was to correct, from 0 to 1
    :param upside_down: Whether it was read from the sound turned upside down
    """

    message: bytes
    strain: float
    upside_down: bool


def find_salt(sound: Sound, algorithm: SignalAlgorithm) -> tuple[Restored, bool] | None:
    """
    Read the salt, as the sound is or upside down, and say which. The salt blocks are measured once.

    A salt of only zeros is what silence reads as, so it means no message.
    """
    keyed = algorithm.with_pattern(b"")
    signs = read_hidden_signs(sound, keyed, 0, keyed.prefix_size)
    for way in ways_up(algorithm, None):
        salt = restore(signs_to_bytes(signs, way), FEWEST_PARITY)
        if salt is not None and any(salt.data):
            return salt, way
    return None


def read_message(sound: Sound, passphrase: bytes, algorithm: SignalAlgorithm) -> Opened:
    """
    Find and decrypt a message. Until the passphrase proves right, only the salt and the header are read.

    The way up that gives the salt is used for the rest, so a salt of only zeros means no message, without
    running scrypt.

    :param sound: The frames of the file
    :param passphrase: The bytes from passphrase_to_bytes
    :param algorithm: An algorithm whose patterns a passphrase can decide
    :return: The message bytes, how hard the hardest part was to correct, and the way up
    """
    if not algorithm.largest_container(sound.frames, encrypted=True):
        raise NoMessageError(NOT_FOUND)
    crypto.load_aes_gcm()
    found_salt = find_salt(sound, algorithm)
    if found_salt is None:
        raise NoMessageError(NOT_FOUND)
    salt, upside_down = found_salt
    keys = split_key(crypto.derive_key(passphrase, salt.data))
    keyed = algorithm.with_pattern(keys.pattern)
    found = find_header(sound, keyed, upside_down)
    if found is None:
        raise NoMessageError(NOT_FOUND)
    if not found.header.encrypted:
        raise DamagedMessageError(DAMAGED)
    restored = read_container(sound, keyed, found.header, upside_down)
    container = restored.data
    try:
        message = crypto.unseal(container[HEADER_SIZE:], container[:HEADER_SIZE], keys.encryption)
    except WrongPassphraseError as error:
        raise DamagedMessageError(DAMAGED) from error
    return Opened(message, max(salt.strain, found.strain, restored.strain), upside_down)
