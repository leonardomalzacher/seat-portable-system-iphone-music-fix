@ The code that the patch adds to PhoneApplication.exe (26 words, 104 bytes).
@
@ It is reached by one replaced instruction near the end of CBTMDLLAccess::OnServiceSearch:
@       ldr r3, [sp, #0x38]    ->    bl cave
@ At that point the function has read the phone's service list and released its lock.
@
@ In C++ terms:
@       if (a2dp_supported) {
@           Job *job = new Job();          // the job the unit's own ACBTC_DO_CONNECT handler creates
@           job->slot = 1;
@           job->AddRef();
@           command_queue->Post(&job);     // Post() releases our reference
@       }
@
@ Addresses come from profiles/*.json. Check that this file and tools/build_patch.py agree:
@       python patch/verify_asm.py
@ Only ARMv4T instructions are used.

        .syntax unified
        .arch   armv4t
        .arm
        .text
        .global cave
cave:
        push    {r3, r4, r5, lr}            @ [sp] is also used as the slot for the job pointer
        ldrb    r3, [sp, #a2dp_flag_sp + 16] @ caller's local variable "bA2DPSupport"
        cmp     r3, #0
        beq     out                         @ no music support, or phone not found: do nothing
        mov     r0, #0x3c
        bl      f_new                       @ operator new(0x3c)
        movs    r4, r0
        beq     out                         @ out of memory: do nothing
        mov     r1, #0
        bl      f_ctor                      @ command base constructor(job, 0)
        ldr     r3, lit_vtable
        mov     r2, #1
        str     r2, [r4, #0x38]             @ connection slot 1, as in the original handler
        str     r3, [r4]                    @ function table of the connect job
        add     r0, r4, #4
        bl      f_addref                    @ AddRef(&job->refcount)
        str     r4, [sp]
        ldr     r3, lit_queue
        ldr     r0, [r3]
        mov     r1, sp
        bl      f_post                      @ Post(queue, &job)
out:
        pop     {r3, r4, r5, lr}
        .word   hook_word                   @ the replaced instruction, e.g. ldr r3, [sp, #0x38]
        bx      lr
lit_vtable:
        .word   vt_job
lit_queue:
        .word   g_queue
