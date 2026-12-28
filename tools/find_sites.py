"""Find the places the patch needs in ANY build of PhoneApplication.exe. Read-only.

    python tools/find_sites.py PhoneApplication.exe
    python tools/find_sites.py PhoneApplication.exe --write-profile profiles/my-version.json

It does not use fixed addresses. It searches for the machine-code patterns of two functions and cross-checks
them against the text strings they use. Every check must pass; there is no "probably fine".

Exit code: 0 = all checks passed, 1 = at least one check failed (do not patch), 2 = file not usable.
A profile written here is marked "untested". See docs/porting.md for what has to happen next.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from armpe import (PE, branch_target, exact, find_all, is_branch, literal_address, match, sha256)  # noqa: E402

CAVE_SIZE = 0x68
BL = (0xEB000000, 0xFF000000)
LDR_R3_PC = (0xE59F3000, 0xFFFFF000)

# OnServiceSearch: "if (services & 0x20) a2dp = 1; if (services & 0x40) avrcp = 1;"
FLAGS = [
    (0xE3100020, 0xFFF0FFFF),   # tst   rS, #0x20
    (0x13A00001, 0xFFFF0FFF),   # movne rX, #1
    (0x15CD0000, 0xFFFF0000),   # strbne rX, [sp, #a2dp]
    (0xE59D0000, 0xFFFFF000),   # ldr   r0, [sp, #..]
    (0xE3100040, 0xFFF0FFFF),   # tst   rS, #0x40
    (0x13A00001, 0xFFFF0FFF),   # movne rX, #1
    (0x15CD0000, 0xFFFF0000),   # strbne rX, [sp, #avrcp]
]
# End of OnServiceSearch. The hook replaces the third instruction. The rest is matched because it proves
# that r0-r2, r12, lr and the flags are not used after the hook.
EPILOGUE = [
    (0xE59F0000, 0xFFFFF000),   # ldr   r0, =lock
    BL,                         # bl    Leave(lock)
    (0xE59D3000, 0xFFFFF000),   # ldr   r3, [sp, #..]      <- hook
    exact(0xE3130103),          # tst   r3, #0xC0000000
    exact(0x13A03001),          # movne r3, #1
    exact(0x03A03000),          # moveq r3, #0
    exact(0xE21330FF),          # ands  r3, r3, #0xff
    (0x059D0000, 0xFFFFF000),   # ldreq r0, [sp, #..]
    (0x0B000000, 0xFF000000),   # bleq  free
    (0xE59D0000, 0xFFFFF000),   # ldr   r0, [sp, #..]
    BL,                         # bl    free
    (0xE28DD000, 0xFFFFF000),   # add   sp, sp, #..
    (0xE8BD8000, 0xFFFF8000),   # pop   {.., pc}
]
# ACBTC_DO_CONNECT handler: build the "connect music" job and put it in the command queue
CONNECT_JOB = [
    exact(0xE3A0003C),          # mov   r0, #0x3c
    BL,                         # bl    operator new
    exact(0xE1B04000),          # movs  r4, r0
    (0x0A000000, 0xFF000000),   # beq   ..
    exact(0xE3A01000),          # mov   r1, #0
    exact(0xE1A00004),          # mov   r0, r4
    BL,                         # bl    command constructor
    LDR_R3_PC,                  # ldr   r3, =job vtable
    exact(0xE3A02001),          # mov   r2, #1
    exact(0xE5842038),          # str   r2, [r4, #0x38]
    exact(0xE5843000),          # str   r3, [r4]
    (0xEA000000, 0xFF000000),   # b     ..
    exact(0xE3A04000),          # mov   r4, #0
    exact(0xE3540000),          # cmp   r4, #0
    exact(0x12840004),          # addne r0, r4, #4
    (0xE58D4000, 0xFFFFF000),   # str   r4, [sp, #..]
    (0x1B000000, 0xFF000000),   # blne  AddRef
    (0xE28D1000, 0xFFFFF000),   # add   r1, sp, #..
    LDR_R3_PC,                  # ldr   r3, =queue pointer
    exact(0xE5930000),          # ldr   r0, [r3]
    BL,                         # bl    post
]


class Finder:
    def __init__(self, data):
        self.pe = PE(data)
        self.checks = []
        self.profile = {}
        t = self.pe.sections.get('.text')
        if not t:
            raise ValueError('no .text section')
        self.base = t['va']
        n = min(t['vsize'], t['rsize']) // 4
        self.words = struct.unpack_from('<%dI' % n, data, t['raw'])

    def check(self, ok, what, detail=''):
        self.checks.append({'ok': bool(ok), 'check': what, 'detail': detail if isinstance(detail, str) else ''})
        return bool(ok)

    def va(self, i):
        return self.base + 4 * i

    def literal(self, i):
        a = literal_address(self.va(i), self.words[i])
        try:
            return self.pe.u32(a) if a is not None else None
        except ValueError:
            return None

    def target(self, i):
        return branch_target(self.va(i), self.words[i])

    def strings_used(self, first, last):
        """text strings loaded through the literal pool by instructions first..last"""
        out = set()
        for i in range(max(first, 0), min(last, len(self.words))):
            v = self.literal(i)
            if v:
                s = self.pe.wstring(v)
                if len(s) > 5:
                    out.add(s)
        return out

    def run(self):
        pe, w = self.pe, self.words
        self.check(pe.machine == 0x1C2, 'program is for ARM (Windows CE)', hex(pe.machine))
        self.check(pe.characteristics & 1, 'program always loads at a fixed address (relocations stripped)')
        self._service_search()
        self._connect_job()
        self._cave()
        ok = all(c['ok'] for c in self.checks)
        if ok:
            hook = self.profile['hook_va']
            hits = [self.va(i) for i, x in enumerate(w) if is_branch(x) and self.target(i) in (hook, hook + 4)]
            ok = self.check(not hits, 'no other code jumps to the hook', ', '.join(map(hex, hits)))
        return ok

    def _service_search(self):
        w = self.words
        sites = []
        for i in find_all(w, FLAGS):
            end = next((j for j in range(i, min(i + 1200, len(w))) if w[j] & 0xFFFF8000 == 0xE8BD8000), None)
            start = next((j for j in range(i, max(i - 200, 0), -1) if w[j] & 0xFFFF4000 == 0xE92D4000), None)
            if start is None or end is None:
                continue
            if any('OnServiceSearch' in s for s in self.strings_used(start, end)):
                sites.append((start, i, end))
        if not self.check(len(sites) == 1, 'OnServiceSearch found exactly once', '%d found' % len(sites)):
            return
        start, i, end = sites[0]
        self.check(w[i] & 0xF0000 == w[i + 4] & 0xF0000 and w[i + 3] >> 12 & 0xF == 0,
                   'both service bits are tested on the same value')
        flag = w[i + 2] & 0xFFF
        e = end - len(EPILOGUE) + 1
        bad = ['%#x: found %08X, expected %08X (mask %08X)' % (self.va(e + k), w[e + k], v, m)
               for k, (v, m) in enumerate(EPILOGUE) if w[e + k] & m != v]
        if not self.check(not bad, 'end of OnServiceSearch has the known shape',
                          'function %#x to %#x. %s' % (self.va(start), self.va(end), '; '.join(bad)) if bad else ''):
            self.check(False, 'NOT RUN: lock, flag, stack and jump checks for the hook')
            return
        locks = [self.literal(j) for j in range(start, i) if w[j] & 0xFFFFF000 == 0xE59F0000 and match(w, j + 1, [BL])]
        self.check(self.literal(e) in locks, 'hook sits right after the lock taken at the start is released')
        # Nothing between the flag test and the hook may write the flag again or move the stack pointer.
        # Writes through another register are not seen here; docs/porting.md, step 4, covers them.
        body = w[i:e + 2]
        self.check(not any(x & 0x0FFF0FFF == 0x05CD0000 | flag                                        # strb
                           or x & 0x0FFF0000 == 0x058D0000 and x & 0xFFC == flag & 0xFFC              # str
                           or x & 0x0FFF00F0 == 0x01CD00B0 and (x >> 4 & 0xF0 | x & 0xE) == flag & 0xFE   # strh
                           for x in body[7:]),
                   'the "music supported" flag is not changed again before the hook')
        moves_sp = [x for x in body if (x >> 26 & 3 == 0 and x >> 12 & 0xF == 13 and x >> 23 & 3 != 2)
                    or x & 0x0E2F0000 == 0x082D0000                                                   # push, pop
                    or x >> 26 & 3 == 1 and (x >> 16 & 0xF == 13 and x & 0x01200000 != 0x01000000
                                             or x & 0x0010F000 == 0x0010D000)]                        # ldr/str with sp!
        self.check(not moves_sp, 'the stack pointer does not move before the hook')
        self.profile.update(function_va=self.va(start), hook_va=self.va(e + 2), hook_word=w[e + 2], a2dp_flag_sp=flag)

    def _connect_job(self):
        w = self.words
        sites = [i for i in find_all(w, CONNECT_JOB)
                 if any('ACBTC_DO_CONNECT' in s for s in self.strings_used(i - 16, i))]
        if not self.check(len(sites) == 1, 'ACBTC_DO_CONNECT handler found exactly once', '%d found' % len(sites)):
            return
        i = sites[0]
        p = dict(f_new=self.target(i + 1), f_ctor=self.target(i + 6), vt_job=self.literal(i + 7),
                 f_addref=self.target(i + 16), g_queue=self.literal(i + 18), f_post=self.target(i + 20))
        self.check(all(self.pe.section_of(p[k]) == '.text' for k in ('f_new', 'f_ctor', 'f_addref', 'f_post')),
                   'the four called functions are inside the program code')
        slots = []
        if p['vt_job'] and self.pe.section_of(p['vt_job']) == '.rdata':
            slots = [self.pe.u32(p['vt_job'] + 4 * k) for k in range(3)]
        self.check(slots and all(self.pe.section_of(s) == '.text' and s % 4 == 0 for s in slots),
                   'the job has a valid function table', '+8 = Do = %#x' % slots[2] if slots else '')
        self.check(p['g_queue'] and self.pe.section_of(p['g_queue']) == '.data', 'the queue pointer is a global variable')
        self.profile.update(p, connect_handler_va=self.va(i))

    def _cave(self):
        pe, d = self.pe, self.pe.data
        t = pe.sections['.text']
        cave = (t['va'] + t['vsize'] + 15) & ~15
        o = t['raw'] + cave - t['va']
        room = t['raw'] + t['rsize'] - o
        self.check(room >= CAVE_SIZE and not any(d[o:o + CAVE_SIZE]), 'enough unused zero space after the code',
                   '%d bytes' % max(room, 0))
        nxt = min((s['va'] for s in pe.sections.values() if s['va'] > t['va']), default=None)
        self.check(nxt is not None and t['va'] + t['rsize'] <= nxt, 'the enlarged code section does not overlap the next one')
        p = pe.sections.get('.pdata')
        if not self.check(p is not None, 'function table (.pdata) exists'):
            return
        rva, size = struct.unpack_from('<II', d, pe.exception_dir)
        end = p['raw'] + p['vsize']
        self.check(rva == p['rva'] and size == p['vsize'] and size % 8 == 0, 'function table size is consistent')
        self.check(p['vsize'] + 8 <= p['rsize'] and not any(d[end:end + 8]), 'function table has room for one entry')
        begins = [struct.unpack_from('<I', d, p['raw'] + k)[0] for k in range(0, p['vsize'], 8)]
        self.check(begins == sorted(begins) and begins and begins[-1] < cave, 'the new entry keeps the function table sorted')
        self.profile.update(cave_va=cave)


HEX_KEYS = ('function_va', 'hook_va', 'hook_word', 'cave_va', 'connect_handler_va', 'f_new', 'f_ctor', 'f_addref',
            'f_post', 'vt_job', 'g_queue')


def analyse(data):
    """returns (all checks passed, list of checks, profile dict)"""
    f = Finder(data)
    ok = f.run()
    prof = {'name': '', 'file_version': f.pe.version_string(), 'status': 'untested', 'sha256_original': sha256(data),
            'image_base': hex(f.pe.image_base)}
    prof.update({k: hex(f.profile[k]) for k in HEX_KEYS if k in f.profile})
    if 'a2dp_flag_sp' in f.profile:
        prof['a2dp_flag_sp'] = f.profile['a2dp_flag_sp']
    return ok, f.checks, prof


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('exe', type=Path)
    ap.add_argument('--write-profile', type=Path, metavar='FILE')
    ap.add_argument('--json', action='store_true', help='machine-readable output')
    a = ap.parse_args()
    try:
        ok, checks, prof = analyse(a.exe.read_bytes())
    except (OSError, ValueError, struct.error) as e:
        print(json.dumps({'ok': False, 'error': str(e)}) if a.json else 'ERROR: %s' % e)
        return 2
    if a.json:
        print(json.dumps({'ok': ok, 'checks': checks, 'profile': prof}, indent=2))
    else:
        for c in checks:
            print('%s  %s%s' % ('PASS' if c['ok'] else 'FAIL', c['check'], '  (%s)' % c['detail'] if c['detail'] else ''))
        print()
        for k, v in prof.items():
            print('  %-20s %s' % (k, v))
        print('\nRESULT: %s' % ('all checks passed' if ok else 'NOT PATCHABLE with this tool. Do not patch this file.'))
    if a.write_profile and ok:
        if a.write_profile.exists():
            print('ERROR: %s already exists, not overwriting it' % a.write_profile, file=sys.stderr)
            return 2
        prof['name'] = a.write_profile.stem
        a.write_profile.write_text(json.dumps(prof, indent=2) + '\n', encoding='utf-8')
        print('profile written: %s (status: untested)' % a.write_profile, file=sys.stderr)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
