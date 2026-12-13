"""copies the converted tunes (vgm2mod output: mm2_NN_name.mod) to the data
directory as music_XX.mod, XX: the JSA sound command that starts the tune

usage: copy_music.py MODS_DIR [DATA_DIR (default: ../../data)]
"""
import os, sys, glob, shutil

# JSA command -> VGM rip track number (found by matching the YM2151 notes of
# the sound board program run for each command with the VGM rips)
MUSIC = {
    0x0C: "01",  # title screen
    0x0D: "19",  # high score entry / end of game
    0x0E: "03",  # practice race
    0x10: "04",  # aerial race
    0x11: "05",  # sandbox race
    0x13: "06",  # icebox race
    0x15: "07",  # astral race
    0x1D: "08",  # pinball bonus part 1 (bonus levels 5, 10, 15)
    0x1E: "09",  # pinball bonus part 2
    0x0F: "10",  # highrise race
    0x12: "11",  # oasis race
    0x14: "12",  # north pole race
    0x17: "13",  # sunburst race
    0x1A: "14",  # wacky race
    0x19: "15",  # deep sea race
    0x18: "16",  # weird walls race
    0x1B: "17",  # silly race
    0x22: "18",  # king of the mountain race
    0x24: "20",  # king of the mountain race (alternate)
}
# no VGM rip: 0x04 (short jingle), 0x20 (long tune). Track 02 "credit" is
# command 0x50, a sound effect

src = sys.argv[1]
dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "data")
biggest = 0
for code, track in sorted(MUSIC.items()):
    files = glob.glob(os.path.join(src, "mm2_%s_*.mod" % track))
    if not files:
        print("missing: track %s (command %02x)" % (track, code))
        continue
    out = os.path.join(dst, "music_%02x.mod" % code)
    shutil.copy(files[0], out)
    biggest = max(biggest, os.path.getsize(out))
    print("%s -> %s" % (os.path.basename(files[0]), os.path.basename(out)))
print("biggest module: %d bytes (MAX_MODULE_SIZE in amiga.68k: 0x30000 = %d)" % (biggest, 0x30000))
if biggest > 0x30000:
    print("*** too big for the buffer: raise MAX_MODULE_SIZE")
