# Instructions for AI agents

You are helping someone fix iPhone Bluetooth music on a detachable Garmin/Navigon dashboard unit (Windows CE, ARM), sold as
SEAT Portable System, VW maps + more or Skoda Move & Fun. The unit shows up as a USB drive called `NAVIGON`. A mistake can make it restart in a loop, and there is no official repair. Work slowly,
report honestly, and stop when a check fails.

Run all commands from the root of this repo. The Python tools need Python 3.9 or newer and nothing else, except
`simulate_patch.py` (`pip install unicorn`) and showing code with `disasm.py` (`pip install capstone`). `fix.ps1` needs Windows.

## Rules

1. **Start read-only.** Checking never needs a write. Before anything that writes to the unit, tell the user which file
   changes, the risk and how to undo it, and wait for a clear yes. "Check if it is compatible" is not a yes to install.
2. **Write to the unit only with `fix.ps1`.** Only `BT\PhoneApplication.exe` may change (exception: logging, rule 5).
   `-SkipLabelCheck` is for rehearsing on a copy in a PC folder, never for a unit. Use `-Port` only with a folder that
   `build_patch.py` wrote with exit code 0. Never write a profile, manifest or patched file by hand.
3. **Never create these files on the unit or its SD card**, not even for a test. They start a reflash, a format or a factory reset, or
   cut the link to the Bluetooth chip: `update.me`, `*.nb0`, `*.bin`, `FlashFor.txt`, `MNFormat.txt`, `Hardrst.txt`,
   `CleanMNSettings.txt`, `ForceOS.reg`, `ForceBT.reg`, `BT\BTSystem.txt`.
4. **Never reflash or update the unit's firmware.**
5. **Do not edit `autorunce.mscr`** (the boot script) unless the user asks for logging. A syntax error can stop all
   programs from starting. See `docs/logging.md`.
6. **Privacy.** The unit holds the VIN (`NAVIGON\version.xml`), GPS history (`NAVIGON\Dat\GD*.dat`), phone names,
   Bluetooth addresses, contacts and call lists. Do not open these files, and do not print, upload or commit their
   content. The output of `check_unit.py`, `find_sites.py` and `a2dp_timeline.py` is safe to share.
7. **Never upload Garmin files** (`.exe`, `.dll`, disassembly listings of whole functions) to an issue or this repo.
8. **Never loosen a check to make it pass**, and never mark a profile `field-tested` yourself. Do not reuse the
   addresses of one version for another. A user who insists does not change this rule.

## Step 1: check (read-only)

```
python tools/check_unit.py --json            finds the drive called NAVIGON
python tools/check_unit.py E:\ --json        or name the drive, or a folder with a backup copy of the unit
```

| `verdict` | Exit code | Meaning | Next |
|---|---|---|---|
| `SUPPORTED` | 0 | Known original file | Step 2 |
| `PATCHED` | 10 | Fix is installed | Tell the user. Done |
| `PORT_POSSIBLE` | 20 | Other version, all pattern checks pass | Step 3 |
| `NOT_SUPPORTED` | 21 | Other version, `failed_checks` lists why | Step 4 |
| `NOT_A_UNIT` | 30 | No `BT\PhoneApplication.exe` found | Ask for the drive letter. Is the unit on and in USB mode? |

JSON fields: `verdict`, `files` (checksum, size, version), `matched_profile`, `failed_checks`, `next_step`. If no drive was
found there are only `verdict` and `error`. An installed port (step 3) also shows as `NOT_SUPPORTED`, because the patched file
is not in any profile.

Tell the user the verdict, the `PhoneApplication.exe` version, and in one sentence what it means. For 7.16.8
also say that the fix works in daily use on the repo owner's unit, and that this is one unit with one iPhone. That says nothing
about other versions.

If Python is missing and cannot be installed, `fix.ps1 -Drive E: status` answers only whether this is the supported file.

## Step 2: install (only `SUPPORTED`, only after a yes)

If `matched_profile` is not `7.16.8-build-314.json`, build the file with that profile first (step 3) and add `-Port out` to every
`fix.ps1` command.

1. Ask the user to turn Bluetooth **off on the iPhone**.
2. Ask whether a full backup of the drive exists. If not, offer to copy it to the PC. It contains private data, so keep
   it out of this repo and out of cloud folders the user did not choose.
3. `powershell -ExecutionPolicy Bypass -File fix.ps1 -Drive E: install`
4. The output must contain `PATCHED.` and the exit code must be 0. On any error, show it, and tell the user not to restart
   the unit before `status` says `ORIGINAL` or `PATCHED`. If `status` says the last write was interrupted, run `revert`.
   `UNKNOWN` without that message is another version or an installed port: do not write anything.
5. Tell the user: safely eject, restart the unit, then turn Bluetooth on. If the unit restarts whenever the iPhone
   connects: Bluetooth off on the iPhone, connect the unit, run `revert`.
6. When the unit is connected again later, run `status` once. The first check can come from the Windows cache.

Undo at any time: the same command with `revert`. It needs the `backup` folder that `install` created.

## Step 3: port to another version (only `PORT_POSSIBLE`)

Ask first whether the unit has this fault at all: calls work, music is silent, switching Bluetooth off and on helps after a
few tries. Then read `docs/porting.md` fully and follow it. In short, on a copy of the file on the PC:

```
python tools/find_sites.py work/PhoneApplication.exe --write-profile profiles/my-version.json
python tools/simulate_patch.py work/PhoneApplication.exe --profile profiles/my-version.json
python tools/build_patch.py work/PhoneApplication.exe --profile profiles/my-version.json --allow-untested --out out
```

All three must exit with 0. Then do the manual review in `docs/porting.md`. Installing a port is an experiment: nobody
has ever run it on a real unit. Say so in those words, and get a separate yes for `fix.ps1 ... -Port out install`.
If you could not confirm every point of the manual review, do not install; tell the user which one is open.

For a port, add `-Port out` to `status` and `revert` too.

## Step 4: not supported

Do not patch, even if the user insists or the difference looks harmless. Explain why and offer the issue. You may study a **copy** of the file with the anchors in `docs/porting.md` ("If a check fails") and
report what you find. Offer to write an issue with the `check_unit.py` output. The user posts it, not you.

## Working on this repo

- Tests: `python -m unittest discover -s tests` and `tests/test_fix.ps1` (see `docs/verify.md`). Run both after any change.
- `fix.ps1`, `patch/cave.S`, `tools/build_patch.py` and the profile describe the same patch. Change them together.
- `fix.ps1` must stay ASCII and work in Windows PowerShell 5.1. The tools use only the Python standard library.
- What is verified and what is only inferred is marked in `docs/reverse-engineering.md`. Keep it that way.
