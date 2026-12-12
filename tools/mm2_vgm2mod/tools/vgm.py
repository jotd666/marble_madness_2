"""minimal VGM parser (YM2151 + OKIM6295)"""
import gzip, struct

class VGM:
    def __init__(self, fn):
        d = open(fn, "rb").read()
        if d[:2] == b"\x1f\x8b":
            d = gzip.decompress(d)
        assert d[:4] == b"Vgm "
        self.d = d
        self.version = struct.unpack_from("<I", d, 8)[0]
        self.total = struct.unpack_from("<I", d, 0x18)[0]
        lo = struct.unpack_from("<I", d, 0x1C)[0]
        self.loop_offset = lo + 0x1C if lo else 0
        self.loop_samples = struct.unpack_from("<I", d, 0x20)[0]
        off = struct.unpack_from("<I", d, 0x34)[0]
        self.data_start = 0x34 + off if off else 0x40
        self.ym2151_clock = struct.unpack_from("<I", d, 0x30)[0]
        self.oki_clock = struct.unpack_from("<I", d, 0x98)[0] if self.data_start > 0x98 else 0
        self.oki_flags = d[0x9C] if self.data_start > 0x9C else 0
        self.events = []        # (sample_time, chip, reg, val)
        self.oki_rom = bytearray()
        self.loop_time = None
        self._parse()

    def _parse(self):
        d = self.d; p = self.data_start; t = 0
        while p < len(d):
            if p == self.loop_offset:
                self.loop_time = t
            c = d[p]
            if c == 0x54:
                self.events.append((t, "opm", d[p + 1], d[p + 2])); p += 3
            elif c == 0xB8:
                self.events.append((t, "oki", d[p + 1], d[p + 2])); p += 3
            elif c == 0x61:
                t += struct.unpack_from("<H", d, p + 1)[0]; p += 3
            elif c == 0x62:
                t += 735; p += 1
            elif c == 0x63:
                t += 882; p += 1
            elif 0x70 <= c <= 0x7F:
                t += (c & 15) + 1; p += 1
            elif c == 0x66:
                break
            elif c == 0x67:
                typ = d[p + 2]; size = struct.unpack_from("<I", d, p + 3)[0]
                blk = d[p + 7:p + 7 + size]
                if typ == 0x8B:     # OKIM6295 ROM
                    romsize, start = struct.unpack_from("<II", blk, 0)
                    data = blk[8:]
                    if len(self.oki_rom) < romsize:
                        self.oki_rom += bytes(romsize - len(self.oki_rom))
                    self.oki_rom[start:start + len(data)] = data
                p += 7 + size
            elif 0x30 <= c <= 0x3F: p += 2
            elif 0x40 <= c <= 0x4E or 0x50 <= c <= 0x5F or 0xA0 <= c <= 0xBF: p += 3
            elif 0xC0 <= c <= 0xDF: p += 4
            elif 0xE0 <= c <= 0xFF: p += 5
            else:
                raise ValueError("cmd %02x at %x" % (c, p))
        self.end_time = t
