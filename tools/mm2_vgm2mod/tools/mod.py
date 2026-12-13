"""ProTracker MOD writer + minimal player (for checking conversions)"""
import struct, numpy as np
PAL_CLOCK = 3546895
PERIODS = [856,808,762,720,678,640,604,570,538,508,480,453,
           428,404,381,360,339,320,302,285,269,254,240,226,
           214,202,190,180,170,160,151,143,135,127,120,113]
NOTE_NAMES = ["C-","C#","D-","D#","E-","F-","F#","G-","G#","A-","A#","B-"]

class Sample:
    def __init__(self, name, data, volume=64, loop_start=0, loop_len=0, finetune=0):
        d = np.asarray(data)
        if d.dtype != np.int8:
            d = np.clip(np.round(d), -128, 127).astype(np.int8)
        if len(d) & 1:
            d = np.append(d, np.int8(0))
        self.name, self.data, self.volume = name, d, volume
        self.loop_start, self.loop_len, self.finetune = loop_start, loop_len, finetune

class Cell:
    __slots__ = ("note", "sample", "effect", "param")
    def __init__(self, note=None, sample=0, effect=0, param=0):
        self.note, self.sample, self.effect, self.param = note, sample, effect, param

class Module:
    def __init__(self, name="", nch=4):
        self.name = name
        self.samples = []           # up to 31
        self.patterns = []          # list of 64 x nch cells
        self.order = []
        self.nch = nch
    def new_pattern(self):
        p = [[Cell() for _ in range(self.nch)] for _ in range(64)]
        self.patterns.append(p)
        return p
    def save(self, fn):
        assert len(self.samples) <= 31
        out = bytearray()
        out += self.name.encode()[:20].ljust(20, b"\0")
        for i in range(31):
            if i < len(self.samples):
                s = self.samples[i]
                ls, ll = s.loop_start, s.loop_len
                if ll <= 2:
                    ls, ll = 0, 2
                out += s.name.encode()[:22].ljust(22, b"\0")
                out += struct.pack(">HBBHH", len(s.data) // 2, s.finetune & 15, s.volume, ls // 2, ll // 2)
            else:
                out += bytes(22) + struct.pack(">HBBHH", 0, 0, 0, 0, 1)
        out += struct.pack("BB", len(self.order), 127)
        out += bytes(self.order + [0] * (128 - len(self.order)))
        out += (b"M.K." if len(self.patterns) <= 64 else b"M!K!") if self.nch == 4 else b"%dCHN" % self.nch
        for p in self.patterns:
            for row in p:
                for c in row:
                    per = PERIODS[c.note] if c.note is not None else 0
                    out += struct.pack(">BBBB", (c.sample & 0xF0) | (per >> 8), per & 0xFF,
                                       ((c.sample & 15) << 4) | c.effect, c.param)
        for s in self.samples:
            out += s.data.tobytes()
        open(fn, "wb").write(out)
        return len(out)

def play(m, rate=44100, max_seconds=600):
    """renders the module (subset of effects: Bxx Cxx Dxx Fxx ECx EDx Axy) -> float32 stereo"""
    speed, bpm = 6, 125
    chans = [dict(s=None, pos=0.0, step=0.0, vol=0, per=0) for _ in range(m.nch)]
    out = []
    order_i, row = 0, 0
    seen = set()
    total = 0
    while order_i < len(m.order) and total < max_seconds * rate:
        if (order_i, row) in seen:
            break
        seen.add((order_i, row))
        pat = m.patterns[m.order[order_i]]
        cells = pat[row]
        next_order, next_row = None, None
        # row start: speed/tempo first
        for c in cells:
            if c.effect == 0xF and c.param:
                if c.param < 32: speed = c.param
                else: bpm = c.param
        for tick in range(speed):
            for ci, c in enumerate(cells):
                ch = chans[ci]
                delay = (c.param & 15) if (c.effect == 0xE and c.param >> 4 == 0xD) else 0
                if tick == delay:
                    if c.sample:
                        s = m.samples[c.sample - 1]
                        ch["s"] = s; ch["vol"] = s.volume
                    if c.note is not None and ch["s"] is not None:
                        ch["per"] = PERIODS[c.note]; ch["pos"] = 0.0
                        ch["step"] = PAL_CLOCK / ch["per"] / rate
                    if c.effect == 0xC:
                        ch["vol"] = min(64, c.param)
                if c.effect == 0xE and c.param >> 4 == 0xC and tick == (c.param & 15):
                    ch["vol"] = 0
                if c.effect in (1, 2) and tick > 0 and ch["per"]:
                    ch["per"] = min(856, max(113, ch["per"] + (c.param if c.effect == 2 else -c.param)))
                    ch["step"] = PAL_CLOCK / ch["per"] / rate
                if c.effect == 0xA and tick > 0:
                    ch["vol"] = max(0, min(64, ch["vol"] + (c.param >> 4) - (c.param & 15)))
            n = int(round(rate * 2.5 / bpm))
            buf = np.zeros((n, 2), np.float32)
            for ci, ch in enumerate(chans):
                s = ch["s"]
                if s is None or ch["step"] == 0 or ch["pos"] < 0:
                    continue
                idx = ch["pos"] + ch["step"] * np.arange(n)
                L = len(s.data)
                if s.loop_len > 2:
                    ls, ll = s.loop_start, s.loop_len
                    idx = np.where(idx >= ls + ll, ls + np.mod(idx - ls, ll), idx)
                    valid = np.ones(n, bool)
                else:
                    valid = idx < L
                ii = np.minimum(idx.astype(np.int64), L - 1)
                v = s.data[ii].astype(np.float32) * ch["vol"] / 64.0 * valid
                buf[:, 0 if ci % 4 in (0, 3) else 1] += v
                ch["pos"] += ch["step"] * n
                if s.loop_len > 2 and ch["pos"] >= s.loop_start + s.loop_len:
                    ch["pos"] = s.loop_start + np.mod(ch["pos"] - s.loop_start, s.loop_len)
                elif s.loop_len <= 2 and ch["pos"] >= L:
                    ch["pos"] = -1
            out.append(buf); total += n
        for c in cells:
            if c.effect == 0xB: next_order, next_row = c.param, 0
            if c.effect == 0xD: next_order, next_row = order_i + 1, (c.param >> 4) * 10 + (c.param & 15)
        if next_order is not None:
            order_i, row = next_order, next_row
        else:
            row += 1
            if row == 64:
                row = 0; order_i += 1
    return np.concatenate(out) if out else np.zeros((0, 2), np.float32)
