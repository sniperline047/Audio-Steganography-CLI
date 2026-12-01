"""Tests for audiosteg/cli/signal_view.py."""

import json
import random
import re
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import ALL, PROJECT_ROOT

from audiosteg.algorithms.phase import PHASE
from audiosteg.algorithms.spread_spectrum import SPREAD_SPECTRUM
from audiosteg.analysis.samples import SampleFormat
from audiosteg.analysis.signal_walkthrough import ScoredBlock, SignalWalkthrough
from audiosteg.cli.signal_view import describe_scores, quieter

pytestmark = pytest.mark.needs_signal

FIELDS_OF_THE_OTHERS = {
    "ok", "command", "key", "name", "bits_per_byte", "explanation", "samples_per_group",
    "needs_passphrase", "reads_like", "frames_per_bit", "letter", "utf_8", "file", "first_frame",
    "silent", "how", "demo_seed", "samples", "groups", "read_back", "largest_possible_change", "strengths",
    "weaknesses",
}  # fmt: skip


@pytest.fixture
def noise(make_samples: Callable[..., Path]) -> Path:
    chooser = random.Random(1)
    return make_samples("noise.wav", [chooser.randint(-9000, 9000) for _ in range(40_000)])


@pytest.mark.parametrize("key", ["spread_spectrum", "phase"])
def test_the_whole_text_is_the_one_in_the_documentation(run: Any, key: str) -> None:
    documentation = (PROJECT_ROOT / "docs" / "commands.md").read_text("utf-8")
    example = documentation.split(f"This is the output of `audiosteg explain {key}`:")[1].split("```")[1]
    result = run("explain", key)
    assert (result.code, result.errors) == (0, "")
    number = re.compile(r"-?\d\.\d{3}\b")
    shown = [number.sub("#", line) for line in result.output.splitlines() if not line.startswith("  |")]
    expected = example.removeprefix("\n").splitlines()
    assert shown == [number.sub("#", line) for line in expected if not line.startswith("  |")]


def test_every_number_of_spread_spectrum_is_the_one_in_json(run: Any, noise: Path) -> None:
    words = ("explain", "spread_spectrum", "--letter", "M", "--file", "noise.wav")
    text = run(*words).output
    fields = json.loads(run(*words, "--json").output)
    assert fields.keys() == FIELDS_OF_THE_OTHERS | {"level", "gain", "blocks", "chips", "matches"}
    assert (fields["key"], fields["frames_per_bit"], fields["read_back"]) == ("spread_spectrum", 1024, "M")
    assert "".join(str(block["hidden_bit"]) for block in fields["blocks"]) == f"{ord('M'):08b}"
    assert set(fields["blocks"][0]) == {"block", "hidden_bit", "score_before", "score_after", "read_bit"}
    assert len(fields["chips"]) == 16 and len(fields["matches"]) == 41
    for block in fields["blocks"]:
        assert f"after: {block['score_after']:6.3f}   read {block['read_bit']}" in text
    assert f"The pattern is {fields['level']:.0%} as loud as its block" in text


def test_every_number_of_phase_is_the_one_in_json(run: Any, noise: Path) -> None:
    words = ("explain", "phase", "--letter", "M", "--file", "noise.wav")
    text = run(*words).output
    fields = json.loads(run(*words, "--json").output)
    assert fields.keys() == FIELDS_OF_THE_OTHERS | {"level", "gain", "blocks", "bins"}
    assert (fields["frames_per_bit"], fields["bins"], fields["level"]) == (256, [16, 31], 5.0)
    for block in fields["blocks"]:
        assert f"{block['turned']} of 16 phases turned" in text
        assert f"after: {block['score_after']:6.3f}" in text
    assert "from 500 Hz to 969 Hz here" in text


@pytest.mark.parametrize(("key", "pauses"), [("spread_spectrum", 4), ("phase", 5)])
def test_each_step_waits(run: Any, noise: Path, key: str, pauses: int) -> None:
    result = run("explain", key, "--file", "noise.wav", "--step", stdin=b"\n" * pauses, terminals=ALL)
    assert result.code == 0
    assert result.text.count("Press Enter to continue.") == pauses


@pytest.mark.parametrize("key", ["spread_spectrum", "phase"])
def test_the_commands_to_try_work(run: Any, key: str) -> None:
    lines = run("explain", key).output.split("Try it\n")[1].splitlines()
    assert any(line.endswith(f"-a {key}") for line in lines)
    for line in lines:
        if not line.endswith(" -p"):
            assert run(*shlex.split(line)[1:]).code == 0


def test_a_result_that_was_made_quieter_says_so() -> None:
    blocks = (ScoredBlock(1, 1, 0.0, 0.5),)
    made = SignalWalkthrough("h", b"h", SampleFormat(1, 2, 8000), 0, False, 0.02, 0.5, blocks)
    assert quieter(made) == ["The result was too loud, so everything was made quieter (50.0%)."]
    assert quieter(SignalWalkthrough("h", b"h", SampleFormat(1, 2, 8000), 0, False, 0.02, 1.0, blocks)) == []
    assert (
        describe_scores(ScoredBlock(2, 1, 0.25, -0.5))
        == "  2. before:  0.250   after: -0.500   read 0, wrong"
    )


def test_silence_has_no_phase_to_turn(run: Any, make_samples: Callable[..., Path]) -> None:
    make_samples("silent.wav", [0] * 4096)
    output = run("explain", "phase", "--file", "silent.wav").output
    assert "there is no phase to turn: phase cannot carry bits here." in output
    assert "Nothing could be hidden, so nothing is read." in output
    assert "phases turned" not in output and "read right" not in output
    fields = json.loads(run("explain", "phase", "--file", "silent.wav", "--json").output)
    assert fields["read_back"] is None


def test_some_wrong_bits_are_explained_without_echoes() -> None:
    import io

    from audiosteg.cli.signal_view import show_bits_read
    from audiosteg.cli.views import View

    read = "01101001"
    blocks = tuple(
        ScoredBlock(number, int(hidden), 0.0, 0.5 if bit == "1" else -0.5)
        for number, (hidden, bit) in enumerate(zip("01101000", read, strict=True), start=1)
    )
    walkthrough = SignalWalkthrough("h", b"h", SampleFormat(1, 2, 8000), 0, False, 0.02, 1.0, blocks)
    out = io.StringIO()
    show_bits_read(View(out, io.StringIO(), plain=True), walkthrough, "Scores:")
    assert (
        "Some bits were read wrong, which happens with sounds that are hard for this algorithm."
        in out.getvalue()
    )
    assert "echo" not in out.getvalue()
    assert SPREAD_SPECTRUM.pattern_from_passphrase and not PHASE.pattern_from_passphrase


@pytest.mark.parametrize("key", ["spread_spectrum", "phase"])
@pytest.mark.parametrize("columns", [20, 30, 40])
def test_a_space_letter_read_back_stays_whole(run: Any, key: str, columns: int) -> None:
    lines = run(
        "explain", key, "--plain", "--letter", " ", terminals=ALL, columns=columns
    ).output.splitlines()
    assert any("' '." in line for line in lines)


@pytest.mark.parametrize("key", ["spread_spectrum", "phase"])
def test_a_joining_mark_read_back_ends_the_sentence_once(run: Any, key: str) -> None:
    output = run("explain", key, "--letter", "́").output
    assert "read right, which gives U+0301, which joins the character before it.\n" in output
