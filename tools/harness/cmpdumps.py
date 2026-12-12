"""compare dumps of 2 harness runs (ident vs romzero/reloc): words that
differ only by a region delta (pointers) are ignored"""
import sys, glob, os, struct
a, b = sys.argv[1], sys.argv[2]
# offsets in dump image -> arcade address = 0x7C0000 + offset
# harness reloc layout (see mm2sim.c)
deltas = {0x7C0000 - 0xC20000, 0x7CFFC0 - 0xC30000, 0x7D0000 - 0xC40000, 0x7F8000 - 0xC60000, 0x600000 - 0xC00000, 0x607000 - 0xC10000, -0xA00000}
deltas = {d & 0xFFFFFFFF for d in deltas}
first = None
for fa in sorted(glob.glob(a + "/*.bin")):
    fb = os.path.join(b, os.path.basename(fa))
    if not os.path.exists(fb):
        continue
    da, db = open(fa, "rb").read(), open(fb, "rb").read()
    diffs = []
    i = 0
    while i < len(da) - 3:
        if da[i:i + 2] != db[i:i + 2]:
            # check long at i-2 or i
            ok = False
            for o in (i - 2, i):
                if o < 0: continue
                va = struct.unpack(">I", da[o:o + 4])[0]
                vb = struct.unpack(">I", db[o:o + 4])[0]
                if ((va - vb) & 0xFFFFFFFF) in deltas:
                    ok = True
                    i = o + 4
                    break
            if not ok:
                diffs.append(0x7C0000 + i)
                i += 2
        else:
            i += 2
    print(os.path.basename(fa), len(diffs), " ".join("%06x" % d for d in diffs[:12]))
