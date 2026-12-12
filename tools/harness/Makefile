# test benches (Linux/mingw, gcc + m68k binutils: m68k-linux-gnu-as/ld/objcopy)
# needs Musashi (https://github.com/kstenerud/Musashi) in ./musashi:
#   make musashi
MUSASHI_URL = https://github.com/kstenerud/Musashi.git
CFLAGS = -O2 -w
MSRC = m68kcpu.c m68kops.c m68kdasm.c softfloat/softfloat.c

all: mm2sim amigasim

musashi:
	git clone --depth 1 $(MUSASHI_URL) musashi_src
	# mm2sim: separate reads (data vs code), instruction hook, address errors
	cp -r musashi_src musashi
	sed -i 's/#define M68K_SEPARATE_READS         M68K_OPT_OFF/#define M68K_SEPARATE_READS         M68K_OPT_ON/; s/#define M68K_INSTRUCTION_HOOK       M68K_OPT_OFF/#define M68K_INSTRUCTION_HOOK       M68K_OPT_SPECIFY_HANDLER/; s/#define M68K_EMULATE_ADDRESS_ERROR  M68K_OPT_OFF/#define M68K_EMULATE_ADDRESS_ERROR  M68K_OPT_ON/; s/#define M68K_EMULATE_PMMU           M68K_OPT_ON/#define M68K_EMULATE_PMMU           M68K_OPT_OFF/' musashi/m68kconf.h
	# amigasim: instruction hook, illegal instruction callback (resload)
	cp -r musashi_src musashi_a
	sed -i 's/#define M68K_INSTRUCTION_HOOK       M68K_OPT_OFF/#define M68K_INSTRUCTION_HOOK       M68K_OPT_SPECIFY_HANDLER/; s/your_instruction_hook_function(pc)/instr_hook(pc)/; s/#define M68K_ILLG_HAS_CALLBACK      M68K_OPT_OFF/#define M68K_ILLG_HAS_CALLBACK      M68K_OPT_SPECIFY_HANDLER/; s/your_op_illg_handler_function(opcode)/illegal_handler(opcode)/; s/#define M68K_EMULATE_PMMU           M68K_OPT_ON/#define M68K_EMULATE_PMMU           M68K_OPT_OFF/' musashi_a/m68kconf.h
	cd musashi && gcc -o m68kmake m68kmake.c && ./m68kmake
	cd musashi_a && gcc -o m68kmake m68kmake.c && ./m68kmake

mm2sim: mm2sim.c
	gcc $(CFLAGS) -Imusashi -o $@ mm2sim.c $(addprefix musashi/,$(MSRC)) -lm
amigasim: amigasim.c
	gcc $(CFLAGS) -Imusashi_a -o $@ amigasim.c $(addprefix musashi_a/,$(MSRC)) -lm
