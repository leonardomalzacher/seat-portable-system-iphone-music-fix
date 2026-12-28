"""Run the added code in an ARM emulator and compare it with the unit's own code. Read-only.

    pip install unicorn
    python tools/simulate_patch.py PhoneApplication.exe                     (original file + default profile)
    python tools/simulate_patch.py PhoneApplication.exe --profile my.json

1. Runs the ORIGINAL "connect music" handler and records every call it makes and the job it queues.
2. Runs the patched exit of OnServiceSearch from the hook and records the same.
3. Both must build the same job and make the same calls. Without the A2DP flag, or without memory, the patch must
   do nothing. Registers and stack must be what the original code expects afterwards.

The four called functions are replaced by recorders. This proves the added code is equivalent to the original
handler. It does not look at the file headers or at changes elsewhere in the file. It does NOT prove how the real unit, its timing or the phone behave.
"""
import argparse
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
from armpe import PE  # noqa: E402
import build_patch  # noqa: E402

STACK, HEAP, QUEUE = 0x70000000, 0x71000000, 0x72000000
JOB = HEAP + 0x100


class Machine:
    def __init__(self, data, p, flag=0, no_memory=False):
        import unicorn
        from unicorn import arm_const as c
        self.c, self.p, self.calls, self.no_memory = c, p, [], no_memory
        self.uc = uc = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
        pe = PE(data)
        top = max(s['va'] + max(s['vsize'], s['rsize']) for s in pe.sections.values())
        base = pe.image_base & ~0xFFF
        uc.mem_map(base, (top - base + 0x1FFF) & ~0xFFF)
        for s in pe.sections.values():   # like the CE loader: only VirtualSize bytes are present
            n = min(s['vsize'], s['rsize'])
            uc.mem_write(s['va'], bytes(data[s['raw']:s['raw'] + n]))
        for a in (STACK, HEAP, QUEUE):
            uc.mem_map(a, 0x10000)
        uc.mem_write(HEAP, b'\xCD' * 0x10000)          # uninitialised memory is not zero
        uc.mem_write(p['g_queue'], struct.pack('<I', QUEUE))
        self.sp = STACK + 0x8000
        uc.mem_write(self.sp, b''.join(struct.pack('<I', 0x5A000000 + i) for i in range(0x100)))   # every word differs
        uc.mem_write(self.sp + p['a2dp_flag_sp'], bytes([flag]))
        uc.reg_write(c.UC_ARM_REG_SP, self.sp)
        for i in range(13):
            uc.reg_write(c.UC_ARM_REG_R0 + i, 0x44440000 + i)
        uc.hook_add(unicorn.UC_HOOK_CODE, self._code)
        self.names = {p['f_new']: 'new', p['f_ctor']: 'ctor', p['f_addref']: 'AddRef', p['f_post']: 'post'}

    def reg(self, n):
        return self.uc.reg_read(self.c.UC_ARM_REG_R0 + n)

    def _code(self, uc, addr, size, _):
        name = self.names.get(addr)
        if not name:
            return
        r0, r1 = self.reg(0), self.reg(1)
        ret = 0
        if name == 'new':
            self.calls.append(('new', r0))
            ret = 0 if self.no_memory else JOB
        elif name == 'ctor':
            self.calls.append(('ctor', r0, r1))
            uc.mem_write(r0, struct.pack('<II', 0xBA5E0000, 0) + bytes(0x30))   # marker table, refcount 0
            ret = r0
        elif name == 'AddRef':
            self.calls.append(('AddRef', r0))
            n = struct.unpack('<I', uc.mem_read(r0, 4))[0] + 1
            uc.mem_write(r0, struct.pack('<I', n))
            ret = n
        else:
            job = struct.unpack('<I', uc.mem_read(r1, 4))[0]
            self.calls.append(('post', r0, job, bytes(uc.mem_read(job, 0x3C)).hex() if job else ''))
        # real functions may destroy these registers, so do the same
        for i in (1, 2, 3, 12):
            uc.reg_write(self.c.UC_ARM_REG_R0 + i, 0xDEAD0000 + i)
        uc.reg_write(self.c.UC_ARM_REG_R0, ret)
        uc.reg_write(self.c.UC_ARM_REG_PC, uc.reg_read(self.c.UC_ARM_REG_LR))

    def run(self, start, stop):
        self.uc.emu_start(start, stop, count=1000)
        if self.uc.reg_read(self.c.UC_ARM_REG_PC) != stop:
            raise ValueError('code did not come back to %#x' % stop)
        return self


def simulate(data, p):
    """list of (ok, description)"""
    new = build_patch.apply(data, p)
    hook, after = p['hook_va'], p['hook_va'] + 4
    res = []
    ref = Machine(data, p).run(p['connect_handler_va'], p['connect_handler_va'] + 4 * 21)
    res.append((['new', 'ctor', 'AddRef', 'post'] == [c[0] for c in ref.calls], 'original handler: new, ctor, AddRef, post'))
    on = Machine(new, p, flag=1).run(hook, after)
    res.append((on.calls == ref.calls, 'patched, music supported: same calls and byte-identical job'))
    res.append((Machine(new, p, flag=0).run(hook, after).calls == [], 'patched, no music support: nothing is queued'))
    res.append((Machine(new, p, flag=1, no_memory=True).run(hook, after).calls == [('new', 0x3C)],
                'patched, out of memory: nothing is queued'))
    for flag in (0, 1):
        a = Machine(data, p, flag=flag).run(hook, after)
        b = Machine(new, p, flag=flag).run(hook, after)
        same = all(a.reg(i) == b.reg(i) for i in range(3, 12)) and \
            a.uc.reg_read(a.c.UC_ARM_REG_SP) == b.uc.reg_read(b.c.UC_ARM_REG_SP) and \
            a.uc.mem_read(a.sp, 0x400) == b.uc.mem_read(b.sp, 0x400)
        res.append((same, 'flag=%d: r3-r11, sp and the caller\'s stack are the same as without the patch' % flag))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('exe', type=Path, help='the ORIGINAL file; the patch is applied in memory')
    ap.add_argument('--profile', type=Path, default=build_patch.DEFAULT_PROFILE)
    a = ap.parse_args()
    try:
        import unicorn
    except ImportError:
        print('ERROR: needs the emulator package: pip install unicorn', file=sys.stderr)
        return 2
    try:
        data, p = a.exe.read_bytes(), build_patch.load_profile(a.profile)
        build_patch.check_input(data, p, allow_untested=True)
        res = simulate(data, p)
    except (OSError, ValueError, KeyError, struct.error, unicorn.UcError) as e:
        print('ERROR: %s' % e, file=sys.stderr)
        return 1
    for ok, what in res:
        print('%s  %s' % ('PASS' if ok else 'FAIL', what))
    return 0 if all(ok for ok, _ in res) else 1


if __name__ == '__main__':
    sys.exit(main())
