import numpy as np
import pyloudnorm as pyln

from ad_automix import dsp, mix as M, qc as Q

SR = 48_000
rng = np.random.default_rng(0)


def _noise(seconds, db=-12.0):
    return rng.standard_normal((int(seconds * SR), 2)) * dsp.db_to_lin(db)


def test_limiter_respects_true_peak_ceiling():
    x = _noise(3, db=0.0)
    y, _ = dsp.lookahead_limiter(x, SR, ceiling_db=-1.0)
    assert dsp.true_peak_db(y) <= -0.9


def test_master_hits_loudness_and_ceiling():
    x = _noise(10, db=-30.0)
    for target, spec in M.TARGETS.items():
        y, _ = M.master(x, target)
        assert abs(pyln.Meter(SR).integrated_loudness(y) - spec["lufs"]) < 0.5
        assert dsp.true_peak_db(y) <= spec["tp_ceiling_db"] + 0.05


def test_ducking_follows_key():
    n = 4 * SR
    key = np.zeros((n, 2))
    key[SR:2 * SR] = _noise(1, db=-10.0)  # "speech" from 1 s to 2 s
    gain, amt = dsp.activity_gain_curve(key, SR, n, depth_db=-9.0, threshold_db=-40.0)
    assert amt[int(1.5 * SR)] > 0.9          # ducked during speech
    assert amt[int(3.5 * SR)] < 0.1          # recovered well after
    assert amt[int(0.95 * SR)] > 0.2         # look-ahead starts before speech


def test_sfx_sync_detects_offset():
    n = 2 * SR
    bus = np.zeros((n, 2))
    hit = int(1.010 * SR)                    # transient 10 ms late
    bus[hit:hit + 100] = 1.0
    errs = Q.sfx_sync_errors_ms(bus, [{"cut": 1.0, "align": "peak"}])
    assert abs(errs[0] - 10.0) < 0.5


def test_match_eq_moves_tone_toward_reference():
    src = dsp.biquad(_noise(6), SR, "highshelf", 4000, gain_db=6)  # bright / harsh source
    ref = dsp.biquad(_noise(6), SR, "lowshelf", 150, gain_db=4)    # warm reference
    before = dsp.tonal_distance_db(src, ref, SR)
    f, curve = dsp.match_eq_curve(src, ref, SR, strength=1.0, max_db=12)
    after = dsp.tonal_distance_db(dsp.apply_eq_curve(src, SR, f, curve), ref, SR)
    assert after < 0.5 * before
    assert np.abs(curve).max() <= 12.0 + 1e-9


def test_3band_split_sums_flat():
    x = _noise(3)
    low, mid, high = dsp.split_3band(x, SR)
    f, a = dsp.average_spectrum_db(x, SR)
    _, b = dsp.average_spectrum_db(low + mid + high, SR)
    band = (f > 40) & (f < 16000)
    assert np.abs(a[band] - b[band]).max() < 1.0   # magnitude stays flat (all-pass sum)


def test_trim_vo_removes_leading_thump_and_trailing_silence():
    t = np.arange(int(0.6 * SR)) / SR
    thump = np.sin(2 * np.pi * 150 * t) * 0.03                       # low hum/bump, no voice-band energy
    speechy = dsp.bandpass(rng.standard_normal(SR), SR, 400, 3000)[:, 0] * 0.3   # 1 s of voice-band "speech"
    clip = np.concatenate([np.zeros(SR // 2), thump, np.zeros(SR // 2), speechy, np.zeros(SR)])
    y, head, tail = dsp.trim_vo(clip, SR)
    assert 1.45 < head < 1.65          # thump and leading silence gone, ~80 ms pre-roll kept
    assert 0.7 < tail < 0.95           # trailing silence trimmed, ~150 ms tail kept


def test_param_overrides_are_typed_and_validated():
    import pytest
    from ad_automix.cli import parse_params
    assert parse_params(["vo_margin_lu=12", "low_duck_db=-3"]) == {"vo_margin_lu": 12.0, "low_duck_db": -3.0}
    with pytest.raises(SystemExit):
        parse_params(["not_a_param=1"])
    with pytest.raises(SystemExit):
        parse_params(["duck_mode=broadband"])
