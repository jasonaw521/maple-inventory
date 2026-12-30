"""
Scan sounds: soft chimes made in code (numpy sine tones with bell-like fades),
played in the background so scanning never pauses.

Sounds: start, read, unread, finish, error, moved. Drop your own WAV file named
like that (e.g. sounds/finish.wav) into the sounds folder to use it instead.
Volume is 0-100. Windows only (winsound, part of Python). Functions only.
"""

import io
import tempfile
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
CUSTOM_DIR = HERE / "sounds"
RATE = 44100
NAMES = ("start", "read", "unread", "finish", "error", "moved", "deal")

# Each sound: list of notes (start seconds, frequency Hz, length seconds, loudness 0-1).
NOTES = {
    "start": [(0.00, 659.3, 0.35, 0.8), (0.09, 987.8, 0.45, 0.8)],             # E5 -> B5, rising
    "read": [(0.00, 1318.5, 0.14, 0.55)],                                     # soft E6 pop
    "unread": [(0.00, 523.3, 0.10, 0.6), (0.11, 523.3, 0.12, 0.6)],           # low double tap
    "finish": [(0.00, 784.0, 0.30, 0.75), (0.11, 659.3, 0.30, 0.75),
               (0.22, 523.3, 0.65, 0.85)],                                    # G5 E5 C5, resolving
    "error": [(0.00, 329.6, 0.28, 0.6)],                                      # one soft low E4
    "moved": [(0.00, 880.0, 0.20, 0.6), (0.12, 659.3, 0.30, 0.6)],            # A5 -> E5, a "notice"
    "deal": [(0.00, 1046.5, 0.18, 0.6), (0.08, 1318.5, 0.18, 0.6),
             (0.16, 1568.0, 0.40, 0.7)],                                      # C6 E6 G6: a deal
}
LOUDEST = 0.5          # peak level at volume 100 (of full scale), so it's never harsh

CACHE_DIR = Path(tempfile.gettempdir()) / "maple-inventory-sounds"
_cache = {}            # (name, volume) -> WAV file made this run


def tone(frequency, seconds):
    """One bell-like note: quick fade-in, smooth decay, a little shimmer from overtones."""
    t = np.arange(int(RATE * seconds)) / RATE
    wave_ = (np.sin(2 * np.pi * frequency * t)
             + 0.25 * np.sin(2 * np.pi * 2 * frequency * t) * np.exp(-t * 18)
             + 0.08 * np.sin(2 * np.pi * 3.01 * frequency * t) * np.exp(-t * 30))
    attack = np.minimum(t / 0.006, 1.0)
    decay = np.exp(-t * 5.0 / seconds)
    tail = np.minimum((seconds - t) / 0.02, 1.0)          # no click at the end
    return wave_ * attack * decay * tail


def make(name, volume=70):
    """Samples (float, -1..1) for one sound at the given volume (0-100)."""
    notes = NOTES[name]
    length = max(start + seconds for start, _, seconds, _ in notes)
    out = np.zeros(int(RATE * length) + 1)
    for start, frequency, seconds, loudness in notes:
        note = tone(frequency, seconds) * loudness
        i = int(RATE * start)
        out[i:i + len(note)] += note
    peak = np.abs(out).max() or 1.0
    return out / peak * LOUDEST * max(0, min(volume, 100)) / 100 * max(n[3] for n in notes)


def to_wav(samples):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


def custom_wav(name, volume):
    """Your own sounds/<name>.wav at the given volume (16-bit WAVs are scaled; other
    formats play as they are), or None if there isn't one."""
    path = CUSTOM_DIR / f"{name}.wav"
    if not path.is_file():
        return None
    data = path.read_bytes()
    try:
        with wave.open(io.BytesIO(data)) as f:
            if f.getsampwidth() != 2:
                return data
            params, frames = f.getparams(), f.readframes(f.getnframes())
        samples = np.frombuffer(frames, dtype="<i2").astype(float) * (volume / 100)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setparams(params)
            out.writeframes(np.clip(samples, -32768, 32767).astype("<i2").tobytes())
        return buffer.getvalue()
    except (wave.Error, EOFError):
        return data


def wav_bytes(name, volume=70):
    return custom_wav(name, volume) or to_wav(make(name, volume))


def wav_file(name, volume=70):
    """Path of a WAV file for the sound (made once per volume, in the temp folder:
    winsound can only play in the background from a file)."""
    key = (name, int(volume))
    path = _cache.get(key)
    if path is None or not path.is_file():
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = CACHE_DIR / f"{name}_{int(volume)}.wav"
        path.write_bytes(wav_bytes(name, volume))
        _cache[key] = path
    return path


def play(name, volume=70):
    """Play a sound in the background (returns at once; a new sound cuts off the last)."""
    if volume <= 0 or name not in NOTES:
        return
    try:
        import winsound
        winsound.PlaySound(str(wav_file(name, volume)), winsound.SND_FILENAME
                           | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except (ImportError, RuntimeError, OSError):
        pass                                   # no sound device: scanning carries on


def forget_cache():
    """Call after changing files in the sounds folder."""
    _cache.clear()
