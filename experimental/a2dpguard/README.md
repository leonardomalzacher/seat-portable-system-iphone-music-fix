# A2dpGuard (experimental, source only)

A small Windows CE program that watches the unit's Bluetooth broadcasts. If a music connection is up, the phone
says it is playing, and no audio stream starts within 7 seconds, it disconnects the music link and lets the car
open it again.

**Not proven on hardware.** On a real unit it has only run once, for about a minute, on a connection that
worked. The reconnect and the rule "do nothing during a call" have only been tested in an emulator.

By default it only writes a log. It acts only if `act.txt` exists in `\My Flash Disk\A2dpGuard\`, and exits at
once if `disable.txt` exists there. The log masks all but the last two bytes of Bluetooth addresses in
the messages it knows; do not post it publicly. After three minutes without a crash it writes `proven.txt` and logs "started at
every boot from now on". That refers to a start script which is not included; the file is only a marker.

## Build

Needs the [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads) (`arm-none-eabi`) and
Python 3.9 or newer:

```
python build.py
python build.py --prefix "C:\path\to\toolchain\bin\arm-none-eabi-"
```

With release 13.2.Rel1 the result is byte-identical to the file used on my unit.

A crash in this program restarts the unit unless it is listed under `[NoResetAfterException]` in
`ErrorReporter.ini`. Do not start it from the boot script without protection against a restart loop.