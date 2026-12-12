#!/bin/sh
# iterates: harness reloc run with shadow ROM -> analyze -> regenerate tables
FRAMES=${1:-6000}
H=$(cd "$(dirname "$0")" && pwd)
T=$H/..
export MM2_ROMDIR=${MM2_ROMDIR:-$T/../mame}
ASM=${MM2_ASM:-$T/../src/marble_madness_2.s}
for i in 1 2 3 4 5 6 7 8; do
  (cd $T && python3 generate_patches.py $ASM) | head -1
  (cd $H && ./build.sh 2>&1 | grep -v RWX)
  (cd $H && ./mm2sim -reloc -shadowrom -frames $FRAMES $EXTRA > /tmp/shadow_$i.txt 2>&1)
  head -1 /tmp/shadow_$i.txt | cut -c1-150
  N=$(grep -c "^  " /tmp/shadow_$i.txt)
  echo "iteration $i: $N distinct accesses"
  [ "$N" = "0" ] && break
  (cd $T && PYTHONPATH=$T python3 analyze_shadow.py /tmp/shadow_$i.txt | head -1)
done
