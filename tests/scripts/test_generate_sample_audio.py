"""Tests for scripts/generate_sample_audio.py."""

import hashlib
import wave
from pathlib import Path

import pytest

from audiosteg.cli.commands.hide import SAMPLE_FILES
from scripts import generate_sample_audio


def test_the_script_creates_the_committed_samples_byte_for_byte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, word in (("OUTPUT_PATH", "sample"), ("LONG_OUTPUT_PATH", "sample_long")):
        committed = getattr(generate_sample_audio, name)
        assert committed.read_bytes() == Path(SAMPLE_FILES[word]).read_bytes()
        monkeypatch.setattr(generate_sample_audio, name, tmp_path / "data" / f"{word}.wav")
    generate_sample_audio.main()
    for word, path in SAMPLE_FILES.items():
        assert (tmp_path / "data" / f"{word}.wav").read_bytes() == Path(path).read_bytes()


def test_the_samples_never_change() -> None:
    hashes = {
        word: hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16] for word, path in SAMPLE_FILES.items()
    }
    assert hashes == {"sample": "8cee735b48a84156", "sample_long": "208b01a5e6fa4633"}


def test_the_longer_sample_is_never_clipped() -> None:
    with wave.open(SAMPLE_FILES["sample_long"]) as audio:
        assert audio.getparams()[:4] == (1, 2, 44100, 1_693_440)
    samples = generate_sample_audio.generate_long_samples()
    assert max(map(abs, samples)) < 32767
    assert abs(samples[-1]) < 1000


def test_numbers_that_look_random_are_centred_and_repeat() -> None:
    first, second = generate_sample_audio.noise(7), generate_sample_audio.noise(7)
    values = [next(first) for _ in range(20_000)]
    assert values == [next(second) for _ in range(20_000)]
    assert -32768 <= min(values) < -32000 and 32000 < max(values) <= 32767
    assert abs(sum(values)) / len(values) < 500
