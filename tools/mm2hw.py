"""Marble Madness II arcade hardware helpers (decoding ROMs, palette, VAD state,
playfield & motion objects) used by the conversion and analysis tools.
Formats follow MAME's marblmd2.cpp / atarivad.cpp / atarimo.cpp."""
import os, struct
import numpy as np

ROMDIR = os.environ.get("MM2_ROMDIR", os.path.join(os.path.dirname(__file__), os.pardir, "mame"))


def _rd(name):
    for n in (name, name.upper(), name.lower()):
        p = os.path.join(ROMDIR, n)
        if os.path.exists(p):
            return open(p, "rb").read()
    raise FileNotFoundError(name)

def load_program():
    out = bytearray()
    for h, l in (("rom0h.20c", "rom0l.18c"), ("rom1h.20e", "rom1l.18e")):
        hd, ld = _rd(h), _rd(l)
        b = bytearray(len(hd) * 2)
        b[0::2] = hd
        b[1::2] = ld
        out += b
    return bytes(out)

_pf_cache = None
def pf_tiles():
    """returns uint8 array [16384,8,8] of 8-bit pixel values (bit 7 = priority)"""
    global _pf_cache
    if _pf_cache is None:
        lo = b"".join(_rd(n) for n in ("pf0l.3p", "pf1l.3m", "pf2l.3k", "pf3l.3j"))
        hi = b"".join(_rd(n) for n in ("pf0h.1p", "pf1h.1m", "pf2h.1k", "pf3h.1j"))
        a = np.frombuffer(lo, np.uint8).reshape(-1, 8, 4)
        b = np.frombuffer(hi, np.uint8).reshape(-1, 8, 4)
        t = np.empty((a.shape[0], 8, 8), np.uint8)
        t[:, :, 0::2] = a
        t[:, :, 1::2] = b
        _pf_cache = t
    return _pf_cache

_mo_cache = None
def mo_tiles():
    """returns uint8 array [16384,8,8] of 4-bit pens"""
    global _mo_cache
    if _mo_cache is None:
        lo = _rd("mo0l.7p") + _rd("mo1l.10p")
        hi = _rd("mo0h.12p") + _rd("mo1h.14p")
        a = np.frombuffer(lo, np.uint8).reshape(-1, 8, 2)
        b = np.frombuffer(hi, np.uint8).reshape(-1, 8, 2)
        t = np.empty((a.shape[0], 8, 8), np.uint8)
        t[:, :, 0] = b[:, :, 0] >> 4
        t[:, :, 1] = b[:, :, 0] & 15
        t[:, :, 2] = a[:, :, 0] >> 4
        t[:, :, 3] = a[:, :, 0] & 15
        t[:, :, 4] = b[:, :, 1] >> 4
        t[:, :, 5] = b[:, :, 1] & 15
        t[:, :, 6] = a[:, :, 1] >> 4
        t[:, :, 7] = a[:, :, 1] & 15
        _mo_cache = t
    return _mo_cache

BASE = 0x7C0000

class State:
    """snapshot of 0x7C0000-0x7FBFFF (as dumped by the MAME lua script)"""
    def __init__(self, data):
        self.d = data
    @classmethod
    def load(cls, fn):
        return cls(open(fn, "rb").read())
    def w(self, a):
        o = a - BASE
        return (self.d[o] << 8) | self.d[o + 1]
    def words(self, a, n):
        o = a - BASE
        return np.frombuffer(self.d[o:o + 2 * n], ">u2").astype(np.int32)
    def palette_raw(self):
        o = 0x7C0000 - BASE
        hi = np.frombuffer(self.d[o:o + 1024:4], np.uint8).astype(np.int32)
        lo = np.frombuffer(self.d[o + 2:o + 1024:4], np.uint8).astype(np.int32)
        return (hi << 8) | lo
    def palette_rgb(self):
        return irgb1555_to_rgb(self.palette_raw())
    def vad_params(self):
        """scroll parameters: control regs then EOF override (non zero entries)"""
        ctrl = list(self.words(0x7CFFC0, 32))
        eof = list(self.words(0x7DBF00, 32))
        for i in range(0x1C):
            if eof[i]:
                ctrl[i] = eof[i]
        p = {}
        for i in range(0x10, 0x1C):
            v = ctrl[i]
            p[v & 15] = (v >> 7) & 0x1FF
        return p, ctrl
    def scroll(self):
        p, ctrl = self.vad_params()
        pf0x, pf1x = p.get(11, 0), p.get(10, 0)
        xs = (pf0x + (pf1x & 7) + 4) & 0x1FF
        return dict(pf_x=xs, pf_y=p.get(15, 0), mo_x=p.get(9, 0), mo_y=p.get(13, 0))
    def playfield(self):
        return self.words(0x7D8000, 64 * 64)   # index = col*64+row
    def slip(self):
        return self.words(0x7DBF80, 64)
    def mob(self):
        return self.words(0x7DA000, 1024 * 4).reshape(1024, 4)

def pal6(v):
    return (v << 2) | (v >> 4)

def irgb1555_to_rgb(raw):
    raw = np.asarray(raw)
    i = (raw >> 15) & 1
    r = (((raw >> 10) & 31) << 1) | i
    g = (((raw >> 5) & 31) << 1) | i
    b = ((raw & 31) << 1) | i
    return np.stack([pal6(r), pal6(g), pal6(b)], -1).astype(np.uint8)

def mo_entries(st):
    """yields decoded motion objects reachable from the SLIP lists, in render
    order, with the band range (min,max) they're visible in.
    returns list of dicts"""
    mob = st.mob()
    slip = st.slip()
    s = st.scroll()
    out = {}
    order = []
    for band in range(64):
        link = slip[band] & 0x3FF
        visited = set()
        while link not in visited and len(visited) < 1024:
            visited.add(link)
            e = mob[link]
            if link not in out:
                out[link] = dict(index=link, w=e, bands=[band])
                order.append(link)
            else:
                out[link]["bands"].append(band)
            link = e[0] & 0x3FF
    res = []
    for link in order:
        e = out[link]["w"]
        res.append(dict(index=link, code=e[1] & 0x7FFF, hflip=(e[1] >> 15) & 1,
                        color=e[2] & 15, prio=(e[2] >> 4) & 7, x=(e[2] >> 7) & 0x1FF,
                        y=(e[3] >> 7) & 0x1FF, w=((e[3] >> 4) & 7) + 1, h=(e[3] & 7) + 1,
                        bands=out[link]["bands"], raw=tuple(int(v) for v in e)))
    return res

def render(st, width=336, height=240, objects=True):
    """reference renderer -> (rgb image, pf index image, mo index image)"""
    pft = pf_tiles()
    mot = mo_tiles()
    pal = st.palette_rgb()
    s = st.scroll()
    pf = st.playfield()
    full = np.zeros((512, 512), np.uint8)
    codes = (pf & 0x3FFF).reshape(64, 64)   # [col,row]
    flips = ((pf >> 15) & 1).reshape(64, 64)
    tiles = pft[codes]                      # col,row,8,8
    tiles = np.where(flips[:, :, None, None] == 1, tiles[:, :, :, ::-1], tiles)
    full = tiles.transpose(1, 2, 0, 3).reshape(512, 512)
    ys = (np.arange(height) + s["pf_y"]) & 511
    xs = (np.arange(width) + s["pf_x"]) & 511
    pfimg = full[ys][:, xs]
    out = (pfimg & 0x7F).astype(np.int32)
    moimg = np.full((height, width), -1, np.int32)
    if objects:
        mob = st.mob(); slip = st.slip()
        xoff = 0
        for band in range(64):
            link = slip[band] & 0x3FF
            bandtop = ((band << 3) - s["mo_y"]) & 511
            if bandtop >= height:
                bandtop -= 512
            y0, y1 = max(bandtop, 0), min(bandtop + 8, height)
            if y0 >= y1:
                continue
            visited = set()
            while link not in visited:
                visited.add(link)
                e = mob[link]
                code = e[1] & 0x7FFF
                hflip = (e[1] >> 15) & 1
                color = e[2] & 15
                x = ((e[2] >> 7) & 0x1FF) + xoff - s["mo_x"]
                ypos = -((e[3] >> 7) & 0x1FF) - s["mo_y"]
                w = ((e[3] >> 4) & 7) + 1
                h = (e[3] & 7) + 1
                ypos -= h << 3
                x &= 511; ypos &= 511
                if x >= width: x -= 512
                if ypos >= height: ypos -= 512
                for ty in range(h):
                    for tx in range(w):
                        t = mot[(code + ty * w + tx) & 0x3FFF]
                        if hflip:
                            t = t[:, ::-1]
                            sx = x + (w - 1 - tx) * 8
                        else:
                            sx = x + tx * 8
                        sy = ypos + ty * 8
                        for yy in range(8):
                            py = sy + yy
                            if py < y0 or py >= y1:
                                continue
                            for xx in range(8):
                                px = sx + xx
                                if 0 <= px < width and t[yy, xx]:
                                    moimg[py, px] = color * 16 + t[yy, xx]
                link = e[0] & 0x3FF
        m = moimg >= 0
        prio = (pfimg & 0x80) != 0
        hi = (moimg & 0x80) != 0
        draw = m & (~prio | hi)
        out = np.where(draw, moimg | 0x80, out)
    return pal[out], pfimg, moimg
