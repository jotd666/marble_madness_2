"""arcade palette index -> Amiga color register mapping (dynamic palette)

each frame, Amiga color k gets the arcade palette entry of the representative
index of cluster k, so palette changes (level palettes, fades, color cycling)
work like on the arcade. The graphics are converted with the index -> k mapping.

cost to merge clusters = sum over the palettes seen of usage-weighted squared
RGB distance between the members and the representative's color
"""
import itertools
import numpy as np

def cluster(U, P, nb):
    """U: F x 256 usage weights (or 256: same for every palette), P: F x 256 x 3 RGB.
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
    def best_merge(a, b):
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
