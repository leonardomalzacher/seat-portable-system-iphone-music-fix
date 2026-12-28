/* Fixed-address WinCE exe layout (ImageBase 0x10000, like every exe on the unit).
   elf2pe.py turns the result into a PE: .text -> .text (RX), .data(+.bss) -> .data (RW). */
ENTRY(WinMainCRTStartup)
SECTIONS
{
  . = 0x11000;
  .text : {
    *(.text.WinMainCRTStartup)
    *(.text .text.*)
    *(.rodata .rodata.*)
    *(.glue_7 .glue_7t .vfp11_veneer .v4_bx)
  }
  . = ALIGN(0x1000);
  .data : {
    KEEP(*(.iat))
    *(.data .data.*)
    . = ALIGN(4);
    __bss_start = .;
    *(.bss .bss.* COMMON)
    . = ALIGN(4);
    __bss_end = .;
  }
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) *(.note*) *(.ARM.attributes) }
}
