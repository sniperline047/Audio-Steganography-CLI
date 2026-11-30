"""Tell audio formats apart by their first bytes, and choose the format of a new file by its name."""

import os
from dataclasses import dataclass

from audiosteg.errors import UnsupportedFormatError

ID3_HEADER_SIZE = 10
ID3_FOOTER_FLAG = 0x10
SNIFF_BYTES = 12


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
LOSSY_EXTENSIONS = (".mp3", ".mp2", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma")

MP3_OUTPUT = (
    "A hidden message cannot be saved as MP3. MP3 makes files small by throwing away the tiny details "
    "that ears do not notice, and those tiny details are exactly where the message hides."
)
LOSSY_OUTPUT = (
    "A hidden message cannot be saved as {extension}. That format makes files small by throwing away "
    "the tiny details that ears do not notice, and those tiny details are exactly where the message hides."
)
LOSSLESS_ADVICE = "Choose an output name that ends in .wav, .flac, or .aiff. They keep every sample exactly."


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


def detect_format(path: str) -> AudioFormat:
    """
    Return the format of a file by its content, not its name. Unknown files count as WAV.

    A tag at the start, as many MP3 files have, is skipped.
    """
    with open(path, "rb") as source:
        head = source.read(SNIFF_BYTES)
        skipped = id3_size(head)
        if skipped:
            source.seek(skipped)
            head = source.read(SNIFF_BYTES)
    found = format_of_bytes(head)
    if skipped and found is None:
        return MP3
    return WAV if found is None else found


def output_format(path: str) -> AudioFormat:
    """Return the format of a new file by the end of its name. Names without a known end get WAV."""
    extension = os.path.splitext(path)[1].lower()
    if extension == ".mp3":
        refusal = UnsupportedFormatError(MP3_OUTPUT)
        refusal.add_note(LOSSLESS_ADVICE)
        raise refusal
    if extension in LOSSY_EXTENSIONS:
        refusal = UnsupportedFormatError(LOSSY_OUTPUT.format(extension=extension))
        refusal.add_note(LOSSLESS_ADVICE)
        raise refusal
    return next((known for known in WRITABLE if extension in known.extensions), WAV)


def check_writable(audio_format: AudioFormat, sample_width: int) -> None:
    """Refuse samples that a format cannot hold exactly."""
    if audio_format == FLAC and sample_width > 3:
        refusal = UnsupportedFormatError(
            f"FLAC files hold at most 24 bits per sample, and this audio has {8 * sample_width}."
        )
        refusal.add_note("Choose an output name that ends in .wav or .aiff.")
        raise refusal


def keeps_format(audio_format: AudioFormat) -> AudioFormat:
    """Return the format in which a copy keeps every sample of a file of this format."""
    if audio_format == AIFF_C:
        return AIFF
    return audio_format if audio_format.lossless else WAV


def copy_name(input_path: str, audio_format: AudioFormat, tag: str) -> str:
    """
    Return the name of a copy, such as song.stego.flac for song.flac with the tag stego.

    The copy keeps the format of a lossless file. Other files get a WAV copy.
    """
    name = os.path.basename(input_path)
    stem, extension = os.path.splitext(name)
    kept = keeps_format(audio_format)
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
