"""computes a used graphics log (same format as log_usage.lua) from state dumps
usage: usage_from_dumps.py out.txt dump_dir [dump_dir...]"""
import sys, glob, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mm2hw
pf = {}; mo = {}
for d in sys.argv[2:]:
    for f in sorted(glob.glob(d + "/*.bin")):
        st = mm2hw.State.load(f)
        s = st.scroll()
        p = st.playfield()
        for col in range(43):
            for r in range(32):
                row = ((s["pf_y"] >> 3) + r) & 63
                t = int(p[col * 64 + row])
                k = (t & 0x3FFF, t >> 15)
                pf[k] = pf.get(k, 0) + 1
        for e in mm2hw.mo_entries(st):
            x = (e["x"] - s["mo_x"]) & 0x1FF
            y = (-e["y"] - s["mo_y"] - e["h"] * 8) & 0x1FF
            if (x < 336 or x > 512 - 64) and (y < 240 or y > 512 - 64):
                k = (e["code"], e["w"], e["h"], e["color"], e["hflip"])
                mo[k] = mo.get(k, 0) + 1
with open(sys.argv[1], "w") as f:
    for (c, fl), n in pf.items():
        f.write("PF %04x %d %d\n" % (c, fl, n))
    for (c, w, h, col, fl), n in mo.items():
        f.write("MO %04x %d %d %d %d %d\n" % (c, w, h, col, fl, n))
print(len(pf), len(mo))
