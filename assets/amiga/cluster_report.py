"""palette merge report of a context: which arcade indexes share an Amiga color
and how different they really are in the logged palettes

usage: cluster_report.py CONTEXT [NB_PLANES]   (context in hex, ex: 01)
reads used_graphics/ctx_XX/palettes.bin, used.txt (+ common), like convert_graphics.py

cluster_report.py now also copies the marble sprites to the other players' colours,
like the converter, so its counts match. If you ever see a leak again, it will
show which entries were merged. Adding the culprit to DYNAMIC_INDEXES fixes it.

"""
import os, sys, glob
import numpy as np

this_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(this_dir, os.pardir, os.pardir, "tools"))
sys.argv = [sys.argv[0]] + sys.argv[1:]
ctx = int(sys.argv[1], 16)
nb_planes = int(sys.argv[2]) if len(sys.argv) > 2 else 6

# reuse the converter's readers without running it
src = open(os.path.join(this_dir, "convert_graphics.py")).read()
src = src[:src.index("contexts = sorted(")]
g = {"__file__": os.path.join(this_dir, "convert_graphics.py"), "__name__": "cg"}
sys.argv = [sys.argv[0], str(nb_planes)]
exec(compile(src, "convert_graphics.py", "exec"), g)
import palette_cluster

d = os.path.join(g["used_dir"], "ctx_%02x" % ctx)
pf_used, mo_used = g["read_used"](glob.glob(os.path.join(d, "*.txt")) + glob.glob(os.path.join(g["used_dir"], "common", "*.txt")))
g["propagate_player_colors"](mo_used)
P = g["read_palettes"](os.path.join(d, "palettes.bin"))
U = g["usage_weights"](pf_used, mo_used)
used = int((U > 0).sum())
reps, mp, err = palette_cluster.cluster(U, P, 1 << nb_planes, palette_cluster.dynamic_indexes(ctx))
print("context %02x: %d palettes, %d used indexes, %d colors, rms error %.1f" % (ctx, len(P), used, 1 << nb_planes, err ** 0.5))
if used <= (1 << nb_planes):
    print("fewer indexes than colors: no forced merge")

def rgb(c):
    return "%02x%02x%02x" % tuple(int(v) for v in c)

rows = []
for k, r in enumerate(reps):
    members = [i for i, v in mp.items() if v == k]
    for i in members:
        if i == r:
            continue
        dist = np.sqrt(((P[:, i, :] - P[:, r, :]) ** 2).sum(1))   # per palette
        worst = int(dist.argmax())
        rows.append((dist.max(), i, r, int((dist > 24).sum()), worst))
rows.sort(reverse=True)
print("\nmerged indexes (worst first): index -> representative, max RGB distance, "
      "palettes where they differ (dist>24) / total, colors in the worst palette, usage")
for dmax, i, r, ndiff, w in rows:
    if dmax < 1:
        continue
    print("  %02x -> %02x  dist %5.1f  differ in %3d/%d  %s vs %s  usage %d/%d" % (
        i, r, dmax, ndiff, len(P), rgb(P[w, i]), rgb(P[w, r]), U[i], U[r]))
print("\nfree merges (same color in all the logged palettes; palette_cluster.DYNAMIC_INDEXES are never merged)")
for dmax, i, r, ndiff, w in rows:
    if dmax < 1:
        print("  %02x -> %02x  color %s  usage %d/%d" % (i, r, rgb(P[0, i]), U[i], U[r]))
print("(index 00-7f: playfield, 80-ff: motion objects, palette (i>>4)&7)")
