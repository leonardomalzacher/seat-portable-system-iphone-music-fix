# iPhone connects but no Bluetooth music: fix for SEAT Portable System (Ibiza, Mii), VW maps + more (up!) and Skoda Move & Fun (Citigo)

**iPhone connects, calls work, but no music?** This is an unofficial fix for the detachable touchscreen that clips onto
the dashboard of small SEAT, Volkswagen and Skoda cars from about 2012 on. The front says **Garmin** or
**Navigon**. It shows navigation, phone, radio, music and trip data.

![Detachable Garmin touchscreen on the dashboard of a SEAT Mii](docs/images/garmin-in-seat-mii.jpg)

*This is the device, here in a SEAT Mii. The name under the screen can be **Garmin** or **Navigon**. (Photo:
[Sokrates 399](https://commons.wikimedia.org/wiki/File:SeatMiiIR1.jpg), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/),
cropped)*

| Sold as | Cars | This fix |
|---|---|---|
| **SEAT Portable System** | SEAT Ibiza, Mii | Works on my 2014 Ibiza |
| **Volkswagen maps + more** | VW up! | Not tested, please run the check |
| **Skoda Move & Fun** | Skoda Citigo | Not tested, please run the check |

The names and cars are from [Garmin's update guide][guide]. (**Do not install that update for this fix.** It deletes your
settings and can damage the unit if the power fails.) Other names people use: PID, Portable Infotainment Device, Garmin
4NSF, Navigon sat nav. Do you have this unit in another car? Run the check too: only the software version counts,
not the car or the name on the front.

[guide]: https://www.myvolkswagen.net/weatweb/feature-apps/nmu/assets/installationGuides/en/garminManual-en.pdf

**The problem:** music stays silent until you switch Bluetooth off and on a few times. Android phones are usually fine.

**The fix:** a small change (101 bytes) to one program on the unit, so that music starts by itself.

| Software on your unit | What you can do |
|---|---|
| 7.16.9 build 314 (`PhoneApplication.exe` 7.16.8 build 314) | Install the fix below |
| Anything else | Run the check. It tells you whether the fix could be adapted ([porting guide](docs/porting.md)) |

<details><summary>Deutsch / Español</summary>

**Deutsch:** iPhone verbindet sich, Telefonieren geht, aber keine Musik über Bluetooth? Inoffizielle Lösung für das
abnehmbare Navi SEAT Portable System (Ibiza, Mii), VW maps + more (up!) und Skoda Move & Fun (Citigo) von Garmin / Navigon.

**Español:** ¿El iPhone se conecta y las llamadas funcionan, pero no suena la música por Bluetooth? Solución no oficial
para el navegador extraíble SEAT Portable System (Ibiza, Mii), VW maps + more (up!) y Skoda Move & Fun (Citigo).

</details>

## Status

Works in daily use on my 2014 SEAT Ibiza with my iPhone, since December 2026. That is one car and one phone so far.

It cannot help if the iPhone opens the music connection unusually early ([details](docs/how-it-works.md#what-it-cannot-do)).
If that ever happens, switch Bluetooth off and on as before.

No other version has been tested on a real unit.

## Get the files

Click **Code > Download ZIP** on this page, then right-click the file and choose **Extract All**. Open the folder that
contains `fix.ps1`, click into the address bar, type `powershell` and press Enter. All commands below go into that
window.

## Let an AI do it

Connect the unit by USB, open this folder in an AI coding agent that can run commands, and say:

> Read AGENTS.md. My unit is plugged in. Check whether it is compatible. Don't change anything without asking me.

[AGENTS.md](AGENTS.md) contains the rules, the steps, and how to look for the same spot in other software versions.

## Check it yourself

Needs [Python](https://www.python.org/downloads/) 3.9 or newer (tick *Add python.exe to PATH* when installing, then open a
new window). Switch the unit on and connect it by USB. This only reads:

```powershell
python tools/check_unit.py
```

It finds the drive called `NAVIGON` and prints `SUPPORTED`, `PATCHED`, `PORT_POSSIBLE`, `NOT_SUPPORTED` or
`NOT_A_UNIT`. `PORT_POSSIBLE` means: another version, but the same code was found. The output contains no
personal data, so you can post it in an issue.

No Python? `powershell -ExecutionPolicy Bypass -File fix.ps1 -Drive E: status` says `ORIGINAL` if your version is the
supported one (use your drive letter).

## Install

**At your own risk.** If the phone program misbehaves, a built-in safety program restarts the whole unit.

You need Windows. Python is not needed for this part.

1. Turn **Bluetooth off on the iPhone**.
2. Switch the unit on, connect it by USB and note its drive letter (the drive is called `NAVIGON`).
3. Copy **all files** from the unit to your PC as a backup.
4. In this folder, run this with your drive letter instead of `E:` (no quotes, no backslash)

   ```powershell
   powershell -ExecutionPolicy Bypass -File fix.ps1 -Drive E: install
   ```

   Any version other than the supported one is refused. The original file is saved in the folder `backup`. Keep it.

   Continue only if you see `PATCHED.` **If there is an error or the cable came loose, do not restart the unit.**
   Connect it again and run the same command with `status`. If it says the last write was interrupted, run it with `revert`.
5. Safely eject the drive and restart the unit.
6. Turn Bluetooth on again.

To be sure the file really arrived, connect the unit again later and run the same command with `status`.

## Undo

Do this too if the unit ever restarts whenever the iPhone connects.

1. Turn Bluetooth off on the iPhone, then connect the unit.
2. Run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File fix.ps1 -Drive E: revert
   ```

3. Safely eject and restart the unit.

If you lost the `backup` folder, copy `BT\PhoneApplication.exe` from your full backup to the unit.

## Is this safe? Is it a virus?

Don't trust, check:

- There are no programs to download here, only readable scripts and source code. No Garmin files either: the script
  changes your own copy.
- The added code is 26 words long and explained line by line in [patch/cave.S](patch/cave.S).
- You can build the patched file yourself and compare the checksum:

  ```powershell
  python tools/build_patch.py "E:\BT\PhoneApplication.exe" --out out
  ```

- [docs/verify.md](docs/verify.md) shows how to assemble the source, run it in an emulator and run the tests.

| `PhoneApplication.exe` | SHA256 |
|---|---|
| original | `5BB92B9A303149B4EA2183CAAC761B6E92894F88A591528C4F07D2A830FBA5D0` |
| patched | `BF6AD983F346EFD50162E6369926F7618B7337DC18F2790F16A7A32F2D16371D` |

## How it works

On my unit, music only played if the *car* opened the music connection. If the iPhone opened it first,
the audio never started. The original software waits almost 4 seconds before it asks for music, and the iPhone often gets
in first. The patch makes the car ask right away.

| Read | For |
|---|---|
| [docs/how-it-works.md](docs/how-it-works.md) | The discovery and the fix, without code |
| [docs/reverse-engineering.md](docs/reverse-engineering.md) | Addresses, machine code, messages, log evidence |
| [docs/porting.md](docs/porting.md) | Other software versions |
| [docs/verify.md](docs/verify.md) | Building and checking everything yourself |
| [docs/logging.md](docs/logging.md) | Seeing what your unit does |

`experimental/a2dpguard` holds the source of a small helper program for that rare case. Its repair function has
only been tested in an emulator, and there is no installer.

## Help

Results from other units are very welcome, good or bad: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

[MIT](LICENSE). Do whatever you want with it, just keep the licence text. The photo has its own licence, see its caption. This covers the files in this repo, not Garmin's software.

---
Not affiliated with SEAT, Volkswagen, Skoda, Garmin, Navigon or Apple. Their names are used only to identify the device.
