"""Look into a copy of PhoneApplication.exe: find text, find who uses it, show code. Read-only.

    pip install capstone
    python tools/disasm.py FILE --text bA2DPSupport       code that uses this text, and the function it is in
    python tools/disasm.py FILE 0x19c2a8 0x19c6c4         show code, with texts and constants
    python tools/disasm.py FILE --refs 0x26b120 0x68      words and branches that point into this range
    python tools/disasm.py FILE --words 0x28002c 4        show data, for example a function table

The output for whole functions is Garmin's code: do not publish it.
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from armpe import PE, branch_target, is_branch, literal_address  # noqa: E402


class File:
    def __init__(self, data):
        self.data, self.pe = data, PE(data)
        t = self.pe.sections['.text']
        self.base, n = t['va'], min(t['vsize'], t['rsize']) // 4
        self.words = struct.unpack_from('<%dI' % n, data, t['raw'])

    def va_of(self, off):
        for s in self.pe.sections.values():
            if s['raw'] <= off < s['raw'] + s['rsize']:
                return s['va'] + off - s['raw']
        return None

    def function_start(self, va):
        """nearest 'push {.., lr}' above va"""
        for i in range((va - self.base) // 4, -1, -1):
            if self.words[i] & 0xFFFF4000 == 0xE92D4000:
                return self.base + 4 * i
        return None

    def literal_uses(self, value):
        for i, w in enumerate(self.words):
            a = literal_address(self.base + 4 * i, w)
            if a is not None and self.base <= a < self.base + 4 * len(self.words) and a % 4 == 0 \
                    and self.words[(a - self.base) // 4] == value:
                yield self.base + 4 * i

    def text(self, needle):
        b, i = needle.encode('utf-16le'), -1
        found = False
        while (i := self.data.find(b, i + 1)) >= 0:
            start = i
            while start >= 2 and 0x20 <= self.data[start - 2] < 0x7F and self.data[start - 1] == 0:
                start -= 2
            va = self.va_of(start)
            if va is None:
                continue
            found = True
            print('%#x  "%s"' % (va, self.pe.wstring(va)))
            for u in self.literal_uses(va):
                f = self.function_start(u)
                print('    used at %#x, function starts at about %s' % (u, hex(f) if f else '?'))
        return found

    def refs(self, start, size):
        n = 0
        for i, w in enumerate(self.words):
            va = self.base + 4 * i
            if is_branch(w) and start <= branch_target(va, w) < start + size and not start <= va < start + size:
                print('%#x  branch to %#x' % (va, branch_target(va, w)))
                n += 1
        for name, s in self.pe.sections.items():
            for k in range(0, min(s['vsize'], s['rsize']) - 3, 4):
                v = struct.unpack_from('<I', self.data, s['raw'] + k)[0]
                if start <= v < start + size:
                    print('%#x  word in %s = %#x' % (s['va'] + k, name, v))
                    n += 1
        print('%d references' % n)

    def show(self, start, end):
        import capstone
        md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
        for va in range(start & ~3, end, 4):
            w = self.pe.u32(va)
            ins = next(md.disasm(struct.pack('<I', w), va), None)
            txt = '%-7s %s' % (ins.mnemonic, ins.op_str) if ins else '.word'
            a = literal_address(va, w)
            if a is not None:
                try:
                    v = self.pe.u32(a)
                    s = self.pe.wstring(v) if v else ''
                    txt = '%-34s ; =%#x%s' % (txt, v, '  "%s"' % s if len(s) > 1 else '')
                except ValueError:
                    pass
            print('%08x  %08x  %s' % (va, w, txt))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('exe', type=Path)
    ap.add_argument('range', nargs='*', type=lambda x: int(x, 16), metavar='START END')
    ap.add_argument('--text')
    ap.add_argument('--refs', nargs=2, type=lambda x: int(x, 0), metavar=('START', 'SIZE'))
    ap.add_argument('--words', nargs=2, type=lambda x: int(x, 0), metavar=('START', 'COUNT'))
    a = ap.parse_args()
    try:
        f = File(a.exe.read_bytes())
        if a.text:
            if not f.text(a.text):
                print('text not found')
                return 1
        elif a.refs:
            f.refs(*a.refs)
        elif a.words:
            for k in range(a.words[1]):
                v = f.pe.u32(a.words[0] + 4 * k)
                print('+%#04x  %#010x  %s' % (4 * k, v, f.pe.section_of(v) or ''))
        elif len(a.range) == 2:
            f.show(*a.range)
        else:
            ap.error('give START END, --text, --refs or --words')
    except ImportError:
        print('ERROR: needs the disassembler package: pip install capstone', file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, struct.error) as e:
        print('ERROR: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
