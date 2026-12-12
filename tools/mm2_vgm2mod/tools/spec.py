"""spectrogram(s) to png: spec.py out.png a.wav [b.wav ...] (stacked, same scale, log freq)"""
import sys, numpy as np, scipy.io.wavfile as w, scipy.signal as sg
from PIL import Image
rows = []
for fn in sys.argv[2:]:
    r, d = w.read(fn)
    d = d.astype(np.float32)
    if d.ndim > 1: d = d.mean(1)
    f, t, S = sg.stft(d, r, nperseg=4096, noverlap=4096 - 441)
    S = 20 * np.log10(np.abs(S) + 1e-3)
    # log frequency axis 40 Hz .. 8 kHz, 240 rows
    fl = np.geomspace(40, 8000, 240)
    img = np.array([np.interp(fl, f, S[:, i]) for i in range(S.shape[1])]).T[::-1]
    img = np.clip((img - 20) / 60 * 255, 0, 255).astype(np.uint8)
    rows.append(img); rows.append(np.full((3, img.shape[1]), 255, np.uint8))
wmax = max(r.shape[1] for r in rows)
rows = [np.pad(r, ((0, 0), (0, wmax - r.shape[1]))) for r in rows]
Image.fromarray(np.concatenate(rows)).save(sys.argv[1])
