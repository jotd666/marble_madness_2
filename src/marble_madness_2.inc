* Marble Madness II - shared definitions between the game patch layer
* (marble_madness_2.68k) and the OS dependent layer (amiga.68k, or the
* test harness)

	.ifdef	RELEASE
	.macro	BREAKPOINT comment
	.endm
	.else
	.macro	BREAKPOINT comment
	move.l	a0,-(a7)
	lea		comment\@(pc),a0
	jbsr	osd_break
	move.l	(a7)+,a0
	jra		next\@
comment\@:
	.asciz	"\comment"
	.align	2
next\@:
	.endm
	.endc

* hardware/RAM regions of the arcade board. Each one is relocated
* independently (generate_patches.py, RAM_REGIONS: same order!)
* the OSD layer fills ram_region_bases with the real addresses
REGION_IO = 0				| 0x600000-0x601FFF inputs, JSA, latch, EEPROM
REGION_WATCHDOG = 1			| 0x607000
REGION_PALETTE = 2			| 0x7C0000-0x7C03FF (one byte per word, MOVEP)
REGION_VADCTL = 3			| 0x7CFFC0-0x7CFFFF VAD control registers
REGION_VRAM = 4				| 0x7D0000-0x7DBFFF misc, playfield, MO, EOF, SLIP
REGION_RAM = 5				| 0x7F8000-0x7FBFFF work RAM (stack excluded)
NB_RAM_REGIONS = 6

* sizes to allocate for each region
REGION_IO_SIZE = 0x2000
REGION_WATCHDOG_SIZE = 0x4
REGION_PALETTE_SIZE = 0x400
REGION_VADCTL_SIZE = 0x40
REGION_VRAM_SIZE = 0xC000
REGION_RAM_SIZE = 0x4000
* our stack is right after the work RAM. Must be contiguous to work RAM:
* the game clears work RAM up to the current stack pointer (0x46E)
STACK_SIZE = 0x2000

* original addresses
IO_START = 0x600000
WATCHDOG_START = 0x607000
PALETTE_START = 0x7C0000
VADCTL_START = 0x7CFFC0
VRAM_START = 0x7D0000
RAM_START = 0x7F8000

* offsets in the VRAM region
PLAYFIELD_OFFSET = 0x8000		| 0x7D8000: 64x64 words, index = col*64+row
MOB_OFFSET = 0xA000				| 0x7DA000: 1024 objects x 4 words
EOF_OFFSET = 0xBF00				| 0x7DBF00: copied to VAD regs at frame start
SLIP_OFFSET = 0xBF80			| 0x7DBF80: 64 list heads (8-line bands)

* offsets in the IO region
IO_PORT_600000 = 0x00	| P1 button (bit 8), P3 button (bit 0), active low
IO_PORT_600002 = 0x02	| P2 button (bit 8)
IO_PORT_600010 = 0x10	| JSA status/service/vblank (byte 0x11), active low
IO_PORT_600012 = 0x12	| dip switches
IO_PORT_600020 = 0x20	| joysticks (P2: 0-3, P1: 4-7, P3: 8-11) active low
IO_JSA_RESPONSE = 0x31	| byte read by the JSA interrupt
IO_JSA_COMMAND = 0x40
IO_EEPROM = 0x1000		| 0x601000-0x601FFF, bytes at odd addresses

* work RAM variables (offsets from RAM_START)
* level number (word, 0x7FB776): 0 = practice. Indexes the playfield
* descriptor table at 0x12960 (26 bytes per level)
LEVEL_NUMBER_OFFSET = 0x3776
* graphics contexts (one set of graphics + palette mapping each)
CTX_SCREENS = 0			| static screens: title, high scores, credits...
CTX_LEVEL_0 = 1			| level n: CTX_LEVEL_0+n (17 levels: 0-16)
NB_CONTEXTS = CTX_LEVEL_0+17
JSA_STATE_OFFSET = 0x031A	| 0x7F831A: coin state, response pointer (+6), count (+5)

* JSA commands
JSA_CMD_COIN_STATUS = 0x0003	| response: 2 bits per coin slot

CTX_UNKNOWN = 0
CTX_TITLE = 1
CTX_GAME = 2

PROGRAM_ROM_SIZE = 0x80000
