"""render single FM notes with Nuked-OPM (via opmrender)"""
import os, struct, subprocess, tempfile, numpy as np
from scipy.signal import resample_poly
from fractions import Fraction
HERE = os.path.dirname(os.path.abspath(__file__))
OPM_CLOCK = 3579545
OPM_RATE = OPM_CLOCK / 64.0
GLOBAL = [0x01, 0x0F, 0x18, 0x19, 0x1B]
def chan_regs(regs, ch):
    out = []
    for r in range(0x20, 0x40, 8):
        out.append((r, regs[r + ch]))
    for r in range(0x40, 0x100, 8):
        for o in (0, 8, 16, 24):
            pass
    for base in range(0x40, 0x100, 0x20):
        for o in (0, 8, 16, 24):
            out.append((base + o, regs[base + o + ch]))
    return out

def render(notes, length_s, rate):
    """notes: list of dict(regs, ch, kc, kf, slots, t_on (s), t_off (s), tl=(4 TLs) optional)
    each note goes to its own OPM channel (max 8) and all are mixed (chords).
    returns float32 mono at rate"""
    ev = []
    t = 0
    first = notes[0]["regs"]
    for r in GLOBAL:
        ev.append((0, r, first[r] & (0xFD if r == 1 else 0xFF)))
    for i, n in enumerate(notes):
        for r, v in chan_regs(n["regs"], n["ch"]):
            r2 = (r & ~7) | i
            if r == 0x20 or (r & ~7) == 0x20:
                v |= 0xC0
            ev.append((0, r2, v))
        if "tl" in n and n["tl"] is not None:
            for o, slot in enumerate((0, 16, 8, 24)):
                ev.append((0, 0x60 + slot + i, n["tl"][o]))
        ev.append((0, 0x28 + i, n["kc"]))
        ev.append((0, 0x30 + i, n["kf"] << 2))
    for i, n in enumerate(notes):
        ev.append((int(n["t_on"] * OPM_RATE) + 64, 8, (n["slots"] << 3) | i))
        ev.append((int(n["t_off"] * OPM_RATE) + 64, 8, i))
    ev.sort(key=lambda e: e[0])
    tmp = tempfile.mkdtemp()
    with open(tmp + "/ev.bin", "wb") as f:
        for tt, r, v in ev:
            f.write(struct.pack("<IBBH", tt, r, v, 0))
    nb = int(length_s * OPM_RATE) + 64
    subprocess.check_call([os.path.join(HERE, os.pardir, "opmrender"), tmp + "/ev.bin", tmp + "/o.raw", str(nb)])
    d = np.fromfile(tmp + "/o.raw", np.int16).reshape(-1, 2).astype(np.float32).mean(1)[64:]
    fr = Fraction(rate / OPM_RATE).limit_denominator(2000)
    return resample_poly(d, fr.numerator, fr.denominator).astype(np.float32)
