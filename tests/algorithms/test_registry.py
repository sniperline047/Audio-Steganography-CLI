"""Tests for audiosteg/algorithms/registry.py."""

import random
import re
from collections.abc import Callable
from itertools import product
from pathlib import Path

import pytest
from conftest import EVERY_KEY, PLAIN_KEYS, marked, needed_passphrase, noise_for

from audiosteg import Algorithm, decode, encode
from audiosteg.algorithms.echo import ECHO
from audiosteg.algorithms.lsb import LSB, LSB_2
from audiosteg.algorithms.lsb_four import LSB_4
from audiosteg.algorithms.lsb_keyed import LSB_KEYED
from audiosteg.algorithms.lsb_matching import LSB_MATCHING
from audiosteg.algorithms.lsb_parity import LSB_PARITY
from audiosteg.algorithms.phase import PHASE
from audiosteg.algorithms.registry import ALGORITHMS, reading_key
from audiosteg.algorithms.spread_spectrum import SPREAD_SPECTRUM
from audiosteg.analysis.inspection import inspect as look_at
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.core.wav_io import read_audio
from audiosteg.errors import UnsuitableAudioError

every_byte_algorithm = pytest.mark.parametrize(
    "algorithm",
    [known for known in ALGORITHMS.values() if isinstance(known, Algorithm)],
    ids=lambda algorithm: algorithm.name,
)


def test_the_documented_names_and_the_order_of_detection_do_not_change() -> None:
    assert list(ALGORITHMS.items()) == [
        ("lsb", LSB),
        ("lsb_2", LSB_2),
        ("lsb_4", LSB_4),
        ("lsb_matching", LSB_MATCHING),
        ("lsb_parity", LSB_PARITY),
        ("lsb_keyed", LSB_KEYED),
        ("echo", ECHO),
        ("spread_spectrum", SPREAD_SPECTRUM),
        ("phase", PHASE),
    ]


def test_the_names_shown_to_people_do_not_change() -> None:
    assert [known.name for known in ALGORITHMS.values()] == [
        "LSB (1 bit per sample)",
        "Enhanced LSB (2 bit)",
        "Enhanced LSB (4 bit)",
        "LSB matching (1 bit per sample)",
        "LSB parity (1 bit per 8 samples)",
        "LSB keyed (1 bit per sample, scattered)",
        "Echo (1 bit per 1,024 frames)",
        "Spread spectrum (1 bit per 1,024 frames)",
        "Phase (1 bit per 256 frames)",
    ]


def test_every_algorithm_has_a_usable_name_and_one_line_of_explanation() -> None:
    for key, algorithm in ALGORITHMS.items():
        assert re.fullmatch("[a-z][a-z0-9_]*", key)
        assert algorithm.explanation and algorithm.explanation.isprintable()


def test_no_two_algorithms_look_the_same() -> None:
    names = [algorithm.name.casefold() for algorithm in ALGORITHMS.values()]
    assert len(set(names)) == len(names)


@every_byte_algorithm
def test_every_byte_carries_every_group_of_bits(algorithm: Algorithm) -> None:
    for byte, bits in product(range(256), product(range(2), repeat=algorithm.bits_per_byte)):
        changed = algorithm.embed_bits(byte, bits)
        assert 0 <= changed <= 255
        assert tuple(algorithm.extract_bits(changed)) == bits


@pytest.mark.parametrize("key", EVERY_KEY)
def test_every_algorithm_hides_and_reveals_a_message(
    make_wav: Callable[..., Path], fast_scrypt: None, tmp_path: Path, key: str
) -> None:
    output, algorithm, passphrase = tmp_path / "output.wav", ALGORITHMS[key], needed_passphrase(key)
    source = make_wav(frames=noise_for(key))
    encode(str(source), str(output), "Hello 🎵", algorithm, passphrase=passphrase)
    assert decode(str(output), algorithm, passphrase=passphrase) == "Hello 🎵"
    assert decode(str(output), passphrase=passphrase) == "Hello 🎵"


LOSSLESS_COPIES = [
    pytest.param(extension, width, id=f"{extension[1:]}-{8 * width}bit")
    for extension, widths in ((".flac", (1, 2, 3)), (".aiff", (1, 2, 3, 4)))
    for width in widths
]
MAGIC = {".wav": b"RIFF", ".flac": b"fLaC", ".aiff": b"FORM"}


@pytest.mark.needs_formats
@pytest.mark.parametrize(("extension", "width"), LOSSLESS_COPIES)
@pytest.mark.parametrize("key", EVERY_KEY)
def test_every_algorithm_works_in_every_lossless_format(
    make_sound: Callable[..., Path], fast_scrypt: None, tmp_path: Path, key: str, extension: str, width: int
) -> None:
    output, algorithm, passphrase = tmp_path / f"output{extension}", ALGORITHMS[key], needed_passphrase(key)
    frames = (noise_for(key) or random.Random(7).randbytes(4008)) * width
    source = make_sound(f"cover{extension}", frames, sample_width=width)
    encode(str(source), str(output), "Hello 🎵", algorithm, passphrase=passphrase)
    assert output.read_bytes()[:4] == MAGIC[extension]
    assert decode(str(output), algorithm, passphrase=passphrase) == "Hello 🎵"
    assert decode(str(output), passphrase=passphrase) == "Hello 🎵"


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("cover", "copy"),
    [(".wav", ".flac"), (".wav", ".aiff"), (".flac", ".wav"), (".aiff", ".flac"), (".flac", ".aiff")],
)
@pytest.mark.parametrize("key", [marked("lsb_2"), marked("lsb_matching"), marked("echo")])
def test_a_copy_may_have_another_lossless_format(
    make_wav: Callable[..., Path],
    make_sound: Callable[..., Path],
    tmp_path: Path,
    key: str,
    cover: str,
    copy: str,
) -> None:
    noise = noise_for(key)
    frames = None if noise is None else noise * 2
    maker = make_wav if cover == ".wav" else make_sound
    source = maker(f"cover{cover}", frames, sample_width=2)
    output = tmp_path / f"output{copy}"
    encode(str(source), str(output), "Mischief managed", ALGORITHMS[key])
    assert output.read_bytes()[:4] == MAGIC[copy]
    assert decode(str(output)) == "Mischief managed"
    assert read_audio(str(output)).frames != read_audio(str(source)).frames
    assert len(read_audio(str(output)).frames) == len(read_audio(str(source)).frames)


@pytest.mark.needs_formats
@pytest.mark.parametrize("key", PLAIN_KEYS)
def test_an_mp3_cover_gives_a_wav_copy_with_its_decoded_sound(
    make_sound: Callable[..., Path], tmp_path: Path, key: str
) -> None:
    noise = noise_for(key) or random.Random(2).randbytes(8000)
    source = make_sound("cover.mp3", noise * 2, sample_width=2, frame_rate=22050)
    output = tmp_path / "output.wav"
    encode(str(source), str(output), "Mischief managed", ALGORITHMS[key])
    assert output.read_bytes()[:4] == b"RIFF"
    assert decode(str(output)) == "Mischief managed"
    decoded, copy = read_audio(str(source)), read_audio(str(output))
    assert copy[:3] == decoded[:3] == (1, 2, 22050)
    assert len(copy.frames) == len(decoded.frames)


def is_sound(key: str) -> bool:
    return isinstance(ALGORITHMS[key], SignalAlgorithm)


def detected_before(first: str, second: str) -> bool:
    return list(ALGORITHMS).index(first) < list(ALGORITHMS).index(second)


@pytest.mark.parametrize("old", PLAIN_KEYS)
@pytest.mark.parametrize("new", PLAIN_KEYS)
def test_a_new_message_is_never_mistaken_for_an_older_one(
    make_wav: Callable[..., Path], tmp_path: Path, old: str, new: str
) -> None:
    first, second = tmp_path / "first.wav", tmp_path / "second.wav"
    noise = max(noise_for(old) or b"", noise_for(new) or b"", key=len) or None
    encode(str(make_wav(frames=noise)), str(first), "an older message", ALGORITHMS[old])
    if is_sound(old) and is_sound(new) and detected_before(old, new):
        with pytest.raises(
            UnsuitableAudioError,
            match=re.escape(f"already holds a message hidden with {ALGORITHMS[old].name}"),
        ):
            encode(str(first), str(second), "new", ALGORITHMS[new])
        assert not second.exists()
        return
    encode(str(first), str(second), "new", ALGORITHMS[new])
    assert decode(str(second)) == "new"
    survives = [old] if is_sound(old) and old != new else []
    found = [message.algorithm for message in look_at(str(second)).messages]
    assert found == [reading_key(new), *survives]


def test_the_name_that_a_message_is_reported_under() -> None:
    assert {key: reading_key(key) for key in ALGORITHMS if reading_key(key) != key} == {"lsb_matching": "lsb"}
