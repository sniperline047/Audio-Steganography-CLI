"""Tests for audiosteg/core/stego_file.py."""

import dataclasses
import errno
import hashlib
import os
import random
import secrets
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from audiosteg.algorithms.registry import ALGORITHMS
from audiosteg.cli.commands.hide import SAMPLE_FILE
from audiosteg.core import crypto
from audiosteg.core.algorithm import Algorithm
from audiosteg.core.header import build_container
from audiosteg.core.stego_file import check_capacity, count_bytes, decode, encode
from audiosteg.errors import (
    CapacityError,
    DamagedMessageError,
    InvalidMessageError,
    MissingLibraryError,
    NoMessageError,
    NotEncryptedError,
    PassphraseRequiredError,
    StegoError,
    UnsafeOutputError,
    UnsuitableAudioError,
    UnsupportedFormatError,
    WrongPassphraseError,
)


def embed_bit(byte: int, bits: tuple[int, ...]) -> int:
    return (byte & 254) | bits[0]


def extract_bit(byte: int) -> tuple[int, ...]:
    return (byte & 1,)


LOWEST_BIT = Algorithm("Lowest bit", 1, embed_bit, extract_bit)
TWO_BITS = Algorithm("Two bits", 2, embed_bit, extract_bit)
GROUPS = Algorithm("Groups", 1, embed_bit, extract_bit, samples_per_group=3)
KEYED = Algorithm("Keyed", 1, embed_bit, extract_bit, keyed=True)


def hide(source: Path | str, output: Path | str, message: str = "hidden", overwrite: bool = False) -> None:
    encode(str(source), str(output), message, LOWEST_BIT, overwrite=overwrite)


def reveal(path: Path | str) -> str:
    return decode(str(path), LOWEST_BIT)


def carrier(length: int, message: bytes = b"", checksum: bytes | None = None) -> bytes:
    content = b"ASTG\x01\x00" + length.to_bytes(4, "big") + message
    content += zlib.crc32(content).to_bytes(4, "big") if checksum is None else checksum
    return bytes(int(digit) for byte in content for digit in f"{byte:08b}")


@pytest.mark.parametrize(
    ("samples", "algorithm", "encrypted", "capacity"),
    [
        (112, LOWEST_BIT, False, 0),
        (119, LOWEST_BIT, False, 0),
        (120, LOWEST_BIT, False, 1),
        (56, TWO_BITS, False, 0),
        (60, TWO_BITS, False, 1),
        (1000, TWO_BITS, False, 236),
        (432, LOWEST_BIT, True, 0),
        (440, LOWEST_BIT, True, 1),
        (1000, TWO_BITS, True, 196),
        (336, GROUPS, False, 0),
        (359, GROUPS, False, 0),
        (360, GROUPS, False, 1),
        (1320, GROUPS, True, 1),
        (432, KEYED, False, 0),
        (440, KEYED, False, 1),
        (440, KEYED, True, 1),
    ],
)
def test_capacity_limits(samples: int, algorithm: Algorithm, encrypted: bool, capacity: int) -> None:
    check_capacity(capacity, samples, algorithm, encrypted)
    with pytest.raises(
        CapacityError, match=f"needs {count_bytes(capacity + 1)} .* hold {count_bytes(capacity)}\\."
    ):
        check_capacity(capacity + 1, samples, algorithm, encrypted)


@pytest.mark.parametrize(
    ("samples", "algorithm", "encrypted"),
    [
        (0, LOWEST_BIT, False),
        (111, LOWEST_BIT, False),
        (55, TWO_BITS, False),
        (431, LOWEST_BIT, True),
        (215, TWO_BITS, True),
        (335, GROUPS, False),
        (431, KEYED, False),
    ],
)
def test_audio_without_room_for_the_container_holds_nothing(
    samples: int, algorithm: Algorithm, encrypted: bool
) -> None:
    with pytest.raises(CapacityError, match="hold 0 bytes"):
        check_capacity(0, samples, algorithm, encrypted)


def test_a_keyed_algorithm_needs_a_passphrase(make_wav: Callable[..., Path], tmp_path: Path) -> None:
    source = make_wav()
    with pytest.raises(PassphraseRequiredError, match="always encrypts"):
        encode(str(source), str(tmp_path / "output.wav"), "hidden", KEYED)
    with pytest.raises(PassphraseRequiredError, match="always encrypts"):
        decode(str(source), KEYED)
    assert os.listdir(tmp_path) == ["input.wav"]


def test_an_algorithm_that_changes_the_size_of_a_group_is_refused(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    class Wrong(Algorithm):
        def embed_group(self, samples: bytes, sample_width: int, bits: tuple[int, ...]) -> bytes:
            return samples + b"x"

    with pytest.raises(ValueError):
        encode(str(make_wav()), str(tmp_path / "o.wav"), "m", Wrong("Wrong", 1, embed_bit, extract_bit))
    assert os.listdir(tmp_path) == ["input.wav"]


def test_a_message_can_be_hidden_in_a_file_that_already_holds_one(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    hide(make_wav(), tmp_path / "first.wav", "a much longer first message")
    hide(tmp_path / "first.wav", tmp_path / "second.wav", "second")
    assert reveal(tmp_path / "second.wav") == "second"


@pytest.mark.parametrize("bits_per_byte", [1, 2, 4, 8])
def test_every_number_of_bits_fills_the_file_exactly(
    make_wav: Callable[..., Path], read_frames: Callable[[Path], bytes], tmp_path: Path, bits_per_byte: int
) -> None:
    def embed(byte: int, bits: tuple[int, ...]) -> int:
        return (byte >> bits_per_byte << bits_per_byte) | int("".join(map(str, bits)), 2)

    def extract(byte: int) -> tuple[int, ...]:
        return tuple((byte >> shift) & 1 for shift in range(bits_per_byte - 1, -1, -1))

    algorithm = Algorithm("Test", bits_per_byte, embed, extract)
    used = (14 + 3) * 8 // bits_per_byte
    source = make_wav(frames=b"\xaa" * used)
    output = tmp_path / "output.wav"
    with pytest.raises(CapacityError, match="hold 3 bytes"):
        encode(str(source), str(output), "Hi!!", algorithm)
    encode(str(source), str(output), "Hi!", algorithm)
    assert decode(str(output), algorithm) == "Hi!"
    hidden = "".join(str(bit) for byte in read_frames(output) for bit in extract(byte))
    content = b"ASTG\x01\x00\0\0\0\x03Hi!"
    assert int(hidden, 2).to_bytes(17, "big") == content + zlib.crc32(content).to_bytes(4, "big")


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize("name", ["input.wav", "input.wav/", "input.wav/.", "./input.wav", "", "."])
def test_the_input_is_never_replaced(
    make_wav: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, overwrite: bool
) -> None:
    source = make_wav()
    original = source.read_bytes()
    monkeypatch.chdir(tmp_path)
    with pytest.raises(UnsafeOutputError):
        hide("input.wav", name, overwrite=overwrite)
    assert source.read_bytes() == original
    assert os.listdir(tmp_path) == ["input.wav"]


def test_a_linked_folder_cannot_hide_that_the_output_is_the_input(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    source = make_wav()
    original = source.read_bytes()
    try:
        (tmp_path / "linked").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not allow symbolic links")
    with pytest.raises(UnsafeOutputError):
        hide(source, tmp_path / "linked" / "input.wav", overwrite=True)
    assert source.read_bytes() == original


def test_an_existing_output_is_replaced_only_when_allowed(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    source = make_wav()
    output = tmp_path / "output.wav"
    output.write_bytes(b"keep me")
    with pytest.raises(FileExistsError):
        hide(source, output)
    assert output.read_bytes() == b"keep me"
    hide(source, output, overwrite=True)
    assert reveal(output) == "hidden"


def test_an_existing_output_is_refused_before_anything_is_written(
    make_wav: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    source = make_wav()
    monkeypatch.setattr(os, "fsync", disk_full)
    with pytest.raises(OSError) as caught:
        hide(source, tmp_path / "new.wav")
    assert caught.value.errno == errno.ENOSPC
    (tmp_path / "existing.wav").write_bytes(b"keep me")
    with pytest.raises(FileExistsError):
        hide(source, tmp_path / "existing.wav")


def test_a_file_that_appears_while_the_message_is_hidden_is_kept(
    make_wav: Callable[..., Path], tmp_path: Path
) -> None:
    output = tmp_path / "output.wav"

    def embed_while_a_file_appears(byte: int, bits: tuple[int, ...]) -> int:
        output.write_bytes(b"theirs")
        return embed_bit(byte, bits)

    algorithm = Algorithm("Test", 1, embed_while_a_file_appears, extract_bit)
    with pytest.raises(FileExistsError):
        encode(str(make_wav()), str(output), "hidden", algorithm)
    assert output.read_bytes() == b"theirs"


@pytest.mark.parametrize(
    ("content", "message", "error"),
    [
        (b"not audio", "hidden", UnsupportedFormatError),
        (None, "x" * 5000, CapacityError),
        (None, "bad \udcff", InvalidMessageError),
    ],
    ids=["not_audio", "too_large", "not_text"],
)
def test_a_refused_message_changes_no_file_and_creates_no_folder(
    make_wav: Callable[..., Path],
    tmp_path: Path,
    content: bytes | None,
    message: str,
    error: type[StegoError],
) -> None:
    source = make_wav()
    if content is not None:
        source.write_bytes(content)
    existing = tmp_path / "existing.wav"
    existing.write_bytes(b"keep me")
    for output in (existing, tmp_path / "new" / "output.wav"):
        with pytest.raises(error):
            hide(source, output, message, overwrite=True)
    assert existing.read_bytes() == b"keep me"
    assert sorted(os.listdir(tmp_path)) == ["existing.wav", "input.wav"]


def test_a_missing_input_creates_nothing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        hide(tmp_path / "missing.wav", tmp_path / "new" / "output.wav")
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize(
    "frames",
    [
        carrier(6, b"hello"),
        carrier(2**32 - 1, b"hello"),
        carrier(5, b"hello", b"oops"),
        carrier(4, b"hello"),
        carrier(1, b"\xff"),
    ],
    ids=["one_byte_short", "huge", "wrong_checksum", "wrong_length", "not_text"],
)
def test_a_damaged_message_is_refused(make_wav: Callable[..., Path], frames: bytes) -> None:
    with pytest.raises(DamagedMessageError, match="damaged|not valid text"):
        reveal(make_wav(frames=frames))


@pytest.mark.parametrize(
    "frames", [carrier(0)[:79], b"", bytes(200)], ids=["half_header", "no_audio", "other"]
)
def test_audio_without_a_message_is_refused(make_wav: Callable[..., Path], frames: bytes) -> None:
    with pytest.raises(NoMessageError, match="No hidden message was found"):
        reveal(make_wav(frames=frames))


def test_a_message_that_fills_the_file_is_read(make_wav: Callable[..., Path]) -> None:
    assert reveal(make_wav(frames=carrier(5, b"hello"))) == "hello"


def test_a_message_cut_off_by_a_truncated_file_is_refused(make_wav: Callable[..., Path]) -> None:
    source = make_wav(frames=carrier(5, b"hello") + bytes(500))
    content = source.read_bytes()
    source.write_bytes(content[: 44 + 151])
    with pytest.raises(DamagedMessageError, match="ends before"):
        reveal(source)


def test_a_message_is_still_readable_when_only_audio_after_it_is_cut(make_wav: Callable[..., Path]) -> None:
    source = make_wav(frames=carrier(5, b"hello") + bytes(500))
    source.write_bytes(source.read_bytes()[: 44 + 152])
    assert reveal(source) == "hello"


def flip(data: bytes, position: int) -> bytes:
    changed = bytearray(data)
    changed[position // 8] ^= 128 >> position % 8
    return bytes(changed)


def expected_error(position: int, encrypted: bool) -> set[type[StegoError]]:
    """Return the errors that a flipped bit at this position of a container may cause."""
    if position < 32:
        return {NoMessageError}
    if position < 47:
        return {UnsupportedFormatError}
    if position == 47:
        return {NotEncryptedError} if encrypted else {PassphraseRequiredError}
    if position < 80:
        return {DamagedMessageError, WrongPassphraseError} if encrypted else {DamagedMessageError}
    return {WrongPassphraseError} if encrypted else {DamagedMessageError}


@pytest.mark.parametrize(
    ("passphrase", "size"), [(None, 17), pytest.param("key", 57, marks=pytest.mark.needs_crypto)]
)
def test_every_flipped_bit_is_noticed(
    make_wav: Callable[..., Path],
    embed: Callable[..., bytes],
    fast_scrypt: None,
    passphrase: str | None,
    size: int,
) -> None:
    container = build_container(b"hi!", None if passphrase is None else passphrase.encode())
    assert len(container) == size
    for position in range(size * 8):
        path = make_wav(frames=embed(flip(container, position), 1) + bytes(800))
        with pytest.raises(StegoError) as caught:
            decode(str(path), LOWEST_BIT, passphrase=passphrase)
        assert type(caught.value) in expected_error(position, passphrase is not None)


@pytest.mark.needs_crypto
def test_an_encrypted_message_is_not_stored_as_it_is(
    make_wav: Callable[..., Path], read_frames: Callable[[Path], bytes], fast_scrypt: None, tmp_path: Path
) -> None:
    output = tmp_path / "output.wav"
    message = "a message that nobody may read"
    encode(str(make_wav()), str(output), message, LOWEST_BIT, passphrase="key")
    bits = [byte & 1 for byte in read_frames(output)[:1000]]
    hidden = bytes(int("".join(map(str, bits[start : start + 8])), 2) for start in range(0, 1000, 8))
    assert hidden.startswith(b"ASTG\x01\x01\0\0\0\x1e")
    assert b"message" not in hidden


@pytest.mark.needs_crypto
def test_only_the_right_passphrase_reads_an_encrypted_message(
    make_wav: Callable[..., Path], fast_scrypt: None, tmp_path: Path
) -> None:
    output = str(tmp_path / "output.wav")
    encode(str(make_wav()), output, "hidden", LOWEST_BIT, passphrase="Café")
    assert decode(output, LOWEST_BIT, passphrase="Cafe\u0301") == "hidden"
    with pytest.raises(WrongPassphraseError):
        decode(output, LOWEST_BIT, passphrase="Cafe")
    with pytest.raises(PassphraseRequiredError):
        decode(output, LOWEST_BIT)
    with pytest.raises(ValueError, match="empty"):
        decode(output, LOWEST_BIT, passphrase="")


@pytest.mark.needs_crypto
def test_an_encrypted_message_cannot_be_replaced_by_a_plain_one(
    make_wav: Callable[..., Path], fast_scrypt: None, tmp_path: Path
) -> None:
    private = tmp_path / "private.wav"
    replaced = tmp_path / "replaced.wav"
    encode(str(make_wav()), str(private), "hidden", LOWEST_BIT, passphrase="key")
    hide(private, replaced, "forged")
    with pytest.raises(NotEncryptedError):
        decode(str(replaced), LOWEST_BIT, passphrase="key")


@pytest.mark.parametrize("passphrase", ["", "my secret\0", "my secret \udcff"])
def test_an_unusable_passphrase_changes_no_file(
    make_wav: Callable[..., Path], tmp_path: Path, passphrase: str
) -> None:
    source = make_wav()
    with pytest.raises(ValueError, match="The passphrase") as caught:
        encode(str(source), str(tmp_path / "new" / "o.wav"), "m", LOWEST_BIT, passphrase=passphrase)
    assert caught.value.__context__ is None
    assert "secret" not in str(caught.value)
    assert os.listdir(tmp_path) == ["input.wav"]


@pytest.mark.parametrize("message", ["m", "x" * 5000], ids=["fits", "too_large"])
def test_encryption_without_the_library_changes_no_file(
    make_wav: Callable[..., Path], no_library: None, tmp_path: Path, message: str
) -> None:
    source = make_wav()
    existing = tmp_path / "existing.wav"
    existing.write_bytes(b"keep me")
    for output in (existing, tmp_path / "new" / "output.wav"):
        with pytest.raises(MissingLibraryError):
            encode(str(source), str(output), message, LOWEST_BIT, passphrase="key", overwrite=True)
    assert existing.read_bytes() == b"keep me"
    assert sorted(os.listdir(tmp_path)) == ["existing.wav", "input.wav"]


@pytest.mark.needs_crypto
def test_a_key_is_not_made_for_a_message_that_does_not_fit(
    make_wav: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(passphrase: bytes, salt: bytes) -> bytes:
        raise AssertionError("a key was made")

    monkeypatch.setattr(crypto, "derive_key", refuse)
    with pytest.raises(CapacityError):
        encode(str(make_wav()), str(tmp_path / "o.wav"), "x" * 5000, LOWEST_BIT, passphrase="key")
    path = make_wav(frames=bytes(800))
    with pytest.raises(NoMessageError):
        decode(str(path), LOWEST_BIT, passphrase="key")


def test_an_error_about_hidden_bytes_does_not_carry_them(make_wav: Callable[..., Path]) -> None:
    with pytest.raises(DamagedMessageError) as caught:
        reveal(make_wav(frames=carrier(7, b"secret\xff")))
    assert caught.value.__context__ is None


@pytest.mark.parametrize("algorithm", ["LSB", None, 1, Algorithm])
def test_something_that_is_not_an_algorithm_is_refused(
    make_wav: Callable[..., Path], tmp_path: Path, algorithm: Any
) -> None:
    source = make_wav()
    with pytest.raises(TypeError, match="must be an Algorithm"):
        encode(str(source), str(tmp_path / "output.wav"), "hidden", algorithm)
    with pytest.raises(TypeError, match="must be an Algorithm"):
        decode(str(source), algorithm)
    assert os.listdir(tmp_path) == ["input.wav"]


def test_odd_channels_and_wide_samples_use_every_sample_in_order(
    make_wav: Callable[..., Path], embed: Callable[..., bytes]
) -> None:
    content = carrier(3, b"odd")
    hidden = bytes(int("".join(map(str, content[start : start + 8])), 2) for start in range(0, 136, 8))
    frames = embed(hidden, 1, 3)
    frames += bytes(-len(frames) % 15)
    assert reveal(make_wav(frames=frames, channels=5, sample_width=3)) == "odd"


def old_output(path: Path, key: str, frames: int, channels: int, width: int, loudness: int) -> str:
    """Hide a message in seeded noise and return the SHA-256 of the file."""
    import hashlib
    import random
    import wave
    from dataclasses import replace

    from audiosteg.algorithms.registry import ALGORITHMS

    chooser = random.Random(7)
    values = [chooser.randint(-loudness, loudness) for _ in range(frames * channels)]
    data = b"".join(
        (value + 128).to_bytes(1, "little") if width == 1 else value.to_bytes(width, "little", signed=True)
        for value in values
    )
    source = path / "in.wav"
    with wave.open(str(source), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(width)
        audio.setframerate(8000)
        audio.writeframes(data)
    algorithm = ALGORITHMS[key]
    if key == "lsb_parity":
        algorithm = replace(algorithm, choose=lambda limit: limit - 1)
    encode(str(source), str(path / "out.wav"), "Same", algorithm, overwrite=True)
    return hashlib.sha256((path / "out.wav").read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("key", "frames", "channels", "width", "loudness", "digest"),
    [
        pytest.param(
            "echo",
            480 * 1024,
            2,
            2,
            30000,
            "ddae45e5f6cd85bca1566b244cc4ac8bfeb44ec9cddeda0a790aa57697e38fce",
            marks=pytest.mark.needs_signal,
        ),
        pytest.param(
            "echo",
            480 * 1024,
            1,
            1,
            100,
            "5ff7fec10358d8a675a6c6512760d4757731e117e66d07caf0f7c64c2705d6ed",
            marks=pytest.mark.needs_signal,
        ),
        pytest.param(
            "echo",
            480 * 1024,
            1,
            3,
            3000000,
            "48dab47d861c00ac72e08e88a8bd74c3880e4a5ba698b2556bf9aa9268f1f407",
            marks=pytest.mark.needs_signal,
        ),
        ("lsb", 4000, 2, 2, 30000, "340385f4810d9db75508ad5ae78b01fff668fd1ac2c8efcc58ff9e49aad54253"),
        ("lsb_2", 4000, 1, 1, 100, "5e4ba48cde0fc738715a0d096f3f7bcc246fe9fcb566b813915ebd0903e79445"),
        ("lsb_4", 4000, 1, 3, 3000000, "5d1baf0ed22e1894a518c4901823cb81e4e25ba09b6db42d18d84c5ed64e5f87"),
        ("lsb_parity", 4000, 1, 2, 30000, "a7a0392b16aaa05f90b08a3d6b57922440b903e472d2d8456c6c635334ae58b0"),
    ],
)
def test_older_algorithms_still_make_the_same_files(
    tmp_path: Path, key: str, frames: int, channels: int, width: int, loudness: int, digest: str
) -> None:
    assert old_output(tmp_path, key, frames, channels, width, loudness) == digest


def test_a_message_in_memory_is_found_also_when_it_is_damaged() -> None:
    from audiosteg.algorithms.lsb import LSB
    from audiosteg.core.stego_file import finds_message
    from audiosteg.core.wav_io import AudioData

    def frames(header: bytes) -> bytearray:
        bits = [int(digit) for byte in header for digit in f"{byte:08b}"]
        return bytearray(bits + [0] * 100)

    assert finds_message(AudioData(1, 1, 8000, frames(b"ASTG\x01\x00\x00\x00\x00\x02")), LSB)
    assert finds_message(AudioData(1, 1, 8000, frames(b"ASTG\x09\x00\x00\x00\x00\x02")), LSB)
    assert not finds_message(AudioData(1, 1, 8000, frames(b"NOPE\x01\x00\x00\x00\x00\x02")), LSB)


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("lsb", "59c11b75509dadcdc5a6b0cb00f93c5e79b4387ffa2835224640ed91ef459e24"),
        ("lsb_2", "58c7163d64840d2fb00d18cfd8580878df3e603f3a529475ed58739492f31d24"),
        ("lsb_4", "abadeeef6355fbdd9f6d386d13c69ba99e61eeb8a53fc450310c958cfe78755a"),
    ],
)
def test_wav_copies_are_the_same_bytes_as_before_other_formats(
    tmp_path: Path, key: str, expected: str
) -> None:
    output = tmp_path / "output.wav"
    encode(SAMPLE_FILE, str(output), "Mischief managed", ALGORITHMS[key])
    assert hashlib.sha256(output.read_bytes()).hexdigest() == expected


@pytest.mark.usefixtures("no_soundfile")
@pytest.mark.parametrize(("name", "kind"), [("out.flac", "FLAC"), ("out.aiff", "AIFF")])
def test_flac_or_aiff_output_needs_the_library(tmp_path: Path, name: str, kind: str) -> None:
    with pytest.raises(MissingLibraryError, match=f"^{kind} files need an optional library"):
        encode(SAMPLE_FILE, str(tmp_path / name), "hidden", LOWEST_BIT)
    assert os.listdir(tmp_path) == []


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("lsb_matching", "224cb380ce080ef484914d09e44eb28a5a7fd0c05aca389fc42973b2fb86bdc2"),
        ("lsb_parity", "cb125bdd682de54fb75864d3a9405224c95dffe90bf6c90c53543db057e78659"),
        pytest.param(
            "lsb_keyed",
            "85b23062d005fe3e9eb3cbf39f59e1e554698a80145d80d670d3e9c0feab3558",
            marks=pytest.mark.needs_crypto,
        ),
    ],
)
def test_random_wav_copies_are_the_same_bytes_as_before_other_formats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, expected: str
) -> None:
    seeded = random.Random(11)
    monkeypatch.setattr(
        secrets, "token_bytes", lambda size=32: bytes(seeded.getrandbits(8) for _ in range(size))
    )
    algorithm = ALGORITHMS[key]
    if hasattr(algorithm, "choose"):
        algorithm = dataclasses.replace(algorithm, choose=seeded.randrange)
    output = tmp_path / "output.wav"
    passphrase = "hunter2 secret" if algorithm.keyed else None
    encode(SAMPLE_FILE, str(output), "Mischief managed", algorithm, passphrase=passphrase)
    assert hashlib.sha256(output.read_bytes()).hexdigest() == expected


LONG_FILE = SAMPLE_FILE.replace("sample.wav", "sample_long.wav")
OATH = "I solemnly swear that I am up to no good."


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("key", "passphrase", "bitrate"),
    [
        ("phase", None, 64),
        ("phase", None, 192),
        ("spread_spectrum", None, 96),
        pytest.param("spread_spectrum", "marauders map", 128, marks=pytest.mark.needs_crypto),
        ("echo", None, 192),
    ],
)
def test_a_message_is_saved_as_mp3_and_read_back(
    tmp_path: Path, key: str, passphrase: str | None, bitrate: int
) -> None:
    from audiosteg.algorithms.detection import decode as detect_and_decode
    from audiosteg.core.stego_file import hide_message

    output = tmp_path / "map.mp3"
    hidden = hide_message(LONG_FILE, str(output), OATH, ALGORITHMS[key], passphrase, False, bitrate=bitrate)
    assert hidden.mp3 is not None
    assert hidden.mp3.bitrate == bitrate and hidden.mp3.comfortable
    assert hidden.mp3.level in ALGORITHMS[key].mp3_levels  # type: ignore[union-attr]
    assert hidden.mp3.snr is not None and 5 < hidden.mp3.snr < 60
    assert output.read_bytes()[:2] == b"\xff\xfb"
    assert detect_and_decode(str(output), passphrase=passphrase) == OATH


@pytest.mark.needs_formats
def test_the_usual_bitrate_is_used_through_encode(tmp_path: Path) -> None:
    from audiosteg.algorithms.detection import encode as public_encode

    output = tmp_path / "map.mp3"
    public_encode(LONG_FILE, str(output), "map", ALGORITHMS["phase"])
    assert output.read_bytes()[2] >> 4 == 11
    public_encode(LONG_FILE, str(output), "map", ALGORITHMS["phase"], overwrite=True, bitrate=128)
    assert output.read_bytes()[2] >> 4 == 9


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    "key",
    [
        "lsb",
        "lsb_2",
        "lsb_4",
        "lsb_matching",
        "lsb_parity",
        pytest.param("lsb_keyed", marks=pytest.mark.needs_crypto),
    ],
)
def test_lsb_messages_are_never_saved_as_mp3(tmp_path: Path, key: str) -> None:
    passphrase = "sesame" if ALGORITHMS[key].keyed else None
    with pytest.raises(UnsupportedFormatError, match="lsb algorithm cannot be saved as MP3"):
        encode(SAMPLE_FILE, str(tmp_path / "map.mp3"), "map", ALGORITHMS[key], passphrase=passphrase)
    assert os.listdir(tmp_path) == []


@pytest.mark.needs_formats
def test_a_bitrate_is_only_for_mp3(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFormatError, match="^A bitrate can only be chosen for an MP3 file."):
        encode(LONG_FILE, str(tmp_path / "map.wav"), "map", ALGORITHMS["phase"], bitrate=128)
    assert os.listdir(tmp_path) == []


@pytest.mark.needs_formats
@pytest.mark.parametrize(("key", "bitrate"), [("echo", 64), ("spread_spectrum", 64), ("phase", 100)])
def test_a_bitrate_that_is_too_low_or_unknown_is_refused(tmp_path: Path, key: str, bitrate: int) -> None:
    with pytest.raises(UnsupportedFormatError, match="^At 44,100 Hz, "):
        encode(LONG_FILE, str(tmp_path / "map.mp3"), "map", ALGORITHMS[key], bitrate=bitrate)
    assert os.listdir(tmp_path) == []


def noisy_wav(path: Path, frame_rate: int, channels: int = 1, seconds: float = 6.0) -> Path:
    """Write loud noise, in which every algorithm for blocks can hide a short message."""
    import wave

    chooser = random.Random(3)
    values = [chooser.randint(-12000, 12000) for _ in range(int(frame_rate * seconds) * channels)]
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(frame_rate)
        audio.writeframes(b"".join(value.to_bytes(2, "little", signed=True) for value in values))
    return path


@pytest.mark.needs_formats
def test_an_mp3_file_needs_an_mp3_sample_rate_and_at_most_two_channels(tmp_path: Path) -> None:
    odd = noisy_wav(tmp_path / "odd.wav", 44_000, seconds=1)
    with pytest.raises(UnsupportedFormatError, match="^MP3 files hold only the sample rates 8,000, "):
        encode(str(odd), str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"])
    wide = noisy_wav(tmp_path / "wide.wav", 44_100, channels=3, seconds=1)
    with pytest.raises(
        UnsupportedFormatError, match="^MP3 files hold at most 2 channels, and this audio has 3"
    ):
        encode(str(wide), str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"])
    low = noisy_wav(tmp_path / "low.wav", 8_000, seconds=1)
    with pytest.raises(
        UnsupportedFormatError, match="^At 8,000 Hz, MP3 files have at most 64 kbps, and Echo"
    ):
        encode(str(low), str(tmp_path / "a.mp3"), "m", ALGORITHMS["echo"])
    assert sorted(os.listdir(tmp_path)) == ["low.wav", "odd.wav", "wide.wav"]


@pytest.mark.needs_formats
def test_a_stereo_mp3_at_a_low_sample_rate_keeps_the_message(tmp_path: Path) -> None:
    from audiosteg.core.stego_file import hide_message

    cover = noisy_wav(tmp_path / "cover.wav", 22_050, channels=2, seconds=12)
    output = tmp_path / "map.mp3"
    hidden = hide_message(str(cover), str(output), "map", ALGORITHMS["phase"], None, False)
    assert hidden.mp3 is not None and hidden.mp3.bitrate == 160
    assert decode(str(output), ALGORITHMS["phase"]) == "map"


def fake_strains(monkeypatch: pytest.MonkeyPatch, strains: list[float | None]) -> list[float]:
    """Make each MP3 read back with the next strain, or fail for None. Return the levels that were tried."""
    from audiosteg.core import stego_file

    tried: list[float] = []
    embed = stego_file.embed_message

    def recording(audio: Any, message: bytes, algorithm: Any, passphrase: bytes | None) -> float:
        tried.append(algorithm.levels[0])
        return embed(audio, message, algorithm, passphrase)

    answers = iter(strains)
    monkeypatch.setattr(stego_file, "embed_message", recording)
    monkeypatch.setattr(stego_file, "read_back_mp3", lambda *args: next(answers))
    return tried


@pytest.mark.needs_formats
def test_echo_starts_its_mp3_ladder_at_30_percent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from audiosteg.core.stego_file import hide_message

    tried = fake_strains(monkeypatch, [0.2])
    hidden = hide_message(LONG_FILE, str(tmp_path / "a.mp3"), "m", ALGORITHMS["echo"], None, False)
    assert tried == [0.3]
    assert hidden.mp3 is not None and hidden.mp3.level == 0.3


@pytest.mark.needs_formats
def test_the_weakest_level_with_room_to_spare_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.stego_file import hide_message

    tried = fake_strains(monkeypatch, [None, 0.7, 0.5, 0.45])
    hidden = hide_message(LONG_FILE, str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"], None, False)
    assert tried == [5.0, 30.0, 60.0, 90.0]
    assert hidden.mp3 is not None and (hidden.mp3.level, hidden.mp3.strain) == (90.0, 0.45)
    assert hidden.mp3.comfortable


@pytest.mark.needs_formats
def test_without_room_to_spare_the_strongest_exact_level_is_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.stego_file import hide_message

    tried = fake_strains(monkeypatch, [0.9, 0.6, 0.8, None])
    output = tmp_path / "a.mp3"
    hidden = hide_message(LONG_FILE, str(output), "m", ALGORITHMS["spread_spectrum"], None, False)
    assert tried == [0.02, 0.05, 0.1, 0.2]
    assert hidden.mp3 is not None and (hidden.mp3.level, hidden.mp3.strain) == (0.1, 0.8)
    assert not hidden.mp3.comfortable
    assert output.exists()


@pytest.mark.needs_formats
def test_nothing_is_saved_if_no_level_survives_mp3(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_strains(monkeypatch, [None, None, None])
    with pytest.raises(UnsuitableAudioError) as caught:
        encode(LONG_FILE, str(tmp_path / "a.mp3"), "m", ALGORITHMS["echo"], bitrate=128)
    assert str(caught.value) == (
        "The message could not be read back from the MP3 file at 128 kbps, even at the strongest level, "
        "so nothing was saved."
    )
    assert caught.value.__notes__ == [
        "Try a higher bitrate (--bitrate 320), a longer or louder sound, phase (which survives MP3 best), "
        "or an output name that ends in .wav, .flac, or .aiff."
    ]
    assert os.listdir(tmp_path) == []


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("key", "frame_rate", "bitrate", "note"),
    [
        (
            "phase",
            44_100,
            320,
            "Try a longer or louder sound, or an output name that ends in .wav, .flac, or .aiff.",
        ),
        (
            "spread_spectrum",
            22_050,
            128,
            "Try a higher bitrate (--bitrate 160), a longer or louder sound, "
            "phase (which survives MP3 best), or an output name that ends in .wav, .flac, or .aiff.",
        ),
        (
            "phase",
            22_050,
            160,
            "Try a longer or louder sound, or an output name that ends in .wav, .flac, or .aiff.",
        ),
    ],
)
def test_the_advice_for_an_unreadable_mp3_fits_the_rate_and_the_algorithm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, frame_rate: int, bitrate: int, note: str
) -> None:
    cover = noisy_wav(tmp_path / "cover.wav", frame_rate, seconds=24)
    fake_strains(monkeypatch, [None] * 4)
    with pytest.raises(UnsuitableAudioError) as caught:
        encode(str(cover), str(tmp_path / "a.mp3"), "m", ALGORITHMS[key], bitrate=bitrate)
    assert caught.value.__notes__ == [note]
    assert os.listdir(tmp_path) == ["cover.wav"]


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("key", "others"),
    [("echo", "phase or spread_spectrum"), ("spread_spectrum", "phase"), ("phase", "spread_spectrum")],
)
def test_a_sound_that_cannot_carry_the_message_suggests_what_can_be_saved_as_mp3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, others: str
) -> None:
    from audiosteg.core import stego_file

    def refuse(*args: Any) -> float:
        raise UnsuitableAudioError("The message could not be read back from this sound.")

    monkeypatch.setattr(stego_file, "embed_message", refuse)
    with pytest.raises(UnsuitableAudioError) as caught:
        encode(LONG_FILE, str(tmp_path / "a.mp3"), "m", ALGORITHMS[key])
    assert caught.value.__notes__ == [f"Use another audio file, or {others}, which can be saved as MP3 too."]


@pytest.mark.needs_formats
def test_the_file_on_disk_is_the_bytes_that_were_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core import mpeg_file

    checked: list[bytes] = []
    decode_bytes = mpeg_file.decode

    def spy(data: bytes) -> Any:
        checked.append(data)
        return decode_bytes(data)

    monkeypatch.setattr(mpeg_file, "decode", spy)
    output = tmp_path / "a.mp3"
    encode(LONG_FILE, str(output), OATH, ALGORITHMS["echo"], bitrate=96)
    assert checked and checked[-1] == output.read_bytes()


@pytest.mark.needs_formats
def test_a_quieter_file_does_not_count_against_the_snr_of_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core import stego_file

    gains: list[float] = []
    snr = stego_file.change_snr

    def spy(original: Any, changed: Any, gain: float = 1.0) -> float | None:
        gains.append(gain)
        return snr(original, changed, gain)

    monkeypatch.setattr(stego_file, "change_snr", spy)
    loud = noisy_wav(tmp_path / "loud.wav", 44_100, seconds=6)
    with open(loud, "r+b") as audio:
        audio.seek(44)
        samples = bytearray(audio.read())
        for start in range(0, len(samples), 2):
            value = int.from_bytes(samples[start : start + 2], "little", signed=True)
            samples[start : start + 2] = max(-32768, min(32767, value * 2)).to_bytes(2, "little", signed=True)
        audio.seek(44)
        audio.write(samples)
    hidden = stego_file.hide_message(
        str(loud), str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"], None, False
    )
    assert hidden.gain < 1 and hidden.mp3 is not None
    assert gains[-1] == hidden.gain


@pytest.mark.needs_formats
def test_a_sound_that_cannot_carry_the_message_is_explained_as_before(tmp_path: Path) -> None:
    import wave

    silence = tmp_path / "silence.wav"
    with wave.open(str(silence), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(44_100)
        audio.writeframes(bytes(2 * 44_100 * 4))
    with pytest.raises(UnsuitableAudioError, match="^The message could not be read back from this sound"):
        encode(str(silence), str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"])
    assert os.listdir(tmp_path) == ["silence.wav"]


@pytest.mark.needs_formats
def test_an_mp3_that_reads_wrong_or_damaged_is_not_exact() -> None:
    from audiosteg.core import mpeg_file
    from audiosteg.core.signal_file import embed_container
    from audiosteg.core.stego_file import read_back_mp3
    from audiosteg.core.wav_io import read_audio

    audio = read_audio(LONG_FILE)
    embed_container(audio, build_container(b"map", None), ALGORITHMS["phase"])  # type: ignore[arg-type]
    decoded = mpeg_file.decode(mpeg_file.encode(audio, 192))
    strain = read_back_mp3(decoded, b"map", ALGORITHMS["phase"], None)  # type: ignore[arg-type]
    assert strain is not None and strain <= 0.5
    assert read_back_mp3(decoded, b"other", ALGORITHMS["phase"], None) is None  # type: ignore[arg-type]
    plain = read_audio(LONG_FILE)
    assert read_back_mp3(plain, b"map", ALGORITHMS["phase"], None) is None  # type: ignore[arg-type]


@pytest.mark.needs_signal
def test_the_snr_of_a_change() -> None:
    from audiosteg.core.stego_file import change_snr
    from audiosteg.core.wav_io import AudioData

    before = AudioData(1, 2, 8000, bytearray((1000).to_bytes(2, "little", signed=True) * 4))
    after = AudioData(1, 2, 8000, bytearray((1010).to_bytes(2, "little", signed=True) * 4))
    silence = AudioData(1, 2, 8000, bytearray(8))
    assert change_snr(before, after) == pytest.approx(40.0)
    assert change_snr(before, after, 1.01) is None
    assert change_snr(before, before) is None
    assert change_snr(silence, after) is None


@pytest.mark.needs_formats
def test_an_older_message_is_refused_for_mp3_too(tmp_path: Path) -> None:
    older = tmp_path / "older.wav"
    encode(LONG_FILE, str(older), "old", ALGORITHMS["echo"])
    with pytest.raises(UnsuitableAudioError, match="already holds a message hidden with Echo"):
        encode(str(older), str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"])
    assert sorted(os.listdir(tmp_path)) == ["older.wav"]


@pytest.mark.needs_formats
@pytest.mark.needs_crypto
def test_a_message_that_only_the_passphrase_finds_is_checked_before_mp3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.stego_file import hide_message

    checked: list[int] = []
    hide_message(
        LONG_FILE,
        str(tmp_path / "a.mp3"),
        "m",
        ALGORITHMS["spread_spectrum"],
        "marauders map",
        False,
        lambda audio: checked.append(len(audio.frames)),
    )
    assert len(checked) >= 1


@pytest.mark.needs_signal
@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("echo", "97c41d8ac5a05e9f0951e99d5fa9014fb3ae59ae2319cbfff54e3e61779bf53e"),
        ("spread_spectrum", "a9dba3cd717ff6789db785f12a25c06074774bdcbb96913ebda9a019c32bf405"),
        ("phase", "104d7367bd55210a302f21ffa687e8c11759b17d6f3486b5087e0fd4743a93bb"),
    ],
)
def test_wav_copies_of_the_algorithms_for_blocks_are_the_same_bytes_as_before_mp3(
    tmp_path: Path, key: str, expected: str
) -> None:
    output = tmp_path / "output.wav"
    encode(LONG_FILE, str(output), "Mischief managed", ALGORITHMS[key])
    assert hashlib.sha256(output.read_bytes()).hexdigest() == expected


@pytest.mark.needs_formats
@pytest.mark.needs_crypto
@pytest.mark.usefixtures("fast_scrypt")
def test_an_mp3_with_an_encrypted_message_needs_the_right_passphrase() -> None:
    from audiosteg.core import mpeg_file
    from audiosteg.core.signal_file import embed_container
    from audiosteg.core.stego_file import read_back_mp3
    from audiosteg.core.wav_io import read_audio

    audio = read_audio(LONG_FILE)
    right, wrong = crypto.passphrase_to_bytes("sesame"), crypto.passphrase_to_bytes("open")
    embed_container(audio, build_container(b"map", right), ALGORITHMS["phase"])  # type: ignore[arg-type]
    decoded = mpeg_file.decode(mpeg_file.encode(audio, 192))
    assert read_back_mp3(decoded, b"map", ALGORITHMS["phase"], right) is not None  # type: ignore[arg-type]
    assert read_back_mp3(decoded, b"map", ALGORITHMS["phase"], wrong) is None  # type: ignore[arg-type]


@pytest.mark.needs_formats
def test_a_header_that_was_hard_to_correct_counts_toward_the_strain(monkeypatch: pytest.MonkeyPatch) -> None:
    from audiosteg.core import mpeg_file, signal_file
    from audiosteg.core.protection import Restored
    from audiosteg.core.signal_file import embed_container
    from audiosteg.core.stego_file import read_back_mp3
    from audiosteg.core.wav_io import read_audio

    audio = read_audio(LONG_FILE)
    embed_container(audio, build_container(b"map", None), ALGORITHMS["phase"])  # type: ignore[arg-type]
    decoded = mpeg_file.decode(mpeg_file.encode(audio, 192))
    find_header, read_container = signal_file.find_header, signal_file.read_container

    def hard_header(*args: Any) -> Any:
        found = find_header(*args)
        return None if found is None else found._replace(strain=0.7)

    def easy_body(*args: Any) -> Restored:
        return read_container(*args)._replace(strain=0.1)

    monkeypatch.setattr(signal_file, "find_header", hard_header)
    monkeypatch.setattr(signal_file, "read_container", easy_body)
    assert read_back_mp3(decoded, b"map", ALGORITHMS["phase"], None) == 0.7  # type: ignore[arg-type]
    monkeypatch.setattr(signal_file, "find_header", find_header)
    monkeypatch.setattr(
        signal_file, "read_container", lambda *args: read_container(*args)._replace(strain=0.8)
    )
    assert read_back_mp3(decoded, b"map", ALGORITHMS["phase"], None) == 0.8  # type: ignore[arg-type]


@pytest.mark.needs_formats
def test_the_first_refusal_of_the_levels_is_shown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from audiosteg.core import stego_file

    errors = iter([UnsuitableAudioError("first"), UnsuitableAudioError("second")] * 2)

    def refuse(*args: Any) -> float:
        raise next(errors)

    monkeypatch.setattr(stego_file, "embed_message", refuse)
    with pytest.raises(UnsuitableAudioError) as caught:
        encode(LONG_FILE, str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"])
    assert str(caught.value) == "first"


@pytest.mark.needs_formats
def test_a_refusal_with_its_own_advice_gets_no_second_note(tmp_path: Path) -> None:
    older = tmp_path / "older.wav"
    encode(LONG_FILE, str(older), "old", ALGORITHMS["echo"])
    with pytest.raises(UnsuitableAudioError) as caught:
        encode(str(older), str(tmp_path / "a.mp3"), "m", ALGORITHMS["phase"])
    assert caught.value.__notes__ == [
        "Start from a file that never held a message, such as the original recording."
    ]


@pytest.mark.needs_formats
def test_a_level_read_back_with_room_to_spare_but_after_unreadable_ones_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.stego_file import hide_message

    fake_strains(monkeypatch, [0.6, None, 0.49])
    hidden = hide_message(LONG_FILE, str(tmp_path / "a.mp3"), "m", ALGORITHMS["echo"], None, False)
    assert hidden.mp3 is not None and (hidden.mp3.level, hidden.mp3.comfortable) == (0.5, True)


@pytest.mark.needs_formats
def test_an_mp3_file_of_sound_upside_down_is_read(
    tmp_path: Path, turn_upside_down: Callable[..., Path]
) -> None:
    from audiosteg.core import mpeg_file
    from audiosteg.core.stego_file import Revealed, reveal
    from audiosteg.core.wav_io import read_audio

    encode(
        str(noisy_wav(tmp_path / "cover.wav", 44_100)), str(tmp_path / "map.wav"), "map", ALGORITHMS["phase"]
    )
    upside_down = read_audio(str(turn_upside_down(tmp_path / "map.wav")))
    (tmp_path / "upside_down.mp3").write_bytes(mpeg_file.encode(upside_down, 192))
    assert reveal(str(tmp_path / "upside_down.mp3"), ALGORITHMS["phase"]) == Revealed("map", True)
    assert reveal(str(tmp_path / "map.wav"), ALGORITHMS["phase"]) == Revealed("map", False)


@pytest.mark.needs_signal
def test_no_message_with_a_passphrase_is_the_plain_error_for_phase(tmp_path: Path) -> None:
    from audiosteg.core.stego_file import NO_MESSAGE

    with pytest.raises(NoMessageError) as caught:
        decode(str(noisy_wav(tmp_path / "cover.wav", 8000)), ALGORITHMS["phase"], passphrase="x")
    assert str(caught.value) == NO_MESSAGE
