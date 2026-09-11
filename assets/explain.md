Now I'll write the C program. First let me check the skill guidance for code deliverables:The frame decodes to the "PRACTICE / FOLLOW TRAIL LIGHTS TO GOAL" screen with the two marbles top-left. `cc -O2 -o mm2render mm2render.c` — no libraries, it has its own inflate and PNG reader/writer. Run `./mm2render marblmd2 -o out.png -s 2 -v`.

The driver is `atari/marblmd2.cpp` (Atari VAD + motion-object chip, same family as Batman). What your dump contains:

- **$7C0000** palette: 256 IRGB_1555 entries stored one byte per word in the *high* byte, so entry *i* is `(mem[i*4]<<8)|mem[i*4+2]`. Component = `pal6((5-bit value << 1) | intensity_bit)`.
- **$7CFFC0** VAD registers. 0x10–0x1B are indexed parameters: low nibble picks the target, bits 7–15 are the 9-bit value. Here PF scroll works out to 512 ≡ 0, MO xscroll 1.
- **$7D8000** playfield, 64×64 in `TILEMAP_SCAN_COLS` order (index = col*64 + row), code = `data & 0x3fff`, bit 15 = flipx.
- **$7DA000** motion objects, 4 words each, linked via `w0 & 0x3ff`. **$7DBF80** is SLIP RAM: one list head per 8-scanline band, and each object is clipped to its band. That's the part that makes the sprites look complicated — here bands 6–11 use list $205 and everything else starts at 0. Y is negated and bottom-anchored: `ypos = (-rawY - mo_yscroll - height*8) & 0x1ff`. Tiles inside an object advance row-major (column-major turns "+30" into garbage, which is how I confirmed it).

Two things worth knowing about the sheets:

**Sprites are exact.** The 16 `pal 00..0F` sheets give each 4bpp pen a unique 16-colour signature, so intersecting candidates across sheets recovers the pen index perfectly, including pen 0 (transparent).

**The playfield sheet is lossy.** It's 8bpp with a single colour set, and the palette has only 108 distinct colours in 256 slots, so one sheet colour can map to several pens. That matters because bit 7 of a playfield pen is the priority flag and the driver does `dst = src & 0x7f`. I take the lowest matching pen; for every colour present in this frame's 173 tiles that gives a consistent result — e.g. the animated platform stripes resolve to pens $38–$3F, which are exactly the colour-cycling entries, and "trail lights" is what the banner is telling you to follow. If you ever hit a frame where a tile looks wrong, that heuristic is the first thing to suspect.

One detail you may not have noticed: the palette in the RAM dump and the one in `palette0 colors_256.txt` differ — entries $38–$3F are rotated two steps, because they were captured at different moments of the colour cycle. The program un-maps the sheets with the .txt palette (the one they were drawn with) and paints the final screen with the RAM palette.