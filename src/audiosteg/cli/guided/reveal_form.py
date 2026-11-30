"""The questions before a message is read."""

from questionary import Choice

from audiosteg.algorithms.detection import passphrase_only_here, undetectable_here
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.commands.reveal import (
    HiddenMessage,
    find_message,
    not_checked,
    passphrase_words,
    read_message,
)
from audiosteg.cli.guided.equivalent import command_line, path_word
from audiosteg.cli.guided.labels import algorithm_choice
from audiosteg.cli.guided.prompter import GoBack, Prompter, Step, note, show_problem
from audiosteg.cli.results import RevealResult
from audiosteg.core import crypto
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.errors import NoMessageError, WrongPassphraseError

ANOTHER_FILE = ""
EVERY_ONE = " every"
UNDETECTED_QUESTION = "How was it hidden?"
TRY_ANOTHER = "Try another passphrase"


class RevealForm:
    """The questions before a message is read."""

    def __init__(self, prompter: Prompter, default_file: str) -> None:
        """Start without any answer."""
        self.prompter = prompter
        self.default_file = default_file
        self.file = ""
        self.hidden: HiddenMessage | None = None
        self.detected = False
        self.result: RevealResult | None = None
        self.expected = ""

    def ask_file(self) -> bool:
        """Ask for the file and look for a message."""
        path = self.prompter.file("Audio file with the hidden message", self.default_file)
        self.file, self.result = path, None
        try:
            self.hidden = find_message(path)
        except NoMessageError:
            self.hidden = None
        self.detected = self.hidden is not None
        if self.hidden is not None and self.hidden.encrypted:
            crypto.check_available()
        return True

    def ask_undetected(self) -> bool:
        """Ask how a message may be hidden if none was detected."""
        if self.detected:
            return False
        maybe = f"No message was detected. {passphrase_words()} may have made this file with a passphrase."
        note(self.prompter.view, " ".join([maybe, *not_checked(undetectable_here())]))
        key = self.prompter.choose(
            UNDETECTED_QUESTION,
            [
                Choice("Not sure: try my passphrase with each of them", value=EVERY_ONE),
                Choice("Choose another file", value=ANOTHER_FILE),
                *(algorithm_choice(key) for key in passphrase_only_here()),
            ],
        )
        if key == ANOTHER_FILE:
            raise GoBack
        self.result = None
        crypto.check_available()
        chosen = None if key == EVERY_ONE else key
        self.hidden = find_message(self.file, algorithm=chosen, has_passphrase=True)
        return True

    def ask_passphrase(self) -> bool:
        """Ask for the passphrase of a message that is or may be encrypted, until it opens the message."""
        if self.hidden is None or not self.hidden.encrypted:
            return False
        while True:
            passphrase = self.prompter.hidden("Passphrase")
            try:
                self.result = read_message(self.hidden, passphrase)
                return True
            except NoMessageError as error:
                show_problem(self.prompter.view, error)
                for sentence in not_checked(undetectable_here()):
                    note(self.prompter.view, sentence)
                self.prompter.choose("What next?", [Choice(TRY_ANOTHER)])
            except WrongPassphraseError as error:
                if self.hidden.algorithm is None or not isinstance(
                    ALGORITHMS[self.hidden.algorithm], SignalAlgorithm
                ):
                    raise
                show_problem(self.prompter.view, error)
                self.ask_other_message()

    def ask_other_message(self) -> None:
        """Ask whether the passphrase is meant for a message that only it finds, which can be there too."""
        others = [
            Choice(f"Look for a message of {key} in this file", value=key) for key in passphrase_only_here()
        ]
        key = self.prompter.choose("What next?", [Choice(TRY_ANOTHER, value=""), *others])
        if key:
            self.hidden, self.detected = find_message(self.file, algorithm=key, has_passphrase=True), False

    def read(self) -> RevealResult | None:
        """Return the message, or None if no question was answered."""
        if self.result is None and self.hidden is not None:
            self.result = read_message(self.hidden, None)
        return self.result

    def ask_expected(self) -> bool:
        """Ask for the expected message."""
        self.expected = self.prompter.text("Expected message")
        return True

    def steps(self) -> list[Step]:
        """Return the questions in their order."""
        return [self.ask_file, self.ask_undetected, self.ask_passphrase]

    def command(self, name: str) -> str | None:
        """Return the same command without the expected message and the passphrase, which it asks for."""
        words = ["audiosteg", name, path_word(self.file)]
        if self.hidden is not None and not self.detected:
            words += ["-p"] if self.hidden.algorithm is None else ["-a", self.hidden.algorithm]
        return command_line(*words)
