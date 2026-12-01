"""Tests for audiosteg/cli/guided/attack_form.py."""

import os
import re
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from audiosteg import encode
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.guided.attack_form import attack_choice

DOWN, ENTER, ESCAPE = "\x1b[B", "\r", "\x1b"
ATTACK = ("What would you like to do?", DOWN * 7 + ENTER)
MODE = "What would you like to try?"
TUNES = "(sample and sample_long mean the included tunes)"
WHICH = "Which attack?"


def file_question(default: str) -> str:
    return f"Audio file to damage {TUNES} [{default}]:"


def commands(text: str) -> list[str]:
    """Return the commands that the guided mode showed, joined again where they were broken."""
    found = re.findall(r"The same as a command:(?: (.+)|\n((?:.* \\\n)*.+))", text)
    return [" ".join(part.strip(" \\") for part in (one or two).splitlines()) for one, two in found]


@pytest.fixture
def song(make_wav: Callable[..., Path], tmp_path: Path) -> Path:
    path = tmp_path / "song.wav"
    encode(str(make_wav()), str(path), "Mischief managed", ALGORITHMS["lsb"])
    return path


@pytest.mark.needs_signal
def test_a_copy_is_damaged_with_a_chosen_value(guide: Any, run: Any, song: Path, tmp_path: Path) -> None:
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"song.wav{ENTER}"),
        (WHICH, DOWN + ENTER),
        ("How much, in dB [-6]:", f"-12{ENTER}"),
        ("Damaged copy [song.damaged.wav]:", ENTER),
        NO_COLOR="1",
    )
    assert result.code == 0
    assert re.search("Message after:? +not found", result.text)
    assert "Mischief" not in result.text
    assert commands(result.text) == ["audiosteg attack song.wav --with gain:-12dB -o song.damaged.wav"]
    damaged = (tmp_path / "song.damaged.wav").read_bytes()
    (tmp_path / "song.damaged.wav").unlink()
    assert run(*shlex.split(commands(result.text)[0])[1:]).code == 0
    assert (tmp_path / "song.damaged.wav").read_bytes() == damaged


@pytest.mark.needs_signal
def test_attacks_without_a_value_or_with_their_own_unit(guide: Any, song: Path, tmp_path: Path) -> None:
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"song.wav{ENTER}"),
        (WHICH, DOWN * 11 + ENTER),
        ("Damaged copy [song.damaged.wav]:", ENTER),
        ATTACK,
        (MODE, ENTER),
        (file_question("song.damaged.wav"), f"song.wav{ENTER}"),
        (WHICH, DOWN * 3 + ENTER),
        ("How much, in Hz (empty: half the frame rate):", f"loud{ENTER}"),
        ("How much, in Hz (empty: half the frame rate):", f"1kHz{ENTER}"),
        ("Damaged copy [song.damaged.wav]:", ENTER),
        ("Overwrite it?", ENTER),
        ("Damaged copy [song.damaged.wav]:", f"low.wav{ENTER}"),
        ATTACK,
        (MODE, ENTER),
        (file_question("low.wav"), f"song.wav{ENTER}"),
        (WHICH, DOWN * 3 + ENTER),
        ("How much, in Hz (empty: half the frame rate):", ENTER),
        ("Damaged copy [song.damaged.wav]:", ENTER),
        ("Overwrite it?", f"y{ENTER}"),
        NO_COLOR="1",
    )
    assert result.code == 0
    assert "Error: resample needs a number, such as resample:22050Hz." in result.text
    assert commands(result.text) == [
        "audiosteg attack song.wav --with invert -o song.damaged.wav",
        "audiosteg attack song.wav --with resample:1000Hz -o low.wav",
        "audiosteg attack song.wav --with resample -o song.damaged.wav --force",
    ]
    assert sorted(os.listdir(tmp_path)) == ["input.wav", "low.wav", "song.damaged.wav", "song.wav"]


@pytest.mark.needs_signal
def test_bits_take_a_bare_number(guide: Any, song: Path) -> None:
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"song.wav{ENTER}"),
        (WHICH, DOWN * 2 + ENTER),
        ("How much, in bits [8]:", f"4{ENTER}"),
        ("Damaged copy [song.damaged.wav]:", ENTER),
    )
    assert commands(result.text) == ["audiosteg attack song.wav --with bits:4 -o song.damaged.wav"]


@pytest.mark.needs_signal
def test_the_table_of_a_chosen_sound(guide: Any, tmp_path: Path) -> None:
    result = guide(
        ATTACK,
        (MODE, DOWN + ENTER),
        (f"Sound to hide the messages in {TUNES} [sample_long]:", f"sample{ENTER}"),
        NO_COLOR="1",
    )
    assert result.code == 0
    assert "What survives each attack: sample.wav, a 41-byte message, seed 7." in result.text
    assert commands(result.text) == ["audiosteg attack sample --table"]
    assert os.listdir(tmp_path) == []


@pytest.mark.needs_signal
def test_the_table_with_the_oath(guide: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from audiosteg.analysis.robustness import SurvivalTable

    asked: list[Any] = []

    def fake_table(args: Any, view: Any) -> SurvivalTable:
        asked.append(args)
        return SurvivalTable("cover.wav", 41, 7, (), (), ())

    monkeypatch.setattr("audiosteg.cli.guided.menu.attack_table", fake_table)
    result = guide(ATTACK, (MODE, DOWN + ENTER), (f"Sound to hide the messages in {TUNES}", ENTER))
    assert (asked[0].input, asked[0].message, asked[0].table, asked[0].spells) == (
        "sample_long",
        None,
        True,
        [],
    )
    assert commands(result.text) == ["audiosteg attack sample_long --table"]


@pytest.mark.needs_signal
def test_back_returns_to_the_question_before(guide: Any, song: Path) -> None:
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"song.wav{ENTER}"),
        (WHICH, ESCAPE),
        (file_question("sample"), ESCAPE),
        (MODE, ESCAPE),
    )
    assert (result.code, commands(result.text)) == (0, [])


def test_without_numpy_the_menu_explains_what_to_install(guide: Any, no_numpy: None) -> None:
    result = guide(ATTACK, NO_COLOR="1")
    assert result.code == 1
    assert "Error: The attack command needs an optional library (NumPy)." in result.text
    assert MODE not in result.text


def test_an_attack_is_offered_with_what_it_does() -> None:
    choice = attack_choice("echo")
    assert choice.value == "echo" and choice.description is not None and "later" in choice.description


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_message_that_only_a_passphrase_finds_is_checked(
    guide: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encode(str(make_wav()), str(tmp_path / "keyed.wav"), "secret", ALGORITHMS["lsb_keyed"], passphrase="pw")
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"keyed.wav{ENTER}"),
        ("Check such a message too?", DOWN + ENTER),
        ("Passphrase:", f"pw{ENTER}"),
        (WHICH, DOWN * 11 + ENTER),
        ("Damaged copy [keyed.damaged.wav]:", ENTER),
        ATTACK,
        (MODE, ENTER),
        (file_question("keyed.damaged.wav"), f"keyed.wav{ENTER}"),
        ("Check such a message too?", ENTER),
        (WHICH, DOWN * 11 + ENTER),
        ("Damaged copy [keyed.damaged.wav]:", f"plain.wav{ENTER}"),
        NO_COLOR="1",
    )
    assert result.code == 0
    assert "may have made this file" in result.text
    assert re.search("Message before:? +lsb_keyed, encrypted", result.text)
    assert re.search("Message before:? +none found", result.text)
    assert "secret" not in result.text and "-p or --passphrase_file" not in result.text
    assert commands(result.text) == [
        "audiosteg attack keyed.wav --with invert -o keyed.damaged.wav -p",
        "audiosteg attack keyed.wav --with invert -o plain.wav",
    ]


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_an_encrypted_message_asks_for_its_passphrase(
    guide: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encode(str(make_wav()), str(tmp_path / "locked.wav"), "secret", ALGORITHMS["lsb"], passphrase="pw")
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"locked.wav{ENTER}"),
        ("Passphrase:", f"pw{ENTER}"),
        (WHICH, DOWN * 11 + ENTER),
        ("Damaged copy [locked.damaged.wav]:", ENTER),
        NO_COLOR="1",
    )
    assert re.search("Message before:? +lsb, encrypted", result.text)
    assert commands(result.text) == ["audiosteg attack locked.wav --with invert -o locked.damaged.wav -p"]


@pytest.mark.needs_signal
def test_without_encryption_no_passphrase_is_offered(guide: Any, no_library: None, tmp_path: Path) -> None:
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), ENTER),
        (WHICH, DOWN * 11 + ENTER),
        ("Damaged copy [sample.damaged.wav]:", ENTER),
        NO_COLOR="1",
    )
    assert result.code == 0
    assert "Check such a message" not in result.text
    assert re.search("Message before:? +none found", result.text)


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_wrong_passphrase_and_a_bad_value_are_asked_again(
    guide: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encode(str(make_wav()), str(tmp_path / "locked.wav"), "secret", ALGORITHMS["lsb"], passphrase="pw")
    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"locked.wav{ENTER}"),
        ("Passphrase:", f"wrong{ENTER}"),
        ("Passphrase:", f"pw{ENTER}"),
        (WHICH, DOWN * 4 + ENTER),
        ("How much, in seconds [0.5]:", f"99{ENTER}"),
        ("How much, in seconds [0.5]:", f"0.1{ENTER}"),
        ("Damaged copy [locked.damaged.wav]:", ENTER),
        NO_COLOR="1",
    )
    assert result.code == 0
    assert (
        "Error: The cut is as long as the sound, so nothing would be left.\nChoose another value."
        in result.text
    )
    assert commands(result.text) == [
        "audiosteg attack locked.wav --with cut_start:0.1s -o locked.damaged.wav -p"
    ]


@pytest.mark.needs_signal
def test_the_guided_table_says_how_to_add_the_passphrase_columns(
    guide: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.analysis.robustness import SurvivalTable

    monkeypatch.setattr(
        "audiosteg.cli.guided.menu.attack_table", lambda args, view: SurvivalTable("c.wav", 41, 7, (), (), ())
    )
    monkeypatch.setattr("audiosteg.cli.commands.attack.can_encrypt", lambda: True)
    result = guide(
        ATTACK, (MODE, DOWN + ENTER), (f"Sound to hide the messages in {TUNES}", ENTER), NO_COLOR="1"
    )
    assert re.search(r"To add them, run\s+the\s+command\s+below\s+with\s+-p\.", result.text)
    assert "--passphrase_file" not in result.text


@pytest.mark.needs_formats
def test_mp3_takes_a_bitrate_in_kbps(guide: Any, song: Path) -> None:
    from audiosteg.analysis.attacks import ATTACKS

    result = guide(
        ATTACK,
        (MODE, ENTER),
        (file_question("sample"), f"song.wav{ENTER}"),
        (WHICH, DOWN * list(ATTACKS).index("mp3") + ENTER),
        ("How much, in kbps [128]:", f"64{ENTER}"),
        ("Damaged copy [song.damaged.wav]:", ENTER),
    )
    assert result.code == 0, result.text
    assert commands(result.text) == ["audiosteg attack song.wav --with mp3:64kbps -o song.damaged.wav"]


@pytest.mark.usefixtures("no_soundfile")
def test_mp3_says_that_it_needs_soundfile() -> None:
    description = attack_choice("mp3").description
    assert description is not None and description.startswith("Needs [formats]. Save as MP3")
    assert "Needs" not in str(attack_choice("echo").description)
