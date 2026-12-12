# manual patches & relocs (executed by generate_patches.py)
#
# offsets are ROM offsets. Same conventions as Bad Dudes:
# add_ps("name_xxxxx") deduces the offset from the hex suffix of the name

###########################################
# relocations IRA couldn't see
###########################################

# 0x10000/0x10006: JMP xxx.L disassembled as data (main entry & frame irq)
add_rom_reloc(0x10002, "JMP lb_1005e (dc.w)")
add_rom_reloc(0x10008, "JMP lb_10206 (dc.w)")

###########################################
# boot
###########################################

# skip random palette & RAM/ROM tests (would test our shadow memory)
add_s(0x00a00, 0x00aa2, "skip palette random fill & hardware tests")

###########################################
# interrupts: the handlers are called from our own interrupt as subroutines
###########################################
add_r(0x00806, "scanline (frame) interrupt: RTE => RTS")
add_r(0x07840, "JSA response interrupt: RTE => RTS")

###########################################
# sound
###########################################
# MOVE.W D0,$600040.L: sound command (JSA III). The command is still
# written in the shadow I/O memory, the hook gets it in D0
add_pss(0x0786c, "sound_command_hook", fill=0)
add_pss(0x078a6, "sound_command_hook", fill=0)

###########################################
# fatal errors & resets
###########################################
add_p(0x079ac, "game_fatal_error", "TRAP #0, STOP, RESET")
add_p(0x1023c, "game_soft_reset", "reads reset vectors & jumps")
add_p(0x00772, "game_soft_reset", "service mode exit: reads reset vectors & jumps")
