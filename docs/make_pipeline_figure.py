"""Paper-figure-style diagram of the simplified ad-automix pipeline (inputs bottom, outputs top)."""
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

fig, ax = plt.subplots(figsize=(10.5, 9.5))
ax.set_xlim(0, 10.5); ax.set_ylim(0, 9.5); ax.axis("off")
C = dict(inp="#fde2c8", s1="#fff3b0", s2="#d6e9f8", s3="#d8f0d2", out="#e6e0f5", qc="#f6d0e0")


def box(x, y, w, h, text, color, fs=9.5, bold=False):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.16", fc=color, ec="#333", lw=1.1))
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, fontweight="bold" if bold else "normal")


def arrow(x1, y1, x2, y2, head=True, ls="-"):
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(arrowstyle="-|>" if head else "-", lw=1.1, color="#333", ls=ls, shrinkA=0, shrinkB=0))


# inputs
for t, x in [("Voiceover", 0.3), ("Music", 1.85), ("SFX + foley", 3.4), ("Cut list\n(EDL)", 4.95)]:
    box(x, 0.3, 1.4, 0.85, t, C["inp"])
    arrow(x + 0.7, 1.15, x + 0.7, 1.75)
box(6.85, 0.3, 1.55, 0.85, "Reference ad\n(house sound)", C["inp"])
box(8.75, 0.3, 1.5, 0.85, "Platform target\n(social / CTV)", C["inp"])
ax.text(5.25, 0.05, "Inputs", ha="center", fontsize=10, style="italic")

# step 1
box(0.3, 1.75, 6.05, 1.35, "1 · Balance + multiband sidechain duck\nVO → anchor  ·  bed below  ·  SFX snapped to cuts\n"
    "speech band (120 Hz–8 kHz) ducks per line; lows/highs −6 dB", C["s1"])
arrow(3.3, 3.1, 3.3, 3.75)
# step 2
box(0.3, 3.75, 6.05, 1.35, "2 · Reference match-EQ\naverage spectrum of mix vs. reference → smoothed,\n"
    "level-neutral, capped correction  (fixes thin / “tinny”)", C["s2"])
arrow(7.62, 1.15, 7.62, 4.42, head=False); arrow(7.62, 4.42, 6.35, 4.42)
arrow(3.3, 5.1, 3.3, 5.75)
# step 3
box(0.3, 5.75, 6.05, 1.2, "3 · Master\nloudness-normalise to target  →  true-peak limit  →  re-check", C["s3"])
arrow(9.5, 1.15, 9.5, 6.35, head=False); arrow(9.5, 6.35, 6.35, 6.35)
# outputs
box(0.3, 7.6, 1.9, 0.9, "Mix per target", C["out"])
box(2.35, 7.6, 1.9, 0.9, "Params JSON\n(every gain/EQ)", C["out"])
box(4.4, 7.6, 1.95, 0.9, "QC report", C["out"])
for x in (1.25, 3.3, 5.37):
    arrow(x, 6.95, x, 7.6)
ax.text(3.3, 8.75, "Outputs", ha="center", fontsize=10, style="italic")
# qc box
box(7.0, 7.3, 3.25, 1.6, "QC checks\nloudness · true peak\nVO over bed · speech-band SNR\nSTOI · SFX sync\ntonal distance to reference",
    C["qc"], fs=8.5)
arrow(6.35, 8.05, 7.0, 8.05, ls="--")

ax.set_title("ad-automix v0.4: three steps", fontsize=12, pad=6)
plt.savefig(sys.argv[1] if len(sys.argv) > 1 else "pipeline.png", dpi=160, bbox_inches="tight", facecolor="white")
