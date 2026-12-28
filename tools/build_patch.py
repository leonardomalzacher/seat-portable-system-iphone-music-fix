"""Build the patched PhoneApplication.exe from your own original and a profile. Never touches the unit.

    python tools/build_patch.py PhoneApplication.exe --out out
    python tools/build_patch.py PhoneApplication.exe --out out --profile profiles/my-version.json --allow-untested
    python tools/build_patch.py --list-changes PhoneApplication.exe      (print the byte changes, write nothing)

Writes <out>/PhoneApplication.patched.exe and <out>/manifest.json (used by "fix.ps1 -Port <out>").
Before patching, it runs find_sites.py on the file and requires the result to equal the profile.
The added code is documented instruction by instruction in patch/cave.S.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from armpe import PE, enc_branch, enc_ldr_pc, sha256  # noqa: E402
import find_sites  # noqa: E402

DEFAULT_PROFILE = ROOT / 'profiles' / '7.16.8-build-314.json'
ADDRESS_KEYS = find_sites.HEX_KEYS


def load_profile(path):
    p = json.loads(Path(path).read_text(encoding='utf-8'))
    for k in ADDRESS_KEYS + ('image_base',):
        p[k] = int(p[k], 16)
    return p


def build_cave(p):
    """machine code of the added function (same as patch/cave.S)"""
    c = p['cave_va']
    out, lit0, lit1 = c + 0x54, c + 0x60, c + 0x64
    words = [
        0xE92D4038,                                 # push  {r3, r4, r5, lr}
        0xE5DD3000 | (p['a2dp_flag_sp'] + 0x10),    # ldrb  r3, [sp, #flag + 16]
        0xE3530000,                                 # cmp   r3, #0
        enc_branch(c + 0x0C, out, cond=0),          # beq   out
        0xE3A0003C,                                 # mov   r0, #0x3c
        enc_branch(c + 0x14, p['f_new'], True),     # bl    operator new
        0xE1B04000,                                 # movs  r4, r0
        enc_branch(c + 0x1C, out, cond=0),          # beq   out
        0xE3A01000,                                 # mov   r1, #0
        enc_branch(c + 0x24, p['f_ctor'], True),    # bl    command constructor
        enc_ldr_pc(c + 0x28, 3, lit0),              # ldr   r3, =job vtable
        0xE3A02001,                                 # mov   r2, #1
        0xE5842038,                                 # str   r2, [r4, #0x38]
        0xE5843000,                                 # str   r3, [r4]
        0xE2840004,                                 # add   r0, r4, #4
        enc_branch(c + 0x3C, p['f_addref'], True),  # bl    AddRef
        0xE58D4000,                                 # str   r4, [sp]
        enc_ldr_pc(c + 0x44, 3, lit1),              # ldr   r3, =queue pointer
        0xE5930000,                                 # ldr   r0, [r3]
        0xE1A0100D,                                 # mov   r1, sp
        enc_branch(c + 0x50, p['f_post'], True),    # bl    post
        0xE8BD4038,                                 # out: pop {r3, r4, r5, lr}
        p['hook_word'],                             # the original instruction that the hook replaced
        0xE12FFF1E,                                 # bx    lr
        p['vt_job'],
        p['g_queue'],
    ]
    return struct.pack('<%dI' % len(words), *words)


def changes(data, p):
    """list of (what, file offset, old bytes, new bytes)"""
    pe = PE(data)
    t, pd = pe.sections['.text'], pe.sections['.pdata']
    cave = build_cave(p)

    def u32(v):
        return struct.pack('<I', v)
    entry = struct.pack('<II', p['cave_va'], 1 | (len(cave) // 4) << 8 | 1 << 30)
    return [
        ('hook in OnServiceSearch', pe.offset(p['hook_va']), u32(p['hook_word']),
         u32(enc_branch(p['hook_va'], p['cave_va'], True))),
        ('added code', t['raw'] + p['cave_va'] - t['va'], bytes(len(cave)), cave),
        ('.text VirtualSize', t['header'] + 8, u32(t['vsize']), u32(t['rsize'])),
        ('.pdata VirtualSize', pd['header'] + 8, u32(pd['vsize']), u32(pd['vsize'] + 8)),
        ('.pdata entry', pd['raw'] + pd['vsize'], bytes(8), entry),
        ('exception directory size', pe.exception_dir + 4, u32(pd['vsize']), u32(pd['vsize'] + 8)),
    ]


def apply(data, p):
    out = bytearray(data)
    for what, off, old, new in changes(data, p):
        if out[off:off + len(old)] != old:
            raise ValueError('unexpected bytes for "%s" at file offset %#x' % (what, off))
        out[off:off + len(new)] = new
    return bytes(out)


def check_input(data, p, allow_untested):
    if sha256(data) != p['sha256_original'].upper():
        raise ValueError('this file is not the one the profile was made for\n  file    %s\n  profile %s'
                         % (sha256(data), p['sha256_original']))
    if p.get('status') != 'field-tested' and not allow_untested:
        raise ValueError('the profile is marked "%s". Read docs/porting.md, then use --allow-untested'
                         % p.get('status'))
    ok, checks, found = find_sites.analyse(data)
    if not ok:
        raise ValueError('find_sites.py checks failed: ' + '; '.join(c['check'] for c in checks if not c['ok']))
    for k in ADDRESS_KEYS:
        if int(found[k], 16) != p[k]:
            raise ValueError('profile and file disagree about %s (%#x / %s)' % (k, p[k], found[k]))
    if found['a2dp_flag_sp'] != p['a2dp_flag_sp']:
        raise ValueError('profile and file disagree about a2dp_flag_sp')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('exe', type=Path, help='your ORIGINAL PhoneApplication.exe (a copy on the PC)')
    ap.add_argument('--out', type=Path)
    ap.add_argument('--profile', type=Path, default=DEFAULT_PROFILE)
    ap.add_argument('--allow-untested', action='store_true')
    ap.add_argument('--list-changes', action='store_true')
    a = ap.parse_args()
    if not a.out and not a.list_changes:
        ap.error('--out or --list-changes is needed')
    try:
        data = a.exe.read_bytes()
        p = load_profile(a.profile)
        check_input(data, p, a.allow_untested)
        new = apply(data, p)
        for what, off, old, nb in changes(data, p):
            print('%-26s offset %#08x  %s -> %s' % (what, off, old.hex().upper() if len(old) <= 8 else '%d zero bytes' % len(old),
                                                    nb.hex().upper()))
        print('bytes changed: %d' % sum(x != y for x, y in zip(data, new)))
        print('original SHA256: %s\npatched  SHA256: %s' % (sha256(data), sha256(new)))
        want = p.get('sha256_patched')
        if want and want.upper() != sha256(new):
            raise ValueError('result does not match sha256_patched in the profile')
        if a.out:
            o = a.out.resolve()
            if o == a.exe.resolve().parent or any((d / 'BT').exists() or d.name == 'BT' for d in (o, *o.parents)):
                raise ValueError('--out must be a folder on the PC, not on the unit and not the folder of the original')
            old = o / 'manifest.json'
            if old.exists() and json.loads(old.read_text(encoding='utf-8')).get('sha256_patched') != sha256(new):
                raise ValueError('%s already holds another port, choose a new folder' % a.out)
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / 'PhoneApplication.patched.exe').write_bytes(new)
            (a.out / 'manifest.json').write_text(json.dumps({
                'profile': p['name'], 'file_version': p['file_version'], 'status': p['status'],
                'sha256_original': sha256(data), 'sha256_patched': sha256(new)}, indent=2) + '\n', encoding='utf-8')
            print('written to %s' % a.out)
    except (OSError, ValueError, KeyError, struct.error) as e:
        print('ERROR: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
