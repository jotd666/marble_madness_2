"""
Marble Madness II - graphics conversion for the Amiga (AGA)

inputs:
- MAME ROM set (MM2_ROMDIR, default ../../mame)
- used graphics logs (used_graphics/*.txt): lines
    PF code flip count
    MO code w h color flip count
  produced by the harness (-usage) or by the MAME lua script (log_usage.lua)
- palette clusters (palette_clusters.json, from palette_clusters.py):
  arcade palette index -> Amiga color register (dynamic palette)

outputs (data dir, loaded at runtime):
- pf_tiles.bin: playfield tiles, CPU drawn (can be in fast memory)
    16384 words: tile number+1 (0: not converted)
    then N tiles: 8 lines x NB_PLANES bytes (interleaved, line by line)
- mo_bobs.bin: motion objects (bobs), blitter drawn (chip memory)
    header: .l size of header+index+variants, .l nb variants,
            .w variant size, .w nb planes
    16384 words: first variant number+1 (0: none)
    variants: .b w (tiles), .b h (tiles), .b color, .b hflip,
              .l next variant number+1 (0: none)
              bob header (Commando layout): .w height, .w width in bytes
              (+2 for the shift column, not stored), .w yoff, .w pad,
              NB_PLANES .l plane offsets+1 (0: empty plane), .l mask offset+1
    bob data: planes & masks (lines x width words, not interleaved)
- palette_reps.bin: NB_COLORS bytes: representative arcade palette index
  of each Amiga color register

usage: convert_graphics.py [nb_planes]
"""
import os, sys, glob, json, struct
import numpy as np
this_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(this_dir, os.pardir, os.pardir, "tools"))
import mm2hw

NB_PLANES = int(sys.argv[1]) if len(sys.argv) > 1 else 6
NB_COLORS = 1 << NB_PLANES
data_dir = os.path.join(this_dir, os.pardir, os.pardir, "data")
os.makedirs(data_dir, exist_ok=True)

clusters = json.load(open(os.path.join(this_dir, "palette_clusters_%d.json" % NB_COLORS)))
reps = clusters["representative"]
mapping = np.full(256, -1, np.int32)
for k, v in clusters["mapping"].items():
    mapping[int(k)] = v
# arcade indexes never seen: nearest index of the same kind (PF/MO) that is mapped
for i in range(256):
    if mapping[i] < 0:
        cands = [j for j in range(256) if mapping[j] >= 0 and (j >= 0x80) == (i >= 0x80)]
        j = min(cands, key=lambda j: abs(j - i))
        mapping[i] = mapping[j]

pf_used = {}
mo_used = {}
for fn in glob.glob(os.path.join(this_dir, "used_graphics", "*.txt")):
    for l in open(fn):
        t = l.split()
        if not t:
            continue
        if t[0] == "PF":
            k = (int(t[1], 16), int(t[2]))
            pf_used[k] = pf_used.get(k, 0) + int(t[3])
        elif t[0] == "MO":
            # colors c and c+8 use the same palette (bit 3: priority)
            k = (int(t[1], 16), int(t[2]), int(t[3]), int(t[4]) & 7, int(t[5]))
            mo_used[k] = mo_used.get(k, 0) + int(t[6])

def planar(img, width_words):
    """img: H x W amiga color indexes -> H x NB_PLANES x width_words words (bytes)"""
    h, w = img.shape
    padded = np.zeros((h, width_words * 16), np.int32)
    padded[:, :w] = img
    out = np.zeros((h, NB_PLANES, width_words * 2), np.uint8)
    for p in range(NB_PLANES):
        bits = (padded >> p) & 1
        out[:, p, :] = np.packbits(bits.astype(np.uint8), axis=1)
    return out

# playfield tiles (8 pixels wide: 1 byte per plane line). Flipped tiles are
# mirrored at runtime with a table, only one version stored
pft = mm2hw.pf_tiles()
codes = sorted({c for c, f in pf_used})
tile_number = np.zeros(16384, np.uint16)
tile_data = bytearray()
for n, c in enumerate(codes):
    idx = mapping[pft[c] & 0x7F]
    pl = planar(idx, 1)          # 8 x NB_PLANES x 2 bytes
    tile_data += pl[:, :, 0].tobytes()
    tile_number[c] = n + 1
with open(os.path.join(data_dir, "pf_tiles.bin"), "wb") as f:
    f.write(tile_number.astype(">u2").tobytes())
    f.write(tile_data)

# motion objects: same bob layout as Commando (non interleaved planes,
# one mask, 0 for empty planes), drawn with NB_PLANES cookie-cut blits
mot = mm2hw.mo_tiles()
variants = []
bob_data = bytearray()
by_code = {}
def add_plane(b):
    global bob_data
    off = len(bob_data)
    bob_data += b
    return off + 1        # +1: 0 means empty plane
for key in sorted(mo_used):
    code, w, h, color, flip = key
    img = np.zeros((h * 8, w * 8), np.int32)
    for ty in range(h):
        for tx in range(w):
            img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = mot[(code + ty * w + tx) & 0x3FFF]
    if flip:
        img = img[:, ::-1]
    mask = img != 0
    idx = mapping[0x80 | ((color & 7) << 4) | img]
    idx[~mask] = 0
    ww = (w * 8 + 15) // 16
    data = planar(idx, ww)          # lines x planes x bytes
    planes = []
    for p in range(NB_PLANES):
        pb = data[:, p, :]
        planes.append(add_plane(pb.tobytes()) if pb.any() else 0)
    m = planar(np.where(mask, 1, 0), ww)[:, 0, :]
    moff = add_plane(m.tobytes())
    by_code.setdefault(code, []).append(len(variants))
    variants.append((w, h, color, flip, h * 8, ww, planes, moff))
first = np.zeros(16384, np.uint16)
nxt = [0] * len(variants)
for code, lst in by_code.items():
    first[code] = lst[0] + 1
    for a, b in zip(lst, lst[1:]):
        nxt[a] = b + 1
VARIANT_SIZE = 8 + 8 + 4 * NB_PLANES + 4
with open(os.path.join(data_dir, "mo_bobs.bin"), "wb") as f:
    f.write(struct.pack(">IIHH", 12 + 16384 * 2 + VARIANT_SIZE * len(variants), len(variants), VARIANT_SIZE, NB_PLANES))
    f.write(first.astype(">u2").tobytes())
    for i, (w, h, color, flip, lines, ww, planes, moff) in enumerate(variants):
        # variant: w,h,color,flip,next | bob header: height, width (bytes, with
        # the shift column), yoff, pad, planes offsets+1, mask offset+1
        f.write(struct.pack(">BBBBI", w, h, color, flip, nxt[i]))
        f.write(struct.pack(">HHHH", lines, ww * 2 + 2, 0, 0))
        f.write(struct.pack(">%dI" % NB_PLANES, *planes))
        f.write(struct.pack(">I", moff))
    # 2 bytes before each plane are used by the mirror cache in Commando:
    # not used here (flipped objects are converted separately)
    f.write(bob_data)

with open(os.path.join(data_dir, "palette_reps.bin"), "wb") as f:
    f.write(bytes(reps + [0] * (NB_COLORS - len(reps))))

# buffer sizes for the Amiga program (rounded, + margin)
def roundup(n):
    return (n + 0x1000 + 0xFFF) & ~0xFFF
pf_size = os.path.getsize(os.path.join(data_dir, "pf_tiles.bin"))
mo_size = os.path.getsize(os.path.join(data_dir, "mo_bobs.bin"))
with open(os.path.join(this_dir, os.pardir, os.pardir, "src", "amiga", "gfx_sizes.inc"), "w") as f:
    f.write("* generated by assets/amiga/convert_graphics.py, do not edit\n")
    f.write("GFX_NB_PLANES = %d\n" % NB_PLANES)
    f.write("PF_TILES_BUFFER_SIZE = 0x%x\n" % roundup(pf_size))
    f.write("MO_BOBS_BUFFER_SIZE = 0x%x\n" % roundup(mo_size))

print("%d planes: %d PF tiles (%d bytes), %d MO variants (%d bytes of chip bob data)" %
      (NB_PLANES, len(codes), len(tile_data), len(variants), len(bob_data)))
big = sorted(variants, key=lambda v: -(v[4] * v[5]))[:5]
print("biggest bobs (w,h tiles):", [(v[0], v[1]) for v in big])
