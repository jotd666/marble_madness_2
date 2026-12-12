#!/bin/sh
# builds the Amiga program as an ELF for amigasim (same sources as the real build)
set -e
cd "$(dirname "$0")"
SRC=$(cd "$(dirname "$0")/../../src" && pwd)
AS="m68k-linux-gnu-as -m68020 --register-prefix-optional --defsym __amiga__=1 --defsym ELF_TEST=1 -I$SRC -I$SRC/amiga -I$SRC/amiga/mit_includes $ASFLAGS"
$AS $SRC/amiga/amiga.68k -o a_amiga.o
$AS $SRC/marble_madness_2.68k -o a_mm2.o
$AS $SRC/amiga/ReadJoypad.68k -o a_rj.o
m68k-linux-gnu-ld -T link_amiga.ld -e _user a_amiga.o a_mm2.o a_rj.o -o amiga.elf 2>&1 | grep -v RWX || true
m68k-linux-gnu-objcopy -O binary --only-section=.text --only-section=.data amiga.elf afast.bin
m68k-linux-gnu-objcopy -O binary --only-section=.datachip amiga.elf achip.bin
m68k-linux-gnu-nm amiga.elf > amiga.sym
