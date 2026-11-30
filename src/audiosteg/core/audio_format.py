"""Tell audio formats apart by their first bytes, and choose the format of a new file by its name."""

import os
from dataclasses import dataclass
from importlib.util import find_spec

from audiosteg.errors import UnsupportedFormatError

ID3_HEADER_SIZE = 10
ID3_FOOTER_FLAG = 0x10
SNIFF_BYTES = 12
MAX_BYTES_PER_SECOND = 2**32 - 1
FLAC_MAX_WIDTH = 3
FLAC_MAX_CHANNELS = 8
FLAC_MAX_RATE = 655_350
AIFF_MAX_CHANNELS = 32_767
AIFF_MAX_RATE = 2**30 - 1
MP3_MAX_CHANNELS = 2
MP3_RATES = (8_000, 11_025, 12_000, 16_000, 22_050, 24_000, 32_000, 44_100, 48_000)
MP3_ALGORITHMS = ("phase", "spread_spectrum", "echo")


@dataclass(frozen=True)
class AudioFormat:
    """
    One kind of audio file.

    :param name: The name that people know, such as FLAC
    :param extensions: The usual ends of file names, the first one for new files
    :param lossless: Whether every sample is kept exactly, so that a message survives
    """

    name: str
    extensions: tuple[str, ...]
    lossless: bool = True


WAV = AudioFormat("WAV", (".wav",))
FLAC = AudioFormat("FLAC", (".flac",))
AIFF = AudioFormat("AIFF", (".aiff", ".aif", ".aifc"))
AIFF_C = AudioFormat("AIFF-C", AIFF.extensions)
MP3 = AudioFormat("MP3", (".mp3",), lossless=False)
WRITABLE = (WAV, FLAC, AIFF)
KNOWN_EXTENSIONS = tuple(ending for known in (*WRITABLE, MP3) for ending in known.extensions)
LOSSY_EXTENSIONS = (".mp3", ".mp2", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma")

MP3_OUTPUT = (
    "A message hidden with an lsb algorithm cannot be saved as MP3. The lsb algorithms hide bits in the "
    "tiniest details of the samples, and MP3 makes files small by throwing away exactly those details."
)
MP3_ADVICE = (
    "Choose an output name that ends in .wav, .flac, or .aiff, or hide with phase, spread_spectrum, "
    "or echo, which can be saved as MP3."
)
NEUTRAL_MP3_ADVICE = (
    "Only hide saves MP3 files: with phase, spread_spectrum, or echo, after it checks that the message "
    "survives."
)
LOSSY_OUTPUT = (
    "A hidden message cannot be saved as {extension}. That format is lossy: it makes files small by "
    "throwing away tiny details that ears do not notice, and that can damage or wipe out the message."
)
NEUTRAL_LOSSY_OUTPUT = (
    "This file cannot be saved as {name}. That format makes files small by throwing away the tiny details "
    "that ears do not notice, so the sound would not be saved exactly."
)
OTHER_FORMATS = {
    b"OggS": "an Ogg file (such as Vorbis or Opus)",
    b"caff": "a CAF file",
    b"RF64": "an RF64 file (a WAV file for very large sounds)",
    b"BW64": "an RF64 file (a WAV file for very large sounds)",
    b"RIFF": "a RIFF file that is not a WAV file, such as an AVI video",
    b"RIFX": "a big-endian RIFF file",
    b"0&\xb2u": "a WMA file",
    b".snd": "an AU file",
    b"wvpk": "a WavPack file",
    b"MAC ": "a Monkey's Audio file",
}
SUPPORTED = "a WAV, FLAC, AIFF, or MP3 file"
LOSSLESS_ADVICE = (
    "Choose an output name that ends in .wav, .flac, or .aiff. "
    "They keep every sample, and the message, exactly."
)
NEUTRAL_LOSSLESS_ADVICE = (
    "Choose an output name that ends in .wav, .flac, or .aiff. They keep every sample exactly."
)
WAV_ONLY_ADVICE = (
    "Choose an output name that ends in .wav. "
    'FLAC and AIFF need an optional library: pip install ".[formats]"'
)


def has_soundfile() -> bool:
    """Say whether soundfile, which FLAC, AIFF, and MP3 files need, is installed, without importing it."""
    return find_spec("soundfile") is not None


def is_mp3_frame(head: bytes) -> bool:
    """Say whether bytes start with the header of an MPEG audio frame."""
    if len(head) < 4 or head[0] != 0xFF or head[1] & 0xE0 != 0xE0:
        return False
    version, layer = (head[1] >> 3) & 3, (head[1] >> 1) & 3
    bitrate, rate = head[2] >> 4, (head[2] >> 2) & 3
    return version != 1 and layer != 0 and bitrate != 15 and rate != 3


def id3_size(head: bytes) -> int:
    """Return the size of an ID3 tag at the start of a file, or 0 if there is none."""
    if len(head) < ID3_HEADER_SIZE or head[:3] != b"ID3" or any(byte & 0x80 for byte in head[6:10]):
        return 0
    size = 0
    for byte in head[6:10]:
        size = size << 7 | byte
    footer = ID3_HEADER_SIZE if head[5] & ID3_FOOTER_FLAG else 0
    return ID3_HEADER_SIZE + size + footer


def format_of_bytes(head: bytes) -> AudioFormat | None:
    """Return the format that the first bytes of a file belong to, or None for a format that is not known."""
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return WAV
    if head[:4] == b"fLaC":
        return FLAC
    if head[:4] == b"FORM" and head[8:12] == b"AIFF":
        return AIFF
    if head[:4] == b"FORM" and head[8:12] == b"AIFC":
        return AIFF_C
    return MP3 if is_mp3_frame(head) else None


def describe_unknown(head: bytes) -> str:
    """Say in a sentence what a file that is not supported is, if its first bytes tell."""
    kind = "an MP4 or M4A file" if head[4:8] == b"ftyp" else OTHER_FORMATS.get(head[:4])
    if kind is None:
        return f"The input is not {SUPPORTED}."
    return f"The input is {kind}, which is not supported. Use {SUPPORTED}."


def detect_format(path: str) -> AudioFormat:
    """
    Return the format of a file by its content, not its name, and refuse a file of no supported format.

    A tag at the start, as many MP3 files have, is skipped. Only MP3 or FLAC audio may follow it.
    """
    with open(path, "rb") as source:
        head = source.read(SNIFF_BYTES)
        skipped = id3_size(head)
        if skipped:
            source.seek(skipped)
            head = source.read(SNIFF_BYTES)
    found = format_of_bytes(head)
    if skipped and found in (WAV, AIFF, AIFF_C):
        raise UnsupportedFormatError(
            f"The file starts with a tag (ID3), as MP3 files do, but then holds a {found.name} file. "
            f"Such files are not supported. Remove the tag, or save the {found.name} file again."
        )
    if skipped and found is None:
        return MP3
    if not head:
        raise UnsupportedFormatError("The input file is empty.")
    if found is None and head.startswith(b"RIFF") and len(head) < SNIFF_BYTES:
        return WAV
    if found is None:
        raise UnsupportedFormatError(describe_unknown(head))
    return found


def output_format(path: str, holds_message: bool = True, mp3: bool = False) -> AudioFormat:
    """
    Return the format of a new file by the end of its name. Names without a known end get WAV.

    :param holds_message: Whether the file is a copy with a hidden message, which the refusal of a lossy
        format explains, or another sound, such as a difference
    :param mp3: Whether an MP3 file may be saved, because the message is hidden in a way that survives it
    """
    name = os.path.basename(path)
    if name != name.rstrip():
        raise UnsupportedFormatError(f"The output name ends with a space, which is easy to miss: {name!r}.")
    extension = os.path.splitext(name)[1].lower() or name.lower()
    if name.lower() == extension and extension in (*LOSSY_EXTENSIONS, *KNOWN_EXTENSIONS):
        raise UnsupportedFormatError(
            f"The output name is only an ending: {name}. Put a name in front of it, such as song{extension}."
        )
    if extension == ".mp3" and mp3:
        return MP3
    if extension in LOSSY_EXTENSIONS:
        if not holds_message:
            shown = "MP3" if extension == ".mp3" else extension
            refusal = UnsupportedFormatError(NEUTRAL_LOSSY_OUTPUT.format(name=shown))
        elif extension == ".mp3":
            refusal = UnsupportedFormatError(MP3_OUTPUT)
        else:
            refusal = UnsupportedFormatError(LOSSY_OUTPUT.format(extension=extension))
        lossless = LOSSLESS_ADVICE if holds_message else NEUTRAL_LOSSLESS_ADVICE
        if extension == ".mp3" and has_soundfile():
            lossless = MP3_ADVICE if holds_message else f"{lossless} {NEUTRAL_MP3_ADVICE}"
        refusal.add_note(lossless if has_soundfile() else WAV_ONLY_ADVICE)
        raise refusal
    return next((known for known in WRITABLE if extension in known.extensions), WAV)


def check_sound(name: str, channels: int, sample_width: int, frame_rate: int) -> None:
    """Refuse a channel count or sample rate that no file of this kind can hold or play."""
    if channels < 1:
        raise UnsupportedFormatError(f"The {name} file has no channels.")
    if frame_rate < 1:
        raise UnsupportedFormatError(f"The {name} file has an invalid sample rate.")
    if channels * sample_width * frame_rate > MAX_BYTES_PER_SECOND:
        raise UnsupportedFormatError(f"The {name} file has too high a sample rate.")


def refuse_output(problem: str, advice: str) -> None:
    """Refuse an output format, and say which formats to use instead."""
    refusal = UnsupportedFormatError(problem)
    refusal.add_note(advice)
    raise refusal


def check_writable(
    audio_format: AudioFormat, sample_width: int, channels: int = 1, frame_rate: int = 1
) -> None:
    """Refuse samples that a format cannot hold exactly, before anything is written."""
    if audio_format == FLAC:
        if sample_width > FLAC_MAX_WIDTH:
            refuse_output(
                f"FLAC files hold at most 24 bits per sample, and this audio has {8 * sample_width}.",
                "Choose an output name that ends in .wav or .aiff.",
            )
        if channels > FLAC_MAX_CHANNELS:
            refuse_output(
                f"FLAC files hold at most {FLAC_MAX_CHANNELS} channels, and this audio has {channels:,}.",
                "Choose an output name that ends in .wav or .aiff.",
            )
        if frame_rate > FLAC_MAX_RATE:
            refuse_output(
                f"FLAC files hold sample rates up to {FLAC_MAX_RATE:,} Hz, "
                f"and this audio has {frame_rate:,} Hz.",
                "Choose an output name that ends in .wav or .aiff.",
            )
    if audio_format == MP3 and channels > MP3_MAX_CHANNELS:
        refuse_output(
            f"MP3 files hold at most {MP3_MAX_CHANNELS} channels, and this audio has {channels:,}.",
            LOSSLESS_ADVICE,
        )
    if audio_format == MP3 and frame_rate not in MP3_RATES:
        rates = ", ".join(f"{rate:,}" for rate in MP3_RATES[:-1])
        refuse_output(
            f"MP3 files hold only the sample rates {rates}, and {MP3_RATES[-1]:,} Hz. "
            f"This audio has {frame_rate:,} Hz.",
            LOSSLESS_ADVICE,
        )
    if audio_format == AIFF and channels > AIFF_MAX_CHANNELS:
        refuse_output(
            f"AIFF files hold at most {AIFF_MAX_CHANNELS:,} channels, and this audio has {channels:,}.",
            "Choose an output name that ends in .wav.",
        )
    if audio_format == AIFF and frame_rate > AIFF_MAX_RATE:
        refuse_output(
            f"AIFF files hold sample rates up to {AIFF_MAX_RATE:,} Hz, and this audio has {frame_rate:,} Hz.",
            "Choose an output name that ends in .wav.",
        )


def keeps_format(audio_format: AudioFormat) -> AudioFormat:
    """Return the format in which a copy keeps every sample of a file of this format."""
    if audio_format == AIFF_C:
        return AIFF
    return audio_format if audio_format.lossless else WAV


def copy_name(input_path: str, audio_format: AudioFormat, tag: str, mp3: bool = False) -> str:
    """
    Return the name of a copy, such as song.stego.flac for song.flac with the tag stego.

    The copy keeps the format of a lossless file. Other files get a WAV copy.

    :param mp3: Whether an MP3 file gets an MP3 copy
    """
    name = os.path.basename(input_path)
    stem, extension = os.path.splitext(name)
    kept = MP3 if mp3 and audio_format == MP3 else keeps_format(audio_format)
    if extension.lower() in kept.extensions:
        return f"{stem}.{tag}{extension.lower()}"
    if extension.lower() in (*audio_format.extensions, *WAV.extensions):
        name = stem
    return f"{name}.{tag}{kept.extensions[0]}"


def describe_name(path: str, audio_format: AudioFormat) -> str | None:
    """Say when the name of a file ends like another format, or return None."""
    extension = os.path.splitext(path)[1].lower()
    known = {ending for other in (*WRITABLE, MP3) for ending in other.extensions}
    if extension in known and extension not in audio_format.extensions:
        return f"the name ends in {extension}"
    return None
