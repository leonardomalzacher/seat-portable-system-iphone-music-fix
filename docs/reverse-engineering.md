# Reverse-engineering notes

For people (and AI agents) who want to check the work or continue it. Everything refers to `PhoneApplication.exe`
7.16.8 build 314, SHA256 `5BB92B9A…FBA5D0`, unless stated otherwise. All addresses are virtual addresses (VA).

Labels: **[V]** verified in the code or in logs, **[I]** inferred, **[?]** open.

## The unit

- Windows CE 6.0, ARMv4I programs in ARM mode, no Thumb. Unit software 7.16.9 build 314.
- Bluetooth: a CSR BlueCore module running nFore firmware `H14423-V2R43`. HFP, A2DP and AVRCP run **on the module**. Music
  goes from the module to the audio hardware, not through Windows. [V]

```
iPhone ))) module (closed firmware)
             | serial port
           BTCore.exe            command/event bridge, optional logging
             | broadcast window messages WM_NFORE_CORE_* (commands) and WM_NFORE_UI_* (events)
           nfBT.dll              thin wrapper around these messages
             |
           PhoneApplication.exe  phone screen and all connection decisions   <- patched
             ^ message ACBTC_DO_CONNECT ("connect music")
           MediaPlayer.exe or VwUserShell.exe
```

Profile numbers: 1 = HFP, 2 = A2DP, 3 = AVRCP. A2DP states: 1 = down, 2 = connecting, 4 = connected, 5 = streaming.

## The fault

From the raw log of the serial link (`BTlogBin.txt`) [V]:

- **iPhone opens A2DP:** state 2, then 4 arrives with no command from the host. AVRCP reports a moving play position, so
  the iPhone is playing. The module's "stream started" event (`96 01`) and state 5 never come. No error is reported.
- **Car opens A2DP** (host command `25 02 <address>`): state 4, then `96 01`, then state 5. Music plays.

Why the module behaves like this is unknown; the host sees no AVDTP details. [?]

## Who asks for music, and when

- `BTCore.exe` never asks for A2DP after HFP by itself. Its "MultiReconnect" could, but `PhoneApplication` switches it
  off at start, and it runs in a 30 s cycle. [V]
- `PhoneApplication` asks when it receives `ACBTC_DO_CONNECT` (application message id 0x18, command 8). [V]
- The senders are generic workflow actions in `MediaPlayer.exe` and `VwUserShell.exe`. Which one is active, and what the
  workflow waits for, is not decoded: the data is in compressed `.nfs` files. [I]
- `PhoneApplication`'s own handler for the service list, `CBTMDLLAccess::OnServiceSearch`, stores the flags, sends
  the A2DP flag to `MMPMediaPlayer` and `VwUserShell` (application message id 0x21, sent in 0x2D56C), and logs a line. It does
  not ask for a connection. [V] These are the two programs that can send `ACBTC_DO_CONNECT`, so their waiting time may start
  with this message. [?]

## The two places in the code

**1. The original "connect music" handler** (`ACBTC_DO_CONNECT`, 0x4CDF0 to 0x4CE40), simplified:

```
job = operator_new(0x3C)            0x77540
Command_ctor(job, 0)                0x16E044
job->vtable = 0x28002C
job[+0x38]  = 1                     connection slot 1
AddRef(&job->refcount)              0x91048     refcount is at +4
Post(*(Queue**)0x31CC18, &job)      0x1664B8    takes over the reference
```

The job runs later in the main loop (`Do`, 0x6C8D8, third entry of the function table). If A2DP is already in state 4 or higher, it only sends status
messages. For a phone whose HFP state is at least 3, it adds "profile 2" to the list of wanted connections, which leads to
`EstablishSLCPairedDeviceAt(id, 2)`. A wish that is already in the list is ignored. [V]

**2. `OnServiceSearch(services, address)`** (0x19C2A8). Bits in `services`: 0x20 = A2DP, 0x40 = AVRCP, 0x4000 = PAN.
The A2DP flag is a byte at `[sp+5]`. It is 0 unless the phone was found and bit 0x20 is set. The end of the function:

```
0019C690  ldr   r0, =lock
0019C694  bl    Leave
0019C698  ldr   r3, [sp, #0x38]     <- replaced by  bl 0x26B120
0019C69C  tst   r3, #0xC0000000     flags and r0-r2, r12, lr are not needed any more from here on
```

## The patch

101 bytes differ. The file size stays the same.

| What | VA | File offset | Old | New |
|---|---|---|---|---|
| Hook | 0x19C698 | 0x18BA98 | `38309DE5` | `A03A03EB` |
| Added code, 104 bytes ([cave.S](../patch/cave.S)) | 0x26B120 | 0x25A520 | zeros | see `fix.ps1` |
| `.text` VirtualSize | | 0x200 | 0x25A114 | 0x25A200 (= raw size) |
| `.pdata` VirtualSize | | 0x278 | 0x12858 | 0x12860 |
| New `.pdata` entry | 0x331858 | 0x30EA58 | zeros | `20B12600 011A0040` |
| Exception directory size | | 0x194 | 0x12858 | 0x12860 |

Why it is built this way:

- **Place of the hook:** after the lock is released, on every path through the function, and one instruction whose effect
  is easy to repeat. No other code jumps to it. [V]
- **Space:** the linker left zeros between the end of the code and the end of the section in the file. VirtualSize must
  cover them, or the loader may not load the new code.
- **`.pdata`** is the table Windows CE uses to walk the stack after an exception. Without an entry, a crash report
  through the new code would be wrong.
- **No relocations:** the program is always loaded at 0x10000, so absolute addresses are safe. [V]
- **No signature or checksum** of the file is checked on the unit. `content.md5` lists factory hashes, but I found no
  program on the unit that reads it. [I]
- **Threads:** posting takes the queue's own lock, and while holding it wakes the main loop through a global object
  (`*0x31CC14`, function +0xF8). The original handler takes the same way, and other threads in the program post here too. [I]

## Evidence

Bench, all passing:

- The added code was run in an emulator next to the original handler. Both make the same calls and build the same job.
  You can repeat this with `tools/simulate_patch.py`.
- A larger private test ran the real `OnServiceSearch`, queue and job code of the original file in the emulator.

On the unit, with the patch (logs of 20 to 22 December 2026):

- In 4 logged connections the car asked 0.6 to 0.8 s after the service list, and audio followed each time.
- Once the iPhone opened A2DP 3.8 s before the service list arrived. The patch cannot act that early, and that link stayed
  silent.

After that I used the unit daily without logging, and music worked.

## Risks and open points

- The watchdog program `WatchdogPuppy.exe` restarts the unit if `PhoneApplication` ends or its main loop hangs for more
  than 30 s. A bad patch could therefore restart the unit at every phone connection. This has not happened here. [V]
- The job always uses connection slot 1. With two phones connected at once, the behaviour is untested. [?]
- An Android phone now also gets the request earlier. Not tested with the patch. [?]
