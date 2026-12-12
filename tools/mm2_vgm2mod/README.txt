VGM (YM2151 + OKIM6295) -> 4 channel ProTracker MOD, for Marble Madness II

Needs: Python 3 + numpy + scipy + Pillow, ffmpeg, gcc, and Nuked-OPM:
  git clone https://github.com/nukeykt/Nuked-OPM.git
  gcc -O3 -INuked-OPM -o opmrender src/opmrender.c Nuked-OPM/opm.c
(opmrender goes in this directory, next to tools/; the vgz pack in ../pack, see songs/*.json)

  python3 tools/render_ref.py "pack/03 Practice Race.vgz" out/practice_ref.wav   (arcade reference)
  python3 tools/convert.py songs/practice.json                                   (-> out/mm2_practice.mod)
  python3 tools/check.py out/mm2_practice.mod out/practice_ref.wav out/practice 53
  python3 tools/spec.py out/cmp.png out/practice_ref.wav out/practice_mod.wav    (spectrograms)
  python3 tools/dump.py out/mm2_practice.mod                                     (pattern dump)

songs/*.json: which arcade channels go to each of the 4 MOD channels
  src: arcade YM2151 channels (several = a new note cuts the previous one)
  chord: render the notes sounding together as one sample (transpose: one
         sample per interval set, transposed)
  loop_after: seconds of attack before the loop (0 = no loop, full render)
  oversample / min_rate: sample rate choice; env_s: envelope render length
  oki.map: OKI phrase -> MOD channel; tick/speed/snap: timing
