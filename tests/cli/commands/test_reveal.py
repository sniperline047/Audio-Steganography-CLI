"""Tests for audiosteg/cli/commands/reveal.py."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL, EVERY_KEY, noise_for

from audiosteg import encode
from audiosteg.algorithms.lsb import LSB
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.commands.reveal import passphrase_words
from audiosteg.cli.views import UPSIDE_DOWN
from audiosteg.core import stego_file
from audiosteg.errors import NoMessageError

NOT_ENCRYPTED = "This message was not encrypted, so anyone could have written it.\n"
ENCRYPTED = "This message was encrypted.\n"
UNSAFE = "\x1b]0;title\x07\x9b2J\u202egpj\n[red]This message was encrypted."


@pytest.fixture
def hide(make_wav: Callable[..., Path], tmp_path: Path) -> Callable[[str], Path]:
    def hide_message(message: str) -> Path:
        output = tmp_path / "output.wav"
        encode(str(make_wav()), str(output), message, LSB)
        return output

    return hide_message


@pytest.mark.parametrize("message", ["Hé 🎵", "a\r\nb\n", "", UNSAFE])
@pytest.mark.parametrize("encoding", ["utf-8", "ascii", "cp1252"])
def test_only_the_exact_message_is_written(
    run: Any, hide: Callable[[str], Path], message: str, encoding: str
) -> None:
    result = run("reveal", hide(message), encoding=encoding)
    assert result.code == 0
    assert result.raw_output == message.encode()
    assert result.errors.endswith(NOT_ENCRYPTED)
    assert ("The message is empty." in result.errors) is not bool(message)


def test_a_message_cannot_control_a_terminal_or_fake_the_last_line(
    run: Any, hide: Callable[[str], Path]
) -> None:
    shown = "\\x1b]0;title\\x07\\x9b2J\\u202egpj\\n[red]This message was encrypted.\n"
    path = hide(UNSAFE)
    result = run("reveal", path, terminals=ALL, NO_COLOR="1")
    assert (result.code, result.seen) == (0, f"{shown}{NOT_ENCRYPTED}")
    coloured = run("reveal", path, terminals=ALL, COLORTERM="truecolor")
    assert coloured.text == result.seen


@pytest.mark.parametrize(
    ("terminals", "message", "end"),
    [
        (("stderr",), "no newline", "no newline\n"),
        (("stderr",), "a newline\n", "a newline\n\n"),
        (("stdin", "stdout"), "text", "text\n"),
        (("stdin",), "text", "text"),
    ],
)
def test_the_protection_line_is_last_and_on_its_own_line(
    run: Any, hide: Callable[[str], Path], terminals: tuple[str, ...], message: str, end: str
) -> None:
    result = run("reveal", hide(message), terminals=terminals, NO_COLOR="1")
    assert result.seen == f"{end}{NOT_ENCRYPTED}"
    if "stdout" not in terminals:
        assert result.raw_output == message.encode()


def test_a_real_pipe_gets_the_exact_bytes(run_process: Any, hide: Callable[[str], Path]) -> None:
    message = "a\r\nb\n\x1a Hé 🎵\n"
    path = hide(message)
    hidden = run_process("hide", path, "-o", "again.wav", stdin=message.encode())
    assert hidden.code == 0
    assert run_process("reveal", "again.wav").raw_output == message.encode()


@pytest.mark.parametrize(("encoding", "shown"), [("ascii", "caf\\xe9"), ("cp1252", "caf\udce9")])
def test_a_terminal_without_unicode_still_shows_a_message(
    run: Any, hide: Callable[[str], Path], encoding: str, shown: str
) -> None:
    result = run("reveal", hide("café 🎵"), terminals=ALL, encoding=encoding)
    assert (result.code, result.seen) == (0, f"{shown} \\U0001f3b5\n{NOT_ENCRYPTED}")


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt", "no_numpy")
@pytest.mark.parametrize("words", [["reveal"], ["verify", "-m", "x"]])
def test_a_passphrase_that_finds_nothing_names_what_was_not_looked_for(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, words: list[str]
) -> None:
    make_wav()
    (tmp_path / "key.txt").write_text("sesame")
    options = [words[0], "input.wav", *words[1:], "--passphrase_file", "key.txt"]
    errors = run(*options).errors
    assert "because NumPy is missing" in errors
    named = run(*options, "-a", "lsb_keyed").errors
    assert "No hidden message was found with this passphrase." in named
    assert "NumPy" not in named


@pytest.mark.needs_crypto
@pytest.mark.needs_signal
@pytest.mark.usefixtures("fast_scrypt")
@pytest.mark.parametrize("echo_passphrase", [None, "other"])
def test_a_keyed_message_behind_an_echo_message_has_a_hint_that_is_true(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, echo_passphrase: str | None
) -> None:
    echo, both = str(tmp_path / "echo.wav"), str(tmp_path / "both.wav")
    source = str(make_wav(frames=noise_for("echo")))
    encode(source, echo, "echo", ALGORITHMS["echo"], passphrase=echo_passphrase)
    stego_file.encode(echo, both, "hidden", ALGORITHMS["lsb_keyed"], passphrase="sesame")
    (tmp_path / "key.txt").write_text("sesame")
    result = run("reveal", "both.wav", "--passphrase_file", "key.txt")
    assert result.code == 1
    assert "add -a lsb_keyed or -a spread_spectrum.\n" in result.errors
    again = run("reveal", "both.wav", "--passphrase_file", "key.txt", "-a", "lsb_keyed")
    assert (again.code, again.output) == (0, "hidden")


def test_no_such_hint_for_another_message(run: Any, hide: Callable[[str], Path], tmp_path: Path) -> None:
    (tmp_path / "key.txt").write_text("sesame")
    result = run("reveal", hide("x"), "--passphrase_file", "key.txt")
    assert (result.code, "lsb_keyed" in result.errors) == (1, False)


def test_what_cannot_be_detected_without_numpy_is_said(
    run: Any, make_wav: Callable[..., Path], no_numpy: None
) -> None:
    make_wav()
    result = run("reveal", "input.wav")
    assert (result.code, result.output) == (1, "")
    assert (
        "Messages of echo, spread_spectrum, and phase cannot be detected here, because NumPy is missing."
        in result.errors
    )
    named = run("reveal", "input.wav", "-a", "echo", "--json")
    assert json.loads(named.output)["error"]["type"] == "missing_library"


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
@pytest.mark.parametrize("key", EVERY_KEY)
def test_an_encrypted_message(run: Any, make_wav: Callable[..., Path], tmp_path: Path, key: str) -> None:
    output, key_file = tmp_path / "output.wav", tmp_path / "key.txt"
    source = make_wav(frames=noise_for(key))
    encode(str(source), str(output), "hidden", ALGORITHMS[key], passphrase="sésame 🎵")
    key_file.write_bytes("sésame 🎵\n".encode())
    result = run("reveal", output, "--passphrase_file", key_file)
    assert (result.code, result.output) == (0, "hidden")
    assert result.errors.endswith(ENCRYPTED)
    for words in (["-a", key], ["-p"]):
        typed = run("reveal", output, *words, hidden=("sésame 🎵",), terminals=ALL, NO_COLOR="1")
        assert typed.seen == f"Passphrase, not shown while you type: hidden\n{ENCRYPTED}"


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
@pytest.mark.parametrize("terminal", ALL)
def test_one_terminal_is_enough_to_ask_for_the_passphrase(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, terminal: str
) -> None:
    output = tmp_path / "output.wav"
    encode(str(make_wav()), str(output), "hidden", LSB, passphrase="sesame")
    result = run("reveal", output, hidden=("sesame",), terminals=(terminal,))
    assert (result.code, result.output.rstrip("\n")) == (0, "hidden")


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_wrong_or_missing_passphrase_is_a_failure(
    run: Any, make_wav: Callable[..., Path], embed: Callable[..., bytes], known_answer: Any, tmp_path: Path
) -> None:
    path, key_file = make_wav(frames=embed(known_answer.container, 1)), tmp_path / "key.txt"
    key_file.write_text("WRONG_KEY")
    wrong = run("reveal", path, "--passphrase_file", key_file)
    assert "Error: Wrong passphrase, or the message was changed." in wrong.errors
    missing = run("reveal", path)
    assert "Error: The hidden message is encrypted. A passphrase is needed." in missing.errors
    for result in (wrong, missing):
        assert (result.code, result.output) == (1, "")
        assert "WRONG_KEY" not in result.errors
        assert ENCRYPTED not in result.errors


def test_a_passphrase_for_a_plain_message_is_refused(
    run: Any, hide: Callable[[str], Path], tmp_path: Path
) -> None:
    path, key_file = hide("hidden"), tmp_path / "key.txt"
    key_file.write_text("key")
    for words in (["-p"], ["--passphrase_file", key_file]):
        result = run("reveal", path, *words)
        assert (result.code, result.output) == (1, "")
        assert "not encrypted" in result.errors


@pytest.mark.parametrize("bits", [1, 2])
def test_a_message_without_a_marker_is_no_message(run: Any, make_wav: Callable[..., Path], bits: int) -> None:
    digits = f"{24:032b}" + "".join(f"{byte:08b}" for byte in b"one")
    frames = bytes(int(digits[start : start + bits], 2) for start in range(0, len(digits), bits))
    path = make_wav(frames=frames)
    result = run("reveal", path)
    assert (result.code, result.output) == (1, "")
    assert result.errors.startswith("Error: No hidden message was found.\n")
    assert "Check that this is the file that hide made" in result.errors
    assert "--legacy" not in result.errors
    for words in (["--legacy", "basic"], ["-a", "basic"], ["-a", "enhanced"], ["-a", "enhanced_flip"]):
        assert run("reveal", path, *words).code == 2


def test_only_the_chosen_algorithm_is_used(run: Any, hide: Callable[[str], Path]) -> None:
    path = hide("hidden")
    assert run("reveal", path, "-a", "lsb").output == "hidden"
    result = run("reveal", path, "-a", "lsb_2")
    assert result.code == 1
    assert "No message hidden with lsb_2" in result.errors


def test_json_describes_the_message(run: Any, hide: Callable[[str], Path]) -> None:
    path = hide(UNSAFE)
    result = run("reveal", path, "--json", encoding="ascii")
    assert result.errors == ""
    assert json.loads(result.output) == {
        "ok": True,
        "command": "reveal",
        "file": str(path),
        "algorithm": "lsb",
        "encrypted": False,
        "upside_down": False,
        "message": UNSAFE,
    }


def test_every_kind_of_failure_is_reported(run: Any, make_wav: Callable[..., Path], tmp_path: Path) -> None:
    text = tmp_path / "text.wav"
    text.write_text("not audio " * 10)
    attempts = {
        "missing.wav": tmp_path / "missing.wav",
        "not a regular file": tmp_path,
        "not a WAV, FLAC, AIFF, or MP3 file": text,
        "No hidden message": make_wav(frames=b"\xff" * 400),
    }
    for reason, path in attempts.items():
        result = run("reveal", path)
        assert (result.code, result.output) == (1, "")
        assert reason in result.errors
        details = json.loads(run("reveal", path, "--json").output)
        assert details["ok"] is False
        assert details["command"] == "reveal"
        assert reason in details["error"]["message"]
        assert details["error"]["exit_code"] == 1


def test_a_reader_that_left_is_a_failure_without_a_traceback(run: Any, hide: Callable[[str], Path]) -> None:
    path = hide("hidden")
    for options in ([], ["--json"]):
        result = run("reveal", path, *options, broken=("stdout",))
        assert (result.code, result.errors) == (1, "Error: The output was closed.\n")


@pytest.mark.needs_crypto
@pytest.mark.parametrize("command", [["reveal"], ["verify", "-m", "x"]])
def test_a_byte_order_mark_explains_a_wrong_passphrase(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, fast_scrypt: None, command: list[str]
) -> None:
    for name, passphrase in (("without.wav", "key"), ("with.wav", "\ufeffkey")):
        encode(str(make_wav()), str(tmp_path / name), "x", LSB, passphrase=passphrase)
    key_file = tmp_path / "key.txt"
    key_file.write_bytes("\ufeffkey\n".encode())
    words = [*command, "--passphrase_file", key_file]
    assert run(*words, tmp_path / "with.wav").code == 0
    wrong = run(*words, tmp_path / "without.wav")
    assert wrong.code == 1
    assert "byte order mark" in wrong.errors
    key_file.write_bytes(b"other")
    assert "byte order mark" not in run(*words, tmp_path / "without.wav").errors


@pytest.fixture
def keyed(make_wav: Callable[..., Path], tmp_path: Path, fast_scrypt: None) -> Path:
    output = tmp_path / "keyed.wav"
    encode(str(make_wav()), str(output), "hidden", ALGORITHMS["lsb_keyed"], passphrase="sesame")
    return output


@pytest.fixture
def key_file(tmp_path: Path) -> Callable[[str], Path]:
    def write(passphrase: str) -> Path:
        path = tmp_path / "key.txt"
        path.write_text(passphrase, encoding="utf-8")
        path.chmod(0o600)
        return path

    return write


@pytest.mark.needs_crypto
@pytest.mark.parametrize("words", [[], ["-a", "lsb_keyed"]])
def test_a_keyed_message_is_found_with_its_passphrase(
    run: Any, keyed: Path, key_file: Callable[[str], Path], words: list[str]
) -> None:
    result = run("reveal", keyed, *words, "--passphrase_file", key_file("sesame"))
    assert (result.code, result.output, result.errors) == (0, "hidden", ENCRYPTED)
    fields = json.loads(
        run("reveal", keyed, *words, "--passphrase_file", key_file("sesame"), "--json").output
    )
    assert (fields["algorithm"], fields["encrypted"]) == ("lsb_keyed", True)


@pytest.mark.needs_crypto
@pytest.mark.parametrize("words", [[], ["-a", "lsb_keyed"]])
def test_a_wrong_passphrase_looks_the_same_as_no_message(
    run: Any, make_wav: Callable[..., Path], keyed: Path, key_file: Callable[[str], Path], words: list[str]
) -> None:
    secret = key_file("WRONG_KEY")
    results = [
        run("reveal", path, *words, "--passphrase_file", secret)
        for path in (keyed, make_wav(), make_wav("short.wav", bytes(100)))
    ]
    assert {(result.code, result.output) for result in results} == {(1, "")}
    assert len({result.errors for result in results}) == 1
    assert "with this passphrase. The passphrase is wrong, there is no message, or" in results[0].errors
    assert "WRONG_KEY" not in results[0].errors


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("keyed")
def test_a_keyed_message_without_a_passphrase(run: Any) -> None:
    undetected = run("reveal", "keyed.wav", terminals=ALL)
    assert (undetected.code, "Passphrase" in undetected.errors) == (1, False)
    assert "add -p and the passphrase" in undetected.errors
    named = run("reveal", "keyed.wav", "-a", "lsb_keyed")
    assert (named.code, "A passphrase is needed." in named.errors) == (1, True)
    asked = run("reveal", "keyed.wav", "-a", "lsb_keyed", hidden=("sesame",), terminals=ALL, NO_COLOR="1")
    assert asked.seen == f"Passphrase, not shown while you type: hidden\n{ENCRYPTED}"


@pytest.mark.needs_crypto
def test_a_plain_message_is_still_refused_unless_keyed_is_named(
    run: Any, keyed: Path, key_file: Callable[[str], Path], tmp_path: Path
) -> None:
    both = tmp_path / "both.wav"
    encode(str(keyed), str(both), "", LSB)
    secret = key_file("sesame")
    refused = run("reveal", both, "--passphrase_file", secret)
    assert (refused.code, "The hidden message is not encrypted" in refused.errors) == (1, True)
    named = run("reveal", both, "-a", "lsb_keyed", "--passphrase_file", secret)
    assert (named.code, "No hidden message was found with this passphrase" in named.errors) == (1, True)
    assert run("reveal", both).output == ""


@pytest.mark.parametrize("words", [["-p"], ["-a", "lsb_keyed"]])
def test_nothing_is_asked_if_a_keyed_message_could_not_be_read(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path, no_library: None, words: list[str]
) -> None:
    result = run("reveal", make_wav(), *words, terminals=ALL)
    assert (result.code, "Error: Encryption needs an optional library." in result.errors) == (1, True)
    (tmp_path / "text.wav").write_text("not audio " * 10)
    assert "not a WAV, FLAC, AIFF, or MP3 file" in run("reveal", "text.wav", *words, terminals=ALL).errors


def test_lsb_matching_is_reported_as_lsb(run: Any, make_wav: Callable[..., Path], tmp_path: Path) -> None:
    output = tmp_path / "output.wav"
    encode(str(make_wav()), str(output), "hidden", ALGORITHMS["lsb_matching"])
    for words in ([], ["-a", "lsb"], ["-a", "lsb_matching"]):
        fields = json.loads(run("reveal", output, *words, "--json").output)
        assert (fields["algorithm"], fields["message"]) == ("lsb", "hidden")
    found = json.loads(run("inspect", output, "--json").output)["messages"]
    assert found == [
        {"algorithm": "lsb", "encrypted": False, "size": 6, "problem": None, "upside_down": False}
    ]


@pytest.mark.needs_crypto
def test_a_byte_order_mark_explains_a_keyed_message_that_is_not_found(
    run: Any, keyed: Path, key_file: Callable[[str], Path]
) -> None:
    result = run("reveal", keyed, "--passphrase_file", key_file("\ufeffsesame"))
    assert (result.code, "byte order mark" in result.errors) == (1, True)


def test_the_advice_to_add_a_passphrase_is_given_only_without_one(
    run: Any, make_wav: Callable[..., Path]
) -> None:
    path = make_wav(frames=b"\xff" * 800)
    plain = run("reveal", path)
    hint = f"If it was hidden with {passphrase_words()}, add -p"
    assert hint in plain.errors and "Check that this is the file" in plain.errors
    assert hint in json.loads(run("reveal", path, "--json").output)["error"]["hint"]


@pytest.mark.needs_crypto
@pytest.mark.parametrize("words", [[], ["-a", "lsb_keyed"]])
def test_the_advice_to_add_a_passphrase_is_not_given_with_one(
    run: Any, make_wav: Callable[..., Path], key_file: Callable[[str], Path], words: list[str]
) -> None:
    secret = key_file("sesame")
    for options in (["--passphrase_file", secret], ["-p"]):
        asks = {"hidden": ("sesame",), "terminals": ALL} if options == ["-p"] else {}
        result = run("reveal", make_wav(), *words, *options, **asks)
        hint = "add -p and the passphrase that hid it"
        assert (result.code, hint in result.errors, "Check that this" in result.errors) == (1, False, True)


def test_a_message_that_only_a_passphrase_finds_needs_one(make_wav: Callable[..., Path]) -> None:
    from audiosteg.cli.commands.reveal import HiddenMessage, join_words, read_message

    with pytest.raises(NoMessageError, match="No hidden message was found."):
        read_message(HiddenMessage(str(make_wav()), None, True), None)
    assert join_words(("a",)) == "a"
    assert join_words(("a", "b"), "or") == "a or b"
    assert join_words(("a", "b", "c")) == "a, b, and c"


@pytest.mark.needs_crypto
@pytest.mark.needs_signal
@pytest.mark.usefixtures("fast_scrypt")
def test_a_passphrase_finds_a_message_whose_patterns_it_decides(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    output, key_file = tmp_path / "output.wav", tmp_path / "key.txt"
    encode(
        str(make_wav(frames=noise_for("spread_spectrum"))),
        str(output),
        "hidden",
        ALGORITHMS["spread_spectrum"],
        passphrase="sesame",
    )
    key_file.write_text("sesame\n")
    for words in ([], ["-a", "spread_spectrum"]):
        result = run("reveal", output, "--passphrase_file", key_file, "--json", *words)
        assert json.loads(result.output)["algorithm"] == "spread_spectrum"
    missing = run("reveal", output)
    assert missing.code != 0
    assert "lsb_keyed or spread_spectrum, add -p" in missing.errors
    key_file.write_text("wrong\n")
    assert "with this passphrase" in run("reveal", output, "--passphrase_file", key_file).errors


@pytest.mark.needs_crypto
@pytest.mark.needs_signal
@pytest.mark.usefixtures("fast_scrypt")
def test_a_keyed_spread_message_is_not_hidden_behind_an_old_phase_one(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    make_wav(frames=noise_for("spread_spectrum"))
    (tmp_path / "pw.txt").write_text("sesame\n")
    assert run("hide", "input.wav", "-a", "phase", "-m", "OLD", "-o", "p.wav").code == 0
    refused = run(
        "hide", "p.wav", "-a", "spread_spectrum", "--passphrase_file", "pw.txt", "-m", "NEW", "-o", "p_ss.wav"
    )
    assert refused.code != 0
    assert "already holds a message hidden with Phase (1 bit per 256 frames)" in refused.errors
    assert "Start from a file that never held a message" in refused.errors
    assert not (tmp_path / "p_ss.wav").exists()


@pytest.mark.needs_crypto
@pytest.mark.needs_signal
@pytest.mark.usefixtures("fast_scrypt")
def test_the_hint_names_every_algorithm_that_only_a_passphrase_finds(
    run: Any, make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    encode(str(make_wav(frames=noise_for("phase"))), str(tmp_path / "plain.wav"), "OLD", ALGORITHMS["phase"])
    (tmp_path / "pw.txt").write_text("sesame\n")
    result = run("reveal", "plain.wav", "--passphrase_file", "pw.txt")
    assert (
        "If you expect a message of lsb_keyed or spread_spectrum, which this file can hold too, "
        in result.errors
    )
    assert "add -a lsb_keyed or -a spread_spectrum." in result.errors


@pytest.mark.needs_formats
def test_a_flac_file_is_decoded_once(
    run: Any, make_sound: Callable[..., Path], count_decodes: list[str]
) -> None:
    make_sound("song.flac", bytes(16000), sample_width=2)
    assert run("hide", "song.flac", "-m", "Mischief managed").code == 0
    count_decodes.clear()
    assert run("reveal", "song.stego.flac").output == "Mischief managed"
    assert len(count_decodes) == 1


@pytest.mark.needs_signal
def test_a_message_read_from_sound_upside_down_says_so(
    run: Any, make_wav: Callable[..., Path], turn_upside_down: Callable[..., Path], tmp_path: Path
) -> None:
    encode(str(make_wav(frames=noise_for("phase"))), str(tmp_path / "map.wav"), "map", ALGORITHMS["phase"])
    upside_down = turn_upside_down(tmp_path / "map.wav")
    result = run("reveal", upside_down)
    assert (result.code, result.output) == (0, "map")
    assert result.errors == f"{UPSIDE_DOWN}\n{NOT_ENCRYPTED}"
    as_json = json.loads(run("reveal", upside_down, "--json").output)
    assert (as_json["upside_down"], as_json["message"]) == (True, "map")
    assert "upside down" not in run("reveal", tmp_path / "map.wav").errors


@pytest.mark.needs_crypto
@pytest.mark.needs_signal
@pytest.mark.usefixtures("fast_scrypt")
def test_a_keyed_message_read_from_sound_upside_down_says_so(
    run: Any, make_wav: Callable[..., Path], turn_upside_down: Callable[..., Path], tmp_path: Path
) -> None:
    source = str(make_wav(frames=noise_for("spread_spectrum")))
    encode(source, str(tmp_path / "map.wav"), "map", ALGORITHMS["spread_spectrum"], passphrase="sesame")
    (tmp_path / "key.txt").write_text("sesame")
    result = run("reveal", turn_upside_down(tmp_path / "map.wav"), "--passphrase_file", "key.txt", "--json")
    fields = json.loads(result.output)
    assert (fields["algorithm"], fields["upside_down"], fields["message"]) == ("spread_spectrum", True, "map")
