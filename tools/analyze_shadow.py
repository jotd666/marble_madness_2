"""
cross-references the harness -shadowrom log (accesses to the original ROM
addresses in reloc mode = pointers that were not relocated) with the raw
immediates not relocated (reloc_report.txt), and adds the matching values
to confirmed_raw_addresses.txt (read by generate_patches.py)

usage: analyze_shadow.py harness_log [harness_log...]
"""
import re, sys, os
here = os.path.dirname(os.path.abspath(__file__))
rep = open(os.path.join(here, "reloc_report.txt")).read().split("\n")
cands = []
for l in rep:
    m = re.match(r"([0-9a-f]{5})\t(.*)", l)
    if m:
        v = re.search(r"\$([0-9a-f]{8})", m.group(2))
        if v:
            cands.append((int(v.group(1), 16), int(m.group(1), 16), m.group(2).split(";")[0].strip()))
acc = []
for fn in sys.argv[1:]:
    for l in open(fn):
        m = re.match(r"\s+(\w) pc=\w+ \(game (\w+)\) addr=(\w+) x(\d+)", l)
        if m:
            acc.append((m.group(1), int(m.group(2), 16), int(m.group(3), 16), int(m.group(4))))
sys.path.insert(0, here)
import struct, mm2hw
rom = mm2hw.load_program()
# instruction bytes (code) vs data, from the generator
code = bytearray(open(os.path.join(here, "code_map.bin"), "rb").read())
reloc_offsets = set()
for l in open(os.path.join(here, os.pardir, "src", "marble_madness_2_relocs.68k")):
    m = re.match(r"\s+\.long\s+0x([0-9a-f]+)", l)
    if m:
        reloc_offsets.add(int(m.group(1), 16))
data_longs = {}
for a in range(0, 0x80000 - 3, 2):
    if any(code[a:a + 4]) or a in reloc_offsets:
        continue
    v = struct.unpack(">I", rom[a:a + 4])[0]
    if 0x400 <= v < 0x80000:
        data_longs.setdefault(v, []).append(a)
conf_file = os.path.join(here, "confirmed_raw_addresses.txt")
data_file = os.path.join(here, "confirmed_data_relocs.txt")
confirmed_data = set()
if os.path.exists(data_file):
    confirmed_data = {int(l.split()[0], 16) for l in open(data_file) if l.strip() and not l.startswith("#")}
confirmed = set()
if os.path.exists(conf_file):
    confirmed = {int(l.split()[0], 16) for l in open(conf_file) if l.strip() and not l.startswith("#")}
unexplained = []
for kind, pc, addr, n in sorted(acc, key=lambda x: x[2]):
    near = [c for c in cands if c[0] <= addr < c[0] + 0x100]
    if near:
        best = max(c[0] for c in near)
        confirmed.add(best)
        continue
    # pointer stored in data: closest data long value <= addr (within 0x40)
    dn = [v for v in data_longs if v <= addr < v + 0x40]
    if dn:
        best = max(dn)
        for loc in data_longs[best]:
            confirmed_data.add(loc)
        continue
    unexplained.append((kind, pc, addr, n))
with open(conf_file, "w") as f:
    f.write("# raw values confirmed as ROM addresses by the harness (analyze_shadow.py)\n")
    for v in sorted(confirmed):
        f.write("%05x\n" % v)
with open(data_file, "w") as f:
    f.write("# offsets of data longs confirmed as ROM pointers by the harness (analyze_shadow.py)\n")
    for v in sorted(confirmed_data):
        f.write("%05x\n" % v)
print("%d confirmed values, %d data relocs" % (len(confirmed), len(confirmed_data)))
print("unexplained accesses (pointer from data or computed, check manually):")
for kind, pc, addr, n in unexplained:
    print("  %s pc=%05x addr=%05x x%d" % (kind, pc, addr, n))
