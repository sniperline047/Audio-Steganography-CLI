"""What the commands found or did, without any formatting."""

from dataclasses import dataclass, field

from audiosteg.cli.accuracy import AccuracyResult
from audiosteg.core.stego_file import Mp3Check


@dataclass(frozen=True)
class HideResult:
    """
    A message was hidden.

    :param gain: What every sample was multiplied by: 1, or less if the result would be too loud
    :param mp3: How the message was saved in an MP3 file, or None for a lossless file
    """

    input_file: str
    output_file: str
    algorithm: str
    encrypted: bool
    gain: float = 1.0
    mp3: Mp3Check | None = None


@dataclass(frozen=True)
class RevealResult:
    """
    A message was found.

    :param upside_down: Whether it was read from the sound turned upside down
    """

    file: str
    algorithm: str
    encrypted: bool
    message: str = field(repr=False)
    upside_down: bool = False


@dataclass(frozen=True)
class VerifyResult:
    """A message was found and compared with the expected one."""

    revealed: RevealResult
    accuracy: AccuracyResult
