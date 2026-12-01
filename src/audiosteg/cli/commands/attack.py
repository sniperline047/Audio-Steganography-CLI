"""The attack command."""

import argparse
import tempfile
from dataclasses import dataclass

from audiosteg.algorithms.detection import PASSPHRASE_ONLY, can_search, passphrase_only_here
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.analysis.attacks import ATTACKS, DEFAULT_SEED, Spell, damage, parse_spell
from audiosteg.analysis.robustness import (
    DAMAGED,
    EXACT,
    NOT_FOUND,
    PASSPHRASE_KEYS,
    TABLE_KEYS,
    WRONG,
    SurvivalTable,
    survival_table,
    table_spells,
    wrong_share,
)
from audiosteg.cli.commands.hide import (
    LONG_SAMPLE_WORD,
    check_not_source,
    check_output,
    find_input,
    may_replace,
)
from audiosteg.cli.commands.reveal import HiddenMessage, find_message, join_words, read_message
from audiosteg.cli.errors import UsageError
from audiosteg.cli.message_input import MessageSource
from audiosteg.cli.options import add_message_options, file_path, passphrase_source
from audiosteg.cli.results import RevealResult
from audiosteg.cli.views import View
from audiosteg.core import crypto
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.audio_format import WAV, copy_name, detect_format
from audiosteg.core.signal_algorithm import SignalAlgorithm, has_numpy
from audiosteg.core.stego_file import has_passphrase_pattern, message_fits, read_header
from audiosteg.core.wav_io import AudioData, measure_input, read_audio, write_audio
from audiosteg.errors import (
    MissingLibraryError,
    NoMessageError,
    StegoError,
    UnsuitableAudioError,
    UnsupportedFormatError,
)

HELP = "damage a copy of an audio file on purpose, to see which messages survive"
EXAMPLES = """examples:
  audiosteg attack song.stego.wav --with noise:30dB  save song.stego.damaged.wav
  audiosteg attack song.stego.wav --with gain:-6dB --with echo -o worse.wav
  audiosteg attack sample_long --table               what survives what
  audiosteg attack sample_long --table -a phase --with low_pass:4000Hz
"""
OATH = "I solemnly swear that I am up to no good."
UNCHECKED, UNKNOWN = "unchecked", "unknown"
KEYED_HINT = (
    "A message of {words} cannot be checked without its passphrase. Add -p or --passphrase_file to check one."
)
CRYPTO_INSTALL = 'they need the encryption library. To install it, run: pip install ".[crypto]"'
CRYPTO_HINT = "A message of {words} cannot be checked here: " + CRYPTO_INSTALL
LIMIT = 1 << 20
NEEDS_NUMPY = (
    'The attack command needs an optional library (NumPy). To install it, run: pip install ".[signal]"'
)


@dataclass(frozen=True)
class AttackResult:
    """
    A damaged copy was written, and its message was read again.

    :param algorithm: The algorithm of the message that was found before, or None
    :param encrypted: Whether that message is encrypted, or None if nobody can tell without the passphrase
    :param outcome: exact, damaged, wrong, not_found, unchecked, or unknown (a message that only a
        passphrase finds, and no passphrase), or None if there was no message before
    :param wrong_bits: The share of hidden bits that changed, or None where it cannot be measured
    :param keyed_hint: What to say about messages that only a passphrase finds, or None
    :param only_with_passphrase: The algorithm that was named but cannot look without its passphrase, or None
    :param upside_down: Whether the message was read again from the sound turned upside down
    """

    input_file: str
    output_file: str
    spells: tuple[str, ...]
    seed: int
    algorithm: str | None
    encrypted: bool | None
    outcome: str | None
    wrong_bits: float | None
    keyed_hint: str | None = None
    only_with_passphrase: str | None = None
    upside_down: bool = False


def check_numpy() -> None:
    """Refuse to start without NumPy, which every attack needs."""
    if not has_numpy():
        error = MissingLibraryError(NEEDS_NUMPY)
        error.add_note("Without it, the other commands work as before.")
        raise error


def spell_word(text: str) -> Spell:
    """Read the value of --with."""
    try:
        return parse_spell(text)
    except ValueError as error:
        raise UsageError(str(error)) from error


def seed_number(text: str) -> int:
    """Read the value of --seed."""
    if not text.isdigit() or int(text) >= 2**32:
        raise UsageError("--seed needs a whole number from 0 to 4294967295.")
    return int(text)


def default_output(input_file: str) -> str:
    """Return the name of the damaged copy, in the current folder. A lossless file keeps its format."""
    try:
        audio_format = detect_format(input_file)
    except (OSError, UnsupportedFormatError):
        audio_format = WAV
    return copy_name(input_file, audio_format, "damaged")


def check_options(args: argparse.Namespace) -> None:
    """Refuse options that belong to the other way of using the command."""
    if args.table:
        if args.output is not None or args.force:
            raise UsageError("--table writes no file, so -o and --force cannot be used with it.")
        return
    if args.message is not None or args.message_file is not None:
        raise UsageError("-m and --message_file are for --table. A damaged copy is checked against itself.")
    if not args.spells:
        raise UsageError("Choose an attack, such as --with noise:30dB, or add --table.")
    if args.algorithm is not None and len(args.algorithm) > 1:
        raise UsageError("Without --table, -a can be given once.")


def read_before(hidden: HiddenMessage, passphrase: str | None) -> RevealResult | None:
    """Read the message before the attack, or None if it was damaged already. A wrong passphrase fails."""
    try:
        return read_message(hidden, passphrase)
    except StegoError:
        if passphrase is not None:
            raise
        return None


def still_found(path: str, algorithm: Algorithm | SignalAlgorithm) -> bool:
    """Say whether an algorithm still finds the start of a message, even a damaged one."""
    try:
        return read_header(path, algorithm) is not None
    except StegoError:
        return True


def read_after(
    input_file: str, output_file: str, hidden: HiddenMessage, passphrase: str | None, before: str | None
) -> tuple[str, bool]:
    """
    Say what happened to the message: the same text, damaged, not found, or not checked.

    :return: The outcome, and whether the copy was read from the sound upside down
    """
    try:
        if before is None:
            algorithm = ALGORITHMS[str(hidden.algorithm)]
            return (UNCHECKED if still_found(output_file, algorithm) else NOT_FOUND), False
        copy = HiddenMessage(output_file, hidden.algorithm, hidden.encrypted)
        after = read_message(copy, passphrase)
    except NoMessageError:
        return NOT_FOUND, False
    except StegoError:
        return DAMAGED, False
    return (EXACT if after.message == before else WRONG), after.upside_down


def measure_bits(input_file: str, output_file: str, hidden: HiddenMessage) -> float | None:
    """Return the share of hidden bits that changed, where the message is in a known place."""
    if hidden.algorithm is None or ALGORITHMS[hidden.algorithm].keyed:
        return None
    algorithm = ALGORITHMS[hidden.algorithm]
    header = read_header(input_file, algorithm)
    if header is None:
        return None
    return wrong_share(input_file, output_file, algorithm, header.container_size)


def find_before(input_file: str, algorithm: str | None, wanted: bool) -> HiddenMessage | None:
    """Find the message of the file before it is damaged, or return None."""
    try:
        return find_message(input_file, algorithm, wanted)
    except NoMessageError:
        return None


def damaged_audio(input_file: str, spells: list[Spell], seed: int, view: View) -> AudioData:
    """Damage the sound of a file. A problem of an attack says to choose another value."""
    audio = read_audio(input_file)
    if audio.channels == 1 and any(spell.attack is ATTACKS["mono"] for spell in spells):
        view.note("The sound already has one channel, so mono changes nothing.")
    try:
        return damage(audio, spells, seed)
    except UnsuitableAudioError as error:
        if not getattr(error, "__notes__", None):
            error.add_note("Choose another value for this attack.")
        raise


def only_a_passphrase_finds(input_file: str, hidden: HiddenMessage) -> bool:
    """Say whether the message may be one that only a passphrase finds, rather than one that was detected."""
    algorithm = ALGORITHMS.get(str(hidden.algorithm))
    return (
        algorithm is None
        or algorithm.keyed
        or (has_passphrase_pattern(algorithm) and read_header(input_file, algorithm) is None)
    )


def can_encrypt() -> bool:
    """Say whether this system can encrypt, which reading a message that only a passphrase finds needs."""
    try:
        crypto.check_available()
    except MissingLibraryError:
        return False
    return True


def keyed_hint(input_file: str) -> str | None:
    """Say how to check a message that only a passphrase finds, if this sound could hold one."""
    size = measure_input(input_file)
    keys = tuple(
        key
        for key in PASSPHRASE_ONLY
        if can_search(ALGORITHMS[key]) and message_fits(0, size.samples, ALGORITHMS[key], True, size.channels)
    )
    if not keys:
        return None
    hint = KEYED_HINT if can_encrypt() else CRYPTO_HINT
    return hint.format(words=join_words(keys, "or"))


def attack_file(
    args: argparse.Namespace, view: View, passphrase: str | None = None, asked: bool = False
) -> AttackResult:
    """
    Write a damaged copy, and say what happened to its message.

    :param passphrase: A passphrase that was asked for already, as the guided mode does
    :param asked: Whether the person was already asked about a message that only a passphrase finds
    """
    input_file = find_input(args.input)
    chosen_output = default_output(input_file) if args.output is None else args.output
    output_file, exists = check_output(input_file, chosen_output, holds_message=False)
    check_not_source(output_file, [args.passphrase_file])
    overwrite = exists and may_replace(output_file, args.force)
    passphrases = passphrase_source(args)
    wanted = passphrases.wanted or passphrase is not None
    if wanted:
        crypto.check_available()
    algorithm = args.algorithm[0] if args.algorithm else None
    hidden = find_before(input_file, algorithm, wanted)
    if hidden is not None and hidden.encrypted and passphrase is None:
        passphrase = passphrases.read(view.note)
    if hidden is None or not hidden.encrypted:
        passphrase = None
    spells = tuple(spell.label for spell in args.spells)
    if hidden is not None and passphrase is None and only_a_passphrase_finds(input_file, hidden):
        view.progress("Damaging a copy...")
        damaged = damaged_audio(input_file, args.spells, args.seed, view)
        write_audio(input_file, output_file, damaged, overwrite)
        hint = (
            KEYED_HINT.format(words=hidden.algorithm)
            if can_encrypt()
            else CRYPTO_HINT.format(words=hidden.algorithm)
        )
        return AttackResult(
            input_file, output_file, spells, args.seed, None, None, UNKNOWN, None, hint, hidden.algorithm
        )
    revealed = None if hidden is None else read_before(hidden, passphrase)
    if hidden is not None and revealed is not None:
        hidden = HiddenMessage(input_file, revealed.algorithm, hidden.encrypted)
    view.progress("Damaging a copy...")
    write_audio(input_file, output_file, damaged_audio(input_file, args.spells, args.seed, view), overwrite)
    if hidden is None:
        advice = None if wanted or asked or algorithm is not None else keyed_hint(input_file)
        return AttackResult(input_file, output_file, spells, args.seed, None, False, None, None, advice)
    before = None if revealed is None else revealed.message
    outcome, upside_down = read_after(input_file, output_file, hidden, passphrase, before)
    return AttackResult(
        input_file,
        output_file,
        spells,
        args.seed,
        hidden.algorithm,
        hidden.encrypted,
        outcome,
        measure_bits(input_file, output_file, hidden),
        upside_down=upside_down,
    )


def attack_table(args: argparse.Namespace, view: View) -> SurvivalTable:
    """Hide a message with every algorithm, damage every copy, and read them back."""
    cover = find_input(args.input)
    if args.spells and not table_spells(args.spells, measure_input(cover).channels):
        raise UsageError("mono needs a sound with two or more channels. Choose other attacks with --with.")
    passphrases = passphrase_source(args)
    if passphrases.wanted:
        crypto.check_available()
    message = OATH
    if args.message is not None or args.message_file is not None:
        message = MessageSource(args.message, args.message_file).read("Message to hide: ", LIMIT)
    passphrase = passphrases.read_new(view.note)
    chosen = tuple(dict.fromkeys(args.algorithm)) if args.algorithm else (*TABLE_KEYS, *PASSPHRASE_KEYS)
    if passphrase is None and any(ALGORITHMS[key].keyed for key in chosen if args.algorithm):
        raise UsageError("lsb_keyed always needs a passphrase. Add -p or --passphrase_file.")
    plain = TABLE_KEYS if not args.algorithm else tuple(key for key in chosen if not ALGORITHMS[key].keyed)
    with tempfile.TemporaryDirectory(prefix="audiosteg_attack_") as folder:
        return survival_table(
            cover,
            message,
            folder,
            keys=plain,
            keyed_keys=tuple(key for key in PASSPHRASE_KEYS if key in chosen),
            spells=args.spells or None,
            passphrase=passphrase,
            seed=args.seed,
            progress=view.progress,
        )


def run(args: argparse.Namespace, view: View) -> int:
    """Run the command. Return the exit code."""
    check_options(args)
    check_numpy()
    from audiosteg.cli.attack_view import show_attack, show_attack_table

    if args.table:
        show_attack_table(view, attack_table(args, view), keyed_note(args))
    else:
        show_attack(view, attack_file(args, view))
    return 0


def keyed_note(args: argparse.Namespace, guided: bool = False) -> str | None:
    """Say how to add the algorithms that are left out of the table because there is no passphrase."""
    keys = passphrase_only_here()
    if passphrase_source(args).wanted or not keys:
        return None
    if not can_encrypt():
        return f"{join_words(keys)} with a passphrase are left out: {CRYPTO_INSTALL}"
    how = "run the command below with -p" if guided else "add -p or --passphrase_file"
    return f"{join_words(keys)} with a passphrase are left out. To add them, {how}."


def append_algorithm(text: str) -> str:
    """Check the name of an algorithm given to -a."""
    if text not in ALGORITHMS:
        raise UsageError(f"Unknown algorithm. Choose from: {', '.join(ALGORITHMS)}.")
    return text


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of this command."""
    parser.add_argument(
        "input",
        type=file_path,
        metavar="INPUT",
        help=f"the audio file to damage, or the word sample or {LONG_SAMPLE_WORD} (./sample means a file)",
    )
    parser.add_argument(
        "--with",
        dest="spells",
        action="append",
        type=spell_word,
        default=[],
        metavar="ATTACK",
        help=f"an attack, such as noise:30dB; repeat it to apply several in order: {', '.join(ATTACKS)}",
    )
    parser.add_argument(
        "--table",
        action="store_true",
        help="hide a message with every algorithm, apply every attack, and show what survives",
    )
    add_message_options(parser)
    parser.add_argument(
        "-a",
        "--algorithm",
        action="append",
        type=append_algorithm,
        metavar="ALGORITHM",
        help="with --table, only these algorithms (repeat it); else the algorithm of the message",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "-p",
        "--passphrase",
        action="store_true",
        help="ask for a passphrase: to read the message, or with --table for lsb_keyed and spread_spectrum",
    )
    group.add_argument(
        "--passphrase_file", type=file_path, metavar="FILE", help="read the passphrase from a file"
    )
    parser.add_argument(
        "--seed",
        type=seed_number,
        default=DEFAULT_SEED,
        metavar="N",
        help="the seed of noise, reverb, and, with --table, the random choices of lsb_matching and "
        f"lsb_parity: the same seed gives the same result (default: {DEFAULT_SEED})",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=file_path,
        metavar="OUTPUT",
        help="the damaged copy, FLAC or AIFF if it ends in .flac or .aiff, else WAV "
        "(default: INPUT.damaged.wav, or .flac or .aiff for such input, in this folder)",
    )
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
