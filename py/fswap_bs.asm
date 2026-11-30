; py/fswap_bs.asm: the boot sector of tools_test.py v074 (its hex is in the test).
; As DOS 5/6.22: a drive byte at 7C24 (00h) that every read uses, not DL.
; Prints "Disk x DL=.. rd 00 st <sector 2> rd 01 st <sector 2> 08h BL DL end".
; nasm -f bin py/fswap_bs.asm -o fswap_bs.bin
BITS 16
CPU 286
ORG 0x7C00
    jmp short start
    nop
    times 0x24 - ($ - $$) db 0
drv: db 0
    times 0x3E - ($ - $$) db 0
start:
    cli
    xor  ax, ax
    mov  ds, ax
    mov  es, ax
    mov  ss, ax
    mov  sp, 0x7C00
    sti
    mov  [0x500], dl              ; DL from the BIOS
    mov  si, name
    call puts
    mov  si, s_dl
    call puts
    mov  al, [0x500]
    call hex
    mov  dl, [drv]                ; sector 2 of drive [7C24] (as DOS), then of the other
    call rd
    mov  dl, [drv]
    xor  dl, 1
    call rd
    mov  si, s_08
    call puts
    mov  ah, 8
    mov  dl, [drv]
    int  0x13
    push dx
    mov  al, bl
    call hex
    pop  ax
    call hex                      ; DL: the number of drives
    mov  si, s_end
    call puts
    cli
    hlt
    jmp  short $
rd: mov  si, s_rd
    call puts
    mov  al, dl
    call hex
    mov  byte [0x600], 0
    mov  ax, 0x0201
    mov  cx, 0x0002
    xor  dh, dh
    mov  bx, 0x0600
    int  0x13
    pushf
    mov  al, ah
    call hex
    popf
    mov  al, '-'
    jc   .e
    mov  si, 0x600
    jmp  puts
.e: mov  ah, 0x0E
    int  0x10
    ret
puts:
    lodsb
    or   al, al
    jz   .r
    mov  ah, 0x0E
    xor  bx, bx
    int  0x10
    jmp  short puts
.r: ret
hex:
    push ax
    shr  al, 4
    call .d
    pop  ax
    and  al, 0x0F
    call .d
    mov  al, ' '
    jmp  short .o
.d: add  al, '0'
    cmp  al, '9'
    jbe  .o
    add  al, 7
.o: mov  ah, 0x0E
    xor  bx, bx
    int  0x10
    ret
s_dl:  db " DL=", 0
s_rd:  db " rd ", 0
s_08:  db " 08h ", 0
s_end: db "end", 0
    times 0x1A0 - ($ - $$) db 0
name: db "Disk ?", 0
    times 510 - ($ - $$) db 0
    db 0x55, 0xAA
