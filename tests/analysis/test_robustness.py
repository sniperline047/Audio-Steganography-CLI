"""Tests for audiosteg/analysis/robustness.py."""

import random
from collections.abc import Callable
from pathlib import Path

import pytest

from audiosteg import encode
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.analysis import robustness
from audiosteg.analysis.attacks import damage, parse_spell
from audiosteg.analysis.robustness import (
    DAMAGED,
    EXACT,
    NOT_FOUND,
    TABLE_SPELLS,
    WRONG,
    Cell,
    Column,
    carrier_bits,
    read_outcome,
    survival_table,
    wrong_share,
)
from audiosteg.cli.commands.hide import SAMPLE_FILE, SAMPLE_FILES
from audiosteg.core.header import container_overhead
from audiosteg.core.wav_io import read_audio
from audiosteg.errors import DamagedMessageError, StegoError

pytestmark = pytest.mark.needs_signal
LONG = SAMPLE_FILES["sample_long"]
OATH = "I solemnly swear that I am up to no good."


def noise(frames: int, loudness: int = 8000) -> list[int]:
    chooser = random.Random(5)
    return [chooser.randint(-loudness, loudness) for _ in range(frames)]


def spells(*texts: str) -> list[robustness.Spell]:
    return [parse_spell(text) for text in texts]


def test_lsb_survives_invert_but_not_noise(make_samples: Callable[..., Path], tmp_path: Path) -> None:
    cover = make_samples("cover.wav", noise(4000))
    folder = tmp_path / "copies"
    folder.mkdir()
    table = survival_table(
        str(cover), "map", str(folder), keys=("lsb", "lsb_2"), spells=spells("invert", "noise")
    )
    assert table.columns == (Column("lsb"), Column("lsb_2"))
    assert [row.label for row in table.rows] == ["invert", "noise:30dB"]
    assert table.rows[0].cells[0] == Cell(EXACT, 0.0)
    assert table.rows[0].cells[1] is not None and table.rows[0].cells[1].outcome == NOT_FOUND
    noisy = table.rows[1].cells[0]
    assert noisy is not None and noisy.outcome == NOT_FOUND and 0.3 < (noisy.wrong_bits or 0) < 0.7
    assert (table.message_length, table.seed, table.skipped) == (3, 7, ())
    assert len(list(folder.iterdir())) == 6


@pytest.mark.needs_formats
def test_the_usual_table_leaves_out_mono_for_one_channel_and_adds_lossless_rows(
    make_samples: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robustness, "has_soundfile", lambda: True)
    monkeypatch.setattr(robustness, "LOSSLESS", {"wav": ".wav"})
    cover = make_samples("cover.wav", noise(4000))
    table = survival_table(str(cover), "map", str(tmp_path), keys=("lsb",))
    labels = [row.label for row in table.rows]
    assert len(labels) == len(TABLE_SPELLS)
    assert "mono" not in labels and labels[-1] == "wav (lossless)"
    assert table.rows[-1].cells == (Cell(EXACT, 0.0),)
    assert table.skipped == ()
    low_pass = table.rows[labels.index("low_pass:4000Hz")]
    assert low_pass.cells == (None,)
    assert low_pass.problem is not None and "no frequencies above 4,000 Hz" in low_pass.problem
    assert [row.label for row in table.rows if row.problem] == [
        "resample:48000Hz",
        "cut_start:0.5s",
        "cut_end:0.5s",
        "low_pass:4000Hz",
        "low_pass:8000Hz",
        "mp3:128kbps",
    ]


def test_lossless_rows_are_left_out_without_soundfile(
    make_samples: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(robustness, "has_soundfile", lambda: False)
    cover = make_samples("cover.wav", noise(4000), channels=2)
    table = survival_table(str(cover), "map", str(tmp_path), keys=("lsb",))
    assert table.skipped == ("flac", "aiff", "mp3")
    assert not any(row.label.startswith("mp3") for row in table.rows)
    assert table.rows[-1].label == "mono"
    mixed = table.rows[-1].cells[0]
    assert mixed is not None and mixed.outcome == NOT_FOUND


def test_a_sound_that_is_too_short_is_explained_for_its_column(tmp_path: Path) -> None:
    table = survival_table(SAMPLE_FILE, "map", str(tmp_path), keys=("lsb", "echo"), spells=spells("invert"))
    assert table.columns[1] == Column("echo", False, "the sound is too short for this message")
    assert table.rows[0].cells[1] is None


@pytest.mark.parametrize(
    ("error", "problem"),
    [
        (robustness.UnsuitableAudioError("x"), "this sound cannot carry the message"),
        (DamagedMessageError("Something else."), "Something else."),
    ],
)
def test_other_problems_when_hiding_are_explained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: StegoError, problem: str
) -> None:
    def refuse(*args: object, **options: object) -> None:
        raise error

    monkeypatch.setattr(robustness, "encode", refuse)
    table = survival_table(SAMPLE_FILE, "map", str(tmp_path), keys=("lsb",), spells=spells("invert"))
    assert table.columns == (Column("lsb", False, problem),)


@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_the_sound_methods_and_the_passphrase(tmp_path: Path) -> None:
    progress: list[str] = []
    table = survival_table(
        LONG,
        OATH,
        str(tmp_path),
        keys=("phase",),
        spells=spells("invert", "gain:-6dB"),
        passphrase="sesame",
        progress=progress.append,
    )
    assert progress == [
        "Trying phase...",
        "Trying lsb_keyed with the passphrase...",
        "Trying spread_spectrum with the passphrase...",
    ]
    assert table.columns == (Column("phase"), Column("lsb_keyed", True), Column("spread_spectrum", True))
    inverted, quieter = table.rows
    assert inverted.cells == (Cell(EXACT, 0.0), Cell(EXACT, None), Cell(EXACT, None))
    assert quieter.cells == (Cell(EXACT, 0.0), Cell(NOT_FOUND, None), Cell(EXACT, None))


def test_carrier_bits_and_missing_bits(make_samples: Callable[..., Path], tmp_path: Path) -> None:
    cover = make_samples("cover.wav", noise(400))
    clean, short = tmp_path / "clean.wav", tmp_path / "short.wav"
    encode(str(cover), str(clean), "ab", ALGORITHMS["lsb"])
    size = container_overhead(False) + 2
    bits, count = carrier_bits(str(clean), ALGORITHMS["lsb"], size)
    assert count == size * 8 and len(bits) == count
    make_samples("short.wav", noise(count // 2))
    assert wrong_share(str(clean), str(short), ALGORITHMS["lsb"], size) >= 0.5
    assert wrong_share(str(clean), str(clean), ALGORITHMS["lsb"], size) == 0


def test_outcomes(make_samples: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cover = make_samples("cover.wav", noise(400))
    clean = tmp_path / "clean.wav"
    encode(str(cover), str(clean), "ab", ALGORITHMS["lsb"])
    assert read_outcome(str(clean), ALGORITHMS["lsb"], "ab") == EXACT
    assert read_outcome(str(clean), ALGORITHMS["lsb"], "other") == WRONG
    assert read_outcome(str(cover), ALGORITHMS["lsb"], "ab") == NOT_FOUND
    frames = bytearray(clean.read_bytes())
    frames[44 + 2 * 100] ^= 1
    broken = tmp_path / "broken.wav"
    broken.write_bytes(frames)
    assert read_outcome(str(broken), ALGORITHMS["lsb"], "ab") == DAMAGED


def test_random_choices_come_from_the_seed() -> None:
    matching = robustness.seeded(ALGORITHMS["lsb_matching"], 7)
    again = robustness.seeded(ALGORITHMS["lsb_matching"], 7)
    first, second = matching.choose, again.choose
    assert [first(2) for _ in range(20)] == [second(2) for _ in range(20)]
    assert robustness.seeded(ALGORITHMS["lsb_parity"], 7) is not ALGORITHMS["lsb_parity"]
    assert robustness.seeded(ALGORITHMS["lsb"], 7) is ALGORITHMS["lsb"]


def test_the_same_seed_gives_the_same_table(make_samples: Callable[..., Path], tmp_path: Path) -> None:
    cover = make_samples("cover.wav", noise(4000))
    copies = []
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        survival_table(
            str(cover), "map", str(tmp_path / name), keys=("lsb_matching",), spells=spells("invert")
        )
        copies.append((tmp_path / name / "0.wav").read_bytes())
    assert copies[0] == copies[1]


def test_the_table_uses_the_given_seed(make_samples: Callable[..., Path], tmp_path: Path) -> None:
    cover = make_samples("cover.wav", noise(4000))
    table = survival_table(str(cover), "é🎵", str(tmp_path), keys=("lsb",), spells=spells("noise"), seed=11)
    assert (table.seed, table.message_length) == (11, 6)
    expected = damage(read_audio(str(tmp_path / "0.wav")), spells("noise"), 11)
    assert read_audio(str(tmp_path / "0_0.wav")).frames == expected.frames


@pytest.mark.needs_signal
def test_bits_are_counted_the_way_up_that_finds_the_message(
    turn_upside_down: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core import signal_file

    clean = tmp_path / "clean.wav"
    encode(LONG, str(clean), "map", ALGORITHMS["phase"])
    upside_down = turn_upside_down(clean)
    size = container_overhead(False) + 3
    assert wrong_share(str(clean), str(upside_down), ALGORITHMS["phase"], size) == 0

    def damaged(*args: object) -> None:
        raise DamagedMessageError("The hidden message is damaged.")

    monkeypatch.setattr(signal_file, "find_header", damaged)
    assert wrong_share(str(clean), str(upside_down), ALGORITHMS["phase"], size) == 1


@pytest.mark.needs_signal
def test_a_header_too_long_for_the_sound_is_counted_as_it_is(
    turn_upside_down: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core import signal_file

    clean = tmp_path / "clean.wav"
    encode(LONG, str(clean), "map", ALGORITHMS["phase"])
    upside_down = turn_upside_down(clean)
    monkeypatch.setattr(type(ALGORITHMS["phase"]), "largest_container", lambda *args, **options: 0)
    with pytest.raises(DamagedMessageError, match="longer than the audio file"):
        signal_file.find_header(
            signal_file.sound_in_memory(read_audio(str(upside_down))), ALGORITHMS["phase"]
        )
    size = container_overhead(False) + 3
    assert wrong_share(str(clean), str(upside_down), ALGORITHMS["phase"], size) == 1
