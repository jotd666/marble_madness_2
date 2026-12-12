"""reference render of the YM2151 part of a VGM. usage: render_ref.py file.vgz out.wav [keymask]"""
import sys, os, struct, subprocess, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vgm
HERE = os.path.dirname(os.path.abspath(__file__))
def render(v, out_wav, keymask=0xFF, events=None, length=None, oki_gain=0.5):
    rate = v.ym2151_clock / 64.0
    evs = events if events is not None else [(t, r, x) for t, c, r, x in v.events if c == "opm"]
    tmp = tempfile.mkdtemp()
    with open(tmp + "/ev.bin", "wb") as f:
        for t, r, x in evs:
            f.write(struct.pack("<IBBH", int(t * rate / 44100), r, x, 0))
    n = int((length or v.end_time) * rate / 44100)
    subprocess.check_call([os.path.join(HERE, os.pardir, "opmrender"), tmp + "/ev.bin", tmp + "/o.raw", str(n), str(keymask)])
    subprocess.check_call(["ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", str(int(round(rate))), "-ac", "2",
                           "-i", tmp + "/o.raw", "-ar", "44100", tmp + "/opm.wav"])
    import numpy as np, scipy.io.wavfile as w, oki
    r, d = w.read(tmp + "/opm.wav")
    d = d.astype(np.float32).mean(1)
    if oki_gain and any(c == "oki" for t, c, r_, x in v.events):
        o = oki.render(v, 44100, length)
        n = min(len(d), len(o))
        d = d.copy(); d[:n] += o[:n] * oki_gain
    w.write(out_wav, 44100, np.clip(d, -32768, 32767).astype(np.int16))
if __name__ == "__main__":
    v = vgm.VGM(sys.argv[1])
    km = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0xFF
    render(v, sys.argv[2], km, oki_gain=float(sys.argv[4]) if len(sys.argv) > 4 else 0.5)
