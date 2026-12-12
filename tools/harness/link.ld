SECTIONS
{
  . = 0x00F00000;
  .text : { *(.text) }
  .data : { *(.data) }
  .bss : { *(.bss) *(COMMON) }
  _end = .;
}
