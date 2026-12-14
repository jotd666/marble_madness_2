"""
Marble Madness II - graphics conversion for the Amiga (AGA), per context

contexts (see marble_madness_2.inc): 00 = static screens (title, high
scores...), 01+n = level n (01 = practice). Each context gets its own
graphics files, converted with its own 64 color mapping:

inputs:
- MAME ROM set (MM2_ROMDIR, default ../../mame)
- used_graphics/ctx_XX/used.txt: graphics used in context XX, lines
    PF code flip count
    MO code w h color flip count
  and used_graphics/ctx_XX/palettes.bin: arcade palettes seen in that
  context (256 IRGB words each). Both from the Amiga logs, merged by
  import_amiga_logs.py
- used_graphics/common/*.txt: graphics added to every context (same format)

outputs (data dir, loaded at runtime by osd_set_context):
- pf_tiles_XX.bin: playfield tiles, CPU drawn (can be in fast memory)
    16384 words: tile number+1 (0: not converted)
    then N tiles: 8 lines x NB_PLANES bytes (interleaved, line by line),
    followed by 8 bytes: priority mask (1 bit per pixel, bit 7 = left pixel:
    the arcade pixel bit 7, playfield in front of low priority objects)
- mo_bobs_XX.bin: motion objects (bobs), blitter drawn (chip memory)
    header: .l size of header+index+variants, .l nb variants,
            .w variant size, .w nb planes
    16384 words: first variant number+1 (0: none)
    variants: .b w (tiles), .b h (tiles), .b color, .b hflip,
              .l next variant number+1 (0: none)
              bob header (Commando layout): .w height, .w width in bytes
              (+2 for the shift column, not stored), .w yoff, .w pad,
              NB_PLANES .l plane offsets+1 (0: empty plane), .l mask offset+1
    bob data: planes & masks (lines x width words, not interleaved)
- palette_reps_XX.bin: NB_COLORS bytes: representative arcade palette index
  of each Amiga color register
- src/amiga/gfx_sizes.inc: buffer sizes (biggest context)

usage: convert_graphics.py [nb_planes] [context (hex)...]
"""
import os, sys, glob, json, struct
import numpy as np
this_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(this_dir, os.pardir, os.pardir, "tools"))
import mm2hw
import palette_cluster

args = [a for a in sys.argv[1:]]
NB_PLANES = int(args.pop(0)) if args and len(args[0]) == 1 else 6
NB_COLORS = 1 << NB_PLANES
data_dir = os.path.join(this_dir, os.pardir, os.pardir, "data")
used_dir = os.path.join(this_dir, "used_graphics")

def read_used(files):
    pf_used, mo_used = {}, {}
    for fn in files:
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
    return pf_used, mo_used

pft = mm2hw.pf_tiles()
mot = mm2hw.mo_tiles()

# MO palettes 0, 1, 2 are the player 1/2/3 palettes (blue/red/green marble):
# identical except for pixel values 1 to 5. A marble graphic (rolling,
# crashed, falling, melting, dizzy... and the player flags) logged for one
# player is needed for the other players too. Texts and digits also use
# palette 0 but never the other ones: not propagated
PLAYER_MO_PALETTES = (0, 1, 2)
PLAYER_PIXELS = np.arange(1, 6)
PLAYER_MO_CODES = range(0x0AE0, 0x1000)

def propagate_player_colors(mo_used):
    added = 0
    for (code, w, h, color, flip), n in list(mo_used.items()):
        if color not in PLAYER_MO_PALETTES or code not in PLAYER_MO_CODES:
            continue
        if not np.isin(mo_image(code, w, h, flip), PLAYER_PIXELS).any():
            continue
        for c in PLAYER_MO_PALETTES:
            k = (code, w, h, c, flip)
            if k not in mo_used:
                mo_used[k] = n
                added += 1
    return added

def mo_image(code, w, h, flip):
    img = np.zeros((h * 8, w * 8), np.int32)
    for ty in range(h):
        for tx in range(w):
            img[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = mot[(code + ty * w + tx) & 0x3FFF]
    return img[:, ::-1] if flip else img

def usage_weights(pf_used, mo_used):
    """pixels of each arcade palette index in the used graphics"""
    use = np.zeros(256, np.float64)
    for c, f in pf_used:
        np.add.at(use, (pft[c] & 0x7F).ravel(), 1)
    for code, w, h, color, flip in mo_used:
        img = mo_image(code, w, h, 0)
        pix = img[img != 0]
        np.add.at(use, 0x80 | ((color & 7) << 4) | pix, 1)
    return use

def read_palettes(fn):
    data = open(fn, "rb").read()
    raws = [np.frombuffer(data[i:i + 512], ">u2").astype(np.int32) for i in range(0, len(data) - 511, 512)]
    return np.array([mm2hw.irgb1555_to_rgb(r) for r in raws], np.float64)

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

def convert_context(suffix, pf_used, mo_used, mapping, reps):
    # playfield tiles (8 pixels wide: 1 byte per plane line). Flipped tiles are
    # mirrored at runtime with a table, only one version stored
    codes = sorted({c for c, f in pf_used})
    tile_number = np.zeros(16384, np.uint16)
    tile_data = bytearray()
    for n, c in enumerate(codes):
        idx = mapping[pft[c] & 0x7F]
        pl = planar(idx, 1)          # 8 x NB_PLANES x 2 bytes
        tile_data += pl[:, :, 0].tobytes()
        tile_data += np.packbits(((pft[c] & 0x80) != 0).astype(np.uint8), axis=1).tobytes()
        tile_number[c] = n + 1
    with open(os.path.join(data_dir, "pf_tiles_%s.bin" % suffix), "wb") as f:
        f.write(tile_number.astype(">u2").tobytes())
        f.write(tile_data)

    # motion objects: same bob layout as Commando (non interleaved planes,
    # one mask, 0 for empty planes), drawn with NB_PLANES cookie-cut blits
    variants = []
    bob_data = bytearray()
    by_code = {}
    def add_plane(b):
        nonlocal bob_data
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
    with open(os.path.join(data_dir, "mo_bobs_%s.bin" % suffix), "wb") as f:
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

    with open(os.path.join(data_dir, "palette_reps_%s.bin" % suffix), "wb") as f:
        f.write(bytes(reps + [0] * (NB_COLORS - len(reps))))


    return (os.path.getsize(os.path.join(data_dir, "pf_tiles_%s.bin" % suffix)),
            os.path.getsize(os.path.join(data_dir, "mo_bobs_%s.bin" % suffix)),
            len(codes), len(variants), len(bob_data))


contexts = sorted(int(os.path.basename(d)[4:], 16) for d in glob.glob(os.path.join(used_dir, "ctx_??")))
if args:
    contexts = [int(a, 16) for a in args]
common = glob.glob(os.path.join(used_dir, "common", "*.txt"))
pf_max = mo_max = 0
report = {}
for ctx in contexts:
    d = os.path.join(used_dir, "ctx_%02x" % ctx)
    pf_used, mo_used = read_used(glob.glob(os.path.join(d, "*.txt")) + common)
    nb_player_mos = propagate_player_colors(mo_used)
    P = read_palettes(os.path.join(d, "palettes.bin"))
    U = usage_weights(pf_used, mo_used)
    reps, mp, err = palette_cluster.cluster(U, P, NB_COLORS, palette_cluster.dynamic_indexes(ctx))
    json.dump(dict(nb_colors=NB_COLORS, representative=reps, mapping={str(k): v for k, v in sorted(mp.items())},
                   mean_sq_error=err, palettes=len(P), used=int((U > 0).sum())),
              open(os.path.join(d, "palette_clusters_%d.json" % NB_COLORS), "w"), indent=1)
    mapping = palette_cluster.full_mapping(mp)
    pf_size, mo_size, n_pf, n_var, n_bob = convert_context("%02x" % ctx, pf_used, mo_used, mapping, reps)
    pf_max, mo_max = max(pf_max, pf_size), max(mo_max, mo_size)
    print("context %02x: %d palettes, %d indexes -> %d colors (rms error %.1f), %d PF tiles, %d MO variants (%d bytes of bob data, %d added for the other players)" % (
        ctx, len(P), int((U > 0).sum()), NB_COLORS, err ** 0.5, n_pf, n_var, n_bob, nb_player_mos))

# buffer sizes for the Amiga program (rounded, + margin)
def roundup(n):
    return (n + 0x1000 + 0xFFF) & ~0xFFF
# the buffers must fit every context, also those not converted this time
pf_max = max([pf_max] + [os.path.getsize(f) for f in glob.glob(os.path.join(data_dir, "pf_tiles_??.bin"))])
mo_max = max([mo_max] + [os.path.getsize(f) for f in glob.glob(os.path.join(data_dir, "mo_bobs_??.bin"))])
pf_size, mo_size = pf_max, mo_max
with open(os.path.join(this_dir, os.pardir, os.pardir, "src", "amiga", "gfx_sizes.inc"), "w") as f:
    f.write("* generated by assets/amiga/convert_graphics.py, do not edit\n")
    f.write("GFX_NB_PLANES = %d\n" % NB_PLANES)
    f.write("PF_TILES_BUFFER_SIZE = 0x%x\n" % roundup(pf_size))
    f.write("MO_BOBS_BUFFER_SIZE = 0x%x\n" % roundup(mo_size))

