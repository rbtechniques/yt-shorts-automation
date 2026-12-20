"""Generate dramatic comic-book foley SFX and dark cinematic tension beds locally."""
from pathlib import Path
import numpy as np
import soundfile as sf

SFX_DIR = Path(__file__).resolve().parent.parent / "assets" / "sfx"
SR = 44100


def _norm(arr: np.ndarray, peak: float = 0.85) -> np.ndarray:
    m = float(np.max(np.abs(arr))) or 1.0
    return (arr / m * peak).astype(np.float32)


def make_impact_hit(dur: float = 0.75) -> np.ndarray:
    """Heavy comic-book cinematic slam (sub drop + crisp transient)."""
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    rng = np.random.default_rng(101)
    sub_f = np.linspace(155, 36, len(t))
    sub = np.sin(2 * np.pi * np.cumsum(sub_f) / SR) * np.exp(-t * 6.5)
    snap = rng.normal(0, 1, len(t)) * np.exp(-t * 42.0)
    metallic = np.sin(2 * np.pi * 420 * t) * np.exp(-t * 18.0) * 0.35
    return _norm(sub * 1.1 + snap * 0.8 + metallic, 0.90)


def make_page_turn(dur: float = 0.24) -> np.ndarray:
    """Crisp comic page swipe / whoosh."""
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    rng = np.random.default_rng(202)
    noise = rng.normal(0, 1, len(t))
    # High-frequency paper rustle via short differencing + smooth envelope
    diff = np.diff(noise, prepend=noise[0])
    env = (np.sin(np.pi * t / dur) ** 1.4) * np.exp(-t * 4.0)
    tonal = 0.2 * np.sin(2 * np.pi * np.cumsum(np.linspace(320, 920, len(t))) / SR)
    return _norm((diff * 0.9 + tonal) * env, 0.75)


def make_glitch_sting(dur: float = 0.42) -> np.ndarray:
    """Shock reveal sting for hook & climax uncensor."""
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    rng = np.random.default_rng(303)
    fm = np.sin(2 * np.pi * 220 * t + 4.0 * np.sin(2 * np.pi * 38 * t))
    hi = np.sin(2 * np.pi * 880 * t) * 0.45
    grit = rng.normal(0, 0.3, len(t)) * ((np.sin(2 * np.pi * 24 * t) > 0).astype(float))
    env = np.exp(-t * 5.2) * (1.0 - np.exp(-t * 90.0))
    return _norm((fm + hi + grit) * env, 0.82)


def make_tension_bed(dur: float = 16.0) -> np.ndarray:
    """Dark cinematic synth pulse + subtle ticking clock tension bed (116 BPM)."""
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    # Deep minor drone (D1 + A1 + F2)
    drone = (
        0.55 * np.sin(2 * np.pi * 36.71 * t)
        + 0.30 * np.sin(2 * np.pi * 55.00 * t)
        + 0.16 * np.sin(2 * np.pi * 87.31 * t)
    )
    # Slow cinematic LFO swell
    swell = 0.65 + 0.35 * np.sin(2 * np.pi * 0.25 * t)
    bed = drone * swell

    # Subtle pulsing sub-kick + high tension tick at 116 BPM (half-beat ticks)
    step = 60.0 / 116.0 / 2.0
    idx = 0
    while idx * step < dur:
        pos = int(idx * step * SR)
        if idx % 2 == 0:
            # Deep heartbeat thump
            klen = min(int(0.16 * SR), len(t) - pos)
            kt = np.arange(klen) / SR
            kf = np.linspace(95, 38, klen)
            thump = np.sin(2 * np.pi * np.cumsum(kf) / SR) * np.exp(-kt * 16.0)
            bed[pos:pos + klen] += thump * 0.45
        else:
            # Crisp clock tick
            tlen = min(int(0.03 * SR), len(t) - pos)
            tt = np.arange(tlen) / SR
            tick = np.sin(2 * np.pi * 2400 * tt) * np.exp(-tt * 140.0)
            bed[pos:pos + tlen] += tick * 0.22
        idx += 1

    # Loop-friendly short fade at edges
    fade = int(0.05 * SR)
    ramp = np.linspace(0.0, 1.0, fade)
    bed[:fade] *= ramp
    bed[-fade:] *= ramp[::-1]
    return _norm(bed, 0.72)


def make_comic_bgm(dur: float = 16.0) -> np.ndarray:
    """Dark cinematic minor-key synth pad + soft pluck arp + light pulse (120 BPM, 8-bar loop)."""
    t = np.linspace(0, dur, int(SR * dur), endpoint=False)
    bpm = 120.0
    beat = 60.0 / bpm          # 0.5s
    bar = beat * 4.0           # 2.0s (16s = exactly 8 bars)

    # 4-bar chord progression repeated twice: Dm -> Bb -> Gm -> A
    chords = [
        (146.83, 174.61, 220.00),  # Dm  (D3, F3, A3)
        (116.54, 146.83, 174.61),  # Bb  (Bb2, D3, F3)
        (98.00, 116.54, 146.83),   # Gm  (G2, Bb2, D3)
        (110.00, 138.59, 164.81),  # A   (A2, C#3, E3)
    ]

    pad = np.zeros_like(t)
    bass = np.zeros_like(t)
    arp = np.zeros_like(t)

    for b_idx in range(int(dur / bar)):
        c = chords[b_idx % len(chords)]
        s = int(b_idx * bar * SR)
        e = min(len(t), int((b_idx + 1) * bar * SR))
        lt = t[s:e] - t[s]
        bar_len = len(lt)

        # Smooth crossfade envelope per bar so chord changes never click
        fade = min(int(0.08 * SR), bar_len // 4)
        c_env = np.ones(bar_len, dtype=np.float64)
        c_env[:fade] = np.linspace(0.0, 1.0, fade)
        c_env[-fade:] = np.linspace(1.0, 0.0, fade)

        # Warm harmonic pad (rich enough to hear on phone speakers, soft enough under voice)
        bar_pad = np.zeros(bar_len, dtype=np.float64)
        for freq in c:
            bar_pad += (
                0.55 * np.sin(2 * np.pi * freq * lt)
                + 0.25 * np.sin(2 * np.pi * (freq * 2.0) * lt + 0.4)
                + 0.10 * np.sin(2 * np.pi * (freq * 3.0) * lt)
            )
        # Gentle breathing LFO
        lfo = 0.78 + 0.22 * np.sin(2 * np.pi * 0.5 * lt)
        pad[s:e] += bar_pad * c_env * lfo * 0.28

        # Subtle root bass octave below
        root = c[0] * 0.5
        bass[s:e] += (0.75 * np.sin(2 * np.pi * root * lt) + 0.35 * np.sin(2 * np.pi * (root * 2.0) * lt)) * c_env * 0.32

        # Soft 8th-note melodic pluck arpeggio one octave up
        eighth = beat * 0.5
        arp_notes = [c[0] * 2.0, c[1] * 2.0, c[2] * 2.0, c[1] * 2.0]
        for step_i in range(8):
            ns = s + int(step_i * eighth * SR)
            if ns >= e:
                break
            nlen = min(int(0.32 * SR), e - ns)
            nt = np.arange(nlen) / SR
            nf = arp_notes[step_i % len(arp_notes)]
            pluck = (np.sin(2 * np.pi * nf * nt) + 0.3 * np.sin(2 * np.pi * nf * 2.0 * nt)) * np.exp(-nt * 8.5)
            pluck *= (1.0 - np.exp(-nt * 120.0))
            arp[ns:ns + nlen] += pluck * 0.22

    # Light rhythmic pulse (soft low kick on beats + muted tick on offbeats)
    perc = np.zeros_like(t)
    n_beats = int(dur / beat)
    for bi in range(n_beats):
        pos = int(bi * beat * SR)
        klen = min(int(0.14 * SR), len(t) - pos)
        kt = np.arange(klen) / SR
        kf = np.linspace(92, 40, klen)
        perc[pos:pos + klen] += np.sin(2 * np.pi * np.cumsum(kf) / SR) * np.exp(-kt * 18.0) * 0.26

        off = pos + int((beat * 0.5) * SR)
        if off < len(t):
            hlen = min(int(0.025 * SR), len(t) - off)
            ht = np.arange(hlen) / SR
            rng = np.random.default_rng(700 + bi)
            hat = np.diff(rng.normal(0, 1, hlen), prepend=0.0) * np.exp(-ht * 130.0)
            perc[off:off + hlen] += hat * 0.06

    mix = pad + bass + arp + perc
    fade_edge = int(0.04 * SR)
    ramp = np.linspace(0.0, 1.0, fade_edge)
    mix[:fade_edge] *= ramp
    mix[-fade_edge:] *= ramp[::-1]
    return _norm(mix, 0.68)


def ensure_comic_sfx() -> dict[str, str]:
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    builders = {
        "impact_hit": make_impact_hit,
        "page_turn": make_page_turn,
        "glitch_sting": make_glitch_sting,
        "tension_bed": make_tension_bed,
        "comic_bgm": make_comic_bgm,
    }
    out = {}
    for name, fn in builders.items():
        p = SFX_DIR / f"{name}.wav"
        if not p.exists():
            sf.write(str(p), fn(), SR)
        out[name] = str(p)
    return out


if __name__ == "__main__":
    paths = ensure_comic_sfx()
    for k, v in paths.items():
        print(f"{k}: {v}")
