; forward.asm - the 45 functions of Windows' own wevtapi.dll, passed on.
; Each stub jumps to the real function (stack and registers as the caller left them). The first time, resolveExport finds it.
EXTERN g_real:QWORD
EXTERN resolveExport:PROC
.code

resolveAndJump PROC FRAME
  sub rsp, 88h
  .allocstack 88h
  .endprolog
  mov [rsp+20h], rcx
  mov [rsp+28h], rdx
  mov [rsp+30h], r8
  mov [rsp+38h], r9
  movups [rsp+40h], xmm0
  movups [rsp+50h], xmm1
  movups [rsp+60h], xmm2
  movups [rsp+70h], xmm3
  mov ecx, eax
  call resolveExport
  mov rcx, [rsp+20h]
  mov rdx, [rsp+28h]
  mov r8, [rsp+30h]
  mov r9, [rsp+38h]
  movups xmm0, [rsp+40h]
  movups xmm1, [rsp+50h]
  movups xmm2, [rsp+60h]
  movups xmm3, [rsp+70h]
  add rsp, 88h
  jmp rax
resolveAndJump ENDP

PUBLIC fwd0
fwd0 PROC
  mov rax, [g_real + 0]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 0
  jmp resolveAndJump
fwd0 ENDP

PUBLIC fwd1
fwd1 PROC
  mov rax, [g_real + 8]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 1
  jmp resolveAndJump
fwd1 ENDP

PUBLIC fwd2
fwd2 PROC
  mov rax, [g_real + 16]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 2
  jmp resolveAndJump
fwd2 ENDP

PUBLIC fwd3
fwd3 PROC
  mov rax, [g_real + 24]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 3
  jmp resolveAndJump
fwd3 ENDP

PUBLIC fwd4
fwd4 PROC
  mov rax, [g_real + 32]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 4
  jmp resolveAndJump
fwd4 ENDP

PUBLIC fwd5
fwd5 PROC
  mov rax, [g_real + 40]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 5
  jmp resolveAndJump
fwd5 ENDP

PUBLIC fwd6
fwd6 PROC
  mov rax, [g_real + 48]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 6
  jmp resolveAndJump
fwd6 ENDP

PUBLIC fwd7
fwd7 PROC
  mov rax, [g_real + 56]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 7
  jmp resolveAndJump
fwd7 ENDP

PUBLIC fwd8
fwd8 PROC
  mov rax, [g_real + 64]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 8
  jmp resolveAndJump
fwd8 ENDP

PUBLIC fwd9
fwd9 PROC
  mov rax, [g_real + 72]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 9
  jmp resolveAndJump
fwd9 ENDP

PUBLIC fwd10
fwd10 PROC
  mov rax, [g_real + 80]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 10
  jmp resolveAndJump
fwd10 ENDP

PUBLIC fwd11
fwd11 PROC
  mov rax, [g_real + 88]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 11
  jmp resolveAndJump
fwd11 ENDP

PUBLIC fwd12
fwd12 PROC
  mov rax, [g_real + 96]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 12
  jmp resolveAndJump
fwd12 ENDP

PUBLIC fwd13
fwd13 PROC
  mov rax, [g_real + 104]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 13
  jmp resolveAndJump
fwd13 ENDP

PUBLIC fwd14
fwd14 PROC
  mov rax, [g_real + 112]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 14
  jmp resolveAndJump
fwd14 ENDP

PUBLIC fwd15
fwd15 PROC
  mov rax, [g_real + 120]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 15
  jmp resolveAndJump
fwd15 ENDP

PUBLIC fwd16
fwd16 PROC
  mov rax, [g_real + 128]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 16
  jmp resolveAndJump
fwd16 ENDP

PUBLIC fwd17
fwd17 PROC
  mov rax, [g_real + 136]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 17
  jmp resolveAndJump
fwd17 ENDP

PUBLIC fwd18
fwd18 PROC
  mov rax, [g_real + 144]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 18
  jmp resolveAndJump
fwd18 ENDP

PUBLIC fwd19
fwd19 PROC
  mov rax, [g_real + 152]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 19
  jmp resolveAndJump
fwd19 ENDP

PUBLIC fwd20
fwd20 PROC
  mov rax, [g_real + 160]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 20
  jmp resolveAndJump
fwd20 ENDP

PUBLIC fwd21
fwd21 PROC
  mov rax, [g_real + 168]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 21
  jmp resolveAndJump
fwd21 ENDP

PUBLIC fwd22
fwd22 PROC
  mov rax, [g_real + 176]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 22
  jmp resolveAndJump
fwd22 ENDP

PUBLIC fwd23
fwd23 PROC
  mov rax, [g_real + 184]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 23
  jmp resolveAndJump
fwd23 ENDP

PUBLIC fwd24
fwd24 PROC
  mov rax, [g_real + 192]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 24
  jmp resolveAndJump
fwd24 ENDP

PUBLIC fwd25
fwd25 PROC
  mov rax, [g_real + 200]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 25
  jmp resolveAndJump
fwd25 ENDP

PUBLIC fwd26
fwd26 PROC
  mov rax, [g_real + 208]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 26
  jmp resolveAndJump
fwd26 ENDP

PUBLIC fwd27
fwd27 PROC
  mov rax, [g_real + 216]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 27
  jmp resolveAndJump
fwd27 ENDP

PUBLIC fwd28
fwd28 PROC
  mov rax, [g_real + 224]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 28
  jmp resolveAndJump
fwd28 ENDP

PUBLIC fwd29
fwd29 PROC
  mov rax, [g_real + 232]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 29
  jmp resolveAndJump
fwd29 ENDP

PUBLIC fwd30
fwd30 PROC
  mov rax, [g_real + 240]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 30
  jmp resolveAndJump
fwd30 ENDP

PUBLIC fwd31
fwd31 PROC
  mov rax, [g_real + 248]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 31
  jmp resolveAndJump
fwd31 ENDP

PUBLIC fwd32
fwd32 PROC
  mov rax, [g_real + 256]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 32
  jmp resolveAndJump
fwd32 ENDP

PUBLIC fwd33
fwd33 PROC
  mov rax, [g_real + 264]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 33
  jmp resolveAndJump
fwd33 ENDP

PUBLIC fwd34
fwd34 PROC
  mov rax, [g_real + 272]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 34
  jmp resolveAndJump
fwd34 ENDP

PUBLIC fwd35
fwd35 PROC
  mov rax, [g_real + 280]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 35
  jmp resolveAndJump
fwd35 ENDP

PUBLIC fwd36
fwd36 PROC
  mov rax, [g_real + 288]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 36
  jmp resolveAndJump
fwd36 ENDP

PUBLIC fwd37
fwd37 PROC
  mov rax, [g_real + 296]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 37
  jmp resolveAndJump
fwd37 ENDP

PUBLIC fwd38
fwd38 PROC
  mov rax, [g_real + 304]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 38
  jmp resolveAndJump
fwd38 ENDP

PUBLIC fwd39
fwd39 PROC
  mov rax, [g_real + 312]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 39
  jmp resolveAndJump
fwd39 ENDP

PUBLIC fwd40
fwd40 PROC
  mov rax, [g_real + 320]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 40
  jmp resolveAndJump
fwd40 ENDP

PUBLIC fwd41
fwd41 PROC
  mov rax, [g_real + 328]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 41
  jmp resolveAndJump
fwd41 ENDP

PUBLIC fwd42
fwd42 PROC
  mov rax, [g_real + 336]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 42
  jmp resolveAndJump
fwd42 ENDP

PUBLIC fwd43
fwd43 PROC
  mov rax, [g_real + 344]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 43
  jmp resolveAndJump
fwd43 ENDP

PUBLIC fwd44
fwd44 PROC
  mov rax, [g_real + 352]
  test rax, rax
  jz @F
  jmp rax
@@:
  mov eax, 44
  jmp resolveAndJump
fwd44 ENDP

; ---- functions that CNF doesn't have (guard.cpp): 256 little functions of 16 bytes, one per slot number.
; The game and cnf.exe itself go on to CNF's own function with everything as they passed it, anybody else gets gapAnswer's answer.
EXTERN g_gapWas:QWORD
EXTERN g_gapHost:QWORD
EXTERN g_gapHostSize:QWORD
EXTERN gapAnswer:PROC

gapMod PROC FRAME
  sub rsp, 28h
  .allocstack 28h
  .endprolog
  mov r8d, eax            ; the slot. rcx = the object and rdx = the first argument are still there
  mov r9, [rsp+28h]       ; who called
  call gapAnswer
  add rsp, 28h
  ret
gapMod ENDP

gapEntry PROC
  mov r10, [rsp]
  mov r11, 140000000h
  sub r10, r11
  cmp r10, 10000000h      ; the game: CNF keeps these 256 MB for it
  jb theirs
  mov r10, [rsp]
  sub r10, g_gapHost
  cmp r10, g_gapHostSize  ; cnf.exe
  jb theirs
  jmp gapMod
theirs:
  lea r11, g_gapWas
  jmp QWORD PTR [r11+rax*8]
gapEntry ENDP

ALIGN 16
PUBLIC gapStubs
gapStubs LABEL BYTE      ; a place, not a function: the linker must not put a jump of its own in between
gapNumber = 0
REPT 256
  ALIGN 16
  mov eax, gapNumber
  jmp gapEntry
  gapNumber = gapNumber + 1
ENDM

END
