"""Turn the unit's BTCorelog.txt into a short timeline that is safe to share.

    python tools/a2dp_timeline.py BTCorelog.txt

Only known event types are printed. Addresses, phone names, numbers and everything else in the log are dropped.
(The raw log is private: do not post it.) How to get the log: docs/logging.md.
"""
import argparse
import re
import sys

PROFILES = {1: 'calls (HFP)', 2: 'music (A2DP)', 3: 'remote control (AVRCP)'}
STATES = {1: 'down', 2: 'connecting', 3: 'connected', 4: 'connected', 5: 'streaming'}


def decode(raw):
    # The log is UTF-16, but each line end was written as 0D 00 0D 0A 00, which shifts everything after it.
    raw = raw.replace(b'\r\0\r\n\0', b'\r\0\n\0')
    text = raw.decode('utf-16-le', 'replace') if raw[1:2] == b'\0' or raw[:2] == b'\xff\xfe' else raw.decode('utf-8', 'replace')
    return text.lstrip('\ufeff')


def events(text):
    for line in text.splitlines():
        m = re.match(r'(\d{8}): (.*)', line)
        if not m:
            continue
        t, s = int(m.group(1)), m.group(2)
        if p := re.match(r'OnIndProfileState:\S+ pid\[(\d{1,2})\] State\[(\d)\]', s):
            if int(p.group(1)) in PROFILES:
                yield t, 'state', int(p.group(1)), int(p.group(2))
        elif p := re.match(r'PAIRED_ESTABLISH_SLC #\d+:.*_profile (\d{1,2})\s*$', s):
            if int(p.group(1)) in PROFILES:
                yield t, 'request', int(p.group(1)), 0
        elif p := re.match(r'ServiceSearch = ([0-9A-Fa-f]{1,8})\b', s):
            yield t, 'services', int(p.group(1), 16), 0
        elif 'A2dp stream play' in s:
            yield t, 'play', 0, 0
        elif 'A2dp stream pause/stop' in s:
            yield t, 'stop', 0, 0


def report(text):
    out, links, cur = [], [], None
    last_request = last_services = None
    music, prev = 1, 0
    for t, kind, a, b in events(text):
        if t < prev - 60000:   # the clock starts again at zero after a restart of the unit
            out.append('---------- unit restarted ----------')
            last_request = last_services = cur = None
            music = 1
        prev = t
        if kind == 'request':
            what = 'CAR asks for %s' % PROFILES[a]
            if a == 2:
                last_request = t
        elif kind == 'services':
            what = 'service list received, music %ssupported' % ('' if a & 0x20 else 'NOT ')
            last_services = t
        elif kind == 'state':
            what = '%s: %s (%d)' % (PROFILES[a], STATES.get(b, 'state'), b)
            if a == 1 and b <= 1:
                last_services = None
            if a == 2:
                if music <= 1 < b or b == 2 < music:   # also when the "down" event is missing
                    by_car = last_request is not None and t - last_request <= 3000
                    cur = {'t': t, 'by': 'CAR' if by_car else 'PHONE', 'stream': None, 'end': None,
                           'delay': last_request - last_services if by_car and last_services is not None else None}
                    links.append(cur)
                elif b <= 1:
                    last_request = None
                    if cur:
                        cur['end'], cur = t, None
                music = b
        else:
            what = 'audio stream %s' % ('starts' if kind == 'play' else 'stops')
        if (kind == 'play' or kind == 'state' and a == 2 and b == 5) and cur and cur['stream'] is None:
            cur['stream'] = t
        out.append('%9.1f s  %s' % (t / 1000, what))
    out.append('')
    out.append('Music connections: %d' % len(links))
    for i, k in enumerate(links, 1):
        s = '  %d. at %.1f s, opened by the %s' % (i, k['t'] / 1000, k['by'])
        if k['delay'] is not None:
            s += ' (car asked %.1f s after the service list)' % (k['delay'] / 1000)
        s += ', audio after %.1f s' % ((k['stream'] - k['t']) / 1000) if k['stream'] is not None else ', NO AUDIO' + (
            ' until it dropped %.1f s later' % ((k['end'] - k['t']) / 1000) if k['end'] else ' until the end of the log')
        out.append(s)
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('log')
    a = ap.parse_args()
    try:
        with open(a.log, 'rb') as f:
            print(report(decode(f.read())))
    except OSError as e:
        print('ERROR: %s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
