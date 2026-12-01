"""Tests for audiosteg/core/signal_algorithm.py."""

import sys
from types import ModuleType
from typing import Any

import pytest

from audiosteg.algorithms.echo import ECHO
from audiosteg.algorithms.lsb import LSB
from audiosteg.core.signal_algorithm import SignalAlgorithm, check_library, decide_bits, has_numpy, load_numpy
from audiosteg.errors import MissingLibraryError


def test_numpy_that_is_missing_is_explained(no_numpy: None) -> None:
    with pytest.raises(MissingLibraryError, match=r'pip install "\.\[signal\]"') as caught:
        load_numpy()
    assert caught.value.__notes__ == ["Without it, the other algorithms can be used."]
    assert not has_numpy()
    with pytest.raises(MissingLibraryError):
        check_library(ECHO)
    check_library(LSB)


def test_numpy_that_is_broken_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def find_spec(self, name: str, path: Any, target: ModuleType | None = None) -> None:
            if name == "numpy":
                raise ImportError("DLL load failed")

    monkeypatch.delitem(sys.modules, "numpy", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Broken(), *sys.meta_path])
    assert not has_numpy()


@pytest.mark.needs_signal
def test_numpy_that_is_there_is_used() -> None:
    assert load_numpy().__name__ == "numpy"
    assert has_numpy()
    check_library(ECHO)


def test_what_every_algorithm_for_blocks_has_in_common_with_the_others() -> None:
    assert (ECHO.keyed, ECHO.detectable, ECHO.reads_like) == (False, True, None)
    assert (ECHO.bits_per_byte, ECHO.samples_per_group) == (1, ECHO.block_frames)


@pytest.mark.parametrize(
    ("frames", "container"),
    [(0, 0), (42 * 8 * 1024, 0), (43 * 8 * 1024 - 1, 0), (43 * 8 * 1024, 11), (46 * 8 * 1024, 14)],
)
def test_the_frames_that_a_container_needs(frames: int, container: int) -> None:
    assert ECHO.largest_container(frames) == container
    if container:
        assert ECHO.needed_frames(container) == frames


def test_a_description_without_functions_cannot_be_used() -> None:
    with pytest.raises(TypeError, match="abstract"):
        SignalAlgorithm("Test", 1, 0, 0, (1.0,))  # type: ignore[abstract]


@pytest.mark.needs_signal
def test_the_larger_sign_decides_the_bit() -> None:
    import numpy as np

    class Signs(SignalAlgorithm):
        def prepare(self, first_frame: int, frames: int, bits: Any) -> Any:
            return bits

        def make_change(self, sound: Any, shared: Any) -> Any:
            return sound

        def find_signs(self, blocks: Any, first_block: int) -> Any:
            return blocks + first_block

    signs = Signs("Test", 2, 0, 5, (1.0,))
    assert signs.read_bits(np.array([[1.0, 2.0], [2.0, 1.0], [0.0, 0.0], [-2.0, -1.0]])) == [1, 0, 0, 1]
    assert signs.read_bits(np.array([[1.0, 2.0]]), first_block=7) == [1]
    assert signs.read_bits(np.zeros((0, 2))) == []
    assert decide_bits(np.array([[1.0, 2.0], [2.0, 1.0], [0.0, 0.0]]), upside_down=True) == [0, 1, 0]
    assert not signs.reads_a_sign
    assert signs.changed_frames(3) == 11
    assert signs.change(np.array([1.0, -2.0]), np.zeros(0), 0.5).tolist() == [0.5, -1.0]
    assert (signs.prefix_size, signs.stored_size(40), signs.pattern_from_passphrase) == (0, 40, False)
    assert signs.largest_container(46 * 8 * 2, encrypted=True) == signs.largest_container(46 * 8 * 2) == 14
    assert signs.needed_frames(14, encrypted=True) == signs.needed_frames(14) == 46 * 8 * 2
    with pytest.raises(TypeError, match="Test has no pattern that a passphrase can decide"):
        signs.with_pattern(b"key")


def test_a_level_is_described_as_a_share_or_in_degrees_for_phase() -> None:
    from audiosteg.algorithms.phase import PHASE

    assert ECHO.describe_level(0.3) == "30%"
    assert PHASE.describe_level(30.0) == "30 degrees"


def test_only_the_algorithms_for_blocks_have_an_mp3_ladder() -> None:
    from audiosteg.algorithms.phase import PHASE
    from audiosteg.algorithms.spread_spectrum import SPREAD_SPECTRUM

    assert ECHO.mp3_levels == (0.3, 0.4, 0.5) and ECHO.mp3_lowest_bitrate == 96
    assert SPREAD_SPECTRUM.mp3_levels == SPREAD_SPECTRUM.levels and SPREAD_SPECTRUM.mp3_lowest_bitrate == 96
    assert PHASE.mp3_levels == PHASE.levels and PHASE.mp3_lowest_bitrate == 64
