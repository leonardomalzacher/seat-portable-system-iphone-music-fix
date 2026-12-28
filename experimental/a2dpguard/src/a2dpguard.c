/* A2dpGuard - external watchdog for the "iPhone opens A2DP itself -> no stream" bug
 * of the SEAT Portable System (nFore BTCore 1.1.102.105, module fw H14423-V2R43).
 *
 * It patches nothing. It only:
 *   - listens to the WM_NFORE_UI_* / WM_NFORE_CORE_* registered messages that BTCore and
 *     nfBT.dll already broadcast to every top-level window (HWND_BROADCAST);
 *   - reads the phone's AVRCP play status from the same named shared memory nfBT.dll reads
 *     ("AvrcpExtShareMemory_17") - read only, closed at once;
 *   - when an A2DP link was opened by the PHONE (no car EstablishSLC(profile 2) seen before it),
 *     the phone reports "playing" (or its play state is unknown for a longer time), no call is
 *     active and no stream starts, it broadcasts the same two commands that nfBT.dll's
 *     Disconnect() and EstablishSLCPairedDeviceAt() would send:
 *        WM_NFORE_CORE_DISCONNECT_SLC       wParam = 2 | addr[4..5]<<16, lParam = addr[0..3]
 *        WM_NFORE_CORE_PAIRED_ESTABLISH_SLC wParam = paired index,       lParam = 2
 *     i.e. it does automatically what toggling Bluetooth on the phone does by hand, but the
 *     car side re-opens A2DP (the path that is known to work).
 *
 * Mode: LOG-ONLY unless "/act" is on the command line or \My Flash Disk\A2dpGuard\act.txt exists.
 * \My Flash Disk\A2dpGuard\disable.txt present -> exits at once (no script change needed).
 * After 3 min without a crash and >= 1 PROFILE event the exe writes proven.txt. This is only a marker that a
 * start script could check to avoid a restart loop. No such script is included in this repo.
 * Every A2DP link is watched. Car-opened links are acted on only if the phone reports "playing";
 * phone-opened links also after a longer wait when the play state is unknown (one attempt).
 * Calls (unproven mapping, so conservative): never acts unless HFP is exactly 3 (CONNECTED) and no
 * CALLER_ID / CURRENT_CALLS / SCO-on broadcast came in the last 30 s.
 * Command line (all optional):
 *   /act         really send commands
 *   /detect=N    ms to wait for a stream after a phone-opened A2DP link (default 7000)
 *   /settle=N    ms between A2DP-down and the car's re-connect (default 700)
 *   /max=N       max recovery attempts per phone session (default 2)
 *   /quit        tell a running instance to exit, then exit
 * Log: \My Flash Disk\A2dpGuard\a2dpguard.log (rotated to .old at 256 KB). MAC addresses are masked.
 */
#include "ce.h"

#define VERSION L"0.3"
#define CLASSNAME L"A2dpGuardWnd"
#define MUTEXNAME L"A2dpGuardSingleInstance"
#define LOGDIR L"\\My Flash Disk\\A2dpGuard"
#define LOGFILE LOGDIR L"\\a2dpguard.log"
#define LOGOLD LOGDIR L"\\a2dpguard.old"
#define ACTFILE LOGDIR L"\\act.txt"
#define DISABLEFILE LOGDIR L"\\disable.txt"
#define PROVENFILE LOGDIR L"\\proven.txt"
#define LOGMAX (256 * 1024)

#define UNKNOWN_EXTRA_MS 8000u   /* extra wait when the phone's play state is unknown */
#define PLAY_GRACE_MS 4000u      /* after "playing" is reported on a silent link */
#define DISC_TIMEOUT_MS 6000u
#define CONN_TIMEOUT_MS 15000u
#define CAR_REQ_WINDOW_MS 3000u   /* logged car request -> A2DP state 2 was 0.1-0.75 s */
#define CALL_HOLD_MS 30000u       /* CALLER_ID / CURRENT_CALLS / SCO-on count as "call" this long */
#define SETTLE_CALL_RETRY_MS 2000u
#define PROVEN_UPTIME_MS 180000u  /* proven.txt after 3 min running + >= 1 PROFILE event handled */
#define MAX_PER_BOOT 6u           /* hard cap on recovery attempts per boot */
#define AVRCP_PLAYSTATE 0x11      /* AVRCP_STATE wParam: "Get play state" response */

enum { M_PROFILE, M_STREAM, M_CONNDEV, M_DISCDEV, M_AVRCP, M_INIT, M_POWER,
       M_C_EST, M_C_DISC, M_C_PWROFF, M_C_PWRON, M_C_CLOSE, M_CALLERID, M_CURCALLS, M_SCO, M_SVC, M_COUNT };
static const WCHAR *const msgnames[M_COUNT] = {
    L"WM_NFORE_UI_PROFILE_STATE", L"WM_NFORE_UI_A2DP_STREAM_STATE", L"WM_NFORE_UI_CONNECTED_DEV",
    L"WM_NFORE_UI_DISCONNECT_DEV", L"WM_NFORE_UI_AVRCP_STATE", L"WM_NFORE_UI_INITIAL_COMPLETE",
    L"WM_NFORE_UI_POWER_STATE",
    L"WM_NFORE_CORE_PAIRED_ESTABLISH_SLC", L"WM_NFORE_CORE_DISCONNECT_SLC",
    L"WM_NFORE_CORE_POWER_OFF", L"WM_NFORE_CORE_POWER_ON", L"WM_NFORE_UI_CLOSE_BTCORE",
    L"WM_NFORE_UI_CALLER_ID", L"WM_NFORE_UI_CURRENT_CALLS", L"WM_NFORE_UI_AUDIO_TRANSFER",
    L"WM_NFORE_UI_SERVICE_SEARCH",
};
static UINT msgid[M_COUNT];
static UINT msg_quit;
static UINT msg_fwd;                  /* registered "A2DPGUARD_FWD": wParam = ring slot of a deferred broadcast */

/* deferred broadcasts: the window procedure only stores (m, w, l) here and posts msg_fwd to itself */
#define RING 64
static struct { int m; WPARAM w; LPARAM l; } ring[RING];
static UINT ring_head, ring_tail, ring_drops;

enum { T_DETECT = 1, T_DISC_TO, T_SETTLE, T_CONN_TO, T_PROVEN };
enum { PH_IDLE, PH_WATCH, PH_WAITPLAY, PH_DISC_SENT, PH_SETTLE, PH_CONN_SENT };
enum { INIT_UNKNOWN, INIT_PHONE, INIT_CAR };

static struct {
    int act;
    UINT detect_ms, settle_ms, max_attempts;
} cfg = {0, 7000, 700, 2};

static struct {
    HWND hwnd;
    int hfp, a2dp, avrcp;            /* last profile states (pid 1, 2, 3) */
    BYTE addr[6];                    /* address of the A2DP device */
    int have_addr;
    DWORD car_req_tick;              /* last EstablishSLC(profile 2) seen (anyone, incl. us) */
    int car_req_valid;
    int initiator;
    int streaming;
    int phase;
    UINT attempts;                   /* per phone session */
    UINT total;                      /* per boot */
    int idx;
    int own_est;                     /* our own ESTABLISH broadcasts not yet echoed back */
    int play;                        /* AVRCP play status: -1 unknown, 0 stopped, 1 playing, 2 paused */
    int extra_used;
    int have_map;
    int map_warned;
    DWORD call_tick;                 /* last CALLER_ID / CURRENT_CALLS / SCO-on */
    int call_seen;
    int settle_call_logged;
    UINT call_rechecks;
    DWORD start_tick;
    UINT profiles_seen;
    DWORD hfp3_tick, svc_tick;       /* HFP became CONNECTED / last service-search result */
    int hfp3_valid, svc_valid;
    UINT svc_mask;
} g;

/* ------------------------------------------------------------------ logging */
static void logw(const WCHAR *text)
{
    static char buf[512];
    static WCHAR head[64];
    SYSTEMTIME st;
    HANDLE h;
    DWORD n, sz;
    int i, k = 0;

    ce.GetLocalTime(&st);
    ce.wsprintfW(head, L"%04u-%02u-%02u %02u:%02u:%02u.%03u t=%u ", st.wYear, st.wMonth, st.wDay, st.wHour,
                 st.wMinute, st.wSecond, st.wMilliseconds, ce.GetTickCount());
    for (i = 0; head[i] && k < 100; i++)
        buf[k++] = (char)(head[i] < 128 ? head[i] : '?');
    for (i = 0; text[i] && k < 508; i++)
        buf[k++] = (char)(text[i] < 128 ? text[i] : '?');
    buf[k++] = '\r';
    buf[k++] = '\n';

    h = ce.CreateFileW(LOGFILE, GENERIC_WRITE, FILE_SHARE_READ, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return;
    sz = ce.GetFileSize(h, NULL);
    if (sz != 0xFFFFFFFFu && sz > LOGMAX) {
        ce.CloseHandle(h);
        ce.DeleteFileW(LOGOLD);
        ce.MoveFileW(LOGFILE, LOGOLD);
        h = ce.CreateFileW(LOGFILE, GENERIC_WRITE, FILE_SHARE_READ, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (h == INVALID_HANDLE_VALUE)
            return;
    }
    ce.SetFilePointer(h, 0, NULL, FILE_END);
    ce.WriteFile(h, buf, (DWORD)k, &n, NULL);
    ce.CloseHandle(h);
}

static WCHAR lb[256];
#define LOG(...) do { ce.wsprintfW(lb, __VA_ARGS__); logw(lb); } while (0)

/* --------------------------------------------------------------- helpers */
static int file_exists(const WCHAR *path)
{
    HANDLE h = ce.CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING,
                              FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return 0;
    ce.CloseHandle(h);
    return 1;
}

/* proven.txt can tell a start script (not included) that this exe has run on this unit without crashing
 * (>= PROVEN_UPTIME_MS and >= 1 PROFILE event handled) */
static void write_proven(void)
{
    HANDLE h;
    DWORD n;
    if (file_exists(PROVENFILE))
        return;
    h = ce.CreateFileW(PROVENFILE, GENERIC_WRITE, FILE_SHARE_READ, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        LOG(L"could not write proven.txt");
        return;
    }
    ce.WriteFile(h, "proven\r\n", 8, &n, NULL);
    ce.CloseHandle(h);
    LOG(L"proven.txt written (%u PROFILE events handled, no crash) -> started at every boot from now on",
        g.profiles_seen);
}

static void addr_from(WPARAM w, LPARAM l, BYTE *a)
{
    a[0] = (BYTE)l; a[1] = (BYTE)(l >> 8); a[2] = (BYTE)(l >> 16); a[3] = (BYTE)((DWORD)l >> 24);
    a[4] = (BYTE)(w >> 16); a[5] = (BYTE)(w >> 24);
}

static int hexv(WCHAR c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* index of addr in HKCU\software\nFore\BTAP\PairedDeviceAP (DeviceAdd_%d = "XX:XX:XX:XX:XX:XX");
 * this is the same table order BTCore uses for WM_NFORE_CORE_PAIRED_ESTABLISH_SLC's wParam. */
static int paired_index(const BYTE *a)
{
    HKEY k;
    DWORD total = 0, cb, type;
    int i, j, found = -1;
    WCHAR name[32], val[40];

    if (ce.RegOpenKeyExW(HKEY_CURRENT_USER, L"software\\nFore\\BTAP\\PairedDeviceAP", 0, 0, &k) != ERROR_SUCCESS)
        return -2;
    cb = 4;  /* BTCore stores "Total" as a 1-byte REG_DWORD; buffer is pre-zeroed */
    if (ce.RegQueryValueExW(k, L"Total", NULL, &type, (BYTE *)&total, &cb) != ERROR_SUCCESS)
        total = 0;
    if (total > 16)
        total = 16;
    for (i = 0; i < (int)total && found < 0; i++) {
        ce.wsprintfW(name, L"DeviceAdd_%d", i);
        memset(val, 0, sizeof(val));
        cb = sizeof(val) - 2;
        if (ce.RegQueryValueExW(k, name, NULL, &type, (BYTE *)val, &cb) != ERROR_SUCCESS || type != REG_SZ)
            continue;
        for (j = 0; j < 6; j++) {
            int hi = hexv(val[j * 3]), lo = hexv(val[j * 3 + 1]);
            if (hi < 0 || lo < 0 || (BYTE)(hi * 16 + lo) != a[j])
                break;
        }
        if (j == 6)
            found = i;
    }
    ce.RegCloseKey(k);
    return found;
}

/* BTCore (sub_128C0) and nfBT.dll both build the mapping name with the ANSI sprintf (#719)
 * "AvrcpExtShareMemory_%d" and pass that char buffer to CreateFileMappingW, so the real object
 * name is the ANSI bytes read as UTF-16LE: 22 chars -> 11 WCHARs. Content (0x400 bytes):
 *   [0]=0xE2 [1]=len-1 [2..]=module payload from byte 1, i.e. [4]=0x11, [6..9]=song length (BE),
 *   [10..13]=position (BE), [14]=play status (0 stopped, 1 playing, 2 paused). */
static WCHAR mapname[12];
static void build_mapname(void)
{
    static const char an[] = "AvrcpExtShareMemory_17";
    int i;
    for (i = 0; i < 11; i++)
        mapname[i] = (WCHAR)((BYTE)an[2 * i] | ((BYTE)an[2 * i + 1] << 8));
    mapname[11] = 0;
}

static int read_play_state(DWORD *pos)
{
    HANDLE m;
    const BYTE *v;
    int r = -1;
    if (!g.have_map)
        return -1;
    m = ce.CreateFileMappingW(INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, 0x400, mapname);
    if (!m)
        return -1;
    v = (const BYTE *)ce.MapViewOfFile(m, FILE_MAP_READ, 0, 0, 0);
    if (v) {
        if (v[0] == 0xE2 && v[1] >= 13 && v[4] == AVRCP_PLAYSTATE && v[14] <= 4) {
            r = v[14];
            *pos = ((DWORD)v[10] << 24) | ((DWORD)v[11] << 16) | ((DWORD)v[12] << 8) | v[13];
        }
        ce.UnmapViewOfFile(v);
    }
    ce.CloseHandle(m);
    return r;
}

static void stop_timers(void)
{
    ce.KillTimer(g.hwnd, T_DETECT);
    ce.KillTimer(g.hwnd, T_DISC_TO);
    ce.KillTimer(g.hwnd, T_SETTLE);
    ce.KillTimer(g.hwnd, T_CONN_TO);
}

static void go_idle(void)
{
    stop_timers();
    g.phase = PH_IDLE;
}

static void arm(UINT id, UINT ms)
{
    ce.SetTimer(g.hwnd, id, ms, NULL);
}

static const WCHAR *initname(int i) { return i == INIT_PHONE ? L"PHONE" : i == INIT_CAR ? L"CAR" : L"?"; }

/* call active: HFP OUTGOING/INCOMING/ONGOING (4/5/6), or a CALLER_ID / CURRENT_CALLS / SCO-on
 * broadcast within the last CALL_HOLD_MS (defence in depth until a logged call proves the HFP states) */
static int in_call(void)
{
    /* the HFP state mapping is not yet proven by a logged call: anything but exactly 3 (CONNECTED),
     * including states never seen, counts as "possibly in a call" */
    return g.hfp != 3 || (g.call_seen && ce.GetTickCount() - g.call_tick < CALL_HOLD_MS);
}

static DWORD age_of(int valid, DWORD tick)
{
    return valid ? ce.GetTickCount() - tick : 0xFFFFFFFFu;
}

/* ------------------------------------------------------------ state machine */
static void on_profile(WPARAM w, LPARAM l)
{
    int pid = (int)(w & 0xFF), st = (int)((w >> 8) & 0xFF), prev;
    BYTE a[6];
    addr_from(w, l, a);
    g.profiles_seen++;
    if (pid == 1)
        LOG(L"PROFILE pid=1 HFP state %d -> %d (raw w=0x%X) dev=**:**:**:**:%02X:%02X phase=%d", g.hfp, st, w & 0xFFFF,
            a[4], a[5], g.phase);
    else
        LOG(L"PROFILE pid=%d state=%d dev=**:**:**:**:%02X:%02X phase=%d", pid, st, a[4], a[5], g.phase);

    if (pid == 1) {
        prev = g.hfp;
        g.hfp = st;
        if (st == 3 && prev != 3) {
            g.hfp3_tick = ce.GetTickCount();
            g.hfp3_valid = 1;
        }
        if (st <= 1) {  /* phone gone: new session next time */
            g.attempts = 0;
            g.own_est = 0;
            g.hfp3_valid = 0;
            g.svc_valid = 0;
            if (g.phase != PH_IDLE) {
                LOG(L"HFP down -> reset");
                go_idle();
            }
        } else if (prev != 3 && st == 3 && g.phase == PH_WATCH) {
            LOG(L"HFP back to CONNECTED (call ended?) -> re-check in %u ms", cfg.detect_ms);
            arm(T_DETECT, cfg.detect_ms);
        }
        return;
    }
    if (pid == 3) {
        g.avrcp = st;
        if (st <= 1)
            g.play = -1;
        return;
    }
    if (pid != 2)
        return;

    prev = g.a2dp;
    g.a2dp = st;
    memcpy(g.addr, a, 6);
    g.have_addr = 1;

    if (st >= 2 && st <= 4 && prev <= 1) {
        DWORD age = ce.GetTickCount() - g.car_req_tick;
        g.initiator = (g.car_req_valid && age < CAR_REQ_WINDOW_MS) ? INIT_CAR : INIT_PHONE;
        g.streaming = 0;
        g.extra_used = 0;
        g.call_rechecks = 0;
        /* per-connect summary: who opened it, and the car request timing relative to HFP and the
         * service-search result (tells the patch's early request apart from MediaPlayer's DO_CONNECT) */
        LOG(L"A2DP link starting, opened by %s: car request %s %d ms ago, HFP connected %d ms ago, service search %d ms ago (services 0x%X), car req - search = %d ms",
            initname(g.initiator), g.car_req_valid ? L"seen" : L"NOT seen", (int)age_of(g.car_req_valid, g.car_req_tick),
            (int)age_of(g.hfp3_valid, g.hfp3_tick), (int)age_of(g.svc_valid, g.svc_tick), g.svc_mask,
            (g.car_req_valid && g.svc_valid) ? (int)(g.car_req_tick - g.svc_tick) : 0x7FFFFFFF);
    }
    if (st == 4 && prev < 4 && !g.streaming) {
        /* every new link is watched; car-opened ones are only acted on when the phone says "playing" */
        ce.KillTimer(g.hwnd, T_CONN_TO);
        arm(T_DETECT, cfg.detect_ms);
        g.phase = PH_WATCH;
        LOG(L"A2DP connected (%s), waiting %u ms for stream start", initname(g.initiator), cfg.detect_ms);
    } else if (st == 5) {
        g.streaming = 1;
        if (g.phase != PH_IDLE || g.attempts)
            LOG(L"A2DP streaming (state 5); attempts used=%u -> OK", g.attempts);
        go_idle();
        g.attempts = 0;
    } else if (st <= 1) {
        g.streaming = 0;
        ce.KillTimer(g.hwnd, T_DETECT);
        if (g.phase == PH_DISC_SENT) {
            ce.KillTimer(g.hwnd, T_DISC_TO);
            g.phase = PH_SETTLE;
            arm(T_SETTLE, cfg.settle_ms);
        } else if (g.phase == PH_WATCH || g.phase == PH_WAITPLAY) {
            g.phase = PH_IDLE;
        }
    }
}

static void on_stream(WPARAM w)
{
    LOG(L"A2DP_STREAM_STATE w=%u (1=play)", w);
    if (w == 1) {
        g.streaming = 1;
        if (g.phase == PH_WATCH || g.phase == PH_WAITPLAY || g.phase == PH_CONN_SENT) {
            LOG(L"stream started; attempts used=%u -> OK", g.attempts);
            go_idle();
            g.attempts = 0;
        }
    }
}

static void on_avrcp(WPARAM w, LPARAM l)
{
    DWORD pos = 0;
    int p;
    if (w != AVRCP_PLAYSTATE) {
        LOG(L"WM_NFORE_UI_AVRCP_STATE w=%u l=%d", w, l);
        return;
    }
    p = read_play_state(&pos);
    if (p < 0) {
        if (!g.map_warned) {
            g.map_warned = 1;
            LOG(L"AVRCP play-state response seen, but shared memory unreadable (map fn %s)",
                g.have_map ? L"ok" : L"missing");
        }
        return;
    }
    if (p != g.play)
        LOG(L"AVRCP play status %d (0 stop,1 play,2 pause) pos=%u ms phase=%d", p, pos, g.phase);
    g.play = p;
    if (p == 1 && g.phase == PH_WAITPLAY && !g.streaming) {
        LOG(L"phone now playing on a silent link -> re-check in %u ms", PLAY_GRACE_MS);
        g.phase = PH_WATCH;
        g.extra_used = 1;
        arm(T_DETECT, PLAY_GRACE_MS);
    }
}

static void on_core_establish(WPARAM w, LPARAM l)
{
    if (l != 2) {
        LOG(L"CORE ESTABLISH_SLC idx=%u profile=%d", w, l);
        return;
    }
    g.car_req_tick = ce.GetTickCount();
    g.car_req_valid = 1;
    if (g.own_est > 0) {
        g.own_est--;
        LOG(L"CORE ESTABLISH_SLC idx=%u profile=2 (our own request)", w);
        return;
    }
    LOG(L"CORE ESTABLISH_SLC idx=%u profile=2 from another app (phase=%d)", w, g.phase);
    if (g.phase == PH_SETTLE) {  /* PhoneApplication/MediaPlayer reconnects on its own: let it */
        ce.KillTimer(g.hwnd, T_SETTLE);
        g.phase = PH_CONN_SENT;
        arm(T_CONN_TO, CONN_TIMEOUT_MS);
        LOG(L"someone else re-connects A2DP, not sending our own request");
    }
}

static void detect_expired(void)
{
    if (g.a2dp != 4 || g.streaming || !g.have_addr) {
        g.phase = PH_IDLE;
        return;
    }
    if (in_call()) {  /* HFPS_OUTGOING/INCOMING/ONGOING_CALL or call broadcast: never touch the link */
        /* log the first and every 10th re-check only; stop watching after ~10 min (bounded log/timer) */
        if (g.call_rechecks % 10 == 0)
            LOG(L"no stream, but possible call (HFP state %d, call msg %d) -> re-check later (#%u)", g.hfp,
                g.call_seen, g.call_rechecks);
        if (++g.call_rechecks > 85) {
            LOG(L"possible call for ~10 min -> stop watching this link");
            g.phase = PH_IDLE;
            return;
        }
        arm(T_DETECT, cfg.detect_ms);
        return;
    }
    if (g.play == 0 || g.play == 2 || g.play == 3 || g.play == 4) {
        LOG(L"no stream, phone reports play status %d (not playing) -> waiting for play", g.play);
        g.phase = PH_WAITPLAY;
        return;
    }
    if (g.play < 0) {
        if (g.initiator != INIT_PHONE) {  /* car-opened, no evidence the phone wants to play */
            LOG(L"no stream on a %s-opened link, phone play status unknown -> no action", initname(g.initiator));
            g.phase = PH_IDLE;
            return;
        }
        if (!g.extra_used) {
            g.extra_used = 1;
            LOG(L"no stream, phone play status unknown -> waiting %u ms more", UNKNOWN_EXTRA_MS);
            arm(T_DETECT, UNKNOWN_EXTRA_MS);
            return;
        }
        if (g.attempts >= 1 && cfg.act) {  /* without play evidence: one attempt per session only */
            LOG(L"no stream, play status unknown, already tried once -> giving up for this session");
            g.phase = PH_IDLE;
            return;
        }
    }
    g.idx = paired_index(g.addr);
    if (!cfg.act) {
        LOG(L"BUG CASE DETECTED: A2DP up without stream (opened by %s, play=%d, paired idx %d). LOG-ONLY mode -> no action",
            initname(g.initiator), g.play, g.idx);
        g.phase = PH_IDLE;
        return;
    }
    if (g.attempts >= cfg.max_attempts) {
        LOG(L"no stream, max attempts (%u) reached -> giving up for this session", cfg.max_attempts);
        g.phase = PH_IDLE;
        return;
    }
    if (g.total >= MAX_PER_BOOT) {
        LOG(L"no stream, but %u attempts already made since boot -> no more actions", g.total);
        g.phase = PH_IDLE;
        return;
    }
    if (g.idx < 0) {
        LOG(L"no stream, but device not found in PairedDeviceAP (err %d) -> no action", g.idx);
        g.phase = PH_IDLE;
        return;
    }
    g.attempts++;
    g.total++;
    g.own_est = 0;
    LOG(L"no stream (play=%d) -> attempt %u: DISCONNECT_SLC(A2DP), paired idx %d", g.play, g.attempts, g.idx);
    g.phase = PH_DISC_SENT;
    ce.PostMessageW(HWND_BROADCAST, msgid[M_C_DISC],
                    (WPARAM)2 | ((WPARAM)g.addr[4] << 16) | ((WPARAM)g.addr[5] << 24),
                    (LPARAM)(g.addr[0] | (g.addr[1] << 8) | (g.addr[2] << 16) | ((DWORD)g.addr[3] << 24)));
    arm(T_DISC_TO, DISC_TIMEOUT_MS);
}

static void on_timer(UINT id)
{
    ce.KillTimer(g.hwnd, id);
    switch (id) {
    case T_DETECT:
        if (g.phase == PH_WATCH)
            detect_expired();
        break;
    case T_DISC_TO:
        if (g.phase == PH_DISC_SENT) {
            LOG(L"A2DP did not go down within %u ms -> abort", DISC_TIMEOUT_MS);
            g.phase = PH_IDLE;
        }
        break;
    case T_SETTLE:
        if (g.phase != PH_SETTLE)
            break;
        if (g.a2dp > 1) {
            LOG(L"A2DP already re-opened by someone (state %d) -> watching that one", g.a2dp);
            g.phase = PH_IDLE;  /* the state-4 handler re-arms detection, attempts are counted */
            break;
        }
        if (in_call()) {  /* a call started during disconnect/settle: re-connect only after it */
            if (!g.settle_call_logged)
                LOG(L"possible call (HFP state %d) -> holding the A2DP re-connect until HFP is CONNECTED and no call msg", g.hfp);
            g.settle_call_logged = 1;
            arm(T_SETTLE, SETTLE_CALL_RETRY_MS);
            break;
        }
        g.settle_call_logged = 0;
        LOG(L"sending PAIRED_ESTABLISH_SLC(idx %d, profile 2) = car opens A2DP", g.idx);
        g.phase = PH_CONN_SENT;
        g.own_est++;
        ce.PostMessageW(HWND_BROADCAST, msgid[M_C_EST], (WPARAM)g.idx, 2);
        arm(T_CONN_TO, CONN_TIMEOUT_MS);
        break;
    case T_CONN_TO:
        if (g.phase == PH_CONN_SENT) {
            LOG(L"no A2DP stream %u ms after car re-connect (A2DP state %d)", CONN_TIMEOUT_MS, g.a2dp);
            g.phase = PH_IDLE;
        }
        break;
    case T_PROVEN:
        if (ce.GetTickCount() - g.start_tick < PROVEN_UPTIME_MS || !g.profiles_seen) {
            arm(T_PROVEN, 60000);
            break;
        }
        write_proven();
        break;
    }
}

static void on_call_msg(int m, WPARAM w, LPARAM l)
{
    LOG(L"%s w=%u l=%d", msgnames[m], w, l);
    if (m == M_SCO && w == 0)  /* SCO audio off */
        return;
    g.call_tick = ce.GetTickCount();
    g.call_seen = 1;
}

static void on_fwd(int m, WPARAM w, LPARAM l)
{
    switch (m) {
    case M_PROFILE: on_profile(w, l); break;
    case M_STREAM: on_stream(w); break;
    case M_AVRCP: on_avrcp(w, l); break;
    case M_C_EST: on_core_establish(w, l); break;
    case M_C_DISC:
        LOG(L"CORE DISCONNECT_SLC option=%u dev=**:**:**:**:%02X:%02X", w & 0xFF, (w >> 16) & 0xFF, (w >> 24) & 0xFF);
        break;
    case M_C_CLOSE: case M_C_PWROFF: case M_POWER:
        LOG(L"%s w=%u l=%d -> reset", msgnames[m], w, l);
        go_idle();
        g.own_est = 0;
        break;
    case M_CALLERID: case M_CURCALLS: case M_SCO:
        on_call_msg(m, w, l);
        break;
    case M_SVC:  /* BTCore PostMessage(HWND_BROADCAST, UI_SERVICE_SEARCH, (WORD)services, 0) at 0x1B814 */
        g.svc_tick = ce.GetTickCount();
        g.svc_valid = 1;
        g.svc_mask = (UINT)(w & 0xFFFF);
        LOG(L"SERVICE_SEARCH result services=0x%X (HFP connected %d ms ago)", g.svc_mask, (int)age_of(g.hfp3_valid, g.hfp3_tick));
        break;
    default:  /* CONNECTED_DEV, DISCONNECT_DEV, INITIAL_COMPLETE, POWER_ON: log only */
        LOG(L"%s w=%u l=%d", msgnames[m], w, l);
        break;
    }
}

static LRESULT wndproc(HWND h, UINT msg, WPARAM w, LPARAM l)
{
    int i;
    /* BTCore sends PROFILE_STATE with SendMessageW (COREDLL #868) to HWND_BROADCAST:
     * store it, post a registered message to ourselves and return immediately. */
    for (i = 0; i < M_COUNT; i++)
        if (msgid[i] && msg == msgid[i]) {
            UINT slot = ring_head % RING;
            if (ring_head - ring_tail >= RING) {
                ring_drops++;
                return 0;
            }
            ring[slot].m = i; ring[slot].w = w; ring[slot].l = l;
            if (ce.PostMessageW(h, msg_fwd, (WPARAM)slot, 0))
                ring_head++;
            else
                ring_drops++;
            return 0;
        }
    if (msg_fwd && msg == msg_fwd) {
        if (ring_tail != ring_head && w == ring_tail % RING) {
            int m = ring[w].m;
            WPARAM fw = ring[w].w;
            LPARAM fl = ring[w].l;
            ring_tail++;
            if (ring_drops) {
                LOG(L"%u broadcasts dropped (queue full)", ring_drops);
                ring_drops = 0;
            }
            on_fwd(m, fw, fl);
        }
        return 0;
    }
    if (msg == WM_TIMER) {
        on_timer(w);
        return 0;
    }
    if (msg_quit && msg == msg_quit) {
        ce.PostQuitMessage(0);
        return 0;
    }
    return ce.DefWindowProcW(h, msg, w, l);
}

static void parse_args(const WCHAR *cmd)
{
    const WCHAR *p;
    if (!cmd)
        return;
    if (wfind(cmd, L"/act"))
        cfg.act = 1;
    if ((p = wfind(cmd, L"/detect=")))
        cfg.detect_ms = wtou(p + 8);
    if ((p = wfind(cmd, L"/settle=")))
        cfg.settle_ms = wtou(p + 8);
    if ((p = wfind(cmd, L"/max=")))
        cfg.max_attempts = wtou(p + 5);
    if (cfg.detect_ms < 2000) cfg.detect_ms = 2000;
    if (cfg.detect_ms > 60000) cfg.detect_ms = 60000;
    if (cfg.settle_ms > 5000) cfg.settle_ms = 5000;
    if (cfg.max_attempts > 5) cfg.max_attempts = 5;
}

int WinMainCRTStartup(HINSTANCE hinst, HINSTANCE prev, LPWSTR cmd, int show)
{
    WNDCLASSW wc;
    MSG m;
    HWND other;
    int i, bad, rc;
    (void)prev; (void)show;

    bad = ce_resolve();
    if (bad && (!ce.CreateFileW || !ce.wsprintfW || !ce.GetLocalTime || !ce.GetTickCount || !ce.WriteFile ||
                !ce.CloseHandle || !ce.GetFileSize || !ce.SetFilePointer || !ce.CreateDirectoryW))
        return 2;  /* cannot even log */
    ce.CreateDirectoryW(LOGDIR, NULL);
    if (bad) {
        static WCHAR n[40];
        for (i = 0; ce_missing && ce_missing[i] && i < 39; i++) n[i] = (WCHAR)ce_missing[i];
        n[i] = 0;
        LOG(L"A2dpGuard " VERSION L": %d coredll functions missing (first: %s) -> exit", bad, n);
        return 3;
    }
    msg_quit = ce.RegisterWindowMessageW(L"A2DPGUARD_QUIT");
    if (cmd && wfind(cmd, L"/quit")) {
        other = ce.FindWindowW(CLASSNAME, NULL);
        if (other && msg_quit)
            ce.PostMessageW(other, msg_quit, 0, 0);
        LOG(L"A2dpGuard " VERSION L": /quit -> %s", other ? L"quit sent to running instance" : L"no instance running");
        return 0;
    }
    if (file_exists(DISABLEFILE)) {
        LOG(L"A2dpGuard " VERSION L": disable.txt present -> exit");
        return 0;
    }
    /* single instance: a named mutex closes the start-up race (two Run()s within ms); FindWindow as backup.
     * The mutex handle is never closed; the kernel releases it when the process ends. */
    if (!ce.CreateMutexW(NULL, FALSE, MUTEXNAME) || ce.GetLastError() == ERROR_ALREADY_EXISTS ||
        ce.FindWindowW(CLASSNAME, NULL)) {
        LOG(L"A2dpGuard " VERSION L": already running -> exit");
        return 1;
    }
    parse_args(cmd);
    if (file_exists(ACTFILE))
        cfg.act = 1;
    msg_fwd = ce.RegisterWindowMessageW(L"A2DPGUARD_FWD");
    for (i = 0; i < M_COUNT; i++)
        msgid[i] = ce.RegisterWindowMessageW(msgnames[i]);
    g.start_tick = ce.GetTickCount();
    g.a2dp = g.hfp = g.avrcp = -1;
    g.play = -1;
    g.have_map = ce_opt_missing == 0;
    build_mapname();

    memset(&wc, 0, sizeof(wc));
    wc.lpfnWndProc = wndproc;
    wc.hInstance = hinst;
    wc.lpszClassName = CLASSNAME;
    if (!ce.RegisterClassW(&wc)) {
        LOG(L"RegisterClassW failed -> exit");
        return 4;
    }
    /* hidden top-level window, created like nfBT.dll's own receiver window (style 0, never shown):
     * HWND_BROADCAST only reaches top-level windows */
    g.hwnd = ce.CreateWindowExW(0, CLASSNAME, L"A2dpGuard", 0, CW_USEDEFAULT, 0, CW_USEDEFAULT, 0, NULL, NULL,
                                hinst, NULL);
    if (!g.hwnd) {
        LOG(L"CreateWindowExW failed -> exit");
        return 5;
    }
    i = file_exists(PROVENFILE);
    LOG(L"A2dpGuard " VERSION L" started: mode=%s detect=%u settle=%u max=%u avrcp-map=%s proven=%s PROFILE_STATE=0x%X STREAM=0x%X AVRCP=0x%X EST=0x%X DISC=0x%X FWD=0x%X",
        cfg.act ? L"ACT" : L"LOG-ONLY", cfg.detect_ms, cfg.settle_ms, cfg.max_attempts, g.have_map ? L"yes" : L"no",
        i ? L"yes" : L"no", msgid[M_PROFILE], msgid[M_STREAM], msgid[M_AVRCP], msgid[M_C_EST], msgid[M_C_DISC], msg_fwd);
    if (!i)
        arm(T_PROVEN, 60000);
    for (i = 0; i < M_COUNT; i++)
        if (!msgid[i])
            LOG(L"RegisterWindowMessageW(%s) failed", msgnames[i]);
    if (!msg_fwd) {
        LOG(L"RegisterWindowMessageW(A2DPGUARD_FWD) failed -> exit");
        return 6;
    }

    while ((rc = ce.GetMessageW(&m, NULL, 0, 0)) > 0) {
        ce.TranslateMessage(&m);
        ce.DispatchMessageW(&m);
    }
    stop_timers();
    ce.KillTimer(g.hwnd, T_PROVEN);
    LOG(L"A2dpGuard exit (GetMessage returned %d)", rc);
    return 0;
}
