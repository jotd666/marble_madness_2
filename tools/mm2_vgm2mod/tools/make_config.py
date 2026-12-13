"""proposes a song .json for convert.py from the VGM contents.
usage: make_config.py file.vgz out.json [mod name]
The result is a starting point: read the printed analysis and edit the json."""
import sys, os, json, collections, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vgm, opm_analyze as A, oki

def analyze(v):
    notes = A.extract(v)
    for n in notes:
        p = n["patch"]
        n["inst"] = (p[0], p[1], tuple(o[:1] + o[2:] for o in p[2]))
        con = p[0] & 7
        n["ctl"] = float(np.mean([n["tl"][0][1][o] for o in A.CARRIERS[con]]))
        n["midi"] = A.kc_to_midi(n["kc"])
    return notes

def estimate_tick(starts, speed=6, snap=1):
    """tick (in 44.1 kHz samples) that puts the most note groups on row starts
    (rows of `speed` ticks, +-snap ticks allowed). returns (tick, fraction on rows)"""
    g = []
    for t in sorted(starts):
        if not g or t - g[-1] > 500:
            g.append(t)
    g = np.array(g, float)
    if len(g) < 4:
        return 735.0, 1.0
    best = None
    for T in np.arange(640, 860, 0.5):
        k = np.round(g / T).astype(np.int64)
        r = np.bincount(k % speed, minlength=speed)
        off = int(np.argmax(r))
        rr = (k - off) % speed
        ok = np.mean((rr <= snap) | (rr >= speed - snap)) + 0.5 * np.mean(rr == 0)
        score = ok - abs(T - 735) / 735 * 0.2
        if best is None or score > best[0]:
            best = (score, T, float(np.mean(rr == 0)))
    if best[2] < 0.35:
        # no clear grid (tempo changes, swing...): the driver's own ~60 Hz tick
        k = np.round(g / 735.0).astype(np.int64)
        return 735.0, float(np.max(np.bincount(k % speed, minlength=speed)) / len(k))
    return float(best[1]), best[2]

def main():
    fn, out = sys.argv[1], sys.argv[2]
    name = sys.argv[3] if len(sys.argv) > 3 else os.path.splitext(os.path.basename(out))[0]
    v = vgm.VGM(fn)
    notes = analyze(v)
    trig = oki.triggers(v) if v.oki_clock else []
    T, onrow = estimate_tick([n["t0"] for n in notes] + [t["time"] for t in trig])
    chans = sorted({n["ch"] for n in notes})
    info = {}
    for c in chans:
        ns = [n for n in notes if n["ch"] == c]
        dur = np.array([(n["t1"] - n["t0"]) / 44100 for n in ns])
        en = float(sum(d * 10 ** (-0.75 * n["ctl"] / 10) for d, n in zip(dur, ns)))
        insts = collections.Counter(n["inst"] for n in ns)
        info[c] = dict(n=len(ns), energy=en, midi=float(np.median([n["midi"] for n in ns])),
                       insts=len(insts), dur=float(np.median(dur)),
                       starts=set(int(n["t0"] // 900) for n in ns))
    # percussion: many instruments, or very short notes spread over a wide pitch range
    perc = [c for c in chans if info[c]["dur"] < 0.2 and info[c]["insts"] >= 3]
    if len(perc) > 3:
        # patch changes everywhere: multi-timbral melody, keep the 2 most "drummy" ones
        perc = sorted(perc, key=lambda c: -info[c]["insts"] / max(info[c]["dur"], 0.01))[:2]
    # chords: channels whose notes start together
    def together(a, b):
        sa, sb = info[a]["starts"], info[b]["starts"]
        near = lambda s, o: sum(1 for x in s if x in o or x - 1 in o or x + 1 in o)
        return min(near(sa, sb) / len(sa), near(sb, sa) / len(sb))
    groups = []
    used = set(perc)
    for a in chans:
        if a in used: continue
        g = [a]; used.add(a)
        for b in chans:
            if b in used: continue
            if all(together(x, b) > 0.75 for x in g) and len(g) < 3:
                g.append(b); used.add(b)
        groups.append(g)
    genergy = lambda g: sum(info[c]["energy"] for c in g)
    groups.sort(key=genergy, reverse=True)
    channels = []
    report = []
    # drums
    drums = None
    if trig or perc:
        drums = dict(src=perc, loop_after=0, env_s=1.0, oversample=4, min_rate=6000)
    # bass: lowest single channel group with some energy
    emax = max(genergy(g) for g in groups) if groups else 1
    singles = [g for g in groups if len(g) == 1 and genergy(g) > 0.08 * emax]
    bass = min(singles, key=lambda g: info[g[0]]["midi"]) if singles else None
    if bass and info[bass[0]]["midi"] > 55:
        bass = None
    nmel = 4 - (1 if drums else 0) - (1 if bass else 0)
    rest = [g for g in groups if g is not bass]
    chosen = rest[:nmel]
    leftovers = rest[nmel:]
    for g in chosen:
        if len(g) > 1:
            channels.append(dict(src=g, chord=True, transpose=True, chord_note=17, loop_after=0.2))
        else:
            channels.append(dict(src=g))
    if bass:
        channels.append(dict(src=bass, oversample=20))
    if drums:
        channels.append(drums)
    # leftovers: merge single channels into the melodic channel they overlap the least with
    for g in leftovers:
        if len(g) > 1 or not chosen:
            report.append("dropped %s (energy %.0f%%)" % (g, 100 * genergy(g) / emax)); continue
        best = None
        for ch in channels:
            if ch.get("chord") or ch is drums:
                continue
            occ = set()
            for c in ch["src"]:
                for n in notes:
                    if n["ch"] == c:
                        occ.update(range(int(n["t0"] // 900), int(n["t1"] // 900)))
            clash = sum(1 for x in info[g[0]]["starts"] if x in occ) / max(1, info[g[0]]["n"])
            if best is None or clash < best[0]:
                best = (clash, ch)
        if best and best[0] < 0.25:
            best[1]["src"].append(g[0])
            report.append("merged %s into %s (%.0f%% of its notes cut)" % (g, best[1]["src"], 100 * best[0]))
        else:
            report.append("dropped %s (energy %.0f%%, would cut %.0f%% of notes)" % (g, 100 * genergy(g) / emax, 100 * (best[0] if best else 1)))
    cfg = {
        "vgm": os.path.relpath(fn, os.path.dirname(os.path.abspath(out))),
        "out": "../out/%s.mod" % name,
        "title": name[:20],
        "speed": 6,
        "tick": round(T, 2),
        "snap": 1,
        "loop": bool(v.loop_samples),
        "channels": channels,
    }
    if trig and drums is not None:
        cfg["oki"] = {"map": {str(p): channels.index(drums) for p in sorted({t["phrase"] for t in trig})}, "gain": 0.5}
    cfg["_analysis"] = ["ch%d: %d notes, energy %.0f%%, median midi %.0f, %d instruments, median %.2fs%s" % (
        c, info[c]["n"], 100 * info[c]["energy"] / emax, info[c]["midi"], info[c]["insts"], info[c]["dur"],
        " (percussion)" if c in perc else "") for c in chans] + report
    json.dump(cfg, open(out, "w"), indent=1)
    print("%s: tick %.1f (BPM %.1f), %.0f%% of the note groups exactly on rows" % (os.path.basename(fn), T, 2.5 * 44100 / T, 100 * onrow))
    for c in chans:
        i = info[c]
        print("  ch%d: %4d notes, energy %5.1f%%, median midi %5.1f, %d instruments, median %.2fs%s" % (
            c, i["n"], 100 * i["energy"] / emax, i["midi"], i["insts"], i["dur"], " (percussion)" if c in perc else ""))
    print("  groups:", groups, "bass:", bass)
    for r in report: print("  " + r)
    print("  ->", [ch["src"] for ch in channels], "oki" if trig else "")

if __name__ == "__main__":
    main()
