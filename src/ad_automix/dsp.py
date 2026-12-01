"""Small, dependency-light DSP building blocks (numpy/scipy only).

Audio arrays are float32/float64 shaped (n_samples, n_channels).
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import lfilter, resample_poly


def as_2d(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return x[:, None] if x.ndim == 1 else x


def to_stereo(x: np.ndarray) -> np.ndarray:
    x = as_2d(x)
    return np.repeat(x, 2, axis=1) if x.shape[1] == 1 else x[:, :2]


def db_to_lin(db):
    return 10.0 ** (np.asarray(db) / 20.0)


def lin_to_db(x, floor=-120.0):
    return np.maximum(20.0 * np.log10(np.maximum(np.abs(x), 1e-12)), floor)


# ---------------------------------------------------------------- biquads (RBJ cookbook)

def _biquad(kind: str, f0: float, sr: int, q: float = 0.707, gain_db: float = 0.0):
    a_ = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * f0 / sr
    cw, sw = np.cos(w0), np.sin(w0)
    alpha = sw / (2 * q)
    if kind == "peak":
        b = [1 + alpha * a_, -2 * cw, 1 - alpha * a_]
        a = [1 + alpha / a_, -2 * cw, 1 - alpha / a_]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "lowpass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind in ("lowshelf", "highshelf"):
        sq = 2 * np.sqrt(a_) * alpha
        if kind == "lowshelf":
            b = [a_ * ((a_ + 1) - (a_ - 1) * cw + sq), 2 * a_ * ((a_ - 1) - (a_ + 1) * cw),
                 a_ * ((a_ + 1) - (a_ - 1) * cw - sq)]
            a = [(a_ + 1) + (a_ - 1) * cw + sq, -2 * ((a_ - 1) + (a_ + 1) * cw),
                 (a_ + 1) + (a_ - 1) * cw - sq]
        else:
            b = [a_ * ((a_ + 1) + (a_ - 1) * cw + sq), -2 * a_ * ((a_ - 1) + (a_ + 1) * cw),
                 a_ * ((a_ + 1) + (a_ - 1) * cw - sq)]
            a = [(a_ + 1) - (a_ - 1) * cw + sq, 2 * ((a_ - 1) - (a_ + 1) * cw),
                 (a_ + 1) - (a_ - 1) * cw - sq]
    else:
        raise ValueError(kind)
    b, a = np.array(b), np.array(a)
    return b / a[0], a / a[0]


def biquad(x: np.ndarray, sr: int, kind: str, f0: float, q: float = 0.707, gain_db: float = 0.0):
    b, a = _biquad(kind, f0, sr, q, gain_db)
    return lfilter(b, a, as_2d(x), axis=0)


def bandpass(x: np.ndarray, sr: int, lo: float, hi: float):
    y = biquad(x, sr, "highpass", lo)
    y = biquad(y, sr, "highpass", lo)
    y = biquad(y, sr, "lowpass", hi)
    return biquad(y, sr, "lowpass", hi)


# ---------------------------------------------------------------- loudness helpers

def k_weight(x: np.ndarray, sr: int) -> np.ndarray:
    """ITU-R BS.1770 K-weighting (coefficients derived for any sample rate)."""
    # Stage 1: high shelf (~+4 dB above ~1.5 kHz); Stage 2: RLB high-pass (~38 Hz).
    y = biquad(x, sr, "highshelf", 1681.97, q=0.7072, gain_db=3.99984)
    return biquad(y, sr, "highpass", 38.135, q=0.5003)


def short_term_loudness(x: np.ndarray, sr: int, window_s: float = 0.4, hop_s: float = 0.1):
    """Momentary (0.4 s) or short-term (3 s) loudness track in LUFS, plus frame centre times."""
    y = k_weight(x, sr)
    power = (y ** 2).sum(axis=1)
    win, hop = int(window_s * sr), int(hop_s * sr)
    csum = np.concatenate([[0.0], np.cumsum(power)])
    starts = np.arange(0, max(len(power) - win, 0) + 1, hop)
    ms = (csum[starts + win] - csum[starts]) / win
    lufs = -0.691 + 10 * np.log10(np.maximum(ms, 1e-12))
    return lufs, (starts + win / 2) / sr


def true_peak_track(x: np.ndarray, oversample: int = 4) -> np.ndarray:
    """Per-sample max abs value across channels, measured on a 4x oversampled signal."""
    x = as_2d(x)
    up = np.abs(resample_poly(x, oversample, 1, axis=0)).max(axis=1)
    n = x.shape[0]
    up = up[: n * oversample]
    if len(up) < n * oversample:
        up = np.pad(up, (0, n * oversample - len(up)))
    return up.reshape(n, oversample).max(axis=1)


def true_peak_db(x: np.ndarray) -> float:
    return float(lin_to_db(true_peak_track(x).max()))


# ---------------------------------------------------------------- dynamics

def lookahead_limiter(x: np.ndarray, sr: int, ceiling_db: float, lookahead_s: float = 0.005,
                      hold_s: float = 0.05) -> tuple[np.ndarray, np.ndarray]:
    """Feed-forward true-peak limiter: min-filtered gain with hold, smoothed by a box filter.

    Smoothing a gain that was first min-filtered over a wider window guarantees the
    smoothed gain never exceeds the required gain, so the ceiling holds (to within the
    accuracy of the 4x true-peak estimate).
    """
    ceiling = float(db_to_lin(ceiling_db))
    peak = true_peak_track(x)
    need = np.minimum(1.0, ceiling / np.maximum(peak, 1e-12))
    look = max(1, int(lookahead_s * sr))
    hold = max(look, int(hold_s * sr))
    gmin = minimum_filter1d(need, size=2 * hold + 1, mode="nearest")
    g = uniform_filter1d(gmin, size=look, mode="nearest")
    g = np.minimum(g, gmin)  # numerical safety
    return as_2d(x) * g[:, None], g


def activity_gain_curve(key: np.ndarray, sr: int, n_out: int, depth_db: float, threshold_db: float,
                        attack_s: float = 0.04, release_s: float = 0.35, lookahead_s: float = 0.08,
                        hangover_s: float = 0.25, frame_s: float = 0.01) -> tuple[np.ndarray, np.ndarray]:
    """Sidechain ducking curve keyed on `key` (e.g. the VO bus).

    Returns (gain_lin per sample, duck amount 0..1 per sample). Frame-based detector with
    hangover, look-ahead so the duck starts just before speech, and attack/release smoothing.
    """
    key = as_2d(key)
    hop = int(frame_s * sr)
    n_frames = int(np.ceil(n_out / hop))
    pad = np.zeros((n_frames * hop, key.shape[1]))
    m = min(len(key), len(pad))
    pad[:m] = key[:m]
    rms_db = lin_to_db(np.sqrt((pad ** 2).mean(axis=1).reshape(n_frames, hop).mean(axis=1)))
    active = rms_db > threshold_db
    # hangover: keep "active" for a while after speech stops (bridges gaps between words)
    hang = int(hangover_s / frame_s)
    if hang > 0:
        active = np.convolve(active.astype(float), np.ones(hang + 1), mode="full")[:n_frames] > 0
    # look-ahead: start ducking before the first syllable
    la = int(lookahead_s / frame_s)
    if la > 0:
        active = np.concatenate([active[la:], np.zeros(la, bool)]) | active
    target = active.astype(float)
    a_att = np.exp(-frame_s / attack_s)
    a_rel = np.exp(-frame_s / release_s)
    d = np.zeros(n_frames)
    prev = 0.0
    for i, t in enumerate(target):
        coef = a_att if t > prev else a_rel
        prev = coef * prev + (1 - coef) * t
        d[i] = prev
    duck = np.interp(np.arange(n_out), np.arange(n_frames) * hop + hop / 2, d)
    return db_to_lin(depth_db * duck), duck


def fade(x: np.ndarray, sr: int, fade_in_s: float = 0.0, fade_out_s: float = 0.0) -> np.ndarray:
    y = as_2d(x).copy()
    n = len(y)
    if fade_in_s > 0:
        k = min(n, int(fade_in_s * sr))
        y[:k] *= np.linspace(0, 1, k)[:, None]
    if fade_out_s > 0:
        k = min(n, int(fade_out_s * sr))
        y[n - k:] *= (np.cos(np.linspace(0, np.pi, k)) * 0.5 + 0.5)[:, None]
    return y


def fit_length(x: np.ndarray, n: int) -> np.ndarray:
    """Trim or loop to exactly n samples."""
    x = as_2d(x)
    if len(x) >= n:
        return x[:n]
    reps = int(np.ceil(n / len(x)))
    return np.tile(x, (reps, 1))[:n]


# ---------------------------------------------------------------- reference matching

def average_spectrum_db(x: np.ndarray, sr: int, nfft: int = 8192) -> tuple[np.ndarray, np.ndarray]:
    """Long-term average power spectrum (Welch) of the mid (L+R) signal, in dB."""
    from scipy.signal import welch
    mid = as_2d(x).mean(axis=1)
    f, p = welch(mid, fs=sr, nperseg=nfft, noverlap=nfft // 2, window="hann")
    return f, 10 * np.log10(np.maximum(p, 1e-20))


def _smooth_log_freq(f: np.ndarray, y: np.ndarray, fraction: float = 1 / 3) -> np.ndarray:
    """Fractional-octave smoothing (default 1/3 octave)."""
    out = np.empty_like(y)
    for i, fc in enumerate(f):
        if fc <= 0:
            out[i] = y[i]
            continue
        lo, hi = fc * 2 ** (-fraction / 2), fc * 2 ** (fraction / 2)
        m = (f >= lo) & (f <= hi)
        out[i] = y[m].mean()
    return out


def match_eq_curve(source: np.ndarray, reference: np.ndarray, sr: int, strength: float = 1.0,
                   max_db: float = 12.0, f_lo: float = 40.0, f_hi: float = 16000.0):
    """EQ curve (dB vs Hz) that moves source's average tonal balance toward reference's.

    Level-neutral: the curve's mean over 200 Hz–5 kHz is removed, so it changes tone,
    not loudness (loudness is set later by the master stage).
    """
    f, s_db = average_spectrum_db(source, sr)
    _, r_db = average_spectrum_db(reference, sr)
    diff = _smooth_log_freq(f, r_db - s_db)
    band = (f >= 200) & (f <= 5000)
    diff -= diff[band].mean()
    # fade the correction to zero outside the trusted band (avoid boosting rumble / air noise)
    w = np.clip(np.log2(np.maximum(f, 1) / (f_lo / 2)), 0, 1) * np.clip(np.log2((f_hi * 1.5) / np.maximum(f, 1)), 0, 1)
    curve = np.clip(diff, -max_db, max_db) * w * strength
    return f, curve


def apply_eq_curve(x: np.ndarray, sr: int, f: np.ndarray, curve_db: np.ndarray, numtaps: int = 4097) -> np.ndarray:
    """Apply an arbitrary magnitude curve with a linear-phase FIR (delay compensated)."""
    from scipy.signal import fftconvolve, firwin2
    nyq = sr / 2
    freqs = np.concatenate([[0.0], f[1:-1] / nyq, [1.0]])
    gains = db_to_lin(np.concatenate([[curve_db[1]], curve_db[1:-1], [curve_db[-2]]]))
    h = firwin2(numtaps, freqs, gains)
    x = as_2d(x)
    y = fftconvolve(x, h[:, None], mode="full", axes=0)
    d = numtaps // 2
    return y[d:d + len(x)]


def tonal_distance_db(x: np.ndarray, reference: np.ndarray, sr: int, f_lo: float = 50.0, f_hi: float = 16000.0) -> float:
    """RMS difference (dB) between level-aligned, 1/3-octave-smoothed average spectra."""
    f, a = average_spectrum_db(x, sr)
    _, b = average_spectrum_db(reference, sr)
    d = _smooth_log_freq(f, b - a)
    band = (f >= f_lo) & (f <= f_hi)
    d = d[band] - d[(f >= 200) & (f <= 5000)].mean()
    # weight each frequency bin by 1/f so each octave counts equally
    w = 1 / f[band]
    return float(np.sqrt((w * d ** 2).sum() / w.sum()))


def vo_leveler(x: np.ndarray, sr: int, range_db: float = 6.0, smooth_s: float = 0.15) -> tuple[np.ndarray, np.ndarray]:
    """Slow 'rider' that evens out a spoken read: pulls 400 ms loudness toward the median of speech
    frames, by at most +/- range_db. Silence and breaths below the speech threshold are left alone."""
    lufs, t = short_term_loudness(x, sr, window_s=0.4, hop_s=0.05)
    finite = lufs[np.isfinite(lufs)]
    if finite.size == 0:
        return as_2d(x), np.ones(len(x))
    speech = lufs > (finite.max() - 25)
    target = np.median(lufs[speech])
    g = np.where(speech, np.clip(target - lufs, -range_db, range_db), 0.0)
    k = max(1, int(smooth_s / 0.05))
    g = np.convolve(g, np.ones(k) / k, mode="same")
    gain = db_to_lin(np.interp(np.arange(len(x)) / sr, t, g))
    return as_2d(x) * gain[:, None], gain


# ---------------------------------------------------------------- multiband (sidechain) helpers

def lr4(x: np.ndarray, sr: int, kind: str, f: float) -> np.ndarray:
    """4th-order Linkwitz-Riley filter (two cascaded 2nd-order Butterworth sections)."""
    return biquad(biquad(x, sr, kind, f, q=0.7071), sr, kind, f, q=0.7071)


def split_3band(x: np.ndarray, sr: int, lo: float = 250.0, hi: float = 5000.0):
    """Low / mid / high bands with LR4 crossovers. The low band gets the high crossover's
    all-pass (LP+HP at `hi`) so the three bands sum back with a consistent phase."""
    x = as_2d(x)
    low = lr4(x, sr, "lowpass", lo)
    rest = lr4(x, sr, "highpass", lo)
    mid = lr4(rest, sr, "lowpass", hi)
    high = lr4(rest, sr, "highpass", hi)
    low = lr4(low, sr, "lowpass", hi) + lr4(low, sr, "highpass", hi)   # phase-align with mid+high
    return low, mid, high


def trim_vo(x: np.ndarray, sr: int, pre_s: float = 0.08, post_s: float = 0.15,
            rel_db: float = 20.0, min_speech_s: float = 0.12, band_min: float = 0.15) -> tuple[np.ndarray, float, float]:
    """Trim leading/trailing non-speech (silence, mic bumps, hum, handling noise) from a VO clip.

    A 20 ms frame counts as speech when it is within `rel_db` of the clip's loud-speech level
    (90th percentile) AND at least `band_min` of its energy sits in the voice band (250 Hz-4 kHz). Low thumps and
    hum fail the band test; hiss and quiet static fail the level test. The first/last run of at least
    `min_speech_s` of speech frames sets the cut points (padded, with 10 ms fades).
    Returns (trimmed, head_trim_s, tail_trim_s).
    """
    x = as_2d(x)
    mono = x.mean(axis=1)
    hop = int(0.02 * sr)
    n = len(mono) // hop
    if n < 3:
        return x, 0.0, 0.0
    frames = mono[: n * hop].reshape(n, hop)
    level = 10 * np.log10((frames ** 2).mean(axis=1) + 1e-20)
    vb = bandpass(mono, sr, 250, 4000)[:, 0][: n * hop].reshape(n, hop)
    band_ratio = (vb ** 2).mean(axis=1) / ((frames ** 2).mean(axis=1) + 1e-20)
    # band_min tuned on a real male read: hum/bump frames ~0.07 voice-band ratio, speech mostly > 0.23
    speech = (level > np.percentile(level, 90) - rel_db) & (band_ratio > band_min)
    k = max(1, int(min_speech_s / 0.02))
    runs = np.convolve(speech.astype(int), np.ones(k, int), mode="valid") == k   # k consecutive speech frames
    idx = np.flatnonzero(runs)
    if idx.size == 0:
        return x, 0.0, 0.0
    first, last = idx[0], idx[-1] + k
    s = max(0, first * hop - int(pre_s * sr))
    e = min(len(mono), last * hop + int(post_s * sr))
    y = fade(x[s:e], sr, 0.01, 0.01)
    return y, s / sr, (len(mono) - e) / sr
