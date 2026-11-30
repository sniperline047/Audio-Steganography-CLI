"""Tests for audiosteg/cli/guided/labels.py."""

import subprocess
import sys

import pytest

from audiosteg.algorithms.detection import PASSPHRASE_ONLY
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.guided import explain_form, hide_form, reveal_form
from audiosteg.cli.guided.labels import algorithm_choice, algorithm_label, explain_choice, own_file_hint

EVERY_MISSING = [(), ("no_library",), ("no_numpy",), ("no_library", "no_numpy")]
EVERY_MISSING_WITH_FORMATS = [*EVERY_MISSING, *[(*missing, "no_soundfile") for missing in EVERY_MISSING]]


def use(request: pytest.FixtureRequest, fixtures: tuple[str, ...]) -> None:
    for fixture in fixtures:
        request.getfixturevalue(fixture)


@pytest.mark.parametrize("missing", EVERY_MISSING)
@pytest.mark.parametrize("key", ALGORITHMS)
def test_a_label_is_always_the_key_and_the_name(
    request: pytest.FixtureRequest, missing: tuple[str, ...], key: str
) -> None:
    use(request, missing)
    label = f"{key}: {ALGORITHMS[key].name}"
    assert algorithm_label(key) == algorithm_choice(key).title == explain_choice(key).title == label
    assert algorithm_choice(key).value == explain_choice(key).value == key


@pytest.mark.needs_signal
@pytest.mark.parametrize("key", ALGORITHMS)
def test_only_a_keyed_algorithm_needs_crypto_without_the_library(no_library: None, key: str) -> None:
    needs = "Needs [crypto]. " if key == "lsb_keyed" else ""
    assert algorithm_choice(key).description == f"{needs}{ALGORITHMS[key].explanation}"
    assert explain_choice(key).description == ALGORITHMS[key].explanation


@pytest.mark.parametrize("key", ALGORITHMS)
def test_only_an_algorithm_for_whole_blocks_needs_numpy_without_it(no_numpy: None, key: str) -> None:
    needs = "Needs [signal]. " if key in ("echo", "spread_spectrum", "phase") else ""
    assert explain_choice(key).description == f"{needs}{ALGORITHMS[key].explanation}"
    assert algorithm_choice(key).description.startswith(needs)


@pytest.mark.needs_signal
@pytest.mark.needs_crypto
@pytest.mark.parametrize("key", ALGORITHMS)
def test_every_hint_is_the_explanation_with_the_libraries(key: str) -> None:
    assert algorithm_choice(key).description == explain_choice(key).description == ALGORITHMS[key].explanation


def test_every_label_fits_in_80_columns_after_the_pointer() -> None:
    assert {key: algorithm_label(key) for key in ALGORITHMS if len(f" > {algorithm_label(key)}") >= 80} == {}


@pytest.mark.parametrize("missing", EVERY_MISSING_WITH_FORMATS)
def test_every_hint_fits_in_80_columns(request: pytest.FixtureRequest, missing: tuple[str, ...]) -> None:
    use(request, missing)
    hints = [
        choice.description for key in ALGORITHMS for choice in (algorithm_choice(key), explain_choice(key))
    ]
    hints.append(own_file_hint())
    assert {hint: len(hint) for hint in hints if len(f"  Description: {hint}") > 80} == {}


@pytest.mark.parametrize("missing", EVERY_MISSING)
def test_every_answered_line_fits_in_80_columns(
    request: pytest.FixtureRequest, missing: tuple[str, ...]
) -> None:
    use(request, missing)
    lines = [
        *(f"? {hide_form.ALGORITHM_QUESTION} {algorithm_choice(key).title}" for key in ALGORITHMS),
        *(f"? {explain_form.ALGORITHM_QUESTION} {explain_choice(key).title}" for key in ALGORITHMS),
        *(f"? {reveal_form.UNDETECTED_QUESTION} {algorithm_choice(key).title}" for key in PASSPHRASE_ONLY),
    ]
    assert {line: len(line) for line in lines if len(line) > 80} == {}


@pytest.mark.needs_formats
def test_every_audio_format_is_offered_with_the_library() -> None:
    assert own_file_hint() == "A WAV, FLAC, AIFF, or MP3 file. An MP3 file gives a WAV copy."


@pytest.mark.usefixtures("no_soundfile")
def test_other_formats_need_the_library_without_it() -> None:
    assert own_file_hint() == "Needs [formats] for FLAC, AIFF, and MP3. WAV works without it."


def test_offering_files_does_not_import_soundfile() -> None:
    script = (
        "import sys\n"
        "from audiosteg.cli.guided import hide_form\n"
        "from audiosteg.cli.guided.labels import own_file_hint\n"
        "own_file_hint()\n"
        "assert 'soundfile' not in sys.modules and 'numpy' not in sys.modules, sorted(sys.modules)\n"
    )
    subprocess.run([sys.executable, "-c", script], check=True)
