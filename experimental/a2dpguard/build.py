"""Build A2dpGuard.exe from source.

    python build.py [--prefix path/to/arm-none-eabi-] [--out build]

Needs the Arm GNU Toolchain (arm-none-eabi). With release 13.2.Rel1 the result is byte-identical to the file used
on my unit. Other compiler versions give a different checksum.
"""
import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KNOWN = '56F945ED9D66B05547466B2A176951C10E45A3DE1E6ABF69DCD8F88D4E749262'
FLAGS = '''-marm -march=armv4t -mfloat-abi=soft -Os -ffreestanding -fno-builtin -nostdlib -fshort-wchar -fno-short-enums
-fno-common -ffunction-sections -fdata-sections -fno-exceptions -fno-unwind-tables -fno-asynchronous-unwind-tables
-mno-unaligned-access -Wall -Wextra -Wno-unused-parameter -std=gnu11 -static -Wl,--gc-sections
-Wl,--no-wchar-size-warning -Wl,-e,WinMainCRTStartup'''.split()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--prefix', default='arm-none-eabi-')
    ap.add_argument('--out', type=Path, default=HERE / 'build')
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    elf, exe, src = a.out / 'a2dpguard.elf', a.out / 'A2dpGuard.exe', HERE / 'src'
    try:
        subprocess.run([a.prefix + 'gcc', *FLAGS, '-T' + str(src / 'wince.ld'), str(src / 'a2dpguard.c'), str(src / 'rt.c'),
                        '-o', str(elf), '-lgcc'], check=True)
        subprocess.run([sys.executable, str(HERE / 'elf2pe.py'), str(elf), str(exe)], check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        print('ERROR: %s' % e, file=sys.stderr)
        return 1
    h = hashlib.sha256(exe.read_bytes()).hexdigest().upper()
    print('%s\nSHA256 %s (%s)' % (exe, h, 'identical to my build' if h == KNOWN else 'differs from my build'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
