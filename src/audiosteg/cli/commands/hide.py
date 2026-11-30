"""The hide command."""

import argparse
import os
import sys
from dataclasses import dataclass, field
from importlib.resources import files

from audiosteg.algorithms.detection import refuse_detectable
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.errors import CancelledError, UsageError
from audiosteg.cli.options import (
    add_message_options,
    add_passphrase_options,
    algorithm_key,
    file_path,
    message_source,
    passphrase_source,
)
from audiosteg.cli.passphrase import PassphraseSource, can_ask
from audiosteg.cli.questions import ask_yes_no
from audiosteg.cli.results import HideResult
from audiosteg.cli.views import View, display_path
from audiosteg.core import crypto
from audiosteg.core.audio_format import MP3, WAV, copy_name, detect_format, output_format
from audiosteg.core.header import container_overhead
from audiosteg.core.message_codec import message_to_bytes
from audiosteg.core.mpeg_file import (
    DEFAULT_BITRATE,
    EVERY_BITRATE,
    allowed_bitrates,
    bitrate_like,
    check_bitrate,
    default_bitrate,
    list_numbers,
    measured_bitrate,
)
from audiosteg.core.signal_algorithm import SignalAlgorithm, check_library
from audiosteg.core.stego_file import count_message_bytes, hide_message, message_fits, saves_mp3
from audiosteg.core.wav_io import AudioSize, check_output_format, measure_input
from audiosteg.errors import CapacityError, PassphraseRequiredError, UnsafeOutputError, UnsupportedFormatError
from audiosteg.utils.output_path import check_output_path, normalize_output_path
from audiosteg.utils.text import escape_text

HELP = "hide a message in a copy of an audio file"
EXAMPLES = """examples:
  audiosteg hide sample -m "Hello"            use the included sample
  audiosteg hide song.wav -p                  ask for message and passphrase
  audiosteg hide song.wav -o secret.wav -a lsb_2 --message_file letter.txt
  audiosteg hide song.flac -m "Hello"         save song.stego.flac
  audiosteg hide song.mp3 -m "Hello"          read MP3, save song.stego.wav
  audiosteg hide sample_long -a phase -o map.mp3  save MP3, checked first
  audiosteg hide song.wav -a lsb_keyed -p     encrypt it and scatter its bits
  printf "Hello" | audiosteg hide song.wav    take the message from a pipe
"""
SAMPLE_FILE = str(files("audiosteg") / "data" / "sample.wav")
SAMPLE_WORD = "sample"
LONG_SAMPLE_WORD = "sample_long"
SAMPLE_FILES = {
    SAMPLE_WORD: SAMPLE_FILE,
    LONG_SAMPLE_WORD: str(files("audiosteg") / "data" / "sample_long.wav"),
}
SIZE_ADVICE = "Use a longer audio file or a shorter message."
MP3_SIZE_ADVICE = (
    "No algorithm that can be saved as MP3 holds it here. Use a longer audio file, a shorter message, "
    "or an output name that ends in .wav, .flac, or .aiff."
)
DEFAULT_ALGORITHM = next(iter(ALGORITHMS))


@dataclass(frozen=True)
class HideRequest:
    """Everything that is needed to hide a message. The output path must come from check_output."""

    input_file: str
    output_file: str
    message: str = field(repr=False)
    algorithm: str
    passphrase: str | None = field(repr=False)
    overwrite: bool
    bitrate: int | None = None


def find_input(word: str) -> str:
    """Return the path of an included sample for its word, and any other path unchanged."""
    return SAMPLE_FILES.get(word, word)


def default_output(input_file: str, algorithm: str | None = None) -> str:
    """
    Return the name of the output file, in the current folder. A lossless file keeps its format.

    An MP3 file keeps its format too if the algorithm can save MP3 files.
    """
    try:
        audio_format = detect_format(input_file)
    except (OSError, UnsupportedFormatError):
        audio_format = WAV
    mp3 = algorithm is not None and saves_mp3(ALGORITHMS[algorithm])
    return copy_name(input_file, audio_format, "stego", mp3)


def check_not_sample(output_file: str) -> None:
    """Refuse to replace a sample that is included in the package."""
    if not os.path.exists(output_file):
        return
    for sample in SAMPLE_FILES.values():
        if os.path.exists(sample) and os.path.samefile(output_file, sample):
            raise UnsafeOutputError("The output path is the included sample, which cannot be replaced.")


def check_output(
    input_file: str, chosen_path: str, holds_message: bool = True, mp3: bool = False
) -> tuple[str, bool]:
    """
    Refuse an unsafe output path or format. Return it normalized, and whether a file would be replaced.

    :param holds_message: Whether the file is a copy with a hidden message, or another sound
    :param mp3: Whether an MP3 file may be saved, because the algorithm can save one
    """
    output_file = normalize_output_path(chosen_path)
    check_output_format(input_file, output_file, holds_message, mp3)
    check_output_path(input_file, output_file, overwrite=True)
    check_not_sample(output_file)
    return output_file, os.path.exists(output_file)


def lowest_bitrate(algorithm: str) -> int:
    """Return the lowest MP3 bitrate of an algorithm, or 0 for one that cannot be saved as MP3."""
    known = ALGORITHMS[algorithm]
    return known.mp3_lowest_bitrate if isinstance(known, SignalAlgorithm) else 0


def input_bitrate(input_file: str, frame_rate: int, algorithm: str) -> int | None:
    """Return the bitrate like that of an MP3 input, at least the lowest of the algorithm, or None."""
    measured = measured_bitrate(input_file)
    return None if measured is None else bitrate_like(measured, frame_rate, lowest_bitrate(algorithm))


def choose_bitrate(
    output_file: str, algorithm: str, frame_rate: int, chosen: int | None, input_file: str | None = None
) -> int | None:
    """
    Return the bitrate of an MP3 output, or None for other files.

    Unless one was chosen, an MP3 input gives one like its own, so that the copy is not much larger, and
    any other input the usual one.
    """
    if output_format(output_file, mp3=True) != MP3:
        if chosen is not None and not saves_mp3(ALGORITHMS[algorithm]):
            raise UsageError(
                f"--bitrate is only for an MP3 output, and {algorithm} cannot be saved as MP3. "
                "Use phase, spread_spectrum, or echo for an MP3 output."
            )
        if chosen is not None:
            raise UsageError("--bitrate is only for an MP3 output, such as -o song.mp3.")
        return None
    bitrate = chosen
    if bitrate is None and input_file is not None:
        bitrate = input_bitrate(input_file, frame_rate, algorithm)
    if bitrate is None:
        bitrate = default_bitrate(frame_rate)
    check_bitrate(bitrate, frame_rate, lowest_bitrate(algorithm), algorithm)
    return bitrate


def bitrate_reason(input_file: str, bitrate: int, algorithm: str) -> str | None:
    """Say why an MP3 copy got the bitrate of an MP3 input, or return None for other inputs."""
    measured = measured_bitrate(input_file)
    if measured is None:
        return None
    return (
        f"The input MP3 has about {measured:.0f} kbps, so the copy uses {bitrate} kbps, the lowest bitrate "
        f"at or above it that {algorithm} allows. Choose another with --bitrate."
    )


def bitrate_number(text: str) -> int:
    """
    Read the value of --bitrate, such as 128 or 128kbps. Only a bitrate that MP3 files can have is read.

    Whether it suits the sample rate and the algorithm is checked later, as it depends on the file.
    """
    number = text.strip().lower().removesuffix("kbps").strip()
    if not (number.isascii() and number.isdigit()) or int(number) not in EVERY_BITRATE:
        raise UsageError(f"--bitrate needs a bitrate of MP3 files: {list_numbers(list(EVERY_BITRATE))} kbps.")
    return int(number)


def check_not_source(output_file: str, sources: list[str | None]) -> None:
    """Refuse to replace a file that holds the message or the passphrase."""
    for source in sources:
        if source is not None and os.path.exists(output_file) and os.path.samefile(source, output_file):
            raise UnsafeOutputError("The output path is the message file or the passphrase file.")


def largest_message(size: AudioSize, encrypted: bool) -> int:
    """Return the size of the largest message that fits with any algorithm."""
    return max(
        count_message_bytes(size.samples, known, encrypted, size.channels) for known in ALGORITHMS.values()
    )


def fitting_algorithms(
    message: str, size: AudioSize, encrypted: bool, bitrate: int | None = None
) -> list[str]:
    """
    Return the names of the algorithms that can hold a message.

    :param bitrate: The bitrate of an MP3 output, which only some algorithms can be saved at, or None
    """
    length = len(message_to_bytes(message))
    return [
        key
        for key, algorithm in ALGORITHMS.items()
        if message_fits(length, size.samples, algorithm, encrypted, size.channels)
        and (bitrate is None or saves_mp3_at(key, size.frame_rate, bitrate))
    ]


def saves_mp3_at(key: str, frame_rate: int, bitrate: int) -> bool:
    """Say whether an algorithm can be saved as MP3 at this bitrate and sample rate."""
    return saves_mp3(ALGORITHMS[key]) and bitrate in allowed_bitrates(frame_rate, lowest_bitrate(key))


def find_seconds(length: int, algorithm: SignalAlgorithm, encrypted: bool, frame_rate: int) -> float:
    """Return how many seconds of sound a message of this many bytes needs."""
    return algorithm.needed_frames(container_overhead(encrypted) + length, encrypted) / frame_rate


def advise(request: HideRequest) -> str:
    """Say how a message that is too large could fit."""
    size, encrypted = measure_input(request.input_file), request.passphrase is not None
    keys = fitting_algorithms(request.message, size, encrypted, request.bitrate)
    nothing_fits = MP3_SIZE_ADVICE if request.bitrate is not None else SIZE_ADVICE
    advice = (
        f"Use the algorithm {keys[0]}, which can hold it, or a longer audio file." if keys else nothing_fits
    )
    algorithm = ALGORITHMS[request.algorithm]
    if not isinstance(algorithm, SignalAlgorithm):
        return advice
    length = len(message_to_bytes(request.message))
    seconds = find_seconds(length, algorithm, encrypted, size.frame_rate)
    long = measure_input(SAMPLE_FILES[LONG_SAMPLE_WORD])
    if request.input_file == SAMPLE_FILE and message_fits(
        length, long.samples, algorithm, encrypted, long.channels
    ):
        duration = long.samples / long.channels / long.frame_rate
        advice = (
            f"The longer included tune, {LONG_SAMPLE_WORD} ({duration:.1f} s at {long.frame_rate:,} Hz), "
            f"is long enough. {advice}"
        )
    return (
        f"With {request.algorithm}, a message this long would need at least {seconds:.1f} s of sound "
        f"at {size.frame_rate:,} Hz. {advice}"
    )


def hide(request: HideRequest) -> HideResult:
    """Hide a message."""
    try:
        hidden = hide_message(
            request.input_file,
            request.output_file,
            request.message,
            ALGORITHMS[request.algorithm],
            request.passphrase,
            request.overwrite,
            refuse_detectable,
            request.bitrate,
        )
    except CapacityError as error:
        raise CapacityError(f"{error} {advise(request)}") from error
    return HideResult(
        request.input_file,
        request.output_file,
        request.algorithm,
        request.passphrase is not None,
        hidden.gain,
        hidden.mp3,
    )


def may_replace(output_file: str, force: bool) -> bool:
    """Ask before replacing a file. Without a terminal, only --force replaces it."""
    if force:
        return True
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise FileExistsError(f"The output file already exists: {display_path(output_file)}")
    if not ask_yes_no(f"{escape_text(display_path(output_file))} already exists. Overwrite it?"):
        raise CancelledError("Nothing was written.")
    return True


def find_passphrases(args: argparse.Namespace) -> PassphraseSource:
    """Return where the passphrase comes from. A keyed algorithm asks for one if nothing else says where."""
    passphrases = passphrase_source(args)
    if passphrases.wanted or not ALGORITHMS[args.algorithm].keyed:
        return passphrases
    if not can_ask():
        raise PassphraseRequiredError(
            f"{args.algorithm} always encrypts the message. A passphrase is needed."
        )
    return PassphraseSource(prompt=True, file=None)


def run(args: argparse.Namespace, view: View) -> int:
    """Run the command. Return the exit code."""
    input_file = find_input(args.input)
    size = measure_input(input_file)
    chosen_output = default_output(input_file, args.algorithm) if args.output is None else args.output
    output_file, exists = check_output(input_file, chosen_output, mp3=saves_mp3(ALGORITHMS[args.algorithm]))
    bitrate = choose_bitrate(output_file, args.algorithm, size.frame_rate, args.bitrate, input_file)
    check_not_source(output_file, [args.message_file, args.passphrase_file])
    overwrite = exists and may_replace(output_file, args.force)
    check_library(ALGORITHMS[args.algorithm])
    passphrases = find_passphrases(args)
    if passphrases.wanted:
        crypto.check_available()
    limit = largest_message(size, passphrases.wanted)
    message = message_source(args).read("Message to hide: ", limit, SIZE_ADVICE)
    passphrase = passphrases.read_new(view.note)
    reason = (
        None
        if args.bitrate is not None or bitrate is None
        else bitrate_reason(input_file, bitrate, args.algorithm)
    )
    if reason is not None:
        view.wrapped_note(reason)
    view.progress("Hiding the message...")
    request = HideRequest(input_file, output_file, message, args.algorithm, passphrase, overwrite, bitrate)
    view.show_hide(hide(request))
    return 0


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the options of this command."""
    parser.add_argument(
        "input",
        type=file_path,
        metavar="INPUT",
        help="the WAV, FLAC, AIFF, or MP3 file to copy, or the word sample or sample_long "
        "(./sample means a file)",
    )
    add_message_options(parser)
    parser.add_argument(
        "-a",
        "--algorithm",
        type=algorithm_key,
        default=DEFAULT_ALGORITHM,
        metavar="ALGORITHM",
        help=f"{', '.join(ALGORITHMS)} (default: {DEFAULT_ALGORITHM})",
    )
    add_passphrase_options(parser, "and encrypt the message")
    parser.add_argument(
        "-o",
        "--output",
        type=file_path,
        metavar="OUTPUT",
        help="the new file, FLAC, AIFF, or MP3 if it ends in .flac, .aiff, or .mp3, else WAV "
        "(default: INPUT.stego.wav, or .flac, .aiff, or .mp3 for such input, in this folder). "
        "MP3 works with phase, spread_spectrum, and echo",
    )
    parser.add_argument(
        "--bitrate",
        type=bitrate_number,
        metavar="KBPS",
        help="the constant bitrate of an MP3 output (default: about that of an MP3 input, else "
        f"{DEFAULT_BITRATE} or the highest below it at low sample rates; at least 96, or 64 for phase)",
    )
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
