"""Assemble patch/cave.S with the GNU assembler and compare it with the bytes the patch really uses.

    python patch/verify_asm.py [--profile profiles/x.json] [--prefix path/to/arm-none-eabi-]

Needs GNU binutils for ARM ("Arm GNU Toolchain", or the Debian/Ubuntu package binutils-arm-none-eabi).
Exit code 0 = identical.
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import build_patch  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--profile', type=Path, default=build_patch.DEFAULT_PROFILE)
    ap.add_argument('--prefix', default='arm-none-eabi-')
    a = ap.parse_args()
    p = build_patch.load_profile(a.profile)
    names = ('f_new', 'f_ctor', 'f_addref', 'f_post', 'vt_job', 'g_queue', 'hook_word', 'a2dp_flag_sp')
    syms = [x for n in names for x in ('--defsym', '%s=%#x' % (n, p[n]))]
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        try:
            subprocess.run([a.prefix + 'as', '--defsym', 'a2dp_flag_sp=%d' % p['a2dp_flag_sp'],
                            '-o', str(t / 'cave.o'), str(ROOT / 'patch' / 'cave.S')], check=True)
            subprocess.run([a.prefix + 'ld', '-Ttext=%#x' % p['cave_va'], '-e', 'cave', *syms,
                            '-o', str(t / 'cave.elf'), str(t / 'cave.o')], check=True)
            subprocess.run([a.prefix + 'objcopy', '-O', 'binary', '-j', '.text', str(t / 'cave.elf'), str(t / 'cave.raw')],
                           check=True)
        except (OSError, subprocess.CalledProcessError) as e:
            print('ERROR: could not assemble: %s' % e, file=sys.stderr)
            return 2
        got = (t / 'cave.raw').read_bytes()
    want = build_patch.build_cave(p)
    print('assembled: %s\npatch    : %s' % (got.hex().upper(), want.hex().upper()))
    print('IDENTICAL' if got == want else 'DIFFERENT')
    return 0 if got == want else 1


if __name__ == '__main__':
    sys.exit(main())
