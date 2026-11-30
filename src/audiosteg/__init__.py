"""Hide text messages in audio files and read them back."""

from audiosteg.algorithms.detection import decode, encode
from audiosteg.core.algorithm import Algorithm
from audiosteg.errors import (
    CapacityError,
    DamagedMessageError,
    InvalidMessageError,
    MissingLibraryError,
    NoMessageError,
    NotEncryptedError,
    PassphraseRequiredError,
    StegoError,
    UnsafeOutputError,
    UnsuitableAudioError,
    UnsupportedFormatError,
    WrongPassphraseError,
)

__all__ = [
    "Algorithm",
    "CapacityError",
    "DamagedMessageError",
    "InvalidMessageError",
    "MissingLibraryError",
    "NoMessageError",
    "NotEncryptedError",
    "PassphraseRequiredError",
    "StegoError",
    "UnsafeOutputError",
    "UnsuitableAudioError",
    "UnsupportedFormatError",
    "WrongPassphraseError",
    "decode",
    "encode",
]
