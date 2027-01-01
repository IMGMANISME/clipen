"""Where somebody speaks in a shot that is heard and nobody wrote down what: told from the sound of the lines that were understood in
the same clip. Where nothing of it was understood there is nothing to go by, and a room full of people is not told from one of them:
nothing is said about those."""

from __future__ import annotations

import subprocess

from . import footage

RATE = 16000
STEP = 800  # 50 ms
SHORTEST = 0.8


def told(path, start, seconds):
    """[(how loud, how voiced)] of every 50 ms of a clip's sound: in the band of a voice, and how much it goes with one tone of one."""
    return measured(samples(path, start, seconds))


def samples(path, start, seconds):
    """A stretch of a file's sound, RATE a second."""
    import numpy as np

    done = subprocess.run(
        [footage.ffmpeg(), "-v", "error", "-nostdin", "-ss", f"{max(0, start):.3f}", "-t", f"{seconds:.3f}", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
        capture_output=True,
        timeout=60 + seconds,
    )
    return np.frombuffer(done.stdout[: len(done.stdout) // 4 * 4], np.float32)


def measured(sound):
    import numpy as np

    count = max(0, (len(sound) - 1024) // STEP + 1)
    if not count:
        return np.zeros((0, 2))
    rows = np.lib.stride_tricks.sliding_window_view(sound, 1024)[::STEP][:count] * np.hanning(1024)
    power = np.abs(np.fft.rfft(rows, 2048)) ** 2
    hertz = RATE / 2048
    loud = 10 * np.log10(power[:, int(300 / hertz) : int(3400 / hertz)].sum(1) + 1e-9)
    low = power.copy()
    low[:, int(1200 / hertz) :] = 0
    same = np.fft.irfft(low)[:, : RATE // 80]
    voiced = same[:, RATE // 350 :].max(1) / (same[:, 0] + 1e-9)
    return np.stack([loud, voiced], 1)


def unwritten(rows, understood, known):
    """[(from, to)] in seconds of rows (told()) where somebody speaks as in the lines that were understood. understood: those lines;
    known: everything that was heard, understood or not."""
    import numpy as np

    if not len(rows):
        return []
    second = np.arange(len(rows)) * STEP / RATE
    among = lambda spans, room=0.0: np.any([(second >= a - room) & (second < b + room) for a, b in spans], axis=0) if spans else np.zeros(len(rows), bool)
    loud, voiced = rows.T
    said = among(understood) & (voiced > 0.45)
    if said.sum() < 12:
        return []
    usual, quiet = np.median(loud[said]), np.percentile(loud, 15)
    speaks = (loud > max(usual - 7, quiet + 10)) & (voiced > 0.45) & ~among(known, 0.25)
    found = []
    for n in np.flatnonzero(speaks):
        if found and n - found[-1][-1] <= 9 and not among(known)[found[-1][-1] : n].any():
            found[-1].append(n)
        else:
            found.append([n])
    wide = lambda run: (run[-1] - run[0] + 1) * STEP / RATE
    return [(float(second[r[0]]), float(second[r[-1]] + STEP / RATE)) for r in found if wide(r) >= SHORTEST and len(r) / (r[-1] - r[0] + 1) >= 0.4]


def places(film, book, clips):
    """What is heard in the film and stands in no caption (captions.spoken()), with where somebody speaks and no word of it was caught:
    "voice". Only for a film that has captions."""
    from . import captions

    left = captions.spoken(film, book)[2]
    if not film.captions and not left:
        return left
    heard = {}
    for shot, clip, speed, start in captions._heard(film, book):
        if (speech := captions.speech_of(book, clip)) is None or (source := clips.get(clip)) is None or not source.sound:
            continue
        if clip not in heard:
            # Of a very long clip as much as lies around what is played of it.
            begins, long = (0.0, source.seconds) if source.seconds <= 600 else (max(0.0, start - 240), 480 + shot.seconds * speed)
            understood = [(a - begins, b - begins) for a, b, _, *more in speech if not (more and more[0])]
            heard[clip] = [(a + begins, b + begins) for a, b in unwritten(told(source.path, begins, long), understood, [(a - begins, b - begins) for a, b, *_ in speech])]
        for a, b in heard[clip]:
            x, y = max(0.0, (a - start) / speed), min(shot.seconds, (b - start) / speed)
            if y - x >= SHORTEST / 2:
                left.append(captions._place(shot, clip, start, speed, x, y, "voice"))
    return captions._merged(captions._not_there(film, left))
