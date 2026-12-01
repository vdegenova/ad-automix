"""Command line entry point.

    uv run ad-automix demo                 # synthesise stems, mix, QC, plot -> out/demo
    uv run ad-automix mix EDL.json ASSETS --reference REF.wav  # your own stems -> out/<name>
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import soundfile as sf

from . import mix as M
from . import qc as Q
from .plot import comparison_figure, showcase_figure


def _load_reference(path: Path | None):
    if path is None or not Path(path).exists():
        return None
    return M._load(Path(path))


def run(edl_path: Path, asset_dir: Path, out_dir: Path, targets: list[str],
        reference_path: Path | None = None, match_mode: str = "mix") -> dict:
    edl = json.loads(edl_path.read_text())
    out_dir.mkdir(parents=True, exist_ok=True)
    stems = M.load_stems(edl, asset_dir)
    ref = _load_reference(reference_path)
    clean_vo = stems.vo
    # SFX timing: the engine places SFX from the EDL itself, so a timing check on its own output is
    # circular (and overlapping hits confuse the detector). Enable it only for externally timed SFX.
    qc_args = dict(clean_vo=clean_vo, sfx_bus=None, sfx_items=None, reference=ref,
                   tonal_on="bed" if match_mode == "music" else "mix")

    naive, naive_buses, naive_info = M.naive_mix(stems)
    sf.write(out_dir / "baseline_naive.wav", naive, M.SR, subtype="PCM_24")
    report = {"edl": edl["name"], "reference": Path(reference_path).name if ref is not None else None,
              "match_mode": match_mode,
              "baseline": {"info": naive_info,
                           "qc": {t: Q.run_qc(naive, naive_buses, M.TARGETS[t], **qc_args) for t in targets}}}

    # broadband = whole-bed duck (A/B reference); duck_only / duck_match = multiband sidechain duck
    variants = [("broadband", None, "broadband"), ("duck_only", None, "multiband")]
    if ref is not None:
        variants.append(("duck_match", ref, "multiband"))
    figure_inputs = {"baseline": (naive, naive_buses)}
    for t in targets:
        for name, r, mode in variants:
            out, buses, applied = M.automix(stems, t, M.MixParams(match_mode=match_mode, duck_mode=mode), reference=r)
            tag = f"automix_{name}_{t}"
            sf.write(out_dir / f"{tag}.wav", out, M.SR, subtype="PCM_24")
            M.save_json(applied, out_dir / f"{tag}_params.json")
            report[tag] = {"qc": Q.run_qc(out, buses, M.TARGETS[t], **qc_args)}
            if t == targets[0]:
                figure_inputs[name] = (out, buses)

    comparison_figure(figure_inputs, report, targets[0], ref, edl, out_dir / "comparison.png")
    if "broadband" in figure_inputs and "duck_only" in figure_inputs:
        lines = json.loads((out_dir / f"automix_duck_only_{targets[0]}_params.json").read_text())["duck_depth_per_line_db"]
        showcase_figure(figure_inputs, {**report, "_mb_lines": lines}, targets[0], edl, out_dir / "multiband_showcase.png")
    M.save_json(report, out_dir / "qc_report.json")
    return report


def _summary(report: dict) -> str:
    keys = ("integrated_lufs", "true_peak_dbtp", "vo_over_bed_lu", "speech_band_snr_db", "stoi", "tonal_distance_db")
    lines = []
    for t, q in report["baseline"]["qc"].items():
        lines.append(f"{'baseline vs ' + t:28s} " + " ".join(f"{k}={q['metrics'][k]}" for k in keys) + f" pass={q['all_pass']}")
    for tag, val in report.items():
        if tag.startswith("automix_"):
            q = val["qc"]
            lines.append(f"{tag:28s} " + " ".join(f"{k}={q['metrics'][k]}" for k in keys) + f" pass={q['all_pass']}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(prog="ad-automix")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--out", type=Path, default=Path("out/demo"))
    m = sub.add_parser("mix")
    m.add_argument("edl", type=Path)
    m.add_argument("assets", type=Path)
    m.add_argument("--out", type=Path, default=None)
    for p in (d, m):
        p.add_argument("--targets", nargs="+", default=["social", "ctv"], choices=list(M.TARGETS))
        p.add_argument("--reference", type=Path, default=None,
                       help="reference audio (any rate): a finished ad (--match-mode mix) or a music track (--match-mode music)")
        p.add_argument("--match-mode", choices=["mix", "music"], default="mix")
    args = ap.parse_args()

    if args.cmd == "demo":
        from .synth import write_demo_assets
        edl_path = Path(__file__).resolve().parents[2] / "examples" / "demo_edl.json"
        assets = args.out / "assets"
        if not (assets / "reference_ad.wav").exists():
            write_demo_assets(assets, json.loads(edl_path.read_text()))
        report = run(edl_path, assets, args.out, args.targets, args.reference or assets / "reference_ad.wav")
    else:
        name = json.loads(args.edl.read_text())["name"]
        report = run(args.edl, args.assets, args.out or Path("out") / name, args.targets, args.reference, args.match_mode)
    print(_summary(report))


if __name__ == "__main__":
    main()
