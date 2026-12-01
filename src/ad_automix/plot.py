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
    cuts = edl["cuts"]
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
