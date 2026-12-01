# ad-automix

Automatic audio mixing for short video ads. A voiceover (VO), music and sound effects go in; one finished mix per delivery platform comes out, along with objective QC checks and a record of every decision.

**Status: v0.5 prototype.** It has been tested on four examples, including a royalty-free ad bed with a real commercial voiceover read. It has **not** been validated by blind listening tests or on a production ad pipeline.

## How it works, in three slides

![Voice and music fight over the same frequencies](docs/slides/slide_1_problem.png)

![Turn down only the clashing part, only while someone talks](docs/slides/slide_2_fix.png)

![Real song, real voice: what changed](docs/slides/slide_3_results.png)

## Get started: paste this into your agent

Copy this line into Claude Code, Codex, Cursor or any coding agent:

```text
Clone https://github.com/vdegenova/ad-automix, follow its AGENTS.md to set it up and run the demo, then ask me for my voiceover and music files and mix them into a 30-second social ad.
```

That's all. The agent installs everything, checks that it works, asks for your audio, renders the mix and tells you how it scored. [AGENTS.md](AGENTS.md) tells the agent the rest.

Follow-ups you can paste afterwards:

```text
The voice is still hard to hear on line 2. Tune it and re-render.
```

```text
Also make a TV (CTV) version, and use ref.wav as the tone reference for the music.
```

Your audio stays in the git-ignored `out/` folder and is never committed.

**Or run it yourself in one line** (needs [uv](https://docs.astral.sh/uv/)):

```bash
git clone https://github.com/vdegenova/ad-automix && cd ad-automix && uv sync && uv run ad-automix demo
```

## Quick start (by hand)

```bash
uv sync
uv run pytest -q
uv run ad-automix demo                       # synthetic end-to-end run -> out/demo/
uv run ad-automix params                     # list every tunable setting
uv run ad-automix mix EDL.json ASSETS_DIR --targets social ctv [--reference REF --match-mode music] [--param KEY=VALUE ...]
```

The recommended output is `automix_duck_only_<target>.wav`. See [AGENTS.md](AGENTS.md#edl-schema) for the EDL format.

![pipeline](docs/pipeline.png)

## Approach

Reference-matching plugins (Ozone, Pro-Q EQ Match, REFERENCE, Matchering) work on the finished stereo mix. They fix tone, but they can't see the voice and the music separately, so they can't stop the music fighting the VO over time. A mix engineer solves that with a **sidechained multiband duck**: the music dips only in the speech band while the voice talks. That's step 1 here.

1. **Balance + multiband sidechain duck.** Each VO clip is first **trimmed of leading and trailing non-speech**: silence, mic bumps, hum and handling noise. A frame counts as speech if it is loud enough *and* has enough 250 Hz–4 kHz energy, so low thumps don't pass. The amount trimmed is logged. Then VO goes to an anchor level, music 7 LU below it, and SFX snap to their cuts. The bed (music + SFX) is split into three bands with Linkwitz-Riley crossovers at 120 Hz and 8 kHz. While the VO speaks:
   - the **speech band** (120 Hz–8 kHz) ducks adaptively, **per VO line**, deep enough to keep the VO's speech band 18 LU above the bed's (−9 to −24 dB);
   - lows and highs dip only 6 dB, so kick, bass and air stay.

   Stems tagged `vocal` (sung) duck a further 9 dB, because a singer clashes most with a speaker. The depth chosen for each line is logged. A broadband (whole-bed) duck is always rendered alongside as an A/B variant.
2. **Reference match-EQ** (optional). Compare the long-term average spectrum with a reference, and apply a smoothed, level-neutral, capped correction (±9 dB, 80% strength) as one linear-phase FIR.
   - `--match-mode mix` matches the whole mix to a reference ad.
   - `--match-mode music` matches the music to a reference track.
3. **Master.** Loudness-normalise per delivery target, true-peak limit, re-check.

Delivery targets live in `TARGETS` in `src/ad_automix/mix.py`:

- `social`: about −14 LUFS, −1 dBTP. Common practice; Meta and TikTok publish no official spec.
- `ctv`: −24 LKFS, −2 dBTP (ATSC A/85).

Check both against each platform's current spec. All settings are in `MixParams` (`src/ad_automix/mix.py`).

**QC** (`src/ad_automix/qc.py`):

- integrated loudness and true peak against the target;
- VO-over-bed, the median momentary loudness gap while the VO speaks. It's a broadband measure, so it understates how clear a multiband mix is;
- speech-band SNR (1–4 kHz);
- STOI intelligibility, scored against the VO as processed in the mix, so it measures masking by the bed;
- tonal distance to the reference;
- clipping.

**Thresholds are provisional and uncalibrated.** They should be fitted to blind human "ship as-is / needs a fix" ratings.

## Outputs

Each run writes:

- `baseline_naive.wav`;
- `automix_broadband_*.wav`, `automix_duck_only_*.wav` (multiband) and, with a reference, `automix_duck_match_*.wav`;
- a `*_params.json` per mix, with every gain, per-line duck depth and EQ curve;
- `qc_report.json`, `comparison.png` and `multiband_showcase.png`.

Audio of any common format or sample rate is resampled to 48 kHz. Music can be one file or a list of role-tagged stems. See `examples/`.

## How the multiband duck works

Every run with both duck modes also writes `multiband_showcase.png`, which walks through the algorithm on that spot:

1. **Before:** voice and bed loudness with stems summed at native level.
2. **After:** the same, after the full pipeline.
3. **Inside the duck:** each band of the bed (lows, speech band, highs) before the duck (dotted) and after (solid), with the VO-speaking regions shaded.
4. **Gain reduction per band:** the adaptive speech-band duck for each VO line, the fixed low/high dip, and the broadband duck for comparison.
5. **Spectrum while the VO speaks:** the bed with no duck, the broadband duck and the multiband duck, against the voice. It shows how much low end multiband keeps.
6. **QC:** baseline vs broadband vs multiband.

A header box lists the defaults in use and the speech-band depth chosen for each line.

![multiband showcase, real multitrack](docs/multiband_showcase_multitrack.png)

On the dense 36-stem multitrack, the speech band ducks −9, −13, −20 and −18 dB on the four VO lines, while the lows dip only 6 dB. While the VO speaks, the bed keeps **+5.8 dB more low end and high end than the broadband duck**, at equal intelligibility (STOI 0.88 vs 0.89).

On the ad spot (`docs/multiband_showcase_ad_spot.png`), the bed was already 12 LU below the voice. The speech band needed only the minimum −9 dB, so multiband and broadband differ by just 3 dB in the lows. Multiband's advantage grows with how dense the music is.

## Results

| Example | Material | STOI baseline → broadband → **multiband** | Speech-band SNR (dB), baseline → multiband |
|---|---|---|---|
| `ad_style_edl.json` | Royalty-free ad bed + real commercial VO read | 0.29 → 0.96 → **0.96** | −20.7 → +23.3 |
| `human_voice_edl.json` | 36-stem multitrack + public-domain audiobook narration | 0.41 → 0.89 → **0.88** | −0.6 → +22.0 |
| `real_stems_edl.json` | 8-stem songstarter (sung vocal) + TTS | 0.59 → 0.98 → **0.98** | −18.6 → +9.9 |
| `demo` | Synthetic thin/harsh bed + TTS | 0.67 → 0.98 → **0.98** | −11.7 → +10.9 |

In every run, both automix variants pass the provisional QC and the baseline fails.

![ad style](docs/ad_style_comparison.png)

What the tests showed:

- **Multiband matches broadband on intelligibility while ducking the low end far less** (−6 dB versus up to −17 dB for broadband on the real multitrack). The difference is heard as weight under the voice, so it needs a listening check.
- **Crossovers matter.** At 250 Hz / 5 kHz, multiband lost intelligibility (STOI 0.81 vs 0.87): bass harmonics around 150–250 Hz still masked the voice. 120 Hz / 8 kHz closed the gap.
- **A fixed duck isn't enough on real material.** A dense arrangement, or an impact tail under one line, needed 14–17 dB on some lines and 9 dB on others. Hence the per-line adaptive depth.
- **Reference match fixes tone but can only redistribute what's there.** A track with no bass gets a capped boost, not real bass. Choosing the reference is a creative decision.
- **Real reads carry junk at the edges.** The ad read had 3.1 s of mic bump and silence before the first word, and the engine treated it as a spoken line (a false −22 dB duck). Two narration phrases also had isolated low thumps at their edges. All are now trimmed automatically. Thumps *inside* a read are not handled yet.
- **A VO leveller (±6 dB) lowered STOI** on the narration test, so it's off by default (`vo_level_range_db`).

Known limits:

- The per-line duck uses one depth for a long continuous read. In the ad-style test, the 40-second read got a single −9 dB value.
- The VO trim only cleans the head and tail of each clip; noise between phrases passes through (a gate or expander would be next).
- SFX are levelled as a bus, not per hit.
- QC thresholds are uncalibrated.
- Nothing has been blind-tested with listeners.

## Next steps

1. A blind A/B listening test (baseline, broadband, multiband) on real ads, to calibrate the QC thresholds.
2. A time-varying speech-band duck inside long reads (sliding window instead of per line).
3. Per-hit SFX levels with a ceiling relative to the VO.
4. Benchmarks against hosted services (RoEx Tonn multitrack, Auphonic multitrack ducking).

## Third-party audio used in local tests (not included in this repo)

- "Wallpaper" by Kevin MacLeod (incompetech.com), licensed under Creative Commons: By Attribution.
- Freesound sound #837664, "PulseFuel Gummies" by andreamedinahern, CC0.
- "Americanisms", LibriVox *Short Nonfiction Collection Vol. 021*, public domain.
- Library SFX, stems and reference tracks from the author's own licensed sample collections.

## Dependencies and licence

The DSP is written in numpy/scipy, with no GPL libraries:

- numpy, scipy, matplotlib (BSD-style);
- soundfile (BSD-3);
- pyloudnorm and pystoi (MIT).

The code is released under the [MIT licence](LICENSE). Third-party audio used in local tests is not part of the repo and keeps its own licence.
