"""merges the graphics logs dumped by the Amiga program (non-RELEASE build:
when leaving a context, and with the "D" key) into used_graphics/ctx_XX/

  log_CC_NNN_t: 16384 bytes, playfield tile codes (bit 0: drawn, bit 1: drawn flipped)
  log_CC_NNN_m: motion object keys, 4096 longs (0: free),
                0x80000000 + code<<16 + w<<12 + h<<8 + (color&7)<<4 + hflip
  log_CC_NNN_p: palettes (256 words, IRGB 1555), only when they changed

used_graphics/ctx_XX/used.txt: "PF code flip 1" / "MO code w h color flip 1" lines
used_graphics/ctx_XX/palettes.bin: the distinct palettes (512 bytes each)

usage: import_amiga_logs.py log_dir [log_dir...] [--delete]
"""
import os, sys, glob, re, struct
import numpy as np
this_dir = os.path.dirname(os.path.abspath(__file__))
used_dir = os.path.join(this_dir, "used_graphics")

def read_used(fn):
    pf, mo = set(), set()
    if os.path.exists(fn):
        for l in open(fn):
            t = l.split()
            if t and t[0] == "PF":
                pf.add((int(t[1], 16), int(t[2])))
            elif t and t[0] == "MO":
                mo.add((int(t[1], 16), int(t[2]), int(t[3]), int(t[4]), int(t[5])))
    return pf, mo

def write_used(fn, pf, mo):
    with open(fn, "w") as f:
        for c, fl in sorted(pf):
            f.write("PF %04x %d 1\n" % (c, fl))
        for k in sorted(mo):
            f.write("MO %04x %d %d %d %d 1\n" % k)

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    delete = "--delete" in sys.argv
    files = []
    for d in args:
        files += glob.glob(os.path.join(d, "log_??_???_?"))
    by_ctx = {}
    if not files:
        print("no log files (log_CC_NNN_x) in %s" % ", ".join(os.path.abspath(d) for d in args))
        return    
    for fn in files:
        m = re.match(r"log_([0-9a-f]{2})_([0-9a-f]{3})_([tmp])$", os.path.basename(fn))
        if m:
            by_ctx.setdefault(int(m.group(1), 16), []).append((m.group(3), fn))
    for ctx, lst in sorted(by_ctx.items()):
        d = os.path.join(used_dir, "ctx_%02x" % ctx)
        os.makedirs(d, exist_ok=True)
        pf, mo = read_used(os.path.join(d, "used.txt"))
        n_pf, n_mo = len(pf), len(mo)
        pal_fn = os.path.join(d, "palettes.bin")
        pals = set()
        if os.path.exists(pal_fn):
            data = open(pal_fn, "rb").read()
            pals = {data[i:i + 512] for i in range(0, len(data), 512)}
        n_pal = len(pals)
        for kind, fn in lst:
            data = open(fn, "rb").read()
            if kind == "t":
                a = np.frombuffer(data, np.uint8)
                for c in np.nonzero(a & 1)[0]:
                    pf.add((int(c), 0))
                for c in np.nonzero(a & 2)[0]:
                    pf.add((int(c), 1))
            elif kind == "m":
                for k in struct.unpack(">%dI" % (len(data) // 4), data):
                    if k & 0x80000000:
                        mo.add(((k >> 16) & 0x3FFF, (k >> 12) & 15, (k >> 8) & 15, (k >> 4) & 7, k & 1))
            else:
                for i in range(0, len(data) - 511, 512):
                    pals.add(data[i:i + 512])
        write_used(os.path.join(d, "used.txt"), pf, mo)
        with open(pal_fn, "wb") as f:
            for p in sorted(pals):
                f.write(p)
        print("context %02x: %d files, tiles %d (+%d), objects %d (+%d), palettes %d (+%d)" % (
            ctx, len(lst), len(pf), len(pf) - n_pf, len(mo), len(mo) - n_mo, len(pals), len(pals) - n_pal))
        if delete:
            for kind, fn in lst:
                os.remove(fn)

main()
