/* renders YM2151 register writes with Nuked-OPM
   usage: opmrender events.bin out.raw nb_samples [keymask]
   events.bin: records of uint32 time (in output samples, rate clock/64),
   uint8 reg, uint8 val, uint16 pad. keymask: channels allowed to key on.
   out.raw: int16 stereo at clock/64 Hz */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include "opm.h"

typedef struct { uint32_t t; uint8_t r, v; uint16_t pad; } ev_t;

int main(int argc, char **argv)
{
	FILE *f = fopen(argv[1], "rb");
	fseek(f, 0, SEEK_END); long n = ftell(f) / 8; fseek(f, 0, SEEK_SET);
	ev_t *ev = malloc(n * 8); fread(ev, 8, n, f); fclose(f);
	long nb = atol(argv[3]);
	int keymask = argc > 4 ? strtol(argv[4], 0, 0) : 0xFF;
	static opm_t chip;
	OPM_Reset(&chip, 0);
	FILE *o = fopen(argv[2], "wb");
	long e = 0;
	int wstate = 0, wcount = 0;	/* 0 idle, 1 addr written, 2 data written (busy) */
	int32_t out[2];
	for (long s = 0; s < nb; s++) {
		for (int c = 0; c < 32; c++) {
			if (wcount > 0) wcount--;
			else if (wstate == 1) { OPM_Write(&chip, 1, ev[e].v); e++; wstate = 2; wcount = 48; }
			else {
				wstate = 0;
				while (e < n && ev[e].t <= s && ev[e].r == 8 && !((keymask >> (ev[e].v & 7)) & 1) && (ev[e].v & 0x78)) {
					/* key on of a muted channel: key off instead */
					ev[e].v &= 7;
					break;
				}
				if (e < n && ev[e].t <= s) { OPM_Write(&chip, 0, ev[e].r); wstate = 1; wcount = 4; }
			}
			OPM_Clock(&chip, out, NULL, NULL, NULL);
		}
		int16_t smp[2];
		for (int i = 0; i < 2; i++) {
			int32_t v = out[i];
			if (v > 32767) v = 32767; if (v < -32768) v = -32768;
			smp[i] = v;
		}
		fwrite(smp, 2, 2, o);
	}
	fclose(o);
	return 0;
}
