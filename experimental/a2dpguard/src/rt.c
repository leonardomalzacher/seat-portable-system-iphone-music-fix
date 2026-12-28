/* Runtime support: import slots, API resolution, tiny string helpers. */
#include "ce.h"

/* PE import address table for COREDLL.dll. elf2pe.py builds the import
 * directory so that the loader fills exactly these slots, in this order:
 *   [0] LoadLibraryW   [1] GetProcAddressA   [2] terminator (0)
 * The array must stay in its own section; elf2pe.py finds it via symbol __iat. */
__attribute__((section(".iat"), used)) void *__iat[3] = {0, 0, 0};

typedef HMODULE (*PFN_LoadLibraryW)(LPCWSTR);
typedef void *(*PFN_GetProcAddressA)(HMODULE, const char *);

struct ce_api ce;
const char *ce_missing;

/* Names in the order of struct ce_api. Ordinal fallbacks only where the ordinal
 * is proven by the unit's own binaries (nfBT.dll/BTCore.exe call sites). */
static const struct { const char *name; unsigned ord; } tbl[] = {
    {"RegisterClassW", 0}, {"CreateWindowExW", 0}, {"DefWindowProcW", 0},
    {"GetMessageW", 0}, {"TranslateMessage", 0}, {"DispatchMessageW", 0},
    {"PostQuitMessage", 0}, {"SetTimer", 0}, {"KillTimer", 0},
    {"PostMessageW", 865}, {"RegisterWindowMessageW", 891}, {"FindWindowW", 0},
    {"GetTickCount", 0}, {"GetLocalTime", 0},
    {"RegOpenKeyExW", 0}, {"RegQueryValueExW", 463}, {"RegCloseKey", 0},
    {"CreateFileW", 0}, {"WriteFile", 0}, {"SetFilePointer", 0}, {"GetFileSize", 0},
    {"CloseHandle", 0}, {"CreateDirectoryW", 0}, {"DeleteFileW", 0}, {"MoveFileW", 0},
    {"wsprintfW", 0}, {"CreateMutexW", 0}, {"GetLastError", 0},
    /* optional; ordinals = the call sites in BTCore.exe sub_128C0 / nfBT.dll 0x10C6F0
     * (CreateFileMappingW(-1,0,PAGE_READWRITE,0,0x400,name) #548, MapViewOfFile #549, UnmapViewOfFile #550) */
    {"CreateFileMappingW", 548}, {"MapViewOfFile", 549}, {"UnmapViewOfFile", 550},
};
_Static_assert(sizeof(tbl) / sizeof(tbl[0]) == sizeof(struct ce_api) / sizeof(void *), "table mismatch");
#define N_TBL (sizeof(tbl) / sizeof(tbl[0]))

int ce_opt_missing;

int ce_resolve(void)
{
    PFN_LoadLibraryW ll = (PFN_LoadLibraryW)__iat[0];
    PFN_GetProcAddressA gp = (PFN_GetProcAddressA)__iat[1];
    void **slot = (void **)&ce;
    int bad = 0;
    unsigned i;
    HMODULE h;
    if (!ll || !gp)
        return 998;
    h = ll(L"coredll.dll");
    if (!h)
        return 999;
    for (i = 0; i < N_TBL; i++) {
        void *p = gp(h, tbl[i].name);
        if (!p && tbl[i].ord)
            p = gp(h, (const char *)tbl[i].ord);
        slot[i] = p;
        if (!p) {
            if (i >= N_TBL - CE_N_OPTIONAL) {
                ce_opt_missing++;
            } else {
                if (!bad)
                    ce_missing = tbl[i].name;
                bad++;
            }
        }
    }
    if (ce_opt_missing)  /* all-or-nothing: never call a half-resolved optional group */
        ce.CreateFileMappingW = 0, ce.MapViewOfFile = 0, ce.UnmapViewOfFile = 0;
    return bad;
}

void *memset(void *d, int c, unsigned n)
{
    unsigned char *p = d;
    while (n--)
        *p++ = (unsigned char)c;
    return d;
}

void *memcpy(void *d, const void *s, unsigned n)
{
    unsigned char *p = d;
    const unsigned char *q = s;
    while (n--)
        *p++ = *q++;
    return d;
}

int wlen(const WCHAR *s)
{
    int n = 0;
    while (s[n])
        n++;
    return n;
}

static WCHAR wlow(WCHAR c) { return (c >= 'A' && c <= 'Z') ? (WCHAR)(c + 32) : c; }

int wieq(const WCHAR *a, const WCHAR *b)
{
    while (*a && wlow(*a) == wlow(*b))
        a++, b++;
    return *a == 0 && *b == 0;
}

const WCHAR *wfind(const WCHAR *hay, const WCHAR *needle)
{
    int n = wlen(needle), i;
    for (; *hay; hay++) {
        for (i = 0; i < n && hay[i] && wlow(hay[i]) == wlow(needle[i]); i++)
            ;
        if (i == n)
            return hay;
    }
    return NULL;
}

unsigned wtou(const WCHAR *s)
{
    unsigned v = 0;
    while (*s >= '0' && *s <= '9')
        v = v * 10 + (unsigned)(*s++ - '0');
    return v;
}
