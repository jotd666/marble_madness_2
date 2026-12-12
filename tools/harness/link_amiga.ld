SECTIONS
{
  . = 0x01000000;
  .text : { *(.text) }
  .data : { *(.data) }
  .bsspublic (NOLOAD) : { *(.bsspublic) }
  . = 0x00080000;
  .datachip : { *(.datachip) }
  .bsschip (NOLOAD) : { *(.bsschip) }
}
