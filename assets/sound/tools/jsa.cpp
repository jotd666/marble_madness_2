// Atari JSA III sound board emulator (Marble Madness II): 6502 + YM2151 (Nuked-OPM) + OKI6295
// renders one sound command to a mono 16-bit wav
// usage: jsa AUD0.12C oki.bin command out.wav [seconds] [settle_seconds]
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <vector>
#include <cmath>
#include "mos6502.h"
extern "C" {
#include "opm.h"
}

static uint8_t rom[0x10000], ram[0x2000], okirom[0x40000];
static opm_t opm;
static int cpubank, latch, overall = 127, ymvol = 7, okivol = 1, pin7 = 1;
static bool m2s_full, timed_irq;
static mos6502 *cpu;
static long n_keyon, n_okiw, n_cmdread, n_ymw; static int ym_addr;

// ---------------- OKI MSM6295 ----------------
static const int oki_steps[49] = {16,17,19,21,23,25,28,31,34,37,41,45,50,55,60,66,73,80,88,97,107,118,130,143,157,173,190,209,230,253,279,307,337,371,408,449,494,544,598,658,724,796,876,963,1060,1166,1282,1411,1552};
static const int oki_idx[8] = {-1,-1,-1,-1,2,4,6,8};
static const int oki_vol[16] = {0x20,0x16,0x10,0x0b,0x08,0x06,0x04,0x03,0x02,0x01,0,0,0,0,0,0}; // /0x20
struct OkiVoice { bool on; uint32_t addr, end; int sig, step, vol; } okiv[4];
static int oki_cmd = -1;
static void oki_write(uint8_t d)
{
	if (oki_cmd >= 0) {
		uint32_t base = oki_cmd * 8;
		uint32_t start = ((okirom[base] << 16) | (okirom[base + 1] << 8) | okirom[base + 2]) & 0x3FFFF;
		uint32_t end = ((okirom[base + 3] << 16) | (okirom[base + 4] << 8) | okirom[base + 5]) & 0x3FFFF;
		for (int i = 0; i < 4; i++)
			if ((d >> (4 + i)) & 1) {
				if (!okiv[i].on && start < end) {
					okiv[i].on = true; okiv[i].addr = start * 2; okiv[i].end = end * 2 + 1;
					okiv[i].sig = 0; okiv[i].step = 0; okiv[i].vol = oki_vol[d & 15];
				}
			}
		oki_cmd = -1;
	} else if (d & 0x80) oki_cmd = d & 0x7F;
	else
		for (int i = 0; i < 4; i++) if ((d >> (3 + i)) & 1) okiv[i].on = false;
}
static uint8_t oki_status(void)
{
	uint8_t s = 0xF0;
	for (int i = 0; i < 4; i++) if (okiv[i].on) s |= 1 << i;
	return s;
}
static int oki_sample(void)
{
	int out = 0;
	for (int i = 0; i < 4; i++) {
		OkiVoice &v = okiv[i];
		if (!v.on) continue;
		int b = okirom[(v.addr >> 1) & 0x3FFFF];
		int n = (v.addr & 1) ? (b & 15) : (b >> 4);
		int ss = oki_steps[v.step];
		int diff = ss >> 3;
		if (n & 1) diff += ss >> 2;
		if (n & 2) diff += ss >> 1;
		if (n & 4) diff += ss;
		if (n & 8) diff = -diff;
		v.sig += diff;
		if (v.sig > 2047) v.sig = 2047; if (v.sig < -2048) v.sig = -2048;
		v.step += oki_idx[n & 7];
		if (v.step < 0) v.step = 0; if (v.step > 48) v.step = 48;
		out += v.sig * v.vol / 0x20;
		if (++v.addr >= v.end) v.on = false;
	}
	return out;
}

// ---------------- bus ----------------
static uint8_t bus_read(uint16_t a)
{
	if (a < 0x2000) return ram[a];
	if (a < 0x2800) return OPM_Read(&opm, 1);
	if (a < 0x2A00) {
		switch (a & 6) {
		case 0: return oki_status();
		case 2: n_cmdread++; m2s_full = false; cpu->NMI(true); return latch;
		case 4: {
			// coins, tilt, service inactive (high); test off; bit 6: input buffer full (active low)
			uint8_t v = 0x0F;
			if (!m2s_full) v |= 0x40;
			return v;
		}
		case 6: timed_irq = false; return 0xFF;
		}
	}
	if (a < 0x3000) return 0xFF;
	if (a < 0x4000) return rom[cpubank * 0x1000 + (a - 0x3000)];
	return rom[a];
}
static void bus_write(uint16_t a, uint8_t d)
{
	if (a < 0x2000) { ram[a] = d; return; }
	if (a < 0x2800) { if (!(a & 1)) ym_addr = d; else { n_ymw++; if (ym_addr == 8 && (d & 0x78)) n_keyon++; } OPM_Write(&opm, a & 1, d); return; }
	if (a < 0x2A00) {
		if ((a & 6) == 0) overall = d;
		else if ((a & 6) == 6) timed_irq = false;
		return;
	}
	if (a < 0x2C00) {
		switch (a & 6) {
		case 0: n_okiw++; oki_write(d); break;
		case 2: break;				// response to the main CPU
		case 4:
			cpubank = (d >> 6) & 3;
			pin7 = (d >> 3) & 1;
			if (!(d & 4)) { for (int i = 0; i < 4; i++) okiv[i].on = false; oki_cmd = -1; }
			OPM_SetIC(&opm, !(d & 1));
			break;
		case 6:
			ymvol = (d >> 1) & 7;
			okivol = d & 1;
			break;
		}
	}
}

static void wav_header(FILE *f, int rate, int nb)
{
	auto w32 = [&](uint32_t v) { fwrite(&v, 4, 1, f); };
	auto w16 = [&](uint16_t v) { fwrite(&v, 2, 1, f); };
	fwrite("RIFF", 1, 4, f); w32(36 + nb * 2); fwrite("WAVEfmt ", 1, 8, f);
	w32(16); w16(1); w16(1); w32(rate); w32(rate * 2); w16(2); w16(16);
	fwrite("data", 1, 4, f); w32(nb * 2);
}

int main(int argc, char **argv)
{
	if (argc < 5) { fprintf(stderr, "usage: jsa AUD0.12C oki.bin command out.raw [seconds] [settle]\n"); return 1; }
	FILE *f = fopen(argv[1], "rb"); fread(rom, 1, 0x10000, f); fclose(f);
	f = fopen(argv[2], "rb"); fread(okirom, 1, 0x40000, f); fclose(f);
	int command = strtol(argv[3], NULL, 0);
	double seconds = argc > 5 ? atof(argv[5]) : 6.0;
	double settle = argc > 6 ? atof(argv[6]) : 1.0;
	bool stop_on_silence = getenv("NOSTOP") == NULL;

	OPM_Reset(&opm, 0);
	mos6502 c(bus_read, bus_write);
	cpu = &c;
	c.NMI(true);
	c.IRQ(true);
	c.Reset();

	const double master = 3579545.0;
	const int cpu_per_ym_sample = 32;		// cpu = master/2, ym sample = master/64
	const double ym_rate = master / 64;
	uint64_t cycles = 0, next_timed = 7168, next_ym = 32;
	double oki_acc = 0; int oki_last = 0;
	std::vector<float> out;
	long total_samples = (long)((settle + seconds) * ym_rate);
	long settle_samples = (long)(settle * ym_rate);
	int32_t ymo[2] = {0, 0};
	long last_loud = -1, first_loud = -1;
	for (long s = 0; s < total_samples; s++) {
		if (s == settle_samples) {
			latch = command; m2s_full = true; c.NMI(false);
		}
		uint64_t target = (uint64_t)(s + 1) * cpu_per_ym_sample;
		while (cycles < target) {
			uint64_t before = cycles;
			c.Run(1, cycles, mos6502::INST_COUNT);
			for (uint64_t k = before; k < cycles; k++) OPM_Clock(&opm, ymo, NULL, NULL, NULL);
			if (cycles >= next_timed) { timed_irq = true; next_timed += 7168; }
			c.IRQ(!(timed_irq || OPM_ReadIRQ(&opm)));
		}
		// OKI at master/3/(pin7 ? 132 : 165)
		double oki_rate = master / 3 / (pin7 ? 132 : 165);
		oki_acc += oki_rate / ym_rate;
		while (oki_acc >= 1) { oki_last = oki_sample(); oki_acc -= 1; }
		if (s < settle_samples) continue;
		double v = (ymo[0] + ymo[1]) * 0.5 * 0.6 * ymvol / 7.0
		         + oki_last * 16.0 * 0.75 * (okivol ? 1.0 : 0.5);
		v *= overall / 127.0;
		out.push_back((float)v);
		long t = s - settle_samples;
		if (fabs(v) > 200) { last_loud = t; if (first_loud < 0) first_loud = t; }
		if (stop_on_silence && last_loud >= 0 && t - last_loud > ym_rate * 0.5) break;
		if (stop_on_silence && last_loud < 0 && t > ym_rate * 1.0) break;	// nothing after 1s
	}
	// resample to 22050 Hz, trim silence at both ends
	const int rate = 22050;
	std::vector<int16_t> res;
	long from = first_loud < 0 ? 0 : first_loud, to = last_loud < 0 ? 0 : last_loud + 1;
	for (double p = from; p < to; p += ym_rate / rate) {
		long i = (long)p; double fr = p - i;
		double v = out[i] * (1 - fr) + (i + 1 < (long)out.size() ? out[i + 1] : 0) * fr;
		if (v > 32767) v = 32767; if (v < -32768) v = -32768;
		res.push_back((int16_t)lrint(v));
	}
	f = fopen(argv[4], "wb");
	wav_header(f, rate, res.size());
	fwrite(res.data(), 2, res.size(), f);
	fclose(f);
	if (getenv("STATS")) printf("cmd reads %ld, ym writes %ld, key on %ld, oki writes %ld, ymvol %d okivol %d overall %d\n", n_cmdread, n_ymw, n_keyon, n_okiw, ymvol, okivol, overall);
	printf("command 0x%02x: %.2f s%s pc %04x\n", command, res.size() / (double)rate,
	       (last_loud >= 0 && stop_on_silence && (double)(out.size()) >= seconds * ym_rate - 2) ? " (cut)" : "", c.GetPC());
	return 0;
}
