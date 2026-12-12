"""render a MOD with the minimal player and compare with the reference wav
usage: check.py song.mod ref.wav out_prefix [seconds]"""
import sys, os, numpy as np, scipy.io.wavfile as w, scipy.signal as sg
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mod as M, struct
def load(fn):
    d = open(fn, "rb").read()
    m = M.Module(d[:20].rstrip(b"\0").decode(errors="replace"))
    off = 20
    lens = []
    for i in range(31):
        name = d[off:off + 22].rstrip(b"\0").decode(errors="replace")
        ln, ft, vol, ls, ll = struct.unpack(">HBBHH", d[off + 22:off + 30])
        lens.append((name, ln * 2, ft, vol, ls * 2, ll * 2)); off += 30
    nord = d[off]; order = list(d[off + 2:off + 2 + nord]); off += 130 + 4
    npat = max(d[952:1080]) + 1
    for p in range(npat):
        pat = m.new_pattern()
        for r in range(64):
            for c in range(4):
                b0, b1, b2, b3 = d[off:off + 4]; off += 4
                per = ((b0 & 15) << 8) | b1
                note = M.PERIODS.index(per) if per in M.PERIODS else None
                pat[r][c] = M.Cell(note, (b0 & 0xF0) | (b2 >> 4), b2 & 15, b3)
    m.order = order
    for name, ln, ft, vol, ls, ll in lens:
        if ln == 0:
            m.samples.append(M.Sample(name, np.zeros(2, np.int8), 0)); continue
        data = np.frombuffer(d[off:off + ln], np.int8); off += ln
        m.samples.append(M.Sample(name, data, vol, ls, ll if ll > 2 else 0))
    return m
def logspec(x, r):
    f, t, S = sg.stft(x, r, nperseg=2048, noverlap=2048 - 441)
    fl = np.geomspace(60, 8000, 120)
    img = np.array([np.interp(fl, f, np.abs(S[:, i])) for i in range(S.shape[1])]).T
    return 20 * np.log10(img + 1e-6)
if __name__ == "__main__":
    m = load(sys.argv[1])
    secs = float(sys.argv[4]) if len(sys.argv) > 4 else 600
    out = M.play(m, 44100, secs)
    mono = out.mean(1)
    r, ref = w.read(sys.argv[2]); ref = ref.astype(np.float32)
    if ref.ndim > 1: ref = ref.mean(1)
    n = min(len(mono), len(ref), int(secs * 44100))
    # align: best lag within +-0.2s
    a, b = ref[:n], mono[:n]
    sc = np.abs(ref).max() / (np.abs(mono).max() + 1e-9)
    w.write(sys.argv[3] + "_mod.wav", 44100, np.clip(out / np.abs(out).max() * 30000, -32768, 32767).astype(np.int16))
    A, B = logspec(a, 44100), logspec(b * sc, 44100)
    A -= A.max(); B -= B.max()
    A = np.maximum(A, -60); B = np.maximum(B, -60)
    m_ = min(A.shape[1], B.shape[1])
    corr = np.corrcoef(A[:, :m_].ravel(), B[:, :m_].ravel())[0, 1]
    # loudness envelopes
    ea = np.sqrt(np.convolve(a ** 2, np.ones(4410) / 4410, "same"))[::4410]
    eb = np.sqrt(np.convolve((b * sc) ** 2, np.ones(4410) / 4410, "same"))[::4410]
    print("length ref %.1fs mod %.1fs, log-spectrogram correlation %.3f" % (len(ref) / 44100, len(mono) / 44100, corr))
    print("loudness ref/mod per second (dB):", " ".join("%+.0f" % (20 * np.log10((eb[i] + 1) / (ea[i] + 1))) for i in range(0, len(ea), 10)))
