"""Tests for audiosteg/cli/attack_view.py."""

import io
import json

import pytest

from audiosteg.analysis.robustness import DAMAGED, EXACT, NOT_FOUND, WRONG, Cell, Column, Row, SurvivalTable
from audiosteg.cli import views as views_module
from audiosteg.cli.attack_view import article, cell_text, format_share, show_attack, show_attack_table
from audiosteg.cli.commands.attack import UNCHECKED, AttackResult
from audiosteg.cli.views import View


class Terminal(io.StringIO):
    encoding = "utf-8"

    def isatty(self) -> bool:
        return True


@pytest.fixture
def modern_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Draw as a modern terminal does, also on Windows without a console."""
    monkeypatch.setattr(views_module, "detect_legacy_windows", lambda: False)


def views(terminal: bool = False) -> tuple[View, io.StringIO]:
    out = Terminal() if terminal else io.StringIO()
    return View(out, io.StringIO()), out


TABLE = SurvivalTable(
    "/music/cover.wav",
    41,
    7,
    (
        Column("lsb"),
        Column("echo", problem="the sound is too short for this message"),
        Column("phase"),
        Column("lsb_keyed", True),
    ),
    (
        Row("invert", (Cell(EXACT, 0.0), None, Cell(NOT_FOUND, 1.0), Cell(EXACT, None))),
        Row("gain:-6dB", (Cell(NOT_FOUND, 0.5), None, Cell(DAMAGED, 0.004), Cell(NOT_FOUND, None))),
        Row("low_pass:4000Hz", (None, None, None, None), "At 8,000 Hz, there is nothing above 4,000 Hz."),
        Row("flac (lossless)", (Cell(EXACT, 0.0), None, Cell(EXACT, 0.0), Cell(EXACT, None))),
    ),
    ("aiff",),
)


@pytest.mark.parametrize(
    ("share", "shown"),
    [(None, ""), (0.0, " 0%"), (0.001, " 1%"), (0.5, " 50%"), (0.999, " 99%"), (1.0, " 100%")],
)
def test_shares_round_but_never_to_none_or_all(share: float | None, shown: str) -> None:
    assert format_share(share) == shown


def test_cells_are_short() -> None:
    cells = (None, Cell(EXACT, None), Cell(DAMAGED, 0.05), Cell(WRONG, 0.01))
    assert [cell_text(cell) for cell in cells] == ["", "ok", "dmg 5%", "WRONG 1%"]


def test_the_table_is_grouped_and_explained_in_80_columns() -> None:
    view, out = views()
    show_attack_table(view, TABLE, None)
    shown = out.getvalue()
    assert shown.startswith(
        "What survives each attack: cover.wav, a 41-byte message, seed 7.\n"
        "ok = read exactly, dmg = found but damaged, -- = not found, WRONG = read without\n"
    )
    assert (
        "\nHidden in samples  lsb\n"
        "invert             ok 0%\n"
        "gain:-6dB          -- 50%\n"
        "low_pass:4000Hz\n"
        "flac (lossless)    ok 0%\n"
    ) in shown
    assert (
        "\nHidden in the sound  phase\ninvert               -- 100%\ngain:-6dB            dmg 1%\n" in shown
    )
    assert "\nWith the passphrase  lsb_keyed\ninvert               ok\ngain:-6dB            --\n" in shown
    assert "\necho: the sound is too short for this message.\n" in shown
    assert "\nlow_pass:4000Hz: At 8,000 Hz, there is nothing above 4,000 Hz.\n" in shown
    assert "\naiff need [formats], so they are left out.\n" in shown
    assert "\n- lossless: FLAC and AIFF keep every sample" in shown
    assert shown.count("- invert:") == 1 and "- low_pass:" in shown
    assert "left out. Add -p" not in shown
    assert all(len(line) <= 80 and line == line.rstrip() for line in shown.splitlines())


@pytest.mark.usefixtures("modern_console")
def test_the_table_says_what_a_passphrase_would_add_and_colours_its_cells() -> None:
    view, out = views(terminal=True)
    show_attack_table(view, TABLE, "lsb_keyed and spread_spectrum with a passphrase are left out.")
    shown = out.getvalue()
    assert "\x1b[" in shown
    assert "lsb_keyed and spread_spectrum with a passphrase are left out." in shown


def test_the_table_as_json() -> None:
    view = View(io.StringIO(), io.StringIO(), as_json=True)
    show_attack_table(view, TABLE, "lsb_keyed")
    assert isinstance(view.out.stream, io.StringIO)
    fields = json.loads(view.out.stream.getvalue())
    assert (fields["command"], fields["cover"], fields["left_out"]) == (
        "attack",
        "/music/cover.wav",
        ["aiff"],
    )
    assert fields["columns"][3] == {"algorithm": "lsb_keyed", "passphrase": True, "problem": None}
    assert fields["rows"][1] == {
        "attack": "gain:-6dB",
        "problem": None,
        "results": [
            {"outcome": "not_found", "wrong_bits": 0.5},
            None,
            {"outcome": "damaged", "wrong_bits": 0.004},
            {"outcome": "not_found", "wrong_bits": None},
        ],
    }


def result(**changes: object) -> AttackResult:
    fields: dict[str, object] = {
        "input_file": "in.wav",
        "output_file": "out.wav",
        "spells": ("noise:30dB", "invert"),
        "seed": 7,
        "algorithm": "lsb",
        "encrypted": True,
        "outcome": UNCHECKED,
        "wrong_bits": None,
    }
    return AttackResult(**{**fields, **changes})  # type: ignore[arg-type]


def test_a_damaged_copy_is_described_without_its_message() -> None:
    view, out = views()
    show_attack(view, result())
    assert out.getvalue() == (
        "Damaged copy written\nOutput: out.wav\nAttacks: noise:30dB, invert\nSeed: 7\n"
        "Message before: lsb, encrypted\n"
        "Message after: still found, but not checked without the passphrase\n"
    )
    assert isinstance(view.err.stream, io.StringIO)
    assert view.err.stream.getvalue() == "To try reading it yourself, use reveal on the damaged copy.\n"


@pytest.mark.usefixtures("modern_console")
def test_a_drawn_panel() -> None:
    view, out = views(terminal=True)
    show_attack(view, result(outcome=EXACT, encrypted=False, wrong_bits=0.0))
    shown = out.getvalue()
    assert "Damaged copy written" in shown and "──" in shown
    assert "read exactly, the same as before" in shown and "Hidden bits changed" in shown


def test_a_table_without_rows_shows_its_notes() -> None:
    view, out = views()
    show_attack_table(view, SurvivalTable("c.wav", 3, 7, (Column("lsb"),), (), ()), None)
    assert "Hidden in samples" not in out.getvalue() and "Why:" not in out.getvalue()


@pytest.mark.parametrize(
    ("number", "word"),
    [(8, "an"), (11, "an"), (18, "an"), (80, "an"), (800, "an"), (8000, "an"), (11000, "an"), (18500, "an")]
    + [(1, "a"), (41, "a"), (100, "a"), (110, "a"), (180, "a"), (1100, "a"), (111000, "a")],
)
def test_the_article_follows_how_the_number_is_read(number: int, word: str) -> None:
    assert article(number) == word


def test_every_row_left_out_without_soundfile_is_named() -> None:
    from dataclasses import replace

    view, out = views()
    show_attack_table(view, replace(TABLE, skipped=("flac", "aiff", "mp3")), None)
    assert "\nflac, aiff, and mp3 need [formats], so they are left out.\n" in out.getvalue()
