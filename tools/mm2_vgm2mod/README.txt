VGM (YM2151 + OKIM6295) -> 4 channel ProTracker MOD, for Marble Madness II
==========================================================================

Setup (Python 3 + numpy + scipy + Pillow, ffmpeg, gcc):
  git clone https://github.com/nukeykt/Nuked-OPM.git
  gcc -O3 -INuked-OPM -o opmrender src/opmrender.c Nuked-OPM/opm.c
  (opmrender next to tools/, the vgmrips pack unzipped in pack/, MODs written to out/)

Convert / check one song:
  python3 tools/convert.py songs/04_aerial_race.json
  python3 tools/render_ref.py "pack/04 Aerial Race.vgz" out/aerial_ref.wav   (arcade reference)
  python3 tools/check.py out/mm2_04_aerial_race.mod out/aerial_ref.wav out/aerial 600
      -> out/aerial_mod.wav (MOD render, no interpolation like Paula) + spectrogram correlation
  python3 tools/spec.py out/cmp.png out/aerial_ref.wav out/aerial_mod.wav  (spectrograms, ref on top)
  python3 tools/dump.py out/mm2_04_aerial_race.mod                         (samples + pattern dump)
  render_ref.py "file.vgz" out.wav 0x04 0   renders YM2151 channel 2 alone (bit mask), no OKI:
  the quickest way to hear what each arcade channel plays

New config from scratch (analysis printed, also stored in "_analysis"):
  python3 tools/make_config.py "pack/xx.vgz" songs/xx.json mm2_xx

How it works
------------
- notes come from the YM2151 register writes (key on/off, pitch KC/KF, volume = carrier TL)
- each instrument (patch without TLs) is rendered with Nuked-OPM into one sample per pitch
  range: attack + loop. The decay, the volume fades of the driver and the release are done
  with Cxx volume commands, from envelopes measured on long renders (saves a lot of memory)
- "chord" channels: notes sounding together on several arcade channels are rendered as ONE
  sample (one per set of notes, or per interval shape with "transpose")
- several arcade channels on one MOD channel: a new note cuts the previous one
- pitch changes inside a note (slides, sirens): 1xx/2xx portamento, one step per row
- OKI6295 (drums, voices): the ADPCM phrases are decoded as samples
- timing: rows of "speed" ticks, ticks of "tick" samples (44.1 kHz) = 2.5*44100/BPM
  (rounded to an integer BPM). Notes between rows use EDx (note delay): then the volume
  can't be set on that row ("conflicts" in the report: the note gets the sample volume)
- effects used: Cxx, EDx, 1xx, 2xx, Fxx (speed/tempo on row 0), Bxx (loop), Dxx
- more than 64 patterns: the module is saved as "M!K!" (check your replayer)

Song .json
----------
 "vgm", "out", "title"      input, output (relative to the json), module name (20 chars)
 "tick"                     samples per tick at 44.1 kHz. The arcade driver ticks at ~60 Hz
                            (735); make_config picks the value putting most notes on rows
 "speed"                    ticks per row (6)
 "snap"                     notes 1 tick away from a row start are moved on it (0: off)
 "loop"                     true: ends with Bxx back to the VGM loop point (intro kept)
 "length"                   optional: seconds to convert (default: whole VGM)
 "volume"                   optional: global volume scale (default: 90% of notes at 48)
 "channels": exactly 4 MOD channels (Paula: 0 and 3 left, 1 and 2 right):
   "src"          YM2151 channels (0-7) played on this MOD channel
   "chord"        true: the notes of src sounding together become one sample
   "transpose"    chords: one sample per interval shape, transposed (fewer samples)
   "chord_note"   MOD note of the chord samples (0 = C-1 ... 35 = B-3): their sample rate
                  (12 = C-2, 8287 Hz; 17 = F-2, 11084 Hz; 24 = C-3, 16574 Hz)
   "loop_after"   seconds of attack before the loop (0: no loop, full render: drums)
   "env_s"        length of the envelope render (and of the non looped samples)
   "oversample"   sample rate = oversample x the frequency of the lowest note of a range
   "min_rate"     lowest sample rate (Hz)
   "pitch"        false: ignore pitch changes inside notes
 "oki": {"map": {"phrase": MOD channel}, "default": MOD channel, "gain": OKI vs FM level}
                  the YM/OKI mix of the JSA III board is a guess (0.5)
 "_analysis"      ignored: what make_config saw (per arcade channel) and what it dropped

Limits: 31 samples (the least used ones are dropped, OKI drums always kept: see the warnings),
4 channels (some arcade channels are dropped or cut each other: choose by ear!)
