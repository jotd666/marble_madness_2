#!/bin/sh
set -e
cd "$(dirname "$0")"
SRC=$(cd "$(dirname "$0")/../../src" && pwd)
CPU=${CPU:-68000}
AS="m68k-linux-gnu-as -m$CPU --register-prefix-optional -I$SRC"
$AS harness_osd.68k -o harness_osd.o
$AS $SRC/marble_madness_2.68k -o mm2.o
m68k-linux-gnu-ld -T link.ld harness_osd.o mm2.o -o host.elf
m68k-linux-gnu-objcopy -O binary host.elf host.bin
m68k-linux-gnu-nm host.elf > host.sym
