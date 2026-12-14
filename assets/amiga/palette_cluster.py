"""arcade palette index -> Amiga color register mapping (dynamic palette)

each frame, Amiga color k gets the arcade palette entry of the representative
index of cluster k, so palette changes (level palettes, fades, color cycling)
work like on the arcade. The graphics are converted with the index -> k mapping.

cost to merge clusters = sum over the palettes seen of usage-weighted squared
RGB distance between the members and the representative's color
"""
import itertools
import numpy as np

# arcade palette indexes the game changes on its own while a context is shown
# (found by tracing the palette writes of all the levels and the attract mode
# in the test bench, then reading the writers):
# - 0x38-0x3F: color cycling of every race (lb_4f6ae, table 0x13990, bonus
#   levels: table 0x139D0)
# - 0x44-0x47: bonus levels (lb_4f6ae, table 0x13A38)
# - 0x83, 0x93, 0xA3: marble color pulse of each player (lb_4d8xx)
# - 0xF1-0xFC: title screen animation (lb_4f81a), static screens context only
# Everything else only changes when a whole palette is loaded (new screen or
# level) and with the fades (all the entries scaled the same way): two such
# indexes that are equal in the logged palettes stay equal. A dynamic index
# merged with another one would drag it along (whites flashing with the
# color cycling...), and the logs can't be trusted to show every state: they
# always get a color register of their own.
DYNAMIC_INDEXES = frozenset(list(range(0x38, 0x40)) + list(range(0x44, 0x48)) +
                            [0x83, 0x93, 0xA3])
DYNAMIC_INDEXES_SCREENS = DYNAMIC_INDEXES | frozenset(range(0xF1, 0xFD))

def dynamic_indexes(ctx):
    return DYNAMIC_INDEXES_SCREENS if ctx == 0 else DYNAMIC_INDEXES

def cluster(U, P, nb, locked=DYNAMIC_INDEXES):
    """U: F x 256 usage weights (or 256: same for every palette), P: F x 256 x 3 RGB.
    locked: indexes never merged with another one.
    returns (representatives (list, nb max), mapping {index: color}, mean squared error)"""
    P = np.asarray(P, np.float64)
    U = np.asarray(U, np.float64)
    if U.ndim == 1:
        U = np.repeat(U[None, :], P.shape[0], 0)
    total = U.sum(0)
    used = [i for i in range(256) if total[i] > 0]
    clusters = {i: [i] for i in used}
    rep = {i: i for i in used}
    def cost(members, r):
        d = ((P[:, members, :] - P[:, [r], :]) ** 2).sum(2)
        return float((U[:, members] * d).sum())
    nb_locked = len([i for i in used if i in locked])
    if nb_locked >= nb:
        raise ValueError("%d dynamic palette indexes used, only %d colors" % (nb_locked, nb))
    def best_merge(a, b):
        if a in locked or b in locked:		# (a cluster is named after its first index)
            return float("inf"), a
        m = clusters[a] + clusters[b]
        r = max(m, key=lambda i: total[i])
        return cost(m, r) - cost(clusters[a], rep[a]) - cost(clusters[b], rep[b]), r
    pair_cost = {}
    for a, b in itertools.combinations(list(clusters), 2):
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
    err = sum(cost(m, rep[k]) for k, m in clusters.items()) / max(1.0, U.sum())
    order = sorted(clusters, key=lambda k: -total[rep[k]])
    mapping = {}
    for n, k in enumerate(order):
        for i in clusters[k]:
            mapping[i] = n
    return [int(rep[k]) for k in order], mapping, err

def full_mapping(mapping):
    """256 entries: indexes never seen get the color of the nearest seen index
    of the same half (playfield 0-127, motion objects 128-255)"""
    m = np.full(256, -1, np.int32)
    for k, v in mapping.items():
        m[int(k)] = v
    for i in range(256):
        if m[i] < 0:
            cands = [j for j in range(256) if j in mapping and (j >= 0x80) == (i >= 0x80)] or list(mapping)
            j = min(cands, key=lambda j: abs(j - i))
            m[i] = mapping[j]
    return m
