"""Show how a character is hidden as faint patterns or turned phases."""

from collections.abc import Callable
from typing import Any

from audiosteg.algorithms.phase import PhaseCoding
from audiosteg.algorithms.spread_spectrum import PREFIX_BLOCKS, SpreadSpectrum
from audiosteg.analysis.signal_walkthrough import SHIFTS, ScoredBlock, SignalWalkthrough
from audiosteg.cli.commands.hide import LONG_SAMPLE_WORD
from audiosteg.cli.echo_view import ALL_RIGHT, show_place
from audiosteg.cli.explain_view import (
    letter_kept,
    show_character,
    show_letter,
    show_sentences,
    show_step,
    show_steps,
)
from audiosteg.cli.views import View, clean_for_json, count_word, describe, format_gain
from audiosteg.cli.waveform_view import blocks_for, draw_waveform
from audiosteg.core.signal_algorithm import SignalAlgorithm

PICTURE_SCALE = 1000
SOME_WRONG = (
    "Some bits were read wrong, which happens with sounds that are hard for this algorithm. "
    "In a whole message, error correction repairs some wrong bits, and hide refuses a sound with too many."
)
WAYS_UP = ("upside down", "as it is")
CHIPS = (
    "A chip pattern is a list of +1 and -1, one for each frame. It sounds like soft noise, "
    "and every block has its own."
)
UPSIDE_DOWN = "The pattern as it is means 1. Turned upside down, every +1 becoming -1, it means 0."
PUBLIC = (
    "Without a passphrase, the patterns come from a public seed, so anyone with this tool can find them. "
    "With -p, they come from your passphrase and a random salt."
)
SALT_SHOWS = (
    f"The salt itself is hidden first, in the public patterns of the first {PREFIX_BLOCKS} blocks. "
    "Someone who analyses the file can see that these blocks carry something, and roughly how strongly, "
    "and where the changes stop shows how long the message is. This tool does not report it, and nothing "
    "can be read without the passphrase. Comparing with the original file shows every change."
)
CORRELATION = (
    "To find a pattern, multiply the block by it, frame by frame, and add everything up. "
    "This is called a correlation."
)
TINY_CORRELATION = (
    "Tiny example: +1 -1 +1 -1 against itself gives 1 + 1 + 1 + 1 = 4. Against -1 +1 -1 +1, "
    "its upside-down copy, it gives -4. Against noise it gives about 0."
)
FLATTEN = (
    "First every pitch of the block is made equally loud (its spectrum is flattened), "
    "so that the loud notes of the tune do not drown the faint pattern."
)
ONLY_IN_PLACE = (
    "It matches most where it was added. Moved by even one frame, it matches only by chance, "
    "about as much as noise does."
)
WAVES = (
    "A sound is a sum of waves of different pitches. Each wave has a size, how loud it is, "
    "and a phase: where in its swing it starts, like the hand of a clock."
)
TINY_PHASE = (
    "Tiny example, a wave of 4 frames: 0, 1, 0, -1 starts in the middle and goes up. "
    "A quarter turn later it is 1, 0, -1, 0: just as loud, but it starts at its top."
)
TINY_SUMS = ("+1 -1 +1 -1", "1 + 1 + 1 + 1 = 4", "-1 +1 -1 +1")
TINY_WAVES = ("0, 1, 0, -1", "1, 0, -1, 0")
TARGETS = (
    "Each pitch gets a target: its phase pointing a quarter turn forwards for 1, or backwards for 0. "
    "Half of the pitches swap forwards and backwards, by a fixed list: if every pitch pointed the same "
    "way, they would add up to a click at the start of each block."
)
NO_PHASE = (
    "These blocks are silent at these pitches, so there is no phase to turn: phase cannot carry bits "
    "here. Try a file with sound (--file)."
)
NOTHING_READ = "Nothing could be hidden, so nothing is read."
FADE = (
    "The change fades in and out over {frames} frames at each end of a block, "
    "so the blocks join without clicks."
)
CLOSE_ENOUGH = (
    "A phase that is already within {degrees:.0f}° of its target stays as it is. Any other phase is "
    "turned until it is {degrees:.0f}° from its target, so one that points far away turns by more "
    "than {degrees:.0f}°, up to {largest:.0f}°."
)
SIZES = "Mostly the phases change: the sizes stay, except where the fades below change them somewhat."
PHASE_SCORE = (
    "For each pitch: how far its phase points the way of 1, from -1 (backwards) to +1 (forwards). "
    "The average decides: above 0 means 1."
)


def describe_scores(block: ScoredBlock) -> str:
    """Describe in one line what is read from a block."""
    verdict = "right" if block.read_bit == block.hidden_bit else "wrong"
    return (
        f"  {block.number}. before: {block.score_before:6.3f}   after: {block.score_after:6.3f}"
        f"   read {block.read_bit}, {verdict}"
    )


def quieter(walkthrough: SignalWalkthrough) -> list[str]:
    """Return a sentence about a sound that was made quieter, if it was."""
    if walkthrough.gain < 1:
        return [f"The result was too loud, so everything was made quieter ({format_gain(walkthrough.gain)})."]
    return []


def show_bits_read(view: View, walkthrough: SignalWalkthrough, title: str) -> None:
    """Show the score of every block and the character that is read."""
    view.out.prose(title)
    for block in walkthrough.blocks:
        view.out.line(describe_scores(block))
    right, total = walkthrough.right_bits, len(walkthrough.blocks)
    letter = walkthrough.read_back
    result = f", which gives {show_letter(letter).removesuffix(',')}" if letter is not None else ""
    kept = letter_kept(letter) if letter is not None else ()
    view.out.prose(f"{right} of {count_word(total, 'bit')} read right{result}.", kept)
    view.out.prose(ALL_RIGHT if right == total else SOME_WRONG)


def show_patterns(view: View, walkthrough: SignalWalkthrough) -> None:
    """Show the chip pattern and which way up each block gets it."""
    chips = " ".join("+" if chip > 0 else "-" for chip in walkthrough.chips)
    show_step(
        view,
        "Step 3: add a chip pattern to each block",
        CHIPS,
        f"Block 1 starts with: {chips} ...",
        UPSIDE_DOWN,
        *[
            f"  {block.number}. hide {block.hidden_bit}: the pattern {WAYS_UP[block.hidden_bit]}"
            for block in walkthrough.blocks
        ],
        f"The pattern is {walkthrough.level:.0%} as loud as its block, and never smaller than 1 step "
        "of a sample.",
        *quieter(walkthrough),
        PUBLIC,
        SALT_SHOWS,
        keep=(chips,),
    )


def show_matches(view: View, walkthrough: SignalWalkthrough) -> None:
    """Draw how much the clearest block matches its pattern at each shift."""
    view.out.prose(
        f"How much block {walkthrough.picture_block} matches its pattern, moved by "
        f"{SHIFTS[0]} to {SHIFTS[-1]} frames:"
    )
    peaks = [round(height * PICTURE_SCALE) for height in walkthrough.picture]
    top = max(peaks, default=0)
    for line in draw_waveform(peaks, top, blocks_for(view.out.stream, view.out.drawn)):
        view.out.line(f"  |{line}")
    view.out.line(f"   {'':<{SHIFTS.index(0)}}^0")
    view.out.prose(ONLY_IN_PLACE)


def show_correlation(view: View, walkthrough: SignalWalkthrough) -> None:
    """Show how the patterns are found again."""
    show_step(view, "Step 4: look for the patterns", CORRELATION, TINY_CORRELATION, FLATTEN, keep=TINY_SUMS)
    show_matches(view, walkthrough)
    show_bits_read(
        view, walkthrough, "The sign of the match decides the bit, from -1 to +1: above 0 means 1."
    )


def show_phase_idea(view: View) -> None:
    """Explain what a phase is."""
    show_step(view, "Step 3: what a phase is", WAVES, TINY_PHASE, keep=TINY_WAVES)


def show_turns(view: View, walkthrough: SignalWalkthrough, algorithm: PhaseCoding) -> None:
    """Show how far the phases of each block were turned."""
    rate = walkthrough.format.frame_rate
    lowest = algorithm.first_bin * rate / algorithm.block_frames
    highest = (algorithm.first_bin + algorithm.bins - 1) * rate / algorithm.block_frames
    uses = f"Each block uses {algorithm.bins} pitches, from {lowest:,.0f} Hz to {highest:,.0f} Hz here."
    if not walkthrough.carried:
        show_step(view, "Step 4: turn the phases of each block", uses, NO_PHASE)
        return
    distance = 90 - walkthrough.level
    show_step(
        view,
        "Step 4: turn the phases of each block",
        uses,
        TARGETS,
        CLOSE_ENOUGH.format(degrees=distance, largest=180 - distance),
        *[
            f"  {block.number}. hide {block.hidden_bit}: {block.turned} of {algorithm.bins} phases turned"
            + (f", by up to {block.largest_turn:.0f}°" if block.turned else "")
            for block in walkthrough.blocks
        ],
        SIZES,
        FADE.format(frames=algorithm.fade_frames),
        *quieter(walkthrough),
    )


def show_phase_reading(view: View, walkthrough: SignalWalkthrough) -> None:
    """Show how the phases are read."""
    if not walkthrough.carried:
        show_step(view, "Step 5: read the phases", NOTHING_READ)
        return
    show_step(view, "Step 5: read the phases", PHASE_SCORE)
    show_bits_read(view, walkthrough, "The average of every block, before and after:")


def show_advice(view: View, key: str, algorithm: SignalAlgorithm) -> None:
    """Show the strengths, the weaknesses, and commands to try."""
    show_sentences(view, algorithm)
    passphrase = (
        [f'  audiosteg hide {LONG_SAMPLE_WORD} -m "Hello" -a {key} -p']
        if algorithm.pattern_from_passphrase
        else []
    )
    show_step(
        view,
        "Try it",
        f'  audiosteg hide {LONG_SAMPLE_WORD} -m "Hello" -a {key}',
        *passphrase,
        f"  audiosteg compare {LONG_SAMPLE_WORD} {LONG_SAMPLE_WORD}.stego.wav --details",
    )


def block_fields(block: ScoredBlock, algorithm: SignalAlgorithm) -> dict[str, Any]:
    """Return the JSON fields of one block."""
    fields: dict[str, Any] = {
        "block": block.number,
        "hidden_bit": block.hidden_bit,
        "score_before": block.score_before,
        "score_after": block.score_after,
        "read_bit": block.read_bit,
    }
    if isinstance(algorithm, PhaseCoding):
        fields |= {"turned": block.turned, "largest_turn": block.largest_turn}
    return fields


def walkthrough_fields(
    key: str, path: str, walkthrough: SignalWalkthrough, algorithm: SignalAlgorithm
) -> dict[str, Any]:
    """Return the JSON fields of a walkthrough. Those that only other algorithms have are empty."""
    fields: dict[str, Any] = {
        **describe({key: algorithm})[0],
        "letter": walkthrough.letter,
        "utf_8": walkthrough.data.hex(),
        "file": clean_for_json(path),
        "first_frame": walkthrough.first_frame,
        "silent": walkthrough.silent,
        "how": algorithm.how,
        "demo_seed": None,
        "samples": [],
        "groups": [],
        "read_back": walkthrough.read_back,
        "largest_possible_change": None,
        "strengths": list(algorithm.strengths),
        "weaknesses": list(algorithm.weaknesses),
        "level": walkthrough.level,
        "gain": walkthrough.gain,
        "blocks": [block_fields(block, algorithm) for block in walkthrough.blocks],
    }
    if isinstance(algorithm, SpreadSpectrum):
        fields |= {"chips": list(walkthrough.chips), "matches": list(walkthrough.picture)}
    if isinstance(algorithm, PhaseCoding):
        fields |= {"bins": [algorithm.first_bin, algorithm.first_bin + algorithm.bins - 1]}
    return fields


def show_signal_walkthrough(
    view: View,
    key: str,
    path: str,
    walkthrough: SignalWalkthrough,
    algorithm: SpreadSpectrum | PhaseCoding,
    pause: Callable[[], None] | None,
) -> None:
    """Show every step, with a pause between them if that is wanted."""
    if view.as_json:
        view.show_json("explain", True, walkthrough_fields(key, path, walkthrough, algorithm))
        return
    steps: list[Callable[[], None]] = [
        lambda: show_character(view, walkthrough.letter, walkthrough.data),
        lambda: show_place(view, path, walkthrough, algorithm),
    ]
    if isinstance(algorithm, SpreadSpectrum):
        steps += [lambda: show_patterns(view, walkthrough), lambda: show_correlation(view, walkthrough)]
    else:
        steps += [
            lambda: show_phase_idea(view),
            lambda: show_turns(view, walkthrough, algorithm),
            lambda: show_phase_reading(view, walkthrough),
        ]
    steps.append(lambda: show_advice(view, key, algorithm))
    show_steps(view, algorithm, steps, pause)
