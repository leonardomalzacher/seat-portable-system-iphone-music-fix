# Porting to another software version

For units where `check_unit.py` says `PORT_POSSIBLE`. If it says `NOT_SUPPORTED`, only the last section, "If a check fails",
applies to you.

**Nobody has run a port on a real unit yet.** The tools can show that the patch *fits* your file. They cannot show that
your version has the same fault, or that the unit will behave. The worst expected case is a unit that restarts whenever
the phone connects, until you revert.

## 0. Does your unit have this fault at all?

Same symptom: calls work, music is silent, switching Bluetooth off and on helps after a few tries. Better: a log that
shows it ([logging.md](logging.md)). A port makes no sense for a different fault.

## 1. Work on a copy

Copy all files of the unit to the PC and keep that backup. It contains private data (VIN, GPS history, contacts), so keep it
outside this repo and outside cloud folders. Then copy `BT\PhoneApplication.exe` into a folder `work` in this
repo (it is ignored by git; never commit or upload it).

## 2. Find the places

```
python tools/find_sites.py work/PhoneApplication.exe --write-profile profiles/my-version.json
```

The finder uses no fixed addresses. It searches for the machine code of the two functions described in
[reverse-engineering.md](reverse-engineering.md) and checks them against the text strings they use. A profile is only
written if every check passes. Its status is `untested`.

## 3. Test and build

```
python tools/simulate_patch.py work/PhoneApplication.exe --profile profiles/my-version.json
python tools/build_patch.py work/PhoneApplication.exe --profile profiles/my-version.json --allow-untested --out out
```

`simulate_patch.py` needs `pip install unicorn`. All lines must say `PASS`, and all commands must exit with 0. If the addresses
equal those of 7.16.8, your version is still untested.

## 4. Review by hand

Use `tools/disasm.py` (needs `pip install capstone`) or Ghidra (language `ARM:LE:32:v4`, base address from the profile):

```
python tools/disasm.py work/PhoneApplication.exe <function_va> <hook_va + 0x30>     code with texts and constants
python tools/disasm.py work/PhoneApplication.exe --text bA2DPSupport                who uses a text
python tools/disasm.py work/PhoneApplication.exe --words <vt_job> 3                 the job's function table
python tools/disasm.py work/PhoneApplication.exe --refs <cave_va> 0x68              who points into the new code
```

Confirm each point. If you cannot confirm one, stop. The values in brackets are from 7.16.8, for comparison only.

1. `hook_va` lies in the function that uses the texts `CBTMDLLAccess::OnServiceSearch [lpAddr: ` and ` | bA2DPSupport: `.
2. The value logged as `bA2DPSupport` is the byte at `[sp + a2dp_flag_sp]`. It is set to 0 before any branch that can
   reach the hook. The function that gets its address only reads it. (It is called through the phone object's
   function table, entry 0x124, at 0x19C3B4. The phone's table is at 0x280EB0, the function is 0x2D56C.)
3. On **every** path to the hook, the lock taken at the start has been released.
4. After the hook, `r0`, `r1`, `r2`, `r12`, `lr` and the flags are written before they are read.
5. `connect_handler_va` is the branch for command **8**: it stores **1** at job `+0x38`. The text `ACBTC_DO_CONNECT` is used
   twice; the other branch (command 0xC) stores 2 and uses another function table.
6. The job's `Do` function (third entry of the table: the word at `vt_job + 8`; 0x6C8D8) checks before it connects: a phone is
   present, A2DP is not already at state 4 or higher (call to entry +0xF4, compared with 4), and for device type 3 = phone,
   HFP is at state 3 or higher (entry +0xE8, compared with 3).
7. `f_post` takes over the caller's reference (it releases the pointer it was given).
8. Nothing refers to the space used by the new code: `--refs` on the original file reports 0 references.

## 5. Try it on the unit

Only if every command in steps 2 and 3 exited with 0, every point in step 4 is confirmed, a full backup exists, and the owner
accepts the risk:

1. Bluetooth **off** on the phone. Connect the unit.
2. `powershell -ExecutionPolicy Bypass -File fix.ps1 -Drive E: -Port out install`
3. Eject, restart, wait two minutes. The phone screen must open normally.
4. Parked, turn Bluetooth on. Watch for a restart in the first minute.
5. Test music, a call, and music again after the call. Then reconnect about ten times.
6. When the unit is connected again, run the command with `status`. It must say `PATCHED`.

Without `-Port out`, `fix.ps1` calls a port `UNKNOWN`, and `check_unit.py` calls it `NOT_SUPPORTED`. That is normal.

Undo: Bluetooth off, connect, and the same command with `revert` instead of `install`. Keep both the `out` and the
`backup` folder; `revert` needs them.

## 6. Share the result

See [CONTRIBUTING.md](../CONTRIBUTING.md). A profile contains only addresses and checksums, no Garmin code.

## If a check fails

The pattern checks are strict on purpose. A different compiler version is enough to fail them. **Do not
change them, and do not patch**, even if the difference looks harmless. Find out what is different and report it. A maintainer
can then add the variant with a test, and you start again at step 2.

How to look: the finder prints the address and the found and expected instruction. `EPILOGUE`, `FLAGS` and `CONNECT_JOB` in
`tools/find_sites.py` explain each expected instruction. To find a function from its text, run
`python tools/disasm.py work/PhoneApplication.exe --text <anchor>` and then show the code from the function start it prints.

| Anchor | Leads to |
|---|---|
| `OnServiceSearch`, `bA2DPSupport` | The function to hook, through references to the log text |
| `ACBTC_DO_CONNECT` | The handler that builds the job. Two uses; the right one stores 1 at `+0x38` |
| `EstablishSLCPairedDeviceAt` | The function that finally asks for the connection |
| `AddWaitForConnectingDevice` | The list of wanted connections (duplicate check) |

| Failed check | Likely meaning |
|---|---|
| `... found exactly once (0 found)` for both functions | Different program or compiler. Start from the anchors |
| `OnServiceSearch` found, `end of OnServiceSearch has the known shape` fails | Already patched, the same instructions in another order, or different cleanup code |
| `enough unused zero space after the code` | Already patched, or no room. The code would need another place |
| `program always loads at a fixed address` | Absolute addresses in the added code are not safe |
| `no other code jumps to the hook` | Can be a false alarm (data that looks like a branch). Check the listed address |

If the log text exists but the message `ACBTC_DO_CONNECT` does not, the version works differently and this patch does not
apply.
