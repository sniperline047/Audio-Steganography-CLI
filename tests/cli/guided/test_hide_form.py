"""Tests for audiosteg/cli/guided/hide_form.py."""

import os
import random
import re
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import noise_for

from audiosteg import decode, encode
from audiosteg.algorithms.lsb import LSB, LSB_2
from audiosteg.algorithms.lsb_four import LSB_4
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.commands import hide
from audiosteg.cli.guided import hide_form
from audiosteg.core import crypto
from audiosteg.core.audio_format import has_soundfile
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.errors import MissingLibraryError

DOWN, ENTER, ESCAPE, CTRL_C, CTRL_D = "\x1b[B", "\r", "\x1b", "\x03", "\x04"
START = ("What would you like to do?", ENTER)
SAMPLE, OWN_FILE = ("Which audio file?", ENTER), ("Which audio file?", DOWN + ENTER)
INPUT = ("Path of the audio file:", f"input.wav{ENTER}")
FIRST_ALGORITHM = ("Which algorithm?", ENTER)
OUTPUT = "Output file [input.stego.wav]:"
ENCRYPTION = "Encrypt the message?"
PLAIN, ENCRYPTED = (ENCRYPTION, ENTER), (ENCRYPTION, DOWN + ENTER)
OVERWRITE = "input.stego.wav already exists. Overwrite it?"
SAVE_AS, BITRATE = "Save the copy as?", "Which MP3 bitrate?"


def shown_command(text: str) -> str | None:
    """Return the command that the guided mode shows, joined again if it is broken into lines."""
    parts = text.split("The same as a command:", 1)
    if len(parts) < 2:
        return None
    lines = parts[1].splitlines()
    if lines[0].strip():
        return lines[0].strip()
    words = []
    for line in lines[1:]:
        words.append(line.strip().removesuffix("\\").strip())
        if not line.rstrip().endswith("\\"):
            break
    return " ".join(words)


def message(text: str) -> tuple[str, str]:
    return ("Message to hide:", f"{text}{ENTER}")


def words_of(line: str) -> list[str]:
    """Split a command as a shell of this system does."""
    if os.name == "nt":
        return [word.strip('"') for word in re.findall(r'"[^"]*"|\S+', line)]
    return shlex.split(line)


@pytest.fixture
def encryption(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    """Return a function that says whether this system can encrypt."""

    def set_available(available: bool) -> None:
        def check() -> None:
            if not available:
                raise MissingLibraryError("Not installed.")

        monkeypatch.setattr(crypto, "check_available", check)

    return set_available


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_back_from_every_question(guide: Any, make_wav: Callable[..., Path], tmp_path: Path) -> None:
    output = tmp_path / "input.stego.wav"
    encode(str(make_wav()), str(output), "old", LSB)
    back = DOWN * 2 + ENTER
    result = guide(
        START,
        ("Which audio file?", DOWN * 3 + ENTER),
        START,
        OWN_FILE,
        ("Path of the audio file:", ESCAPE),
        OWN_FILE,
        INPUT,
        ("Message to hide:", ESCAPE),
        INPUT,
        message("one"),
        (
            "Which algorithm?",
            DOWN * sum(not isinstance(known, SignalAlgorithm) for known in ALGORITHMS.values()) + ENTER,
        ),
        message("two"),
        ("Which algorithm?", DOWN + ENTER),
        (ENCRYPTION, back),
        ("Which algorithm?", DOWN + ENTER),
        ENCRYPTED,
        ("Passphrase:", ESCAPE),
        ENCRYPTED,
        ("Passphrase:", f"pass_first{ENTER}"),
        ("Repeat the passphrase:", ESCAPE),
        ("Passphrase:", f"pass_second{ENTER}"),
        ("Repeat the passphrase:", f"pass_second{ENTER}"),
        (OUTPUT, ESCAPE),
        ("Passphrase:", f"pass_third{ENTER}"),
        ("Repeat the passphrase:", f"pass_third{ENTER}"),
        (OUTPUT, ENTER),
        (OVERWRITE, ESCAPE),
        (OUTPUT, ENTER),
        (OVERWRITE, f"n{ENTER}"),
        (OUTPUT, ENTER),
        (OVERWRITE, f"y{ENTER}"),
    )
    assert result.code == 0
    assert "do not match" not in result.text
    assert decode(str(output), LSB_2, passphrase="pass_third") == "two"
    for passphrase in ("pass_first", "pass_second", "pass_third"):
        assert passphrase not in result.text


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_passphrase_is_forgotten_when_encryption_is_not_wanted_anymore(
    guide: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    make_wav()
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("hidden"),
        FIRST_ALGORITHM,
        ENCRYPTED,
        ("Passphrase:", f"sesame{ENTER}"),
        ("Repeat the passphrase:", f"sesame{ENTER}"),
        (OUTPUT, ESCAPE),
        ("Passphrase:", ESCAPE),
        PLAIN,
        (OUTPUT, ENTER),
    )
    assert "no, anyone can read the message" in result.text
    assert " -p" not in shown_command(result.text)
    assert decode(str(tmp_path / "input.stego.wav")) == "hidden"


def test_the_permission_to_overwrite_is_for_one_file_only(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(True)
    output = tmp_path / "input.stego.wav"
    encode(str(make_wav()), str(output), "keep me", LSB)
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("new"),
        FIRST_ALGORITHM,
        PLAIN,
        (OUTPUT, ENTER),
        (OVERWRITE, ENTER),
        (OUTPUT, f"other.wav{ENTER}"),
    )
    assert result.code == 0
    assert "--force" not in result.text
    assert decode(str(output)) == "keep me"
    assert decode(str(tmp_path / "other.wav")) == "new"


def test_another_input_file_replaces_the_sample(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(True)
    make_wav()
    result = guide(
        START,
        SAMPLE,
        ("Message to hide:", ESCAPE),
        OWN_FILE,
        INPUT,
        ("Message to hide:", ESCAPE),
        ("Path of the audio file:", ESCAPE),
        SAMPLE,
        message("hidden"),
        FIRST_ALGORITHM,
        PLAIN,
        ("Output file [sample.stego.wav]:", ENTER),
    )
    assert shown_command(result.text) == "audiosteg hide sample -a lsb -o sample.stego.wav"
    sample, copied = Path(hide.SAMPLE_FILE), tmp_path / "sample.stego.wav"
    assert copied.stat().st_size == sample.stat().st_size


def test_a_wrong_answer_is_asked_again_and_is_not_a_failure(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(True)
    make_wav()
    (tmp_path / "text.wav").write_text("not audio " * 10)
    result = guide(
        START,
        OWN_FILE,
        ("Path of the audio file:", ENTER),
        ("Path of the audio file:", f"text.wav{ENTER}"),
        ("Path of the audio file:", f"miss\u202eing.wav{ENTER}"),
        INPUT,
        message("hidden"),
        FIRST_ALGORITHM,
        PLAIN,
        (OUTPUT, f"input.wav{ENTER}"),
        (OUTPUT, f".{ENTER}"),
        (OUTPUT, ENTER),
    )
    assert result.code == 0
    for reason in (
        "Error: The path is empty.",
        "Error: The input is not a WAV, FLAC, AIFF, or MP3 file.",
        "Error: The file or folder does not exist: miss\\u202eing.wav",
        "Error: The input and output must be different files.",
        "Error: The output path is a folder, not a file: .",
    ):
        assert reason in result.text
    for hint in ("--force", "-o.", "--help"):
        assert hint not in result.text


def test_without_the_library_the_message_is_plain_and_the_guide_says_so(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav()
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("hidden"),
        FIRST_ALGORITHM,
        (OUTPUT, ESCAPE),
        FIRST_ALGORITHM,
        (OUTPUT, ENTER),
    )
    assert result.code == 0
    assert result.text.count("The message will not be encrypted. Not installed.") == 2
    assert decode(str(tmp_path / "input.stego.wav")) == "hidden"


QUESTIONS = [
    SAMPLE,
    message("one"),
    FIRST_ALGORITHM,
    ENCRYPTED,
    ("Passphrase:", f"sesame{ENTER}"),
    ("Repeat the passphrase:", f"sesame{ENTER}"),
    ("Output file", ENTER),
    ("Overwrite it?", ENTER),
]


@pytest.mark.parametrize("number", range(len(QUESTIONS)))
@pytest.mark.parametrize(("key", "code", "reason"), [(CTRL_C, 130, "Interrupted"), (CTRL_D, 1, "The input")])
def test_leaving_at_any_question_changes_nothing(
    guide: Any,
    encryption: Callable[[bool], None],
    tmp_path: Path,
    number: int,
    key: str,
    code: int,
    reason: str,
) -> None:
    question = QUESTIONS[number][0]
    if question == "Overwrite it?" and key == CTRL_D:
        pytest.skip("a yes or no question has no end of input")
    encryption(True)
    output = tmp_path / "sample.stego.wav"
    output.write_bytes(b"keep me")
    result = guide(START, *QUESTIONS[:number], (question, key), leave=False)
    assert result.code == code
    assert f"Error: {reason}" in result.text
    assert "sesame" not in result.text
    assert output.read_bytes() == b"keep me"
    assert os.listdir(tmp_path) == ["sample.stego.wav"]


NAMES = ["my song.wav", "-p.wav", "sample"]
if os.name != "nt":
    NAMES += ["it's $HOME.wav", "~home.wav"]


@pytest.mark.parametrize(
    ("key", "existing", "passphrase"),
    [
        pytest.param("lsb", False, None, id="plain"),
        pytest.param("lsb_2", True, None, id="overwrite"),
        pytest.param("lsb", True, "sésame", id="encrypted", marks=pytest.mark.needs_crypto),
    ],
)
@pytest.mark.parametrize("name", NAMES)
@pytest.mark.usefixtures("fast_scrypt")
def test_the_suggested_command_does_the_same(
    guide: Any,
    run: Any,
    encryption: Callable[[bool], None],
    make_wav: Callable[..., Path],
    tmp_path: Path,
    name: str,
    key: str,
    existing: bool,
    passphrase: str | None,
) -> None:
    encryption(True)
    folders = [tmp_path / "guided", tmp_path / "command"]
    for folder in folders:
        folder.mkdir()
        make_wav(f"{folder.name}/{name}")
        if existing:
            encode(str(folder / name), str(folder / "-new.wav"), "old", LSB)
    secret = [("Passphrase:", f"{passphrase}{ENTER}"), ("Repeat the passphrase:", f"{passphrase}{ENTER}")]
    typed = name if not name.startswith("~") else f"./{name}"
    result = guide(
        START,
        OWN_FILE,
        ("Path of the audio file:", f"{typed}{ENTER}"),
        message("my message"),
        ("Which algorithm?", ENTER if key == "lsb" else DOWN + ENTER),
        *([PLAIN] if passphrase is None else [ENCRYPTED, *secret]),
        ("Output file", f"-new.wav{ENTER}"),
        *([("Overwrite it?", f"y{ENTER}")] if existing else []),
        cwd=folders[0],
    )
    assert result.code == 0
    command = shown_command(result.text)
    assert "my message" not in command and "sésame" not in command
    words = words_of(command)
    assert ("--force" in words) is existing
    again = run(
        *words[1:],
        stdin=b"my message\n",
        hidden=(passphrase, passphrase) if passphrase else (),
        terminals=("stdin", "stdout", "stderr"),
        cwd=folders[1],
    )
    assert again.code == 0
    outputs = [folder / "-new.wav" for folder in folders]
    assert [decode(str(output), passphrase=passphrase) for output in outputs] == ["my message"] * 2
    assert (outputs[0].read_bytes() == outputs[1].read_bytes()) is (passphrase is None)


def test_a_name_that_cannot_be_shown_leaves_the_command_out(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(True)
    make_wav()
    result = guide(
        START, OWN_FILE, INPUT, message("x"), FIRST_ALGORITHM, PLAIN, (OUTPUT, f"gpj\u202e.wav{ENTER}")
    )
    assert result.code == 0
    assert "The same command cannot be shown" in result.text
    assert shown_command(result.text) is None
    assert "gpj\\u202e.wav" in result.text


def test_an_unsafe_name_is_shown_escaped_before_it_is_replaced(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    (tmp_path / "gpj\u202e.wav").write_bytes(b"keep me")
    result = guide(
        START,
        SAMPLE,
        message("x"),
        FIRST_ALGORITHM,
        ("Output file", f"gpj\u202e.wav{ENTER}"),
        ("gpj\\u202e.wav already exists. Overwrite it?", CTRL_C),
        leave=False,
    )
    assert result.code == 130


def test_a_form_starts_with_the_safe_answers() -> None:
    request = hide_form.HideForm(None).request()
    assert (request.passphrase, request.overwrite) == (None, False)


@pytest.mark.parametrize("answer", ["y", "n"])
def test_enter_after_yes_or_no_does_not_answer_the_next_question(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path, answer: str
) -> None:
    encryption(False)
    (tmp_path / "sample.stego.wav").write_bytes(b"keep me")
    result = guide(
        START,
        SAMPLE,
        message("new"),
        FIRST_ALGORITHM,
        ("Output file", ENTER),
        ("Overwrite it?", f"{answer}{ENTER}"),
        *([] if answer == "y" else [("Output file", CTRL_C)]),
        leave=answer == "y",
    )
    assert result.code == (0 if answer == "y" else 130)


def test_ctrl_d_at_a_confirmation_ends_the_program(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    (tmp_path / "sample.stego.wav").write_bytes(b"keep me")
    start = (START, SAMPLE)
    overwrite = (message("x"), FIRST_ALGORITHM, ("Output file", ENTER), ("Overwrite it?", CTRL_D))
    for prompts in (overwrite, (message(""), ("Hide an empty message?", CTRL_D))):
        assert guide(*start, *prompts, leave=False).code == 1
    assert (tmp_path / "sample.stego.wav").read_bytes() == b"keep me"


def test_an_empty_message_must_be_confirmed(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    empty = "Hide an empty message?"
    result = guide(
        START,
        SAMPLE,
        message(""),
        (empty, ENTER),
        message(""),
        (empty, ESCAPE),
        message(""),
        (empty, f"y{ENTER}"),
        FIRST_ALGORITHM,
        ("Output file", ENTER),
    )
    assert result.code == 0
    assert decode(str(tmp_path / "sample.stego.wav")) == ""


def test_a_message_that_is_too_large_is_refused_at_once(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav(frames=bytes(800))
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("é" * 194),
        message("é" * 193),
        FIRST_ALGORITHM,
        (OUTPUT, ENTER),
    )
    assert result.code == 0
    assert "it needs 388 bytes and the audio file can hold 386 bytes" in " ".join(result.text.split())
    assert "The message is too large for some algorithms. These can hold it: lsb_4." in result.text
    assert "lsb: Hides" not in result.text
    assert decode(str(tmp_path / "input.stego.wav"), LSB_4) == "é" * 193


@pytest.mark.parametrize(("length", "advice"), [(86, "choose lsb_2"), (386, "type a shorter message")])
def test_a_message_that_encryption_makes_too_large_is_refused_at_once(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], length: int, advice: str
) -> None:
    encryption(True)
    make_wav(frames=bytes(800))
    result = guide(
        START, OWN_FILE, INPUT, message("x" * length), FIRST_ALGORITHM, ENCRYPTED, PLAIN, (OUTPUT, ENTER)
    )
    assert result.code == 0
    assert "Encryption makes the message too large for lsb" in result.text
    assert advice in result.text
    assert "Passphrase:" not in result.text


def test_a_file_that_is_too_small_for_any_message_is_explained(
    guide: Any, make_wav: Callable[..., Path]
) -> None:
    make_wav(frames=bytes(20))
    result = guide(START, OWN_FILE, INPUT, message(""), ("Message to hide:", CTRL_C), leave=False)
    assert result.code == 130
    assert "it needs 0 bytes and the audio file can hold 0 bytes" in " ".join(result.text.split())
    assert "Hide an empty message?" not in result.text


KEYED = ("Which algorithm?", DOWN * list(ALGORITHMS).index("lsb_keyed") + ENTER)


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_keyed_algorithm_asks_for_a_passphrase_and_not_whether_to_encrypt(
    guide: Any, run: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    make_wav()
    secret = (("Passphrase:", f"sésame{ENTER}"), ("Repeat the passphrase:", f"sésame{ENTER}"))
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("hidden"),
        KEYED,
        ("Passphrase:", ESCAPE),
        FIRST_ALGORITHM,
        (ENCRYPTION, ESCAPE),
        KEYED,
        *secret,
        (OUTPUT, ENTER),
    )
    assert result.code == 0
    assert decode(str(tmp_path / "input.stego.wav"), passphrase="sésame") == "hidden"
    command = shown_command(result.text)
    assert command == "audiosteg hide input.wav -a lsb_keyed -o input.stego.wav -p"
    again = run(
        *words_of(command)[1:],
        "--force",
        stdin=b"hidden\n",
        hidden=("key", "key"),
        terminals=("stdin", "stdout", "stderr"),
    )
    assert again.code == 0
    assert "sésame" not in result.text


def test_a_keyed_algorithm_that_cannot_be_used_is_explained(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav()
    result = guide(START, OWN_FILE, INPUT, message("x"), KEYED, FIRST_ALGORITHM, (OUTPUT, ENTER))
    assert "Error: Not installed." in result.text
    assert "lsb_keyed: LSB keyed (1 bit per sample, scattered)" in result.text
    assert decode(str(tmp_path / "input.stego.wav")) == "x"


ECHO_NUMBER = ("Which algorithm?", DOWN * list(ALGORITHMS).index("echo") + ENTER)


@pytest.mark.needs_signal
def test_an_echo_is_hidden_and_the_command_does_the_same(
    guide: Any, run: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav(frames=noise_for("echo"))
    result = guide(START, OWN_FILE, INPUT, message("hidden"), ECHO_NUMBER, (OUTPUT, ENTER))
    assert result.code == 0
    assert "too large for some algorithms" not in result.text
    output = tmp_path / "input.stego.wav"
    assert decode(str(output)) == "hidden"
    written = output.read_bytes()
    command = shown_command(result.text)
    assert command == "audiosteg hide input.wav -a echo -o input.stego.wav"
    assert run(*words_of(command)[1:], "--force", stdin=b"hidden").code == 0
    assert output.read_bytes() == written


def test_a_sound_that_is_too_short_for_echoes_is_not_called_a_large_message(
    guide: Any, make_wav: Callable[..., Path]
) -> None:
    result = guide(
        START,
        SAMPLE,
        message(""),
        ("The message is empty", f"y{ENTER}"),
        ("Which algorithm?", CTRL_C),
        leave=False,
    )
    assert "The sound is too short for echo, spread_spectrum." in result.text
    assert "too large" not in result.text
    assert "echo: " not in result.text
    result = guide(START, SAMPLE, message("Hi"), ("Which algorithm?", CTRL_C), leave=False)
    assert "The sound is too short for echo, spread_spectrum." in result.text
    assert "too large for some algorithms. These can hold it: lsb, lsb_2, lsb_4, lsb_matching," in " ".join(
        result.text.split()
    )
    make_wav(frames=noise_for("echo"))
    result = guide(START, OWN_FILE, INPUT, message("x" * 600), ("Which algorithm?", CTRL_C), leave=False)
    assert "The message is too large for some algorithms. These can hold it: lsb, " in result.text
    assert "too short" not in result.text


@pytest.mark.needs_signal
def test_the_longer_sample_holds_an_echo_message(
    guide: Any, run: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    longer = ("Which audio file?", DOWN * 2 + ENTER)
    output = ("Output file [sample_long.stego.wav]:", ENTER)
    lossless = [(SAVE_AS, ENTER)] if has_soundfile() else []
    result = guide(START, longer, message("hidden"), ECHO_NUMBER, *lossless, output)
    assert result.code == 0
    written = tmp_path / "sample_long.stego.wav"
    assert decode(str(written)) == "hidden"
    content = written.read_bytes()
    command = shown_command(result.text)
    assert command == "audiosteg hide sample_long -a echo -o sample_long.stego.wav"
    assert run(*words_of(command)[1:], "--force", stdin=b"hidden").code == 0
    assert written.read_bytes() == content


@pytest.mark.needs_signal
def test_a_file_that_is_made_quieter_is_named(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path]
) -> None:
    encryption(False)
    make_wav(frames=bytes(random.Random(1).choices([0, 255], k=500_000)))
    result = guide(START, OWN_FILE, INPUT, message("hidden"), ECHO_NUMBER, (OUTPUT, ENTER))
    assert result.code == 0
    assert "the whole file was made quieter (82.6% of its level)." in result.text


@pytest.mark.needs_signal
def test_a_sound_that_cannot_carry_echoes_is_explained(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav(frames=bytes([128]) * 500_000)
    result = guide(START, OWN_FILE, INPUT, message("hidden"), ECHO_NUMBER, (OUTPUT, ENTER))
    assert result.code == 1
    assert "Error: The message could not be read back from this sound, so nothing was saved." in result.text
    assert not (tmp_path / "input.stego.wav").exists()


def test_an_echo_without_numpy_is_explained(
    guide: Any,
    encryption: Callable[[bool], None],
    no_numpy: None,
    make_wav: Callable[..., Path],
    tmp_path: Path,
) -> None:
    encryption(False)
    make_wav(frames=noise_for("echo"))
    result = guide(START, OWN_FILE, INPUT, message("x"), ECHO_NUMBER, FIRST_ALGORITHM, (OUTPUT, ENTER))
    assert 'To install it, run: pip install ".[signal]"' in " ".join(result.text.split())
    assert "echo: Echo (1 bit per 1,024 frames)" in result.text
    assert decode(str(tmp_path / "input.stego.wav")) == "x"


@pytest.mark.parametrize(("length", "offered"), [(46, True), (47, False)])
def test_a_keyed_algorithm_is_offered_only_for_a_message_that_fits_encrypted(
    guide: Any, make_wav: Callable[..., Path], length: int, offered: bool
) -> None:
    make_wav(frames=bytes(800))
    result = guide(START, OWN_FILE, INPUT, message("x" * length), ("Which algorithm?", CTRL_C), leave=False)
    assert ("lsb_keyed" in result.text) is offered


def test_the_passphrase_choice_says_what_it_does_for_spread_spectrum() -> None:
    import io

    from audiosteg.cli.guided.prompter import Prompter
    from audiosteg.cli.views import View

    form = hide_form.HideForm(Prompter(View(io.StringIO(), io.StringIO(), plain=True)))
    form.algorithm = "spread_spectrum"
    assert form.passphrase_hint() == "With spread_spectrum, only the passphrase can find the message."
    assert len(f"  Description: {form.passphrase_hint()}") <= 80
    for key in ("echo", "lsb", "lsb_keyed"):
        form.algorithm = key
        assert form.passphrase_hint() is None


@pytest.mark.needs_formats
def test_a_flac_file_gives_a_flac_copy(
    guide: Any, encryption: Callable[[bool], None], make_sound: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_sound("song.flac", bytes(8000), sample_width=2)
    result = guide(
        START,
        OWN_FILE,
        ("Path of the audio file:", f"song.flac{ENTER}"),
        message("Mischief managed"),
        FIRST_ALGORITHM,
        ("Output file [song.stego.flac]:", ENTER),
    )
    assert result.code == 0
    assert (tmp_path / "song.stego.flac").read_bytes()[:4] == b"fLaC"
    assert decode(str(tmp_path / "song.stego.flac")) == "Mischief managed"


@pytest.mark.usefixtures("no_soundfile")
def test_flac_output_without_the_library_is_asked_again(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav()
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("hidden"),
        FIRST_ALGORITHM,
        (OUTPUT, f"out.flac{ENTER}"),
        (OUTPUT, ENTER),
    )
    assert result.code == 0
    assert "Error: FLAC files need an optional library (soundfile)." in result.text
    assert sorted(os.listdir(tmp_path)) == ["input.stego.wav", "input.wav"]


@pytest.mark.needs_formats
def test_a_refused_output_shows_its_advice(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encryption(False)
    make_wav(sample_width=4, frames=bytes(4000))
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("hidden"),
        FIRST_ALGORITHM,
        (OUTPUT, f"o32.flac{ENTER}"),
        (OUTPUT, f"o.mp3{ENTER}"),
        (OUTPUT, ENTER),
    )
    assert result.code == 0
    text = " ".join(result.text.split())
    assert (
        "FLAC files hold at most 24 bits per sample, and this audio has 32. "
        "Choose an output name that ends in .wav or .aiff." in text
    )
    assert (
        "throwing away exactly those details. Choose an output name that ends in .wav, .flac, or .aiff, "
        "or hide with phase, spread_spectrum, or echo, which can be saved as MP3." in text
    )
    assert all(len(line) <= 80 for line in result.text.splitlines() if line.startswith(("Error", "Choose")))


LONGER = ("Which audio file?", DOWN * 2 + ENTER)


def algorithm_number(key: str) -> tuple[str, str]:
    """Return the answer that chooses an algorithm that can hold any short message, by its place."""
    return ("Which algorithm?", DOWN * list(ALGORITHMS).index(key) + ENTER)


@pytest.mark.needs_formats
@pytest.mark.parametrize("key", ["phase", "spread_spectrum", "echo"])
def test_the_longer_sample_can_be_saved_as_mp3(
    guide: Any, run: Any, encryption: Callable[[bool], None], tmp_path: Path, key: str
) -> None:
    encryption(False)
    bitrates = [192, 320, 256, 224, 160, 128, 112, 96] + ([80, 64] if key == "phase" else [])
    choose_128 = (BITRATE, DOWN * bitrates.index(128) + ENTER)
    output = ("Output file [sample_long.stego.mp3]:", ENTER)
    result = guide(
        START, LONGER, message("hidden"), algorithm_number(key), (SAVE_AS, DOWN + ENTER), choose_128, output
    )
    assert result.code == 0, result.text
    written = tmp_path / "sample_long.stego.mp3"
    assert decode(str(written)) == "hidden"
    assert "128 kbps, read back before saving" in result.text
    for text in (
        "Lossless, like the input (WAV, FLAC, or AIFF)",
        "MP3, a smaller file",
        "192 kbps (the usual)",
    ):
        assert text in result.text
    assert "Which MP3 bitrate? (higher keeps more of the sound and the message)" in result.text
    command = shown_command(result.text)
    assert command == f"audiosteg hide sample_long -a {key} -o sample_long.stego.mp3 --bitrate 128"
    assert run(*words_of(command)[1:], "--force", stdin=b"hidden").code == 0


@pytest.mark.needs_formats
def test_the_usual_bitrate_comes_first_and_back_returns_to_the_format(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    result = guide(
        START,
        LONGER,
        message("hidden"),
        algorithm_number("phase"),
        (SAVE_AS, DOWN + ENTER),
        (BITRATE, ESCAPE),
        (SAVE_AS, ENTER),
        ("Output file [sample_long.stego.wav]:", ENTER),
    )
    assert result.code == 0, result.text
    assert decode(str(tmp_path / "sample_long.stego.wav")) == "hidden"
    assert "192 kbps (the usual)" in result.text


@pytest.mark.needs_formats
def test_a_typed_mp3_name_gets_the_usual_bitrate(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    result = guide(
        START,
        LONGER,
        message("hidden"),
        algorithm_number("phase"),
        (SAVE_AS, ENTER),
        ("Output file [sample_long.stego.wav]:", f"typed.mp3{ENTER}"),
    )
    assert result.code == 0, result.text
    assert "192 kbps, read back before saving" in result.text
    assert shown_command(result.text) == "audiosteg hide sample_long -a phase -o typed.mp3 --bitrate 192"


@pytest.mark.needs_formats
def test_an_mp3_choice_needs_an_mp3_name_and_adds_its_ending(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    encryption(False)
    result = guide(
        START,
        LONGER,
        message("hidden"),
        algorithm_number("phase"),
        (SAVE_AS, DOWN + ENTER),
        (BITRATE, DOWN * 5 + ENTER),
        ("Output file [sample_long.stego.mp3]:", f"typed.wav{ENTER}"),
        ("Output file [sample_long.stego.mp3]:", f"typed{ENTER}"),
    )
    assert result.code == 0, result.text
    assert "MP3 was chosen, but the name ends in .wav." in " ".join(result.text.split())
    assert not (tmp_path / "typed.wav").exists() and not (tmp_path / "typed").exists()
    assert decode(str(tmp_path / "typed.mp3")) == "hidden"
    assert shown_command(result.text) == "audiosteg hide sample_long -a phase -o typed.mp3 --bitrate 128"


@pytest.mark.parametrize(
    ("word", "expected"), [("map", "map.mp3"), ("a/map", "a/map.mp3"), ("map.MP3", "map.MP3")]
)
def test_an_mp3_name_gets_its_ending(word: str, expected: str) -> None:
    assert hide_form.mp3_name(word) == expected


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("frame_rate", "label"), [(24_000, "160 kbps (the highest here)"), (44_100, "192 kbps (the usual)")]
)
def test_only_192_is_called_the_usual_bitrate(
    guide: Any,
    encryption: Callable[[bool], None],
    make_samples: Callable[..., Path],
    frame_rate: int,
    label: str,
) -> None:
    encryption(False)
    chooser = random.Random(2)
    make_samples(
        "input.wav", [chooser.randint(-9000, 9000) for _ in range(frame_rate * 20)], frame_rate=frame_rate
    )
    result = guide(
        START,
        OWN_FILE,
        INPUT,
        message("hi"),
        algorithm_number("phase"),
        (SAVE_AS, DOWN + ENTER),
        (BITRATE, ESCAPE),
        (SAVE_AS, ESCAPE),
        ("Which algorithm?", ESCAPE),
        ("Message to hide:", ESCAPE),
        ("Path of the audio file:", ESCAPE),
        ("Which audio file?", ESCAPE),
    )
    assert label in result.text


@pytest.mark.needs_formats
def test_mp3_is_not_offered_for_lsb_or_a_sound_that_mp3_cannot_carry(
    guide: Any, encryption: Callable[[bool], None], make_wav: Callable[..., Path]
) -> None:
    encryption(False)
    result = guide(
        START, LONGER, message("hidden"), FIRST_ALGORITHM, ("Output file [sample_long.stego.wav]:", ENTER)
    )
    assert result.code == 0 and SAVE_AS not in result.text
    make_wav(frames=noise_for("echo"))
    result = guide(
        START, OWN_FILE, INPUT, message("hidden"), algorithm_number("echo"), (OUTPUT, f"x.wav{ENTER}")
    )
    assert result.code == 0 and SAVE_AS not in result.text


@pytest.mark.needs_signal
@pytest.mark.usefixtures("no_soundfile")
def test_mp3_is_not_offered_without_soundfile(guide: Any, encryption: Callable[[bool], None]) -> None:
    encryption(False)
    result = guide(
        START,
        LONGER,
        message("hidden"),
        algorithm_number("phase"),
        ("Output file [sample_long.stego.wav]:", ENTER),
    )
    assert result.code == 0 and SAVE_AS not in result.text


@pytest.mark.needs_formats
def test_an_mp3_input_offers_its_own_bitrate_first(
    guide: Any, encryption: Callable[[bool], None], tmp_path: Path
) -> None:
    import numpy as np
    import soundfile

    encryption(False)
    sound = np.random.default_rng(1).normal(0, 0.1, (44_100 * 40, 1))
    soundfile.write(
        tmp_path / "input.mp3",
        sound,
        44_100,
        format="MP3",
        subtype="MPEG_LAYER_III",
        compression_level=0.86,
        bitrate_mode="CONSTANT",
    )
    result = guide(
        START,
        OWN_FILE,
        ("Path of the audio file:", f"input.mp3{ENTER}"),
        message("hi"),
        algorithm_number("phase"),
        (SAVE_AS, DOWN + ENTER),
        (BITRATE, ENTER),
        ("Output file [input.stego.mp3]:", ENTER),
    )
    assert result.code == 0, result.text
    assert "64 kbps (like the input)" in result.text
    assert shown_command(result.text) == "audiosteg hide input.mp3 -a phase -o input.stego.mp3 --bitrate 64"
