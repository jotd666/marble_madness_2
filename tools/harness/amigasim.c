/*
 * amigasim: functional test bench for the Marble Madness II Amiga build
 *
 * NOT an Amiga emulator: just enough of the custom chips to run the real
 * program (amiga.68k + marble_madness_2.68k, linked as an ELF by link_amiga.ld)
 * on Musashi (68020) and look at the result:
 * - WHDLoad resload: table of ILLEGAL+RTS slots, handled by the C side
 * - blitter: functional (ascending mode), done instantly when BLTSIZE is
 *   written, then the blitter interrupt is raised
 * - copper: MOVE/WAIT per line, intreq writes raise interrupts
 * - bitplanes: interleaved or not, AGA colors (24 bit with LOCT), 320 pixels
 * - CIA/joystick/keyboard: idle (inputs are poked in the program variables)
 * frames are written as PPM files
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "m68k.h"

#define CHIP_SIZE 0x200000
#define FAST_BASE 0x01000000
#define FAST_SIZE 0x01000000
#define RESLOAD 0x01F00000
static uint8_t *chip, *fast;
static uint16_t custom[256];
static uint16_t intena, intreq, dmacon;
static int line = 0;
static long frame = 0, nb_frames = 100;
static int stop_request = 0;
static const char *romdir, *datadir, *outdir = "aframes";
static int save_every = 10;
static uint32_t last_pcs[32];
static int lpi = 0;
static long blits = 0;

static uint8_t *ptr(uint32_t a, int *ok)
{
	*ok = 1;
	if (a < CHIP_SIZE) return chip + a;
	if (a >= FAST_BASE && a < FAST_BASE + FAST_SIZE) return fast + (a - FAST_BASE);
	*ok = 0;
	return NULL;
}

static void update_irq(void)
{
	int level = 0;
	uint16_t act = intena & intreq;
	if (intena & 0x4000) {
		if (act & 0x0007) level = 1;
		if (act & 0x0008) level = 2;
		if (act & 0x0070) level = 3;
		if (act & 0x0780) level = 4;
		if (act & 0x1800) level = 5;
		if (act & 0x2000) level = 6;
	}
	m68k_set_irq(level);
	m68k_end_timeslice();
}

static uint16_t cread16(uint32_t a)
{
	switch (a & 0x1FE) {
	case 0x002: return dmacon & 0x7FFF;			/* dmaconr (never busy) */
	case 0x004: return (line >> 8) & 1;			/* vposr */
	case 0x006: return ((line & 0xFF) << 8);		/* vhposr */
	case 0x00A: case 0x00C: return 0;			/* joy0dat, joy1dat */
	case 0x016: return 0xFFFF;					/* potinp */
	case 0x01C: return intena;
	case 0x01E: return intreq;
	default: return custom[(a & 0x1FE) >> 1];
	}
}

static void do_blit(void);

static void cwrite16(uint32_t a, uint16_t v)
{
	int r = (a & 0x1FE);
	custom[r >> 1] = v;
	if (r == 0x100 && getenv("TRACE_CON0")) fprintf(stderr, "bplcon0 <- %04x pc %08x frame %d line %d\n", v, m68k_get_reg(NULL, M68K_REG_PPC), frame, line);
	switch (r) {
	case 0x096: if (v & 0x8000) dmacon |= v & 0x7FFF; else dmacon &= ~v; break;
	case 0x09A: if (v & 0x8000) intena |= v & 0x7FFF; else intena &= ~v; update_irq(); break;
	case 0x09C: if (v & 0x8000) intreq |= v & 0x7FFF; else intreq &= ~v; update_irq(); break;
	case 0x058: do_blit(); break;
	}
}

static uint32_t creg32(int r) { return ((uint32_t)custom[r >> 1] << 16) | custom[(r >> 1) + 1]; }

static uint16_t rd16(uint32_t a)
{
	int ok; uint8_t *p = ptr(a & ~1u, &ok);
	return ok ? (p[0] << 8) | p[1] : 0;
}
static void wr16(uint32_t a, uint16_t v)
{
	int ok; uint8_t *p = ptr(a & ~1u, &ok);
	if (ok) { p[0] = v >> 8; p[1] = v; }
}

/* functional blitter, ascending mode */
static void do_blit(void)
{
	uint16_t con0 = custom[0x40 >> 1], con1 = custom[0x42 >> 1];
	uint16_t size = custom[0x58 >> 1];
	int h = size >> 6, w = size & 63;
	if (!h) h = 1024;
	if (!w) w = 64;
	if (con1 & 1) { printf("line mode not supported\n"); return; }
	if (con1 & 2) { printf("descending mode not supported\n"); return; }
	int ash = con0 >> 12, bsh = con1 >> 12, mt = con0 & 0xFF;
	int usea = con0 & 0x800, useb = con0 & 0x400, usec = con0 & 0x200, used = con0 & 0x100;
	uint32_t apt = creg32(0x50) & ~1u, bpt = creg32(0x4C) & ~1u, cpt = creg32(0x48) & ~1u, dpt = creg32(0x54) & ~1u;
	int16_t amod = custom[0x64 >> 1], bmod = custom[0x62 >> 1], cmod = custom[0x60 >> 1], dmod = custom[0x66 >> 1];
	uint16_t afwm = custom[0x44 >> 1], alwm = custom[0x46 >> 1];
	uint16_t adat = custom[0x74 >> 1], bdat = custom[0x72 >> 1], cdat = custom[0x70 >> 1];
	uint16_t aprev = 0, bprev = 0;
	blits++;
	for (int y = 0; y < h; y++) {
		for (int x = 0; x < w; x++) {
			uint16_t a = usea ? rd16(apt) : adat;
			if (usea) apt += 2;
			uint16_t b = useb ? rd16(bpt) : bdat;
			if (useb) bpt += 2;
			uint16_t c = usec ? rd16(cpt) : cdat;
			if (usec) cpt += 2;
			uint16_t am = a;
			if (x == 0) am &= afwm;
			if (x == w - 1) am &= alwm;
			uint16_t as = (uint16_t)((((uint32_t)aprev << 16) | am) >> ash);
			uint16_t bs = (uint16_t)((((uint32_t)bprev << 16) | b) >> bsh);
			aprev = am; bprev = b;
			uint16_t d = 0;
			for (int bit = 0; bit < 8; bit++) {
				if (!(mt & (1 << bit))) continue;
				uint16_t t = 0xFFFF;
				t &= (bit & 4) ? as : ~as;
				t &= (bit & 2) ? bs : ~bs;
				t &= (bit & 1) ? c : ~c;
				d |= t;
			}
			if (used) { wr16(dpt, d); dpt += 2; }
		}
		if (usea) apt += amod;
		if (useb) bpt += bmod;
		if (usec) cpt += cmod;
		if (used) dpt += dmod;
	}
	/* pointers are updated like the real blitter */
	custom[0x50 >> 1] = apt >> 16; custom[0x52 >> 1] = apt;
	custom[0x4C >> 1] = bpt >> 16; custom[0x4E >> 1] = bpt;
	custom[0x48 >> 1] = cpt >> 16; custom[0x4A >> 1] = cpt;
	custom[0x54 >> 1] = dpt >> 16; custom[0x56 >> 1] = dpt;
	intreq |= 0x40;
	update_irq();
}

/* memory interface */
static int bad = 0;
static uint32_t rd(uint32_t a, int sz)
{
	if (a >= 0xDFF000 && a < 0xE00000) {
		if (sz == 4) return ((uint32_t)cread16(a) << 16) | cread16(a + 2);
		if (sz == 2) return cread16(a);
		uint16_t v = cread16(a & ~1u);
		return (a & 1) ? v & 0xFF : v >> 8;
	}
	if (a >= 0xBF0000 && a < 0xC00000) return (a & 0xFFF) == 0xD01 ? 0 : 0xFF;	/* CIA */
	int ok; uint8_t *p = ptr(a, &ok);
	if (!ok) { if (bad++ < 20) printf("bad read %08x pc=%08x\n", a, m68k_get_reg(NULL, M68K_REG_PPC)); return 0; }
	if (sz == 1) return p[0];
	if (sz == 2) return (p[0] << 8) | p[1];
	return ((uint32_t)p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3];
}
static void wr(uint32_t a, uint32_t v, int sz)
{
	if (a >= 0xDFF000 && a < 0xE00000) {
		if (sz == 4) { cwrite16(a, v >> 16); cwrite16(a + 2, v); }
		else if (sz == 2) cwrite16(a, v);
		return;
	}
	if (a >= 0xBF0000 && a < 0xC00000) return;
	if (a == 0xF0FF60) return;		/* WinUAE debugger call */
	int ok; uint8_t *p = ptr(a, &ok);
	if (!ok) { if (bad++ < 20) printf("bad write %08x pc=%08x\n", a, m68k_get_reg(NULL, M68K_REG_PPC)); return; }
	if (sz == 1) p[0] = v;
	else if (sz == 2) { p[0] = v >> 8; p[1] = v; }
	else { p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v; }
}
unsigned int m68k_read_memory_8(unsigned int a) { return rd(a, 1); }
unsigned int m68k_read_memory_16(unsigned int a) { return rd(a, 2); }
unsigned int m68k_read_memory_32(unsigned int a) { return rd(a, 4); }
unsigned int m68k_read_disassembler_16(unsigned int a) { return rd(a, 2); }
unsigned int m68k_read_disassembler_32(unsigned int a) { return rd(a, 4); }
void m68k_write_memory_8(unsigned int a, unsigned int v) { wr(a, v, 1); }
void m68k_write_memory_16(unsigned int a, unsigned int v) { wr(a, v, 2); }
void m68k_write_memory_32(unsigned int a, unsigned int v) { wr(a, v, 4); }

void instr_hook(unsigned int pc) { last_pcs[lpi++ & 31] = pc; }

static const char *savedir = NULL;
static struct { long frame; const char *sym; int value; uint32_t addr; } pokes[64];
static int npokes = 0;
/* files */
static long load_file(const char *name, uint8_t *dest, long max)
{
	char fn[512];
	const char *dirs[2] = {datadir, romdir};
	for (int d = 0; d < 2; d++) {
		snprintf(fn, sizeof(fn), "%s/%s", dirs[d], name);
		FILE *f = fopen(fn, "rb");
		if (!f) continue;
		long n = 0;
		if (dest) n = fread(dest, 1, max, f);
		else { fseek(f, 0, SEEK_END); n = ftell(f); }
		fclose(f);
		return n;
	}
	printf("file not found: %s\n", name);
	return 0;
}

static char *cstr(uint32_t a)
{
	static char s[256];
	int i;
	for (i = 0; i < 255; i++) { s[i] = rd(a + i, 1); if (!s[i]) break; }
	s[i] = 0;
	return s;
}

/* resload slot = ILLEGAL + RTS (4 bytes) */
int illegal_handler(int opcode)
{
	uint32_t pc = m68k_get_reg(NULL, M68K_REG_PPC);
	if (pc >= RESLOAD && pc < RESLOAD + 0x200) {
		int off = pc - RESLOAD;
		uint32_t a0 = m68k_get_reg(NULL, M68K_REG_A0), a1 = m68k_get_reg(NULL, M68K_REG_A1);
		switch (off) {
		case 4: printf("resload_Abort\n"); stop_request = 1; m68k_end_timeslice(); break;
		case 28: { /* LoadFileDecrunch */
			int ok; uint8_t *p = ptr(a1, &ok);
			long n = load_file(cstr(a0), p, 0x400000);
			m68k_set_reg(M68K_REG_D0, n); m68k_set_reg(M68K_REG_D1, 0); break; }
		case 12: { /* SaveFile: D0 size, A0 name, A1 buffer */
			uint32_t size = m68k_get_reg(NULL, M68K_REG_D0);
			char fn[600];
			snprintf(fn, sizeof(fn), "%s/%s", savedir ? savedir : datadir, cstr(a0));
			FILE *o = fopen(fn, "wb");
			for (uint32_t i = 0; o && i < size; i++) fputc(rd(a1 + i, 1), o);
			if (o) fclose(o);
			printf("frame %ld: saved %s (%u bytes)\n", frame, fn, size);
			m68k_set_reg(M68K_REG_D0, -1);
			break; }
		case 32: break;	/* FlushCache */
		case 52: { /* Control: tags */
			uint32_t t = a0;
			for (;;) {
				uint32_t tag = rd(t, 4);
				if (!tag) break;
				uint32_t val = 0;
				if (tag == 0x88000002) val = 0x00021000;	/* PAL */
				wr(t + 4, val, 4);
				t += 8;
			}
			break; }
		case 112: m68k_set_reg(M68K_REG_D0, load_file(cstr(a0), NULL, 0)); break;	/* GetFileSizeDec */
		default: printf("resload offset %d not emulated\n", off); break;
		}
		m68k_set_reg(M68K_REG_PC, pc + 2);	/* RTS follows */
		return 1;
	}
	printf("frame %ld: ILLEGAL at %08x\n", frame, pc);
	printf("last PCs:"); for (int i = 0; i < 16; i++) printf(" %x", last_pcs[(lpi - 16 + i) & 31]); printf("\n");
	stop_request = 1;
	m68k_end_timeslice();
	return 1;
}

/* copper */
static uint32_t cop_pc;
static int cop_wait_v = -1, cop_wait_end = 0, cop_done;
static uint32_t pal[256];
static uint32_t bplpt[8];
static void copper_start(void) { cop_pc = creg32(0x080); cop_wait_v = -1; cop_done = 0; }

static void color_write(int idx, uint16_t v)
{
	uint16_t c3 = custom[0x106 >> 1];
	int bank = c3 >> 13, loct = c3 & 0x200;
	int i = bank * 32 + idx;
	uint32_t old = pal[i];
	int r = (v >> 8) & 15, g = (v >> 4) & 15, b = v & 15;
	if (!loct) {
		/* high nibbles: also sets low nibbles (OCS compatibility) */
		pal[i] = ((r * 17) << 16) | ((g * 17) << 8) | (b * 17);
	} else {
		pal[i] = (old & 0xF0F0F0) | (r << 16) | (g << 8) | b;
	}
}

static void copper_line(int l)
{
	if ((dmacon & 0x280) != 0x280) return;	/* DMAEN + COPEN */
	while (!cop_done) {
		if (cop_wait_v >= 0) {
			int target = cop_wait_v + (cop_wait_end ? 1 : 0);
			if (l < target) return;
			cop_wait_v = -1;
		}
		uint16_t w1 = rd16(cop_pc), w2 = rd16(cop_pc + 2);
		cop_pc += 4;
		if (w1 == 0xFFFF && w2 == 0xFFFE) { cop_done = 1; return; }
		if (!(w1 & 1)) {
			int r = w1 & 0x1FE;
			if (r >= 0x180 && r < 0x1C0) color_write((r - 0x180) >> 1, w2);
			else if (r >= 0xE0 && r < 0x100) {
				custom[r >> 1] = w2;
				int p = (r - 0xE0) >> 2;
				bplpt[p] = ((uint32_t)custom[(0xE0 >> 1) + 2 * p] << 16) | custom[(0xE2 >> 1) + 2 * p];
			} else if (r == 0x1FE) ;
			else { if (r == 0x100 && getenv("TRACE_CON0")) fprintf(stderr, "copper @%08x\n", cop_pc - 4); cwrite16(0xDFF000 + r, w2); }
		} else if (!(w2 & 1)) {
			/* WAIT: vertical position (8 bits, after line 255: lines 256+) */
			int v = w1 >> 8, hpos = w1 & 0xFE;
			if (l >= 256 || (l == 255 && cop_wait_end)) v += 256;
			if (l < 256 && v < (l & 0xFF)) v = l;	/* already passed */
			cop_wait_v = v;
			cop_wait_end = hpos >= 0xDE;
		}
	}
}

int main(int argc, char **argv)
{
	romdir = getenv("MM2_ROMDIR") ? getenv("MM2_ROMDIR") : "roms";
	datadir = getenv("MM2_DATA") ? getenv("MM2_DATA") : "data";
	const char *chipbin = "achip.bin", *fastbin = "afast.bin", *symfile = "amiga.sym";
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "-frames")) nb_frames = atol(argv[++i]);
		else if (!strcmp(argv[i], "-save")) save_every = atoi(argv[++i]);
		else if (!strcmp(argv[i], "-out")) outdir = argv[++i];
		else if (!strcmp(argv[i], "-savedir")) savedir = argv[++i];
		else if (!strcmp(argv[i], "-poke") && npokes < 64) {
			pokes[npokes].frame = atol(argv[++i]); pokes[npokes].sym = argv[++i];
			pokes[npokes].value = strtol(argv[++i], NULL, 0); npokes++; }
	}
	chip = calloc(CHIP_SIZE, 1);
	fast = calloc(FAST_SIZE, 1);
	FILE *f = fopen(chipbin, "rb"); fread(chip + 0x80000, 1, CHIP_SIZE - 0x80000, f); fclose(f);
	f = fopen(fastbin, "rb"); fread(fast, 1, FAST_SIZE, f); fclose(f);
	/* symbols */
	uint32_t user = 0, coin1 = 0, kbd = 0, s_vram = 0, s_pal = 0, s_vad = 0, s_ram = 0, s_mb = 0, s_mt = 0;
	f = fopen(symfile, "r");
	char l[256];
	while (fgets(l, sizeof(l), f)) {
		unsigned v; char t; char n[200];
		if (sscanf(l, "%x %c %199s", &v, &t, n) == 3) {
			if (!strcmp(n, "_user")) user = v;
			if (!strcmp(n, "coin1_requested")) coin1 = v;
			if (!strcmp(n, "keyboard_table")) kbd = v;
			if (!strcmp(n, "vram_region")) s_vram = v;
			if (!strcmp(n, "palette_region")) s_pal = v;
			if (!strcmp(n, "vadctl_region")) s_vad = v;
			if (!strcmp(n, "ram_region")) s_ram = v;
			if (!strcmp(n, "nb_missing_bobs")) s_mb = v;
			if (!strcmp(n, "nb_missing_tiles")) s_mt = v;
			for (int k = 0; k < npokes; k++) if (!strcmp(n, pokes[k].sym)) pokes[k].addr = v;
		}
	}
	fclose(f);
	/* resload slots */
	for (int i = 0; i < 0x200; i += 4) { wr16(RESLOAD + i, 0x4AFC); wr16(RESLOAD + i + 2, 0x4E75); }
	/* entry */
	wr(0, FAST_BASE + FAST_SIZE - 0x10000, 4);
	wr(4, user, 4);
	m68k_init();
	m68k_set_cpu_type(M68K_CPU_TYPE_68020);
	m68k_pulse_reset();
	m68k_set_reg(M68K_REG_D0, 0x5748444C);
	m68k_set_reg(M68K_REG_A0, RESLOAD);
	m68k_set_reg(M68K_REG_D1, 0x59);
	static uint8_t img[240][320][3];
	char fn[512];
	for (frame = 0; frame < nb_frames && !stop_request; frame++) {
		copper_start();
		/* scripted inputs: coin, start (key "1"), then joystick right/down */
		if (getenv("TRACE_INTENA") && frame % 50 == 0) printf("frame %ld intena %04x dmacon %04x pc %08x sr %04x\n", frame, intena, dmacon, m68k_get_reg(NULL, M68K_REG_PC), m68k_get_reg(NULL, M68K_REG_SR));
		if (frame == 300 && coin1 && !getenv("NOPLAY")) wr(coin1, 10, 1);
		for (int k = 0; k < npokes; k++)
			if (pokes[k].frame == frame && pokes[k].addr) wr(pokes[k].addr, pokes[k].value, 1);
		if (kbd && !getenv("NOPLAY")) {
			wr(kbd + 1, (frame >= 400 && frame < 410) ? 0xFF : 0, 1);
			wr(kbd + 0x4E, (frame > 500 && (frame / 60) % 2) ? 0xFF : 0, 1);
			wr(kbd + 0x4D, (frame > 500 && (frame / 90) % 2) ? 0xFF : 0, 1);
		}
		for (line = 0; line < 312 && !stop_request; line++) {
			if (line == 0) { intreq |= 0x20; update_irq(); }
			copper_line(line);
			int y = line - 0x34;
			if (y >= 0 && y < 240) {
				for (int x = 0; x < 320; x++) {
					int idx = 0;
					for (int p = 0; p < 6; p++) {
						uint8_t b = chip[(bplpt[p] + (x >> 3)) & (CHIP_SIZE - 1)];
						idx |= ((b >> (7 - (x & 7))) & 1) << p;
					}
					uint32_t c = pal[idx];
					/* AGA: 6 planes, no HAM/DPF and KILLEHB (bplcon2 bit 9) clear -> Extra Half-Brite */
					uint16_t con0 = custom[0x100 >> 1];
					if (((con0 >> 12) & 7) == 6 && !(con0 & 0x0C10) && !(custom[0x104 >> 1] & 0x200) && (idx & 32))
						c = (pal[idx & 31] >> 1) & 0x7F7F7F;
					img[y][x][0] = c >> 16; img[y][x][1] = c >> 8; img[y][x][2] = c;
				}
				for (int p = 0; p < 6; p++)
					bplpt[p] += 40 + (int16_t)custom[(p & 1 ? 0x10A : 0x108) >> 1];
			}
			m68k_execute(900);
		}
		if (save_every && frame % save_every == 0) {
			snprintf(fn, sizeof(fn), "%s/a%05ld.ppm", outdir, frame);
			f = fopen(fn, "wb");
			fprintf(f, "P6 320 240 255\n");
			fwrite(img, 1, sizeof(img), f);
			fclose(f);
			/* arcade state dump (same format as the MAME lua & mm2sim dumps) */
			static uint8_t st[0x3C000];
			for (int i = 0; i < 0x400; i++) st[i] = rd(s_pal + i, 1);
			for (int i = 0; i < 0x40; i++) st[0xFFC0 + i] = rd(s_vad + i, 1);
			for (int i = 0; i < 0xC000; i++) st[0x10000 + i] = rd(s_vram + i, 1);
			for (int i = 0; i < 0x4000; i++) st[0x38000 + i] = rd(s_ram + i, 1);
			snprintf(fn, sizeof(fn), "%s/a%05ld.bin", outdir, frame);
			f = fopen(fn, "wb"); fwrite(st, 1, sizeof(st), f); fclose(f);
			if (s_mb) printf("frame %ld: missing bobs %d tiles %d\n", frame, rd(s_mb, 2), rd(s_mt, 2));
		}
	}
	printf("%ld frames, %ld blits, PC=%08x\n", frame, blits, m68k_get_reg(NULL, M68K_REG_PC));
	return 0;
}
