"""Sounds to try things with, all made here: somebody who speaks (as far as its sound goes), songs, a bell, rain."""

import wave

import numpy as np

RATE = 48000
_VOWELS = [(730, 1090, 2440), (270, 2290, 3010), (300, 870, 2240), (530, 1840, 2480), (570, 840, 2410)]


def save(path, sound, peak=0.6):
    sound = sound / np.abs(sound).max() * peak
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((sound * 32767).astype("<i2").tobytes())


def _through(sound, hertz, wide):
    """A sound as it rings in one room of a throat."""
    t = np.arange(min(len(sound), 4000))
    fades = np.exp(-np.pi * wide / RATE)
    rings = fades**t * np.sin(2 * np.pi * hertz / RATE * (t + 1)) / np.sin(2 * np.pi * hertz / RATE) * (1 - fades)
    count = len(sound) + len(rings)
    return np.fft.irfft(np.fft.rfft(sound, count) * np.fft.rfft(rings, count), count)[: len(sound)]


def _syllable(rng, tone, seconds):
    t = np.arange(int(seconds * RATE)) / RATE
    way = np.cumsum(tone * (1 + 0.12 * np.sin(np.pi * t / seconds * rng.uniform(0.5, 1.5) + rng.uniform(0, 3)))) / RATE
    knocks = (np.diff(np.floor(way), prepend=0) > 0) * 1.0
    voice = sum(_through(knocks, hertz, 80 + 20 * k) / (k + 1) for k, hertz in enumerate(_VOWELS[rng.integers(5)]))
    voice *= np.clip(np.minimum(t / 0.03, (seconds - t) / 0.05), 0, 1)
    count = int(0.05 * RATE)
    return np.concatenate([rng.normal(size=count) * np.hanning(count) * voice.std() * 0.6, voice])


def speech(lines, tone=130, seed=1, gap=0.6):
    """(the sound, [(from, to)] of each line). lines: how many syllables each has."""
    rng = np.random.default_rng(seed)
    out, spans = [np.zeros(int(0.4 * RATE))], []
    for count in lines:
        begins = sum(map(len, out)) / RATE
        out += [_syllable(rng, tone, rng.uniform(0.11, 0.2)) for _ in range(count)]
        spans.append((round(begins, 2), round(sum(map(len, out)) / RATE, 2)))
        out.append(np.zeros(int(gap * RATE)))
    whole = np.concatenate(out)
    return whole + rng.normal(size=len(whole)) * whole.std() * 0.01, spans


def song(seconds, bpm=100, drums=True):
    count, beat, rng = int(seconds * RATE), 60 / bpm, np.random.default_rng(0)
    whole = np.zeros(count)
    for k in range(int(seconds / (beat * 4)) + 1):
        a = int(k * beat * 4 * RATE)
        t = np.arange(max(0, min(count - a, int(beat * 4 * RATE)))) / RATE
        for hertz in ((220, 277, 330), (196, 247, 294), (174, 220, 262), (196, 247, 330))[k % 4]:
            whole[a : a + len(t)] += 0.15 * np.sin(2 * np.pi * hertz * t) * np.exp(-t * 0.4)
    for k in range(int(seconds / beat) if drums else 0):
        a = int(k * beat * RATE)
        t = np.arange(min(count - a, int(0.2 * RATE))) / RATE
        whole[a : a + len(t)] += 0.6 * np.sin(2 * np.pi * (60 + 60 * np.exp(-t * 30)) * t) * np.exp(-t * 18) if k % 2 == 0 else 0.3 * rng.normal(size=len(t)) * np.exp(-t * 25)
    return whole


def bell(quiet=0.25):
    """A bell that is struck after a quiet moment."""
    t = np.arange(int(1.4 * RATE)) / RATE
    return np.concatenate([np.zeros(int(quiet * RATE)), sum(np.sin(2 * np.pi * hertz * t) * np.exp(-t * (3 + k)) for k, hertz in enumerate((880, 1320, 2640)))])


def rain(seconds=30):
    return np.random.default_rng(4).normal(size=int(seconds * RATE))
