"""Synthetic demo stems so the pipeline runs without any proprietary assets.

* music: a dense, loudly mastered "library track" (pads, bass, drums, bright arpeggio)
  that deliberately occupies the speech band. The demo version is also made "tinny"
  (low end rolled off, top end boosted) to mimic the problem being solved.
* reference_ad.wav: a stand-in "good-sounding reference ad": the same kind of track with a
  full, warm tonal balance under a different VO read. Swap in a real reference ad you like.
* sfx: whoosh, impact, riser.
* vo: macOS `say` text-to-speech (falls back to a synthetic vowel buzz elsewhere).
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from . import dsp

SR = 48_000
RNG = np.random.default_rng(7)


def _t(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * SR)) / SR


def _saw(freq, t):
    return 2 * ((freq * t) % 1.0) - 1


def _env(n, attack, decay):
    t = np.arange(n) / SR
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


def make_music(duration: float = 32.0, bpm: float = 104, master_lufs: float = -9.0, tone: str = "neutral") -> np.ndarray:
    t = _t(duration)
    n = len(t)
    beat = 60 / bpm
    bar = 4 * beat
    # I–V–vi–IV in C (Hz roots)
    chords = [[261.63, 329.63, 392.0], [196.0, 246.94, 293.66], [220.0, 261.63, 329.63], [174.61, 220.0, 261.63]]
    pad = np.zeros((n, 2))
    bass = np.zeros(n)
    arp = np.zeros(n)
    for i in range(int(np.ceil(duration / bar))):
        chord = chords[i % 4]
        s, e = int(i * bar * SR), min(n, int((i + 1) * bar * SR))
        tt = t[s:e]
        for j, f in enumerate(chord):
            for det, ch in ((0.997, 0), (1.003, 1)):
                pad[s:e, ch] += 0.12 * _saw(f * det, tt)
        bass[s:e] += 0.5 * np.sin(2 * np.pi * chord[0] / 2 * tt) + 0.15 * _saw(chord[0] / 2, tt)
        # bright 16th-note arpeggio, squarely in the 1–4 kHz speech band
        step = beat / 4
        for k in range(16):
            ss = s + int(k * step * SR)
            ee = min(e, ss + int(step * 0.9 * SR))
            if ss >= e:
                break
            f = chord[k % 3] * 4
            seg = np.sign(np.sin(2 * np.pi * f * t[ss:ee]))
            arp[ss:ee] += 0.18 * seg * _env(ee - ss, 0.002, 0.08)
    pad = dsp.biquad(pad, SR, "lowpass", 3500)
    # drums
    drums = np.zeros(n)
    kick_n = int(0.25 * SR)
    kt = np.arange(kick_n) / SR
    kick = np.sin(2 * np.pi * (50 + 90 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 12)
    snare_n = int(0.18 * SR)
    snare = RNG.standard_normal(snare_n) * _env(snare_n, 0.001, 0.05) * 0.6
    hat_n = int(0.05 * SR)
    hat = dsp.biquad(RNG.standard_normal(hat_n), SR, "highpass", 7000)[:, 0] * _env(hat_n, 0.0005, 0.015) * 0.35
    for b in range(int(duration / beat)):
        p = int(b * beat * SR)
        for sample, cond in ((kick, b % 2 == 0), (snare, b % 2 == 1)):
            if cond:
                m = min(len(sample), n - p)
                drums[p:p + m] += sample[:m]
        for h in (0, 0.5):
            q = p + int(h * beat * SR)
            m = min(hat_n, n - q)
            if m > 0:
                drums[q:q + m] += hat[:m]
    mono = bass + drums
    music = pad + mono[:, None] + np.stack([arp * 0.8, arp], axis=1)
    if tone == "tinny":    # thin + harsh: library track with no low end and a hyped top
        for _ in range(2):
            music = dsp.biquad(music, SR, "highpass", 280)
        music = dsp.biquad(music, SR, "highshelf", 4000, gain_db=5.0)
    elif tone == "warm":   # full low end, smooth top
        music = dsp.biquad(music, SR, "lowshelf", 120, gain_db=3.0)
        music = dsp.biquad(music, SR, "highshelf", 6000, gain_db=-2.0)
    music = np.tanh(1.5 * music) / 1.5  # crude "loud master" saturation
    meter = pyln.Meter(SR)
    music = pyln.normalize.loudness(music, meter.integrated_loudness(music), master_lufs)
    music, _ = dsp.lookahead_limiter(music, SR, -0.3)
    return music


def make_whoosh(length: float = 1.2, peak_at: float = 0.7) -> np.ndarray:
    n = int(length * SR)
    noise = RNG.standard_normal((n, 2))
    out = np.zeros((n, 2))
    # sweep a band-pass upward by processing in short blocks
    blocks = 24
    for i in range(blocks):
        s, e = i * n // blocks, (i + 1) * n // blocks
        f = 300 * (12 ** (i / blocks))
        out[s:e] = dsp.bandpass(noise[s:e], SR, f * 0.7, min(f * 1.6, 20000))
    t = np.arange(n) / SR
    env = np.exp(-((t - peak_at) ** 2) / (2 * 0.18 ** 2))
    return out * env[:, None] * 0.8


def make_impact(length: float = 1.5) -> np.ndarray:
    n = int(length * SR)
    t = np.arange(n) / SR
    sub = np.sin(2 * np.pi * (40 + 60 * np.exp(-t * 25)) * t) * np.exp(-t * 3.5)
    click = RNG.standard_normal(n) * np.exp(-t * 60) * 0.5
    body = dsp.biquad(RNG.standard_normal(n), SR, "lowpass", 900)[:, 0] * np.exp(-t * 8) * 0.6
    y = sub + click + body
    return np.stack([y, y], axis=1) * 0.8


def make_riser(length: float = 2.5) -> np.ndarray:
    n = int(length * SR)
    t = np.arange(n) / SR
    freq = 200 * (8 ** (t / length))
    phase = 2 * np.pi * np.cumsum(freq) / SR
    tone = 0.3 * _saw(1, phase / (2 * np.pi))
    noise = dsp.biquad(RNG.standard_normal(n), SR, "highpass", 2000)[:, 0] * 0.4
    env = (t / length) ** 2
    y = (tone + noise) * env
    return np.stack([y, y * 0.95], axis=1)


def make_vo_line(text: str, voice: str = "Samantha") -> np.ndarray:
    """Text-to-speech via macOS `say`; returns mono at SR, peak around -6 dBFS like a raw read."""
    if shutil.which("say"):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "line.wav"
            cmd = ["say", "-v", voice, "-o", str(path), "--file-format=WAVE", f"--data-format=LEI16@{SR}", text]
            if subprocess.run(cmd, capture_output=True).returncode != 0:
                cmd = ["say", "-o", str(path), "--file-format=WAVE", f"--data-format=LEI16@{SR}", text]
                subprocess.run(cmd, check=True, capture_output=True)
            y, sr = sf.read(path, always_2d=True)
            assert sr == SR
    else:  # crude stand-in so the pipeline still runs on non-macOS machines
        dur = 0.08 * len(text.split()) * 4
        t = _t(dur)
        y = (_saw(140 + 20 * np.sin(2 * np.pi * 3 * t), t) * (np.sin(2 * np.pi * 4 * t) > -0.3))[:, None]
        y = dsp.bandpass(y, SR, 200, 3500)
    y = y / max(np.abs(y).max(), 1e-9) * dsp.db_to_lin(-6)
    return y


REFERENCE_LINES = [
    (1.0, "Some things are worth slowing down for."),
    (7.0, "A better way to plan the week ahead."),
    (14.0, "Built for the way you actually live."),
    (21.0, "Try it free today."),
]


def make_reference_ad(duration: float = 30.0) -> np.ndarray:
    """Stand-in reference: warm full-range bed under a VO, balanced and mastered (-14 LUFS)."""
    from . import mix as M
    n = int(duration * SR)
    vo = np.zeros((n, 2))
    for start, text in REFERENCE_LINES:
        M._place(vo, dsp.to_stereo(make_vo_line(text, voice="Samantha")), int(start * SR))
    stems = M.Stems(vo=vo, music=dsp.fit_length(make_music(duration + 2, bpm=96, tone="warm"), n),
                    sfx=np.zeros((n, 2)))
    out, _, _ = M.automix(stems, "social", reference=None)
    return out


def write_demo_assets(out_dir: Path, edl: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    sf.write(out_dir / "music.wav", make_music(edl["duration"] + 2, tone="tinny"), SR, subtype="PCM_24")
    sf.write(out_dir / "whoosh.wav", make_whoosh(), SR, subtype="PCM_24")
    sf.write(out_dir / "impact.wav", make_impact(), SR, subtype="PCM_24")
    sf.write(out_dir / "riser.wav", make_riser(), SR, subtype="PCM_24")
    for line in edl["vo"]:
        sf.write(out_dir / line["file"], make_vo_line(line["text"]), SR, subtype="PCM_24")
    sf.write(out_dir / "reference_ad.wav", make_reference_ad(), SR, subtype="PCM_24")
