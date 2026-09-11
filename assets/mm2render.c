/* ---------------------------------------------------------------------------
 * mm2render.c -- render a Marble Madness II (prototype) screen from a MAME
 *                RAM dump of $7C0000..$7FBFFF plus MAME gfx-viewer sheets.
 *
 * Hardware: Atari "VAD" video controller + Atari motion-object (MO) chip.
 * MAME reference: src/mame/atari/marblmd2.cpp, atarivad.cpp, atarimo.cpp
 *
 * Build:   cc -O2 -o mm2render mm2render.c        (no external libraries)
 * Run:     ./mm2render [datadir] [-o out.png] [-s scale] [-v]
 *
 * Expected files in datadir:
 *   marble2_memory_7c0000                                  (245760 bytes)
 *   gfx dev 0 set 0 tiles 8x8 colors 1 pal 00.png          (playfield, 8bpp)
 *   gfx dev 0 set 1 tiles 8x8 colors 16 pal 00..0F.png     (sprites, 4bpp)
 *   palette0 colors_256.txt                                (sheet palette)
 *
 * ---------------------------------------------------------------------------
 * MEMORY MAP (from marblmd2.cpp)
 *
 *   7C0000-7C03FF  palette RAM, 256 entries, byte-wide in the HIGH byte of
 *                  each word (umask16(0xff00)), IRGB_1555 format
 *   7CFFC0-7CFFFF  VAD control registers (32 words)
 *   7D8000-7D9FFF  playfield RAM, 64x64 tiles, TILEMAP_SCAN_COLS
 *   7DA000-7DBEFF  motion-object RAM, 4 words per entry, linked list
 *   7DBF00-7DBF7F  EOF register copy (DMA'd into the VAD regs each frame)
 *   7DBF80-7DBFFF  SLIP RAM, 64 words, one per 8-scanline band
 *
 * PIXEL PIPELINE (marblmd2_state::screen_update)
 *
 *   playfield -> tempbitmap (8bpp pens 0x00..0xFF; bit 7 = priority)
 *   final     = tempbitmap & 0x7F                     (so PF uses pens 0..7F)
 *   then for every MO pixel:
 *       if (pf & 0x80) { if (mo & 0x80) out = mo; }   (PF over MO)
 *       else             out = mo | 0x80;             (MO over PF)
 *   MOs therefore always land in palette entries 0x80..0xFF.
 * ------------------------------------------------------------------------- */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned char  u8;
typedef unsigned short u16;
typedef unsigned int   u32;

static void die(const char *msg) { fprintf(stderr, "error: %s\n", msg); exit(1); }

/* ==========================================================================
 * 1. Minimal inflate (RFC 1951) -- enough for PNG IDAT streams
 * ========================================================================== */

typedef struct { const u8 *d; size_t n, pos; u32 bitbuf; int bitcnt; } BitIn;

static int bits(BitIn *s, int need)
{
    u32 val = s->bitbuf;
    while (s->bitcnt < need) {
        if (s->pos >= s->n) die("inflate: out of input");
        val |= (u32)s->d[s->pos++] << s->bitcnt;
        s->bitcnt += 8;
    }
    s->bitbuf = val >> need;
    s->bitcnt -= need;
    return (int)(val & ((1u << need) - 1));
}

typedef struct { short count[16]; short symbol[288]; } Huff;

static void huff_build(Huff *h, const short *length, int n)
{
    int i, left, offs[16];
    for (i = 0; i < 16; i++) h->count[i] = 0;
    for (i = 0; i < n; i++) h->count[length[i]]++;
    if (h->count[0] == n) return;
    left = 1;
    for (i = 1; i < 16; i++) { left <<= 1; left -= h->count[i]; if (left < 0) die("inflate: bad code lengths"); }
    offs[1] = 0;
    for (i = 1; i < 15; i++) offs[i + 1] = offs[i] + h->count[i];
    for (i = 0; i < n; i++) if (length[i]) h->symbol[offs[length[i]]++] = (short)i;
}

static int huff_decode(BitIn *s, const Huff *h)
{
    int code = 0, first = 0, index = 0, len, c;
    for (len = 1; len < 16; len++) {
        code |= bits(s, 1);
        c = h->count[len];
        if (code - c < first) return h->symbol[index + (code - first)];
        index += c; first += c; first <<= 1; code <<= 1;
    }
    die("inflate: bad symbol");
    return -1;
}

typedef struct { u8 *buf; size_t len, cap; } Out;

static void out_byte(Out *o, u8 b)
{
    if (o->len == o->cap) {
        o->cap = o->cap ? o->cap * 2 : 65536;
        o->buf = (u8 *)realloc(o->buf, o->cap);
        if (!o->buf) die("out of memory");
    }
    o->buf[o->len++] = b;
}

static const short LBASE[29] = {3,4,5,6,7,8,9,10,11,13,15,17,19,23,27,31,35,43,51,59,67,83,99,115,131,163,195,227,258};
static const short LEXT [29] = {0,0,0,0,0,0,0,0,1,1,1,1,2,2,2,2,3,3,3,3,4,4,4,4,5,5,5,5,0};
static const short DBASE[30] = {1,2,3,4,5,7,9,13,17,25,33,49,65,97,129,193,257,385,513,769,1025,1537,2049,3073,4097,6145,8193,12289,16385,24577};
static const short DEXT [30] = {0,0,0,0,1,1,2,2,3,3,4,4,5,5,6,6,7,7,8,8,9,9,10,10,11,11,12,12,13,13};

static void inflate_block(BitIn *s, Out *o, const Huff *lc, const Huff *dc)
{
    for (;;) {
        int sym = huff_decode(s, lc);
        if (sym < 256) { out_byte(o, (u8)sym); continue; }
        if (sym == 256) return;
        sym -= 257;
        if (sym >= 29) die("inflate: bad length code");
        {
            int len  = LBASE[sym] + bits(s, LEXT[sym]);
            int dsym = huff_decode(s, dc);
            size_t dist, i;
            if (dsym >= 30) die("inflate: bad distance code");
            dist = (size_t)(DBASE[dsym] + bits(s, DEXT[dsym]));
            if (dist > o->len) die("inflate: distance too far");
            for (i = 0; i < (size_t)len; i++) out_byte(o, o->buf[o->len - dist]);
        }
    }
}

static u8 *inflate(const u8 *src, size_t n, size_t *outlen)
{
    BitIn s; Out o; Huff fixlit, fixdist;
    short lengths[320];
    int i, last;

    /* skip the 2-byte zlib header */
    if (n < 2) die("inflate: short stream");
    s.d = src; s.n = n; s.pos = 2; s.bitbuf = 0; s.bitcnt = 0;
    o.buf = NULL; o.len = 0; o.cap = 0;

    for (i = 0;   i < 144; i++) lengths[i] = 8;
    for (     ;   i < 256; i++) lengths[i] = 9;
    for (     ;   i < 280; i++) lengths[i] = 7;
    for (     ;   i < 288; i++) lengths[i] = 8;
    huff_build(&fixlit, lengths, 288);
    for (i = 0; i < 30; i++) lengths[i] = 5;
    huff_build(&fixdist, lengths, 30);

    do {
        int type;
        last = bits(&s, 1);
        type = bits(&s, 2);
        if (type == 0) {                                  /* stored */
            unsigned len;
            s.bitbuf = 0; s.bitcnt = 0;
            if (s.pos + 4 > s.n) die("inflate: short stored block");
            len = s.d[s.pos] | (s.d[s.pos + 1] << 8);
            s.pos += 4;
            while (len--) { if (s.pos >= s.n) die("inflate: short stored data"); out_byte(&o, s.d[s.pos++]); }
        } else if (type == 1) {                           /* fixed huffman */
            inflate_block(&s, &o, &fixlit, &fixdist);
        } else if (type == 2) {                           /* dynamic huffman */
            static const short ORD[19] = {16,17,18,0,8,7,9,6,10,5,11,4,12,3,13,2,14,1,15};
            int nlen = bits(&s, 5) + 257, ndist = bits(&s, 5) + 1, ncode = bits(&s, 4) + 4;
            Huff lencode, lit, dist;
            short cl[19];
            int idx = 0;
            for (i = 0; i < 19; i++) cl[i] = 0;
            for (i = 0; i < ncode; i++) cl[ORD[i]] = (short)bits(&s, 3);
            huff_build(&lencode, cl, 19);
            while (idx < nlen + ndist) {
                int sym = huff_decode(&s, &lencode), len, rep;
                if (sym < 16) { lengths[idx++] = (short)sym; continue; }
                if (sym == 16) { if (!idx) die("inflate: no prev length"); len = lengths[idx - 1]; rep = 3 + bits(&s, 2); }
                else if (sym == 17) { len = 0; rep = 3 + bits(&s, 3); }
                else { len = 0; rep = 11 + bits(&s, 7); }
                while (rep--) { if (idx >= nlen + ndist) die("inflate: too many lengths"); lengths[idx++] = (short)len; }
            }
            huff_build(&lit, lengths, nlen);
            huff_build(&dist, lengths + nlen, ndist);
            inflate_block(&s, &o, &lit, &dist);
        } else die("inflate: bad block type");
    } while (!last);

    *outlen = o.len;
    return o.buf;
}

/* ==========================================================================
 * 2. PNG load (8-bit, non-interlaced) and PNG save (RGB8)
 * ========================================================================== */

static u32 be32(const u8 *p) { return ((u32)p[0] << 24) | (p[1] << 16) | (p[2] << 8) | p[3]; }

static u8 *png_load(const char *path, int *wOut, int *hOut)
{
    FILE *f = fopen(path, "rb");
    u8 *file, *idat = NULL, *raw, *img;
    long sz;
    size_t idatlen = 0, rawlen, p;
    int w, h, depth, ctype, interlace, chans, bpp, stride, y, x;
    u8 *plte = NULL; size_t pltelen = 0;

    if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(1); }
    fseek(f, 0, SEEK_END); sz = ftell(f); fseek(f, 0, SEEK_SET);
    file = (u8 *)malloc(sz);
    if (!file || fread(file, 1, sz, f) != (size_t)sz) die("png: read failed");
    fclose(f);
    if (sz < 8 || memcmp(file, "\x89PNG\r\n\x1a\n", 8)) die("png: bad signature");

    w = h = depth = ctype = interlace = 0;
    p = 8;
    while (p + 8 <= (size_t)sz) {
        u32 len = be32(file + p);
        const char *typ = (const char *)file + p + 4;
        const u8 *data = file + p + 8;
        if (!memcmp(typ, "IHDR", 4)) {
            w = (int)be32(data); h = (int)be32(data + 4);
            depth = data[8]; ctype = data[9]; interlace = data[12];
        } else if (!memcmp(typ, "PLTE", 4)) {
            plte = (u8 *)data; pltelen = len;
        } else if (!memcmp(typ, "IDAT", 4)) {
            idat = (u8 *)realloc(idat, idatlen + len);
            memcpy(idat + idatlen, data, len);
            idatlen += len;
        } else if (!memcmp(typ, "IEND", 4)) break;
        p += 12 + len;
    }
    if (depth != 8) die("png: only 8-bit depth supported");
    if (interlace) die("png: interlaced images not supported");
    chans = (ctype == 0) ? 1 : (ctype == 2) ? 3 : (ctype == 3) ? 1 : (ctype == 4) ? 2 : (ctype == 6) ? 4 : 0;
    if (!chans) die("png: unsupported colour type");

    raw = inflate(idat, idatlen, &rawlen);
    free(idat);
    bpp = chans;
    stride = w * bpp;
    if (rawlen < (size_t)(h * (stride + 1))) die("png: truncated image data");

    /* un-filter in place into a contiguous buffer */
    img = (u8 *)malloc((size_t)h * stride);
    if (!img) die("out of memory");
    for (y = 0; y < h; y++) {
        const u8 *src = raw + (size_t)y * (stride + 1);
        int filt = src[0];
        u8 *cur = img + (size_t)y * stride;
        const u8 *prv = y ? img + (size_t)(y - 1) * stride : NULL;
        src++;
        for (x = 0; x < stride; x++) {
            int a = (x >= bpp) ? cur[x - bpp] : 0;
            int b = prv ? prv[x] : 0;
            int c = (prv && x >= bpp) ? prv[x - bpp] : 0;
            int v = src[x];
            switch (filt) {
                case 0: break;
                case 1: v += a; break;
                case 2: v += b; break;
                case 3: v += (a + b) >> 1; break;
                case 4: {
                    int pa = b - c, pb = a - c, pc = a + b - 2 * c;
                    pa = pa < 0 ? -pa : pa; pb = pb < 0 ? -pb : pb; pc = pc < 0 ? -pc : pc;
                    v += (pa <= pb && pa <= pc) ? a : (pb <= pc) ? b : c;
                    break;
                }
                default: die("png: bad filter type");
            }
            cur[x] = (u8)v;
        }
    }
    free(raw);

    /* expand to RGB */
    {
        u8 *rgb = (u8 *)malloc((size_t)w * h * 3);
        if (!rgb) die("out of memory");
        for (y = 0; y < h; y++) for (x = 0; x < w; x++) {
            const u8 *s = img + ((size_t)y * w + x) * bpp;
            u8 *d = rgb + ((size_t)y * w + x) * 3;
            if (ctype == 2 || ctype == 6) { d[0] = s[0]; d[1] = s[1]; d[2] = s[2]; }
            else if (ctype == 0 || ctype == 4) { d[0] = d[1] = d[2] = s[0]; }
            else { size_t i = (size_t)s[0] * 3;
                   if (i + 2 >= pltelen) die("png: palette index out of range");
                   d[0] = plte[i]; d[1] = plte[i + 1]; d[2] = plte[i + 2]; }
        }
        free(img); free(file);
        *wOut = w; *hOut = h;
        return rgb;
    }
}

static u32 crc_table[256];
static void crc_init(void)
{
    u32 c; int n, k;
    for (n = 0; n < 256; n++) {
        c = (u32)n;
        for (k = 0; k < 8; k++) c = (c & 1) ? 0xedb88320u ^ (c >> 1) : c >> 1;
        crc_table[n] = c;
    }
}
static u32 crc32b(const u8 *buf, size_t len, u32 c)
{
    size_t i;
    for (i = 0; i < len; i++) c = crc_table[(c ^ buf[i]) & 0xff] ^ (c >> 8);
    return c;
}

static void put32(FILE *f, u32 v) { fputc(v >> 24, f); fputc(v >> 16, f); fputc(v >> 8, f); fputc(v, f); }

static void png_chunk(FILE *f, const char *typ, const u8 *data, size_t len)
{
    u32 c;
    put32(f, (u32)len);
    fwrite(typ, 1, 4, f);
    if (len) fwrite(data, 1, len, f);
    c = crc32b((const u8 *)typ, 4, 0xffffffffu);
    c = crc32b(data, len, c);
    put32(f, c ^ 0xffffffffu);
}

/* writes a zlib stream made of stored (uncompressed) deflate blocks */
static void png_save(const char *path, const u8 *rgb, int w, int h)
{
    FILE *f = fopen(path, "wb");
    u8 ihdr[13];
    u8 *raw, *z;
    size_t rawlen, zlen, p, q;
    u32 a = 1, b = 0;
    int y, x;

    if (!f) { fprintf(stderr, "cannot write %s\n", path); exit(1); }
    fwrite("\x89PNG\r\n\x1a\n", 1, 8, f);
    ihdr[0] = w >> 24; ihdr[1] = w >> 16; ihdr[2] = w >> 8; ihdr[3] = (u8)w;
    ihdr[4] = h >> 24; ihdr[5] = h >> 16; ihdr[6] = h >> 8; ihdr[7] = (u8)h;
    ihdr[8] = 8; ihdr[9] = 2; ihdr[10] = 0; ihdr[11] = 0; ihdr[12] = 0;
    png_chunk(f, "IHDR", ihdr, 13);

    rawlen = (size_t)h * (w * 3 + 1);
    raw = (u8 *)malloc(rawlen);
    if (!raw) die("out of memory");
    for (y = 0; y < h; y++) {
        raw[(size_t)y * (w * 3 + 1)] = 0;
        for (x = 0; x < w * 3; x++) raw[(size_t)y * (w * 3 + 1) + 1 + x] = rgb[(size_t)y * w * 3 + x];
    }
    for (p = 0; p < rawlen; p++) { a = (a + raw[p]) % 65521; b = (b + a) % 65521; }

    zlen = 2 + ((rawlen + 65534) / 65535) * 5 + rawlen + 4;
    z = (u8 *)malloc(zlen);
    if (!z) die("out of memory");
    q = 0; z[q++] = 0x78; z[q++] = 0x01;
    for (p = 0; p < rawlen; ) {
        size_t n = rawlen - p > 65535 ? 65535 : rawlen - p;
        z[q++] = (p + n >= rawlen) ? 1 : 0;
        z[q++] = n & 0xff; z[q++] = (n >> 8) & 0xff;
        z[q++] = (~n) & 0xff; z[q++] = ((~n) >> 8) & 0xff;
        memcpy(z + q, raw + p, n); q += n; p += n;
    }
    z[q++] = (b >> 8) & 0xff; z[q++] = b & 0xff;
    z[q++] = (a >> 8) & 0xff; z[q++] = a & 0xff;
    png_chunk(f, "IDAT", z, q);
    png_chunk(f, "IEND", NULL, 0);
    fclose(f);
    free(raw); free(z);
}

/* ==========================================================================
 * 3. Marble Madness II video decode
 * ========================================================================== */

#define MEM_BASE   0x7c0000u
#define SCR_W      336             /* screen.set_raw(..., 456, 0, 336, 262, 0, 240) */
#define SCR_H      240
#define BMP_W      456             /* full screen bitmap the MO chip renders into  */
#define BMP_H      262
#define PF_XOFFSET 4               /* m_vad->set_xoffsets(4, 4)                    */
#define SHEET      1024            /* gfx sheets are 128x128 tiles of 8x8          */
#define NTILES     16384

static u8 *mem; static long memlen;
static int rd16(u32 addr)
{
    long o = (long)(addr - MEM_BASE);
    if (o < 0 || o + 1 >= memlen) die("address outside the RAM dump");
    return (mem[o] << 8) | mem[o + 1];
}

/* IRGB_1555 -> RGB888, exactly as MAME's palette_device decodes it */
static int pal6(int v) { return ((v << 2) | (v >> 4)) & 0xff; }
static void decode_palette(u8 pal[256][3])
{
    int i;
    for (i = 0; i < 256; i++) {
        int raw = (mem[i * 4] << 8) | mem[i * 4 + 2];   /* byte-wide in the high byte */
        int I = (raw >> 15) & 1;
        pal[i][0] = (u8)pal6(((raw >> 9) & 0x3e) | I);
        pal[i][1] = (u8)pal6(((raw >> 4) & 0x3e) | I);
        pal[i][2] = (u8)pal6(((raw << 1) & 0x3e) | I);
    }
}

/* 18-bit RGB key: the hardware only has 6 bits per gun, so >>2 is lossless */
#define CKEY(r, g, b) ((((r) >> 2) << 12) | (((g) >> 2) << 6) | ((b) >> 2))
#define CTAB_N (1 << 18)

int main(int argc, char **argv)
{
    const char *dir = ".", *outfile = "mm2_screen.png";
    int scale = 1, verbose = 0;
    char path[1024];
    u8 rampal[256][3], shpal[256][3];
    int have_shpal = 0;
    short *ctab;                       /* colour -> lowest matching palette index */
    u8  *pfidx;                        /* 1024x1024 playfield pen indices (8bpp)  */
    u8  *moidx;                        /* 1024x1024 sprite pen indices (4bpp)     */
    u16 *cand;                         /* per-pixel candidate mask while decoding */
    u8  *pfmap;                        /* 512x512 assembled playfield             */
    u16 *mob;                          /* BMP_W x BMP_H motion-object bitmap      */
    u8  *out;
    int ctl[32], param[16];
    int mo_xscroll, mo_yscroll, pf_scrollx, pf_scrolly;
    int i, x, y, k, col, row, band;

    for (i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-o") && i + 1 < argc) outfile = argv[++i];
        else if (!strcmp(argv[i], "-s") && i + 1 < argc) scale = atoi(argv[++i]);
        else if (!strcmp(argv[i], "-v")) verbose = 1;
        else if (argv[i][0] != '-') dir = argv[i];
        else { fprintf(stderr, "usage: %s [datadir] [-o out.png] [-s scale] [-v]\n", argv[0]); return 1; }
    }
    if (scale < 1) scale = 1;
    crc_init();

    /* ---- RAM dump ---- */
    snprintf(path, sizeof path, "%s/marble2_memory_7c0000", dir);
    {
        FILE *f = fopen(path, "rb");
        if (!f) { fprintf(stderr, "cannot open %s\n", path); return 1; }
        fseek(f, 0, SEEK_END); memlen = ftell(f); fseek(f, 0, SEEK_SET);
        mem = (u8 *)malloc(memlen);
        if (!mem || fread(mem, 1, memlen, f) != (size_t)memlen) die("cannot read the RAM dump");
        fclose(f);
    }
    decode_palette(rampal);

    /* ---- palette that MAME used to render the gfx sheets ----
     * Entries 0x38..0x3F are colour-cycled by the game, so the sheet palette
     * and the RAM palette can differ by a few animation steps.  The sheets
     * must be un-mapped with the palette they were drawn with; the finished
     * screen is then painted with the palette that is actually in RAM.      */
    snprintf(path, sizeof path, "%s/palette0 colors_256.txt", dir);
    {
        FILE *f = fopen(path, "r");
        if (f) {
            char line[256];
            int n = 0, r, g, b;
            while (n < 256 && fgets(line, sizeof line, f)) {
                char *p = line;
                while (*p == ' ' || *p == '\t' || (u8)*p >= 0x80) p++;   /* skip BOM/space */
                if (*p == '#' || *p == '\n' || *p == '\r' || !*p) continue;
                if (sscanf(p, "%d,%d,%d", &r, &g, &b) == 3) {
                    shpal[n][0] = (u8)r; shpal[n][1] = (u8)g; shpal[n][2] = (u8)b; n++;
                }
            }
            fclose(f);
            if (n == 256) have_shpal = 1;
        }
        if (!have_shpal) {
            fprintf(stderr, "note: %s not usable, falling back to the RAM palette\n", path);
            memcpy(shpal, rampal, sizeof shpal);
        }
    }

    /* ---- playfield gfx: 8bpp, one colour set, so sheet colour = palette[pen].
     * The palette has duplicate colours, so a sheet colour can map to several
     * pens.  We take the lowest matching pen; that is right for every colour
     * that occurs in this frame (verified against the frame's tile set).     */
    ctab = (short *)malloc(CTAB_N * sizeof *ctab);
    if (!ctab) die("out of memory");
    for (i = 0; i < CTAB_N; i++) ctab[i] = -1;
    for (i = 255; i >= 0; i--) ctab[CKEY(shpal[i][0], shpal[i][1], shpal[i][2])] = (short)i;

    snprintf(path, sizeof path, "%s/gfx dev 0 set 0 tiles 8x8 colors 1 pal 00.png", dir);
    {
        int w, h;
        u8 *rgb = png_load(path, &w, &h);
        if (w != SHEET || h != SHEET) die("playfield sheet must be 1024x1024");
        pfidx = (u8 *)malloc((size_t)SHEET * SHEET);
        if (!pfidx) die("out of memory");
        for (i = 0; i < SHEET * SHEET; i++) {
            short v = ctab[CKEY(rgb[i * 3], rgb[i * 3 + 1], rgb[i * 3 + 2])];
            if (v < 0) die("playfield sheet contains a colour that is not in the palette");
            pfidx[i] = (u8)v;
        }
        free(rgb);
    }

    /* ---- sprite gfx: 4bpp.  Sheet "pal NN" paints pen p with palette
     * entry NN*16+p, so the 16 sheets together give every pen a unique
     * 16-colour signature.  Intersecting the candidates per sheet recovers
     * the pen exactly -- including pen 0, which is the transparent one.     */
    cand = (u16 *)malloc((size_t)SHEET * SHEET * sizeof *cand);
    if (!cand) die("out of memory");
    for (i = 0; i < SHEET * SHEET; i++) cand[i] = 0xffff;
    for (k = 0; k < 16; k++) {
        int w, h;
        u16 *mask = (u16 *)calloc(CTAB_N, sizeof *mask);
        u8 *rgb;
        int p;
        if (!mask) die("out of memory");
        for (p = 0; p < 16; p++) {
            const u8 *c = shpal[k * 16 + p];
            mask[CKEY(c[0], c[1], c[2])] |= (u16)(1 << p);
        }
        snprintf(path, sizeof path, "%s/gfx dev 0 set 1 tiles 8x8 colors 16 pal %02X.png", dir, k);
        rgb = png_load(path, &w, &h);
        if (w != SHEET || h != SHEET) die("sprite sheet must be 1024x1024");
        for (i = 0; i < SHEET * SHEET; i++)
            cand[i] &= mask[CKEY(rgb[i * 3], rgb[i * 3 + 1], rgb[i * 3 + 2])];
        free(rgb); free(mask);
    }
    moidx = (u8 *)malloc((size_t)SHEET * SHEET);
    if (!moidx) die("out of memory");
    for (i = 0; i < SHEET * SHEET; i++) {
        int p;
        if (!cand[i]) die("sprite sheets disagree -- wrong palette file?");
        for (p = 0; !(cand[i] & (1 << p)); p++) ;
        moidx[i] = (u8)p;
    }
    free(cand);
    free(ctab);

    /* ---- VAD control registers ----
     * Registers 0x10..0x1B are "indexed parameters": the low nibble selects
     * which scroll register to load, bits 7..15 carry the 9-bit value.      */
    for (i = 0; i < 32; i++) ctl[i] = rd16(0x7cffc0 + i * 2);
    for (i = 0; i < 16; i++) param[i] = 0;
    for (i = 0x10; i < 0x1c; i++) param[ctl[i] & 15] = (ctl[i] >> 7) & 0x1ff;
    mo_xscroll = param[9];
    mo_yscroll = param[13];
    pf_scrollx = (param[11] + (param[10] & 7) + PF_XOFFSET) & 511;   /* pf0 + pf1 fine + offset */
    pf_scrolly = param[15] & 511;

    if (verbose) {
        printf("VAD  latch(0x0a)=%04X  linescroll=%s  autostore=%s\n",
               ctl[0x0a], (ctl[0x0a] & 0x2000) ? "on" : "off", (ctl[0x0a] & 0x80) ? "on" : "off");
        printf("playfield scroll x=%d y=%d   MO scroll x=%d y=%d\n",
               pf_scrollx, pf_scrolly, mo_xscroll, mo_yscroll);
        if (ctl[0x0a] & 0x2000)
            printf("warning: per-row linescroll is enabled; this renderer only does whole-screen scroll\n");
    }

    /* ---- playfield: 64x64 tiles, TILEMAP_SCAN_COLS (index = col*64 + row) ---- */
    pfmap = (u8 *)malloc(512 * 512);
    if (!pfmap) die("out of memory");
    for (col = 0; col < 64; col++) for (row = 0; row < 64; row++) {
        int data  = rd16(0x7d8000 + (col * 64 + row) * 2);
        int code  = data & 0x3fff;                       /* 16384 tiles      */
        int flipx = (data >> 15) & 1;                    /* TILE_FLIPX       */
        const u8 *src = pfidx + (size_t)(code / 128) * 8 * SHEET + (code % 128) * 8;
        for (y = 0; y < 8; y++) for (x = 0; x < 8; x++)
            pfmap[(row * 8 + y) * 512 + col * 8 + x] = src[(size_t)y * SHEET + (flipx ? 7 - x : x)];
    }

    /* ---- motion objects ----
     * One linked list per 8-scanline band, head taken from SLIP RAM.  Each
     * object is 4 words:
     *   w0: 0x03FF link            w1: 0x7FFF code, 0x8000 hflip
     *   w2: 0x000F colour, 0x0070 priority, 0xFF80 xpos
     *   w3: 0x0007 height-1, 0x0070 width-1, 0xFF80 ypos
     * Objects are clipped to their band, so an object only shows up in the
     * bands whose list mentions it.                                         */
    mob = (u16 *)malloc((size_t)BMP_W * BMP_H * sizeof *mob);
    if (!mob) die("out of memory");
    for (i = 0; i < BMP_W * BMP_H; i++) mob[i] = 0xffff;

    for (band = 0; band * 8 < SCR_H; band++) {
        int y0 = band * 8, y1 = y0 + 7;
        int slip = rd16(0x7dbf80 + ((((y0 + mo_yscroll) >> 3) & 0x3f) * 2));
        int link = slip & 0x3ff;
        u8 visited[1024];
        int nobj = 0;
        if (y1 >= SCR_H) y1 = SCR_H - 1;
        memset(visited, 0, sizeof visited);

        while (!visited[link]) {
            u32 ea = 0x7da000 + (u32)link * 8;
            int w0 = rd16(ea), w1 = rd16(ea + 2), w2 = rd16(ea + 4), w3 = rd16(ea + 6);
            int code   = w1 & 0x7fff;
            int color  = w2 & 0x000f;
            int hflip  = (w1 >> 15) & 1;
            int width  = ((w3 & 0x0070) >> 4) + 1;
            int height = (w3 & 0x0007) + 1;
            int xpos   = (w2 & 0xff80) >> 7;
            int ypos   = -((w3 & 0xff80) >> 7);
            int xadv   = 8;
            int tx, ty;

            visited[link] = 1;
            nobj++;

            xpos -= mo_xscroll;
            ypos -= mo_yscroll;
            ypos -= height * 8;                 /* the MO chip anchors at the bottom */
            xpos &= 0x1ff; ypos &= 0x1ff;
            if (xpos >= BMP_W) xpos -= 0x200;
            if (ypos >= BMP_H) ypos -= 0x200;
            if (hflip) { xpos += (width - 1) * 8; xadv = -8; }

            for (ty = 0; ty < height; ty++) for (tx = 0; tx < width; tx++) {
                int c  = (code + ty * width + tx) & 0x3fff;   /* row-major within the object */
                int sx = xpos + tx * xadv, sy = ypos + ty * 8;
                const u8 *src = moidx + (size_t)(c / 128) * 8 * SHEET + (c % 128) * 8;
                for (y = 0; y < 8; y++) {
                    int py = sy + y;
                    if (py < y0 || py > y1) continue;
                    for (x = 0; x < 8; x++) {
                        int px = sx + x;
                        int pen = src[(size_t)y * SHEET + (hflip ? 7 - x : x)];
                        if (px < 0 || px >= BMP_W) continue;
                        if (pen == 0) continue;                       /* transparent pen */
                        mob[py * BMP_W + px] = (u16)(color * 16 + pen);
                    }
                }
            }
            link = w0 & 0x3ff;
        }
        if (verbose) printf("band %2d  y %3d-%3d  slip=%04X  objects=%d\n", band, y0, y1, slip, nobj);
    }

    /* ---- composite exactly as marblmd2_state::screen_update does ---- */
    out = (u8 *)malloc((size_t)SCR_W * SCR_H * 3 * scale * scale);
    if (!out) die("out of memory");
    for (y = 0; y < SCR_H; y++) for (x = 0; x < SCR_W; x++) {
        int pf  = pfmap[(((y - pf_scrolly) & 511) * 512) + ((x - pf_scrollx) & 511)];
        int mo  = mob[y * BMP_W + x];
        int pen = pf & 0x7f;
        int sy, sx;
        if (mo != 0xffff) {
            if (pf & 0x80) { if (mo & 0x80) pen = mo; }   /* playfield has priority */
            else pen = mo | 0x80;                         /* sprite over playfield  */
        }
        for (sy = 0; sy < scale; sy++) for (sx = 0; sx < scale; sx++) {
            u8 *d = out + (((size_t)y * scale + sy) * SCR_W * scale + x * scale + sx) * 3;
            d[0] = rampal[pen & 0xff][0]; d[1] = rampal[pen & 0xff][1]; d[2] = rampal[pen & 0xff][2];
        }
    }
    png_save(outfile, out, SCR_W * scale, SCR_H * scale);
    printf("wrote %s (%dx%d)\n", outfile, SCR_W * scale, SCR_H * scale);

    free(out); free(mob); free(pfmap); free(pfidx); free(moidx); free(mem);
    return 0;
}
