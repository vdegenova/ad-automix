"""Before/after figure: VO vs bed loudness over time, plus QC metrics side by side."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from . import dsp

SR = 48_000
VO_C, BED_C, DUCK_C = "#3b6fb6", "#e08a3c", "#8a63c7"


def _panel(ax, buses, title, cuts, vo_starts):
    vo_l, t = dsp.short_term_loudness(buses["vo"], SR)
    bed_l, _ = dsp.short_term_loudness(buses["bed"], SR)
    ax.plot(t, np.clip(bed_l, -60, 0), color=BED_C, lw=1.4, label="Music + SFX (bed)")
    ax.plot(t, np.clip(vo_l, -60, 0), color=VO_C, lw=1.4, label="Voiceover")
    for c in cuts:
        ax.axvline(c, color="#999", lw=0.7, ls=":")
    ax.set_ylim(-50, 0)
    ax.set_ylabel("Momentary loudness (LUFS)")
    ax.set_title(title, loc="left", fontsize=11)
    if buses["duck"].any():
        ax2 = ax.twinx()
        tt = np.arange(len(buses["duck"])) / SR
        ax2.fill_between(tt[::480], 0, buses["duck"][::480], color=DUCK_C, alpha=0.12, lw=0)
        ax2.set_ylim(0, 4)
        ax2.set_yticks([])
        ax.plot([], [], color=DUCK_C, alpha=0.4, lw=6, label="Music duck active")
    ax.legend(loc="lower right", fontsize=8, frameon=False, ncol=3)
    ax.grid(axis="y", color="#eee")


def comparison_figure(inputs: dict, report: dict, target: str, reference, edl, out: Path) -> None:
    """inputs: {"baseline": (mix, buses), "duck_only": ..., "duck_match": ...}."""
    cuts = edl.get("cuts", [0.0])
    final = "duck_match" if "duck_match" in inputs else "duck_only"
    fig = plt.figure(figsize=(12, 12.5))
    gs = fig.add_gridspec(4, 1, height_ratios=[1, 1, 1, 0.9], hspace=0.5)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)
    _panel(ax1, inputs["baseline"][1], "1 · Baseline: stems summed at native level, peak-normalised (status quo)", cuts, None)
    _panel(ax2, inputs[final][1], "2 · Automix: multiband sidechain duck under VO" + (" → reference match-EQ" if reference is not None else "")
           + " → loudness/true-peak",
           cuts, None)
    ax2.set_xlabel("Time (s)   ·   dotted lines = cuts")

    ax3 = fig.add_subplot(gs[2])
    styles = {"baseline": ("#999", "Baseline"), "broadband": ("#c9b458", "Broadband duck"),
              "duck_only": ("#e08a3c", "Multiband sidechain duck"),
              "duck_match": (VO_C, "Multiband duck + reference match")}
    def _spec(x):
        f, d = dsp.average_spectrum_db(x, SR)
        d = dsp._smooth_log_freq(f, d)
        band = (f >= 200) & (f <= 5000)
        return f, d - d[band].mean()
    on_bed = report.get("match_mode") == "music"
    if reference is not None:
        f, d = _spec(reference)
        ax3.semilogx(f[1:], d[1:], color="#222", lw=2.2, ls="--",
                     label="Reference track" if on_bed else "Reference ad")
    for k, (x, b) in inputs.items():
        f, d = _spec(b["bed"] if on_bed else x)
        c, lab = styles[k]
        ax3.semilogx(f[1:], d[1:], color=c, lw=1.4, label=lab)
    ax3.set_xlim(30, 18000)
    ax3.set_ylim(-30, 35)
    ax3.set_xticks([50, 100, 250, 500, 1000, 2500, 5000, 10000], ["50", "100", "250", "500", "1k", "2.5k", "5k", "10k"])
    ax3.set_xlabel("Frequency (Hz)")
    ax3.set_ylabel("Avg level (dB, aligned 200 Hz–5 kHz)")
    ax3.set_title(("3 · Tonal balance vs reference — " if reference is not None else "3 · Tonal balance — ")
                  + ("music bed only" if on_bed else "whole mix")
                  + " (1/3-octave smoothed)", loc="left", fontsize=11)
    ax3.legend(fontsize=8, frameon=False, loc="lower left")
    ax3.grid(color="#eee")

    ax4 = fig.add_subplot(gs[3])
    qcs = {"baseline": report["baseline"]["qc"][target]}
    for k in inputs:
        if k != "baseline":
            qcs[k] = report[f"automix_{k}_{target}"]["qc"]
    rows = [("VO over bed (LU) ↑", "vo_over_bed_lu", 10.0), ("Speech-band SNR (dB) ↑", "speech_band_snr_db", 6.0),
            ("STOI ×10 ↑", "stoi", None)]
    if reference is not None:
        rows.append(("Tonal distance to ref (dB) ↓", "tonal_distance_db", None))
    x = np.arange(len(rows))
    w = 0.8 / len(qcs)
    for j, (k, q) in enumerate(qcs.items()):
        vals = [(q["metrics"][key] or 0) * (10 if key == "stoi" else 1) for _, key, _ in rows]
        pos = x - 0.4 + w / 2 + j * w
        ax4.bar(pos, vals, w, color=styles[k][0], label=styles[k][1])
        for xi, v in zip(pos, vals):
            ax4.text(xi, v, f"{v:.1f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=7.5)
    for i, (_, _, thr) in enumerate(rows):
        if thr is not None:
            ax4.plot([i - 0.42, i + 0.42], [thr, thr], color="#c33", lw=1, ls="--")
    ax4.set_xticks(x, [r[0] for r in rows], fontsize=9)
    ax4.axhline(0, color="#333", lw=0.8)
    ax4.set_title(f"4 · Objective QC, {target} target (red dashes = provisional, uncalibrated thresholds)",
                  loc="left", fontsize=11)
    ax4.legend(fontsize=8, frameon=False, ncol=3, loc="lower left")
    for a in (ax1, ax2, ax3, ax4):
        a.spines[["top", "right"]].set_visible(False)
    fig.suptitle(f"ad-automix — {edl['name']}" + (f" ({edl['subtitle']})" if edl.get("subtitle") else ""),
                 fontsize=13, x=0.01, ha="left")
    fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- multiband showcase

BAND_C = {"low": "#7a5195", "mid": "#e08a3c", "high": "#2a9d8f", "all": "#c9b458"}


def _band_rms_db(x, lo, hi, win_s=0.4, hop_s=0.1):
    """RMS level (dBFS) per band over time, using the same LR4 split as the mixer."""
    bands = dict(zip(("low", "mid", "high"), dsp.split_3band(x, SR, lo, hi)))
    win, hop = int(win_s * SR), int(hop_s * SR)
    out = {}
    for k, b in bands.items():
        pw = (b ** 2).sum(axis=1)
        cs = np.concatenate([[0.0], np.cumsum(pw)])
        starts = np.arange(0, len(pw) - win, hop)
        out[k] = 10 * np.log10(np.maximum((cs[starts + win] - cs[starts]) / win, 1e-12))
    t = (starts + win / 2) / SR
    return out, t


def _shade_vo(ax, duck):
    tt = np.arange(len(duck)) / SR
    ax.fill_between(tt[::480], 0, 1, where=duck[::480] > 0.5, transform=ax.get_xaxis_transform(),
                    color=DUCK_C, alpha=0.08, lw=0)


def showcase_figure(inputs: dict, report: dict, target: str, edl: dict, out: Path) -> None:
    """Before/after + inside-the-multiband-duck figure. inputs needs baseline, broadband, duck_only."""
    _, base_b = inputs["baseline"]
    _, bb_b = inputs["broadband"]
    _, mb_b = inputs["duck_only"]
    p = mb_b["params"]
    lo, hi = p.xover_lo_hz, p.xover_hi_hz
    duck = mb_b["duck"]
    depths = [d["duck_db"] for d in report.get("_mb_lines", [])]

    fig = plt.figure(figsize=(12, 21))
    gs = fig.add_gridspec(6, 1, height_ratios=[1, 1, 1.15, 0.9, 1.1, 0.9], hspace=0.55, top=0.925, bottom=0.03)
    ax1 = fig.add_subplot(gs[0])
    ax2 = fig.add_subplot(gs[1], sharex=ax1)
    _panel(ax1, base_b, "1 · Before: stems summed at native level, peak-normalised (status quo)", edl.get("cuts", [0.0]), None)
    _panel(ax2, mb_b, "2 · After: multiband sidechain duck under VO → loudness / true-peak master", edl.get("cuts", [0.0]), None)

    # 3 · per-band bed level, before vs after the duck (same mix, same gain)
    ax3 = fig.add_subplot(gs[2], sharex=ax1)
    pre, t = _band_rms_db(mb_b["bed_pre"], lo, hi)
    post, _ = _band_rms_db(mb_b["bed"], lo, hi)
    labels = {"low": f"Low  < {lo:.0f} Hz", "mid": f"Speech band  {lo:.0f} Hz – {hi / 1000:.0f} kHz",
              "high": f"High  > {hi / 1000:.0f} kHz"}
    for k in ("low", "mid", "high"):
        ax3.plot(t, pre[k], color=BAND_C[k], lw=1.0, ls=":", alpha=0.9)
        ax3.plot(t, post[k], color=BAND_C[k], lw=1.6, label=labels[k])
    _shade_vo(ax3, duck)
    ax3.plot([], [], color="#555", ls=":", lw=1.0, label="before duck")
    ax3.plot([], [], color="#555", lw=1.6, label="after duck")
    ax3.set_ylabel("Bed level per band (dBFS, 400 ms)")
    ax3.set_title("3 · Inside the duck: each band of the music bed, before (dotted) vs after (solid)  ·  shaded = VO speaking",
                  loc="left", fontsize=11)
    lo_y = min(np.percentile(v, 2) for v in post.values()) - 3
    ax3.set_ylim(lo_y, max(np.max(v) for v in pre.values()) + 3)
    ax3.legend(fontsize=8, frameon=False, ncol=5, loc="upper left", bbox_to_anchor=(0, -0.08))
    ax3.grid(axis="y", color="#eee")

    # 4 · gain reduction per band (the "GR meter" of a multiband compressor) vs broadband
    ax4 = fig.add_subplot(gs[3], sharex=ax1)
    tt = np.arange(len(duck)) / SR
    step = 240
    g = mb_b["band_gains_db"]
    same = np.allclose(g["low"], g["high"])
    ax4.plot(tt[::step], g["mid"][::step], color=BAND_C["mid"], lw=2.0, label="Multiband: speech band (adaptive)")
    ax4.plot(tt[::step], g["low"][::step], color=BAND_C["low"], lw=1.6,
             label=("Multiband: lows & highs" if same else "Multiband: lows"))
    if not same:
        ax4.plot(tt[::step], g["high"][::step], color=BAND_C["high"], lw=1.6, label="Multiband: highs")
    ax4.plot(tt[::step], bb_b["band_gains_db"]["all"][::step], color="#222", lw=1.1, ls="--",
             label="Broadband duck: whole bed, all frequencies")
    ax4.axhline(0, color="#333", lw=0.8)
    ax4.set_ylabel("Gain reduction (dB)")
    ax4.set_xlabel("Time (s)")
    ax4.set_title("4 · Gain reduction per band: speech band ducks per VO line; lows/highs stay near "
                  f"{p.low_duck_db:.0f} dB", loc="left", fontsize=11)
    ax4.set_ylim(min(np.min(g["mid"]), np.min(bb_b["band_gains_db"]["all"])) - 4, 1.5)
    ax4.legend(fontsize=8, frameon=False, ncol=3, loc="lower left")
    ax4.grid(axis="y", color="#eee")

    # 5 · average spectrum of the bed while the VO speaks
    ax5 = fig.add_subplot(gs[4])
    act = duck > 0.5

    def spec(x):
        f, d = dsp.average_spectrum_db(x[act], SR)
        return f, dsp._smooth_log_freq(f, d)
    f, d_pre = spec(mb_b["bed_pre"])
    _, d_bb = spec(bb_b["bed"])
    _, d_mb = spec(mb_b["bed"])
    _, d_vo = spec(mb_b["vo"])
    ax5.axvspan(lo, hi, color=BAND_C["mid"], alpha=0.07, lw=0)
    ax5.semilogx(f[1:], d_vo[1:], color=VO_C, lw=1.6, ls="--", label="Voiceover")
    ax5.semilogx(f[1:], d_pre[1:], color="#999", lw=1.4, label="Bed, no duck")
    ax5.semilogx(f[1:], d_bb[1:], color="#c9b458", lw=1.4, label="Bed, broadband duck")
    ax5.semilogx(f[1:], d_mb[1:], color=BAND_C["mid"], lw=1.8, label="Bed, multiband duck")
    ax5.set_xlim(30, 18000)
    low_m, high_m = (f > 30) & (f < lo), (f > hi) & (f < 16000)
    kept_lo = float(np.mean(d_mb[low_m] - d_bb[low_m]))
    kept_hi = float(np.mean(d_mb[high_m] - d_bb[high_m]))
    ax5.text(45, np.max(d_mb[low_m]) + 3, f"lows kept {kept_lo:+.1f} dB vs broadband", fontsize=8.5, color=BAND_C["mid"])
    ax5.text(hi * 1.05, np.max(d_mb[high_m]) + 6, f"highs {kept_hi:+.1f} dB", fontsize=8.5, color=BAND_C["mid"])
    top = np.max(d_pre[(f > 30) & (f < 18000)])
    ax5.set_ylim(top - 70, top + 6)
    ax5.set_xticks([50, 120, 250, 500, 1000, 2500, 5000, 8000],
                   ["50", f"{lo:.0f}", "250", "500", "1k", "2.5k", "5k", f"{hi / 1000:.0f}k"])
    ax5.set_xlabel("Frequency (Hz)")
    ax5.set_ylabel("Avg level (dB)")
    ax5.set_title("5 · Spectrum while the VO speaks: multiband carves the speech band (shaded) and leaves lows/highs",
                  loc="left", fontsize=11)
    ax5.legend(fontsize=8, frameon=False, loc="lower left")
    ax5.grid(color="#eee")

    # 6 · QC, baseline vs broadband vs multiband
    ax6 = fig.add_subplot(gs[5])
    qcs = {"Baseline": (report["baseline"]["qc"][target], "#999"),
           "Broadband duck": (report[f"automix_broadband_{target}"]["qc"], "#c9b458"),
           "Multiband duck": (report[f"automix_duck_only_{target}"]["qc"], BAND_C["mid"])}
    rows = [("VO over bed (LU) ↑", "vo_over_bed_lu", 10.0), ("Speech-band SNR (dB) ↑", "speech_band_snr_db", 6.0),
            ("STOI ×10 ↑", "stoi", None)]
    x = np.arange(len(rows))
    w = 0.8 / len(qcs)
    for j, (name, (q, c)) in enumerate(qcs.items()):
        vals = [q["metrics"][k] * (10 if k == "stoi" else 1) for _, k, _ in rows]
        pos = x - 0.4 + w / 2 + j * w
        ax6.bar(pos, vals, w, color=c, label=name)
        for xi, v in zip(pos, vals):
            ax6.text(xi, v, f"{v:.1f}", ha="center", va="bottom" if v >= 0 else "top", fontsize=7.5)
    for i, (_, _, thr) in enumerate(rows):
        if thr is not None:
            ax6.plot([i - 0.42, i + 0.42], [thr, thr], color="#c33", lw=1, ls="--")
    ax6.set_xticks(x, [r[0] for r in rows], fontsize=9)
    ax6.axhline(0, color="#333", lw=0.8)
    ax6.set_title(f"6 · Objective QC, {target} target (red dashes = provisional, uncalibrated thresholds). "
                  "VO-over-bed is broadband, so it understates multiband", loc="left", fontsize=10.5)
    ax6.legend(fontsize=8, frameon=False, ncol=3, loc="lower left")

    for a in (ax1, ax2, ax3, ax4, ax5, ax6):
        a.spines[["top", "right"]].set_visible(False)
    cfg = (f"Current defaults: crossovers {lo:.0f} Hz / {hi / 1000:.0f} kHz (LR4)  ·  speech band ducks per VO line to keep "
           f"VO {p.speech_band_margin_lu:.0f} LU above the bed (−9 to {p.max_duck_db:.0f} dB)  ·  lows {p.low_duck_db:.0f} dB, "
           f"highs {p.high_duck_db:.0f} dB  ·  music {p.music_bed_offset_lu:.0f} LU under VO  ·  {target} master "
           f"({report[f'automix_duck_only_{target}']['qc']['metrics']['integrated_lufs']:.1f} LUFS)")
    if depths:
        cfg += "\nSpeech-band depth chosen per VO line: " + ", ".join(f"{d:.0f} dB" for d in depths)
    fig.suptitle(f"ad-automix — how the multiband sidechain duck works: {edl['name']}"
                 + (f"\n{edl['subtitle']}" if edl.get("subtitle") else ""), fontsize=13, x=0.01, ha="left", y=0.995)
    fig.text(0.01, 0.958, cfg, fontsize=9, ha="left", va="top", color="#333",
             bbox=dict(boxstyle="round,pad=0.4", fc="#f7f7f7", ec="#ddd"))
    fig.savefig(out, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
