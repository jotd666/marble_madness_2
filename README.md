# Marble Madness II - Amiga AGA port (work in progress)

Port of the 1991 Atari Games prototype to the Amiga AGA, running the **original 68000
program ROM** (loaded from the MAME ROM files, relocated & patched at runtime), like Bad Dudes.
Graphics engine derived from Commando (async blitter chain, interleaved buffers, 64 colors).

## Status

What works (validated in the test benches, NOT yet on a real Amiga/WinUAE):

- game boots and runs attract mode, coin + start, gameplay (practice level), with the ROM
  at address 0 and all arcade hardware/RAM relocated to Amiga memory
- relocated run is **identical** (RAM contents, 6000 frames incl. a credit) to a run at the
  arcade addresses (`tools/harness/mm2sim -romzero` vs `-ident`)
- the real `amiga.68k` + renderer, run on a functional Amiga test bench (`amigasim`: Musashi
  68020 + blitter/copper/bitplane model), draws the title, logo animation, high scores,
  attract demo and the practice level with the right colors (dynamic 64 color palette)

Not done:

- sound & music (stubs: `osd_sound_command` gets the JSA command words)
- object/playfield priority (marble going behind walls): playfield pixels bit 7. See TODO
- SLIP band clipping (objects are drawn whole)
- graphics used in the whole game: only attract mode + practice level were logged
- ROM in fast memory (needs complete ROM relocation tables, see below)
- high score saving (EEPROM is shadow memory at 0x601000)

## Memory layout (WHDLoad)

- 0x000000-0x07FFFF: program ROM (interleaved at load time from ROM0H/L, ROM1H/L).
  No ROM relocation needed. JSR/JMP xxxx.W work as is
- chip hunks from 0x80000 (slave: `WHDLTAG_CHIPPTR`): copper list, 3 x 120K screen buffers
  (2 screens + restore buffer, 512-line rings, no wrap copy: the copper reloads the bitplane
  pointers where the ring wraps), bobs
- public hunks (fast memory if available): arcade work RAM/video RAM/IO shadow regions,
  playfield tiles (CPU drawn), tables
- `MarbleMadness2_chip.slave`: no fast memory needed (A1200 2MB). Total ~1.5MB with the
  current graphics set

## How the arcade hardware is handled

`src/marble_madness_2.68k` (game patch layer, OS independent):

- hardware/RAM addresses are relocated **per region** (IO 0x600000, watchdog, palette
  0x7C0000, VAD regs 0x7CFFC0, video RAM 0x7D0000, work RAM 0x7F8000). Inputs, EEPROM,
  watchdog... become shadow memory: almost no hardware patch needed
- the game stack is moved after the work RAM (the game clears work RAM up to A7!)
- frame interrupt (arcade level 4, VAD scanline) and JSA response interrupt (level 6): RTE
  patched to RTS, called from the Amiga interrupts
- coins come from the JSA III sound board: command 3 = coin status request, the response is
  emulated (`osd_sound_command` + `game_frame_interrupt` in amiga.68k)
- LEA xxxx.W,An with ROM addresses: TRAP #8+n (only used if the ROM isn't at 0)

`src/amiga/amiga.68k` + `mm2_renderer.68k` (Amiga side) don't hook the game video writes:
each frame they read the shadow video memory like the VAD does:

- playfield: the visible window of the 64x64 tilemap is compared with what was drawn last,
  changed tiles are drawn by the CPU in the 3 buffers (blitter idle)
- motion objects: SLIP list heads of the visible bands + MO RAM -> bobs (one variant per
  code/size/color/flip, converted offline), Commando's job/erase chain, left/right/top/bottom
  clipping, split in 2 when crossing the ring wrap
- palette: dynamic. Each Amiga color register k gets the arcade palette entry of a
  representative index (clustering of the 256 arcade indexes, `palette_clusters.py`), so
  level palettes, fades and color cycling work like on the arcade. 24-bit colors (LOCT)
- 60Hz game logic on PAL: extra game interrupt 1 out of 5 (Commando's mid-screen trick)
- screen: 320x240 (arcade is 336x240, 8 pixels cropped on each side)

## Tools

- `tools/generate_patches.py [marble_madness_2.s]`: relocation tables + patch list from your
  IRA disassembly. Manual patches/relocs in `tools/patches_manual.py`.
  `reloc_report.txt` lists the raw values in ROM range NOT relocated (only matters if the ROM
  is moved: fast memory option)
- graphics contexts: see below
- `assets/amiga/convert_graphics.py [6|7] [contexts...]` (7 for 128 colors: the program follows
  `gfx_sizes.inc`): data/pf_tiles_XX.bin, data/mo_bobs_XX.bin, data/palette_reps_XX.bin
- `tools/mame/log_usage.lua`: older MAME logger (no contexts, kept for reference)
- `tools/harness/` (Linux/mingw + m68k binutils): `mm2sim` runs the patch layer + ROM
  (modes `-ident`, `-romzero`, `-reloc -shadowrom`), `amigasim` runs the Amiga build.
  `cmpdumps.py`, `cmp_amiga.py`, `iterate_relocs.sh` (ROM reloc discovery for the fast
  memory option)

## Graphics contexts (like Bad Dudes)

Each context has its own graphics files and its own 64 color mapping, so memory stays low and
the colors are chosen for what is on screen:

- context 00: static screens (title, high scores, "high rollers", credits...)
- context 01+n: level n (01 = practice, level number = word at 0x7FB776, 0-16)

The game hooks (`marble_madness_2.68k`, patches in `tools/patches_manual.py`) replace JSRs of the
playfield setup routines: level setup (0x48D2A), attract demo (0x40750), static screen pictures
(0x40668, 0x406B6, 0x40780, 0x48CA8, 0x4F306). They run in the game main loop and call
`osd_set_context` (amiga.68k): waits for the blitter chain, interrupts off, loads the 3 files,
re-inits the renderer (all tiles and colors redrawn). A context without files keeps the current
graphics (only 00 is mandatory).

Logging (non-RELEASE builds): tiles, motion objects and palettes of the current context are
logged. They are dumped as `log_CC_NNN_t/m/p` (CC context, NNN dump number) in the data dir
when the game leaves a context, and with the "D" key (or `log_dump_request` set to 1 from the
debugger). Then:

    cd assets/amiga
    python3 import_amiga_logs.py ../../data --delete   # merges into used_graphics/ctx_CC/
    python3 convert_graphics.py                        # all contexts found in used_graphics/

`used_graphics/ctx_CC/used.txt` (PF/MO lines) and `palettes.bin` accumulate over sessions.
`used_graphics/common/*.txt` is added to every context (digits 6-9...). `used_graphics/legacy/`:
old logs without context, not used.

## ROM in fast memory (not finished)

The C compiled game stores lots of ROM addresses as raw numbers (PEA, MOVE.L #imm into object
structures, pointer tables in the level data...) and also 16.16 fixed point numbers in the same
range. `generate_patches.py` + the harness `-shadowrom` mode find most of them, but a value based
heuristic still relocates some numbers (example: `MOVE.L #$A800,4(A0)` at 0x50C9E is an X
coordinate, other `$A800` immediates are addresses). Needs a per-site review.
