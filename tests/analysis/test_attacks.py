"""Tests for audiosteg/analysis/attacks.py."""

import math
import random

import pytest

from audiosteg.analysis.attacks import ATTACKS, DEFAULT_SEED, Spell, damage, parse_spell
from audiosteg.core.wav_io import AudioData
from audiosteg.errors import UnsuitableAudioError

pytestmark = pytest.mark.needs_signal


def audio_of(values: list[int], channels: int = 1, width: int = 2, rate: int = 8000) -> AudioData:
    if width == 1:
        frames = bytes(value + 128 for value in values)
    else:
        frames = b"".join(value.to_bytes(width, "little", signed=True) for value in values)
    return AudioData(channels, width, rate, bytearray(frames))


def values_of(audio: AudioData) -> list[int]:
    width = audio.sample_width
    if width == 1:
        return [byte - 128 for byte in audio.frames]
    return [
        int.from_bytes(audio.frames[index : index + width], "little", signed=True)
        for index in range(0, len(audio.frames), width)
    ]


def tone(frequency: float, frames: int = 8000, rate: int = 8000, level: int = 10000) -> list[int]:
    return [round(level * math.sin(2 * math.pi * frequency * index / rate)) for index in range(frames)]


def noise(frames: int = 8000, level: int = 8000) -> list[int]:
    chooser = random.Random(3)
    return [chooser.randint(-level, level) for _ in range(frames)]


def attacked(values: list[int], text: str, **options: int) -> list[int]:
    return values_of(damage(audio_of(values, **options), [parse_spell(text)]))


def loudness(values: list[int]) -> float:
    return math.sqrt(sum(value * value for value in values) / len(values))


@pytest.mark.parametrize(
    ("text", "name", "value", "label"),
    [
        ("noise", "noise", 30, "noise:30dB"),
        ("noise:40dB", "noise", 40, "noise:40dB"),
        ("noise:12.5DB", "noise", 12.5, "noise:12.5dB"),
        ("gain:-6dB", "gain", -6, "gain:-6dB"),
        ("gain:6", "gain", 6, "gain:+6dB"),
        ("bits:8", "bits", 8, "bits:8"),
        ("bits:4bits", "bits", 4, "bits:4"),
        ("resample", "resample", None, "resample"),
        ("resample:22.05kHz", "resample", 22050, "resample:22050Hz"),
        ("cut_start:250ms", "cut_start", 0.25, "cut_start:0.25s"),
        ("cut_end:2", "cut_end", 2, "cut_end:2s"),
        ("shift:0.5s", "shift", 500, "shift:500ms"),
        ("low_pass:4kHz", "low_pass", 4000, "low_pass:4000Hz"),
        ("high_pass:200hz", "high_pass", 200, "high_pass:200Hz"),
        ("echo:80ms", "echo", 80, "echo:80ms"),
        ("reverb", "reverb", 0.4, "reverb:0.4s"),
        ("invert", "invert", None, "invert"),
        (" dc:-2% ", "dc", -2, "dc:-2%"),
        ("mono", "mono", None, "mono"),
        ("NOISE:30DB", "noise", 30, "noise:30dB"),
        ("noise: 30 dB", "noise", 30, "noise:30dB"),
        ("Low_Pass:4KHZ", "low_pass", 4000, "low_pass:4000Hz"),
    ],
)
def test_attacks_are_read_with_their_units(text: str, name: str, value: float | None, label: str) -> None:
    spell = parse_spell(text)
    assert spell == Spell(ATTACKS[name], value)
    assert spell.label == label
    assert parse_spell(label) == spell


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("loud", "Unknown attack. Choose from: noise, gain,"),
        ("noise:", "noise needs a number, such as noise:30dB."),
        ("noise:abc", "noise needs a number, such as noise:30dB."),
        ("shift:1e3", "shift needs a number, such as shift:10ms."),
        ("resample:fast", "resample needs a number, such as resample:22050Hz."),
        ("bits:7.5", "bits needs a whole number, such as bits:8."),
        ("loud:3", "Unknown attack. Choose from: noise, gain,"),
        ("invert:3", "invert takes no value."),
        ("noise:30Hz", "noise takes a value in dB."),
        ("bits:3s", "bits takes a value in bits."),
        ("shift:3kHz", "shift takes a value in ms or s."),
        ("gain:100dB", "gain takes a value from -60 to 60 dB."),
        ("bits:0", "bits takes a value from 1 to 31."),
        ("resample:0.5kHz", "resample takes a value from 1000 to 384000 Hz."),
    ],
)
def test_wrong_attacks_are_explained(text: str, problem: str) -> None:
    with pytest.raises(ValueError) as error:
        parse_spell(text)
    assert str(error.value).startswith(problem)


def test_every_attack_explains_itself_in_one_line_each() -> None:
    for attack in ATTACKS.values():
        assert attack.explanation.endswith(".") and attack.why.endswith(".")
        assert len(f"  Description: {attack.explanation}") <= 80


def test_noise_has_the_chosen_loudness_and_depends_only_on_the_seed() -> None:
    original = noise()
    noisy = attacked(original, "noise:20dB")
    added = [new - old for new, old in zip(noisy, original, strict=True)]
    assert 20 * math.log10(loudness(original) / loudness(added)) == pytest.approx(20, abs=0.3)
    assert attacked(original, "noise:20dB") == noisy
    other = values_of(damage(audio_of(original), [parse_spell("noise:20dB")], DEFAULT_SEED + 1))
    assert other != noisy


def test_silence_stays_silent_with_noise() -> None:
    assert attacked([0] * 100, "noise") == [0] * 100


def test_gain_changes_the_level_and_clips_at_the_loudest_sample() -> None:
    assert attacked([1000, -1000, 20000, -20000], "gain:-6dB") == [501, -501, 10024, -10024]
    assert attacked([1000, -1000, 20000, -20000], "gain:+6dB") == [1995, -1995, 32767, -32768]


@pytest.mark.parametrize(("width", "kept", "expected"), [(2, 8, [256, -512, 0]), (1, 4, [16, -16, 0])])
def test_bits_keeps_only_the_highest_bits(width: int, kept: int, expected: list[int]) -> None:
    values = [300, -500, 5] if width == 2 else [17, -15, 3]
    assert attacked(values, f"bits:{kept}", width=width) == expected


def test_bits_must_be_fewer_than_those_of_the_samples() -> None:
    with pytest.raises(
        UnsuitableAudioError, match="have 8 bits, so keeping 8 would change nothing. Choose fewer"
    ):
        attacked([1, 2], "bits:8", width=1)


def test_a_round_trip_to_half_the_rate_removes_high_frequencies_only() -> None:
    low, high = tone(500), tone(3000)
    assert loudness(attacked(high, "resample")) < 0.02 * loudness(high)
    kept = attacked(low, "resample")
    assert max(abs(new - old) for new, old in zip(kept[800:-800], low[800:-800], strict=True)) <= 2
    upsampled = attacked(low, "resample:32000Hz")
    assert len(upsampled) == len(low)
    assert max(abs(new - old) for new, old in zip(upsampled[800:-800], low[800:-800], strict=True)) <= 1


def test_the_end_of_a_resampled_sound_does_not_wrap_into_its_start() -> None:
    values = [0] * 4000 + [20000] * 4000
    assert max(map(abs, attacked(values, "resample")[:100])) <= 2


def test_an_empty_sound_survives_every_attack_that_keeps_its_length() -> None:
    for text in ("resample", "noise", "low_pass:1kHz", "reverb", "echo", "invert", "dc", "bits"):
        assert attacked([], text) == []


def test_cuts_and_shifts_change_the_length() -> None:
    values = list(range(1, 8001))
    assert attacked(values, "cut_start:0.5s") == values[4000:]
    assert attacked(values, "cut_end:100ms") == values[:7200]
    assert attacked(values, "shift:10ms") == [0] * 80 + values


@pytest.mark.parametrize("text", ["cut_start:1s", "cut_end:2s"])
def test_a_cut_must_leave_something(text: str) -> None:
    with pytest.raises(UnsuitableAudioError, match="nothing would be left"):
        attacked([1] * 8000, text)


def test_filters_keep_one_side_of_the_cutoff() -> None:
    low, high = tone(100), tone(3000)
    assert loudness(attacked(high, "low_pass:500Hz")) < 0.01 * loudness(high)
    assert loudness(attacked(low, "low_pass:500Hz")) > 0.98 * loudness(low)
    assert loudness(attacked(low, "high_pass:1000Hz")) < 0.01 * loudness(low)
    assert loudness(attacked(high, "high_pass:1000Hz")) > 0.98 * loudness(high)


@pytest.mark.parametrize("text", ["low_pass:4000Hz", "high_pass:5kHz"])
def test_a_filter_needs_a_frequency_that_the_sound_can_have(text: str) -> None:
    with pytest.raises(UnsuitableAudioError, match="no frequencies above 4,000 Hz"):
        attacked([1] * 100, text)


def test_an_echo_adds_one_later_copy() -> None:
    values = [1000] + [0] * 799
    echoed = attacked(values, "echo:80ms")
    assert echoed[0] == 1000 and echoed[640] == 300
    assert sum(1 for value in echoed if value) == 2
    assert attacked([1000] * 10, "echo:80ms") == [1000] * 10


def test_reverb_keeps_the_start_and_fades_after_it() -> None:
    values = [10000] + [0] * 7999
    room = attacked(values, "reverb:0.1s")
    assert room[0] == 10000
    assert any(room[1:800]) and not any(room[800:])
    assert attacked(values, "reverb:0.1s") == room


def test_invert_and_dc_offset() -> None:
    assert attacked([5, -7, -32768], "invert") == [-5, 7, 32767]
    assert attacked([5, -7, 32767], "dc:1%") == [333, 321, 32767]
    assert attacked([5, -7], "dc:-1%", width=1) == [4, -8]


def test_mono_mixes_the_channels_of_every_frame() -> None:
    result = damage(audio_of([100, 300, -5, 6], channels=2), [parse_spell("mono")])
    assert (result.channels, values_of(result)) == (1, [200, 0])


@pytest.mark.parametrize("width", [1, 3, 4])
def test_other_sample_widths_keep_their_width(width: int) -> None:
    result = damage(audio_of([1, -2, 3], width=width), [parse_spell("invert")])
    assert (result.sample_width, values_of(result)) == (width, [-1, 2, -3])


def test_attacks_apply_in_their_order_each_to_a_stored_result() -> None:
    clipped = damage(audio_of([30000]), [parse_spell("gain:+6dB"), parse_spell("gain:-6dB")])
    assert values_of(clipped) == [16422]
    quiet = damage(audio_of([30000]), [parse_spell("gain:-6dB"), parse_spell("gain:+6dB")])
    assert values_of(quiet) == [30001]


@pytest.mark.parametrize("text", ["low_pass:1000Hz", "high_pass:300Hz"])
def test_filters_are_causal(text: str) -> None:
    impulse = [0] * 100 + [30000] + [0] * 7899
    response = attacked(impulse, text)
    assert response[:100] == [0] * 100
    assert any(response[101:200])


def test_bits_round_to_the_nearest_value() -> None:
    assert attacked([383, 385, -385], "bits:8") == [256, 512, -512]


def test_stretching_to_the_same_length_keeps_the_highest_frequency() -> None:
    import numpy as np

    from audiosteg.analysis.attacks import stretch

    highest = np.array([[1000.0], [-1000.0]] * 8)
    assert np.allclose(stretch(highest, 16), highest)


def test_filters_fall_by_24_db_for_each_octave() -> None:
    rate = 44100
    two, four = (
        attacked(tone(frequency, rate, rate), "low_pass:500Hz", rate=rate) for frequency in (2000, 4000)
    )
    steady = slice(rate // 2, None)
    falls = 20 * math.log10(loudness(two[steady]) / loudness(four[steady]))
    assert falls == pytest.approx(24, abs=1.5)


def test_high_pass_removes_a_constant() -> None:
    assert max(map(abs, attacked([1000] * 8000, "high_pass:100Hz")[-1000:])) <= 1


@pytest.mark.parametrize("text", ["cut_start:0", "cut_end:0", "shift:0"])
def test_nothing_is_cut_or_shifted_by_zero(text: str) -> None:
    values = noise(100)
    assert attacked(values, text) == values


def test_each_attack_of_a_chain_has_its_own_noise() -> None:
    spell = parse_spell("noise:10dB")
    original = audio_of(noise())
    chained = damage(original, [spell, spell])
    repeated = damage(damage(original, [spell]), [spell])
    assert values_of(chained) != values_of(repeated)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("resample:40000Hz", "resample can go up to 4 times the rate of the sound, 32,000 Hz here."),
        ("resample:8000Hz", "The sound is already at 8,000 Hz, so converting to it would change nothing."),
    ],
)
def test_resampling_needs_another_rate_that_is_not_too_high(text: str, problem: str) -> None:
    with pytest.raises(UnsuitableAudioError) as error:
        attacked([1, 2], text)
    assert str(error.value) == problem


def test_only_ascii_digits_and_close_names() -> None:
    with pytest.raises(ValueError, match="noise needs a number"):
        parse_spell("noise:٣٠")
    with pytest.raises(ValueError, match="^Unknown attack. Did you mean noise\\? Choose from"):
        parse_spell("nois")
    with pytest.raises(ValueError, match="^Unknown attack. Choose from"):
        parse_spell("xyz")


@pytest.mark.needs_formats
def test_mp3_keeps_the_sound_but_not_its_lowest_bits() -> None:
    values = tone(440, 22_050, 22_050)
    after = attacked(values, "mp3:96kbps", rate=22_050)
    assert len(after) == len(values)
    noise_power = sum((new - old) ** 2 for old, new in zip(values, after, strict=True))
    assert 10 * math.log10(sum(value * value for value in values) / noise_power) > 20
    assert sum((new & 1) != (old & 1) for old, new in zip(values, after, strict=True)) > len(values) // 4


@pytest.mark.needs_formats
@pytest.mark.parametrize("width", [1, 3])
def test_mp3_keeps_the_level_of_other_sample_widths(width: int) -> None:
    scale = 2 ** (8 * width - 16)
    values = [round(value * scale) for value in tone(440, 8000, 8000, 10000)]
    after = attacked(values, "mp3:32kbps", width=width)
    assert loudness(after) == pytest.approx(loudness(values), rel=0.1)


@pytest.mark.needs_formats
def test_stereo_mp3_keeps_each_channel() -> None:
    left, right = tone(440, 8000, 16_000), tone(1000, 8000, 16_000, 3000)
    values = [value for pair in zip(left, right, strict=True) for value in pair]
    after = attacked(values, "mp3:128kbps", channels=2, rate=16_000)
    assert loudness(after[0::2]) == pytest.approx(loudness(left), rel=0.1)
    assert loudness(after[1::2]) == pytest.approx(loudness(right), rel=0.1)


@pytest.mark.needs_formats
@pytest.mark.parametrize(
    ("text", "options", "problem"),
    [
        ("mp3:128kbps", {"rate": 8000}, "At 8,000 Hz, MP3 files can be saved at 32, 40, 48, 56, and 64 kbps"),
        ("mp3:144kbps", {"rate": 44_100}, "not 144."),
        ("mp3:32kbps", {"rate": 44_100}, "cannot write the tag that keeps the sound in place"),
        ("mp3", {"rate": 96_000}, "MP3 files hold only the sample rates"),
        ("mp3", {"rate": 44_100, "channels": 3}, "MP3 files hold at most 2 channels"),
    ],
)
def test_mp3_needs_a_bitrate_and_a_sound_that_mp3_files_can_have(
    text: str, options: dict[str, int], problem: str
) -> None:
    with pytest.raises(UnsuitableAudioError, match=problem.replace(".", "\\.")):
        attacked(noise(300), text, **options)


@pytest.mark.needs_formats
@pytest.mark.parametrize(("options", "applies"), [({"rate": 96_000}, False), ({"channels": 3}, False)])
def test_a_sound_that_no_mp3_can_hold_says_the_attack_does_not_apply(
    options: dict[str, int], applies: bool
) -> None:
    with pytest.raises(UnsuitableAudioError) as caught:
        attacked(noise(300), "mp3", **({"rate": 44_100} | options))
    assert caught.value.__notes__ == ["The mp3 attack cannot be used on this file."]


LOWEST_IN_PLACE = {
    8_000: (24, 24),
    11_025: (32, 32),
    12_000: (32, 32),
    16_000: (40, 40),
    22_050: (56, 56),
    24_000: (64, 64),
    32_000: (40, 48),
    44_100: (56, 64),
    48_000: (64, 64),
}


@pytest.mark.needs_formats
@pytest.mark.parametrize("frame_rate", list(LOWEST_IN_PLACE))
@pytest.mark.parametrize("channels", [1, 2])
def test_every_mp3_bitrate_keeps_the_sound_in_place_or_is_refused(frame_rate: int, channels: int) -> None:
    import numpy as np

    from audiosteg.core import mpeg_file

    lowest = LOWEST_IN_PLACE[frame_rate][channels - 1]
    assert mpeg_file.lowest_in_place(frame_rate, channels) == lowest
    values = [value for sample in tone(440, frame_rate // 2, frame_rate) for value in [sample] * channels]
    for kbps in mpeg_file.allowed_bitrates(frame_rate, 32):
        if kbps < lowest:
            with pytest.raises(UnsuitableAudioError, match=f"Use {lowest} kbps or more."):
                attacked(values, f"mp3:{kbps}kbps", channels=channels, rate=frame_rate)
            continue
        after = attacked(values, f"mp3:{kbps}kbps", channels=channels, rate=frame_rate)
        assert len(after) == len(values), kbps
        before, back = np.array(values[::channels], float), np.array(after[::channels], float)
        middle = slice(len(before) // 4, 3 * len(before) // 4)
        shifts = range(-8, 9)
        scores = [float(np.dot(before[middle], np.roll(back, -shift)[middle])) for shift in shifts]
        assert shifts[scores.index(max(scores))] == 0, kbps


def test_mp3_is_written_in_kbps() -> None:
    assert parse_spell("mp3").label == "mp3:128kbps"
    assert parse_spell("mp3:64KBPS").label == "mp3:64kbps"
    with pytest.raises(ValueError, match="mp3 needs a whole number, such as mp3:128kbps."):
        parse_spell("mp3:128.5kbps")
    with pytest.raises(ValueError, match="mp3 takes a bitrate of MP3 files: 32, 40, "):
        parse_spell("mp3:100kbps")
    with pytest.raises(ValueError, match="mp3 takes a value from 32 to 320 kbps."):
        parse_spell("mp3:16kbps")
