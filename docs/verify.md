# Check everything yourself

You need your own copy of `BT\PhoneApplication.exe` from the unit; this repo contains no Garmin files. Put it in a
folder `work` (ignored by git). Python 3.9 or newer.

**1. Read the code.** [patch/cave.S](../patch/cave.S) is the complete added code. `fix.ps1` contains the changed bytes and
nothing is downloaded.

**2. Assemble it.** Shows that the readable source gives exactly the bytes that are used:

```
python patch/verify_asm.py                     (Linux: apt install binutils-arm-none-eabi)
python patch/verify_asm.py --prefix "C:\path\to\toolchain\bin\arm-none-eabi-"
```

**3. Build the patched file** and compare the checksum with the README:

```
python tools/build_patch.py work/PhoneApplication.exe --out out
```

`fix.ps1` and this Python tool are separate implementations and give the same file.

**4. Run it in an emulator** next to the original code:

```
pip install unicorn
python tools/simulate_patch.py work/PhoneApplication.exe
```

**5. Run the tests.** They use a made-up program with the same structure, and a pretend drive in the temp folder:

```
python -m unittest discover -s tests -v
powershell -ExecutionPolicy Bypass -File tests\test_fix.ps1
```

To include your real file, set the environment variable `PHONEAPP_ORIGINAL` to its path for the first command, and add
`-Original work\PhoneApplication.exe` to the second.

**6. Build the experimental helper:** see [experimental/a2dpguard](../experimental/a2dpguard/README.md).

What none of this can show: how a real unit behaves. For that there is only the field test described in the README.
