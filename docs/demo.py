"""
Record the demo in the README: docs/demo.cast (asciicast v2) and docs/demo.gif.

Every command really runs, in a terminal of its own, in an empty temporary folder. Only the typing is
simulated. Recording needs a POSIX system; drawing the GIF works anywhere. From the project folder:

    uv run --no-project --with-editable . --with pyte==0.8.2 --with pillow==13.0.0 python docs/demo.py

To draw the GIF again from the committed cast, without running anything, add --from_cast. The font is
the first monospaced one found on the computer, or --font FILE.
"""

import argparse
import contextlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CAST, GIF = HERE / "demo.cast", HERE / "demo.gif"
WIDTH, HEIGHT = 100, 28
PROMPT = "\x1b[1;32m$\x1b[0m "
TYPING, AFTER_TYPING, AFTER_OUTPUT, AT_THE_END = 0.04, 0.5, 2.5, 4.0
FASTEST_FRAME = 0.08
OATH = "I solemnly swear that I am up to no good."
COMMANDS = [
    f'audiosteg hide sample -m "{OATH}" -o map.wav',
    "audiosteg reveal map.wav",
    "audiosteg compare sample map.wav",
    "audiosteg explain lsb --letter M",
]
ENVIRONMENT = {"TERM": "xterm-256color", "COLORTERM": "truecolor"}
FONTS = (
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
)
FONT_SIZE, PADDING = 15, 14
BACKGROUND, FOREGROUND = "#1d1f21", "#d0d0d0"
COLOURS = {
    "black": "#3b3f45",
    "red": "#e06c75",
    "green": "#98c379",
    "brown": "#e5c07b",
    "yellow": "#e5c07b",
    "blue": "#61afef",
    "magenta": "#c678dd",
    "cyan": "#56b6c2",
    "white": "#d0d0d0",
}


def run_in_terminal(command: str, folder: Path) -> str:
    """Run one audiosteg command in a new terminal of the demo's size and return what it showed."""
    import fcntl
    import pty
    import select
    import struct
    import termios

    program = [sys.executable, "-m", "audiosteg", *shlex.split(command)[1:]]
    leader, follower = pty.openpty()
    fcntl.ioctl(follower, termios.TIOCSWINSZ, struct.pack("HHHH", HEIGHT, WIDTH, 0, 0))
    unwanted = ("NO_COLOR", "FORCE_COLOR", "COLUMNS", "LINES")
    environment = {name: value for name, value in os.environ.items() if name not in unwanted}
    process = subprocess.Popen(
        program,
        stdin=follower,
        stdout=follower,
        stderr=follower,
        cwd=folder,
        env={**environment, **ENVIRONMENT},
    )
    os.close(follower)
    shown = bytearray()
    while True:
        ready, _, _ = select.select([leader], [], [], 0.1)
        chunk = b""
        if ready:
            with contextlib.suppress(OSError):
                chunk = os.read(leader, 65536)
            shown += chunk
        if not chunk and process.poll() is not None:
            break
    os.close(leader)
    if process.wait() != 0:
        raise SystemExit(f"{command} failed:\n{shown.decode('utf-8', 'replace')}")
    return shown.decode("utf-8")


def record() -> list[tuple[float, str]]:
    """Return the events of the cast: the prompt, typed commands, and their output."""
    events: list[tuple[float, str]] = []
    time = 0.5
    with tempfile.TemporaryDirectory() as folder:
        for command in COMMANDS:
            events.append((round(time, 3), PROMPT))
            for character in command:
                time += TYPING
                events.append((round(time, 3), character))
            time += AFTER_TYPING
            events.append((round(time, 3), "\r\n"))
            time += 0.1
            events.append((round(time, 3), run_in_terminal(command, Path(folder))))
            time += AFTER_OUTPUT
    events.append((round(time, 3), PROMPT))
    return events


def write_cast(events: list[tuple[float, str]]) -> None:
    """Write the events as an asciicast v2 file."""
    header = {"version": 2, "width": WIDTH, "height": HEIGHT, "env": {"TERM": ENVIRONMENT["TERM"]}}
    lines = [json.dumps(header), *(json.dumps([time, "o", text]) for time, text in events)]
    CAST.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def read_cast() -> list[tuple[float, str]]:
    """Read the events of the committed cast."""
    lines = CAST.read_text(encoding="utf-8").splitlines()[1:]
    return [(time, text) for time, _, text in map(json.loads, lines)]


def colour(name: str) -> str:
    """Return the colour of a pyte cell as #rrggbb."""
    if name == "default":
        return FOREGROUND
    if len(name) == 6 and all(digit in "0123456789abcdefABCDEF" for digit in name):
        return f"#{name}"
    return COLOURS.get(name.removeprefix("bright"), FOREGROUND)


def find_font(path: str | None) -> Any:
    """Return a monospaced font."""
    from PIL import ImageFont

    for candidate in [path] if path else FONTS:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, FONT_SIZE)
    raise SystemExit("No monospaced font was found. Name one with --font FILE.")


def draw(screen: Any, font: Any, cell: tuple[int, int]) -> Any:
    """Draw the screen of the terminal as a picture."""
    from PIL import Image, ImageDraw

    width, height = cell
    picture = Image.new("RGB", (WIDTH * width + 2 * PADDING, HEIGHT * height + 2 * PADDING), BACKGROUND)
    pen = ImageDraw.Draw(picture)
    for row in range(HEIGHT):
        line = screen.buffer[row]
        for column in range(WIDTH):
            character = line[column]
            fg, bg = colour(character.fg), character.bg
            if character.reverse:
                fg, bg = (BACKGROUND if bg == "default" else colour(bg)), character.fg
            x, y = PADDING + column * width, PADDING + row * height
            if bg != "default":
                pen.rectangle((x, y, x + width - 1, y + height - 1), fill=colour(bg))
            if character.data.strip():
                pen.text((x, y), character.data, font=font, fill=fg)
    return picture


def make_gif(events: list[tuple[float, str]], font_path: str | None) -> None:
    """Play the events in a terminal emulator and save a frame whenever enough time has passed."""
    import pyte

    font = find_font(font_path)
    cell = (round(font.getlength("M")), round(FONT_SIZE * 1.3))
    screen = pyte.Screen(WIDTH, HEIGHT)
    stream = pyte.Stream(screen)
    frames: list[Any] = []
    durations: list[float] = []
    shown_at = 0.0
    for number, (time, text) in enumerate(events):
        stream.feed(text)
        following = events[number + 1][0] if number + 1 < len(events) else time + AT_THE_END
        if following - shown_at >= FASTEST_FRAME or number + 1 == len(events):
            frames.append(draw(screen, font, cell))
            durations.append(following - shown_at)
            shown_at = following
    frames[0].save(
        GIF,
        save_all=True,
        append_images=frames[1:],
        duration=[round(seconds * 1000) for seconds in durations],
        loop=0,
        optimize=True,
    )


def main() -> None:
    """Record the demo, or read the committed cast, and draw the GIF."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--from_cast", action="store_true", help="draw docs/demo.gif from docs/demo.cast")
    parser.add_argument("--font", help="a monospaced TrueType font")
    args = parser.parse_args()
    if args.from_cast:
        events = read_cast()
    else:
        events = record()
        write_cast(events)
    make_gif(events, args.font)


if __name__ == "__main__":
    main()
