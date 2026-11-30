"""The questions before a message is hidden."""

import os

from questionary import Choice

from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.commands.hide import (
    LONG_SAMPLE_WORD,
    SAMPLE_FILE,
    SAMPLE_FILES,
    SAMPLE_WORD,
    HideRequest,
    check_output,
    choose_bitrate,
    default_output,
    find_input,
    fitting_algorithms,
    input_bitrate,
    largest_message,
)
from audiosteg.cli.guided.equivalent import command_line, path_word
from audiosteg.cli.guided.labels import algorithm_choice, own_file_hint
from audiosteg.cli.guided.prompter import GoBack, Prompter, Step, note
from audiosteg.cli.passphrase import ask_new_passphrase
from audiosteg.cli.views import display_path
from audiosteg.core import crypto
from audiosteg.core.audio_format import MP3, MP3_MAX_CHANNELS, MP3_RATES, copy_name, has_soundfile
from audiosteg.core.message_codec import message_to_bytes
from audiosteg.core.mpeg_file import DEFAULT_BITRATE, allowed_bitrates, default_bitrate
from audiosteg.core.signal_algorithm import SignalAlgorithm, check_library
from audiosteg.core.stego_file import saves_mp3
from audiosteg.core.wav_io import AudioSize, measure_input
from audiosteg.errors import CapacityError, MissingLibraryError, UnsupportedFormatError
from audiosteg.utils.text import escape_text

ALGORITHM_QUESTION = "Which algorithm?"
FIRST_IF_UNSURE = "(arrow keys, then Enter; if you are not sure, use the first)"


def mp3_name(word: str) -> str:
    """Add .mp3 to a name without an ending, and refuse a name with another ending, after MP3 was chosen."""
    extension = os.path.splitext(os.path.basename(word))[1]
    if not extension:
        return f"{word}.mp3"
    if extension.lower() != ".mp3":
        raise UnsupportedFormatError(
            f"MP3 was chosen, but the name ends in {extension}. Give a name that ends in .mp3, "
            "or go back and choose lossless."
        )
    return word


class HideForm:
    """The questions before a message is hidden."""

    def __init__(self, prompter: Prompter) -> None:
        """Start without any answer."""
        self.prompter = prompter
        self.input_word = SAMPLE_WORD
        self.input_file = SAMPLE_FILE
        self.size = AudioSize(0, 1, 1)
        self.output_word = ""
        self.output_file = ""
        self.message = ""
        self.algorithm = ""
        self.encrypted = False
        self.passphrase: str | None = None
        self.overwrite = False
        self.mp3 = False
        self.bitrate: int | None = None

    def ask_source(self) -> bool:
        """Ask whether to use an included sample."""
        self.input_word = self.prompter.choose(
            "Which audio file?",
            [
                Choice("The included sample (good for a first try)", value=SAMPLE_WORD),
                Choice("An audio file of mine", value="", description=own_file_hint()),
                Choice("The longer included tune (for echo, spread_spectrum, phase)", value=LONG_SAMPLE_WORD),
            ],
        )
        self.input_file = find_input(self.input_word)
        if self.input_word in SAMPLE_FILES:
            self.size = measure_input(self.input_file)
        return True

    def ask_input(self) -> bool:
        """Ask for the input file if no included sample is used."""
        if self.input_word in SAMPLE_FILES:
            return False
        path = self.prompter.file("Path of the audio file")
        self.size = measure_input(path)
        self.input_file = path
        self.input_word = path_word(path)
        return True

    def ask_message(self) -> bool:
        """Ask for a message that the file can hold."""
        message = self.prompter.text("Message to hide")
        length, limit = len(message_to_bytes(message)), largest_message(self.size, encrypted=False)
        if not fitting_algorithms(message, self.size, encrypted=False):
            raise CapacityError(
                f"The message is too large: it needs {length} bytes and the audio file can hold "
                f"{limit} bytes. Type a shorter message, or go back and choose a longer audio file."
            )
        self.message = message
        return True

    def ask_empty(self) -> bool:
        """Ask before an empty message is hidden. No returns to the message."""
        if self.message:
            return False
        if not self.prompter.confirm("The message is empty. Hide an empty message?"):
            raise GoBack
        return True

    def fitting(self, encrypted: bool) -> list[str]:
        """Return the names of the algorithms that can hold the message."""
        return fitting_algorithms(self.message, self.size, encrypted)

    def too_short(self) -> list[str]:
        """Return the names of the algorithms that need a longer sound for any message."""
        usable = fitting_algorithms("", self.size, encrypted=False)
        return [
            key
            for key, known in ALGORITHMS.items()
            if isinstance(known, SignalAlgorithm) and key not in usable
        ]

    def ask_algorithm(self) -> bool:
        """Ask for one of the algorithms that can hold the message."""
        keys = self.fitting(encrypted=False)
        short = self.too_short()
        if len(keys) + len(short) < len(ALGORITHMS):
            note(
                self.prompter.view,
                f"The message is too large for some algorithms. These can hold it: {', '.join(keys)}.",
            )
        if short:
            note(self.prompter.view, f"The sound is too short for {', '.join(short)}.")
        self.algorithm = self.prompter.choose(
            ALGORITHM_QUESTION, [algorithm_choice(key) for key in keys], instruction=FIRST_IF_UNSURE
        )
        check_library(ALGORITHMS[self.algorithm])
        if self.is_keyed():
            crypto.check_available()
        return True

    def passphrase_hint(self) -> str | None:
        """Say what a passphrase does besides encrypting, if it does more."""
        algorithm = ALGORITHMS[self.algorithm]
        if isinstance(algorithm, SignalAlgorithm) and algorithm.pattern_from_passphrase:
            return f"With {self.algorithm}, only the passphrase can find the message."
        return None

    def is_keyed(self) -> bool:
        """Say whether the chosen algorithm always encrypts."""
        return ALGORITHMS[self.algorithm].keyed

    def ask_encryption(self) -> bool:
        """Ask whether to encrypt the message, if this system can and the algorithm does not decide it."""
        self.encrypted = self.is_keyed()
        if self.encrypted:
            return False
        try:
            crypto.check_available()
        except MissingLibraryError as error:
            note(self.prompter.view, f"The message will not be encrypted. {error}")
            return False
        self.encrypted = self.prompter.choose(
            "Encrypt the message?",
            [
                Choice("No, anyone with the file can read it", value=False),
                Choice(
                    "Yes, with a passphrase (it cannot be recovered)",
                    value=True,
                    description=self.passphrase_hint(),
                ),
            ],
        )
        if self.encrypted:
            self.check_encrypted_size()
        return True

    def check_encrypted_size(self) -> None:
        """Say how the message could be encrypted if encryption makes it too large."""
        keys = self.fitting(encrypted=True)
        if self.algorithm in keys:
            return
        advice = f"choose {keys[0]}" if keys else "type a shorter message"
        raise CapacityError(
            f"Encryption makes the message too large for {self.algorithm}. "
            f"Do not encrypt it, or go back and {advice}."
        )

    def ask_passphrase(self) -> bool:
        """Ask for a passphrase twice if the message should be encrypted."""
        self.passphrase = None
        if not self.encrypted:
            return False
        self.passphrase = ask_new_passphrase(
            lambda: self.prompter.hidden("Passphrase"), self.repeat_passphrase, self.prompter.view.note
        )
        return True

    def repeat_passphrase(self) -> str | None:
        """Ask for the passphrase again. Going back means starting with the passphrase."""
        try:
            return self.prompter.hidden("Repeat the passphrase")
        except GoBack:
            return None

    def lowest_bitrate(self) -> int:
        """Return the lowest MP3 bitrate of the algorithm."""
        algorithm = ALGORITHMS[self.algorithm]
        return algorithm.mp3_lowest_bitrate if isinstance(algorithm, SignalAlgorithm) else 0

    def offers_mp3(self) -> bool:
        """Say whether the copy may be saved as MP3: by the algorithm, the sound, and this system."""
        return (
            saves_mp3(ALGORITHMS[self.algorithm])
            and has_soundfile()
            and self.size.frame_rate in MP3_RATES
            and self.size.channels <= MP3_MAX_CHANNELS
            and bool(allowed_bitrates(self.size.frame_rate, self.lowest_bitrate()))
        )

    def ask_format(self) -> bool:
        """Ask whether to save the copy as MP3, if the algorithm and the sound allow it."""
        self.mp3 = False
        if not self.offers_mp3():
            return False
        self.mp3 = self.prompter.choose(
            "Save the copy as?",
            [
                Choice("Lossless, like the input (WAV, FLAC, or AIFF)", value=False),
                Choice(
                    "MP3, a smaller file",
                    value=True,
                    description="The message is read back from the MP3 first. If lost, nothing is saved.",
                ),
            ],
        )
        return True

    def ask_bitrate(self) -> bool:
        """Ask for the bitrate of an MP3 copy. One like that of an MP3 input, or the usual one, is first."""
        self.bitrate = None
        if not self.mp3:
            return False
        first = input_bitrate(self.input_file, self.size.frame_rate, self.algorithm)
        if first is not None:
            label = "like the input"
        else:
            first = default_bitrate(self.size.frame_rate)
            label = "the usual" if first == DEFAULT_BITRATE else "the highest here"
        others = sorted(
            set(allowed_bitrates(self.size.frame_rate, self.lowest_bitrate())) - {first}, reverse=True
        )
        self.bitrate = self.prompter.choose(
            "Which MP3 bitrate?",
            [
                Choice(f"{first} kbps ({label})", value=first),
                *(Choice(f"{kbps} kbps", value=kbps) for kbps in others),
            ],
            instruction="(higher keeps more of the sound and the message)",
        )
        return True

    def default_name(self) -> str:
        """Return the usual name of the copy, which ends in .mp3 for an MP3 copy."""
        if self.mp3:
            return copy_name(self.input_file, MP3, "stego", mp3=True)
        return default_output(self.input_file)

    def ask_output(self) -> bool:
        """Ask for the output file."""
        word = self.prompter.file("Output file", self.default_name())
        if self.mp3:
            word = mp3_name(word)
        self.output_word = word
        mp3 = saves_mp3(ALGORITHMS[self.algorithm])
        self.output_file, self.overwrite = check_output(self.input_file, self.output_word, mp3=mp3)
        chosen = self.bitrate if self.mp3 else None
        self.bitrate = choose_bitrate(
            self.output_file, self.algorithm, self.size.frame_rate, chosen, self.input_file
        )
        return True

    def ask_overwrite(self) -> bool:
        """Ask before replacing a file. No returns to the output file."""
        if not self.overwrite:
            return False
        if not self.prompter.confirm(
            f"{escape_text(display_path(self.output_file))} already exists. Overwrite it?"
        ):
            raise GoBack
        return True

    def steps(self) -> list[Step]:
        """Return the questions in their order."""
        return [
            self.ask_source,
            self.ask_input,
            self.ask_message,
            self.ask_empty,
            self.ask_algorithm,
            self.ask_encryption,
            self.ask_passphrase,
            self.ask_format,
            self.ask_bitrate,
            self.ask_output,
            self.ask_overwrite,
        ]

    def command(self) -> str | None:
        """Return the same command without the message and the passphrase, which it asks for."""
        words = [
            "audiosteg",
            "hide",
            self.input_word,
            "-a",
            self.algorithm,
            "-o",
            path_word(self.output_word),
        ]
        if self.bitrate is not None:
            words += ["--bitrate", str(self.bitrate)]
        if self.passphrase is not None:
            words.append("-p")
        if self.overwrite:
            words.append("--force")
        return command_line(*words)

    def request(self) -> HideRequest:
        """Return what to hide."""
        return HideRequest(
            self.input_file,
            self.output_file,
            self.message,
            self.algorithm,
            self.passphrase,
            self.overwrite,
            self.bitrate,
        )
