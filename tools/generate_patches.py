"""
Marble Madness II: generates relocation tables & patch list for the
original 68000 program ROM from the IRA disassembly (marble_madness_2.s)

outputs (in src):
- marble_madness_2_relocs.68k: rom_relocs (offsets of 32-bit ROM addresses),
  ram_relocs (offsets of 32-bit hardware/RAM addresses), short_jump_targets
  (targets of JSR/JMP xxxx.W that get a trampoline in low memory)
- patchlist.68k: patchlist (PL_xxx macros, same format as Bad Dudes)
- reloc_report.txt: values that could be addresses but are NOT relocated
  (raw ROM-range immediates...) to review manually

The ROM is NOT rebuilt from the source: the original ROM files are loaded,
relocated & patched at runtime (like Bad Dudes).

usage: generate_patches.py [path to marble_madness_2.s]
"""
import os, re, sys, pathlib, collections

this_dir = pathlib.Path(os.path.abspath(__file__)).parent
src_dir = this_dir / os.pardir / "src"

asmfile = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MM2_ASM", str(this_dir / os.pardir / "src" / "marble_madness_2.s"))

ROM_END = 0x80000

# hardware & RAM areas, relocated at runtime. Each one is an independent
# block on the target machine (see osd_ram_regions in marble_madness_2.68k)
# name, start, end (exclusive)
RAM_REGIONS = [
    ("io",       0x600000, 0x602000),   # inputs, JSA, latch, EEPROM (shadow RAM)
    ("watchdog", 0x607000, 0x607002),
    ("palette",  0x7C0000, 0x7C0400),
    ("vadctl",   0x7CFFC0, 0x7D0000),
    ("vram",     0x7D0000, 0x7DC000),   # misc RAM, playfield, MO, EOF, SLIP
    ("ram",      0x7F8000, 0x7FC000),   # work RAM (stack at the end)
]

def ram_region(v):
    for i, (n, s, e) in enumerate(RAM_REGIONS):
        if s <= v < e:
            return i
    # end accepted: "end" pointers (same rule in relocate_ram_address)
    for i, (n, s, e) in enumerate(RAM_REGIONS):
        if v == e:
            return i
    return None

#######################################################
# parsing
#######################################################

line_re = re.compile(r"^\s+([A-Za-z][\w.]*)\s*([^;]*?)\s*;([0-9a-fA-F]{5})(?::\s*([0-9a-fA-F]+))?")
label_re = re.compile(r"^([A-Za-z_]\w*):")
equ_re = re.compile(r"^([A-Za-z_]\w*)\s+EQU\s+(.*?)\s*(;.*)?$", re.I)

def split_params(params):
    nb_paren = 0; rval = []; cur = []
    in_str = False
    for c in params:
        if c == '"':
            in_str = not in_str
        if not in_str:
            if c == '(':
                nb_paren += 1
            elif c == ')':
                nb_paren -= 1
            elif c == ',' and nb_paren == 0:
                rval.append("".join(cur).strip()); cur.clear(); continue
        cur.append(c)
    if cur or rval:
        rval.append("".join(cur).strip())
    return rval

lines = open(asmfile, errors="replace").read().split("\n")

labels = {}      # name -> address
equs = {}        # name -> expression string
instructions = []   # dicts

pending_labels = []
skip_depth = []  # IFD handling: we take the ELSE (non REAL_EXE) branch
in_ifd_real_exe = False
for lineno, l in enumerate(lines):
    s = l.strip()
    u = s.upper()
    if u.startswith("IFD") and "REAL_EXE" in u:
        in_ifd_real_exe = True
        continue
    if in_ifd_real_exe:
        if u.startswith("ELSE"):
            in_ifd_real_exe = False
        continue
    if u.startswith(("ELSE", "ENDC", "IFD", "IFND")):
        continue
    m = equ_re.match(l)
    if m:
        equs[m.group(1)] = m.group(2)
        continue
    m = label_re.match(l)
    if m:
        pending_labels.append(m.group(1))
        rest = l[m.end():]
        if not rest.strip() or rest.strip().startswith(";"):
            continue
        l = "\t" + rest.strip()
    m = line_re.match(l)
    if m:
        mnemo, ops, addr, hexb = m.group(1), m.group(2), int(m.group(3), 16), m.group(4)
        for lab in pending_labels:
            labels[lab] = addr
        pending_labels = []
        instructions.append(dict(lineno=lineno + 1, mnemo=mnemo.upper(), ops=ops, address=addr,
                                 hex=(hexb or "").lower(), text=l.strip()))

# IRA labels are named after their address: a line address that disagrees
# (wrong comment in the .s) is an error to fix in the .s
for _n, _a in labels.items():
    _m = re.match(r"lb_([0-9a-f]{5})$", _n)
    if _m and int(_m.group(1), 16) != _a:
        raise Exception("label %s on a line with address %05x: fix the comment in the .s" % (_n, _a))

# labels never defined (referenced inside data...): use the hex suffix
def resolve_symbol(name, depth=0):
    if name in labels:
        return labels[name]
    if name in equs:
        return eval_expr(equs[name], depth + 1)
    m = re.match(r".*_([0-9a-fA-F]{5,6})$", name)
    if m:
        return int(m.group(1), 16)
    raise KeyError(name)

tok_re = re.compile(r"\s*([+-])?\s*(\$[0-9a-fA-F]+|[A-Za-z_]\w*|\d+)")
def eval_expr(e, depth=0):
    """returns (value, has_symbol)"""
    if depth > 10:
        raise ValueError(e)
    e = e.strip()
    pos = 0; total = 0; has_sym = False
    while pos < len(e):
        m = tok_re.match(e, pos)
        if not m:
            raise ValueError(e)
        sign = -1 if m.group(1) == "-" else 1
        t = m.group(2)
        if t.startswith("$"):
            v = int(t[1:], 16)
        elif t[0].isdigit():
            v = int(t)
        else:
            v = resolve_symbol(t, depth)
            if isinstance(v, tuple):
                v = v[0]
            has_sym = True
        total += sign * v
        pos = m.end()
    return total, has_sym

def eval_value(e):
    v, s = eval_expr(e)
    return v & 0xFFFFFFFF, s

#######################################################
# relocation analysis
#######################################################

code_bytes = bytearray(ROM_END)
for ins in instructions:
    if ins["hex"] and not ins["mnemo"].startswith("DC."):
        n = len(ins["hex"]) // 2
        code_bytes[ins["address"]:ins["address"] + n] = b"\x01" * n

open(this_dir / "code_map.bin", "wb").write(code_bytes)

# relocations come from the .s only: an operand or a dc.l is relocated if it
# is written with a label (lb_xxxxx, EXT_xxxx...). A raw value is never
# relocated, only listed in reloc_report.txt (no heuristics)

rom_relocs = {}      # offset -> comment
stack_relocs = {}    # offset -> comment (value 0x7FC000: top of stack, relocated to our own stack)
STACK_TOP = 0x7FC000
ram_relocs = {}      # offset -> comment
review = []          # not relocated, to check manually
short_targets = collections.defaultdict(list)   # target -> [(site,kind)]
leaw_sites = []

BRANCHES = re.compile(r"^(B(RA|SR|HI|LS|CC|CS|NE|EQ|VC|VS|PL|MI|GE|LT|GT|LE|HS|LO)|DB\w+)(\.[SWBL])?$")
register_re = re.compile(r"^(D[0-7]|A[0-7]|SP|SR|CCR|USP|PC)(\.[WL])?$|^[DA][0-7](-[DA][0-7])?(/[DA][0-7](-[DA][0-7])?)*$", re.I)

ROMDIR = os.environ.get("MM2_ROMDIR", str(this_dir / os.pardir / "mame"))
sys.path.insert(0, str(this_dir))
import mm2hw
mm2hw.ROMDIR = ROMDIR
rom = mm2hw.load_program()
def find_positions(hexs, value, start):
    v = "%08x" % value
    res = []
    for p in range(max(start, 4), len(hexs) - 7, 4):
        if hexs[p:p + 8] == v:
            res.append(p // 2)
    return res

def instruction_size_letter(mnemo):
    if "." in mnemo:
        return mnemo.split(".")[-1]
    return ""

for ins in instructions:
    mnemo = ins["mnemo"]
    addr = ins["address"]
    ops = split_params(ins["ops"]) if ins["ops"] else []
    if mnemo in ("JSRW", "JMPW", "LEAW"):
        v, _ = eval_value(ops[0])
        if mnemo == "LEAW":
            leaw_sites.append((addr, v, ops))
        else:
            short_targets[v].append((addr, mnemo))
        continue
    if mnemo.startswith("DC."):
        size = mnemo[-1]
        if size != "L":
            continue
        for i, op in enumerate(ops):
            if op.startswith('"'):
                continue
            try:
                v, sym = eval_value(op)
            except (ValueError, KeyError):
                continue
            off = addr + 4 * i
            if v < ROM_END:
                if sym:
                    rom_relocs[off] = op
                elif v >= 0x100:
                    review.append((off, "dc.l", op, ins["text"]))
            elif ram_region(v) is not None:
                if sym:
                    ram_relocs[off] = op
                else:
                    review.append((off, "dc.l", op, ins["text"]))
        continue
    if BRANCHES.match(mnemo):
        continue
    hexs = ins["hex"]
    if not hexs:
        continue
    szl = instruction_size_letter(mnemo)
    last = 0
    for i, op in enumerate(ops):
        if register_re.match(op):
            continue
        imm = op.startswith("#")
        e = op[1:] if imm else op
        if "(" in e:
            continue    # PC relative, displacement...
        if e.upper().endswith(".W"):
            continue    # absolute short (handled elsewhere if needed)
        if e.upper().endswith(".L"):
            e = e[:-2]
        try:
            v, sym = eval_value(e)
        except (ValueError, KeyError):
            continue
        if imm and szl in ("B", "W", "S"):
            continue
        if imm and mnemo.startswith(("MOVEQ", "ADDQ", "SUBQ", "TRAP", "STOP", "BTST", "BSET", "BCLR", "BCHG", "LINK")) :
            continue
        if imm and szl == "" and mnemo not in ("PEA",):
            # unsized instructions with immediates (ANDI to SR...)
            continue
        pos = find_positions(hexs, v, last)
        if not pos:
            continue
        p = pos[0]
        last = p * 2 + 8
        off = addr + p
        if not sym:
            # raw value (no label in the .s): never relocated, only reported
            if (v < ROM_END and v >= 0x400) or ram_region(v) is not None or v == STACK_TOP:
                review.append((off, mnemo, op, ins["text"]))
            continue
        if v == STACK_TOP:
            stack_relocs[off] = op
        elif ram_region(v) is not None:
            ram_relocs[off] = op
        elif v < ROM_END:
            rom_relocs[off] = op

#######################################################
# short jumps: trampolines in low memory
#######################################################
# JSR/JMP xxxx.W (4 bytes) can't be turned into JSR/JMP xxxxxxxx.L
# (6 bytes). Instead, a trampoline "JMP rom_base+xxxx" is installed at
# address xxxx in the target machine (low memory: 0x100-0x7FFF)
# if 2 targets are less than 6 bytes apart, a BRA.W to a trampoline
# located in an extra area (TRAMPOLINE_POOL) is used.

TRAMPOLINE_POOL = 0x8000
targets = sorted(short_targets)
trampolines = []     # (target, kind) kind: 0 = direct JMP.L, 1 = BRA.W to pool slot
pool_slot = 0
for i, t in enumerate(targets):
    nxt = targets[i + 1] if i + 1 < len(targets) else 0x8000
    if t < 0x100:
        raise Exception("short jump target in vector area: %x" % t)
    if nxt - t >= 6:
        trampolines.append((t, -1))
    else:
        trampolines.append((t, pool_slot))
        pool_slot += 1

#######################################################
# patches
#######################################################
patchlist = {}
def add_patch(offset, kind, value=None, fill=None, comment=""):
    if offset in patchlist:
        raise Exception("duplicate patch at %x" % offset)
    patchlist[offset] = dict(type=kind, value=value, fill=fill, comment=comment)
def add_i(offset, comment=""): add_patch(offset, "I", comment=comment)
def add_r(offset, comment=""): add_patch(offset, "R", comment=comment)
def add_l(offset, value, comment=""): add_patch(offset, "L", value=value, comment=comment)
def add_w(offset, value, comment=""): add_patch(offset, "W", value=value, comment=comment)
def add_b(offset, value, comment=""): add_patch(offset, "B", value=value, comment=comment)
def add_nop(offset, length, comment=""): add_patch(offset, "NOP", value=length, comment=comment)
def add_s(offset, dest, comment=""): add_patch(offset, "S", value="0x%x-0x%x-2" % (dest, offset), comment=comment)
def get_name_offset(offset, function):
    if function is None:
        function = offset
        offset = int(offset.rsplit("_", 1)[-1], 16)
    return offset, function
def add_p(offset, function=None, comment=""):
    offset, function = get_name_offset(offset, function)
    add_patch(offset, "P", value=function, comment=comment)
def add_ps(offset, function=None, comment=""):
    offset, function = get_name_offset(offset, function)
    add_patch(offset, "PS", value=function, comment=comment)
def add_pss(offset, function=None, fill=0, comment=""):
    offset, function = get_name_offset(offset, function)
    if fill == 0:
        add_patch(offset, "PS", value=function, comment=comment)
    else:
        add_patch(offset, "PSS", value=function, fill=fill, comment=comment)

# LEA xxxx.W,An with a ROM address: the opcode is replaced by TRAP #8+n
# (n: destination register), the address word stays. The trap handler
# computes rom_base+xxxx into An (see trap_lea_An in marble_madness_2.68k)
# values that are just constants (lea used as a quick move) aren't patched
leaw_constants = {0x00001, 0x07fff, 0x00400, 0x00080, 0x06800, 0x00000, 0x00006, 0x00044}
leaw_patched = []
for addr, v, ops in leaw_sites:
    if v in leaw_constants:
        continue
    reg = ops[1].upper()
    n = int(reg[1])
    if n == 7:
        raise Exception("lea.w to A7 at %x" % addr)
    add_w(addr, "0x%04x" % (0x4E48 + n), comment="LEA $%x.W,%s => TRAP #%d" % (v, reg, 8 + n))
    leaw_patched.append(addr)

# manual patches & relocs are in patches_manual.py (same directory), executed here
# (it can use add_xxx functions, add_rom_reloc, remove_rom_reloc...)
def add_rom_reloc(offset, comment="manual"):
    rom_relocs[offset] = comment
def remove_rom_reloc(offset):
    del rom_relocs[offset]
def add_ram_reloc(offset, comment="manual"):
    ram_relocs[offset] = comment
exec(open(this_dir / "patches_manual.py").read())

odd = [o for o in list(rom_relocs) + list(ram_relocs) + list(stack_relocs) if o & 1]
if odd:
    raise Exception("odd reloc offsets (68000 can't relocate them with move.l): %s" % ",".join("%x" % o for o in odd))

#######################################################
# output
#######################################################
hdr = "| generated by tools/generate_patches.py, do not edit\n\n"
with open(src_dir / "marble_madness_2_relocs.68k", "w") as f:
    f.write(hdr)
    f.write("\t.global\trom_relocs\n\t.global\tram_relocs\n\t.global\tstack_relocs\n\t.global\tshort_jump_trampolines\n\n")
    f.write("* offsets of the top of stack value (relocated to our own stack)\nstack_relocs:\n")
    for off in sorted(stack_relocs):
        f.write("\t.long\t0x%05x\t| %s\n" % (off, stack_relocs[off]))
    f.write("\t.long\t-1\n\n")
    f.write("* offsets of 32-bit ROM addresses (0-terminated)\nrom_relocs:\n")
    for off in sorted(rom_relocs):
        if off == 0:
            continue
        f.write("\t.long\t0x%05x\t| %s\n" % (off, rom_relocs[off]))
    f.write("\t.long\t0\n\n")
    f.write("* offsets of 32-bit hardware/RAM addresses (-1 terminated)\nram_relocs:\n")
    for off in sorted(ram_relocs):
        f.write("\t.long\t0x%05x\t| %s\n" % (off, ram_relocs[off]))
    f.write("\t.long\t-1\n\n")
    f.write("* JSR/JMP xxxx.W targets: .word target, pool slot (-1: JMP.L directly at target)\n")
    f.write("TRAMPOLINE_POOL = 0x%x\nNB_TRAMPOLINE_POOL_SLOTS = %d\nshort_jump_trampolines:\n" % (TRAMPOLINE_POOL, pool_slot))
    for t, slot in trampolines:
        sites = ",".join("%05x" % s for s, _ in short_targets[t][:4])
        f.write("\t.word\t0x%04x,%d\t| %d sites: %s\n" % (t, slot, len(short_targets[t]), sites))
    f.write("\t.word\t-1\n")

with open(src_dir / "patchlist.68k", "w") as f:
    f.write(hdr)
    f.write("patchlist:\n\tPL_START\n")
    for off in sorted(patchlist):
        p = patchlist[off]
        args = ["0x%05x" % off]
        if p["type"] == "PSS":
            args += [str(p["value"]), str(p["fill"])]
        elif p["value"] is not None:
            args.append(str(p["value"]))
        f.write("\tPL_%s\t%s" % (p["type"], ",".join(args)))
        if p["comment"]:
            f.write("\t| %s" % p["comment"])
        f.write("\n")
    f.write("\tPL_END\n")

with open(this_dir / "reloc_report.txt", "w") as f:
    f.write("rom relocs: %d, ram relocs: %d, short jump targets: %d (pool %d), lea.w patched: %d\n" %
            (len(rom_relocs), len(ram_relocs), len(trampolines), pool_slot, len(leaw_patched)))
    f.write("\nNOT relocated: raw values in the ROM/RAM ranges (not labels in the .s):\n")
    for off, mnemo, op, text in sorted(review):
        f.write("%05x\t%s\n" % (off, text))

print(open(this_dir / "reloc_report.txt").read().split("\n")[0])
