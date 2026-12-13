JSA III sound board emulator (Marble Madness II): 6502 (mos6502, MIT) + YM2151 (Nuked-OPM, LGPL)
+ OKI MSM6295. Renders one sound command to a wav (mono, 16 bit, 22050 Hz), silence trimmed.

build (needs https://github.com/gianlucag/mos6502 and Nuked-OPM opm.c/opm.h):
  g++ -O2 -Imos6502 -INuked-OPM -o jsa jsa.cpp mos6502/mos6502.cpp -x c Nuked-OPM/opm.c

usage:
  cat SOUND.19E SOUND.12E > oki.bin        (19E is the first half: OKI phrase table)
  jsa AUD0.12C oki.bin 0x84 sfx_84.wav [max_seconds=6] [settle_seconds=1]
  env NOSTOP=1: don't stop at the first 0.5 s of silence
  env STATS=1: prints YM key ons / OKI writes (FM or sample sound?)

each command runs from a cold start (1 s settle, then the command as an NMI + latch), so the
sounds are isolated. Levels are the board's mix (YM 0.6, OKI 0.75), not normalized.
