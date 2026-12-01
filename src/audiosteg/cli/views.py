"""Show results and errors as text or JSON. All text from outside is escaped here."""

import contextlib
import json
import math
import os
import re
import textwrap
from collections.abc import Mapping
from math import floor
from typing import Any, TextIO

from rich.cells import cell_len
from rich.console import Console, detect_legacy_windows
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.accuracy import AccuracyResult
from audiosteg.cli.errors import OutputClosedError, UsageError, error_type, explain, next_step
from audiosteg.cli.logo import MINIMUM_WIDTH, draw_logo, plain_title
from audiosteg.cli.results import HideResult, RevealResult, VerifyResult
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.errors import MissingLibraryError
from audiosteg.utils.text import escape_text

DRAWING_CHARACTERS = "╭─╮│╰╯▀▄"
DUMB_TERMINALS = ("dumb", "unknown")
NOT_ENCRYPTED = "This message was not encrypted, so anyone could have written it."
ENCRYPTED = "This message was encrypted."
UPSIDE_DOWN = "The sound was upside down, so it was read the other way round."
MADE_QUIETER = "The result would have been too loud, so the whole file was made quieter ({} of its level)."
LITTLE_ROOM = (
    "The message was read back from the MP3 file, but only with little room to spare. Another MP3 "
    "decoder may fail to read it. A higher bitrate, or a WAV, FLAC, or AIFF file, is safer."
)
COMPARE_SNR = "The compare command also counts what MP3 itself changes, so it shows a lower SNR than this."
GAPLESS = (
    "Keep the MP3 file as it is. A decoder that ignores its gapless tag (LAME) shifts the sound by about "
    "1,105 samples and loses the message."
)
COLUMN_GAP = 2
NOTE_WIDTH = 80
PANEL_FRAME = 6
FEWEST_DIGITS, MOST_DIGITS = 3, 9
NARROWEST = 20
INSTALL_COMMAND = r'pip install "[^"]*"'
BULLET = "- "
Rows = list[tuple[str, str]]


def is_dumb_terminal() -> bool:
    """Say whether the terminal can only show lines of text."""
    return os.environ.get("TERM", "").lower() in DUMB_TERMINALS


def can_draw(stream: TextIO, plain: bool) -> bool:
    """Say whether boxes and colours can be shown."""
    if plain or not stream.isatty() or is_dumb_terminal() or detect_legacy_windows():
        return False
    try:
        DRAWING_CHARACTERS.encode(stream.encoding)
    except UnicodeEncodeError:
        return False
    return True


def shown_width(text: str) -> int:
    """Return how many columns text takes once it is escaped for the terminal."""
    return cell_len(escape_text(text))


def wrap_prose(text: str, width: int, keep: tuple[str, ...] = ()) -> list[str]:
    """
    Break text at spaces into lines of at most width columns, as escaped, where possible.

    Only the ASCII space breaks a line, so tabs, control characters, and other spaces stay where they
    are. A word longer than a line stays whole, and so does every text in keep, such as a file name
    with spaces. A line that starts with "- " keeps its first word and continues two spaces in.
    """
    pieces = "|".join(re.escape(piece) for piece in sorted(filter(None, keep), key=len, reverse=True))
    words = re.findall(rf"(?:{pieces}|[^ ])+" if pieces else r"[^ ]+", text)
    if shown_width(text) <= width or not words:
        return [text]
    indent = ""
    if text.startswith(BULLET) and words[0] == BULLET.strip() and len(words) > 1:
        indent = " " * len(BULLET)
        words = [f"{BULLET}{words[1]}", *words[2:]]
    lines = [words[0]]
    for word in words[1:]:
        if shown_width(lines[-1]) + 1 + shown_width(word) <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(f"{indent}{word}")
    return lines


def clean_for_json(text: str) -> str:
    """Replace lone surrogates, which are not valid in JSON text."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def mp3_fields(result: HideResult) -> dict[str, Any] | None:
    """Return how a message was saved in an MP3 file, for JSON, or None for a lossless file."""
    if result.mp3 is None:
        return None
    return {
        "bitrate_kbps": result.mp3.bitrate,
        "level": result.mp3.level,
        "strain": result.mp3.strain,
        "comfortable": result.mp3.comfortable,
        "snr_db": result.mp3.snr,
    }


def mp3_rows(result: HideResult) -> Rows:
    """Return the lines that say how a message was saved in an MP3 file, or none for a lossless file."""
    if result.mp3 is None:
        return []
    algorithm = ALGORITHMS[result.algorithm]
    level = result.mp3.level
    strength = algorithm.describe_level(level) if isinstance(algorithm, SignalAlgorithm) else f"{level:g}"
    snr = "nothing changed" if result.mp3.snr is None else f"{result.mp3.snr:.1f} dB"
    rows = [
        ("MP3", f"{result.mp3.bitrate} kbps, read back before saving"),
        ("Level", f"{strength}, the weakest that survived" if result.mp3.comfortable else strength),
        ("SNR", f"{snr} (the change for the message)"),
    ]
    if result.gain < 1:
        rows.append(("Volume", f"lowered by {-20 * math.log10(result.gain):.1f} dB to avoid clipping"))
    return rows


def protection(encrypted: bool) -> str:
    """Say whether a message that was read had been encrypted."""
    return ENCRYPTED if encrypted else NOT_ENCRYPTED


def count_word(count: int, word: str) -> str:
    """Return a number with thousands separators and a word in the right form."""
    return f"{count:,} {word}" if count == 1 else f"{count:,} {word}s"


def format_time(frame: int, frame_rate: int) -> str:
    """Return the time of a frame with as many digits as --from and --to need to find this frame again."""
    for digits in range(FEWEST_DIGITS, MOST_DIGITS + 1):
        unit = 10**digits
        units = -(-frame * unit // frame_rate)
        if units * frame_rate // unit == frame:
            break
    else:
        units = frame * unit // frame_rate
    return f"{units // unit}.{units % unit:0{digits}} s"


def yes_no(value: bool) -> str:
    """Return yes or no."""
    return "yes" if value else "no"


def display_path(path: str) -> str:
    """Return an absolute path relative to the current folder if it is inside that folder."""
    try:
        folder = os.path.realpath(os.curdir)
        inside = os.path.commonpath([folder, path]) == folder
        return os.path.relpath(path, folder) if inside else path
    except (OSError, ValueError):
        return path


def format_percentage(accuracy: AccuracyResult) -> str:
    """Return a percentage with two decimals. Only an exact match is shown as 100.00%."""
    percentage = accuracy.percentage if accuracy.exact_match else min(accuracy.percentage, 99.99)
    return f"{percentage:.2f}%"


def format_gain(gain: float) -> str:
    """Return a gain as a percentage, rounded down so that only an unchanged sound has 100%."""
    return f"{floor(gain * 1000) / 1000:.1%}"


class Screen:
    """One output stream, and what it can show."""

    def __init__(self, stream: TextIO, plain: bool) -> None:
        """Find out what the stream can show."""
        self.stream = stream
        self.is_terminal = stream.isatty()
        self.drawn = can_draw(stream, plain)
        self.coloured = self.drawn and not os.environ.get("NO_COLOR")
        self.console = Console(
            file=stream,
            force_terminal=self.drawn,
            color_system="auto" if self.coloured else None,
            markup=False,
            emoji=False,
            highlight=False,
        )

    def write(self, text: str) -> None:
        """Write text, and stop if nobody can see it."""
        try:
            self.stream.write(text)
            self.stream.flush()
        except OSError as error:
            raise OutputClosedError("The output was closed.") from error

    def line(self, text: str, style: str = "", start: str = "") -> None:
        """Write one escaped line at once, in colour if possible, after the start."""
        shown = Text(start).append(escape_text(text), style if self.coloured else "")
        if self.coloured and style:
            self.draw(shown, soft_wrap=True)
        else:
            self.write(f"{shown.plain}\n")

    def fitted(self, text: str, keep: tuple[str, ...] = ()) -> list[str]:
        """Return sentences broken between words to fit a terminal. Elsewhere they stay on one line."""
        if not self.is_terminal:
            return [text]
        return wrap_prose(text, max(self.console.width, NARROWEST), keep)

    def prose(self, text: str, keep: tuple[str, ...] = (), style: str = "") -> None:
        """Write sentences, broken between words to fit a terminal. Elsewhere they stay on one line."""
        for line in self.fitted(text, keep):
            self.line(line, style)

    def spans(self, *spans: tuple[str, str]) -> None:
        """Write one line of escaped texts, each with its style, in colour if possible."""
        shown = Text.assemble(*[(escape_text(text), style if self.coloured else "") for text, style in spans])
        if self.coloured:
            self.draw(shown, soft_wrap=True)
        else:
            self.write(f"{shown.plain}\n")

    def draw(self, renderable: Panel | Text, soft_wrap: bool = False) -> None:
        """Draw something. Rich never writes to the stream itself, so it cannot end the program."""
        with self.console.capture() as captured:
            self.console.print(renderable, soft_wrap=soft_wrap)
        self.write(captured.get())

    def fits_in_panel(self, rows: Rows, path: str) -> bool:
        """Say whether a path fits on one line of a panel."""
        names = max(cell_len(name) for name, _ in rows)
        return names + COLUMN_GAP + cell_len(escape_text(path)) + PANEL_FRAME <= self.console.width

    def panel(self, title: str, rows: Rows, style: str) -> None:
        """Show names and values in a panel, or as lines where panels cannot be drawn."""
        if not self.drawn:
            self.line(title)
            for name, value in rows:
                self.line(f"{name}: {value}")
            return
        table = Table.grid(padding=(0, COLUMN_GAP, 0, 0))
        table.add_column(style="bold", no_wrap=True)
        table.add_column(overflow="fold")
        for name, value in rows:
            table.add_row(Text(name), Text(escape_text(value)))
        self.draw(Panel(table, title=Text(title), title_align="left", border_style=style, expand=False))


class View:
    """Show what the program did, as text or as one JSON document."""

    def __init__(self, stdout: TextIO, stderr: TextIO, *, plain: bool = False, as_json: bool = False):
        """Prepare both output streams."""
        self.plain = plain
        self.as_json = as_json
        self.out = Screen(stdout, plain)
        self.err = Screen(stderr, plain)

    def show_json(self, command: str | None, ok: bool, fields: dict[str, Any]) -> None:
        """Write the only JSON document."""
        self.out.write(json.dumps({"ok": ok, "command": command, **fields}) + "\n")

    def note(self, text: str, style: str = "", start: str = "") -> None:
        """Write a line for the person, away from the result. Nobody has to see it."""
        with contextlib.suppress(OutputClosedError):
            self.err.line(text, style, start)

    def prose_note(self, text: str, style: str = "") -> None:
        """Write a note broken to fit a terminal, keeping install commands whole. Nobody has to see it."""
        with contextlib.suppress(OutputClosedError):
            self.err.prose(text, tuple(re.findall(INSTALL_COMMAND, text)), style)

    def wrapped_note(self, text: str, style: str = "") -> None:
        """Write a note in lines of at most 80 columns, broken between words."""
        for line in textwrap.wrap(text, NOTE_WIDTH, break_long_words=False, break_on_hyphens=False):
            self.note(line, style)

    def progress(self, text: str) -> None:
        """Say what is happening, if a person is watching."""
        if self.err.is_terminal and not self.as_json:
            self.note(text)

    def show_error(self, error: BaseException, command: str | None, exit_code: int) -> None:
        """Explain an error and say what to do next."""
        for_command = command is not None or self.as_json or isinstance(error, UsageError)
        hint = next_step(error) if for_command else None
        if self.as_json and not isinstance(error, OutputClosedError):
            details = {
                "type": error_type(error),
                "message": clean_for_json(explain(error)),
                "hint": hint,
                "exit_code": exit_code,
            }
            self.show_json(command, False, {"error": details})
            return
        write = self.prose_note if isinstance(error, MissingLibraryError) else self.note
        write(f"Error: {explain(error)}", "bold red")
        if hint is not None:
            write(hint)

    def show_hide(self, result: HideResult) -> None:
        """Show where a message was hidden."""
        if self.as_json:
            fields = {
                "input": clean_for_json(result.input_file),
                "output": clean_for_json(result.output_file),
                "algorithm": result.algorithm,
                "encrypted": result.encrypted,
                "gain": result.gain,
                "mp3": mp3_fields(result),
            }
            self.show_json("hide", True, fields)
            return
        path = display_path(result.output_file)
        output = ("Output", path)
        rows = [
            ("Algorithm", result.algorithm),
            ("Encrypted", "yes" if result.encrypted else "no, anyone can read the message"),
            *mp3_rows(result),
        ]
        fits = not self.out.drawn or self.out.fits_in_panel([output, *rows], path)
        self.out.panel("Message hidden", [output, *rows] if fits else rows, "green")
        if not fits:
            self.out.line("Output:")
            self.out.line(path)
        if result.gain < 1 and result.mp3 is None:
            self.note(MADE_QUIETER.format(format_gain(result.gain)))
        if result.mp3 is not None and result.mp3.comfortable:
            self.wrapped_note(GAPLESS)
        elif result.mp3 is not None:
            self.wrapped_note(LITTLE_ROOM, "yellow")
        if result.mp3 is not None and result.mp3.snr is not None:
            self.wrapped_note(COMPARE_SNR)

    def show_reveal(self, result: RevealResult) -> None:
        """Write the message to stdout and everything else to stderr, the protection line last."""
        if self.as_json:
            fields = {**reveal_fields(result), "message": clean_for_json(result.message)}
            self.show_json("reveal", True, fields)
            return
        start = ""
        if not result.message:
            self.note("The message is empty.")
        elif self.out.is_terminal:
            self.out.line(result.message)
        else:
            self.write_exactly(result.message)
            start = "\n" if self.err.is_terminal else ""
        if result.upside_down:
            self.note(UPSIDE_DOWN, start=start)
            start = ""
        self.note(protection(result.encrypted), "green" if result.encrypted else "yellow", start)

    def write_exactly(self, message: str) -> None:
        """Write a message as UTF-8, whatever the encoding of the output is."""
        try:
            self.out.stream.flush()
            self.out.stream.buffer.write(message.encode("utf-8"))
            self.out.stream.flush()
        except OSError as error:
            raise OutputClosedError("The output was closed.") from error

    def show_verify(self, result: VerifyResult) -> None:
        """Show how much of the message matches."""
        accuracy = result.accuracy
        if self.as_json:
            fields = {
                **reveal_fields(result.revealed),
                "exact_match": accuracy.exact_match,
                "percentage": accuracy.percentage,
                "expected_length": accuracy.expected_length,
                "found_length": accuracy.decoded_length,
            }
            self.show_json("verify", True, fields)
            return
        rows = [
            ("Exact match", yes_no(accuracy.exact_match)),
            ("Accuracy", format_percentage(accuracy)),
            ("Expected length", str(accuracy.expected_length)),
            ("Found length", str(accuracy.decoded_length)),
            ("Protection", protection(result.revealed.encrypted)),
        ]
        title = "The message matches" if accuracy.exact_match else "The message does not match"
        self.out.panel(title, rows, "green" if accuracy.exact_match else "red")
        if result.revealed.upside_down:
            self.note(UPSIDE_DOWN)

    def show_algorithms(self) -> None:
        """Show every algorithm."""
        if self.as_json:
            self.show_json("algorithms", True, {"algorithms": describe(ALGORITHMS)})
            return
        rows = [(key, f"{algorithm.name}. {algorithm.explanation}") for key, algorithm in ALGORITHMS.items()]
        self.out.panel("Algorithms (-a)", rows, "cyan")

    def show_version(self, version: str) -> None:
        """Show the version."""
        if self.as_json:
            self.show_json(None, True, {"version": version})
        else:
            self.out.line(f"audiosteg {version}")

    def show_welcome(self) -> None:
        """Show the logo, or a title where the logo cannot be drawn."""
        console = self.out.console
        if self.out.coloured and console.color_system == "truecolor" and console.width >= MINIMUM_WIDTH:
            self.out.write("\n")
            self.out.draw(draw_logo())
            self.out.write("\n")
        else:
            self.out.write(f"{plain_title()}\n\n")


def reveal_fields(result: RevealResult) -> dict[str, Any]:
    """Return the JSON fields that describe a message, without the message."""
    return {
        "file": clean_for_json(result.file),
        "algorithm": result.algorithm,
        "encrypted": result.encrypted,
        "upside_down": result.upside_down,
    }


def describe(
    algorithms: Mapping[str, Algorithm | SignalAlgorithm],
) -> list[dict[str, Any]]:
    """Return the JSON fields that describe algorithms."""
    return [
        {
            "key": key,
            "name": algorithm.name,
            "bits_per_byte": algorithm.bits_per_byte,
            "explanation": algorithm.explanation,
            **group_fields(algorithm),
        }
        for key, algorithm in algorithms.items()
    ]


def group_fields(algorithm: Algorithm | SignalAlgorithm) -> dict[str, Any]:
    """Return the JSON fields that describe how an algorithm groups its samples."""
    return {
        "samples_per_group": algorithm.samples_per_group,
        "needs_passphrase": algorithm.keyed,
        "reads_like": next((key for key, known in ALGORITHMS.items() if known is algorithm.reads_like), None),
        "frames_per_bit": algorithm.block_frames if isinstance(algorithm, SignalAlgorithm) else None,
    }
