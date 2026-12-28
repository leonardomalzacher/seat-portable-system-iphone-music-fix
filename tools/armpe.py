"""Small helpers shared by the tools: a PE reader, ARM encoders and masked pattern matching.

Standard library only. Nothing in here writes files.
"""
import hashlib
import struct


def sha256(data):
    return hashlib.sha256(bytes(data)).hexdigest().upper()


class PE:
    """Just enough of the PE format for the Windows CE ARM programs on the unit."""

    def __init__(self, data):
        self.data = data
        if len(data) < 0x100 or data[:2] != b'MZ':
            raise ValueError('not a Windows program (no MZ header)')
        self.nt = struct.unpack_from('<I', data, 0x3C)[0]
        if self.nt + 0xF8 > len(data) or data[self.nt:self.nt + 4] != b'PE\0\0':
            raise ValueError('not a Windows program (no PE header)')
        self.machine, nsec = struct.unpack_from('<HH', data, self.nt + 4)
        opt_size, self.characteristics = struct.unpack_from('<HH', data, self.nt + 20)
        self.opt = self.nt + 24
        if struct.unpack_from('<H', data, self.opt)[0] != 0x10B:
            raise ValueError('not a 32-bit PE file')
        self.image_base = struct.unpack_from('<I', data, self.opt + 28)[0]
        self.exception_dir = self.opt + 96 + 8 * 3   # file offset of DataDirectory[EXCEPTION]
        self.sections = {}
        for i in range(nsec):
            h = self.opt + opt_size + 40 * i
            name = data[h:h + 8].rstrip(b'\0').decode('latin-1')
            vsize, rva, rsize, raw = struct.unpack_from('<IIII', data, h + 8)
            if raw + rsize > len(data):
                raise ValueError('section %s is cut off (damaged or partial file)' % name)
            self.sections[name] = {'header': h, 'va': self.image_base + rva, 'rva': rva,
                                   'vsize': vsize, 'raw': raw, 'rsize': rsize}

    def section_of(self, va):
        for name, s in self.sections.items():
            if s['va'] <= va < s['va'] + max(s['vsize'], s['rsize']):
                return name
        return None

    def offset(self, va):
        name = self.section_of(va)
        if name is None:
            raise ValueError('address %#x is outside the program' % va)
        s = self.sections[name]
        if va - s['va'] >= s['rsize']:
            raise ValueError('address %#x has no bytes in the file' % va)
        return s['raw'] + va - s['va']

    def u32(self, va):
        return struct.unpack_from('<I', self.data, self.offset(va))[0]

    def wstring(self, va, limit=200):
        """UTF-16 string at va, or '' if there is none"""
        try:
            o = self.offset(va)
        except ValueError:
            return ''
        out = []
        for i in range(limit):
            c = struct.unpack_from('<H', self.data, o + 2 * i)[0] if o + 2 * i + 2 <= len(self.data) else 0
            if not 0x20 <= c < 0x7F:
                break
            out.append(chr(c))
        return ''.join(out)

    def version_string(self, key='FileVersion'):
        """value of a VERSIONINFO string such as FileVersion ('' if missing)"""
        k = key.encode('utf-16le') + b'\0\0'
        i = bytes(self.data).find(k)
        if i < 0:
            return ''
        i += len(k)
        while self.data[i:i + 2] == b'\0\0':
            i += 2
        out = []
        while len(out) < 80:
            c = struct.unpack_from('<H', self.data, i)[0]
            if not 0x20 <= c < 0x7F:
                break
            out.append(chr(c))
            i += 2
        return ''.join(out).strip()


# ------------------------------------------------------------------ ARM encoding
def enc_branch(src, dst, link=False, cond=0xE):
    off = dst - (src + 8)
    if off % 4 or not -(1 << 25) <= off < (1 << 25):
        raise ValueError('branch %#x -> %#x is not possible' % (src, dst))
    return (cond << 28) | (0b101 << 25) | (int(link) << 24) | ((off >> 2) & 0xFFFFFF)


def enc_ldr_pc(src, rd, literal):
    off = literal - (src + 8)
    if not 0 <= off < 4096:
        raise ValueError('literal out of range')
    return 0xE59F0000 | (rd << 12) | off


# ------------------------------------------------------------------ ARM decoding
def is_branch(word):
    return (word >> 25) & 7 == 5 and word >> 28 != 0xF


def branch_target(va, word):
    off = word & 0xFFFFFF
    if off & 0x800000:
        off -= 1 << 24
    return va + 8 + 4 * off


def literal_address(va, word):
    """address read by 'ldr rX, [pc, #imm]', or None"""
    if word & 0x0F7F0000 != 0x051F0000:
        return None
    imm = word & 0xFFF
    return va + 8 + (imm if word & 0x00800000 else -imm)


# pattern element = (value, mask). Bits that are 0 in the mask may differ between builds.
ANY = (0, 0)


def exact(v):
    return v, 0xFFFFFFFF


def match(words, i, pattern):
    if i < 0 or i + len(pattern) > len(words):
        return False
    return all(words[i + k] & m == v for k, (v, m) in enumerate(pattern))


def find_all(words, pattern):
    v0, m0 = pattern[0]
    return [i for i, w in enumerate(words) if w & m0 == v0 and match(words, i, pattern)]
