"""The reveal command, and reading messages for other commands."""

import argparse
from dataclasses import dataclass

from audiosteg.algorithms.detection import (
    detect,
    passphrase_only_here,
    reveal_with_passphrase,
    undetectable_here,
)
from audiosteg.algorithms.detection import reveal as reveal_message
from audiosteg.algorithms.registry import ALGORITHMS, reading_key
from audiosteg.cli.errors import NO_MESSAGE_HINT
from audiosteg.cli.options import add_reading_options, file_path, passphrase_source
from audiosteg.cli.passphrase import BYTE_ORDER_MARK, PassphraseSource
from audiosteg.cli.results import RevealResult
from audiosteg.cli.views import View
from audiosteg.core import crypto
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.core.stego_file import has_passphrase_pattern, read_header
from audiosteg.core.wav_io import open_audio
from audiosteg.errors import NoMessageError, NotEncryptedError, WrongPassphraseError

HELP = "read a hidden message"
EXAMPLES = """examples:
  audiosteg reveal song.stego.wav
  audiosteg reveal song.stego.wav > message.txt
  audiosteg reveal song.stego.wav --passphrase_file key.txt
"""


def join_words(words: tuple[str, ...], last: str = "and") -> str:
    """Return words as a list in a sentence, such as "a, b, and c"."""
    if len(words) < 3:
        return f" {last} ".join(words)
    return f"{', '.join(words[:-1])}, {last} {words[-1]}"


def passphrase_words() -> str:
    """Return the names of the algorithms whose messages only a passphrase finds here, as in a sentence."""
    return join_words(passphrase_only_here(), "or")


def not_checked(keys: tuple[str, ...]) -> list[str]:
    """Return a sentence about the algorithms whose messages could not be looked for, if there are any."""
    if not keys:
        return []
    return [
        f"Messages of {join_words(keys)} cannot be detected here, because NumPy is missing. "
        'To install it, run: pip install ".[signal]"'
    ]


@dataclass(frozen=True)
class HiddenMessage:
    """Where a message is, or may be, and how to read it."""

    file: str
    algorithm: str | None
    encrypted: bool


def find_message(file: str, algorithm: str | None = None, has_passphrase: bool = False) -> HiddenMessage:
    """
    Find out how a message is hidden.

    :param file: Path to the encoded audio file
    :param algorithm: The name of the algorithm, or None to detect it
    :param has_passphrase: Whether there is a passphrase to try if no message is detected
    :return: How to read the message. Without an algorithm, every one that only a passphrase finds is tried.
    """
    if algorithm is not None and ALGORITHMS[algorithm].keyed:
        with open_audio(file):
            return HiddenMessage(file, algorithm, encrypted=True)
    if algorithm is not None:
        header = read_header(file, ALGORITHMS[algorithm])
        if header is None and has_passphrase_pattern(ALGORITHMS[algorithm]):
            return HiddenMessage(file, algorithm, encrypted=True)
        if header is None:
            error = NoMessageError(f"No message hidden with {algorithm} was found.")
            error.add_note("To detect the algorithm, leave out -a.")
            raise error
        return HiddenMessage(file, reading_key(algorithm), encrypted=header.encrypted)
    detected = detect(file)
    if detected is None and has_passphrase:
        return HiddenMessage(file, None, encrypted=True)
    if detected is None:
        error = NoMessageError("No hidden message was found.")
        error.add_note(NO_MESSAGE_HINT)
        error.add_note(f"If it was hidden with {passphrase_words()}, add -p and the passphrase that hid it.")
        for sentence in not_checked(undetectable_here()):
            error.add_note(sentence)
        raise error
    keys = [key for key, known in ALGORITHMS.items() if known is detected[0]]
    return HiddenMessage(file, keys[0], encrypted=detected[1].encrypted)


def read_message(hidden: HiddenMessage, passphrase: str | None) -> RevealResult:
    """Read a message."""
    if hidden.algorithm is None:
        if passphrase is None:
            raise NoMessageError("No hidden message was found.")
        key, revealed = reveal_with_passphrase(hidden.file, passphrase)
        return RevealResult(hidden.file, key, True, revealed.message, revealed.upside_down)
    revealed = reveal_message(hidden.file, ALGORITHMS[hidden.algorithm], passphrase=passphrase)
    return RevealResult(
        hidden.file, hidden.algorithm, passphrase is not None, revealed.message, revealed.upside_down
    )


def add_keyed_hint(error: Exception, hidden: HiddenMessage) -> None:
    """Say how to read a keyed message in a file that also holds one in its sound."""
    if hidden.algorithm is not None and isinstance(ALGORITHMS[hidden.algorithm], SignalAlgorithm):
        error.add_note(
            f"If you expect a message of {passphrase_words()}, which this file can hold too, "
            f"add {join_words(tuple(f'-a {key}' for key in passphrase_only_here()), 'or')}."
        )


def get_passphrase(hidden: HiddenMessage, passphrases: PassphraseSource, view: View) -> str | None:
    """Get the passphrase of an encrypted message, and refuse one that cannot protect a message."""
    if hidden.encrypted:
        crypto.check_available()
        return passphrases.read(view.note)
    if passphrases.wanted:
        error = NotEncryptedError(
            "The hidden message is not encrypted, so the passphrase cannot protect it. It may not be the "
            "message you expect. To read it anyway, leave out the passphrase option."
        )
        add_keyed_hint(error, hidden)
        raise error
    return None


def reveal(args: argparse.Namespace, view: View) -> RevealResult:
    """Read the message that the command line describes."""
    passphrases = passphrase_source(args)
    hidden = find_message(args.file, args.algorithm, passphrases.wanted)
    passphrase = get_passphrase(hidden, passphrases, view)
    try:
        return read_message(hidden, passphrase)
    except (NoMessageError, WrongPassphraseError) as error:
        if isinstance(error, WrongPassphraseError):
            add_keyed_hint(error, hidden)
        elif args.algorithm is None and undetectable_here():
            error.add_note(" ".join([NO_MESSAGE_HINT, *not_checked(undetectable_here())]))
        if passphrase is not None and passphrase.startswith(BYTE_ORDER_MARK):
            error.add_note(
                "The passphrase file starts with a byte order mark (BOM), which counts as part of the "
                "passphrase. Try the file saved as UTF-8 without BOM."
            )
        raise


def run(args: argparse.Namespace, view: View) -> int:
    """Run the command. Return the exit code."""
    view.show_reveal(reveal(args, view))
    return 0


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of this command."""
    parser.add_argument("file", type=file_path, metavar="FILE", help="the audio file with the hidden message")
    add_reading_options(parser)
