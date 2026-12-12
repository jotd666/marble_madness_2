"""YM2151 note extraction from a VGM"""
import sys, os, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vgm
KC_MAP = {0: 0, 1: 1, 2: 2, 4: 3, 5: 4, 6: 5, 8: 6, 9: 7, 10: 8, 12: 9, 13: 10, 14: 11}
def kc_to_midi(kc, kf=0):
    return (kc >> 4) * 12 + KC_MAP.get(kc & 15, 0) + 13 + kf / 64.0

CARRIERS = {0: [3], 1: [3], 2: [3], 3: [3], 4: [1, 3], 5: [1, 2, 3], 6: [1, 2, 3], 7: [0, 1, 2, 3]}
# operator order in our arrays: M1, C1, M2, C2 ; register slot offset: M1 +0, M2 +8, C1 +16, C2 +24
OP_SLOT = [0, 16, 8, 24]

class Chan:
    def __init__(self):
        self.reg = {}

def extract(v):
    """returns list of notes: dict(ch, t0, t1, kc, kf, patch(tuple), tl_events [(t, (tl per op))])
    and per-channel register state snapshots"""
    regs = [0] * 256
    notes = []
    active = [None] * 8
    def patch_of(ch):
        con = regs[0x20 + ch]
        ops = []
        for o in range(4):
            s = OP_SLOT[o] + ch
            ops.append((regs[0x40 + s], regs[0x60 + s], regs[0x80 + s], regs[0xA0 + s], regs[0xC0 + s], regs[0xE0 + s]))
        return (con & 0x3F, regs[0x38 + ch], tuple(ops))
    def tls(ch):
        return tuple(regs[0x60 + OP_SLOT[o] + ch] & 0x7F for o in range(4))
    for t, chip, r, x in v.events:
        if chip != "opm":
            continue
        regs[r] = x
        if r == 8:
            ch = x & 7
            on = (x >> 3) & 15
            if active[ch] is not None and (on == 0 or True):
                n = active[ch]
                if on == 0:
                    n["t1"] = t; notes.append(n); active[ch] = None
                    continue
                # retrigger
                n["t1"] = t; notes.append(n); active[ch] = None
            if on:
                active[ch] = dict(ch=ch, t0=t, t1=None, regs=list(regs), kc=regs[0x28 + ch], kf=regs[0x30 + ch] >> 2,
                                  slots=on, patch=patch_of(ch), pitch=[(t, regs[0x28 + ch], regs[0x30 + ch] >> 2)],
                                  tl=[(t, tls(ch))])
        elif active[(r & 7)] is not None and r >= 0x20:
            ch = r & 7
            n = active[ch]
            if 0x28 <= r < 0x38:
                n["pitch"].append((t, regs[0x28 + ch], regs[0x30 + ch] >> 2))
            elif 0x60 <= r < 0x80:
                n["tl"].append((t, tls(ch)))
            else:
                n.setdefault("other", []).append((t, r, x))
    for n in active:
        if n is not None:
            n["t1"] = v.end_time; notes.append(n)
    notes.sort(key=lambda n: (n["t0"], n["ch"]))
    return notes

if __name__ == "__main__":
    v = vgm.VGM(sys.argv[1])
    notes = extract(v)
    patches = {}
    for n in notes:
        p = n["patch"]
        # patch identity ignoring carrier TLs (volume)
        con = p[0] & 7
        key = (p[0], p[1], tuple(op if o not in CARRIERS[con] else (op[0],) + (0,) + op[2:] for o, op in enumerate(p[2])))
        n["pid"] = patches.setdefault(key, len(patches))
    print("notes", len(notes), "patches", len(patches))
    for ch in range(8):
        ns = [n for n in notes if n["ch"] == ch]
        if not ns: continue
        print("ch%d: %d notes, patches %s, midi %s..%s, pitch changes in note: %d, tl changes: %d" % (
            ch, len(ns), sorted({n["pid"] for n in ns}), min(kc_to_midi(n["kc"]) for n in ns), max(kc_to_midi(n["kc"]) for n in ns),
            sum(len(n["pitch"]) - 1 for n in ns), sum(len(n["tl"]) - 1 for n in ns)))
    for n in notes[:60]:
        print("%7d %7d ch%d pid%d midi %.2f slots %x tl %s %s" % (n["t0"], n["t1"] - n["t0"], n["ch"], n["pid"], kc_to_midi(n["kc"], n["kf"]), n["slots"], n["tl"][0][1], "P%d" % (len(n["pitch"]) - 1) if len(n["pitch"]) > 1 else ""))
