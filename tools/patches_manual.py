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

###########################################
# graphics contexts (see marble_madness_2.68k): JSR xxx.L replaced by
# a hook that loads the context graphics then jumps to xxx
###########################################
add_ps(0x48d2a, "level_setup_hook", "level setup: JSR $4FF76")
add_ps(0x4873a, "main_loop_hook", "game main loop: JSR $1008A")
add_ps(0x40750, "demo_setup_hook", "attract demo: JSR $4EB46 (SetupPFDemo)")
for o in (0x40668, 0x406b6, 0x40780, 0x48ca8, 0x4f306):
    add_ps(o, "static_screen_hook", "static screen: JSR $4261A")


# software watchdog (frame IRQ, lb_10246): resets the game ("Software Watch
# Dog") when the main loop hasn't run for 128 frames. Long level setups (level
# 6...) trigger it on the Amiga, where the rendering interrupts take a good
# part of the CPU time
add_b(0x10254, "0x60", "software watchdog: BLT.S => BRA.S")
add_ps(0x48DE0,"race_frame_hook","level skipper hook")

add_ps(0x4da92, "floor_attribute_hook", "object floor attribute read: garbage pointer check")
add_nop(0x4da98, 2, "rest of MOVE.B (A0),D0")
add_ps(0x4ea40, "parent_floor_hook_a1_a0", "child object: MOVE.L 16(A1),16(A0) (parent floor pointer, can be garbage)")
add_ps(0x4eb30, "parent_floor_hook_a3_a2", "child object: MOVE.L 16(A3),16(A2) (parent floor pointer, can be garbage)")


add_pss(0x4887e, "start_game_hook", fill=4, comment="game start: MOVE.W #3,(A3) / MOVE.W lb_1161c,(A2)")
