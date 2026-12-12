import sys; sys.path.insert(0, __import__("os").path.dirname(__file__))
import check, mod as M
m = check.load(sys.argv[1])
for i, s in enumerate(m.samples):
    if len(s.data) > 2: print("%2d %-12s len %6d vol %2d loop %d+%d" % (i + 1, s.name, len(s.data), s.volume, s.loop_start, s.loop_len))
for oi, p in enumerate(m.order):
    for r, row in enumerate(m.patterns[p]):
        cells = []
        for c in row:
            if c.note is None and c.sample == 0 and c.effect == 0 and c.param == 0: cells.append("." * 10)
            else: cells.append("%s%02d%X%02X" % ((M.NOTE_NAMES[c.note % 12] + str(c.note // 12 + 1)) if c.note is not None else "---", c.sample, c.effect, c.param))
        print("%02d.%02d %s" % (oi, r, " | ".join(cells)))
