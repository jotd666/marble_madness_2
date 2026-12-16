"""VGM (YM2151 + OKIM6295) -> 4 channel ProTracker MOD

Principle:
- notes are extracted from the YM2151 register writes (key on/off, KC/KF, TL)
- each instrument (patch without TLs) gets one sample per pitch range, rendered
  with Nuked-OPM: attack + a loop, the rest of the envelope (decay, TL fades,
  release) is done with Cxx volume commands, from envelopes measured on long renders
- groups of arcade channels playing together (pads) can be rendered as chord
  samples (one sample per set of sounding notes)
- several arcade channels can share a MOD channel (a new note cuts the previous one)
- timing: ~60 Hz ticks, each event rounded to the nearest tick (no drift)
usage: convert.py song.json"""
import sys, os, json, math, collections
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vgm, opm_analyze as A, fmrender as F, mod as M, oki

CARRIERS = A.CARRIERS
ENV_RATE = 50

def inst_key(n):
    p = n["patch"]
    return (p[0], p[1], tuple(o[:1] + o[2:] for o in p[2]))
def con_of(n):
    return n["patch"][0] & 7
def ctl(n, tl):
    return float(np.mean([tl[o] for o in CARRIERS[con_of(n)]]))
def note_midi(n):
    return int(round(A.kc_to_midi(n["kc"], n["kf"])))
def kc_for(midi):
    o, nn = divmod(midi - 13, 12)
    inv = {v: k for k, v in A.KC_MAP.items()}
    return (o << 4) | inv[nn]
def db2g(db):
    return 10 ** (db / 20)

def env_db(d, rate):
    w = max(1, int(rate // ENV_RATE))
    n = len(d) // w
    e = np.sqrt((d[:n * w].astype(np.float64).reshape(n, w) ** 2).mean(1)) + 1e-7
    k = max(1, ENV_RATE // 10)
    e = np.convolve(e, np.ones(k) / k, "same")
    return 20 * np.log10(e)

def make_loop(d, rate, start_min, min_s=0.03, max_s=0.2, xfade_s=0.015):
    """loop at the end of d (still keyed on) -> (data, (loop_start, loop_len))"""
    n = len(d) & ~1
    d = d[:n].astype(np.float64)
    w = int(0.025 * rate)
    best = None
    for L in range(int(min_s * rate) & ~1, int(max_s * rate) & ~1, 2):
        if n - L - w < start_min:
            break
        a = d[n - w:]; b = d[n - L - w:n - L]
        c = np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
        if best is None or c > best[0]:
            best = (c, L)
    if best is None:
        return d.astype(np.float32), None
    c, L = best
    ls = n - L
    x = min(int(xfade_s * rate), ls)
    if x > 2:
        r = np.linspace(0, 1, x)
        d[n - x:] = d[n - x:] * (1 - r) + d[ls - x:ls] * r
    return d.astype(np.float32), (ls, L)

def trim(d, floor_db=-45):
    e = 20 * np.log10(np.abs(d) / (np.abs(d).max() + 1e-9) + 1e-9)
    idx = np.nonzero(e > floor_db)[0]
    return d[:idx[-1] + 1] if len(idx) else d[:2]

class SampleDef:
    """rendered sample + envelope data"""
    def __init__(self, name, data, rate, loop=None, env=None, rel_db_s=None):
        self.name, self.data, self.rate, self.loop, self.env, self.rel_db_s = name, data, rate, loop, env, rel_db_s

def render_instrument(notes_on, rate, loop_after, env_s, name, tail=0.25):
    """notes_on: list of render dicts (F.render format, t_off ignored). returns SampleDef"""
    if loop_after:
        length = loop_after + tail
        rn = [dict(n, t_on=0, t_off=1e3) for n in notes_on]
        d = F.render(rn, length, rate)
        d, loop = make_loop(d, rate, int(loop_after * rate))
    else:
        rn = [dict(n, t_on=0, t_off=1e3) for n in notes_on]
        d = trim(F.render(rn, env_s, rate))
        # short render (env_s below the natural decay): fade out the last 30 ms
        x = min(len(d), int(0.03 * rate))
        if x > 2:
            d = d.copy(); d[-x:] *= np.linspace(1, 0, x)
        loop = None
    # keyed-on envelope (for the part after the loop start)
    env = env_db(F.render([dict(n, t_on=0, t_off=1e3) for n in notes_on], env_s, 11025), 11025)
    # release speed: key off after 0.3 s
    rel = F.render([dict(n, t_on=0, t_off=0.3) for n in notes_on], 2.3, 11025)
    e = env_db(rel, 11025)
    i0 = int(0.3 * ENV_RATE) + 1
    below = np.nonzero(e[i0:] < e[i0 - 2] - 30)[0]
    t30 = (below[0] + 1) / ENV_RATE if len(below) else 2.0
    return SampleDef(name, d, rate, loop, env, 30.0 / t30)

def to_int8(d, scale):
    return np.clip(np.round(d * scale), -128, 127).astype(np.int8)

def main(cfg_fn):
    cfg = json.load(open(cfg_fn))
    base = os.path.dirname(os.path.abspath(cfg_fn))
    v = vgm.VGM(os.path.join(base, cfg["vgm"]))
    notes = A.extract(v)
    end_time = v.end_time if cfg.get("length") is None else int(cfg["length"] * 44100)
    notes = [n for n in notes if n["t0"] < end_time]
    for n in notes:
        n["t1"] = min(n["t1"], end_time)
    T = cfg.get("tick", 735.0)
    # the MOD tempo is an integer BPM: quantize with its exact tick (no drift)
    T = 2.5 * 44100 / round(2.5 * 44100 / T)
    speed = cfg.get("speed", 6)
    bpm = 2.5 * 44100 / T
    # ---- timing: driver writes the channels serially: group starts, rounded to ticks
    oki_trig = oki.triggers(v, end_time) if cfg.get("oki") else []
    starts = sorted([n["t0"] for n in notes] + [t["time"] for t in oki_trig])
    groups = []
    for t in starts:
        if not groups or t - groups[-1] > cfg.get("group_window", 500):
            groups.append(t)
    groups = np.array(groups)
    gt = {}
    prev = -1
    for b in groups:
        k = max(prev + 1, int(round(b / T)))
        gt[b] = prev = k
    # phase: most events on row starts
    hist = collections.Counter(k % speed for k in gt.values())
    # shift earlier (not later) to keep the timing of the song start
    off = -hist.most_common(1)[0][0]
    if off and min(gt.values()) + off < 0:
        off += speed
    snap = cfg.get("snap", 0)
    prev = -1
    for b in groups:
        k = gt[b] + off
        r = k % speed
        if snap and (r <= snap or r >= speed - snap):
            k2 = k - r if r <= snap else k + speed - r
            if k2 > prev:
                k = k2
        gt[b] = prev = max(k, prev + 1)
    print("phase offset %d ticks" % off)
    def group_of(t):
        i = np.searchsorted(groups, t, side="right") - 1
        return groups[max(i, 0)]
    def tick_at(t):
        g = group_of(t)
        return gt[g] + (t - g) / T
    for n in notes:
        n["k0"] = gt[group_of(n["t0"])]
        k1 = int(round(tick_at(n["t1"])))
        r = k1 % speed
        if snap and (r <= snap or r >= speed - snap):
            k1 = k1 - r if r <= snap else k1 + speed - r
        n["k1"] = max(n["k0"] + 1, k1)
        # carrier TL over time, in ticks
        n["ctl"] = [(n["k0"] if i == 0 else tick_at(t), ctl(n, tl)) for i, (t, tl) in enumerate(n["tl"])]
    # a note ends at the latest when the next one starts on the same arcade channel
    for c in range(8):
        cn = sorted([n for n in notes if n["ch"] == c], key=lambda n: n["k0"])
        for a, b in zip(cn, cn[1:]):
            a["k1"] = max(a["k0"] + 1, min(a["k1"], b["k0"]))
    print("tick %.2f samples (BPM %.1f, speed %d)" % (T, bpm, speed))
    insts = {}
    for n in notes:
        n["inst"] = insts.setdefault(inst_key(n), len(insts))
    loudest = {}
    for n in notes:
        if n["inst"] not in loudest or n["ctl"][0][1] < loudest[n["inst"]]["ctl"][0][1]:
            loudest[n["inst"]] = n

    samples = []            # SampleDef
    sample_index = {}
    def add_sample(key, make):
        if key not in sample_index:
            sample_index[key] = len(samples)
            samples.append(make())
        return sample_index[key]

    # events: dict(mc, k0, k1, sid, note, ctl0 (TL of the render), ctl=[(tick, tl)], ...)
    events = []
    for mc, ch in enumerate(cfg["channels"]):
        src = ch["src"]
        ns = sorted([n for n in notes if n["ch"] in src], key=lambda n: (n["k0"], n["ch"]))
        loop_after = ch.get("loop_after", 0.35)
        env_s = ch.get("env_s", 6.0)
        if ch.get("chord"):
            note_idx = ch.get("chord_note", 17)
            rate = M.PAL_CLOCK / M.PERIODS[note_idx]
            ticks = sorted({n["k0"] for n in ns} | {n["k1"] for n in ns})
            states = []
            for a, b in zip(ticks, ticks[1:]):
                on = [n for n in ns if n["k0"] <= a < n["k1"]]
                if not on:
                    continue
                if b - a <= 1 and not any(n["k0"] == a for n in on) and states and states[-1][1] == a:
                    # 1 tick state (rounding): extend the previous one
                    states[-1] = (states[-1][0], b, states[-1][2])
                    continue
                if states and states[-1][1] == a and [id(x) for x in states[-1][2]] == [id(x) for x in on]:
                    states[-1] = (states[-1][0], b, on)
                else:
                    states.append((a, b, on))
            # transposable chords: one sample per (instruments, intervals), rendered at
            # the most common root, played at chord_note + (root - reference root)
            shapes = collections.Counter()
            for a, b, on in states:
                root = min(note_midi(n) for n in on)
                shape = tuple(sorted((n["inst"], note_midi(n) - root) for n in on))
                shapes[(shape, root)] += 1
            ref_root = {}
            for (shape, root), c in shapes.most_common():
                ref_root.setdefault(shape, root)
            for a, b, on in states:
                root = min(note_midi(n) for n in on)
                shape = tuple(sorted((n["inst"], note_midi(n) - root) for n in on))
                if ch.get("transpose"):
                    rr = ref_root[shape]
                    key = ("chordshape", shape, rr)
                    note_play = note_idx + root - rr
                    if not 0 <= note_play <= 35:
                        key = ("chord", tuple(sorted((n["inst"], note_midi(n)) for n in on)))
                        note_play, rr = note_idx, root
                else:
                    key = ("chord", tuple(sorted((n["inst"], note_midi(n)) for n in on)))
                    note_play, rr = note_idx, root
                # TL of each note at the state start; the sample is rendered at the
                # loudest TLs of the instrument, the difference is volume
                def make(on=on, rr=rr, root=root):
                    rn = [dict(regs=n["regs"], ch=n["ch"], kc=kc_for(note_midi(n) - root + rr), kf=0, slots=n["slots"],
                               tl=loudest[n["inst"]]["tl"][0][1]) for n in on]
                    return render_instrument(rn, rate, loop_after, env_s, "ch" + "".join("%02x" % note_midi(n) for n in on), ch.get("tail", 0.25))
                sid = add_sample(key, make)
                # combined level: mean of the notes' gains over time
                def curve(on=on, a=a):
                    pts = sorted({a} | {int(math.floor(k)) for n in on for k, _ in n["ctl"] if a < k})
                    out = []
                    for k in pts:
                        gs = []
                        for n in on:
                            tl = n["ctl"][0][1]
                            for kk, x in n["ctl"]:
                                if kk <= k + 0.5: tl = x
                            gs.append(db2g(-0.75 * (tl - ctl(n, loudest[n["inst"]]["tl"][0][1]))))
                        out.append((k, float(np.mean(gs))))
                    return out
                # attack only when a note starts in this state
                retrig = any(n["k0"] == a for n in on)
                keyoff = all(n["k1"] <= b for n in on) and not any(n2["k0"] == b for n2 in ns)
                events.append(dict(mc=mc, k0=a, k1=b, sid=sid, note=note_play, gains=curve(),
                                   retrig=True, keyoff=b if keyoff else None, start=min(n["k0"] for n in on)))
        else:
            for i in sorted({n["inst"] for n in ns}):
                ins = [n for n in ns if n["inst"] == i]
                mids = [note_midi(n) for n in ins]
                lo, hi = min(mids), max(mids)
                osmp = ch.get("oversample", 14)
                r0 = lo
                while r0 <= hi:
                    f0 = 440 * 2 ** ((r0 - 69) / 12)
                    rate0 = min(max(osmp * f0, ch.get("min_rate", 8000)), 28000)
                    n_lo = min(range(36), key=lambda q: abs(M.PAL_CLOCK / M.PERIODS[q] - rate0))
                    span = min(35 - n_lo, hi - r0)
                    rlo, rhi = r0, r0 + span
                    r0 += span + 1
                    rate = M.PAL_CLOCK / M.PERIODS[n_lo]
                    ref = loudest[i]
                    def make(ref=ref, rlo=rlo, rate=rate, i=i):
                        rn = [dict(regs=ref["regs"], ch=ref["ch"], kc=kc_for(rlo), kf=0, slots=ref["slots"],
                                   tl=ref["tl"][0][1])]
                        return render_instrument(rn, rate, loop_after, env_s, "i%d_%d" % (i, rlo), ch.get("tail", 0.25))
                    sid = add_sample(("inst", i, rlo, loop_after), make)
                    tl_ref = ref["ctl"][0][1]
                    for n in ins:
                        mm = note_midi(n)
                        if rlo <= mm <= rhi:
                            gains = [(int(round(k)), db2g(-0.75 * (x - tl_ref))) for k, x in n["ctl"]]
                            pitch = None
                            if len(n["pitch"]) > 1 and ch.get("pitch", True):
                                pitch = [(tick_at(t), A.kc_to_midi(kc, kf)) for t, kc, kf in n["pitch"][1:]]
                            events.append(dict(mc=mc, k0=n["k0"], k1=n["k1"], sid=sid, note=n_lo + mm - rlo,
                                               gains=gains, retrig=True, keyoff=n["k1"], start=n["k0"],
                                               pitch=pitch, midi=mm))
    # ---- OKI (sample chip): each voice trigger is a note of its own sample
    if cfg.get("oki"):
        okicfg = cfg["oki"]
        for t in oki_trig:
            mc = okicfg["map"].get(str(t["phrase"]), okicfg.get("default"))
            if mc is None:
                continue
            k0 = gt[group_of(t["time"])]
            def make(t=t):
                d = oki.decode_phrase(v, t["phrase"])
                return SampleDef("oki%02x" % t["phrase"], d.astype(np.float32), oki.rate(v))
            sid = add_sample(("oki", t["phrase"]), make)
            g = db2g(-3 * t["att"])     # 3 dB steps
            events.append(dict(mc=mc, k0=k0, k1=k0 + 1, sid=sid, note=oki.mod_note(v), gains=[(k0, g * okicfg.get("gain", 1.0))],
                               retrig=True, keyoff=None, start=k0, oki=True))
    # ---- more than 31 samples: drop the least used ones
    if len(samples) > 31:
        imp = collections.Counter()
        for e in events:
            # drums (OKI samples) are short but essential: always kept
            imp[e["sid"]] += 1e9 if e.get("oki") else (e["k1"] - e["k0"]) * e["gains"][0][1]
        keep = sorted(range(len(samples)), key=lambda i: -imp[i])[:31]
        keep_set = set(keep)
        print("warning: %d samples, dropping %s" % (len(samples), [samples[i].name for i in range(len(samples)) if i not in keep_set]))
        remap = {old: new for new, old in enumerate(sorted(keep))}
        samples = [samples[i] for i in sorted(keep)]
        events = [dict(e, sid=remap[e["sid"]]) for e in events if e["sid"] in keep_set]
    # ---- levels: samples normalized; relative levels -> MOD volumes
    peaks = [np.abs(s.data).max() + 1e-9 for s in samples]
    gmax = max(peaks)
    level = [p / gmax for p in peaks]
    raw = [64 * e["gains"][0][1] * level[e["sid"]] for e in events]
    G = cfg.get("volume", 48.0 / max(1e-6, float(np.percentile(raw, 90))))
    data_gain = []
    for si in range(len(samples)):
        mx = max([64 * g * level[si] for e in events if e["sid"] == si for k, g in e["gains"]] + [1e-6])
        data_gain.append(min(1.0, 64.0 / (G * mx)))
    def vol_of(sid, gain):
        v = 64 * gain * level[sid] * G / data_gain[sid]
        return int(round(min(64, max(v, 1 if v > 0.35 else 0))))
    mod = M.Module(cfg.get("title", "")[:20])
    for si, s in enumerate(samples):
        ls, ll = s.loop if s.loop else (0, 0)
        mod.samples.append(M.Sample(s.name, to_int8(s.data, 127.0 / peaks[si] * data_gain[si]), 64, ls, ll))
    # default volume = most common start volume
    for si in range(len(samples)):
        c = collections.Counter(vol_of(si, e["gains"][0][1]) for e in events if e["sid"] == si)
        if c:
            mod.samples[si].volume = c.most_common(1)[0][0]
    # ---- patterns
    nb_ticks = max(max(e["k1"] for e in events), int(end_time / T)) + 1
    if cfg.get("loop"):
        nb_ticks = int(round(tick_at(end_time))) if end_time >= groups[0] else nb_ticks
    nb_rows = (nb_ticks + speed - 1) // speed + 1
    grid = [[None] * 4 for _ in range(nb_rows)]
    conflicts = 0
    for mc in range(4):
        evs = sorted([e for e in events if e["mc"] == mc], key=lambda e: e["k0"])
        for j, e in enumerate(evs):
            k0, sid = e["k0"], e["sid"]
            s = samples[sid]
            nxt = evs[j + 1]["k0"] if j + 1 < len(evs) else nb_ticks
            row, sub = divmod(k0, speed)
            vol = vol_of(sid, e["gains"][0][1])
            # envelope continuation once the loop plays
            f_play = (M.PAL_CLOCK / M.PERIODS[e["note"]]) / s.rate
            t_loop = s.loop[0] / (s.rate * f_play) if s.loop else None
            t_start = (k0 - e["start"]) * T / 44100      # chords: time since the notes started
            def env_gain(t):
                if s.env is None or t_loop is None or t <= t_loop:
                    return 1.0
                i0 = min(len(s.env) - 1, int(t_loop * ENV_RATE)); i1 = min(len(s.env) - 1, int(t * ENV_RATE))
                return db2g(s.env[i1] - s.env[i0])
            dvol = mod.samples[sid].volume
            cell = dict(note=e["note"], sample=sid + 1, eff=0, param=0)
            v0 = vol_of(sid, e["gains"][0][1] * env_gain(t_start))
            if sub:
                cell["eff"], cell["param"] = 0xE, 0xD0 | sub
                if v0 != dvol:
                    conflicts += 1
            elif v0 != dvol:
                cell["eff"], cell["param"] = 0xC, v0
            if grid[row][mc] is not None and grid[row][mc].get("note") is not None:
                conflicts += 1
            grid[row][mc] = cell
            cur = v0
            # volume automation until the next event of this channel
            gi, g = 0, e["gains"][0][1]
            r_end = min(nb_rows, (nxt + speed - 1) // speed)
            per = float(M.PERIODS[e["note"]])
            per0 = per
            pi, pm = 0, None
            for r in range(row + 1, r_end):
                k = r * speed
                if k >= nxt:
                    break
                # pitch changes inside the note (slides, vibrato): portamento
                # up/down (1xx/2xx) towards the arcade pitch at the end of the row
                if e.get("pitch") and k < e["k1"] and speed > 1:
                    while pi < len(e["pitch"]) and e["pitch"][pi][0] <= k + speed:
                        pm = e["pitch"][pi][1]; pi += 1
                    if pm is not None:
                        target = per0 * 2 ** (-(pm - e["midi"]) / 12)
                        target = min(856.0, max(113.0, target))
                        delta = target - per
                        step = int(round(abs(delta) / (speed - 1)))
                        if step >= 1 and grid[r][mc] is None:
                            step = min(step, 0xFF)
                            grid[r][mc] = dict(note=None, sample=0, eff=0x1 if delta < 0 else 0x2, param=step)
                            per += (-step if delta < 0 else step) * (speed - 1)
                            continue
                while gi + 1 < len(e["gains"]) and e["gains"][gi + 1][0] <= k:
                    gi += 1; g = e["gains"][gi][1]
                gain = g * env_gain(t_start + (k - k0) * T / 44100)
                if e["keyoff"] is not None and k > e["keyoff"] and s.rel_db_s:
                    gain *= db2g(-s.rel_db_s * (k - e["keyoff"]) * T / 44100)
                v2 = vol_of(sid, gain)
                if v2 != cur and grid[r][mc] is None:
                    grid[r][mc] = dict(note=None, sample=0, eff=0xC, param=v2)
                    cur = v2
                if cur == 0:
                    break
    # speed / tempo on the first row
    for eff, p in ((0xF, speed), (0xF, int(round(bpm)))):
        for mc in range(4):
            c = grid[0][mc]
            if c is None:
                grid[0][mc] = dict(note=None, sample=0, eff=eff, param=p); break
            if c["eff"] == 0:
                c["eff"], c["param"] = eff, p; break
        else:
            print("warning: no room for F%02x" % p)
    # loop: back to the VGM loop point (Bxx), the loop start begins a pattern
    loop_row = None
    if cfg.get("loop"):
        lt = v.loop_time or 0
        lk = tick_at(lt) if lt >= groups[0] else lt / T + off
        loop_row = min(nb_rows - 1, int(round(lk / speed)))
    def put_effect(r, eff, param):
        for mc in range(4):
            if grid[r][mc] is None:
                grid[r][mc] = dict(note=None, sample=0, eff=eff, param=param); return True
        for mc in range(4):
            if grid[r][mc]["eff"] in (0, 0xC):
                grid[r][mc]["eff"], grid[r][mc]["param"] = eff, param; return True
        print("warning: no room for %X%02X at row %d" % (eff, param, r))
        return False
    segments = [(0, nb_rows)] if not loop_row else [(0, loop_row), (loop_row, nb_rows)]
    pat_index = {}
    loop_order = 0
    for si_, (r0, r1) in enumerate(segments):
        if si_ == 1:
            loop_order = len(mod.order)
        for p0 in range(r0, r1, 64):
            n = min(64, r1 - p0)
            rows = [grid[p0 + r] for r in range(n)]
            last_of_song = p0 + n == nb_rows
            if n < 64 and not last_of_song:
                put_effect(p0 + n - 1, 0xD, 0)
            if last_of_song and cfg.get("loop"):
                put_effect(nb_rows - 1, 0xB, loop_order)
            key = tuple(tuple((c["note"], c["sample"], c["eff"], c["param"]) if c else None for c in row) for row in rows)
            if key not in pat_index:
                pat = mod.new_pattern()
                pat_index[key] = len(mod.patterns) - 1
                for r, row in enumerate(rows):
                    for mc in range(4):
                        c = row[mc]
                        if c:
                            pat[r][mc] = M.Cell(c["note"], c["sample"], c["eff"], c["param"])
            mod.order.append(pat_index[key])
    if len(mod.order) > 128:
        print("warning: %d positions, more than 128" % len(mod.order))
    if len(mod.patterns) > 64:
        print("warning: %d patterns (more than 64: M!K! module)" % len(mod.patterns))
    out = os.path.join(base, cfg["out"])
    print("samples:", len(mod.samples), collections.Counter(s.name[:2] for s in mod.samples))
    size = mod.save(out)
    print("%s: %d bytes, %d samples (%d bytes), %d patterns, volume scale %.2f, %d conflicts" % (
        os.path.normpath(out), size, len(mod.samples), sum(len(s.data) for s in mod.samples), len(mod.patterns), G, conflicts))
    for s, sd in zip(mod.samples, samples):
        print("  %-12s %6d bytes  rate %5d  vol %2d %s" % (s.name, len(s.data), sd.rate, s.volume,
              "loop %d+%d" % (s.loop_start, s.loop_len) if s.loop_len else ""))

if __name__ == "__main__":
    main(sys.argv[1])
