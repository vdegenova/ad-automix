"""Objective QC checks for an ad mix.

Thresholds are provisional and uncalibrated: they are starting points to be checked
against blind human ratings (ship as-is vs. needs a fix), the same pattern as any
other eval. Treat pass/fail here as a guardrail, not a quality verdict.
"""
from __future__ import annotations

import numpy as np
import pyloudnorm as pyln
from pystoi import stoi

from . import dsp

SR = 48_000

THRESHOLDS = {
    "loudness_tolerance_lu": 0.5,   # integrated loudness within +/- of target
    "vo_over_bed_min_lu": 10.0,     # median momentary VO-minus-bed loudness while VO speaks
    "speech_band_snr_min_db": 6.0,  # 1-4 kHz VO energy over bed energy while VO speaks
    "sfx_sync_max_ms": 20.0,        # SFX transient within this of the cut
}


def _vo_active_frames(vo_lufs: np.ndarray) -> np.ndarray:
    finite = vo_lufs[np.isfinite(vo_lufs)]
    if finite.size == 0:
        return np.zeros_like(vo_lufs, bool)
    return vo_lufs > (finite.max() - 15.0)


def speech_band_snr(vo: np.ndarray, bed: np.ndarray, active_times: np.ndarray, win_s: float = 0.4) -> float:
    vb = dsp.bandpass(vo, SR, 1000, 4000)
    bb = dsp.bandpass(bed, SR, 1000, 4000)
    vals = []
    for t in active_times:
        s, e = int((t - win_s / 2) * SR), int((t + win_s / 2) * SR)
        s, e = max(s, 0), min(e, len(vo))
        pv, pb = (vb[s:e] ** 2).mean(), (bb[s:e] ** 2).mean()
        vals.append(10 * np.log10(max(pv, 1e-12) / max(pb, 1e-12)))
    return float(np.median(vals)) if vals else float("nan")


def sfx_sync_errors_ms(sfx_bus: np.ndarray | None, items: list, search_s: float = 0.15) -> list:
    """Timing error of each SFX against its cut. items = [{"cut": s, "align": "peak"|"start"|"end"}]."""
    if sfx_bus is None:
        return []
    env = np.abs(sfx_bus).max(axis=1)
    errs = []
    for it in items:
        c, align = it["cut"], it.get("align", "peak")
        s, e = max(0, int((c - search_s) * SR)), min(len(env), int((c + search_s) * SR))
        if e <= s:
            continue
        seg = env[s:e]
        if align == "end":   # riser: the moment energy drops away
            idx = int(np.nonzero(seg >= 0.5 * seg.max())[0][-1])
        else:                # hit/whoosh: first sample reaching 90% of the local max
            idx = int(np.argmax(seg >= 0.9 * seg.max()))
        errs.append(round(((s + idx) / SR - c) * 1000, 1))
    return errs


def run_qc(mix: np.ndarray, buses: dict, target_spec: dict | None, clean_vo: np.ndarray,
           sfx_bus: np.ndarray | None = None, sfx_items: list | None = None,
           reference: np.ndarray | None = None, tonal_on: str = "mix") -> dict:
    meter = pyln.Meter(SR)
    lufs = float(meter.integrated_loudness(mix))
    tp = dsp.true_peak_db(mix)
    vo_l, times = dsp.short_term_loudness(buses["vo"], SR)
    bed_l, _ = dsp.short_term_loudness(buses["bed"], SR)
    active = _vo_active_frames(vo_l)
    vo_over_bed = float(np.median(vo_l[active] - bed_l[active])) if active.any() else float("nan")
    sb_snr = speech_band_snr(buses["vo"], buses["bed"], times[active])
    # STOI reference = the VO as processed in this mix (same overall gain), so the score measures
    # masking by the bed, not deliberate VO processing such as levelling or EQ.
    intel = float(stoi(buses["vo"].mean(axis=1), mix.mean(axis=1), SR, extended=False))
    sync = sfx_sync_errors_ms(sfx_bus, sfx_items or [])

    checks = {}
    if target_spec:
        checks["loudness_on_target"] = abs(lufs - target_spec["lufs"]) <= THRESHOLDS["loudness_tolerance_lu"]
        checks["true_peak_under_ceiling"] = tp <= target_spec["tp_ceiling_db"] + 0.05
    checks["vo_over_bed"] = vo_over_bed >= THRESHOLDS["vo_over_bed_min_lu"]
    checks["speech_band_clear"] = sb_snr >= THRESHOLDS["speech_band_snr_min_db"]
    if sync:
        checks["sfx_in_sync"] = max(abs(x) for x in sync) <= THRESHOLDS["sfx_sync_max_ms"]
    checks["no_clipping"] = float(np.abs(mix).max()) <= 1.0

    return {
        "metrics": {
            "integrated_lufs": round(lufs, 2),
            "true_peak_dbtp": round(tp, 2),
            "vo_over_bed_lu": round(vo_over_bed, 2),
            "speech_band_snr_db": round(sb_snr, 2),
            "stoi": round(intel, 3),
            "sfx_sync_ms": sync,
            "tonal_distance_db": (round(dsp.tonal_distance_db(mix if tonal_on == "mix" else buses["bed"],
                                                               reference, SR), 2)
                                  if reference is not None else None),
            "tonal_distance_on": tonal_on,
        },
        "checks": {k: bool(v) for k, v in checks.items()},
        "all_pass": bool(all(checks.values())),
        "thresholds": THRESHOLDS,
        "note": "Thresholds are provisional; calibrate against blind human ratings before trusting.",
    }
