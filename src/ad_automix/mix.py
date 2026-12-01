"""The ad mix engine: three steps, plus a naive "drop the track in" baseline.

  1. Balance + duck: trim each VO clip's head/tail, set VO to an anchor level and the music bed
     a fixed offset below it, then duck the bed (music + SFX) while the VO speaks. Default is a
     sidechained 3-band duck: the speech band ducks adaptively per VO line, lows/highs dip
     slightly. duck_mode="broadband" ducks the whole bed instead.
  2. Reference match (optional): match-EQ the mix (or the music) toward a reference's tone.
  3. Master: loudness-normalise to the delivery target, true-peak limit, re-check.

Every decision is recorded in a params dict so a run is auditable and reproducible.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf

from . import dsp

SR = 48_000

TARGETS = {
    # Social: no published Meta/TikTok spec; ~-14 LUFS / -1 dBTP is common practice (YouTube-like).
    "social": {"lufs": -14.0, "tp_ceiling_db": -1.0},
    # Broadcast / CTV: ATSC A/85 (CALM Act) -24 LKFS, -2 dBTP.
    "ctv": {"lufs": -24.0, "tp_ceiling_db": -2.0},
}


@dataclass
class MixParams:
    vo_anchor_lufs: float = -20.0      # VO level before mastering (headroom for the sum)
    vo_level_range_db: float = 0.0     # optional VO leveller (+/- dB); off: it lowered STOI on the real-voice test
    music_bed_offset_lu: float = -7.0  # music level relative to VO *between* lines
    duck_depth_db: float = -9.0        # minimum music reduction while VO speaks
    vo_margin_lu: float = 15.0         # broadband: per line, duck until VO sits this far above the bed
    speech_band_margin_lu: float = 18.0  # multiband: same idea, VO vs bed within the ducked speech band
    max_duck_db: float = -24.0         # never duck deeper than this
    duck_threshold_db: float = -40.0   # VO frame RMS above this counts as speech
    sfx_offset_lu: float = -3.0        # SFX level relative to VO
    match_strength: float = 0.8        # 0 = off, 1 = full reference match
    match_max_db: float = 9.0          # cap on any single EQ correction
    vocal_duck_depth_db: float = -18.0 # music stems with role "vocal" duck harder (sung vs spoken clash)
    match_mode: str = "mix"            # "mix": match whole mix to a reference ad; "music": match music to a reference track
    duck_mode: str = "multiband"       # "multiband": sidechain 3-band duck (speech band adaptive); "broadband": whole bed
    low_duck_db: float = -6.0          # multiband: below xover_lo, kick/bass dip only slightly
    high_duck_db: float = -6.0         # multiband: above xover_hi, keep some air and sparkle
    xover_lo_hz: float = 120.0         # multiband crossovers bounding the ducked speech band
    xover_hi_hz: float = 8000.0        # (120 Hz/8 kHz beat 250 Hz/5 kHz on STOI in the real-voice test)


@dataclass
class Stems:
    """Placed, length-matched stereo buses ready for mixing."""
    vo: np.ndarray
    music: np.ndarray
    sfx: np.ndarray
    sfx_onsets_s: list = field(default_factory=list)
    music_parts: list = field(default_factory=list)  # [(array, role)] when music arrives as stems
    vo_trims: list = field(default_factory=list)     # what the VO head/tail trim removed, per clip


def _load(path: Path, start_s: float = 0.0, dur_s: float | None = None) -> np.ndarray:
    """Read audio (any rate libsndfile supports), optionally a window, resampled to 48 kHz stereo."""
    info = sf.info(path)
    start = int(start_s * info.samplerate)
    stop = None if dur_s is None else start + int(dur_s * info.samplerate) + 1
    y, sr = sf.read(path, start=start, stop=stop, always_2d=True)
    if sr != SR:
        from math import gcd
        from scipy.signal import resample_poly
        g = gcd(SR, sr)
        y = resample_poly(y, SR // g, sr // g, axis=0)
    return dsp.to_stereo(y)


def _place(bus: np.ndarray, clip: np.ndarray, start: int) -> None:
    if start < 0:
        clip, start = clip[-start:], 0
    m = min(len(clip), len(bus) - start)
    if m > 0:
        bus[start:start + m] += clip[:m]


def _align_offset(clip: np.ndarray, align: str) -> int:
    """Sample index inside the clip that should land on the cut."""
    if align == "start":
        return 0
    if align == "end":
        return len(clip)
    if align == "peak":
        env = np.abs(clip).max(axis=1)
        return int(np.argmax(env))
    raise ValueError(align)


def load_stems(edl: dict, asset_dir: Path) -> Stems:
    n = int(edl["duration"] * SR)
    vo = np.zeros((n, 2))
    vo_trims = []
    for line in edl["vo"]:
        clip = _load(asset_dir / line["file"])
        if line.get("trim", True):   # strip leading/trailing silence, mic bumps, hum, handling noise
            clip, head, tail = dsp.trim_vo(clip, SR)
            vo_trims.append({"file": line["file"], "head_trim_s": round(head, 2), "tail_trim_s": round(tail, 2)})
        _place(vo, clip, int(line["start"] * SR))
    mspec = edl["music"]
    m_start = mspec.get("start_s", 0.0)
    parts = []
    if "stems" in mspec:
        for st in mspec["stems"]:
            parts.append((dsp.fit_length(_load(asset_dir / st["file"], m_start, edl["duration"]), n),
                          st.get("role", "music")))
        music = sum(p for p, _ in parts)
    else:
        music = dsp.fit_length(_load(asset_dir / mspec["file"], m_start, None), n)
    sfx = np.zeros((n, 2))
    onsets = []
    for item in edl.get("sfx", []):
        clip = _load(asset_dir / item["file"])
        if item.get("tail_s"):  # long risers: keep only the build-up's last N seconds
            clip = dsp.fade(clip[-int(item["tail_s"] * SR):], SR, fade_in_s=min(1.0, item["tail_s"] / 3))
        off = _align_offset(clip, item.get("align", "peak"))
        start = int(item["cut"] * SR) - off
        _place(sfx, clip, start)
        onsets.append(item["cut"])
    return Stems(vo=vo, music=music, sfx=sfx, sfx_onsets_s=onsets, music_parts=parts, vo_trims=vo_trims)


def _gain_to(x: np.ndarray, meter: pyln.Meter, target_lufs: float) -> tuple[np.ndarray, float]:
    cur = meter.integrated_loudness(x)
    if not np.isfinite(cur):
        return x, 0.0
    g = target_lufs - cur
    return x * dsp.db_to_lin(g), float(g)


def master(mix: np.ndarray, target: str, passes: int = 6) -> tuple[np.ndarray, dict]:
    """Loudness-normalise then true-peak limit; repeat because limiting lowers loudness."""
    spec = TARGETS[target]
    meter = pyln.Meter(SR)
    log = []
    y = mix
    for _ in range(passes):
        y, g = _gain_to(y, meter, spec["lufs"])
        y, gr = dsp.lookahead_limiter(y, SR, spec["tp_ceiling_db"] - 0.1)
        log.append({"gain_db": round(g, 2), "max_gr_db": round(float(-dsp.lin_to_db(gr.min())), 2)})
        if abs(meter.integrated_loudness(y) - spec["lufs"]) < 0.2:
            break
    return y, {"target": target, **spec, "passes": log}


def _adaptive_depth(vo: np.ndarray, bed: np.ndarray, duck_amt: np.ndarray, p: MixParams,
                    margin_lu: float | None = None) -> dict:
    """Per VO line, the duck depth (dB, <= 0) needed for VO to sit `vo_margin_lu` above the bed.

    Uses the median momentary-loudness gap over the line's speech frames, so a dense bed or a
    loud SFX tail under one line gets a deeper duck there and nowhere else.
    """
    curve = np.full(len(duck_amt), float(p.duck_depth_db))
    active = duck_amt > 0.05
    edges = np.flatnonzero(np.diff(np.concatenate([[0], active.astype(int), [0]])))
    per_line = []
    for s, e in zip(edges[::2], edges[1::2]):
        if e - s < int(0.4 * SR):
            continue
        vo_l, _ = dsp.short_term_loudness(vo[s:e], SR)
        bed_l, _ = dsp.short_term_loudness(bed[s:e], SR)
        speech = vo_l > (vo_l.max() - 15)
        gap = float(np.median(vo_l[speech] - bed_l[speech]))   # VO over un-ducked bed
        margin = p.vo_margin_lu if margin_lu is None else margin_lu
        need = min(p.duck_depth_db, gap - margin)              # more negative = deeper
        d = max(need, p.max_duck_db)
        curve[s:e] = d
        per_line.append({"start_s": round(s / SR, 2), "gap_before_lu": round(gap, 1), "duck_db": round(d, 1)})
    return {"curve": curve, "per_line": per_line}


def _bands(f, curve):
    return {f"{b}Hz": round(float(np.interp(b, f, curve)), 1) for b in (63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)}


def automix(stems: Stems, target: str = "social", p: MixParams | None = None,
            reference: np.ndarray | None = None) -> tuple[np.ndarray, dict, dict]:
    p = p or MixParams()
    meter = pyln.Meter(SR)
    applied: dict = {"params": asdict(p), "vo_trims": stems.vo_trims}

    # 1. balance + duck
    vo = dsp.biquad(stems.vo, SR, "highpass", 80.0)
    if p.vo_level_range_db > 0:
        vo, _ = dsp.vo_leveler(vo, SR, p.vo_level_range_db)
    vo, applied["vo_gain_db"] = _gain_to(vo, meter, p.vo_anchor_lufs)
    parts = stems.music_parts or [(stems.music, "music")]

    # 2a. music-only reference match (reference = a music track whose tone we want)
    if reference is not None and p.match_strength > 0 and p.match_mode == "music":
        f, curve = dsp.match_eq_curve(sum(x for x, _ in parts), reference, SR, p.match_strength, p.match_max_db)
        parts = [(dsp.apply_eq_curve(x, SR, f, curve), r) for x, r in parts]
        applied["match_eq_db"] = _bands(f, curve)

    music_sum = dsp.fade(sum(x for x, _ in parts), SR, 0.3, 2.0)
    _, g_music = _gain_to(music_sum, meter, p.vo_anchor_lufs + p.music_bed_offset_lu)
    applied["music_gain_db"] = g_music
    _, duck_amt = dsp.activity_gain_curve(vo, SR, len(music_sum), p.duck_depth_db, p.duck_threshold_db)
    sfx = stems.sfx
    has_sfx = np.abs(sfx).max() > 0
    if has_sfx:
        sfx, applied["sfx_gain_db"] = _gain_to(sfx, meter, p.vo_anchor_lufs + p.sfx_offset_lu)
    # stems with role "vocal" (sung) get an extra broadband duck on top: a singer clashes most with a speaker
    vocal_extra = dsp.db_to_lin((p.vocal_duck_depth_db - p.duck_depth_db) * duck_amt)
    music = np.zeros_like(music_sum)
    for x, role in parts:
        x = dsp.fade(x, SR, 0.3, 2.0) * dsp.db_to_lin(g_music)
        music += x * (vocal_extra[:, None] if role == "vocal" else 1.0)
    applied["stem_roles"] = sorted(set(r for _, r in parts))
    bed = music + sfx
    bed_pre = bed.copy()   # kept for plots/QC: the bed before any ducking
    if p.duck_mode == "broadband":
        # one adaptive depth per VO line, applied to the whole bed
        depth = _adaptive_depth(vo, bed, duck_amt, p)
        bed = bed * dsp.db_to_lin(depth["curve"] * duck_amt)[:, None]
        band_gains = {"all": depth["curve"] * duck_amt}
    else:
        # sidechain multiband: speech band (xover_lo-xover_hi) ducks adaptively per line,
        # lows and highs only dip slightly, so the bed keeps its weight and air
        low, mid, high = dsp.split_3band(bed, SR, p.xover_lo_hz, p.xover_hi_hz)
        _, vo_mid, _ = dsp.split_3band(vo, SR, p.xover_lo_hz, p.xover_hi_hz)
        depth = _adaptive_depth(vo_mid, mid, duck_amt, p, p.speech_band_margin_lu)   # speech band vs speech band
        bed = (low * dsp.db_to_lin(p.low_duck_db * duck_amt)[:, None]
               + mid * dsp.db_to_lin(depth["curve"] * duck_amt)[:, None]
               + high * dsp.db_to_lin(p.high_duck_db * duck_amt)[:, None])
        band_gains = {"low": p.low_duck_db * duck_amt, "mid": depth["curve"] * duck_amt,
                      "high": p.high_duck_db * duck_amt}
    applied["duck_mode"] = p.duck_mode
    applied["duck_depth_per_line_db"] = depth["per_line"]
    music, sfx = bed, np.zeros_like(bed)   # music + SFX travel together from here
    mix = vo + music + sfx

    # 2b. whole-mix reference match (reference = a finished ad); same EQ applied to buses for QC
    if reference is not None and p.match_strength > 0 and p.match_mode == "mix":
        f, curve = dsp.match_eq_curve(mix, reference, SR, p.match_strength, p.match_max_db)
        mix = dsp.apply_eq_curve(mix, SR, f, curve)
        vo = dsp.apply_eq_curve(vo, SR, f, curve)
        music, sfx = dsp.apply_eq_curve(music, SR, f, curve), dsp.apply_eq_curve(sfx, SR, f, curve)
        applied["match_eq_db"] = _bands(f, curve)

    # 3. master
    out, applied["master"] = master(mix, target)
    total_gain = dsp.db_to_lin(sum(s["gain_db"] for s in applied["master"]["passes"]))
    buses = {"vo": vo * total_gain, "bed": (music + sfx) * total_gain, "duck": duck_amt,
             "bed_pre": bed_pre * total_gain, "band_gains_db": band_gains, "params": p}
    applied["duck_active_fraction"] = round(float((duck_amt > 0.5).mean()), 3)
    return out, buses, applied


def naive_mix(stems: Stems) -> tuple[np.ndarray, dict, dict]:
    """Status-quo baseline: stems summed at their native levels, then peak-normalised."""
    mix = stems.vo + stems.music + stems.sfx
    peak = np.abs(mix).max()
    g = dsp.db_to_lin(-1.0) / max(peak, 1e-9)
    buses = {"vo": stems.vo * g, "bed": (stems.music + stems.sfx) * g, "duck": np.zeros(len(mix))}
    return mix * g, buses, {"method": "sum + peak normalise to -1 dBFS", "gain_db": float(dsp.lin_to_db(g))}


def save_json(obj, path: Path) -> None:
    path.write_text(json.dumps(obj, indent=2, default=float))
