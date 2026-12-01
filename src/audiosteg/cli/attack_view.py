"""Show what survived an attack. The text of a hidden message is never shown here."""

import os
import textwrap
from typing import Any

from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.analysis.attacks import ATTACKS
from audiosteg.analysis.robustness import DAMAGED, EXACT, NOT_FOUND, WRONG, Cell, Column, SurvivalTable
from audiosteg.cli.commands.attack import UNCHECKED, UNKNOWN, AttackResult
from audiosteg.cli.commands.reveal import join_words
from audiosteg.cli.views import UPSIDE_DOWN, View, clean_for_json, display_path
from audiosteg.core.signal_algorithm import SignalAlgorithm

WIDTH = 80
GAP = 2
SHORT = {EXACT: "ok", DAMAGED: "dmg", WRONG: "WRONG", NOT_FOUND: "--"}
STYLES = {EXACT: "green", DAMAGED: "yellow", WRONG: "bold magenta", NOT_FOUND: "red"}
AFTER = {
    EXACT: "read exactly, the same as before",
    DAMAGED: "found, but damaged, so it is not shown",
    WRONG: "read without an error, but the text is different, so it is not shown",
    NOT_FOUND: "not found",
    UNCHECKED: "still found, but not checked without the passphrase",
    UNKNOWN: "unknown: a message of {} can only be found with its passphrase",
}
LEGEND = (
    "ok = read exactly, dmg = found but damaged, -- = not found, WRONG = read without an error but with "
    "other text. The number is the share of hidden bits that changed: about 50% is as good as random."
)
LOSSLESS_WHY = "FLAC and AIFF keep every sample, so every message survives them."


def fit(text: str, indent: str = "") -> list[str]:
    """Split text into lines of at most 80 columns, between words."""
    return textwrap.wrap(text, WIDTH, subsequent_indent=indent, break_long_words=False) or [""]


def format_share(share: float | None) -> str:
    """Return a share of bits as a whole percentage. Only no change is 0%, and only all of them 100%."""
    if share is None:
        return ""
    percent = round(share * 100)
    if share > 0:
        percent = max(percent, 1)
    if share < 1:
        percent = min(percent, 99)
    return f" {percent}%"


def cell_text(cell: Cell | None) -> str:
    """Return a cell as a few characters."""
    return "" if cell is None else f"{SHORT[cell.outcome]}{format_share(cell.wrong_bits)}"


def group_name(column: Column) -> str:
    """Return the title of the group of a column."""
    if column.keyed:
        return "With the passphrase"
    return (
        "Hidden in the sound" if isinstance(ALGORITHMS[column.key], SignalAlgorithm) else "Hidden in samples"
    )


def show_group(view: View, table: SurvivalTable, title: str, indexes: list[int]) -> None:
    """Show the columns of one group, rows of attacks."""
    if not table.rows:
        return
    labels = [row.label for row in table.rows]
    first = max(len(title), *(len(label) for label in labels))
    widths = [
        max(len(table.columns[index].key), *(len(cell_text(row.cells[index])) for row in table.rows))
        for index in indexes
    ]
    header = title.ljust(first) + "".join(
        " " * GAP + table.columns[index].key.ljust(width)
        for index, width in zip(indexes, widths, strict=True)
    )
    view.out.line(header.rstrip(), "bold")
    for row in table.rows:
        spans = [(row.label.ljust(first), "")]
        for index, width in zip(indexes, widths, strict=True):
            cell = row.cells[index]
            style = "" if cell is None else STYLES[cell.outcome]
            padding = " " * (width - len(cell_text(cell))) if index != indexes[-1] else ""
            spans += [(" " * GAP, ""), (cell_text(cell), style), (padding, "")]
        while not spans[-1][0].strip():
            spans.pop()
        spans[-1] = (spans[-1][0].rstrip(), spans[-1][1])
        view.out.spans(*spans)


def article(number: int) -> str:
    """Return a or an, as the number is read aloud: an 8, an 11, an 18, an 80, an 8,000, a 100."""
    digits = str(number)
    leading = digits[: len(digits) % 3 or 3]
    return "an" if leading.startswith("8") or leading in ("11", "18") else "a"


def show_attack_table(view: View, table: SurvivalTable, keyed_note: str | None) -> None:
    """
    Show which messages survived which attacks, and why.

    :param keyed_note: What to say about the algorithms that are left out without a passphrase, or None
    """
    if view.as_json:
        view.show_json("attack", True, table_fields(table))
        return
    name, size = os.path.basename(table.cover), table.message_length
    for line in fit(
        f"What survives each attack: {name}, {article(size)} {size}-byte message, seed {table.seed}."
    ):
        view.out.line(line, "bold")
    for line in fit(LEGEND):
        view.out.line(line)
    groups: dict[str, list[int]] = {}
    for index, column in enumerate(table.columns):
        if column.problem is None:
            groups.setdefault(group_name(column), []).append(index)
    for title, indexes in groups.items():
        view.out.line("")
        show_group(view, table, title, indexes)
    notes = [
        f"{column.key}{' with the passphrase' if column.keyed else ''}: {column.problem}."
        for column in table.columns
        if column.problem is not None
    ]
    notes += [f"{row.label}: {row.problem}" for row in table.rows if row.problem is not None]
    if table.skipped:
        notes.append(f"{join_words(table.skipped)} need [formats], so they are left out.")
    if keyed_note:
        notes.append(keyed_note)
    if notes:
        view.out.line("")
    for text in notes:
        for line in fit(text):
            view.out.line(line)
    show_reasons(view, table)


def show_reasons(view: View, table: SurvivalTable) -> None:
    """Say in one short paragraph per attack why messages survive it or not."""
    if not table.rows:
        return
    reasons: dict[str, str] = {}
    for row in table.rows:
        name = row.label.split(":")[0].split(" ")[0]
        if name in ATTACKS:
            reasons[name] = ATTACKS[name].why
        else:
            reasons["lossless"] = LOSSLESS_WHY
    view.out.line("")
    view.out.line("Why:", "bold")
    for name, reason in reasons.items():
        for line in fit(f"- {name}: {reason}", "  "):
            view.out.line(line)


def table_fields(table: SurvivalTable) -> dict[str, Any]:
    """Return the JSON fields of a table."""
    return {
        "mode": "table",
        "cover": clean_for_json(table.cover),
        "message_length": table.message_length,
        "seed": table.seed,
        "columns": [
            {"algorithm": column.key, "passphrase": column.keyed, "problem": column.problem}
            for column in table.columns
        ],
        "rows": [
            {
                "attack": row.label,
                "problem": row.problem,
                "results": [
                    None if cell is None else {"outcome": cell.outcome, "wrong_bits": cell.wrong_bits}
                    for cell in row.cells
                ],
            }
            for row in table.rows
        ],
        "left_out": list(table.skipped),
    }


def show_attack(view: View, result: AttackResult) -> None:
    """Show where the damaged copy is and what happened to its message."""
    if view.as_json:
        fields = {
            "mode": "file",
            "input": clean_for_json(os.path.abspath(result.input_file)),
            "output": clean_for_json(result.output_file),
            "attacks": list(result.spells),
            "seed": result.seed,
            "algorithm": result.algorithm,
            "encrypted": result.encrypted,
            "outcome": result.outcome,
            "wrong_bits": result.wrong_bits,
            "only_with_passphrase": result.only_with_passphrase,
            "upside_down": result.upside_down,
        }
        view.show_json("attack", True, fields)
        return
    path = display_path(result.output_file)
    rows = [("Output", path), ("Attacks", ", ".join(result.spells)), ("Seed", str(result.seed))]
    if result.outcome is None:
        rows.append(("Message before", "none found"))
    elif result.outcome == UNKNOWN:
        unknown = AFTER[UNKNOWN].format(result.only_with_passphrase)
        rows += [("Message before", unknown), ("Message after", unknown)]
    else:
        protection = "encrypted" if result.encrypted else "not encrypted"
        rows.append(("Message before", f"{result.algorithm}, {protection}"))
        after = AFTER[result.outcome]
        if result.outcome == UNCHECKED and not result.encrypted:
            after = "still found, but it could not be read before the attack either"
        rows.append(("Message after", after))
    if result.wrong_bits is not None:
        rows.append(("Hidden bits changed", format_share(result.wrong_bits).strip()))
    style = "green" if result.outcome == EXACT else "yellow"
    view.out.panel("Damaged copy written", rows, style)
    if result.upside_down:
        view.note(UPSIDE_DOWN)
    if result.keyed_hint:
        for line in fit(result.keyed_hint):
            view.note(line)
    if result.outcome not in (None, UNKNOWN):
        view.note("To try reading it yourself, use reveal on the damaged copy.")
