"""Convert a fixed-address arm-none-eabi ELF (linked with src/wince.ld) into a WinCE ARMv4I PE exe.

usage: python -I elf2pe.py in.elf out.exe

PE properties mirror the unit's own exes (BTCore.exe/APBTDll.exe): Machine 0x1C2, subsystem 9
(WINDOWS_CE_GUI) version 4.10, ImageBase 0x10000, relocations stripped (Characteristics 0x103),
SectionAlignment 0x1000, FileAlignment 0x200. The only import is COREDLL.dll by name:
LoadLibraryW + GetProcAddressA (same names MortScript.exe imports on the unit); the IAT is the
symbol __iat (3 words) inside .data.
"""
import struct, sys

IMAGE_BASE = 0x10000
FALIGN, SALIGN = 0x200, 0x1000
IMPORTS = ('LoadLibraryW', 'GetProcAddressA')
DLL = b'COREDLL.dll'


def align(v, a):
    return (v + a - 1) & ~(a - 1)


def read_elf(path):
    d = open(path, 'rb').read()
    assert d[:4] == b'\x7fELF' and d[4] == 1 and d[5] == 1, 'need ELF32 LE'
    e_type, e_machine, _, e_entry, _, e_shoff = struct.unpack_from('<HHIIII', d, 16)
    assert e_machine == 40, 'not ARM'
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', d, 46)
    secs = []
    for i in range(e_shnum):
        secs.append(struct.unpack_from('<IIIIIIIIII', d, e_shoff + i * e_shentsize))
    shstr = secs[e_shstrndx]

    def nm(off, tab):
        s = tab[4] + off
        return d[s:d.index(b'\0', s)].decode()

    out = {}
    for s in secs:
        out[nm(s[0], shstr)] = s
    syms = {}
    if '.symtab' in out:
        st, strt = out['.symtab'], secs[out['.symtab'][6]]
        for i in range(st[5] // 16):
            n, v, sz, info, oth, shn = struct.unpack_from('<IIIBBH', d, st[4] + i * 16)
            if n:
                syms[nm(n, strt)] = v
    return d, e_entry, out, syms


def main(src, dst):
    d, entry, secs, syms = read_elf(src)
    alloc = [n for n, s in secs.items() if s[2] & 2 and s[5]]  # SHF_ALLOC with size
    extra = set(alloc) - {'.text', '.data'}
    assert not extra, 'unexpected allocated sections: %s' % extra
    t, da = secs['.text'], secs['.data']
    text_va, text = t[3], d[t[4]:t[4] + t[5]]
    data_va = da[3]
    data = bytearray(d[da[4]:da[4] + da[5]] if da[1] != 8 else bytes(da[5]))
    assert text_va == IMAGE_BASE + 0x1000 and data_va % SALIGN == 0 and data_va >= text_va + len(text)
    iat = syms['__iat']
    assert data_va <= iat < data_va + len(data)

    text_rva, data_rva = text_va - IMAGE_BASE, data_va - IMAGE_BASE
    idata_rva = align(data_rva + len(data), SALIGN)

    # --- .idata: descriptor[2], ILT[n+1], hint/name entries, dll name
    n = len(IMPORTS)
    desc_off, ilt_off = 0, 40
    hn_off = ilt_off + 4 * (n + 1)
    hn = bytearray()
    hn_rvas = []
    for name in IMPORTS:
        hn_rvas.append(idata_rva + hn_off + len(hn))
        hn += struct.pack('<H', 0) + name.encode() + b'\0'
        if len(hn) & 1:
            hn += b'\0'
    dll_off = hn_off + len(hn)
    idata = bytearray(align(dll_off + len(DLL) + 1, 4))
    struct.pack_into('<IIIII', idata, desc_off, idata_rva + ilt_off, 0, 0, idata_rva + dll_off, iat - IMAGE_BASE)
    for i, r in enumerate(hn_rvas):
        struct.pack_into('<I', idata, ilt_off + 4 * i, r)
    idata[hn_off:hn_off + len(hn)] = hn
    idata[dll_off:dll_off + len(DLL)] = DLL
    # IAT initial contents = ILT (standard unbound import)
    io = iat - data_va
    assert data[io:io + 4 * (n + 1)] == bytes(4 * (n + 1)), '__iat must be zero-initialised'
    for i, r in enumerate(hn_rvas):
        struct.pack_into('<I', data, io + 4 * i, r)

    sections = [
        (b'.text', text_rva, bytes(text), 0x60000020),
        (b'.data', data_rva, bytes(data), 0xC0000040),
        (b'.idata', idata_rva, bytes(idata), 0x40000040),
    ]
    hdr_size = 0x400
    raw = []
    fptr = hdr_size
    for name, rva, body, ch in sections:
        rs = align(len(body), FALIGN)
        raw.append((name, rva, len(body), fptr, rs, ch, body))
        fptr += rs
    size_image = align(idata_rva + len(idata), SALIGN)

    pe = bytearray(hdr_size)
    pe[0:2] = b'MZ'
    struct.pack_into('<I', pe, 0x3C, 0x80)
    pe[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<HHIIIHH', pe, 0x84, 0x1C2, len(sections), 0, 0, 0, 0xE0, 0x0103)
    o = 0x98
    size_code = raw[0][4]
    size_idata = raw[1][4] + raw[2][4]
    struct.pack_into('<HBBIIIIII', pe, o, 0x10B, 8, 0, size_code, size_idata, 0, entry - IMAGE_BASE, text_rva, data_rva)
    struct.pack_into('<IIIHHHHHHIIIIHHIIIIII', pe, o + 28, IMAGE_BASE, SALIGN, FALIGN, 4, 0, 0, 0, 4, 10, 0,
                     size_image, hdr_size, 0, 9, 0, 0x10000, 0x1000, 0x100000, 0x1000, 0, 16)
    dd = o + 96
    struct.pack_into('<II', pe, dd + 8 * 1, idata_rva, 40)              # import directory
    struct.pack_into('<II', pe, dd + 8 * 12, iat - IMAGE_BASE, 4 * (n + 1))  # IAT
    sh = o + 0xE0
    for i, (name, rva, vs, fp, rs, ch, body) in enumerate(raw):
        struct.pack_into('<8sIIIIIIHHI', pe, sh + 40 * i, name, vs, rva, rs, fp, 0, 0, 0, 0, ch)
    out = bytearray(pe)
    for (name, rva, vs, fp, rs, ch, body) in raw:
        out += body + bytes(rs - len(body))
    open(dst, 'wb').write(out)
    print('%s: %d bytes, entry %#x, text %#x+%#x, data %#x+%#x, iat %#x' % (
        dst, len(out), entry, text_va, len(text), data_va, len(data), iat))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
