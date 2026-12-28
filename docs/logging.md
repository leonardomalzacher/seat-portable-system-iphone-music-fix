# Seeing what your unit does

You do **not** need this to install the fix. It is for porting and for bug reports.

The unit's Bluetooth program can write a log. Turning it on needs a change to the boot script, so there is a risk: **a
syntax error in `autorunce.mscr` can stop all programs on the unit from starting.** Make a full backup first.

## How logging is switched on

`BTCore.exe` reads the registry value `LogBin` in `HKCU\Software\nFore\BTAP` when it starts. It reads **one byte**. A
normal 4-byte DWORD does not work (I tried).

When it is 1, two files grow in the hidden folder `\MN Settings`, without a size limit:

- `BTCorelog.txt`: readable events
- `BTlogBin.txt`: raw traffic with the Bluetooth module

`\MN Settings` is not visible over USB. The boot script has to copy the files to `\My Flash Disk`, which is the USB drive.

## What I added to `autorunce.mscr`

MortScript, placed before the line that starts `WatchdogPuppy.exe`. Keep the file ASCII with Windows line endings (CRLF)
and no BOM.

```
	RegWriteBinary("HKCU", "Software\nFore\BTAP", "LogBin", "01")
	If ( FileExists("\MN Settings\BTCorelog.txt") )
		MkDir("\My Flash Disk\BT_debug\")
		XCopy("\MN Settings\BT*.txt", "\My Flash Disk\BT_debug\", TRUE)
		If ( FileExists("\My Flash Disk\BT_debug\BTCorelog.txt") )
			Delete("\MN Settings\BTCorelog.txt")
			Delete("\MN Settings\BTlogBin.txt")
		EndIf
	EndIf
```

These commands ran correctly on my unit, but as part of a larger script; this short form has not been tested by itself.
The log of a drive is copied at the **next** start, so restart the unit once before connecting it to the PC.

Each start overwrites the logs from the start before, so copy them to the PC first.

Switch it off again when you are done: replace `"01"` with `"00"` and start the unit once (this also
clears the last log), then restore your original `autorunce.mscr`. Restoring the file alone may leave logging on. Delete `BT_debug` from the drive.

## Reading the log

**The raw logs are private.** They contain phone names and Bluetooth addresses. Share only this output:

```
python tools/a2dp_timeline.py BTCorelog.txt
```

It prints only known event types and ends with a summary. Example:

```
Music connections: 2
  1. at 80.0 s, opened by the PHONE, NO AUDIO until it dropped 19.3 s later
  2. at 115.5 s, opened by the CAR (car asked 3.7 s after the service list), audio after 4.1 s
```

- `opened by the PHONE, NO AUDIO` while the phone was playing: this is the fault described here.
- `car asked 0.6 to 0.8 s after the service list`: the patch is active. The original takes 3.7 s or more.
- `NO AUDIO` also appears if nobody pressed play, so note what the phone was doing.
