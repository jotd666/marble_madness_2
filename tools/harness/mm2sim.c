/*
 * mm2sim: test harness for the Marble Madness II patch layer
 *
 * runs the original program ROM + the patch layer (marble_madness_2.68k)
 * + a minimal OSD layer (harness_osd.68k) on Musashi, with the ROM and the
 * hardware regions either at their arcade addresses ("ident" mode) or
 * relocated ("reloc" mode). Accesses to unmapped memory are logged: in
 * reloc mode, any access to the original ROM/RAM addresses is a missed
 * relocation. Interrupts are fired after a fixed number of GAME
 * instructions, so both modes execute exactly the same game code and the
 * RAM contents can be compared (dump every N frames).
 *
 * dumps use the same format as the MAME lua script (0x7C0000-0x7FBFFF)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "m68k.h"

#define MEM_SIZE 0x02000000
#define PAGE_SHIFT 8
static uint8_t *mem;
static uint8_t *mapped;		/* per 256 bytes */
static int mode_reloc = 0;
static int rom_zero = 0;	/* reloc mode with the ROM at address 0 (RAM regions relocated) */
static int setup_done = 0;
static long frame = 0;
static long nb_frames = 600;
static int dump_every = 0;
static const char *dump_dir = "dumps";
static uint64_t game_instr = 0, next_irq = 0;
static uint64_t instr_per_frame = 40000;
static int verbose = 0;
static long maxloops = 2000000;
static int stop_on_bad = 0;
static int shadow_rom = 0;
static long trace_frame = -1;
static uint32_t watch_addr = 0xFFFFFFFF;
static const char *usage_log = NULL;
static FILE *trace_file = NULL;	/* reloc mode: original ROM also at 0x8100-0x7FFFF, accesses logged */
static int stop_request = 0;
static uint32_t last_pcs[64];
static int last_pc_idx = 0;

#define HOST_BASE 0x00F00000
#define HOSTCALL 0xFFFFFF00u
#define TRAMPO_START 0x100
#define TRAMPO_END 0x8100

/* region bases */
static const uint32_t region_start[6] = {0x600000, 0x607000, 0x7C0000, 0x7CFFC0, 0x7D0000, 0x7F8000};
static const uint32_t region_size[6] = {0x2000, 0x4, 0x400, 0x40, 0xC000, 0x4000 + 0x2000};
static uint32_t region_base[6];
static uint32_t rom_base;

/* symbols */
static uint32_t sym_harness_start, sym_harness_config;

static void print_regs(void);
static void print_last_pcs(void);
static uint16_t r16(uint32_t a);
static uint32_t game_offset(uint32_t pc);
static void map(uint32_t start, uint32_t size)
{
	for (uint32_t a = start >> PAGE_SHIFT; a <= (start + size - 1) >> PAGE_SHIFT; a++)
		mapped[a] = 1;
}

typedef struct { uint32_t pc, addr; char kind; int count; } badacc_t;
static badacc_t bad[4096];
static int nbad = 0;
static long total_bad = 0;

static void bad_access(uint32_t addr, char kind)
{
	uint32_t pc = m68k_get_reg(NULL, M68K_REG_PPC);
	total_bad++;
	/* open addressing hash on (pc, kind, addr page) */
	static int htab[16384];
	static int hinit = 0;
	if (!hinit) { memset(htab, -1, sizeof(htab)); hinit = 1; }
	uint32_t key = pc * 31 + kind + (shadow_rom ? 0 : (addr >> 12) * 7919);
	uint32_t h = (key * 2654435761u) >> 18;
	for (int probe = 0; probe < 16384; probe++, h = (h + 1) & 16383) {
		int i = htab[h];
		if (i < 0) {
			if (nbad >= 4096) return;
			bad[nbad].pc = pc; bad[nbad].addr = addr; bad[nbad].kind = kind; bad[nbad].count = 1;
			htab[h] = nbad++;
			break;
		}
		if (bad[i].pc == pc && bad[i].kind == kind && (shadow_rom ? 1 : (bad[i].addr >> 12) == (addr >> 12))) {
			bad[i].count++;
			return;
		}
	}
	if (verbose || stop_on_bad)
		printf("frame %ld: bad %c access %08x pc=%08x\n", frame, kind, addr, pc);
	if (stop_on_bad) {
		print_regs(); print_last_pcs();
		stop_request = 1;
		m68k_end_timeslice();
	}
}

static int check(uint32_t addr, char kind)
{
	if (shadow_rom && setup_done && addr >= TRAMPO_END && addr < 0x80000) {
		bad_access(addr, kind == 'X' ? 'x' : 'S');
		return 1;
	}
	if (addr >= MEM_SIZE || !mapped[addr >> PAGE_SHIFT]) {
		bad_access(addr, kind);
		return 0;
	}
	if (mode_reloc && !rom_zero && setup_done && addr >= TRAMPO_START && addr < TRAMPO_END && kind != 'X') {
		bad_access(addr, kind == 'R' ? 't' : 'T');	/* data access in trampoline area */
	}
	return 1;
}

static void hostcall(int n);

unsigned int m68k_read_memory_8(unsigned int a) { if (!check(a, 'R')) return 0xFF; return mem[a]; }
unsigned int m68k_read_memory_16(unsigned int a) { if (!check(a, 'R')) return 0xFFFF; return (mem[a] << 8) | mem[a + 1]; }
unsigned int m68k_read_memory_32(unsigned int a) { if (!check(a, 'R')) return 0xFFFFFFFF; return (mem[a] << 24) | (mem[a + 1] << 16) | (mem[a + 2] << 8) | mem[a + 3]; }
unsigned int m68k_read_immediate_16(unsigned int a) { if (!check(a, 'X')) return 0x4AFC; return (mem[a] << 8) | mem[a + 1]; }
unsigned int m68k_read_immediate_32(unsigned int a) { if (!check(a, 'X')) return 0x4AFC4AFC; return (mem[a] << 24) | (mem[a + 1] << 16) | (mem[a + 2] << 8) | mem[a + 3]; }
unsigned int m68k_read_pcrelative_8(unsigned int a) { if (!check(a, 'P')) return 0xFF; return mem[a]; }
unsigned int m68k_read_pcrelative_16(unsigned int a) { if (!check(a, 'P')) return 0xFFFF; return (mem[a] << 8) | mem[a + 1]; }
unsigned int m68k_read_pcrelative_32(unsigned int a) { if (!check(a, 'P')) return 0xFFFFFFFF; return (mem[a] << 24) | (mem[a + 1] << 16) | (mem[a + 2] << 8) | mem[a + 3]; }
unsigned int m68k_read_disassembler_16(unsigned int a) { if (a + 1 >= MEM_SIZE) return 0; return (mem[a] << 8) | mem[a + 1]; }
unsigned int m68k_read_disassembler_32(unsigned int a) { if (a + 3 >= MEM_SIZE) return 0; return (mem[a] << 24) | (mem[a + 1] << 16) | (mem[a + 2] << 8) | mem[a + 3]; }
static void watch(unsigned a, unsigned v, int sz)
{
	if (a <= watch_addr && watch_addr < a + sz)
		printf("frame %ld watch: write %08x <- %x (%d) pc=%05x\n", frame, a, v, sz, game_offset(m68k_get_reg(NULL, M68K_REG_PPC)));
}
void m68k_write_memory_8(unsigned int a, unsigned int v) { watch(a, v, 1); if (!check(a, 'W')) return; mem[a] = v; }
void m68k_write_memory_16(unsigned int a, unsigned int v)
{
	if ((a & 0xFFFFFF) == (HOSTCALL & 0xFFFFFF)) { hostcall(v); return; }
	watch(a, v, 2);
	if (!check(a, 'W')) return;
	mem[a] = v >> 8; mem[a + 1] = v;
}
void m68k_write_memory_32(unsigned int a, unsigned int v) { watch(a, v, 4); if (!check(a, 'W')) return; mem[a] = v >> 24; mem[a + 1] = v >> 16; mem[a + 2] = v >> 8; mem[a + 3] = v; }

static int is_game_pc(uint32_t pc)
{
	if (mode_reloc)
		return pc >= rom_base && pc < rom_base + 0x80000;
	return pc < 0x80000;
}

void your_instruction_hook_function(unsigned int pc)
{
	if (shadow_rom && setup_done && pc >= TRAMPO_END && pc < 0x80000) {
		/* code pointer not relocated: log the jump & redirect */
		uint32_t from = last_pcs[(last_pc_idx - 1) & 63];
		bad_access(from, 'J');
		bad[nbad - 1].addr = pc;
		m68k_set_reg(M68K_REG_PC, pc + rom_base);
		pc += rom_base;
	}
	last_pcs[last_pc_idx++ & 63] = pc;
	if (!setup_done) {
		if (!is_game_pc(pc))
			return;
		setup_done = 1;
	}
	if (trace_file && frame == trace_frame)
		fprintf(trace_file, "%05x %08x %08x %08x\n", game_offset(pc), m68k_get_reg(NULL, M68K_REG_D0), m68k_get_reg(NULL, M68K_REG_D1), m68k_get_reg(NULL, M68K_REG_D2));
	if (is_game_pc(pc)) {
		uint32_t go = game_offset(pc);
		if (getenv("HOOKTRACE") && (go == 0x48d2a || go == 0x40750 || go == 0x40668 || go == 0x406b6 || go == 0x40780 || go == 0x48ca8 || go == 0x4f306))
			printf("frame %ld hook %05x SR %04x A7 %08x\n", frame, go, m68k_get_reg(NULL, M68K_REG_SR), m68k_get_reg(NULL, M68K_REG_A7));
		game_instr++;
		if (game_instr == next_irq) {
			m68k_set_irq(3);
			m68k_end_timeslice();	/* interrupts are checked when execute() starts again */
			next_irq += instr_per_frame;
		}
	}
}

/* inputs (active low), set by a simple script */
static uint16_t port_600000 = 0xFFFF, port_600002 = 0xFFFF, port_600020 = 0xFFFF;
static int coin_state = 0;
static int pending_jsa = -1;

static void w16(uint32_t a, uint16_t v) { mem[a] = v >> 8; mem[a + 1] = v; }
static uint16_t r16(uint32_t a) { return (mem[a] << 8) | mem[a + 1]; }

static void script_inputs(void)
{
	/* same as the MAME dump.lua script */
	coin_state = 0;
	if (frame >= 1800 && frame < 1810) coin_state = 1;
	port_600000 = 0xFFFF;
	if (frame >= 1900 && frame < 1910) port_600000 &= ~0x0100;
	port_600020 = 0xFFFF;
	if (frame > 2000) {
		int ph = (frame / 90) % 6;
		if (ph == 0 || ph == 3) port_600020 &= ~0x10;
		if (ph == 1 || ph == 3 || ph == 4) port_600020 &= ~0x40;
		if (ph == 2) port_600020 &= ~0x20;
		if (ph == 5) port_600020 &= ~0x80;
	}
	uint32_t io = region_base[0];
	w16(io + 0x00, port_600000);
	w16(io + 0x02, port_600002);
	w16(io + 0x10, 0xFFFF);
	w16(io + 0x12, 0xFFFF);
	w16(io + 0x20, port_600020);
}

static void dump_state(void)
{
	static uint8_t img[0x3C000];
	char fn[512];
	memset(img, 0, sizeof(img));
	/* palette 7C0000, vadctl 7CFFC0, vram 7D0000, ram 7F8000 */
	memcpy(img + 0x0, mem + region_base[2], 0x400);
	memcpy(img + 0xFFC0, mem + region_base[3], 0x40);
	memcpy(img + 0x10000, mem + region_base[4], 0xC000);
	memcpy(img + 0x38000, mem + region_base[5], 0x4000);
	snprintf(fn, sizeof(fn), "%s/f%06ld.bin", dump_dir, frame);
	FILE *f = fopen(fn, "wb");
	if (f) { fwrite(img, 1, sizeof(img), f); fclose(f); }
}

static uint32_t pf_used[16384][2];
typedef struct { uint32_t key; uint32_t count; } mo_use_t;
static mo_use_t mo_used[65536];

/* usage logging (graphics conversion): what's visible on screen */
static void log_usage(void)
{
	uint32_t vram = region_base[4];
	uint32_t vad = region_base[3];
	int params[16] = {0};
	for (int i = 0x10; i < 0x1C; i++) {
		uint16_t v = r16(vram + 0xBF00 + 2 * i);
		if (!v) v = r16(vad + 2 * i);
		params[v & 15] = (v >> 7) & 0x1FF;
	}
	int pfy = params[15], moy = params[13], mox = params[9];
	/* playfield: visible rows (240 lines + 8), 42 columns */
	for (int col = 0; col < 43; col++)
		for (int r = 0; r < 32; r++) {
			int row = ((pfy >> 3) + r) & 63;
			uint16_t t = r16(vram + 0x8000 + 2 * (col * 64 + row));
			pf_used[t & 0x3FFF][t >> 15]++;
		}
	/* motion objects reachable from the SLIP lists */
	static uint32_t seen_frame[1024];
	static uint32_t stamp = 0;
	stamp++;
	for (int band = 0; band < 64; band++) {
		int link = r16(vram + 0xBF80 + 2 * band) & 0x3FF;
		for (int n = 0; n < 1024; n++) {
			if (seen_frame[link] == stamp) break;
			seen_frame[link] = stamp;
			uint32_t e = vram + 0xA000 + link * 8;
			uint16_t w0 = r16(e), w1 = r16(e + 2), w2 = r16(e + 4), w3 = r16(e + 6);
			int x = (((w2 >> 7) & 0x1FF) - mox) & 0x1FF;
			int h = (w3 & 7) + 1, w = ((w3 >> 4) & 7) + 1;
			int y = (-((w3 >> 7) & 0x1FF) - moy - h * 8) & 0x1FF;
			if ((x < 336 || x > 512 - 64) && (y < 240 || y > 512 - 64)) {
				uint32_t key = (w1 & 0x7FFF) | ((uint32_t)(w1 >> 15) << 15) | ((uint32_t)(w2 & 15) << 16) | ((uint32_t)w << 20) | ((uint32_t)h << 24);
				uint32_t hh = (key * 2654435761u) >> 16;
				while (mo_used[hh].count && mo_used[hh].key != key) hh = (hh + 1) & 65535;
				mo_used[hh].key = key; mo_used[hh].count++;
			}
			link = w0 & 0x3FF;
		}
	}
}

static void write_usage(void)
{
	FILE *f = fopen(usage_log, "w");
	for (int t = 0; t < 16384; t++)
		for (int fl = 0; fl < 2; fl++)
			if (pf_used[t][fl]) fprintf(f, "PF %04x %d %u\n", t, fl, pf_used[t][fl]);
	for (int i = 0; i < 65536; i++)
		if (mo_used[i].count) {
			uint32_t k = mo_used[i].key;
			fprintf(f, "MO %04x %d %d %d %d %u\n", k & 0x7FFF, (k >> 20) & 15, (k >> 24) & 15, (k >> 16) & 15, (k >> 15) & 1, mo_used[i].count);
		}
	fclose(f);
}

static void print_regs(void)
{
	printf("D0=%08x D1=%08x D2=%08x D3=%08x D4=%08x D5=%08x D6=%08x D7=%08x\n",
		m68k_get_reg(NULL, M68K_REG_D0), m68k_get_reg(NULL, M68K_REG_D1), m68k_get_reg(NULL, M68K_REG_D2), m68k_get_reg(NULL, M68K_REG_D3),
		m68k_get_reg(NULL, M68K_REG_D4), m68k_get_reg(NULL, M68K_REG_D5), m68k_get_reg(NULL, M68K_REG_D6), m68k_get_reg(NULL, M68K_REG_D7));
	printf("A0=%08x A1=%08x A2=%08x A3=%08x A4=%08x A5=%08x A6=%08x A7=%08x PC=%08x\n",
		m68k_get_reg(NULL, M68K_REG_A0), m68k_get_reg(NULL, M68K_REG_A1), m68k_get_reg(NULL, M68K_REG_A2), m68k_get_reg(NULL, M68K_REG_A3),
		m68k_get_reg(NULL, M68K_REG_A4), m68k_get_reg(NULL, M68K_REG_A5), m68k_get_reg(NULL, M68K_REG_A6), m68k_get_reg(NULL, M68K_REG_A7),
		m68k_get_reg(NULL, M68K_REG_PPC));
}

static uint32_t game_offset(uint32_t pc)
{
	if (is_game_pc(pc)) return pc - (mode_reloc ? rom_base : 0);
	return pc;
}

static void print_last_pcs(void)
{
	printf("last PCs (game offsets when in ROM):");
	for (int i = 0; i < 16; i++)
		printf(" %05x", game_offset(last_pcs[(last_pc_idx - 16 + i) & 63]));
	printf("\n");
}

static void hostcall(int n)
{
	uint32_t a0 = m68k_get_reg(NULL, M68K_REG_A0);
	uint32_t d0 = m68k_get_reg(NULL, M68K_REG_D0);
	switch (n) {
	case 1:	/* break */
		printf("frame %ld BREAK: %s\n", frame, a0 < MEM_SIZE ? (char *)mem + a0 : "?");
		print_regs(); print_last_pcs();
		stop_request = 1;
		m68k_end_timeslice();
		break;
	case 2:	/* fatal */
		printf("frame %ld FATAL error: %08x", frame, d0);
		if (d0 < 0x80000) printf(" \"%s\"", (char *)mem + rom_base + d0);
		else if (d0 >= rom_base && d0 < rom_base + 0x80000) printf(" \"%s\"", (char *)mem + d0);
		printf("\n");
		print_regs(); print_last_pcs();
		stop_request = 1;
		m68k_end_timeslice();
		break;
	case 3:	/* sound command */
		if (verbose > 1 || ((d0 & 0xFFFF) != 3 && verbose))
			printf("frame %ld sound command %04x\n", frame, d0 & 0xFFFF);
		if ((d0 & 0xFFFF) == 3)
			pending_jsa = coin_state;
		break;
	case 4:	/* frame start */
		m68k_set_irq(0);
		script_inputs();
		break;
	case 5:	/* frame end */
		if (verbose > 2) printf("frame %ld end game_instr=%llu\n", frame, (unsigned long long)game_instr);
		frame++;
		if (usage_log) log_usage();
		if (dump_every && frame % dump_every == 0)
			dump_state();
		if (frame >= nb_frames) {
			stop_request = 1;
			m68k_end_timeslice();
		}
		break;
	case 6:	/* get JSA response */
		m68k_set_reg(M68K_REG_D0, pending_jsa < 0 ? 0xFFFFFFFF : (uint32_t)pending_jsa);
		pending_jsa = -1;
		break;
	default:
		printf("unknown hostcall %d\n", n);
	}
}

static uint8_t *load(const char *fn, long *size)
{
	FILE *f = fopen(fn, "rb");
	if (!f) { perror(fn); exit(1); }
	fseek(f, 0, SEEK_END); *size = ftell(f); fseek(f, 0, SEEK_SET);
	uint8_t *b = malloc(*size);
	if (fread(b, 1, *size, f) != (size_t)*size) { perror(fn); exit(1); }
	fclose(f);
	return b;
}

static void load_rom(const char *dir, uint32_t base)
{
	const char *names[4][2] = {{"ROM0H.20C", "ROM0L.18C"}, {"ROM1H.20E", "ROM1L.18E"}};
	char fn[512];
	for (int bank = 0; bank < 2; bank++) {
		long sh, sl;
		snprintf(fn, sizeof(fn), "%s/%s", dir, names[bank][0]);
		uint8_t *h = load(fn, &sh);
		snprintf(fn, sizeof(fn), "%s/%s", dir, names[bank][1]);
		uint8_t *l = load(fn, &sl);
		for (long i = 0; i < sh; i++) {
			mem[base + bank * 0x40000 + 2 * i] = h[i];
			mem[base + bank * 0x40000 + 2 * i + 1] = l[i];
		}
		free(h); free(l);
	}
}

static uint32_t sym(const char *symfile, const char *name)
{
	FILE *f = fopen(symfile, "r");
	char line[256];
	while (fgets(line, sizeof(line), f)) {
		unsigned v; char t; char n[200];
		if (sscanf(line, "%x %c %199s", &v, &t, n) == 3 && !strcmp(n, name)) { fclose(f); return v; }
	}
	fclose(f);
	fprintf(stderr, "symbol %s not found\n", name);
	exit(1);
}

int main(int argc, char **argv)
{
	const char *romdir = getenv("MM2_ROMDIR") ? getenv("MM2_ROMDIR") : "roms";
	const char *hostbin = "host.bin", *hostsym = "host.sym";
	int cpu = M68K_CPU_TYPE_68000;
	for (int i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "-reloc")) mode_reloc = 1;
		else if (!strcmp(argv[i], "-romzero")) { mode_reloc = 1; rom_zero = 1; }
		else if (!strcmp(argv[i], "-ident")) mode_reloc = 0;
		else if (!strcmp(argv[i], "-020")) cpu = M68K_CPU_TYPE_68020;
		else if (!strcmp(argv[i], "-frames")) nb_frames = atol(argv[++i]);
		else if (!strcmp(argv[i], "-dump")) dump_every = atoi(argv[++i]);
		else if (!strcmp(argv[i], "-dir")) dump_dir = argv[++i];
		else if (!strcmp(argv[i], "-ipf")) instr_per_frame = atol(argv[++i]);
		else if (!strcmp(argv[i], "-v")) verbose++;
		else if (!strcmp(argv[i], "-maxloops")) maxloops = atol(argv[++i]);
		else if (!strcmp(argv[i], "-stopbad")) stop_on_bad = 1;
		else if (!strcmp(argv[i], "-shadowrom")) shadow_rom = 1;
		else if (!strcmp(argv[i], "-watch")) watch_addr = strtoul(argv[++i], NULL, 16);
		else if (!strcmp(argv[i], "-usage")) usage_log = argv[++i];
		else if (!strcmp(argv[i], "-trace")) { trace_frame = atol(argv[++i]); trace_file = fopen(argv[++i], "w"); }
		else { fprintf(stderr, "unknown arg %s\n", argv[i]); return 1; }
	}
	mem = calloc(MEM_SIZE, 1);
	mapped = calloc(MEM_SIZE >> PAGE_SHIFT, 1);
	/* low memory: vectors + trampolines */
	map(0, 0x8200);
	long hsize;
	uint8_t *h = load(hostbin, &hsize);
	memcpy(mem + HOST_BASE, h, hsize);
	map(HOST_BASE, 0x20000);
	sym_harness_start = sym(hostsym, "harness_start");
	sym_harness_config = sym(hostsym, "harness_config");

	if (mode_reloc) {
		rom_base = rom_zero ? 0 : 0x00A00000;
		uint32_t b = 0x00C00000;
		for (int i = 0; i < 6; i++) { region_base[i] = b; b += 0x10000; }
		region_base[4] = 0x00C40000;
		region_base[5] = 0x00C60000;
	} else {
		rom_base = 0;
		for (int i = 0; i < 6; i++) region_base[i] = region_start[i];
	}
	map(rom_base, 0x80000);
	for (int i = 0; i < 6; i++) map(region_base[i], region_size[i]);
	load_rom(romdir, rom_base);
	if (mode_reloc && shadow_rom) {
		memcpy(mem + TRAMPO_END, mem + rom_base + TRAMPO_END, 0x80000 - TRAMPO_END);
		map(TRAMPO_END, 0x80000 - TRAMPO_END);
	}
	/* config block */
	uint32_t c = sym_harness_config;
	w16(c, rom_base >> 16); w16(c + 2, rom_base);
	for (int i = 0; i < 6; i++) { w16(c + 4 + 4 * i, region_base[i] >> 16); w16(c + 6 + 4 * i, region_base[i]); }
	/* reset vectors */
	w16(0, HOST_BASE >> 16); w16(2, 0x1000); w16(4, sym_harness_start >> 16); w16(6, sym_harness_start);
	m68k_init();
	m68k_set_cpu_type(cpu);
	m68k_pulse_reset();
	next_irq = instr_per_frame;
	/* run until the game starts (setup done when executing in ROM) */
	while (!stop_request) {
		m68k_execute(100000);
		if (frame > nb_frames + 10) break;
		/* safety: game never reached */
		static long loops = 0;
		if (++loops > maxloops) { printf("timeout SR=%04x\n", m68k_get_reg(NULL, M68K_REG_SR)); print_regs(); print_last_pcs(); break; }
	}
	if (usage_log) write_usage();
	printf("mode %s: %ld frames, %llu game instructions, %ld bad accesses (%d distinct)\n",
		mode_reloc ? "reloc" : "ident", frame, (unsigned long long)game_instr, total_bad, nbad);
	for (int i = 0; i < nbad && i < (shadow_rom ? 4096 : 60); i++)
		printf("  %c pc=%08x (game %05x) addr=%08x x%d\n", bad[i].kind, bad[i].pc, game_offset(bad[i].pc), bad[i].addr, bad[i].count);
	return 0;
}
