"""Tests for the Python tools. Needs no Garmin file and no unit.

    python -m unittest discover -s tests -v

Optional: set PHONEAPP_ORIGINAL to your own original PhoneApplication.exe (7.16.8 build 314) to test with the real
file too. The emulator tests are skipped if the package "unicorn" is missing.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests')]
import a2dp_timeline  # noqa: E402
import build_patch  # noqa: E402
import check_unit  # noqa: E402
import fake_exe  # noqa: E402
import find_sites  # noqa: E402
import simulate_patch  # noqa: E402
from armpe import PE, sha256  # noqa: E402

try:
    import unicorn  # noqa: F401
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False
REAL = os.environ.get('PHONEAPP_ORIGINAL')


def profile_of(data):
    ok, checks, prof = find_sites.analyse(data)
    assert ok, [c for c in checks if not c['ok']]
    return {k: int(v, 16) if k in find_sites.HEX_KEYS else v for k, v in prof.items()}


class Finder(unittest.TestCase):
    def test_finds_everything_in_another_build(self):
        p = profile_of(fake_exe.build())
        self.assertEqual(p['function_va'], fake_exe.ONSS)
        self.assertEqual(p['hook_va'], fake_exe.ONSS + 0x108)
        self.assertEqual(p['hook_word'], 0xE59D303C)
        self.assertEqual(p['a2dp_flag_sp'], fake_exe.FLAG_SP)
        self.assertEqual([p[k] for k in ('f_new', 'f_ctor', 'f_addref', 'f_post', 'vt_job', 'g_queue')],
                         [fake_exe.F_NEW, fake_exe.F_CTOR, fake_exe.F_ADDREF, fake_exe.F_POST, fake_exe.VT_JOB,
                          fake_exe.QUEUE])
        self.assertEqual(p['cave_va'], 0x12A20)
        self.assertEqual((p['status'], p['file_version']), ('untested', '9.9.9 (build-1)'))

    def test_refuses_anything_unexpected(self):
        for what in fake_exe.BREAKABLE:
            with self.subTest(what):
                self.assertFalse(find_sites.analyse(fake_exe.build(**{what: True}))[0])

    def test_each_check_is_the_one_that_fails(self):
        for what, text in (('wrong_machine', 'for ARM'), ('relocatable', 'fixed address'), ('other_lock', 'lock taken'),
                           ('other_register', 'same value'), ('bad_job_table', 'function table'),
                           ('queue_not_data', 'global variable'), ('pdata_size', 'size is consistent'),
                           ('pdata_order', 'sorted'), ('jump_to_hook', 'jumps to the hook')):
            with self.subTest(what):
                bad = [c['check'] for c in find_sites.analyse(fake_exe.build(**{what: True}))[1] if not c['ok']]
                self.assertEqual(len(bad), 1, bad)
                self.assertIn(text, bad[0])

    def test_overlapping_sections(self):
        bad = [c['check'] for c in find_sites.analyse(fake_exe.build(overlap=True))[1] if not c['ok']]
        self.assertIn('the enlarged code section does not overlap the next one', bad)

    def test_notices_flag_and_stack_changes_before_the_hook(self):
        for word, bad in ((0xE5CD3009, 1), (0xE58D3008, 1), (0xE1CD30B8, 1), (0xE24DD004, 1), (0xE52D3004, 1), (0xE92D0008, 1),
                          (0xE49D3004, 1), (0xE593D000, 1), (0xE58D3010, 0), (0xE5CD3008, 0), (0xE1CD31B8, 0), (0xE59D3008, 0)):
            with self.subTest(hex(word)):
                self.assertEqual(find_sites.analyse(fake_exe.build(before_hook=word))[0], not bad)

    def test_says_where_the_pattern_differs(self):
        d = [c['detail'] for c in find_sites.analyse(fake_exe.build(break_epilogue=True))[1]]
        self.assertTrue(any('%#x: found E1A00000, expected E3130103' % (fake_exe.ONSS + 0x10C) in x for x in d), d)

    def test_refuses_patched_and_damaged_files(self):
        data = fake_exe.build()
        self.assertFalse(find_sites.analyse(build_patch.apply(data, profile_of(data)))[0])
        for bad in (b'', b'MZ' + bytes(500), data[:-0x300]):
            with self.assertRaises(ValueError):
                find_sites.analyse(bad)


class Patch(unittest.TestCase):
    def setUp(self):
        self.data = fake_exe.build()
        self.p = profile_of(self.data)

    def test_only_the_listed_bytes_change(self):
        new = build_patch.apply(self.data, self.p)
        allowed = {o + i for _, o, _, n in build_patch.changes(self.data, self.p) for i in range(len(n))}
        self.assertEqual(len(new), len(self.data))
        self.assertLessEqual({i for i, (a, b) in enumerate(zip(self.data, new)) if a != b}, allowed)
        s = PE(new).sections['.text']
        self.assertGreaterEqual(s['va'] + s['vsize'], self.p['cave_va'] + find_sites.CAVE_SIZE)

    def test_untested_or_wrong_file_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'untested'):
            build_patch.check_input(self.data, self.p, False)
        build_patch.check_input(self.data, self.p, True)
        with self.assertRaisesRegex(ValueError, 'not the one'):
            build_patch.check_input(self.data + b'\0', self.p, True)
        with self.assertRaisesRegex(ValueError, 'disagree'):
            build_patch.check_input(self.data, dict(self.p, f_post=fake_exe.F_NEW), True)

    def test_unexpected_old_bytes_are_refused(self):
        for _, off, _, _ in build_patch.changes(self.data, self.p):
            d = bytearray(self.data)
            d[off] ^= 0xFF
            with self.subTest(hex(off)), self.assertRaises(ValueError):
                build_patch.check_input(bytes(d), dict(self.p, sha256_original=sha256(d)), True)
        d = bytearray(self.data)
        d[build_patch.PE(self.data).offset(self.p['hook_va'])] ^= 1
        with self.assertRaisesRegex(ValueError, 'unexpected bytes'):
            build_patch.apply(bytes(d), self.p)

    def test_all_six_changes(self):
        pe = PE(build_patch.apply(self.data, self.p))
        t, x, old = pe.sections['.text'], pe.sections['.pdata'], PE(self.data).sections['.pdata']['vsize']
        self.assertEqual(t['vsize'], t['rsize'])
        self.assertEqual(x['vsize'], old + 8)
        self.assertEqual(pe.u32(x['va'] + old), self.p['cave_va'])
        self.assertEqual(pe.u32(x['va'] + old + 4), 0x40001A01)
        self.assertEqual(int.from_bytes(pe.data[pe.exception_dir + 4:pe.exception_dir + 8], 'little'), old + 8)
        self.assertEqual(find_sites.branch_target(self.p['hook_va'], pe.u32(self.p['hook_va'])), self.p['cave_va'])

    @unittest.skipUnless(HAVE_UNICORN, 'unicorn not installed')
    def test_emulation(self):
        for ok, what in simulate_patch.simulate(self.data, self.p):
            self.assertTrue(ok, what)

    @unittest.skipUnless(HAVE_UNICORN, 'unicorn not installed')
    def test_emulation_notices_a_wrong_patch(self):
        for wrong in ({'a2dp_flag_sp': 12}, {'hook_word': 0xE59D3040}, {'vt_job': fake_exe.VT_JOB + 4}):
            with self.subTest(wrong):
                good = build_patch.build_cave
                build_patch.build_cave = lambda p: good(dict(p, **wrong))
                try:
                    self.assertFalse(all(ok for ok, _ in simulate_patch.simulate(self.data, self.p)))
                finally:
                    build_patch.build_cave = good
        good = build_patch.build_cave
        for i, word in ((2, 0xE1530000), (4, 0xE380003C), (21, 0xE8BD4030), (22, 0xE59D313C)):
            with self.subTest(i):
                build_patch.build_cave = lambda p: good(p)[:4 * i] + word.to_bytes(4, 'little') + good(p)[4 * i + 4:]
                try:
                    self.assertFalse(all(ok for ok, _ in simulate_patch.simulate(self.data, self.p)))
                except unicorn.UcError:
                    pass
                finally:
                    build_patch.build_cave = good

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / 'in').mkdir()
            exe = t / 'in' / 'PhoneApplication.exe'
            exe.write_bytes(self.data)

            def run(*a):
                return subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True).returncode
            tools, prof = ROOT / 'tools', t / 'p.json'
            self.assertEqual(run(tools / 'find_sites.py', exe, '--write-profile', prof), 0)
            self.assertEqual(run(tools / 'find_sites.py', exe, '--write-profile', prof), 2)   # never overwrites
            self.assertEqual(run(tools / 'build_patch.py', exe, '--out', t / 'o', '--profile', prof), 1)
            self.assertFalse((t / 'o').exists())
            self.assertEqual(run(tools / 'build_patch.py', exe, '--out', t / 'o', '--profile', prof, '--allow-untested'), 0)
            m = json.loads((t / 'o' / 'manifest.json').read_text())
            self.assertEqual(m['sha256_patched'], sha256((t / 'o' / 'PhoneApplication.patched.exe').read_bytes()))
            self.assertEqual(exe.read_bytes(), self.data)
            (t / 'unit' / 'BT').mkdir(parents=True)
            for bad in (t / 'in', t / 'unit', t / 'unit' / 'new', t / 'unit' / 'BT', t / 'unit' / 'BT' / 'new'):
                self.assertEqual(run(tools / 'build_patch.py', exe, '--out', bad, '--profile', prof, '--allow-untested'), 1, bad)
            j = json.loads(prof.read_text())
            prof.write_text(json.dumps(dict(j, sha256_patched='0' * 64)))
            self.assertEqual(run(tools / 'build_patch.py', exe, '--out', t / 'o2', '--profile', prof, '--allow-untested'), 1)
            self.assertFalse((t / 'o2').exists())
            self.assertEqual(run(tools / 'disasm.py', exe, '--text', 'OnServiceSearch'), 0)


class CheckUnit(unittest.TestCase):
    def verdict(self, data):
        with tempfile.TemporaryDirectory() as t:
            if data is not None:
                (Path(t) / 'BT').mkdir()
                (Path(t) / 'BT' / 'PhoneApplication.exe').write_bytes(data)
            return check_unit.inspect(t)['verdict']

    def test_verdicts(self):
        self.assertEqual(self.verdict(None), 'NOT_A_UNIT')
        self.assertEqual(self.verdict(fake_exe.build()), 'PORT_POSSIBLE')
        self.assertEqual(self.verdict(fake_exe.build(no_strings=True)), 'NOT_SUPPORTED')
        self.assertEqual(self.verdict(b'garbage'), 'NOT_SUPPORTED')


    def test_only_field_tested_profiles_count_as_supported(self):
        data = fake_exe.build()
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / 'profiles').mkdir()
            old, check_unit.ROOT = check_unit.ROOT, Path(t)
            try:
                for status, want in (('untested', 'PORT_POSSIBLE'), ('field-tested', 'SUPPORTED')):
                    (Path(t) / 'profiles' / 'x.json').write_text(json.dumps({'sha256_original': sha256(data), 'status': status}))
                    self.assertEqual(self.verdict(data), want)
            finally:
                check_unit.ROOT = old


class Timeline(unittest.TestCase):
    CAR = ('00100000: ServiceSearch = 4060', '00100700: PAIRED_ESTABLISH_SLC #0:11:22:33:44:55:66_profile 2',
           '00100800: OnIndProfileState:11:22:33:44:55:66 pid[2] State[2]',
           '00101300: OnIndProfileState:11:22:33:44:55:66 pid[2] State[4]', '00105000: A2dp stream play')
    PHONE = ('00080000: OnIndProfileState:11:22:33:44:55:66 pid[2] State[2]',
             '00080500: OnIndProfileState:11:22:33:44:55:66 pid[2] State[4]',
             '00099000: OnIndProfileState:11:22:33:44:55:66 pid[2] State[1]')

    def summary(self, *lines):
        return [x.split(', ', 1)[1] for x in a2dp_timeline.report('\n'.join(lines)).splitlines() if re.match(r'  \d+\. at ', x)]

    def test_classification(self):
        car = 'opened by the CAR (car asked 0.7 s after the service list), audio after 4.2 s'
        phone = 'opened by the PHONE, NO AUDIO until it dropped 19.0 s later'
        self.assertEqual(self.summary(*self.CAR), [car])
        self.assertEqual(self.summary(*self.PHONE), [phone])
        again = ['%08d%s' % (int(x[:8]) - 60000, x[8:]) for x in self.PHONE]   # the unit's clock starts again
        self.assertEqual(self.summary(*self.CAR, *again), [car, phone])

    def test_services_are_hexadecimal(self):
        for v, yes in (('4060', True), ('40E0', True), ('C060', True), ('4040', False)):
            out = a2dp_timeline.report('00000001: ServiceSearch = ' + v)
            self.assertEqual('music supported' in out, yes, v)
            self.assertEqual('NOT supported' in out, not yes, v)

    def test_private_text_never_gets_out(self):
        out = a2dp_timeline.report('\n'.join((
            *self.CAR, '00100001: DeviceName = SECRET', 'SECRET', '00100002: OnIndProfileState:SECRET pid[2] State[491701234567]',
            '00100003: ServiceSearch = SECRET', '00100004: OnIndProfileState:SECRET pid[2] State[5]',
            '00100005: PAIRED_ESTABLISH_SLC #0:SECRET_profile 2')))
        for secret in ('SECRET', '11:22', '49170'):
            self.assertNotIn(secret, out)

    def test_decodes_the_units_broken_utf16(self):
        raw = b''.join(x.encode('utf-16le') + b'\r\0\r\n\0' for x in self.CAR)
        self.assertEqual(self.summary(*a2dp_timeline.decode(raw).splitlines()), self.summary(*self.CAR))


class Consistency(unittest.TestCase):
    """fix.ps1, the profile and the builder must describe the same patch"""

    def test_fix_ps1_matches_profile(self):
        s = (ROOT / 'fix.ps1').read_text(encoding='ascii')
        p = build_patch.load_profile(build_patch.DEFAULT_PROFILE)
        self.assertEqual(re.search(r"\$CAVE = '([0-9A-F]+)'", s).group(1), build_patch.build_cave(p).hex().upper())
        self.assertEqual(re.search(r"\$ORIG_SHA = '([0-9A-F]+)'", s).group(1), p['sha256_original'])
        self.assertEqual(re.search(r"\$NEW_SHA +=\s*'([0-9A-F]+)'", s).group(1), p['sha256_patched'])

    @unittest.skipUnless(REAL, 'PHONEAPP_ORIGINAL not set')
    def test_real_file(self):
        data = Path(REAL).read_bytes()
        p = build_patch.load_profile(build_patch.DEFAULT_PROFILE)
        build_patch.check_input(data, p, False)
        self.assertEqual(sha256(build_patch.apply(data, p)), p['sha256_patched'])
        self.assertEqual(self.verdicts(data, build_patch.apply(data, p)), ['SUPPORTED', 'PATCHED'])
        s = (ROOT / 'fix.ps1').read_text(encoding='ascii')
        in_ps1 = [(int(o, 16), old, new) for o, old, new in re.findall(r"@\((0x[0-9A-F]+), +'([0-9A-F]+)', '([0-9A-F]+)'\)", s)]
        in_py = [(o, a.hex().upper(), b.hex().upper()) for w, o, a, b in build_patch.changes(data, p) if w != 'added code']
        self.assertEqual(sorted(in_ps1), sorted(in_py))
        self.assertIn('0x%X' % next(o for w, o, _, _ in build_patch.changes(data, p) if w == 'added code'), s)
        if HAVE_UNICORN:
            for ok, what in simulate_patch.simulate(data, p):
                self.assertTrue(ok, what)

    def verdicts(self, *files):
        return [CheckUnit.verdict(self, d) for d in files]


if __name__ == '__main__':
    unittest.main()
