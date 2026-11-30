"""The questions before a copy is damaged, or before every algorithm is damaged in every way."""

import argparse

from questionary import Choice

from audiosteg.algorithms.detection import passphrase_only_here
from audiosteg.analysis.attacks import ATTACKS, DEFAULT_SEED, Spell, damage, parse_spell
from audiosteg.analysis.robustness import NEEDS_FORMATS
from audiosteg.cli.commands.attack import default_output
from audiosteg.cli.commands.hide import LONG_SAMPLE_WORD, check_output, find_input
from audiosteg.cli.commands.reveal import find_message, passphrase_words, read_message
from audiosteg.cli.guided.equivalent import command_line, option_safe, path_word
from audiosteg.cli.guided.inspect_form import SAMPLE_HELP
from audiosteg.cli.guided.labels import can_encrypt
from audiosteg.cli.guided.prompter import GoBack, Prompter, Step, note
from audiosteg.cli.views import display_path
from audiosteg.core import crypto
from audiosteg.core.audio_format import has_soundfile
from audiosteg.core.wav_io import read_audio
from audiosteg.errors import NoMessageError, UnsuitableAudioError
from audiosteg.utils.text import escape_text

ONE_FILE, TABLE = "file", "table"
VALUE_UNITS = {
    "dB": "dB",
    "Hz": "Hz",
    "s": "seconds",
    "ms": "milliseconds",
    "%": "%",
    "bits": "bits",
    "kbps": "kbps",
}


def attack_choice(name: str) -> Choice:
    """Return a menu choice for an attack, with what it does shown while it is highlighted."""
    needs = "Needs [formats]. " if name in NEEDS_FORMATS and not has_soundfile() else ""
    return Choice(name, value=name, description=f"{needs}{ATTACKS[name].explanation}")


class AttackForm:
    """The questions before a copy is damaged, or before the table of every attack."""

    def __init__(self, prompter: Prompter, default_file: str) -> None:
        """Start without any answer."""
        self.prompter = prompter
        self.default_file = default_file
        self.mode = ONE_FILE
        self.input_word = ""
        self.output_word = ""
        self.output_file = ""
        self.overwrite = False
        self.attack = ""
        self.spell: Spell | None = None
        self.passphrase: str | None = None

    def ask_mode(self) -> bool:
        """Ask what to do."""
        self.mode = self.prompter.choose(
            "What would you like to try?",
            [
                Choice("Damage a copy of a file and check its message", value=ONE_FILE),
                Choice("Show what survives each attack, for every algorithm", value=TABLE),
            ],
        )
        return True

    def ask_file(self) -> bool:
        """Ask for the file to damage, or the sound to hide the messages in."""
        if self.mode == TABLE:
            question, default = f"Sound to hide the messages in ({SAMPLE_HELP})", LONG_SAMPLE_WORD
        else:
            question, default = f"Audio file to damage ({SAMPLE_HELP})", self.default_file
        self.input_word = option_safe(self.prompter.file(question, default))
        find_input(self.input_word)
        return True

    def ask_passphrase(self) -> bool:
        """Ask for the passphrase of an encrypted message, or of one that only a passphrase finds."""
        self.passphrase = None
        if self.mode == TABLE:
            return False
        try:
            hidden = find_message(find_input(self.input_word))
        except NoMessageError:
            hidden = None
        if hidden is None:
            if not passphrase_only_here() or not can_encrypt():
                return False
            maybe = (
                f"No message was detected. {passphrase_words()} may have made this file with a passphrase."
            )
            note(self.prompter.view, maybe)
            if not self.prompter.choose(
                "Check such a message too?",
                [
                    Choice("No, only damage a copy", value=False),
                    Choice("Yes, with my passphrase", value=True),
                ],
            ):
                return True
        elif not hidden.encrypted:
            return False
        crypto.check_available()
        passphrase = self.prompter.hidden("Passphrase")
        file = find_input(self.input_word)
        read_message(hidden or find_message(file, has_passphrase=True), passphrase)
        self.passphrase = passphrase
        return True

    def ask_attack(self) -> bool:
        """Ask for the attack of a single copy."""
        if self.mode == TABLE:
            return False
        self.attack = self.prompter.choose("Which attack?", [attack_choice(name) for name in ATTACKS])
        return True

    def ask_value(self) -> bool:
        """Ask for the value of the attack, if it takes one."""
        if self.mode == TABLE:
            return False
        attack = ATTACKS[self.attack]
        if not attack.unit:
            self.spell = parse_spell(attack.name)
            return False
        default = "" if attack.default is None else f"{attack.default:g}"
        hint = " (empty: half the frame rate)" if attack.default is None else ""
        value = self.prompter.text(f"How much, in {VALUE_UNITS[attack.unit]}{hint}", default).strip()
        has_unit = any(character.isalpha() or character == "%" for character in value)
        written = value if has_unit or attack.unit == "bits" else f"{value}{attack.unit}"
        spell = parse_spell(f"{attack.name}:{written}" if value else attack.name)
        try:
            damage(read_audio(find_input(self.input_word)), [spell])
        except UnsuitableAudioError as error:
            if not getattr(error, "__notes__", None):
                error.add_note("Choose another value.")
            raise
        self.spell = spell
        return True

    def ask_output(self) -> bool:
        """Ask for the damaged copy."""
        if self.mode == TABLE:
            return False
        input_file = find_input(self.input_word)
        self.output_word = self.prompter.file("Damaged copy", default_output(input_file))
        self.output_file, self.overwrite = check_output(input_file, self.output_word, holds_message=False)
        return True

    def ask_overwrite(self) -> bool:
        """Ask before replacing a file. No returns to the output file."""
        if self.mode == TABLE or not self.overwrite:
            return False
        if not self.prompter.confirm(
            f"{escape_text(display_path(self.output_file))} already exists. Overwrite it?"
        ):
            raise GoBack
        return True

    def steps(self) -> list[Step]:
        """Return the questions in their order."""
        return [
            self.ask_mode,
            self.ask_file,
            self.ask_passphrase,
            self.ask_attack,
            self.ask_value,
            self.ask_output,
            self.ask_overwrite,
        ]

    def arguments(self) -> argparse.Namespace:
        """Return the answers as the command line would give them."""
        return argparse.Namespace(
            input=self.input_word,
            spells=[] if self.spell is None or self.mode == TABLE else [self.spell],
            table=self.mode == TABLE,
            message=None,
            message_file=None,
            algorithm=None,
            passphrase=False,
            passphrase_file=None,
            seed=DEFAULT_SEED,
            output=self.output_file or None,
            force=self.overwrite,
        )

    def command(self) -> str | None:
        """Return the same command."""
        if self.mode == TABLE:
            return command_line("audiosteg", "attack", self.input_word, "--table")
        assert self.spell is not None
        words = ["audiosteg", "attack", self.input_word, "--with", self.spell.label]
        words += ["-o", path_word(self.output_word)]
        if self.passphrase is not None:
            words.append("-p")
        if self.overwrite:
            words.append("--force")
        return command_line(*words)
