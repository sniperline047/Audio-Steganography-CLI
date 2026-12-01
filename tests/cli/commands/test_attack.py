"""Tests for audiosteg/cli/commands/attack.py."""

import json
import os
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL

from audiosteg import encode
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.commands import attack
from audiosteg.cli.commands.attack import OATH, default_output
from audiosteg.core.audio_format import has_soundfile

LONG_WORD = "sample_long"


def noise(frames: int, loudness: int = 8000) -> list[int]:
    chooser = random.Random(9)
    return [chooser.randint(-loudness, loudness) for _ in range(frames)]


@pytest.fixture
def hidden(make_samples: Callable[..., Path], tmp_path: Path) -> Path:
    """Return a file with a short lsb message."""
    cover = make_samples("cover.wav", noise(4000))
    path = tmp_path / "song.wav"
    encode(str(cover), str(path), "Mischief managed", ALGORITHMS["lsb"])
    return path


@pytest.mark.needs_signal
def test_noise_loses_an_lsb_message_without_showing_it(run: Any, hidden: Path, tmp_path: Path) -> None:
    before = hidden.read_bytes()
    result = run("attack", hidden, "--with", "noise:30dB")
    assert (result.code, result.errors.count("Error")) == (0, 0)
    assert result.output.startswith(
        "Damaged copy written\nOutput: song.damaged.wav\nAttacks: noise:30dB\nSeed: 7\n"
        "Message before: lsb, not encrypted\nMessage after: not found\nHidden bits changed: "
    )
    assert "Mischief" not in result.output + result.errors
    assert "use reveal on the damaged copy" in result.errors
    assert hidden.read_bytes() == before
    damaged = (tmp_path / "song.damaged.wav").read_bytes()
    assert run("attack", hidden, "--with", "noise:30dB", "--force").code == 0
    assert (tmp_path / "song.damaged.wav").read_bytes() == damaged
    assert run("attack", hidden, "--with", "noise:30dB", "--force", "--seed", "8").code == 0
    assert (tmp_path / "song.damaged.wav").read_bytes() != damaged


@pytest.mark.needs_signal
def test_invert_keeps_an_lsb_message(run: Any, hidden: Path, tmp_path: Path) -> None:
    result = run("attack", hidden, "--with", "invert", "--with", "dc:+1%", "-o", "flipped.wav", "--json")
    assert json.loads(result.output) == {
        "ok": True,
        "command": "attack",
        "mode": "file",
        "input": str(hidden),
        "output": str(tmp_path / "flipped.wav"),
        "attacks": ["invert", "dc:+1%"],
        "seed": 7,
        "algorithm": "lsb",
        "encrypted": False,
        "outcome": "exact",
        "wrong_bits": 0.0,
        "only_with_passphrase": None,
        "upside_down": False,
    }


@pytest.mark.needs_signal
def test_a_message_with_other_text_is_wrong_and_never_shown(
    run: Any, hidden: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = attack.read_message

    def other_text(message: Any, passphrase: str | None) -> Any:
        found = real(message, passphrase)
        if message.file.endswith("damaged.wav"):
            return type(found)(found.file, found.algorithm, found.encrypted, "Mischief managee")
        return found

    monkeypatch.setattr(attack, "read_message", other_text)
    result = run("attack", hidden, "--with", "invert")
    expected = "Message after: read without an error, but the text is different, so it is not shown\n"
    assert expected in result.output
    assert "Mischief" not in result.output + result.errors
    as_json = run("attack", hidden, "--with", "invert", "--force", "--json")
    assert json.loads(as_json.output)["outcome"] == "wrong"


@pytest.mark.needs_signal
def test_a_round_trip_to_a_higher_rate_keeps_the_message(run: Any, hidden: Path) -> None:
    higher = run("attack", hidden, "--with", "resample:32000Hz", "--json")
    assert json.loads(higher.output)["outcome"] == "exact"
    halved = run("attack", hidden, "--with", "resample", "--json", "--force")
    assert json.loads(halved.output)["outcome"] == "not_found"
    echoed = run("attack", hidden, "--with", "echo:10ms", "--force")
    assert "Message after: found, but damaged, so it is not shown\n" in echoed.output
    assert "Mischief" not in echoed.output + echoed.errors


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
def test_a_file_without_a_message_is_still_damaged(run: Any, tmp_path: Path) -> None:
    result = run("attack", "sample", "--with", "gain:+6dB", "--plain")
    assert result.code == 0
    assert "Message before: none found\n" in result.output
    assert "Message after" not in result.output
    assert "use reveal" not in result.errors
    assert result.errors.startswith(
        "A message of lsb_keyed cannot be checked without its passphrase. Add -p or\n"
        "--passphrase_file to check one.\n"
    )
    assert os.listdir(tmp_path) == ["sample.damaged.wav"]
    as_json = json.loads(run("attack", "sample", "--with", "gain", "--force", "--json").output)
    assert (as_json["algorithm"], as_json["outcome"], as_json["wrong_bits"]) == (None, None, None)


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_keyed_message_is_checked_with_its_passphrase(
    run: Any, make_samples: Callable[..., Path], tmp_path: Path
) -> None:
    cover = make_samples("cover.wav", noise(4000))
    encode(str(cover), str(tmp_path / "keyed.wav"), "secret", ALGORITHMS["lsb_keyed"], passphrase="sesame")
    (tmp_path / "key.txt").write_text("sesame")
    result = run("attack", "keyed.wav", "--with", "invert", "--passphrase_file", "key.txt", "--json")
    fields = json.loads(result.output)
    assert (fields["algorithm"], fields["encrypted"], fields["outcome"], fields["wrong_bits"]) == (
        "lsb_keyed",
        True,
        "exact",
        None,
    )
    named = run("attack", "keyed.wav", "-a", "lsb_keyed", "--with", "cut_end:0.1s", "--force", "--json")
    fields = json.loads(named.output)
    assert (fields["outcome"], fields["algorithm"], fields["only_with_passphrase"]) == (
        "unknown",
        None,
        "lsb_keyed",
    )
    (tmp_path / "wrong.txt").write_text("wrong")
    refused = run("attack", "keyed.wav", "--with", "invert", "--passphrase_file", "wrong.txt", "--force")
    assert (refused.code, "No hidden message was found with this passphrase." in refused.errors) == (1, True)


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_an_encrypted_message_without_its_passphrase_is_only_looked_for(
    run: Any, make_samples: Callable[..., Path], tmp_path: Path
) -> None:
    cover = make_samples("cover.wav", noise(4000))
    encode(str(cover), str(tmp_path / "locked.wav"), "secret", ALGORITHMS["lsb"], passphrase="sesame")
    kept = json.loads(run("attack", "locked.wav", "--with", "invert", "--json").output)
    assert (kept["encrypted"], kept["outcome"], kept["wrong_bits"]) == (True, "unchecked", 0.0)
    lost = json.loads(run("attack", "locked.wav", "--with", "noise", "--json", "--force").output)
    assert lost["outcome"] == "not_found"
    shown = run("attack", "locked.wav", "--with", "invert", "--force", "--plain").output
    assert "Message after: still found, but not checked without the passphrase\n" in shown


@pytest.mark.needs_signal
def test_a_message_that_was_damaged_before_is_only_looked_for(
    run: Any, make_wav: Callable[..., Path], embed: Callable[..., bytes]
) -> None:
    make_wav(frames=embed(b"ASTG\x01\0\0\0\0\x01A\0\0\0\0", 1) + b"\xff" * 800)
    result = json.loads(run("attack", "input.wav", "--with", "invert", "--json").output)
    assert (result["algorithm"], result["outcome"]) == ("lsb", "unchecked")
    shown = run("attack", "input.wav", "--with", "invert", "--force").output
    assert "Message after: still found, but it could not be read before the attack either\n" in shown
    lost = json.loads(run("attack", "input.wav", "--with", "noise:0dB", "--force", "--json").output)
    assert lost["outcome"] == "not_found"


@pytest.mark.needs_signal
def test_the_sound_methods_are_checked_too(run: Any, tmp_path: Path) -> None:
    encode(attack.find_input(LONG_WORD), str(tmp_path / "long.wav"), OATH, ALGORITHMS["phase"])
    flipped = json.loads(run("attack", "long.wav", "--with", "invert", "--json").output)
    assert (flipped["algorithm"], flipped["outcome"], flipped["wrong_bits"]) == ("phase", "exact", 0.0)
    cut = json.loads(run("attack", "long.wav", "--with", "cut_start", "--force", "--json").output)
    assert (cut["outcome"], cut["wrong_bits"] > 0.3) == ("not_found", True)
    quieter = json.loads(
        run("attack", "long.wav", "-a", "phase", "--with", "gain", "--force", "--json").output
    )
    assert (quieter["outcome"], quieter["wrong_bits"]) == ("exact", 0.0)


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_a_spread_spectrum_message_with_a_passphrase(run: Any, tmp_path: Path) -> None:
    encode(
        attack.find_input(LONG_WORD),
        str(tmp_path / "long.wav"),
        "map",
        ALGORITHMS["spread_spectrum"],
        passphrase="pw",
    )
    (tmp_path / "key.txt").write_text("pw")
    found = run("attack", "long.wav", "--with", "gain", "--passphrase_file", "key.txt", "--json")
    fields = json.loads(found.output)
    assert (fields["algorithm"], fields["outcome"], fields["wrong_bits"]) == (
        "spread_spectrum",
        "exact",
        None,
    )
    shown = run(
        "attack", "long.wav", "--with", "invert", "--passphrase_file", "key.txt", "--force", "--plain"
    )
    assert "Message before: spread_spectrum, encrypted\nMessage after: read exactly" in shown.output
    named = run(
        "attack",
        "long.wav",
        "-a",
        "spread_spectrum",
        "--with",
        "gain",
        "--passphrase_file",
        "key.txt",
        "--force",
        "--json",
    )
    assert json.loads(named.output)["outcome"] == "exact"


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
def test_the_table_of_every_attack(run: Any, make_samples: Callable[..., Path], tmp_path: Path) -> None:
    make_samples("cover.wav", noise(8000), channels=2)
    result = run("attack", "cover.wav", "--table", "-a", "lsb", "-a", "lsb", "--plain")
    assert result.code == 0
    assert result.output.startswith("What survives each attack: cover.wav, a 41-byte message, seed 7.\n")
    assert "\nHidden in samples  lsb\nnoise:40dB         -- " in result.output
    assert "\ninvert             ok 0%\n" in result.output
    assert "\nmono               -- " in result.output
    assert "\nlow_pass:4000Hz\n" in result.output
    assert "low_pass:4000Hz: At 8,000 Hz, a sound has no frequencies" in result.output
    assert "lsb_keyed and spread_spectrum with a passphrase are left out." in result.output
    assert "\n- invert: -x has the same lowest bit as x" in result.output
    assert max(map(len, result.output.splitlines())) <= 80
    assert os.listdir(tmp_path) == ["cover.wav"]


@pytest.mark.needs_signal
def test_the_table_with_chosen_attacks_and_message(run: Any, tmp_path: Path) -> None:
    result = run("attack", "sample", "--table", "-m", "hi", "--with", "invert", "--json")
    fields = json.loads(result.output)
    assert (fields["mode"], fields["message_length"], fields["left_out"]) == ("table", 2, [])
    assert [column["algorithm"] for column in fields["columns"]] == [
        key for key, known in ALGORITHMS.items() if not known.keyed
    ]
    assert fields["columns"][5] == {
        "algorithm": "echo",
        "passphrase": False,
        "problem": "the sound is too short for this message",
    }
    assert fields["rows"][0]["attack"] == "invert" and fields["rows"][0]["problem"] is None
    assert fields["rows"][0]["results"][0] == {"outcome": "exact", "wrong_bits": 0.0}
    assert fields["rows"][0]["results"][5] is None


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_the_table_with_a_passphrase(run: Any, tmp_path: Path) -> None:
    (tmp_path / "key.txt").write_text("sesame")
    result = run(
        "attack", "sample", "--table", "-a", "lsb_keyed", "--with", "dc", "--passphrase_file", "key.txt"
    )
    assert "With the passphrase  lsb_keyed\ndc:+1%               ok\n" in result.output
    assert "left out" not in result.output
    refused = run("attack", "sample", "--table", "-a", "lsb_keyed", "--with", "dc")
    assert (refused.code, refused.errors.splitlines()[0]) == (
        2,
        "Error: lsb_keyed always needs a passphrase. Add -p or --passphrase_file.",
    )


@pytest.mark.parametrize(
    ("words", "problem"),
    [
        (
            ["--with", "invert", "--table", "-o", "x.wav"],
            "--table writes no file, so -o and --force cannot be used",
        ),
        (["--table", "--force"], "--table writes no file"),
        (["--with", "invert", "-m", "hi"], "-m and --message_file are for --table."),
        ([], "Choose an attack, such as --with noise:30dB, or add --table."),
        (["--with", "invert", "-a", "lsb", "-a", "echo"], "Without --table, -a can be given once."),
        (["--with", "loud"], "Unknown attack. Choose from: noise,"),
        (["--with", "gain:99"], "gain takes a value from -60 to 60 dB.\n"),
        (["--with", "noise:abc"], "noise needs a number, such as noise:30dB.\n"),
        (
            ["--with", "loud"],
            "Unknown attack. Choose from: noise, gain, bits, resample, cut_start, cut_end, shift, ",
        ),
        (["--with", "invert", "--seed", "-1"], "--seed needs a whole number from 0 to 4294967295."),
        (["--with", "invert", "--seed", "4294967296"], "--seed needs a whole number"),
        (["--with", "invert", "-a", "lsb_3"], "Unknown algorithm. Choose from: lsb,"),
    ],
)
def test_wrong_usage(run: Any, tmp_path: Path, words: list[str], problem: str) -> None:
    result = run("attack", "sample", *words)
    assert result.code == 2
    assert result.errors.startswith(f"Error: {problem}")
    assert os.listdir(tmp_path) == []


def test_without_numpy_the_command_explains_what_to_install(run: Any, no_numpy: None, tmp_path: Path) -> None:
    result = run("attack", "sample", "--with", "invert", terminals=ALL, NO_COLOR="1")
    assert result.code == 1
    assert result.seen == (
        "Error: The attack command needs an optional library (NumPy). "
        'To install it, run: pip install ".[signal]"\n'
        "Without it, the other commands work as before.\n"
    )
    assert (
        json.loads(run("attack", "sample", "--table", "--json").output)["error"]["type"] == "missing_library"
    )
    assert os.listdir(tmp_path) == []


@pytest.mark.needs_signal
def test_an_existing_copy_is_kept_without_force(run: Any, hidden: Path, tmp_path: Path) -> None:
    (tmp_path / "song.damaged.wav").write_bytes(b"mine")
    result = run("attack", hidden, "--with", "invert")
    assert result.code == 1
    assert "Add --force to replace it" in result.errors
    assert (tmp_path / "song.damaged.wav").read_bytes() == b"mine"


def test_the_default_name_is_in_this_folder() -> None:
    assert default_output(os.path.join("dir", "song.wav")) == "song.damaged.wav"
    assert default_output("missing") == "missing.damaged.wav"


@pytest.mark.needs_signal
@pytest.mark.needs_formats
def test_a_flac_copy_is_a_lossless_round_trip(run: Any, hidden: Path, tmp_path: Path) -> None:
    result = run("attack", hidden, "--with", "dc:0%", "-o", "song.flac", "--json")
    assert json.loads(result.output)["outcome"] == "exact"
    again = run("attack", "song.flac", "--with", "invert", "--json")
    assert json.loads(again.output)["output"] == str(tmp_path / "song.damaged.flac")


def test_a_header_that_cannot_be_read_still_counts_as_found(
    make_wav: Callable[..., Path], embed: Callable[..., bytes]
) -> None:
    path = make_wav(frames=embed(b"ASTG\x01\0\xff\xff\xff\xff", 1))
    assert attack.still_found(str(path), ALGORITHMS["lsb"])
    assert not attack.still_found(attack.find_input("sample"), ALGORITHMS["lsb"])


@pytest.mark.needs_signal
def test_mono_needs_two_channels(
    run: Any, hidden: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hid: list[object] = []
    monkeypatch.setattr("audiosteg.analysis.robustness.encode", lambda *args, **options: hid.append(args))
    refused = run("attack", "sample_long", "--table", "--with", "mono")
    assert (refused.code, hid) == (2, [])
    assert refused.errors.startswith("Error: mono needs a sound with two or more channels.")
    copied = run("attack", hidden, "--with", "mono", "--json")
    assert copied.code == 0 and json.loads(copied.output)["outcome"] == "exact"
    assert "The sound already has one channel, so mono changes nothing." in copied.errors


@pytest.mark.needs_signal
def test_a_problem_of_an_attack_asks_for_another_value(run: Any, hidden: Path, tmp_path: Path) -> None:
    result = run("attack", hidden, "--with", "cut_start:10s")
    assert result.code == 1
    assert result.errors == (
        "Error: The cut is as long as the sound, so nothing would be left.\n"
        "Choose another value for this attack.\n"
    )
    assert sorted(os.listdir(tmp_path)) == ["cover.wav", "song.wav"]


@pytest.mark.needs_signal
def test_a_damaged_copy_is_never_lossy(run: Any, hidden: Path, tmp_path: Path) -> None:
    result = run("attack", hidden, "--with", "invert", "-o", "song.mp3")
    assert result.code == 1
    assert result.errors.startswith("Error: This file cannot be saved as MP3.")
    assert "hidden message" not in result.errors
    if has_soundfile():
        assert "Only hide saves MP3 files: with phase, spread_spectrum, or echo" in result.errors
    assert sorted(os.listdir(tmp_path)) == ["cover.wav", "song.wav"]


@pytest.mark.needs_signal
@pytest.mark.parametrize("key", ["lsb_keyed", "spread_spectrum"])
@pytest.mark.parametrize("cover", ["silence", "lsb"])
def test_a_message_that_only_a_passphrase_finds_is_unknown_without_it(
    run: Any, make_samples: Callable[..., Path], hidden: Path, key: str, cover: str
) -> None:
    path = make_samples("silence.wav", [0] * 4000) if cover == "silence" else hidden
    result = run("attack", path, "-a", key, "--with", "gain", "--json")
    fields = json.loads(result.output)
    assert (fields["algorithm"], fields["encrypted"], fields["outcome"], fields["wrong_bits"]) == (
        None,
        None,
        "unknown",
        None,
    )
    assert fields["only_with_passphrase"] == key
    shown = run("attack", path, "-a", key, "--with", "gain", "--force")
    unknown = f"unknown: a message of {key} can only be found with its passphrase\n"
    assert f"Message before: {unknown}" in shown.output and f"Message after: {unknown}" in shown.output
    assert f"{key}, " not in shown.output
    assert "can only" not in shown.errors and "use reveal" not in shown.errors
    assert "cannot be checked without its passphrase" in shown.errors or "pip install" in shown.errors


@pytest.mark.needs_signal
def test_the_hint_about_passphrases_shows_only_where_it_fits(
    run: Any, make_samples: Callable[..., Path], hidden: Path
) -> None:
    named = run("attack", hidden, "-a", "phase", "--with", "gain")
    assert "passphrase" not in named.errors
    tiny = make_samples("tiny.wav", [0])
    assert "passphrase" not in run("attack", tiny, "--with", "gain").errors


@pytest.mark.needs_signal
def test_without_encryption_the_hint_says_what_to_install(run: Any, no_library: None) -> None:
    result = run("attack", "sample", "--with", "gain")
    assert result.errors.startswith(
        "A message of lsb_keyed cannot be checked here: they need the encryption library."
    )
    assert "-p" not in result.errors


@pytest.mark.needs_signal
def test_paths_in_json_are_absolute(run: Any, hidden: Path, tmp_path: Path) -> None:
    fields = json.loads(run("attack", "song.wav", "--with", "invert", "--json").output)
    assert (fields["input"], fields["output"]) == (
        str(tmp_path / "song.wav"),
        str(tmp_path / "song.damaged.wav"),
    )


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
def test_a_given_passphrase_is_ignored_for_a_plain_message_and_no_hint_after_asking(
    hidden: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    from audiosteg.cli.parser import build_parser, parse
    from audiosteg.cli.views import View

    monkeypatch.chdir(tmp_path)
    parser, commands = build_parser()
    view = View(io.StringIO(), io.StringIO())
    args = parse(parser, commands, ["attack", str(hidden), "--with", "invert"])
    assert attack.attack_file(args, view, passphrase="sesame").outcome == "exact"
    args = parse(parser, commands, ["attack", "sample", "--with", "invert", "--force"])
    assert attack.attack_file(args, view, asked=True).keyed_hint is None
    assert attack.attack_file(args, view).keyed_hint is not None


@pytest.mark.needs_signal
def test_without_encryption_the_table_says_what_to_install(run: Any, no_library: None) -> None:
    result = run("attack", "sample", "--table", "-a", "lsb", "--with", "invert")
    assert "with a passphrase are left out: they need the encryption library." in " ".join(
        result.output.split()
    )


@pytest.mark.needs_signal
@pytest.mark.needs_formats
def test_mp3_on_a_sound_that_no_mp3_can_hold_is_not_a_question_of_the_value(
    run: Any, make_samples: Callable[..., Path], tmp_path: Path
) -> None:
    make_samples("wide.wav", noise(3000), channels=3, frame_rate=44_100)
    result = run("attack", "wide.wav", "--with", "mp3")
    assert result.code == 1
    assert result.errors.endswith("The mp3 attack cannot be used on this file.\n")
    assert "Choose another value" not in result.errors
    low = run("attack", "wide.wav", "--with", "mp3:128.5kbps")
    assert (low.code, "needs a whole number" in low.errors) == (2, True)


@pytest.mark.needs_signal
def test_a_copy_read_upside_down_says_so(run: Any, tmp_path: Path) -> None:
    from audiosteg.cli.views import UPSIDE_DOWN

    encode(attack.find_input(LONG_WORD), str(tmp_path / "long.wav"), OATH, ALGORITHMS["phase"])
    shown = run("attack", "long.wav", "--with", "invert", "--plain")
    assert "Message after: read exactly, the same as before\nHidden bits changed: 0%\n" in shown.output
    assert f"{UPSIDE_DOWN}\n" in shown.errors
    as_json = json.loads(run("attack", "long.wav", "--with", "invert", "--force", "--json").output)
    assert as_json["upside_down"] is True
    quieter = run("attack", "long.wav", "--with", "gain", "--force", "--plain")
    assert UPSIDE_DOWN not in quieter.errors
