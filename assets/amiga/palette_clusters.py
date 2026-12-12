"""
global arcade palette index -> Amiga color register mapping

the Amiga palette is DYNAMIC: each frame, Amiga color k gets the arcade
palette entry of the representative index of cluster k, so palette changes
(level palettes, fades, color cycling) work like on the arcade. The
graphics are converted once with the index -> k mapping.

cost to merge clusters = sum over sampled frames of usage-weighted squared
RGB distance between the members and the representative's color

usage: palette_clusters.py nb_colors dump_dir [dump_dir...] > clusters.json
"""
import sys, os, glob, json
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "tools"))
import mm2hw

def frame_usage(st):
    img, pf, mo = mm2hw.render(st)
    use = np.zeros(256, np.float64)
    pfi = (pf & 0x7F).ravel()
    np.add.at(use, pfi, 1)
    m = mo >= 0
    # MO pixels drawn (priority handled like the renderer)
    prio = (pf & 0x80) != 0
    hi = (mo & 0x80) != 0
    drawn = m & (~prio | hi)
    moi = (0x80 | (mo[drawn] & 0x7F)).ravel()
    np.add.at(use, moi, 1)
    return use, st.palette_rgb().astype(np.float64)

def main():
    nb = int(sys.argv[1])
    files = []
    for d in sys.argv[2:]:
        files += sorted(glob.glob(d + "/*.bin"))
    uses, pals = [], []
    for f in files:
        u, p = frame_usage(mm2hw.State.load(f))
        uses.append(u); pals.append(p)
    U = np.array(uses)      # F x 256
    P = np.array(pals)      # F x 256 x 3
    total = U.sum(0)
    used = [i for i in range(256) if total[i] > 0]
    # force the full PF and MO index sets to be mapped (unused -> nearest later)
    clusters = {i: [i] for i in used}
    rep = {i: i for i in used}
    def cost(members, r):
        d = ((P[:, members, :] - P[:, [r], :]) ** 2).sum(2)     # F x m
        return float((U[:, members] * d).sum())
    def best_merge(a, b):
        m = clusters[a] + clusters[b]
        r = max(m, key=lambda i: total[i])
        return cost(m, r) - cost(clusters[a], rep[a]) - cost(clusters[b], rep[b]), r
    keys = list(clusters)
    import itertools
    pair_cost = {}
    for a, b in itertools.combinations(keys, 2):
        pair_cost[(a, b)] = best_merge(a, b)
    while len(clusters) > nb:
        (a, b), (c, r) = min(pair_cost.items(), key=lambda kv: kv[1][0])
        clusters[a] = clusters[a] + clusters[b]
        rep[a] = r
        del clusters[b], rep[b]
        pair_cost = {k: v for k, v in pair_cost.items() if b not in k and a not in k}
        for k in clusters:
            if k != a:
                key = (min(a, k), max(a, k))
                pair_cost[key] = best_merge(*key)
    # error report
    err = sum(cost(m, rep[k]) for k, m in clusters.items()) / max(1, U.sum())
    order = sorted(clusters, key=lambda k: -total[rep[k]])
    mapping = {}
    for n, k in enumerate(order):
        for i in clusters[k]:
            mapping[i] = n
    out = dict(nb_colors=nb, representative=[int(rep[k]) for k in order],
               mapping={str(i): mapping[i] for i in sorted(mapping)},
               mean_sq_error=err, frames=len(files), used=len(used))
    json.dump(out, sys.stdout, indent=1)
    sys.stderr.write("used indexes %d -> %d colors, mean squared error per pixel %.1f (rms %.1f)\n" % (len(used), nb, err, err ** 0.5))

main()
