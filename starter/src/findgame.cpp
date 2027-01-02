// findgame.cpp: every mod that looks for the game among Windows' modules finds it.
//
// Most launchers load the game as a DLL (larp-image-<number>.dll and the like), or it is the program itself. On CNF it is plain memory that Windows
// knows nothing of, so a mod that asks Windows finds nothing. Here the mods get the answers that they would get in larp: the game is the last one in
// the list of modules, it has a name and a size, its memory counts as an image, and a mod that wants to be told when a DLL is loaded is told of the
// game once. For this the mods' own import slots are changed, after Windows has filled them and before the mod's first code runs. That goes for every
// DLL and ASI below mods, plugins and scripts and for ViceHook's copies of the ASIs. Nobody else's calls are touched, not CNF's and not the game's.
// A mod that walks through Windows' inner list of modules by hand isn't helped by this.
// The same way one more question gets an answer of its own: the one for an old joystick, see hJoy.
#include "starter.h"
#include <intrin.h>
#include <psapi.h>
#include <tlhelp32.h>
#include <algorithm>

static const wchar_t kGameFile[] = L"larp-image-6af783d4.dll";     // mods know names like this one from larp
static const wchar_t kGameExe[] = L"game_scarlett_master.exe";     // a few ask for the name that the game has on the console
static wstring g_gameAs;                                           // the path that goes with the name. There is no such file
static std::vector<wstring> g_roots;                               // folders whose DLLs are mods, with a backslash at the end
static std::vector<wstring> g_these, g_notThese, g_mainToo;        // [find_game] X=on, X=off, X=main
static std::vector<wstring> g_list, g_told;                        // ... X=list, X=list,told
static bool g_everyMod;                                            // find_game=1: also those that the ini doesn't name

struct Helped {
    wstring name;
    uintptr_t from = 0, to = 0;
    bool main = false;  // the game counts as the program itself for this one
    bool told = true;   // it hears of the game's "load" if it asks for that
    volatile LONG asked = 0;
    volatile LONG pads = 0;  // it asked for an old joystick. 1: it knows XInput too, 2: it knows nothing else
};
static Helped g_helped[1024];  // filled while Windows loads a DLL (one at a time)
static volatile LONG g_helpedN;

typedef struct {
    USHORT Length, MaximumLength;
    const wchar_t* Buffer;
} Name;
typedef struct {
    ULONG Flags;
    const Name* FullDllName;
    const Name* BaseDllName;
    void* DllBase;
    ULONG SizeOfImage;
} Loaded;
typedef void(CALLBACK* Notify)(ULONG, const Loaded*, void*);
typedef LONG(NTAPI* Register)(ULONG, Notify, void*, void**);
typedef LONG(NTAPI* Unregister)(void*);
static Register g_register;  // ntdll's LdrRegisterDllNotification, and the one that ends it
static Unregister g_unregister;
struct Listener {
    Notify callback;
    void *context, *cookie;
    string who;
};
static SRWLOCK g_listenLock = SRWLOCK_INIT;
static std::vector<Listener> g_listeners;

static Helped* helpedAt(const void* p) {
    for (LONG i = 0; i < g_helpedN; i++)
        if (uintptr_t(p) >= g_helped[i].from && uintptr_t(p) < g_helped[i].to) return &g_helped[i];
    return nullptr;
}
static volatile LONG g_counting = 1;  // until the game starts
static void asks(const void* from, const char* what) {  // the mod whose code is at FROM got the game as an answer
    Helped* h = g_counting ? helpedAt(from) : nullptr;
    if (h && !InterlockedExchange(&h->asked, 1)) detail("  %s %s", u8(h->name).c_str(), what);
}
static bool gameThere() { return g_size || !imageMissing(); }
static bool isGame(HMODULE m) { return uintptr_t(m) == kBase && gameThere(); }
static HMODULE game() { return reinterpret_cast<HMODULE>(kBase); }
static bool ourselves(HANDLE p) { return p == GetCurrentProcess() || GetProcessId(p) == GetCurrentProcessId(); }

// ------------------------------------------------------------------------------------------------ the answers
static BOOL modulesFor(const void* from, HANDLE p, HMODULE* list, DWORD room, LPDWORD need) {
    DWORD n = 0;
    const BOOL ok = K32EnumProcessModules(p, list, room, &n);
    if (need) *need = n;
    if (!ok || !ourselves(p) || !gameThere()) return ok;
    asks(from, "asks Windows for the list of modules");
    if (need) *need = n + DWORD(sizeof(HMODULE));
    if (list && n + sizeof(HMODULE) <= room) list[n / sizeof(HMODULE)] = game();  // after the last one
    return ok;
}
static BOOL WINAPI hEnumModules(HANDLE p, HMODULE* list, DWORD room, LPDWORD need) { return modulesFor(_ReturnAddress(), p, list, room, need); }
static BOOL WINAPI hEnumModulesEx(HANDLE p, HMODULE* list, DWORD room, LPDWORD need, DWORD) { return modulesFor(_ReturnAddress(), p, list, room, need); }
static BOOL WINAPI hModuleInfo(HANDLE p, HMODULE m, LPMODULEINFO i, DWORD n) {
    if (!isGame(m) || n < sizeof(MODULEINFO) || !i) return K32GetModuleInformation(p, m, i, n);
    asks(_ReturnAddress(), "asks for the size of the game's module");
    i->lpBaseOfDll = game(), i->SizeOfImage = DWORD(g_size), i->EntryPoint = g_entry;
    return TRUE;
}
static DWORD giveW(const wstring& s, LPWSTR out, DWORD room) {
    if (!out || !room) return 0;
    const DWORD n = std::min(DWORD(s.size()), room - 1);
    memcpy(out, s.c_str(), n * sizeof(wchar_t));
    out[n] = 0;
    SetLastError(n < s.size() ? ERROR_INSUFFICIENT_BUFFER : ERROR_SUCCESS);
    return n < s.size() ? room : n;
}
static string ansi(const wstring& w) {  // in the process's code page, as Windows' own A functions do it
    char b[2048] = "";
    WideCharToMultiByte(CP_ACP, 0, w.c_str(), -1, b, sizeof b, nullptr, nullptr);
    return b;
}
static DWORD giveA(const wstring& w, LPSTR out, DWORD room) {
    if (!out || !room) return 0;
    const string s = ansi(w);
    const DWORD n = std::min(DWORD(s.size()), room - 1);
    memcpy(out, s.c_str(), n);
    out[n] = 0;
    SetLastError(n < s.size() ? ERROR_INSUFFICIENT_BUFFER : ERROR_SUCCESS);
    return n < s.size() ? room : n;
}
static DWORD WINAPI hFileNameW(HMODULE m, LPWSTR out, DWORD room) {
    if (!isGame(m)) return GetModuleFileNameW(m, out, room);
    asks(_ReturnAddress(), "asks for the name of the game's module");
    return giveW(g_gameAs, out, room);
}
static DWORD WINAPI hFileNameA(HMODULE m, LPSTR out, DWORD room) {
    if (!isGame(m)) return GetModuleFileNameA(m, out, room);
    asks(_ReturnAddress(), "asks for the name of the game's module");
    return giveA(g_gameAs, out, room);
}
static DWORD WINAPI hFileNameExW(HANDLE p, HMODULE m, LPWSTR out, DWORD room) { return isGame(m) ? giveW(g_gameAs, out, room) : K32GetModuleFileNameExW(p, m, out, room); }
static DWORD WINAPI hFileNameExA(HANDLE p, HMODULE m, LPSTR out, DWORD room) { return isGame(m) ? giveA(g_gameAs, out, room) : K32GetModuleFileNameExA(p, m, out, room); }
static DWORD WINAPI hBaseNameW(HANDLE p, HMODULE m, LPWSTR out, DWORD room) { return isGame(m) ? giveW(kGameFile, out, room) : K32GetModuleBaseNameW(p, m, out, room); }
static DWORD WINAPI hBaseNameA(HANDLE p, HMODULE m, LPSTR out, DWORD room) { return isGame(m) ? giveA(kGameFile, out, room) : K32GetModuleBaseNameA(p, m, out, room); }

static bool gameByName(const wchar_t* n) { return (!_wcsicmp(n, kGameFile) || !_wcsicmp(n, kGameExe) || !_wcsicmp(n, g_gameAs.c_str())) && gameThere(); }
static HMODULE byName(const void* from, const wchar_t* name) {  // null: not the game
    if (name) return gameByName(name) ? asks(from, "asks for the game's module by its name"), game() : nullptr;
    const Helped* h = helpedAt(from);
    return h && h->main && gameThere() ? asks(from, "asks for the program's own module"), game() : nullptr;
}
static const wchar_t* widened(LPCSTR name, wchar_t (&out)[600]) { return name && MultiByteToWideChar(CP_ACP, 0, name, -1, out, 600) ? out : name ? L"" : nullptr; }
static HMODULE WINAPI hHandleW(LPCWSTR name) {
    HMODULE m = byName(_ReturnAddress(), name);
    return m ? m : GetModuleHandleW(name);
}
static HMODULE WINAPI hHandleA(LPCSTR name) {
    wchar_t w[600];
    HMODULE m = byName(_ReturnAddress(), widened(name, w));
    return m ? m : GetModuleHandleA(name);
}
static bool handleEx(const void* from, DWORD flags, const void* place, const wchar_t* name, HMODULE* out) {
    const bool byPlace = (flags & GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS) != 0;
    if (!out || !(byPlace ? inGame(place) : name && gameByName(name))) return false;
    asks(from, byPlace ? "asks which module a place in the game belongs to" : "asks for the game's module by its name");
    return *out = game(), true;
}
static BOOL WINAPI hHandleExW(DWORD flags, LPCWSTR name, HMODULE* out) { return handleEx(_ReturnAddress(), flags, name, name, out) || GetModuleHandleExW(flags, name, out); }
static BOOL WINAPI hHandleExA(DWORD flags, LPCSTR name, HMODULE* out) {
    wchar_t w[600];
    const bool byPlace = (flags & GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS) != 0;
    return handleEx(_ReturnAddress(), flags, name, byPlace ? nullptr : widened(name, w), out) || GetModuleHandleExA(flags, name, out);
}
// The game's memory as it would be if Windows had loaded the game: many mods go through the memory and only look at images.
static SIZE_T asImage(const void* from, const void* p, MEMORY_BASIC_INFORMATION* m, SIZE_T got) {
    if (got < sizeof *m || !inGame(p)) return got;
    asks(from, "asks about the game's memory");
    const uintptr_t end = kBase + g_size, at = uintptr_t(m->BaseAddress);
    m->Type = MEM_IMAGE, m->AllocationBase = game(), m->AllocationProtect = PAGE_EXECUTE_WRITECOPY;
    if (at + m->RegionSize > end) m->RegionSize = end - at;
    return got;
}
static SIZE_T WINAPI hQuery(LPCVOID p, PMEMORY_BASIC_INFORMATION m, SIZE_T n) { return asImage(_ReturnAddress(), p, m, VirtualQuery(p, m, n)); }
static SIZE_T WINAPI hQueryEx(HANDLE h, LPCVOID p, PMEMORY_BASIC_INFORMATION m, SIZE_T n) {
    const SIZE_T got = VirtualQueryEx(h, p, m, n);
    return ourselves(h) ? asImage(_ReturnAddress(), p, m, got) : got;
}
// The toolhelp list: one more entry after the last.
static SRWLOCK g_snapLock = SRWLOCK_INIT;
static HANDLE g_snaps[16];  // the lists that had their extra entry
static int g_snapAt;
static void listBegins(HANDLE s) {
    AcquireSRWLockExclusive(&g_snapLock);
    for (HANDLE& had : g_snaps)
        if (had == s) had = nullptr;
    ReleaseSRWLockExclusive(&g_snapLock);
}
static bool oncePerList(HANDLE s) {
    AcquireSRWLockExclusive(&g_snapLock);
    bool first = true;
    for (HANDLE had : g_snaps) first &= had != s;
    if (first) g_snaps[g_snapAt++ & 15] = s;
    ReleaseSRWLockExclusive(&g_snapLock);
    return first;
}
template <class Entry>
static bool extraEntry(const void* from, HANDLE s, Entry* e) {
    if (GetLastError() != ERROR_NO_MORE_FILES || !e || e->dwSize < sizeof(Entry) || !gameThere()) return false;
    if (!oncePerList(s)) return SetLastError(ERROR_NO_MORE_FILES), false;
    asks(from, "walks through the list of modules");
    const DWORD n = e->dwSize;
    memset(e, 0, sizeof(Entry));
    e->dwSize = n, e->th32ModuleID = 1, e->th32ProcessID = GetCurrentProcessId(), e->GlblcntUsage = e->ProccntUsage = 0xFFFF;
    e->modBaseAddr = reinterpret_cast<BYTE*>(kBase), e->modBaseSize = DWORD(g_size), e->hModule = game();
    return true;
}
static BOOL WINAPI hFirstW(HANDLE s, LPMODULEENTRY32W e) { return listBegins(s), Module32FirstW(s, e); }
static BOOL WINAPI hFirstA(HANDLE s, LPMODULEENTRY32 e) { return listBegins(s), Module32First(s, e); }
static BOOL WINAPI hNextW(HANDLE s, LPMODULEENTRY32W e) {
    if (Module32NextW(s, e)) return TRUE;
    if (!extraEntry(_ReturnAddress(), s, e)) return FALSE;
    wcscpy_s(e->szModule, kGameFile);
    wcsncpy_s(e->szExePath, g_gameAs.c_str(), _TRUNCATE);
    return TRUE;
}
static BOOL WINAPI hNextA(HANDLE s, LPMODULEENTRY32 e) {
    if (Module32Next(s, e)) return TRUE;
    if (!extraEntry(_ReturnAddress(), s, e)) return FALSE;
    strcpy_s(e->szModule, ansi(kGameFile).c_str());
    strncpy_s(e->szExePath, ansi(g_gameAs).c_str(), _TRUNCATE);
    return TRUE;
}
static LONG NTAPI hRegister(ULONG flags, Notify callback, void* context, void** cookie) {
    const LONG r = g_register(flags, callback, context, cookie);
    if (r < 0 || !callback) return r;
    const Helped* h = helpedAt(_ReturnAddress());
    if (h && !h->told) return r;
    AcquireSRWLockExclusive(&g_listenLock);
    g_listeners.push_back({callback, context, cookie ? *cookie : nullptr, h ? u8(h->name) : string("a mod")});
    ReleaseSRWLockExclusive(&g_listenLock);
    return r;
}
static LONG NTAPI hUnregister(void* cookie) {  // it has found the game and wants to hear no more
    AcquireSRWLockExclusive(&g_listenLock);
    for (size_t i = g_listeners.size(); i--;)
        if (g_listeners[i].cookie == cookie) g_listeners.erase(g_listeners.begin() + ptrdiff_t(i));
    ReleaseSRWLockExclusive(&g_listenLock);
    return g_unregister(cookie);
}

// ------------------------------------------------------------------------------------------------ Windows' old joystick function
// joyGetPosEx keeps a list of all controllers, and when one has gone away it can write past the end of that list. So a wireless controller that switches
// itself off ends the game some seconds later, somewhere in Windows' own DINPUT.dll. Mods ask it last, for controllers that they can't reach otherwise.
// So a mod that knows XInput is told that there is no other controller. One that has nothing but this function gets Windows' answer.
static bool g_joystick;
static bool knowsXInput(const wstring& path) {
    const DllFile f(path);
    if (f.has("XInputGetState")) return true;
    for (const string& n : f.imports())  // without a word of its functions: Microsoft's xinput.lib takes them by number
        if (!_strnicmp(n.c_str(), "xinput", 6)) return true;
    return false;
}
static UINT WINAPI hJoy(UINT id, void* info) {
    Helped* h = helpedAt(_ReturnAddress());  // null: VISE itself, it knows XInput
    if (h && !h->pads) h->pads = knowsXInput(moduleFile(reinterpret_cast<HMODULE>(h->from))) ? 1 : 2;
    if (h && h->pads == 2) {
        auto real = reinterpret_cast<UINT(WINAPI*)(UINT, void*)>(reinterpret_cast<void*>(GetProcAddress(GetModuleHandleW(L"winmm.dll"), "joyGetPosEx")));
        if (real) return real(id, info);
    }
    static volatile LONG s_said;
    if (!InterlockedExchange(&s_said, 1))
        say("%s asked Windows' old joystick function for a controller. Mods that know XInput too are told that there is none, because that function can crash the game when a "
            "controller is switched off (joystick=0 in cnf-starter.ini changes that)", h ? u8(h->name).c_str() : "VISE");
    return 167;  // JOYERR_UNPLUGGED
}
static FARPROC WINAPI hJoyProc(HMODULE m, LPCSTR name) {
    FARPROC f = GetProcAddress(m, name);
    return f && uintptr_t(name) >= 0x10000 && !strcmp(name, "joyGetPosEx") ? reinterpret_cast<FARPROC>(&hJoy) : f;
}
static void* onlyJoy(const char* name, void*) {  // for VISE, which finds the game itself, and for mods that the ini keeps out of [find_game]
    return !strcmp(name, "GetProcAddress") ? reinterpret_cast<void*>(&hJoyProc) : !strcmp(name, "joyGetPosEx") ? reinterpret_cast<void*>(&hJoy) : nullptr;
}

// ------------------------------------------------------------------------------------------------ changing a mod's import slots
static FARPROC WINAPI hProc(HMODULE m, LPCSTR name);
#define ANSWER(name, ours, later) {name, reinterpret_cast<void*>(&ours), later}
static const struct {
    const char* name;
    void* ours;
    bool later;  // for GetProcAddress too. Not for VirtualQuery: who asks for its address wants to hook it
} kAnswers[] = {
    ANSWER("K32EnumProcessModules", hEnumModules, true),     ANSWER("EnumProcessModules", hEnumModules, true),
    ANSWER("K32EnumProcessModulesEx", hEnumModulesEx, true), ANSWER("EnumProcessModulesEx", hEnumModulesEx, true),
    ANSWER("K32GetModuleInformation", hModuleInfo, true),    ANSWER("GetModuleInformation", hModuleInfo, true),
    ANSWER("GetModuleFileNameW", hFileNameW, true),          ANSWER("GetModuleFileNameA", hFileNameA, true),
    ANSWER("K32GetModuleFileNameExW", hFileNameExW, true),   ANSWER("GetModuleFileNameExW", hFileNameExW, true),
    ANSWER("K32GetModuleFileNameExA", hFileNameExA, true),   ANSWER("GetModuleFileNameExA", hFileNameExA, true),
    ANSWER("K32GetModuleBaseNameW", hBaseNameW, true),       ANSWER("GetModuleBaseNameW", hBaseNameW, true),
    ANSWER("K32GetModuleBaseNameA", hBaseNameA, true),       ANSWER("GetModuleBaseNameA", hBaseNameA, true),
    ANSWER("GetModuleHandleExW", hHandleExW, true),          ANSWER("GetModuleHandleExA", hHandleExA, true),
    ANSWER("GetModuleHandleW", hHandleW, true),              ANSWER("GetModuleHandleA", hHandleA, true),
    ANSWER("Module32FirstW", hFirstW, true),                 ANSWER("Module32NextW", hNextW, true),
    ANSWER("Module32First", hFirstA, true),                  ANSWER("Module32Next", hNextA, true),
    ANSWER("VirtualQuery", hQuery, false),                   ANSWER("VirtualQueryEx", hQueryEx, false),
    ANSWER("LdrRegisterDllNotification", hRegister, true),   ANSWER("LdrUnregisterDllNotification", hUnregister, true),
    ANSWER("GetProcAddress", hProc, true),                   ANSWER("joyGetPosEx", hJoy, true),
};
static void* answerTo(const char* name, bool later) {
    for (const auto& a : kAnswers)
        if ((a.later || !later) && !strcmp(a.name, name)) return a.ours != reinterpret_cast<void*>(&hJoy) || g_joystick ? a.ours : nullptr;
    return nullptr;
}
static FARPROC WINAPI hProc(HMODULE m, LPCSTR name) {
    FARPROC f = GetProcAddress(m, name);
    void* answer = f && uintptr_t(name) >= 0x10000 ? answerTo(name, true) : nullptr;
    return answer ? reinterpret_cast<FARPROC>(answer) : f;
}
static void* answerFor(const char* name, void*) { return answerTo(name, false); }
// X=list, for a mod that knows CNF: it finds the game in the list of modules, and the game's memory still looks the way CNF made it.
static void* answerList(const char* name, void*) { return strncmp(name, "VirtualQuery", 12) ? answerTo(name, false) : nullptr; }

// Some mods compare the first 8 bytes of a game function with the original before they use it. Where CNF has put its own function (a jump at the
// start, E9, the bytes after it stay), that fails, although the call would work. For the mods named here or under [replaced] in the ini, the value
// that they compare with becomes what is there now. In the mod's memory only, and only if the place looks exactly like that.
struct Replaced {
    wstring name;
    uint32_t at;
    BYTE was[8];
};
static std::vector<Replaced> g_replaced = {
    // asks the game to load a set of textures: without this the Maze exhausts stay white
    {L"MazeEngines.asi", 0x2EAEB0, {0x41, 0x56, 0x56, 0x57, 0x55, 0x53, 0x48, 0x83}},
    {L"MazeExhausts.asi", 0x2EAEB0, {0x41, 0x56, 0x56, 0x57, 0x55, 0x53, 0x48, 0x83}},
};
static int changeValues(BYTE* b, size_t size, const BYTE* was, const BYTE* now) {  // "mov r64, was" in the code of a DLL
    int changed = 0;
    __try {
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(b + reinterpret_cast<const IMAGE_DOS_HEADER*>(b)->e_lfanew);
        const IMAGE_SECTION_HEADER* s = IMAGE_FIRST_SECTION(nt);
        for (int i = 0; i < nt->FileHeader.NumberOfSections; i++) {
            if (!(s[i].Characteristics & IMAGE_SCN_MEM_EXECUTE) || size_t(s[i].VirtualAddress) + s[i].Misc.VirtualSize > size) continue;
            BYTE* const end = b + s[i].VirtualAddress + s[i].Misc.VirtualSize;
            for (BYTE* p = b + s[i].VirtualAddress; p + 10 <= end; p++)
                if ((p[0] == 0x48 || p[0] == 0x49) && (p[1] & 0xF8) == 0xB8 && !memcmp(p + 2, was, 8) && writeCode(p + 2, now, 8)) changed++;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return changed;
}
static void changeCompared(const wstring& name, BYTE* b, size_t size) {
    for (const Replaced& r : g_replaced) {
        if (!same(r.name, name) || !gameThere() || r.at >= g_size - 8) continue;
        BYTE now[8];
        memcpy(now, reinterpret_cast<const void*>(kBase + r.at), 8);
        if (!memcmp(now, r.was, 8)) continue;  // the original function: nothing to do
        const int n = now[0] == 0xE9 && !memcmp(now + 5, r.was + 5, 3) ? changeValues(b, size, r.was, now) : -1;
        if (n > 0) detail("  %s compares game+0x%X with the original: CNF's function there counts too now (%d place%s)", u8(name).c_str(), r.at, n, n == 1 ? "" : "s");
        else say("  %s: game+0x%X %s, left as it is. The mod may miss this function of the game", u8(name).c_str(), r.at, n ? "holds something unknown" : "isn't compared the way the starter knows it");
    }
}

static bool named(const std::vector<wstring>& list, const wstring& name) {
    for (const wstring& n : list)
        if (same(n, name)) return true;
    return false;
}
// Windows has mapped a DLL and filled its imports, and has not run it yet (the loader lock is held). Or it has taken one away (2).
static void CALLBACK dllMapped(ULONG reason, const Loaded* d, void*) {
    if (!d || !d->FullDllName || !d->FullDllName->Buffer || !d->BaseDllName || !d->BaseDllName->Buffer) return;
    if (reason == 2)
        if (Helped* h = helpedAt(d->DllBase)) h->from = h->to = 0;
    if (reason != 1) return;
    const wstring path(d->FullDllName->Buffer, d->FullDllName->Length / sizeof(wchar_t)), name(d->BaseDllName->Buffer, d->BaseDllName->Length / sizeof(wchar_t));
    bool mod = false;
    for (const wstring& r : g_roots) mod |= starts(path, r);
    auto* b = static_cast<BYTE*>(d->DllBase);
    if (g_joystick && same(name, L"vise_core.dll")) changeImports(b, onlyJoy);
    if (!mod || g_helpedN >= LONG(sizeof g_helped / sizeof *g_helped)) return;
    changeCompared(name, b, d->SizeOfImage);
    if (same(name, L"ViceHook.dll") && hasExport(b, "gameImageSet")) return;  // this one is told of the game in its own way
    const bool help = !named(g_notThese, name) && (g_everyMod || named(g_these, name));
    if (!help && !g_joystick) return;
    const bool list = named(g_list, name);
    Helped& h = g_helped[g_helpedN];
    h.name = name, h.from = uintptr_t(b), h.to = h.from + d->SizeOfImage, h.main = named(g_mainToo, name), h.told = !list || named(g_told, name), h.asked = 0;
    InterlockedIncrement(&g_helpedN);
    const int n = changeImports(b, !help ? onlyJoy : list ? answerList : answerFor);
    if (!help) return;
    detail("  %s: the starter answers %d of its functions when it asks for the game", u8(name).c_str(), n);
}

// ------------------------------------------------------------------------------------------------ telling the mods that wait for the game's "load"
static DWORD tell(const Listener& l, const Loaded* data) {
    __try {
        l.callback(1, data, l.context);
        return 0;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return GetExceptionCode();
    }
}
// A mod asks for this in its first code, while Windows holds its lock for loading. When that lock is free, this first code is over.
static bool loaderIsFree() {
    typedef LONG(NTAPI * Lock)(ULONG, ULONG*, ULONG_PTR*);
    typedef LONG(NTAPI * Unlock)(ULONG, ULONG_PTR);
    HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
    static const auto lock = reinterpret_cast<Lock>(reinterpret_cast<void*>(GetProcAddress(ntdll, "LdrLockLoaderLock")));
    static const auto unlock = reinterpret_cast<Unlock>(reinterpret_cast<void*>(GetProcAddress(ntdll, "LdrUnlockLoaderLock")));
    ULONG state = 0;
    ULONG_PTR cookie = 0;
    if (!lock || !unlock) return true;
    if (lock(2, &state, &cookie) < 0 || state != 1) return false;  // 2: try only. 1: got it
    unlock(0, cookie);
    return true;
}
void tellListeners() {
    for (;;) {
        Listener l{};
        AcquireSRWLockExclusive(&g_listenLock);
        const bool any = !g_listeners.empty();
        ReleaseSRWLockExclusive(&g_listenLock);
        if (!any || !gameThere() || !loaderIsFree()) return;
        AcquireSRWLockExclusive(&g_listenLock);
        if (!g_listeners.empty()) l = g_listeners.front(), g_listeners.erase(g_listeners.begin());
        ReleaseSRWLockExclusive(&g_listenLock);
        if (!l.callback) return;
        const Name full = {USHORT(g_gameAs.size() * 2), USHORT(g_gameAs.size() * 2 + 2), g_gameAs.c_str()};
        const Name base = {USHORT(wcslen(kGameFile) * 2), USHORT(wcslen(kGameFile) * 2 + 2), kGameFile};
        const Loaded data = {0, &full, &base, game(), ULONG(g_size)};
        if (const DWORD e = tell(l, &data)) say("  %s failed when it was told of the game (exception %08lX)", l.who.c_str(), e);
        else detail("  %s was told of the game's image", l.who.c_str());
    }
}
string foundGame() {
    string r;
    InterlockedExchange(&g_counting, 0);
    for (LONG i = 0; i < g_helpedN; i++)
        if (g_helped[i].asked) r += (r.empty() ? "" : ", ") + u8(g_helped[i].name);
    return r;
}

// ------------------------------------------------------------------------------------------------ on
static void addRoot(const wstring& p) {
    if (!p.empty() && !named(g_roots, p + L"\\")) g_roots.push_back(p + L"\\");
}
void findGameOn() {
    g_joystick = setting(L"starter", L"joystick", 1) != 0, g_everyMod = setting(L"starter", L"find_game", 1) != 0;
    g_gameAs = g_bin + L"\\" + kGameFile;
    for (const wchar_t* sub : {L"\\mods", L"\\plugins", L"\\scripts"}) addRoot(g_bin + sub), addRoot(realPath(g_bin + sub));
    wchar_t t[MAX_PATH + 2], lang[1024];
    const DWORD n = GetTempPathW(MAX_PATH + 2, t);  // ViceHook starts the ASIs from copies in %TEMP%\ViceHook
    if (n && n < MAX_PATH + 2) {
        addRoot(wstring(t, n) + L"ViceHook");
        const DWORD k = GetLongPathNameW(t, lang, 1024);  // TEMP often has a short form, C:\Users\LONGNA~1\...
        if (k && k < 1024) addRoot(wstring(lang, k) + L"ViceHook");
    }
    void* cookie = nullptr;
    HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
    g_register = reinterpret_cast<Register>(reinterpret_cast<void*>(GetProcAddress(ntdll, "LdrRegisterDllNotification")));
    g_unregister = reinterpret_cast<Unregister>(reinterpret_cast<void*>(GetProcAddress(ntdll, "LdrUnregisterDllNotification")));
    if (!g_register || !g_unregister || g_register(0, dllMapped, nullptr, &cookie) < 0) say("mods that look for the game themselves can't be helped on this PC (no LdrRegisterDllNotification)");
}
void readFindGame() {
    for (const Line& l : section(L"find_game")) {
        const bool off = same(l.value, L"off") || same(l.value, L"0") || same(l.value, L"no");
        (off ? g_notThese : g_these).push_back(l.key);
        if (l.value.find(L"main") != wstring::npos) g_mainToo.push_back(l.key);
        if (l.value.find(L"list") != wstring::npos) g_list.push_back(l.key);
        if (l.value.find(L"told") != wstring::npos) g_told.push_back(l.key);
    }
    for (const Line& l : section(L"replaced")) {  // name=address:the 8 original bytes
        Replaced r{l.key, 0, {}};
        wchar_t* end = nullptr;
        r.at = wcstoul(l.value.c_str(), &end, 16);
        const uint64_t bytes = end && *end == L':' ? _byteswap_uint64(_wcstoui64(end + 1, &end, 16)) : 0;
        memcpy(r.was, &bytes, 8);
        if (!bytes || r.at < 0x1000) {
            say("cnf-starter.ini: the line %s=%s under [replaced] isn't understood", u8(l.key).c_str(), u8(l.value).c_str());
            continue;
        }
        bool known = false;
        for (Replaced& k : g_replaced)
            if (same(k.name, r.name) && k.at == r.at) k = r, known = true;
        if (!known) g_replaced.push_back(r);
    }
}
