"""Tests for audiosteg/cli/views.py."""

import io
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL

from audiosteg import encode
from audiosteg.algorithms.lsb import LSB
from audiosteg.cli import views
from audiosteg.cli.accuracy import compare_messages
from audiosteg.cli.results import HideResult, RevealResult, VerifyResult
from audiosteg.cli.views import (
    UPSIDE_DOWN,
    View,
    clean_for_json,
    display_path,
    format_percentage,
    reveal_fields,
    wrap_prose,
)

INJECTION = "[red]x[/red]:smile:[link=http://a]\x1b[2J\x1b]0;t\x07\x9b1m\u202egpj\u2066\r\n\u200b"
SHOWN = "[red]x[/red]:smile:[link=http://a]\\x1b[2J\\x1b]0;t\\x07\\x9b1m\\u202egpj\\u2066\\r\\n\\u200b"


@pytest.mark.parametrize(
    ("options", "boxes", "colours"),
    [
        ({}, True, True),
        ({"COLORTERM": "truecolor"}, True, True),
        ({"NO_COLOR": "1"}, True, False),
        ({"NO_COLOR": ""}, True, True),
        ({"TERM": "dumb"}, False, False),
        ({"TERM": "unknown"}, False, False),
        ({"TERM": "DUMB", "FORCE_COLOR": "1"}, False, False),
        ({"encoding": "ascii"}, False, False),
        ({"encoding": "cp1252"}, False, False),
        ({"terminals": ()}, False, False),
        ({"terminals": (), "FORCE_COLOR": "1", "COLORTERM": "truecolor"}, False, False),
        ({"terminals": ("stdin", "stderr")}, False, False),
    ],
)
@pytest.mark.parametrize("plain", [False, True])
def test_boxes_and_colours_only_where_they_can_be_shown(
    run: Any, make_wav: Callable[..., Path], options: dict[str, Any], boxes: bool, colours: bool, plain: bool
) -> None:
    make_wav()
    words = ["hide", "input.wav", "-m", "x", *(["--plain"] if plain else [])]
    result = run(*words, **{"terminals": ALL, **options})
    assert result.code == 0
    assert ("╭" in result.output) is (boxes and not plain)
    assert ("\x1b[32m" in result.output) is (colours and not plain)
    if not boxes or plain:
        assert "\x1b" not in result.output
        assert "Message hidden\nOutput: input.stego.wav\nAlgorithm: lsb\nEncrypted: no" in result.output


@pytest.mark.parametrize("options", [{}, {"terminals": ALL, "COLORTERM": "truecolor"}])
def test_nothing_from_outside_controls_the_terminal(run: Any, options: dict[str, Any]) -> None:
    for words in (
        ["reveal", INJECTION],
        ["hide", INJECTION, "-m", "x"],
        ["verify", INJECTION, "-m", "x"],
        ["inspect", INJECTION],
        ["explain", "lsb", "--file", INJECTION],
    ):
        result = run(*words, **options)
        assert result.code == 1
        assert SHOWN in result.text
        for character in "\x9b\u202e\u2066\u200b\x07\r":
            assert character not in result.seen
        assert "\x1b[2J" not in result.seen and "\x1b]" not in result.seen
        as_json = run(*words, "--json", **options)
        assert INJECTION in json.loads(as_json.output)["error"]["message"]
        assert as_json.output.isascii() and "\x1b" not in as_json.output


@pytest.mark.skipif(os.name == "nt", reason="Windows does not allow such names")
@pytest.mark.parametrize("columns", [40, 400])
def test_an_output_name_cannot_control_the_terminal(
    run: Any, make_wav: Callable[..., Path], columns: int
) -> None:
    name = INJECTION.replace("/", "|")
    words = ["hide", make_wav(), "-m", "x", "-o", name]
    result = run(*words, terminals=ALL, columns=columns, COLORTERM="truecolor")
    assert result.code == 0
    assert SHOWN.replace("/", "|") in result.text
    for text in ("\x9b", "\u202e", "\u2066", "\u200b", "\x07", "\x1b[2J", "\x1b]"):
        assert text not in result.seen
    again = run(*words, terminals=ALL, stdin=b"n\n")
    assert again.code == 1
    assert "\u202e" not in again.seen and "\x1b[2J" not in again.seen


@pytest.mark.parametrize("terminals", [(), ALL])
def test_a_long_path_is_never_cut_or_wrapped(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, terminals: tuple[str, ...]
) -> None:
    path = os.path.join("folder_" + "x" * 30, "y" * 50 + ".wav")
    result = run("hide", make_wav(), "-m", "x", "-o", path, terminals=terminals, columns=60)
    assert result.code == 0
    assert path in result.text


@pytest.mark.parametrize("spare", [0, -1])
@pytest.mark.parametrize("stem", ["x" * 60, "x" * 50 + "\u202e" * 3])
def test_a_path_is_in_the_panel_only_if_it_fits_on_one_line(
    run: Any, make_wav: Callable[..., Path], stem: str, spare: int
) -> None:
    name = stem + ".wav"
    words = ["hide", make_wav(), "-m", "x", "-o", name]
    name = name.replace("\u202e", "\\u202e")
    columns = len("Algorithm") + 2 + len(name) + 6 + spare
    result = run(*words, terminals=ALL, columns=columns, NO_COLOR="1")
    assert (f"│ Output     {name}" in result.text) is (spare == 0)
    assert f"Output:\n{name}\n" in result.text if spare else f"Output:\n{name}" not in result.text
    assert max(map(len, result.output.splitlines())) <= columns


def test_a_path_is_shown_relative_only_inside_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = Path(os.path.realpath(tmp_path)) / "here"
    folder.mkdir()
    monkeypatch.chdir(folder)
    assert display_path(str(folder / "a" / "b.wav")) == os.path.join("a", "b.wav")
    for outside in (folder.parent / "b.wav", folder.parent / "here_too" / "b.wav"):
        assert display_path(str(outside)) == str(outside)


def test_a_path_on_another_drive_is_shown_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(paths: list[str]) -> str:
        raise ValueError("Paths don't have the same drive")

    monkeypatch.setattr(views.os.path, "commonpath", refuse)
    assert display_path("other") == "other"


@pytest.mark.parametrize(
    ("expected", "found", "shown"),
    [
        ("a" * 100_000, "a" * 99_999 + "b", "99.99%"),
        ("a" * 10_000, "a" * 9_999 + "b", "99.99%"),
        ("a" * 3, "aab", "66.67%"),
        ("a", "a", "100.00%"),
        ("a", "b", "0.00%"),
    ],
)
def test_only_an_exact_match_is_shown_as_100_percent(expected: str, found: str, shown: str) -> None:
    assert format_percentage(compare_messages(expected, found)) == shown


def test_json_is_valid_for_names_that_are_not_text() -> None:
    assert clean_for_json("a\udcff\x1b🎵") == "a\\udcff\x1b🎵"
    output = io.StringIO()
    View(output, io.StringIO(), as_json=True).show_hide(HideResult("in\udcff", "out\udcff", "lsb", True))
    assert json.loads(output.getvalue())["output"] == "out\\udcff"
    assert "ud" not in output.getvalue().replace("\\\\udcff", "")


@pytest.mark.parametrize(
    ("gain", "shown"), [(0.99999, "99.9%"), (0.9995, "99.9%"), (0.827, "82.7%"), (0.5, "50.0%"), (1.0, None)]
)
def test_a_file_that_is_made_quieter_never_keeps_its_whole_level(gain: float, shown: str | None) -> None:
    errors = io.StringIO()
    View(io.StringIO(), errors).show_hide(HideResult("in", "out", "echo", False, gain))
    assert ("%" in errors.getvalue()) is (shown is not None)
    assert shown is None or f"({shown} of its level)" in errors.getvalue()


def test_a_result_does_not_show_its_message() -> None:
    assert "PRIVATE" not in repr(RevealResult("a.wav", "lsb", False, "PRIVATE"))


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize(
    "command", ["hide", "reveal", "verify", "inspect", "compare", "explain", "algorithms"]
)
@pytest.mark.parametrize("broken", ["stdout", "stderr"])
def test_a_reader_that_left(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, command: str, broken: str, as_json: bool
) -> None:
    encode(str(make_wav()), str(tmp_path / "plain.wav"), "x", LSB)
    words = {
        "hide": ["input.wav", "-m", "x"],
        "reveal": ["plain.wav"],
        "verify": ["plain.wav", "-m", "x"],
        "inspect": ["plain.wav"],
        "compare": ["input.wav", "plain.wav", "--details"],
        "explain": ["lsb"],
    }
    options = ["--json"] if as_json else []
    result = run(command, *words.get(command, []), *options, broken=(broken,))
    assert result.code == (1 if broken == "stdout" else 0)
    if broken == "stdout":
        assert result.errors.endswith("Error: The output was closed.\n")
    else:
        assert result.output


def test_an_error_that_cannot_be_written_is_not_a_traceback(run: Any) -> None:
    assert run("reveal", "missing.wav", "--json", broken=("stdout",)).code == 1


def test_a_coloured_line_is_never_wrapped(run: Any) -> None:
    result = run("reveal", "x" * 100 + ".wav", terminals=ALL, columns=40)
    assert "\x1b[1;31m" in result.seen
    assert f"{'x' * 100}.wav" in result.text


@pytest.mark.parametrize("stream", ALL)
def test_progress_is_for_a_person_only(run: Any, make_wav: Callable[..., Path], stream: str) -> None:
    make_wav()
    words = ["hide", "input.wav", "-m", "x", "--force"]
    assert ("Hiding the message..." in run(*words, terminals=(stream,)).errors) is (stream == "stderr")
    assert run(*words, "--json", terminals=ALL).errors == ""


@pytest.mark.skipif(os.name == "nt", reason="Windows does not remove a folder that is in use")
def test_a_removed_current_folder_does_not_turn_success_into_failure(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    words = ["hide", make_wav(), "-m", "x", "-o", tmp_path / "out.wav"]

    monkeypatch.setattr(views.View, "progress", lambda self, text: folder.rmdir())
    result = run(*words, cwd=folder)
    assert (tmp_path / "out.wav").exists()
    assert result.code == 0


@pytest.mark.parametrize(
    ("text", "keep", "lines"),
    [
        ("fits here", (), ["fits here"]),
        ("", (), [""]),
        (" " * 30, (), [" " * 30]),
        ("one two three four five", (), ["one two", "three four", "five"]),
        ("- one two three four", (), ["- one two", "  three", "  four"]),
        ("see averyveryverylongword now", (), ["see", "averyveryverylongword", "now"]),
        (
            "in my song folder/a b.wav, now",
            ("my song folder/a b.wav",),
            ["in", "my song folder/a b.wav,", "now"],
        ),
        ("a b c d e f g h i j", ("b c", "b c d e"), ["a b c d e", "f g h i j"]),
        ("🎵🎵🎵 🎵🎵🎵", (), ["🎵🎵🎵", "🎵🎵🎵"]),
        ("- " + "x" * 12 + " tail", (), ["- " + "x" * 12, "  tail"]),
        ("-x yy zz aa bb", (), ["-x yy zz", "aa bb"]),
        ("a\tb c\td e", (), ["a\tb c\td", "e"]),
        ("a\xa0b\u3000c d e", (), ["a\xa0b\u3000c", "d e"]),
    ],
)
def test_prose_is_broken_only_between_words(text: str, keep: tuple[str, ...], lines: list[str]) -> None:
    assert wrap_prose(text, 10, keep) == lines


def test_a_missing_library_is_explained_in_lines_that_fit(run: Any, no_numpy: None) -> None:
    result = run("explain", "echo", terminals=ALL, columns=30, NO_COLOR="1")
    assert result.code == 1
    lines = result.errors.splitlines()
    assert any('pip install ".[signal]"' in line for line in lines)
    assert all(len(line) <= 30 or 'pip install ".[signal]"' in line for line in lines)
    piped = run("explain", "echo").errors.splitlines()
    assert " ".join(lines).split() == " ".join(piped).split()
    assert piped[0].startswith("Error: This algorithm needs an optional library (NumPy).")


def test_a_lone_dash_is_not_a_bullet() -> None:
    assert wrap_prose("- " + "x" * 30, 20) == ["- " + "x" * 30]
    assert wrap_prose("-" + " " * 30, 10) == ["-"]


def test_the_longest_kept_text_wins_and_an_empty_one_is_ignored() -> None:
    assert wrap_prose("see a b c now ok", 6, ("a b", "a b c")) == ["see", "a b c", "now ok"]
    assert wrap_prose("see a b c now ok", 6, ("",)) == ["see a", "b c", "now ok"]


def test_a_very_narrow_terminal_is_treated_as_20_columns(run: Any) -> None:
    lines = run("explain", "lsb", "--plain", terminals=ALL, columns=10).output.splitlines()
    assert "Hides 1 bit in each" in lines
    assert "sample. Best sound" in lines


def test_every_wrapped_line_keeps_its_style(run: Any) -> None:
    output = run("explain", "lsb", terminals=ALL, columns=20).output
    assert "\x1b[1;36mStep 1: turn the\x1b[0m\n\x1b[1;36mcharacter into bits\x1b[0m\n" in output


def test_only_a_missing_library_is_wrapped(run: Any) -> None:
    name = "a missing file with a long name.wav"
    result = run("explain", "lsb", "--file", name, "--plain", terminals=ALL, columns=20)
    assert result.code != 0
    first = result.errors.splitlines()[0]
    assert first.startswith("Error: ") and name in first
    assert len(first) > 20


@pytest.mark.parametrize("upside_down", [False, True])
def test_a_message_read_upside_down_has_a_note_before_the_protection(upside_down: bool) -> None:
    output, errors = io.TextIOWrapper(io.BytesIO(), "utf-8"), io.StringIO()
    revealed = RevealResult("a.wav", "phase", False, "map", upside_down)
    View(output, errors).show_reveal(revealed)
    note = f"{UPSIDE_DOWN}\n" if upside_down else ""
    assert (output.buffer.getvalue(), errors.getvalue()) == (b"map", f"{note}{views.NOT_ENCRYPTED}\n")
    errors = io.StringIO()
    View(io.StringIO(), errors).show_verify(VerifyResult(revealed, compare_messages("map", "map")))
    assert errors.getvalue() == note
    as_json = io.StringIO()
    View(as_json, io.StringIO(), as_json=True).show_reveal(revealed)
    assert json.loads(as_json.getvalue())["upside_down"] is upside_down


class TerminalErrors(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_the_note_about_upside_down_sound_starts_on_its_own_line() -> None:
    output, errors = io.TextIOWrapper(io.BytesIO(), "utf-8"), TerminalErrors()
    View(output, errors, plain=True).show_reveal(RevealResult("a.wav", "phase", False, "map", True))
    assert output.buffer.getvalue() == b"map"
    assert errors.getvalue() == f"\n{UPSIDE_DOWN}\n{views.NOT_ENCRYPTED}\n"


def test_a_message_is_read_the_right_way_up_unless_the_result_says_otherwise() -> None:
    output, errors = io.TextIOWrapper(io.BytesIO(), "utf-8"), io.StringIO()
    revealed = RevealResult("a.wav", "lsb", False, "map")
    View(output, errors).show_reveal(revealed)
    assert UPSIDE_DOWN not in errors.getvalue()
    assert reveal_fields(revealed)["upside_down"] is False
