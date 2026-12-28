/* Minimal Windows CE declarations for a freestanding arm-none-eabi build.
 * Build flags MUST include: -marm -march=armv4t -fshort-wchar -fno-short-enums
 * All coredll functions are called through pointers resolved at run time
 * (see rt.c); the PE import table only contains LoadLibraryW + GetProcAddressA
 * from COREDLL.dll (the same two by-name imports MortScript.exe uses on this unit). */
#ifndef CE_H
#define CE_H

typedef unsigned short WCHAR;
typedef unsigned int UINT, DWORD, WPARAM, BOOL_U;
typedef int BOOL, LONG, LPARAM, LRESULT;
typedef unsigned char BYTE;
typedef unsigned short WORD;
typedef void *HANDLE, *HWND, *HINSTANCE, *HMODULE, *HKEY, *HICON, *HBRUSH, *HMENU, *LPVOID;
typedef const WCHAR *LPCWSTR;
typedef WCHAR *LPWSTR;
typedef LRESULT (*WNDPROC)(HWND, UINT, WPARAM, LPARAM);
typedef void (*FARPROC)(void);

_Static_assert(sizeof(WCHAR) == 2, "need -fshort-wchar");
_Static_assert(sizeof(L'a') == 2 || sizeof(L'a') == 4, "");

#define NULL ((void *)0)
#define TRUE 1
#define FALSE 0
#define HWND_BROADCAST ((HWND)0xFFFF)
#define HKEY_CURRENT_USER ((HKEY)0x80000001)
#define WM_DESTROY 0x0002
#define WM_TIMER 0x0113
#define WM_USER 0x0400
#define WS_POPUP 0x80000000u
#define GENERIC_WRITE 0x40000000u
#define FILE_SHARE_READ 1
#define OPEN_ALWAYS 4
#define FILE_ATTRIBUTE_NORMAL 0x80
#define FILE_END 2
#define INVALID_HANDLE_VALUE ((HANDLE)-1)
#define ERROR_SUCCESS 0
#define REG_SZ 1
#define ERROR_ALREADY_EXISTS 183
#define GENERIC_READ 0x80000000u
#define OPEN_EXISTING 3
#define FILE_SHARE_WRITE 2
#define PAGE_READWRITE 4
#define FILE_MAP_READ 4
#define CW_USEDEFAULT ((int)0x80000000)

typedef struct { UINT style; WNDPROC lpfnWndProc; int cbClsExtra; int cbWndExtra; HINSTANCE hInstance;
                 HICON hIcon; HANDLE hCursor; HBRUSH hbrBackground; LPCWSTR lpszMenuName; LPCWSTR lpszClassName; } WNDCLASSW;
typedef struct { LONG x, y; } POINT;
typedef struct { HWND hwnd; UINT message; WPARAM wParam; LPARAM lParam; DWORD time; POINT pt; } MSG;
typedef struct { WORD wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds; } SYSTEMTIME;

/* resolved API table (rt.c) */
struct ce_api {
    WORD (*RegisterClassW)(const WNDCLASSW *);
    HWND (*CreateWindowExW)(DWORD, LPCWSTR, LPCWSTR, DWORD, int, int, int, int, HWND, HMENU, HINSTANCE, LPVOID);
    LRESULT (*DefWindowProcW)(HWND, UINT, WPARAM, LPARAM);
    BOOL (*GetMessageW)(MSG *, HWND, UINT, UINT);
    BOOL (*TranslateMessage)(const MSG *);
    LRESULT (*DispatchMessageW)(const MSG *);
    void (*PostQuitMessage)(int);
    UINT (*SetTimer)(HWND, UINT, UINT, void *);
    BOOL (*KillTimer)(HWND, UINT);
    BOOL (*PostMessageW)(HWND, UINT, WPARAM, LPARAM);
    UINT (*RegisterWindowMessageW)(LPCWSTR);
    HWND (*FindWindowW)(LPCWSTR, LPCWSTR);
    DWORD (*GetTickCount)(void);
    void (*GetLocalTime)(SYSTEMTIME *);
    LONG (*RegOpenKeyExW)(HKEY, LPCWSTR, DWORD, DWORD, HKEY *);
    LONG (*RegQueryValueExW)(HKEY, LPCWSTR, DWORD *, DWORD *, BYTE *, DWORD *);
    LONG (*RegCloseKey)(HKEY);
    HANDLE (*CreateFileW)(LPCWSTR, DWORD, DWORD, void *, DWORD, DWORD, HANDLE);
    BOOL (*WriteFile)(HANDLE, const void *, DWORD, DWORD *, void *);
    DWORD (*SetFilePointer)(HANDLE, LONG, LONG *, DWORD);
    DWORD (*GetFileSize)(HANDLE, DWORD *);
    BOOL (*CloseHandle)(HANDLE);
    BOOL (*CreateDirectoryW)(LPCWSTR, void *);
    BOOL (*DeleteFileW)(LPCWSTR);
    BOOL (*MoveFileW)(LPCWSTR, LPCWSTR);
    int (*wsprintfW)(LPWSTR, LPCWSTR, ...);
    HANDLE (*CreateMutexW)(void *, BOOL, LPCWSTR);
    DWORD (*GetLastError)(void);
    /* optional (AVRCP play-state reading); the guard runs without them */
    HANDLE (*CreateFileMappingW)(HANDLE, void *, DWORD, DWORD, DWORD, LPCWSTR);
    void *(*MapViewOfFile)(HANDLE, DWORD, DWORD, DWORD, DWORD);
    BOOL (*UnmapViewOfFile)(const void *);
};
#define CE_N_OPTIONAL 3
extern struct ce_api ce;
int ce_resolve(void);                 /* returns number of unresolved REQUIRED entries */
extern const char *ce_missing;        /* name of first unresolved required entry */
extern int ce_opt_missing;            /* number of unresolved optional entries */

/* tiny runtime */
void *memset(void *d, int c, unsigned n);
void *memcpy(void *d, const void *s, unsigned n);
int wlen(const WCHAR *s);
int wieq(const WCHAR *a, const WCHAR *b);   /* case-insensitive equality */
const WCHAR *wfind(const WCHAR *hay, const WCHAR *needle);
unsigned wtou(const WCHAR *s);              /* decimal */

#endif
