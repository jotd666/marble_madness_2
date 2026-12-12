"""side by side: Amiga sim frame | reference render of the same arcade state (cropped)"""
import sys, glob, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import mm2hw
from PIL import Image
import numpy as np
d = sys.argv[1]; out = sys.argv[2]
frames = sys.argv[3:]
rows = []
for fr in frames:
    a = np.asarray(Image.open("%s/a%05d.ppm" % (d, int(fr))).convert("RGB"))
    ref = mm2hw.render(mm2hw.State.load("%s/a%05d.bin" % (d, int(fr))))[0][:, 8:328]
    diff = (np.abs(a.astype(int) - ref.astype(int)).sum(2) > 60)
    print(fr, "differing pixels: %d" % diff.sum())
    rows.append(np.concatenate([a, ref, (diff[:, :, None] * 255).repeat(3, 2).astype(np.uint8)], 1))
Image.fromarray(np.concatenate(rows, 0)).save(out)
