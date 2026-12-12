"""OKIM6295 (VGM) helpers: phrase triggers and ADPCM decoding"""
import numpy as np
import mod as M
STEP = [int(16.0 * (11.0 / 10.0) ** i) for i in range(49)]
ADJ = [-1, -1, -1, -1, 2, 4, 6, 8]
def rate(v):
    pin7 = 0
    for t, c, r, x in v.events:
        if c == "oki" and r == 0x0C:
            pin7 = x
    return v.oki_clock / (132 if pin7 else 165)
def mod_note(v):
    """mod note index whose PAL playback rate is the closest to the OKI rate"""
    r = rate(v)
    return min(range(36), key=lambda i: abs(M.PAL_CLOCK / M.PERIODS[i] - r))
def phrase_bounds(v, ph):
    rom = v.oki_rom
    o = ph * 8
    s = ((rom[o] << 16) | (rom[o + 1] << 8) | rom[o + 2]) & 0x3FFFF
    e = ((rom[o + 3] << 16) | (rom[o + 4] << 8) | rom[o + 5]) & 0x3FFFF
    return s, e
def decode_phrase(v, ph):
    s, e = phrase_bounds(v, ph)
    data = v.oki_rom[s:e + 1]
    sig, idx = 0, 0
    out = np.zeros(len(data) * 2, np.float32)
    k = 0
    for b in data:
        for nib in (b >> 4, b & 15):
            st = STEP[idx]
            diff = ((2 * (nib & 7) + 1) * st) >> 3
            if nib & 8: diff = -diff
            sig = max(-2048, min(2047, sig + diff))
            idx = max(0, min(48, idx + ADJ[nib & 7]))
            out[k] = sig; k += 1
    return out * 16
def triggers(v, end_time=None):
    """phrase starts: list of dict(time, phrase, voice, att)"""
    out = []
    pending = None
    for t, c, r, x in v.events:
        if c != "oki" or r != 0:
            continue
        if end_time is not None and t >= end_time:
            break
        if pending is not None:
            for vo in range(4):
                if x & (0x10 << vo):
                    out.append(dict(time=pending[0], phrase=pending[1], voice=vo, att=x & 15))
            pending = None
        elif x & 0x80:
            pending = (t, x & 0x7F)
    return out

VOL = [0x20, 0x16, 0x10, 0x0B, 0x08, 0x06, 0x04, 0x03, 0x02, 0, 0, 0, 0, 0, 0, 0]
def att_gain(att):
    return VOL[att & 15] / 32.0
def render(v, out_rate=44100, length=None):
    """reference mix of the OKI voices (mono float, same scale as the OPM render)"""
    from scipy.signal import resample_poly
    from fractions import Fraction
    r = rate(v)
    n = int((length or v.end_time) * out_rate / 44100) + out_rate
    out = np.zeros(n, np.float32)
    stops = [(t, x) for t, c, rr, x in v.events if c == "oki" and rr == 0 and not (x & 0x80)]
    trig = triggers(v)
    fr = Fraction(out_rate / r).limit_denominator(1000)
    cache = {}
    for i, t in enumerate(trig):
        ph = t["phrase"]
        if ph not in cache:
            cache[ph] = resample_poly(decode_phrase(v, ph), fr.numerator, fr.denominator).astype(np.float32)
        d = cache[ph] * att_gain(t["att"])
        # stopped by a stop command for the voice or by the next trigger on the voice
        end = None
        for ts, x in stops:
            if ts > t["time"] and x & (0x08 << t["voice"]):
                end = ts; break
        for t2 in trig[i + 1:]:
            if t2["voice"] == t["voice"]:
                end = min(end, t2["time"]) if end else t2["time"]; break
        a = int(t["time"] * out_rate / 44100)
        L = len(d) if end is None else min(len(d), int((end - t["time"]) * out_rate / 44100))
        L = min(L, n - a)
        if L > 0:
            out[a:a + L] += d[:L]
    return out
