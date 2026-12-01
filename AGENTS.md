# AGENTS.md — working with ad-automix

You are probably here because someone pointed you at this repo and asked you to **mix ad audio**: a voiceover (VO), a music bed and maybe some sound effects. This file tells you how to set the repo up, run it, read the results and tune it. The README explains the idea in three slides; read those first if the user wants it explained.

## Start here (3 steps)

1. `uv sync && uv run pytest -q && uv run ad-automix demo`. If uv is missing, install it from https://docs.astral.sh/uv/. Success means "8 passed" and `out/demo/qc_report.json` exists.
2. Ask the user for their VO file(s), music, spot length and platform (social, CTV or both). Copy the files into `out/<spot>/assets/` and write `out/<spot>/edl.json` using the [EDL schema](#edl-schema); `examples/ad_style_edl.json` is the simplest template.
3. Run `uv run ad-automix mix out/<spot>/edl.json out/<spot>/assets --out out/<spot> --targets social`. Give the user `out/<spot>/automix_duck_only_social.wav`, and summarise `qc_report.json` in one or two lines. Then offer to tune (see the [cookbook](#tuning-cookbook)).

Everything below is reference.

## What it does, in one paragraph

`ad-automix` takes a VO, music (one file or a set of stems) and optional SFX, and renders a finished mix for each delivery platform. It trims noise from the edges of each VO clip. While the voice speaks, it ducks the music **only in the speech band (120 Hz–8 kHz)**, by as much as each line needs; lows and highs dip just 6 dB. It can optionally match tone to a reference track, then normalises loudness and caps true peak for the platform. Every decision is logged to JSON, and each run writes objective QC numbers plus two explanatory figures.

## Setup (about one minute)

Requirements: [uv](https://docs.astral.sh/uv/). uv fetches Python 3.11 if it's missing. No system audio libraries are needed: the `soundfile` wheels bundle libsndfile, which reads WAV, AIFF, FLAC, OGG and MP3.

```bash
uv sync                      # create .venv and install pinned deps
uv run pytest -q             # should print "8 passed"
uv run ad-automix demo       # synthetic end-to-end run -> out/demo/
```

On macOS the demo voice is made with the built-in `say` text-to-speech; elsewhere a synthetic buzz stands in. Check that `out/demo/qc_report.json` exists and that the `automix_*` entries show `"all_pass": true`.

## The main task: mix someone's audio

1. **Collect the inputs from the user.** You need the VO file(s), music (one file, or stems with roles), any SFX, the spot length, and the delivery targets (`social`, `ctv` or both). Optionally, a reference track whose tone they like, plus cut times for placing SFX.
2. **Put the audio in a folder git ignores,** for example `out/<spot-name>/assets/`. `out/` is in `.gitignore`. **Never commit audio**: it's large and usually licensed. Symlinks to the user's files are fine.
3. **Write an edit decision list (EDL),** a small JSON file; see the schema below. Copy `examples/ad_style_edl.json` (single music file) or `examples/human_voice_edl.json` (music as stems).
4. **Run it.**
   ```bash
   uv run ad-automix mix path/to/edl.json out/<spot-name>/assets --out out/<spot-name> --targets social ctv
   # with a reference track whose tone the music should take on:
   uv run ad-automix mix path/to/edl.json out/<spot-name>/assets --reference path/to/ref.wav --match-mode music
   ```
5. **Read the results** (see the next section). Then give the user `automix_duck_only_<target>.wav`, the recommended mix, along with `baseline_naive.wav` and `automix_broadband_<target>.wav` for comparison. Ask them to listen. QC numbers don't replace ears.
6. **Tune if needed** with `--param KEY=VALUE` (see the cookbook), re-run, and compare.

## Outputs of a run (`--out` folder)

| File | What it is |
|---|---|
| `automix_duck_only_<target>.wav` | **The recommended mix**: multiband sidechain duck, mastered for that target. |
| `automix_duck_match_<target>.wav` | The same plus reference match-EQ (only when `--reference` is given). |
| `automix_broadband_<target>.wav` | A/B variant: the whole bed ducks instead of just the speech band. |
| `baseline_naive.wav` | Stems summed at native level, peak-normalised: "no mix". |
| `*_params.json` | Every setting and decision: gains, per-line duck depth (`duck_depth_per_line_db`), VO trims (`vo_trims`), EQ curve. |
| `qc_report.json` | Objective QC per variant: `metrics`, `checks`, `all_pass`. |
| `comparison.png` | Before/after loudness, tonal balance and QC bars. |
| `multiband_showcase.png` | Six panels explaining the duck on this spot: per-band levels, gain reduction, spectrum while the VO speaks. |

The command also prints a one-line summary per variant.

## EDL schema

```json
{
  "name": "my_spot",                       // required; also the default output folder name
  "subtitle": "optional text for figure titles",
  "duration": 30.0,                        // required; spot length in seconds
  "cuts": [0.0, 7.5, 15.0],                // optional; cut times, used by figures
  "music": {                               // required; EITHER "file" OR "stems"
    "file": "music.mp3",
    "start_s": 0.0                         // optional; where in the music to start
    // "stems": [{"file": "drums.wav", "role": "drums"}, {"file": "vox.wav", "role": "vocal"}]
  },
  "vo": [                                  // required; one entry per VO clip or line
    {"file": "vo_01.wav", "start": 0.6, "text": "optional, for humans", "trim": true}
  ],
  "sfx": [                                 // optional
    {"file": "whoosh.wav", "cut": 7.5, "align": "peak"},
    {"file": "riser.wav", "cut": 15.0, "align": "end", "tail_s": 4.0}
  ]
}
```

(JSON doesn't allow comments; strip them.)

- **Files** are relative to the assets folder. Any sample rate or channel count works; everything is resampled to 48 kHz stereo.
- **`vo[].start`** is when the first *word* lands. Leading noise or silence is trimmed automatically; `"trim": false` turns that off for a clip.
- **`music.stems[].role`**: `vocal` stems (a sung vocal in the music) duck about 9 dB more than the rest. Other role names are labels only.
- **`sfx[].align`**: `peak` puts the loudest point on the cut (hits, whooshes), `end` puts the clip's end on the cut (risers), `start` puts its start there. `tail_s` keeps only the last N seconds of a long riser.

## Tuning cookbook

Run `uv run ad-automix params` to see every parameter and its default. Override any of them with `--param KEY=VALUE` (repeatable). The values used are recorded in each `*_params.json`.

| Symptom | Try |
|---|---|
| Voice still hard to follow | `--param speech_band_margin_lu=21`; if lines hit the cap, also `--param max_duck_db=-30` |
| The duck is too obvious or the music "pumps" | `--param speech_band_margin_lu=15` |
| Bass disappears under the voice | `--param low_duck_db=-3` |
| Music too loud *between* lines | `--param music_bed_offset_lu=-10` |
| Music too quiet overall | `--param music_bed_offset_lu=-5` |
| SFX too loud or too quiet | `--param sfx_offset_lu=-6` or `=0` |
| Sung vocal in the music clashes with the VO | Give that stem `"role": "vocal"` in the EDL |
| A long continuous read gets one duck depth | Split the VO into several EDL lines (one per sentence) |
| Trim cut a soft first word | Set `"trim": false` on that VO line |
| Voice read is uneven in level | `--param vo_level_range_db=6` (off by default; it lowered STOI on one test) |
| Music needs a different tone | `--reference <track> --match-mode music` |

## Reading QC (`qc_report.json`)

| Metric | Meaning | Provisional pass |
|---|---|---|
| `integrated_lufs`, `true_peak_dbtp` | Delivery loudness and peak | ±0.5 LU of target; at or under the ceiling |
| `vo_over_bed_lu` | Voice minus music while the voice speaks (broadband, so it understates multiband) | ≥ 10 |
| `speech_band_snr_db` | The same, within 1–4 kHz | ≥ 6 |
| `stoi` | Speech intelligibility, 0–1 | reported only |
| `tonal_distance_db` | Distance from the reference's tone (only with a reference) | reported only |

**Thresholds are uncalibrated.** Treat a pass as a guardrail, not a verdict. Ask the user to listen, and to compare `baseline` → `broadband` → `duck_only`. Targets: `social` ≈ −14 LUFS / −1 dBTP; `ctv` −24 LKFS / −2 dBTP. Check them against the platform's current spec.

## Using it from Python

```python
import json
from pathlib import Path
from ad_automix import mix as M, qc as Q

edl = json.loads(Path("my_edl.json").read_text())
stems = M.load_stems(edl, Path("out/my_spot/assets"))
out, buses, applied = M.automix(stems, "social", M.MixParams(speech_band_margin_lu=21))
report = Q.run_qc(out, buses, M.TARGETS["social"], stems.vo)
```

## Repo map

| Path | Contents |
|---|---|
| `src/ad_automix/mix.py` | `MixParams` (every setting), `load_stems`, `automix`, `master`, `naive_mix` |
| `src/ad_automix/dsp.py` | Filters, Linkwitz-Riley 3-band split, ducking envelope, VO trim, limiter, loudness, match-EQ |
| `src/ad_automix/qc.py` | Objective QC checks and thresholds |
| `src/ad_automix/plot.py` | `comparison.png` and `multiband_showcase.png` |
| `src/ad_automix/cli.py` | `ad-automix demo / mix / params` |
| `src/ad_automix/synth.py` | Synthetic demo stems |
| `examples/` | EDLs: `demo`, `real_stems` (songstarter stems), `human_voice` (36-stem multitrack), `ad_style` (ad bed + commercial read) |
| `docs/` | README figures and slides |
| `tests/` | `uv run pytest -q` |

The example EDLs other than `demo` reference audio that isn't in the repo. Use them as templates and point them at your own files.

## Ground rules

- Don't commit audio, `out/`, or anything the user gave you. Respect the licence of any third-party audio, and list attributions if you publish results.
- Keep the DSP dependency-light and permissively licensed (numpy/scipy). Don't add GPL libraries such as pedalboard or Matchering without asking.
- Every decision the engine makes should land in the params JSON. If you add a parameter, add it to `MixParams` so it's logged and overridable.
- Run `uv run pytest -q` before committing. If you change defaults, re-run the examples you can and update the README results.
- Ask before downloading audio from the web, and only use material whose licence allows it (CC0 or public domain, or CC BY with attribution).
