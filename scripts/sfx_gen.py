"""Generate crisp royalty-free foley SFX and an upbeat synth outro bed locally."""
from pathlib import Path
import numpy as np
import soundfile as sf

SFX_DIR = Path(__file__).resolve().parent.parent / "assets" / "sfx"
SR = 44100


def _norm(arr: np.ndarray, peak: float = 0.85) -> np.ndarray:
    m = np.max(np.abs(arr)) or 1.0
    return (arr / m * peak).astype(np.float32)


def make_whoosh(dur: float = 0.32) -> np.ndarray:
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 1, len(t))
    # Simple sweeping low-pass via moving window + tonal sweep
    env = np.sin(np.pi * t / dur) ** 1.6
    kernel_sizes = np.linspace(18, 3, len(t)).astype(int)
    out = np.zeros_like(t)
    csum = np.cumsum(np.insert(noise, 0, 0))
    for i, k in enumerate(kernel_sizes):
        lo = max(0, i - k)
        out[i] = (csum[i + 1] - csum[lo]) / (i + 1 - lo)
    sweep = 0.25 * np.sin(2 * np.pi * np.cumsum(np.linspace(180, 620, len(t))) / SR)
    return _norm((out * 1.8 + sweep) * env, 0.80)


def make_pop(dur: float = 0.11) -> np.ndarray:
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    freqs = np.linspace(540, 140, len(t))
    phase = 2 * np.pi * np.cumsum(freqs) / SR
    env = np.exp(-t * 36.0)
    return _norm(np.sin(phase) * env, 0.78)


def make_boom(dur: float = 1.15) -> np.ndarray:
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    rng = np.random.default_rng(7)
    sub_freqs = np.linspace(115, 32, len(t))
    sub = np.sin(2 * np.pi * np.cumsum(sub_freqs) / SR) * np.exp(-t * 4.2)
    crack = rng.normal(0, 1, len(t)) * np.exp(-t * 9.5)
    # Smooth crack slightly
    rumble = np.convolve(crack, np.ones(12) / 12, mode="same")
    return _norm(sub * 0.95 + rumble * 0.75, 0.90)


def make_riser(dur: float = 1.2) -> np.ndarray:
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    freqs = np.linspace(180, 1100, len(t))
    phase = 2 * np.pi * np.cumsum(freqs) / SR
    env = (t / dur) ** 2.0 * np.exp(-np.maximum(0, t - (dur - 0.08)) * 25.0)
    tone = np.sin(phase) + 0.35 * np.sin(2 * phase)
    return _norm(tone * env, 0.70)


def make_outro_beat(dur: float = 4.0) -> np.ndarray:
    """Upbeat 130 BPM synth bass + kick + clap loop for comedic dance outro."""
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    beat_sec = 60.0 / 130.0
    out = np.zeros_like(t)

    # Kick on every beat
    b_idx = 0
    while b_idx * beat_sec < dur:
        start = int(b_idx * beat_sec * SR)
        k_len = min(int(0.18 * SR), len(t) - start)
        kt = np.arange(k_len) / SR
        k_freq = np.linspace(140, 46, k_len)
        kick = np.sin(2 * np.pi * np.cumsum(k_freq) / SR) * np.exp(-kt * 18.0)
        out[start:start + k_len] += kick * 0.9

        # Off-beat bright synth stab
        off = start + int((beat_sec / 2) * SR)
        if off < len(t):
            s_len = min(int(0.16 * SR), len(t) - off)
            st = np.arange(s_len) / SR
            notes = [261.63, 329.63, 392.00, 523.25]
            f = notes[b_idx % len(notes)]
            stab = (np.sin(2 * np.pi * f * st) + 0.5 * np.sin(2 * np.pi * f * 1.5 * st)) * np.exp(-st * 12.0)
            out[off:off + s_len] += stab * 0.45
        b_idx += 1

    # Subtle background bass pulse across whole clip
    bass = 0.25 * np.sin(2 * np.pi * 65.41 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * (1.0 / beat_sec) * t))
    return _norm(out + bass, 0.80)


def ensure_all() -> dict[str, str]:
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    builders = {
        "whoosh": make_whoosh,
        "pop": make_pop,
        "boom": make_boom,
        "riser": make_riser,
        "outro_beat": make_outro_beat,
    }
    paths = {}
    for name, fn in builders.items():
        p = SFX_DIR / f"{name}.wav"
        if not p.exists():
            sf.write(str(p), fn(), SR)
        paths[name] = str(p)
    return paths


if __name__ == "__main__":
    result = ensure_all()
    for k, v in result.items():
        print(f"{k}: {v}")
