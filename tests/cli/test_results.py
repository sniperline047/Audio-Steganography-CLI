"""Tests for audiosteg/cli/results.py."""

from audiosteg.cli.results import RevealResult


def test_a_message_is_read_the_right_way_up_unless_said() -> None:
    assert not RevealResult("a.wav", "lsb", False, "map").upside_down
    assert RevealResult("a.wav", "phase", False, "map", upside_down=True).upside_down
