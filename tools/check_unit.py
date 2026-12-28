"""Is this unit compatible? Strictly read-only.

    python tools/check_unit.py                 look for a drive called NAVIGON
    python tools/check_unit.py E:\\            use this drive (or a folder holding a backup copy of the unit)
    python tools/check_unit.py E:\\ --json     machine-readable

It opens three files (BT\\PhoneApplication.exe, BT\\BTCore.exe, BT\\nfBT.dll) and nothing else, so the output
contains no phone names, addresses, VIN or GPS data and is safe to post in a GitHub issue.

Verdict (exit code):
  SUPPORTED (0)        exactly a version with a field-tested profile, original file
  PATCHED (10)         the fix is already installed
  PORT_POSSIBLE (20)   other version, but every pattern check passes: see docs/porting.md
  NOT_SUPPORTED (21)   other version and the checks fail
  NOT_A_UNIT (30)      no BT\\PhoneApplication.exe here
"""
import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from armpe import PE, sha256  # noqa: E402
import find_sites  # noqa: E402

EXIT = {'SUPPORTED': 0, 'PATCHED': 10, 'PORT_POSSIBLE': 20, 'NOT_SUPPORTED': 21, 'NOT_A_UNIT': 30}
FILES = ('PhoneApplication.exe', 'BTCore.exe', 'nfBT.dll')


def navigon_drives():
    if os.name != 'nt':
        return [p for p in (Path('/Volumes/NAVIGON'), Path('/media') / os.environ.get('USER', '') / 'NAVIGON',
                            Path('/run/media') / os.environ.get('USER', '') / 'NAVIGON') if p.is_dir()]
    import ctypes
    out = []
    k = ctypes.windll.kernel32
    old = k.SetErrorMode(1)  # no "insert a disk" pop-ups
    mask = k.GetLogicalDrives()
    for i in range(26):
        if mask >> i & 1:
            root = '%s:\\' % chr(65 + i)
            buf = ctypes.create_unicode_buffer(261)
            if k.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0) and buf.value == 'NAVIGON':
                out.append(Path(root))
    k.SetErrorMode(old)
    return out


def inspect(root):
    bt = Path(root) / 'BT'
    exe = bt / 'PhoneApplication.exe'
    res = {'verdict': 'NOT_A_UNIT', 'files': {}, 'matched_profile': None, 'failed_checks': []}
    if not exe.is_file():
        return res
    for name in FILES:
        f = bt / name
        if f.is_file():
            d = f.read_bytes()
            try:
                ver = PE(d).version_string()
            except (ValueError, struct.error):
                ver = '(not a valid program)'
            res['files'][name] = {'sha256': sha256(d), 'size': len(d), 'version': ver}
    data = exe.read_bytes()
    h = sha256(data)
    for pf in sorted((ROOT / 'profiles').glob('*.json')):
        p = json.loads(pf.read_text(encoding='utf-8'))
        if h == p.get('sha256_patched', '').upper():
            res.update(verdict='PATCHED', matched_profile=pf.name)
            return res
        if h == p['sha256_original'].upper() and p.get('status') == 'field-tested':
            res.update(verdict='SUPPORTED', matched_profile=pf.name)
            return res
    try:
        ok, checks, _ = find_sites.analyse(data)
        res['failed_checks'] = [c['check'] + (' (%s)' % c['detail'] if c['detail'] else '') for c in checks if not c['ok']]
    except (ValueError, struct.error) as e:
        ok, res['failed_checks'] = False, [str(e)]
    res['verdict'] = 'PORT_POSSIBLE' if ok else 'NOT_SUPPORTED'
    return res


NEXT = {
    'SUPPORTED': 'You can install the fix: see "Install" in README.md.',
    'PATCHED': 'Nothing to do. The fix is already installed.',
    'PORT_POSSIBLE': 'Do NOT install the ready-made fix. Continue with docs/porting.md.',
    'NOT_SUPPORTED': 'Do not patch. Please open an issue with this output (docs/porting.md explains how to look further).',
    'NOT_A_UNIT': 'BT\\PhoneApplication.exe not found. Is this the right drive, and is the unit in USB mode?',
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('drive', nargs='?')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    root = a.drive
    if root is None:
        found = navigon_drives()
        if len(found) != 1:
            msg = ('More than one drive is called NAVIGON.' if found else
                   'No drive called NAVIGON found. Is the unit switched on, connected and in USB mode?')
            msg += ' You can also give the drive letter: python tools/check_unit.py E:'
            print(json.dumps({'verdict': 'NOT_A_UNIT', 'error': msg}) if a.json else 'VERDICT: NOT_A_UNIT\n' + msg)
            return EXIT['NOT_A_UNIT']
        root = found[0]
    elif re.fullmatch('[A-Za-z]:?', root):
        root = root[0] + ':\\'
    try:
        r = inspect(root)
    except OSError as e:
        print(json.dumps({'verdict': 'NOT_A_UNIT', 'error': e.strerror}) if a.json else 'Cannot read: %s' % e)
        return EXIT['NOT_A_UNIT']
    r['next_step'] = NEXT[r['verdict']]
    if r['verdict'] == 'SUPPORTED' and r['matched_profile'] != '7.16.8-build-314.json':
        r['next_step'] = 'Build with profiles/%s, then install with fix.ps1 -Port (docs/porting.md).' % r['matched_profile']
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        print('VERDICT: %s' % r['verdict'])
        for n, f in r['files'].items():
            print('  %-22s %-24s %s' % (n, f['version'] or '(no version)', f['sha256']))
        for c in r['failed_checks']:
            print('  failed check: %s' % c)
        print(r['next_step'])
    return EXIT[r['verdict']]


if __name__ == '__main__':
    sys.exit(main())
