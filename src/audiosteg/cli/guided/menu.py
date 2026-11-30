"""The main menu of the guided mode."""

from collections.abc import Callable

from questionary import Choice

from audiosteg.cli.commands.attack import attack_file, attack_table, check_numpy, keyed_note
from audiosteg.cli.commands.compare import compare, play_sounds
from audiosteg.cli.commands.explain import explain
from audiosteg.cli.commands.hide import SAMPLE_WORD, hide
from audiosteg.cli.commands.inspect import inspect_file
from audiosteg.cli.commands.verify import verify
from audiosteg.cli.guided.attack_form import AttackForm
from audiosteg.cli.guided.compare_form import CompareForm
from audiosteg.cli.guided.equivalent import command_lines, path_word
from audiosteg.cli.guided.explain_form import ExplainForm
from audiosteg.cli.guided.hide_form import HideForm
from audiosteg.cli.guided.inspect_form import InspectForm
from audiosteg.cli.guided.labels import NEEDS_SIGNAL
from audiosteg.cli.guided.prompter import EXPECTED_ERRORS, GoBack, Prompter, note, show_problem
from audiosteg.cli.guided.reveal_form import RevealForm
from audiosteg.cli.views import View
from audiosteg.core.signal_algorithm import has_numpy

TIP = "Enter accepts, arrow keys move, Esc goes back, Ctrl-C leaves."
EXIT = Choice("Exit", value="Exit")


ATTACK_LABEL = "Damage a copy: what spells can the map survive?"


def attack_hint() -> str | None:
    """Say which library the attacks need if it is missing here."""
    return None if has_numpy() else f"{NEEDS_SIGNAL}Every attack uses NumPy."


class Guide:
    """The main menu."""

    def __init__(self, view: View) -> None:
        """Start the menu."""
        self.view = view
        self.prompter = Prompter(view)
        self.last_input = SAMPLE_WORD
        self.last_output = ""
        self.failed = False

    def show_command(self, command: str | None) -> None:
        """Show the command that does the same."""
        if command is None:
            note(
                self.view,
                "The same command cannot be shown: a file name or another answer has unusual characters.",
            )
        else:
            for line in command_lines(command):
                self.view.note(line)

    def hide(self) -> None:
        """Ask for a message and hide it."""
        form = HideForm(self.prompter)
        if not self.prompter.run(form.steps()):
            return
        self.view.progress("Hiding the message...")
        result = hide(form.request())
        self.last_input = form.input_word
        self.last_output = form.output_word
        self.view.show_hide(result)
        self.show_command(form.command())

    def reveal(self) -> None:
        """Ask for a file and show its message."""
        form = RevealForm(self.prompter, self.last_output)
        if not self.prompter.run(form.steps()) or (result := form.read()) is None:
            return
        self.show_command(form.command("reveal"))
        self.view.show_reveal(result)

    def verify(self) -> None:
        """Ask for a file and the expected message, and compare them."""
        form = RevealForm(self.prompter, self.last_output)
        if not self.prompter.run([*form.steps(), form.ask_expected]) or (revealed := form.read()) is None:
            return
        result = verify(revealed, form.expected)
        self.view.show_verify(result)
        self.show_command(form.command("verify"))

    def inspect(self) -> None:
        """Ask for a file and describe it."""
        form = InspectForm(self.prompter, path_word(self.last_output) or SAMPLE_WORD)
        if not self.prompter.run(form.steps()):
            return
        inspect_file(form.word, self.view)
        self.show_command(form.command())

    def compare(self) -> None:
        """Ask for two files, compare them, and offer to play them."""
        form = CompareForm(self.prompter, self.last_input, path_word(self.last_output))
        asked: list[int] = []
        while self.prompter.run(form.steps(), asked):
            compare(form.request(), self.view)
            self.show_command(form.command())
            try:
                wants_sound = form.ask_play()
            except GoBack:
                continue
            if wants_sound:
                self.show_command(form.command())
                play_sounds(form.request(), form.sound, self.view)
            return

    def explain(self) -> None:
        """Ask for an algorithm and explain it."""
        form = ExplainForm(self.prompter)
        if not self.prompter.run(form.steps()):
            return
        explain(self.view, form.algorithm, form.letter)
        self.show_command(form.command())

    def attack(self) -> None:
        """Damage a copy of a file, or show what survives every attack."""
        from audiosteg.cli.attack_view import show_attack, show_attack_table

        check_numpy()
        form = AttackForm(self.prompter, path_word(self.last_output) or SAMPLE_WORD)
        if not self.prompter.run(form.steps()):
            return
        args = form.arguments()
        if args.table:
            show_attack_table(self.view, attack_table(args, self.view), keyed_note(args, guided=True))
        else:
            show_attack(self.view, attack_file(args, self.view, form.passphrase, asked=True))
            self.last_output = form.output_word
        self.show_command(form.command())

    def algorithms(self) -> None:
        """Show every algorithm."""
        self.view.show_algorithms()
        self.show_command("audiosteg algorithms")

    def choose_action(self) -> Callable[[], None] | None:
        """Ask what to do. Return None to leave."""
        choices = [
            Choice("Hide a message", value=self.hide),
            Choice("Reveal a message", value=self.reveal),
            Choice("Verify a message", value=self.verify),
            Choice("Inspect a file", value=self.inspect),
            Choice("Compare two files", value=self.compare),
            Choice("Explain an algorithm", value=self.explain),
            Choice("List the algorithms", value=self.algorithms),
            Choice(ATTACK_LABEL, value=self.attack, description=attack_hint()),
        ]
        while True:
            try:
                action: Callable[[], None] | str = self.prompter.choose(
                    "What would you like to do?", choices, EXIT
                )
            except GoBack:
                continue
            except EOFError:
                return None
            return None if isinstance(action, str) else action

    def run(self) -> int:
        """Show the menu until the person leaves. Return the exit code."""
        self.view.show_welcome()
        self.view.note(TIP)
        while action := self.choose_action():
            try:
                action()
            except EXPECTED_ERRORS as error:
                self.failed = True
                show_problem(self.view, error)
            self.view.note("")
        return 1 if self.failed else 0


def run(view: View) -> int:
    """Run the guided mode. Return the exit code."""
    return Guide(view).run()
