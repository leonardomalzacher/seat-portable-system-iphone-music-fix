"""Builds a small made-up PhoneApplication.exe for the tests, so no Garmin file is needed.

It has the same structure as the real one, but other addresses, another register and another stack slot, like a
different software version would have. It cannot run on a unit.

    python tests/fake_exe.py <output file>
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
from armpe import enc_branch, enc_ldr_pc  # noqa: E402

BASE, TEXT, RDATA, DATA, PDATA = 0x10000, 0x11000, 0x14000, 0x16000, 0x17000
NOP, RET = 0xE1A00000, 0xE12FFF1E
F_NEW, F_CTOR, F_ADDREF, F_POST, F_FREE, F_LEAVE = (TEXT + 0x20 * i for i in range(1, 7))
ONSS, HANDLER, CODE_END = 0x11800, 0x11400, 0x12A14
VT_JOB, STR_SS, STR_DC, LOCK, QUEUE = RDATA + 0x40, RDATA + 0x100, RDATA + 0x200, DATA + 0x10, DATA + 0x20
FLAG_SP = 9


BREAKABLE = ('break_epilogue', 'second_service_search', 'no_room', 'no_pdata_room', 'jump_to_hook', 'no_strings',
             'wrong_machine', 'relocatable', 'other_lock', 'other_register', 'bad_job_table', 'queue_not_data',
             'overlap', 'pdata_size', 'pdata_order')


def build(**change):
    """change: name of one thing to break, see BREAKABLE; before_hook: a word placed before the end of the function"""
    code = {}

    def put(va, words):
        for i, x in enumerate(words):
            code[va + 4 * i] = x

    def service_search(start):
        pool = start + 0x200
        put(start, [0xE92D40F0, 0xE24DD0F8, 0xE1A06000, enc_ldr_pc(start + 12, 0, pool), enc_branch(start + 16, F_LEAVE, True),
                    0xE3A02000, 0xE5CD2000 | FLAG_SP])
        t = start + 0x40
        put(t, [0xE3160020, 0x13A03001, 0x15CD3000 | FLAG_SP, 0xE59D0018,
                0xE3170040 if change.get('other_register') else 0xE3160040, 0x13A03001, 0x15CD3008])
        put(start + 0x80, [enc_ldr_pc(start + 0x80, 1, pool + 4)])
        e = start + 0x100
        if 'before_hook' in change:
            put(e - 0x20, [change['before_hook']])
        put(e, [enc_ldr_pc(e, 0, pool + 8 if change.get('other_lock') else pool), enc_branch(e + 4, F_LEAVE, True), 0xE59D303C, 0xE3130103, 0x13A03001, 0x03A03000,
                0xE21330FF, 0x059D0034, enc_branch(e + 32, F_FREE, True, 0), 0xE59D0038, enc_branch(e + 40, F_FREE, True),
                0xE28DD0F8, 0xE8BD80F0])
        put(pool, [LOCK, STR_SS, LOCK + 4])
        return e + 8

    for f in (F_NEW, F_CTOR, F_ADDREF, F_POST, F_FREE, F_LEAVE):
        put(f, [RET])
    hook = service_search(ONSS)
    if change.get('second_service_search'):
        service_search(ONSS + 0x800)
    if change.get('break_epilogue'):
        code[hook + 4] = NOP
    if change.get('jump_to_hook'):
        put(0x12800, [enc_branch(0x12800, hook)])
    h = HANDLER
    pool = h + 0x100
    put(h - 8, [enc_ldr_pc(h - 8, 2, pool + 8)])
    put(h, [0xE3A0003C, enc_branch(h + 4, F_NEW, True), 0xE1B04000, enc_branch(h + 12, h + 48, cond=0), 0xE3A01000,
            0xE1A00004, enc_branch(h + 24, F_CTOR, True), enc_ldr_pc(h + 28, 3, pool), 0xE3A02001, 0xE5842038, 0xE5843000,
            enc_branch(h + 44, h + 52), 0xE3A04000, 0xE3540000, 0x12840004, 0xE58D4120, enc_branch(h + 64, F_ADDREF, True, 1),
            0xE28D1E12, enc_ldr_pc(h + 72, 3, pool + 4), 0xE5930000, enc_branch(h + 80, F_POST, True)])
    put(pool, [VT_JOB, RDATA if change.get('queue_not_data') else QUEUE, STR_DC])

    text = bytearray(struct.pack('<I', NOP) * ((CODE_END - TEXT) // 4))
    for va, x in code.items():
        struct.pack_into('<I', text, va - TEXT, x)
    rdata = bytearray(0x400)
    struct.pack_into('<III', rdata, VT_JOB - RDATA, F_FREE, F_LEAVE, DATA if change.get('bad_job_table') else F_NEW)
    if not change.get('no_strings'):
        for va, s in ((STR_SS, 'CFakeAccess::OnServiceSearch [nService: %d]'), (STR_DC, '-> ACBTC_DO_CONNECT')):
            b = s.encode('utf-16le')
            rdata[va - RDATA:va - RDATA + len(b)] = b
    k = 'FileVersion'.encode('utf-16le') + b'\0\0' + '9.9.9 (build-1)'.encode('utf-16le') + b'\0\0'
    rdata[0x300:0x300 + len(k)] = k
    data = bytearray(0x200)
    starts = sorted((F_NEW, F_CTOR, HANDLER, ONSS))
    if change.get('pdata_order'):
        starts.reverse()
    pdata = b''.join(struct.pack('<II', f, 0x40000101) for f in starts)
    raw_text = 0x1A00 if change.get('no_room') else 0x1C00
    raw_pdata = 0x200

    out = bytearray(0x400)
    out[0:2] = b'MZ'
    struct.pack_into('<I', out, 0x3C, 0x80)
    out[0x80:0x84] = b'PE\0\0'
    struct.pack_into('<HHIIIHH', out, 0x84, 0x14C if change.get('wrong_machine') else 0x1C2, 4, 0, 0, 0, 0xE0,
                     0x102 if change.get('relocatable') else 0x103)
    o = 0x98
    struct.pack_into('<H', out, o, 0x10B)
    struct.pack_into('<IIIII', out, o + 16, 0x1000, 0x1000, 0x4000, BASE, 0x1000)
    struct.pack_into('<I', out, o + 36, 0x200)
    struct.pack_into('<II', out, o + 56, 0x8000, 0x400)
    struct.pack_into('<I', out, o + 92, 16)
    struct.pack_into('<II', out, o + 96 + 24, PDATA - BASE, len(pdata) - 8 * bool(change.get('pdata_size')))
    raw = 0x400
    if change.get('overlap'):
        raw_text = 0x3200
    if change.get('no_pdata_room'):
        pdata = pdata + b'\1' * (raw_pdata - len(pdata))
    for i, (name, va, body, vsize, rsize) in enumerate((
            (b'.text', TEXT, text, len(text), raw_text), (b'.rdata', RDATA, rdata, len(rdata), 0x400),
            (b'.data', DATA, data, len(data), 0x200), (b'.pdata', PDATA, pdata, len(starts) * 8, raw_pdata))):
        struct.pack_into('<8sIIIIIIHHI', out, o + 0xE0 + 40 * i, name, vsize, va - BASE, rsize, raw, 0, 0, 0, 0, 0x60000020)
        out += bytes(body)[:rsize].ljust(rsize, b'\0')
        raw += rsize
    return bytes(out)


if __name__ == '__main__':
    Path(sys.argv[1]).write_bytes(build())
