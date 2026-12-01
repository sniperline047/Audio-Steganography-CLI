"""Tests for audiosteg/core/signal_keyed.py."""

import random
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from audiosteg import decode, encode
from audiosteg.algorithms.detection import decode as detect_and_decode
from audiosteg.algorithms.detection import detect
from audiosteg.algorithms.spread_spectrum import PUBLIC_SEED, SPREAD_SPECTRUM
from audiosteg.core import crypto, signal_keyed
from audiosteg.core.header import Header
from audiosteg.core.signal_file import embed_bits, embed_container, read_hidden_bytes, sound_in_memory
from audiosteg.core.wav_io import read_audio
from audiosteg.errors import DamagedMessageError, NoMessageError

pytestmark = [pytest.mark.needs_signal, pytest.mark.needs_crypto]

BLOCK = 1024
FRAMES = 1300 * BLOCK


@pytest.fixture(autouse=True)
def fast_scrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the key quick to derive. The rules stay the same."""
    monkeypatch.setattr(
        crypto, "derive_key", lambda passphrase, salt: crypto.run_scrypt(passphrase, salt, 2, 1)
    )


@pytest.fixture
def source(make_samples: Callable[..., Path]) -> Path:
    chooser = random.Random(5)
    return make_samples("input.wav", [chooser.randint(-6000, 6000) for _ in range(FRAMES)])


@pytest.fixture
def hidden(source: Path, tmp_path: Path) -> Path:
    output = tmp_path / "hidden.wav"
    encode(str(source), str(output), "Secret", SPREAD_SPECTRUM, passphrase="sesame")
    return output


def test_a_round_trip(hidden: Path) -> None:
    assert decode(str(hidden), SPREAD_SPECTRUM, passphrase="sesame") == "Secret"
    assert detect_and_decode(str(hidden), passphrase="sesame") == "Secret"


def test_without_the_passphrase_nothing_is_detected(hidden: Path) -> None:
    assert detect(str(hidden)) is None
    with pytest.raises(NoMessageError):
        decode(str(hidden), SPREAD_SPECTRUM)


def test_a_wrong_passphrase_finds_nothing(hidden: Path) -> None:
    with pytest.raises(NoMessageError, match="with this passphrase"):
        decode(str(hidden), SPREAD_SPECTRUM, passphrase="open")


def test_the_salt_comes_first_in_the_public_patterns(
    source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.protection import FEWEST_PARITY
    from audiosteg.core.reed_solomon import make_parity

    salt = bytes(range(100, 116))
    monkeypatch.setattr(crypto, "new_salt", lambda: salt)
    output = tmp_path / "known_salt.wav"
    encode(str(source), str(output), "Secret", SPREAD_SPECTRUM, passphrase="sesame")
    sound = sound_in_memory(read_audio(str(output)))
    assert read_hidden_bytes(sound, SPREAD_SPECTRUM.with_pattern(b""), 0, 32) == salt + make_parity(
        salt, FEWEST_PARITY
    )
    keys = signal_keyed.split_key(crypto.derive_key(b"sesame", salt))
    assert keys.pattern == crypto.derive_subkey(
        crypto.derive_key(b"sesame", salt), b"audiosteg spread 1: pattern"
    )
    assert keys.encryption != keys.pattern
    assert SPREAD_SPECTRUM.with_pattern(keys.pattern).seed != PUBLIC_SEED
    assert decode(str(output), SPREAD_SPECTRUM, passphrase="sesame") == "Secret"


def test_a_file_without_a_salt_has_no_message(source: Path) -> None:
    with pytest.raises(NoMessageError):
        decode(str(source), SPREAD_SPECTRUM, passphrase="sesame")


def test_a_file_too_short_for_an_encrypted_message_has_none(make_samples: Callable[..., Path]) -> None:
    short = make_samples("short.wav", [100] * (500 * BLOCK))
    with pytest.raises(NoMessageError):
        decode(str(short), SPREAD_SPECTRUM, passphrase="sesame")


def hide_stored(source: Path, stored: bytes, key: bytes, salt: bytes) -> Path:
    """Hide bytes with the layout of a keyed message, as the documentation says."""
    from audiosteg.core.message_codec import bytes_to_bits
    from audiosteg.core.protection import FEWEST_PARITY, protect
    from audiosteg.core.reed_solomon import make_parity
    from audiosteg.core.wav_io import write_audio

    audio = read_audio(str(source))
    bits = list(bytes_to_bits(salt + make_parity(salt, FEWEST_PARITY) + protect(stored)))
    embed_bits(audio, bytes(audio.frames), bits, SPREAD_SPECTRUM.with_pattern(key), 0.2)
    output = source.with_name("stored.wav")
    write_audio(str(source), str(output), audio, True)
    return output


def test_a_message_that_is_not_encrypted_in_its_own_patterns_is_damage(source: Path) -> None:
    salt = bytes(range(16, 32))
    keys = signal_keyed.split_key(crypto.derive_key(b"sesame", salt))
    header = Header(False, 2).to_bytes()
    output = hide_stored(source, header + b"Hi" + bytes(4), keys.pattern, salt)
    with pytest.raises(DamagedMessageError, match="damaged or was changed"):
        decode(str(output), SPREAD_SPECTRUM, passphrase="sesame")


def test_a_changed_message_is_damage(source: Path) -> None:
    salt = bytes(range(16))
    keys = signal_keyed.split_key(crypto.derive_key(b"sesame", salt))
    header = Header(True, 2).to_bytes()
    sealed = bytearray(crypto.seal(b"Hi", header, keys.encryption))
    sealed[-1] ^= 1
    output = hide_stored(source, header + bytes(sealed), keys.pattern, salt)
    with pytest.raises(DamagedMessageError, match="damaged or was changed"):
        decode(str(output), SPREAD_SPECTRUM, passphrase="sesame")


def test_the_prefix_must_have_its_size(source: Path) -> None:
    audio = read_audio(str(source))
    with pytest.raises(ValueError, match="32 bytes, not 0"):
        embed_container(audio, b"", replace(SPREAD_SPECTRUM, public_blocks=256))


def test_a_salt_that_is_harder_to_read_than_the_rest_decides_the_strength(
    make_wav: Callable[..., Path],
) -> None:
    import numpy as np

    chooser = np.random.default_rng(3)
    hard = chooser.normal(0, 4000, 256 * BLOCK)
    time = np.arange(800 * BLOCK) / 44100
    easy = sum(3000 * np.sin(2 * np.pi * pitch * time) for pitch in (220, 277.18, 329.63))
    frames = np.rint(np.concatenate([hard, easy])).astype("<i2").tobytes()
    source = make_wav("hard_start.wav", frames, sample_width=2, frame_rate=44100)
    output = source.with_name("hidden.wav")
    encode(str(source), str(output), "secret", SPREAD_SPECTRUM, passphrase="sesame")
    assert decode(str(output), SPREAD_SPECTRUM, passphrase="sesame") == "secret"


def test_silence_has_no_salt_and_needs_no_key(
    make_samples: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    silent = make_samples("silent.wav", [0] * FRAMES)

    def refuse(passphrase: bytes, salt: bytes) -> bytes:
        raise AssertionError("scrypt ran")

    monkeypatch.setattr(crypto, "derive_key", refuse)
    with pytest.raises(NoMessageError, match="with this passphrase"):
        decode(str(silent), SPREAD_SPECTRUM, passphrase="sesame")


def test_a_file_too_short_for_a_message_is_not_read_even_with_a_salt(
    hidden: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from audiosteg.core.wav_io import AudioData, write_audio

    audio = read_audio(str(hidden))
    short = tmp_path / "short.wav"
    write_audio(
        str(hidden),
        str(short),
        AudioData(audio.channels, audio.sample_width, audio.frame_rate, audio.frames[: 2 * 300 * BLOCK]),
        True,
    )
    assert not SPREAD_SPECTRUM.largest_container(300 * BLOCK, encrypted=True)

    def refuse(passphrase: bytes, salt: bytes) -> bytes:
        raise AssertionError("scrypt ran")

    monkeypatch.setattr(crypto, "derive_key", refuse)
    with pytest.raises(NoMessageError, match="with this passphrase"):
        decode(str(short), SPREAD_SPECTRUM, passphrase="sesame")


def test_reading_also_says_how_hard_the_message_was_to_correct(hidden: Path) -> None:
    sound = sound_in_memory(read_audio(str(hidden)))
    message, strain, upside_down = signal_keyed.read_message(sound, b"sesame", SPREAD_SPECTRUM)
    assert (message, upside_down) == (b"Secret", False)
    assert 0 <= strain <= 0.5


def test_the_salt_and_the_message_are_read_from_the_sound_upside_down(
    hidden: Path, turn_upside_down: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    upside_down = turn_upside_down(hidden)
    keys: list[bytes] = []
    derive = crypto.derive_key

    def counting(passphrase: bytes, salt: bytes) -> bytes:
        keys.append(salt)
        return derive(passphrase, salt)

    monkeypatch.setattr(crypto, "derive_key", counting)
    sound = sound_in_memory(read_audio(str(upside_down)))
    message, _, turned = signal_keyed.read_message(sound, b"sesame", SPREAD_SPECTRUM)
    assert (message, turned, len(keys)) == (b"Secret", True, 1)
    assert decode(str(upside_down), SPREAD_SPECTRUM, passphrase="sesame") == "Secret"
    assert detect_and_decode(str(upside_down), passphrase="sesame") == "Secret"
    assert detect(str(upside_down)) is None
    with pytest.raises(NoMessageError, match="with this passphrase"):
        decode(str(upside_down), SPREAD_SPECTRUM, passphrase="open")


def test_a_file_without_a_salt_either_way_up_has_no_message(
    source: Path, turn_upside_down: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(passphrase: bytes, salt: bytes) -> bytes:
        raise AssertionError("no key is needed")

    monkeypatch.setattr(crypto, "derive_key", refuse)
    with pytest.raises(NoMessageError, match="with this passphrase"):
        decode(str(turn_upside_down(source)), SPREAD_SPECTRUM, passphrase="sesame")


def test_a_salt_that_was_hard_to_correct_counts_toward_the_strain(hidden: Path, tmp_path: Path) -> None:
    import numpy as np

    from audiosteg.core.protection import FEWEST_PARITY, restore
    from audiosteg.core.signal_file import read_hidden_bytes

    audio = read_audio(str(hidden))
    samples = np.frombuffer(bytes(audio.frames), dtype="<i2").copy()
    for block in (0, 9, 18, 27):
        samples[block * BLOCK : (block + 1) * BLOCK] *= -1
    sound = sound_in_memory(audio._replace(frames=bytearray(samples.tobytes())))
    keyed = SPREAD_SPECTRUM.with_pattern(b"")
    salt = restore(read_hidden_bytes(sound, keyed, 0, keyed.prefix_size, False), FEWEST_PARITY)
    assert salt is not None and salt.strain > 0
    opened = signal_keyed.read_message(sound, b"sesame", SPREAD_SPECTRUM)
    assert opened.message == b"Secret"
    assert opened.strain >= salt.strain
