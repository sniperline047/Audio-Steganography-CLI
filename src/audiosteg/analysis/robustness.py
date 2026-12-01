"""Hide a message with each algorithm, damage the result in each way, and see what can still be read."""

import os
import random
from collections.abc import Callable
from dataclasses import dataclass, replace

from audiosteg.algorithms.detection import encode
from audiosteg.algorithms.lsb_matching import LsbMatching
from audiosteg.algorithms.lsb_parity import LsbParity
from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.analysis.attacks import ATTACKS, DEFAULT_SEED, Spell, damage, parse_spell
from audiosteg.core import signal_file, stego_file
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.audio_format import has_soundfile
from audiosteg.core.header import container_overhead
from audiosteg.core.message_codec import bytes_to_bits, message_to_bytes
from audiosteg.core.protection import protected_size
from audiosteg.core.signal_algorithm import SignalAlgorithm
from audiosteg.core.wav_io import open_audio, read_audio, write_audio
from audiosteg.errors import CapacityError, NoMessageError, StegoError, UnsuitableAudioError

EXACT, DAMAGED, WRONG, NOT_FOUND = "exact", "damaged", "wrong", "not_found"
TABLE_SPELLS = (
    "noise:40dB",
    "noise:20dB",
    "gain:-6dB",
    "gain:+6dB",
    "bits:12",
    "bits:8",
    "resample",
    "resample:48000Hz",
    "cut_start:0.5s",
    "cut_end:0.5s",
    "shift:10ms",
    "low_pass:4000Hz",
    "low_pass:8000Hz",
    "high_pass:200Hz",
    "echo:80ms",
    "reverb:0.4s",
    "invert",
    "dc:1%",
    "mono",
    "mp3:128kbps",
    "mp3:64kbps",
)
NEEDS_FORMATS = ("mp3",)
LOSSLESS = {"flac": ".flac", "aiff": ".aiff"}
TABLE_KEYS = tuple(key for key, algorithm in ALGORITHMS.items() if not algorithm.keyed)
PASSPHRASE_KEYS = ("lsb_keyed", "spread_spectrum")


@dataclass(frozen=True)
class Column:
    """
    One algorithm in the table.

    :param key: The name of the algorithm
    :param keyed: Whether the passphrase hides the message, so that only it finds the message
    :param problem: Why nothing could be hidden, or None
    """

    key: str
    keyed: bool = False
    problem: str | None = None


@dataclass(frozen=True)
class Cell:
    """
    What was read after one attack.

    :param outcome: exact, damaged, wrong (read without an error, but with other text), or not_found
    :param wrong_bits: The share of hidden bits that changed, or None where it cannot be measured
    """

    outcome: str
    wrong_bits: float | None


@dataclass(frozen=True)
class Row:
    """One attack, or a lossless format, and what each algorithm read after it."""

    label: str
    cells: tuple[Cell | None, ...]
    problem: str | None = None


@dataclass(frozen=True)
class SurvivalTable:
    """Every algorithm against every attack, for one sound and one message."""

    cover: str
    message_length: int
    seed: int
    columns: tuple[Column, ...]
    rows: tuple[Row, ...]
    skipped: tuple[str, ...]


def read_upside_down(sound: signal_file.Sound, algorithm: SignalAlgorithm) -> bool:
    """Say whether a reader would read the sound upside down, because only that way finds a header."""
    try:
        found = signal_file.find_header(sound, algorithm)
    except StegoError:
        return False
    return found is not None and found.upside_down


def carrier_bits(
    path: str, algorithm: Algorithm | SignalAlgorithm, container_size: int
) -> tuple[list[int], int]:
    """
    Read the bits where an algorithm keeps a container of this size, without correcting any.

    They are read the way up that a reader would use.

    :return: The bits that were found, and how many there should be
    """
    with open_audio(path) as audio:
        if isinstance(algorithm, SignalAlgorithm):
            size = protected_size(algorithm.stored_size(container_size))
            sound = signal_file.sound_in_file(audio, path)
            upside_down = read_upside_down(sound, algorithm)
            data = signal_file.read_hidden_bytes(sound, algorithm, algorithm.prefix_size, size, upside_down)
        else:
            size = container_size
            data = stego_file.read_hidden_bytes(audio, algorithm, size)
    return list(bytes_to_bits(data)), size * 8


def wrong_share(
    clean: str, damaged: str, algorithm: Algorithm | SignalAlgorithm, container_size: int
) -> float:
    """Return the share of hidden bits that an attack changed. Missing bits count as changed."""
    before, count = carrier_bits(clean, algorithm, container_size)
    after = carrier_bits(damaged, algorithm, container_size)[0]
    changed = sum(old != new for old, new in zip(before, after, strict=False))
    return (changed + count - min(len(after), len(before))) / count


def read_outcome(
    path: str, algorithm: Algorithm | SignalAlgorithm, expected: str, passphrase: str | None = None
) -> str:
    """Say whether a message is read exactly, found damaged, read as other text, or not found."""
    try:
        found = stego_file.decode(path, algorithm, passphrase=passphrase)
    except NoMessageError:
        return NOT_FOUND
    except StegoError:
        return DAMAGED
    return EXACT if found == expected else WRONG


def seeded(algorithm: Algorithm | SignalAlgorithm, seed: int) -> Algorithm | SignalAlgorithm:
    """Return an algorithm that makes its random choices from the seed, so that a table can be repeated."""
    if isinstance(algorithm, (LsbMatching, LsbParity)):
        return replace(algorithm, choose=random.Random(seed).randrange)
    return algorithm


def table_spells(chosen: list[Spell] | None, channels: int) -> list[Spell]:
    """Return the attacks of the table: the chosen ones, or every usual one that fits the sound."""
    if chosen is not None:
        spells = chosen
    else:
        usable = [text for text in TABLE_SPELLS if has_soundfile() or text.split(":")[0] not in NEEDS_FORMATS]
        spells = [parse_spell(text) for text in usable]
    return [spell for spell in spells if channels > 1 or spell.attack is not ATTACKS["mono"]]


def hide_problem(error: StegoError) -> str:
    """Say in a few words why a message could not be hidden."""
    if isinstance(error, CapacityError):
        return "the sound is too short for this message"
    if isinstance(error, UnsuitableAudioError):
        return "this sound cannot carry the message"
    return str(error)


def survival_table(
    cover: str,
    message: str,
    folder: str,
    *,
    keys: tuple[str, ...] = TABLE_KEYS,
    keyed_keys: tuple[str, ...] = PASSPHRASE_KEYS,
    spells: list[Spell] | None = None,
    passphrase: str | None = None,
    seed: int = DEFAULT_SEED,
    progress: Callable[[str], None] | None = None,
) -> SurvivalTable:
    """
    Hide a message in a sound with each algorithm, damage each copy in each way, and read it back.

    :param folder: An empty folder for the copies, which are left there
    :param keys: The algorithms that hide the message without a passphrase
    :param keyed_keys: The algorithms that only find the message with the passphrase
    :param passphrase: The passphrase for those algorithms, or None to leave them out
    """
    audio = read_audio(cover)
    chosen = table_spells(spells, audio.channels)
    lossless = [name for name in LOSSLESS if has_soundfile()] if spells is None else []
    plans = [(key, False) for key in keys]
    if passphrase is not None:
        plans += [(key, True) for key in keyed_keys]
    container_size = container_overhead(False) + len(message_to_bytes(message))
    columns: list[Column] = []
    found: list[list[Cell | None]] = []
    problems: dict[int, str] = {}
    for number, (key, keyed) in enumerate(plans):
        if progress is not None:
            progress(f"Trying {key}{' with the passphrase' if keyed else ''}...")
        algorithm = seeded(ALGORITHMS[key], seed)
        secret = passphrase if keyed else None
        clean = os.path.join(folder, f"{number}.wav")
        try:
            encode(cover, clean, message, algorithm, passphrase=secret)
        except StegoError as error:
            columns.append(Column(key, keyed, hide_problem(error)))
            found.append([None] * (len(chosen) + len(lossless)))
            continue
        columns.append(Column(key, keyed))
        hidden = read_audio(clean)
        cells: list[Cell | None] = []
        for row, spell in enumerate(chosen):
            damaged = os.path.join(folder, f"{number}_{row}.wav")
            try:
                write_audio(clean, damaged, damage(hidden, [spell], seed), overwrite=False)
            except UnsuitableAudioError as error:
                problems[row] = str(error)
                cells.append(None)
                continue
            cells.append(measure(clean, damaged, algorithm, message, secret, container_size))
        for name, extension in LOSSLESS.items():
            if name in lossless:
                copy = os.path.join(folder, f"{number}_{name}{extension}")
                write_audio(clean, copy, hidden, overwrite=False)
                cells.append(measure(clean, copy, algorithm, message, secret, container_size))
        found.append(cells)
    labels = [spell.label for spell in chosen] + [f"{name} (lossless)" for name in lossless]
    rows = tuple(
        Row(label, tuple(cells[index] for cells in found), problems.get(index))
        for index, label in enumerate(labels)
    )
    skipped = tuple(name for name in LOSSLESS if spells is None and name not in lossless)
    if spells is None and not has_soundfile():
        skipped += NEEDS_FORMATS
    return SurvivalTable(cover, len(message_to_bytes(message)), seed, tuple(columns), rows, skipped)


def measure(
    clean: str,
    damaged: str,
    algorithm: Algorithm | SignalAlgorithm,
    message: str,
    passphrase: str | None,
    container_size: int,
) -> Cell:
    """Read a damaged copy, and count its changed bits where the message is in a known place."""
    outcome = read_outcome(damaged, algorithm, message, passphrase)
    if passphrase is not None:
        return Cell(outcome, None)
    return Cell(outcome, wrong_share(clean, damaged, algorithm, container_size))
