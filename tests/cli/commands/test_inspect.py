"""Tests for audiosteg/cli/commands/inspect.py."""

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL

from audiosteg.cli.commands.hide import SAMPLE_FILE, SAMPLE_FILES
from audiosteg.core import crypto


@pytest.mark.parametrize("words", [[], ["--json"], ["--plain"]])
def test_a_message_is_never_read_and_a_passphrase_is_never_asked(
    run: Any,
    make_wav: Callable[..., Path],
    embed: Callable[..., bytes],
    known_answer: Any,
    monkeypatch: pytest.MonkeyPatch,
    words: list[str],
) -> None:
    def refuse(*args: Any) -> bytes:
        raise AssertionError("a message was read")

    monkeypatch.setattr(crypto, "decrypt", refuse)
    monkeypatch.setattr(crypto, "check_available", refuse)
    make_wav("private.wav", embed(known_answer.container, 1))
    make_wav("plain.wav", embed(b"ASTG\x01\x00\x00\x00\x00\x06SECRETxxxx", 1))
    for name, said in (("private.wav", "encrypted"), ("plain.wav", "not encrypted")):
        result = run("inspect", name, *words, terminals=ALL)
        assert result.code == 0
        assert "SECRET" not in result.seen
        if not words or words == ["--plain"]:
            assert f"lsb, {said}, " in result.output


def test_the_sample_word(run: Any, tmp_path: Path) -> None:
    assert json.loads(run("inspect", "sample", "--json").output)["file"] == SAMPLE_FILE
    assert run("inspect", "./sample").code == 1
    shutil.copy(SAMPLE_FILE, tmp_path / "sample")
    assert json.loads(run("inspect", "./sample", "--json").output)["file"] == "./sample"
    assert os.listdir(tmp_path) == ["sample"]


@pytest.mark.parametrize(
    ("words", "code", "reason"),
    [
        ([], 2, "The following arguments are required: FILE."),
        ([""], 2, "A path is empty."),
        (["a.wav", "-p"], 2, "unknown option or an extra word"),
        (["missing.wav"], 1, "does not exist: missing.wav"),
        (["folder"], 1, "not a regular file"),
        (["text.wav"], 1, "not a WAV, FLAC, AIFF, or MP3 file"),
    ],
)
def test_errors(run: Any, tmp_path: Path, words: list[str], code: int, reason: str) -> None:
    (tmp_path / "folder").mkdir()
    (tmp_path / "text.wav").write_text("text")
    result = run("inspect", *words)
    assert (result.code, result.output) == (code, "")
    assert reason in result.errors


def test_the_longer_sample(run: Any, make_wav: Callable[..., Path]) -> None:
    fields = json.loads(run("inspect", "sample_long", "--json").output)
    assert fields["file"] == SAMPLE_FILES["sample_long"]
    (echo,) = [known for known in fields["capacity"] if known["algorithm"] == "echo"]
    assert (echo["plain"], echo["encrypted"]) == (86, 46)
    make_wav(name="sample_long")
    assert json.loads(run("inspect", "./sample_long", "--json").output)["frames"] == 4008


@pytest.mark.needs_formats
def test_the_format_of_the_content_is_shown(
    run: Any, make_sound: Callable[..., Path], tmp_path: Path
) -> None:
    flac = make_sound("song.flac", bytes(8000), sample_width=2)
    shutil.copy(flac, tmp_path / "disguised.wav")
    assert "Format: 16-bit FLAC\n" in run("inspect", "song.flac").output
    assert "Format: 16-bit FLAC (the name ends in .wav)" in run("inspect", "disguised.wav").output
    fields = json.loads(run("inspect", "song.flac", "--json").output)
    assert (fields["format"], fields["name_problem"]) == ("FLAC", None)
    fields = json.loads(run("inspect", "disguised.wav", "--json").output)
    assert (fields["format"], fields["name_problem"]) == ("FLAC", "the name ends in .wav")


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("name", "subtype", "shown"),
    [
        ("a.aiff", None, "24-bit AIFF"),
        ("a.aifc", "PCM_U8", "8-bit AIFF-C"),
        ("a.mp3", None, "MP3, decoded to 16-bit PCM"),
    ],
)
def test_every_format_is_named(
    run: Any, make_sound: Callable[..., Path], name: str, subtype: str | None, shown: str
) -> None:
    width = 1 if subtype == "PCM_U8" else 3
    make_sound(name, bytes(6000 * width), sample_width=width, frame_rate=16000, subtype=subtype)
    assert f"Format: {shown}\n" in run("inspect", name).output
