// starter.cpp: starts the mods for CNF 2.0, which has no mod loader of its own.
//
// Windows loads this file together with cnf.exe: cnf.exe imports wevtapi.dll by name, and Windows looks beside the program first.
// All 45 functions of Windows' own wevtapi.dll are passed on (forward.asm), so cnf.exe and everybody else gets what they ask for.
//
// What it does, in the order in which it happens:
//  1. When Windows loads it: it sets the variables for the mods, finds cnf.exe's import slot of AddVectoredExceptionHandler by name and puts its own
//     function there. The guard (guard.cpp), DirectStorage for mods (storage.cpp) and the answers for mods that look for the game (findgame.cpp) are
//     in place from here on.
//  2. CNF calls that function when the game's image is complete (mapped, imports bound, CNF's own functions in place). The call is passed on,
//     then the game's entry point gets a jump to entered() below. Nothing is loaded yet: CNF is still patching.
//  3. CNF calls the entry point. Now, on the main thread and before the game's first instruction: the entry point gets its own bytes back,
//     the mods are started (mods.cpp), VISE and ViceHook finish their start if they are there, then the game's entry point runs.
//  4. Later, on a thread of its own: the DLLs in mods\after-vise, as soon as VISE has hooked the function they share.
// If anything looks different from what is expected, the step is left out and the log says so. CNF itself always starts.
//
// It reads and writes this process's memory, its ini and its log. No network, no registry, no other program.
#include "starter.h"
#include "storage.h"
#include <objbase.h>
#include <psapi.h>
#include <stdio.h>
#include <algorithm>

// ------------------------------------------------------------------------------------------------ Windows' own wevtapi.dll
static const char* const kNames[] = {
#include "names.inc"
};
constexpr int kExports = int(sizeof(kNames) / sizeof(kNames[0]));
static_assert(kExports == 45, "forward.asm and wevtapi.def have 45 functions");
extern "C" void* g_real[kExports] = {};

static intptr_t WINAPI notThere() {  // the real DLL or the function is missing: what Windows answers then
    SetLastError(ERROR_PROC_NOT_FOUND);
    return 0;
}
extern "C" void* resolveExport(int i) {
    static void* volatile s_dll;
    const DWORD was = GetLastError();
    HMODULE dll = static_cast<HMODULE>(s_dll);
    if (!dll) {
        wchar_t p[MAX_PATH + 20];
        const UINT n = GetSystemDirectoryW(p, MAX_PATH);
        if (n && n < MAX_PATH) {
            wcscpy_s(p + n, 20, L"\\wevtapi.dll");
            s_dll = dll = LoadLibraryExW(p, nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
        }
    }
    void* f = dll ? reinterpret_cast<void*>(GetProcAddress(dll, kNames[i])) : nullptr;
    if (!f) return reinterpret_cast<void*>(&notThere);
    g_real[i] = f;
    SetLastError(was);
    return f;
}

// ------------------------------------------------------------------------------------------------ what is going on
static HMODULE g_self;
static bool g_ask = true;
static std::vector<string> g_wrong;   // what is there and didn't start: for the question and the last line
static BYTE g_saved[14], g_jump[14];  // the entry point's own bytes, and the jump that replaces them
static volatile LONG g_placed;        // 1: the jump is at the entry point, 2: it was there and is gone
static volatile LONG g_ran;           // the work at the entry point has begun (or the fallback)
static volatile LONG g_done;          // ... and is over: the game runs
static volatile LONG g_second;        // CNF runs already: this process is closed again
static double g_took;

// The jump is in place and wasn't reached yet: the game has not begun, however long CNF takes before it.
static bool stillBefore() {
    __try {
        return !g_ran && g_placed == 1 && !memcmp(g_entry, g_jump, sizeof g_jump);
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// ------------------------------------------------------------------------------------------------ VISE
// It starts by itself from its own xinput1_4.dll beside cnf.exe. vise_core.dll tells how far it is (VISE's core_runtime.h).
struct ViseStatus {
    uint32_t size;
    int32_t state;  // 0 stopped, 1 waiting for the image, 2 active, 3 failed
    uint32_t loaded, failed;
    uint64_t image, ticks;
    uint32_t luau, reserved;
};
static_assert(sizeof(ViseStatus) == 40, "vise_core_info");
static bool g_viseHere;              // it is there and was started
static bool g_viseAlone;             // it doesn't wait for ViceHook: our plugin in its folder is missing or didn't ask
static volatile LONG g_viseMatched;  // it has found the game and asked our plugin
static volatile LONG g_viseGo;       // it may go on, whatever ViceHook does
static volatile LONG g_dllsDone;     // every DLL was tried
static volatile LONG g_viceHookIn;   // ViceHook.dll is loaded and knows the game
static volatile LONG g_limitHold = 180;

static bool viseStatus(ViseStatus* s) {
    memset(s, 0, sizeof *s);
    s->size = sizeof *s;
    HMODULE core = GetModuleHandleW(L"vise_core.dll");
    auto get = core ? reinterpret_cast<int(__cdecl*)(ViseStatus*)>(GetProcAddress(core, "vise_core_get_status")) : nullptr;
    if (!get) return false;
    __try {
        return get(s) != 0;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}
static bool viseActive() {
    ViseStatus s{};
    return g_viseHere && viseStatus(&s) && s.state == 2;
}
// Is VISE there and on its way? Its files without its start file are a mistake, unless somebody switched the start file off.
static void lookForVise() {
    if (!isFile(g_bin + L"\\vise_core.dll")) return say("VISE isn't installed");
    const wstring file = g_bin + L"\\xinput1_4.dll";
    if (!isFile(file)) {
        if (isFile(file + L".off") || isFile(file + L".disabled")) return say("VISE is switched off");
        g_wrong.push_back("VISE: its start file xinput1_4.dll is missing beside cnf.exe");
        return say("VISE doesn't run: its start file xinput1_4.dll is missing beside cnf.exe");
    }
    if (!DllFile(file).has("vise_core.dll")) {
        g_wrong.push_back("VISE: xinput1_4.dll beside cnf.exe is not VISE's own file any more");
        return say("VISE doesn't run: xinput1_4.dll beside cnf.exe belongs to something else (ViceHook has one of this name too; it isn't needed here). Put VISE's file back");
    }
    g_viseHere = same(folderOf(loadedFile(L"xinput1_4.dll")), g_bin);
    if (!g_viseHere) g_wrong.push_back("VISE: cnf.exe didn't load its start file xinput1_4.dll"), say("VISE doesn't run: cnf.exe didn't load xinput1_4.dll");
}

// ------------------------------------------------------------------------------------------------ ViceHook
static struct {
    SRWLOCK lock = SRWLOCK_INIT;
    HMODULE dll = nullptr;
    HANDLE file = INVALID_HANDLE_VALUE;
    string rest;          // the beginning of a line that isn't complete yet
    bool tick = false;    // its tick hook is in, after all its searches in the game's code
    bool hooks = false;   // its own hooks are in
    bool ready = false;   // its plugins are loaded
    bool off = false;     // it stays off
    string why;           // ... because
    string plugins;       // its own count: "20 loaded, 0 refused, 0 skipped"
    std::vector<string> refused;  // and the names
    ULONGLONG tickAt = 0, inAt = 0;
    bool mute = false;    // there is no log (a write-protected folder, for example): nobody can tell how far it is
} g_vh;
// ViceHook.log of the last run, as it was before ViceHook started. Where ViceHook may not write, it stays there, and its "ready" is an old one.
struct LogLook {
    LONGLONG size = 0;
    string head;  // with the time of every line, so no two runs begin alike
} g_oldLog;
static LogLook lookAt(HANDLE f) {
    LogLook l;
    char b[4096];
    DWORD n = 0;
    LARGE_INTEGER size{};
    if (f != INVALID_HANDLE_VALUE && ReadFile(f, b, sizeof b, &n, nullptr) && GetFileSizeEx(f, &size)) l.head.assign(b, n), l.size = size.QuadPart;
    return l;
}
static HANDLE openViceHookLog(const wstring& p) {
    return CreateFileW(p.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
}
// Reads what is new in ViceHook.log. It has no other way to say "I'm ready".
static void readViceHook() {
    AcquireSRWLockExclusive(&g_vh.lock);
    if (g_vh.dll && g_vh.file == INVALID_HANDLE_VALUE) {
        char p[2048] = "";
        auto path = reinterpret_cast<int (*)(char*, int)>(GetProcAddress(g_vh.dll, "getLogPath"));
        if (path) path(p, sizeof p);
        g_vh.file = openViceHookLog(*p ? wide(p) : folderOf(moduleFile(g_vh.dll)) + L"\\ViceHook.log");
        const LogLook now = lookAt(g_vh.file);
        LARGE_INTEGER from{};
        if (g_oldLog.size && now.size >= g_oldLog.size && !now.head.compare(0, g_oldLog.head.size(), g_oldLog.head)) from.QuadPart = g_oldLog.size;
        if (g_vh.file != INVALID_HANDLE_VALUE && from.QuadPart && from.QuadPart == now.size) CloseHandle(g_vh.file), g_vh.file = INVALID_HANDLE_VALUE;  // nothing new yet
        else if (g_vh.file != INVALID_HANDLE_VALUE) SetFilePointerEx(g_vh.file, from, nullptr, FILE_BEGIN);
    }
    char b[8192];
    DWORD n = 0;
    while (g_vh.file != INVALID_HANDLE_VALUE && ReadFile(g_vh.file, b, sizeof b, &n, nullptr) && n) g_vh.rest.append(b, n);
    for (size_t at; (at = g_vh.rest.find('\n')) != string::npos; g_vh.rest.erase(0, at + 1)) {
        string l = g_vh.rest.substr(0, at);
        while (!l.empty() && (l.back() == '\r' || l.back() == ' ')) l.pop_back();
        auto has = [&l](const char* s) { return l.find(s) != string::npos; };
        if (!g_vh.tick && (has("] tick on ") || has("] tick hook made"))) g_vh.tick = true, g_vh.tickAt = GetTickCount64();
        if (g_vh.tick && (has("] script registered by") || has("] pipe: ") || has("] plugin "))) g_vh.hooks = true;
        if (!g_vh.off && (has("ViceHook stays off") || has(" stays off: plugins use only"))) g_vh.off = true, g_vh.why = l.substr(0, 300);
        if (const size_t p = l.find("] plugin "); p != string::npos && (has(" not loaded: it ") || has(" did not load"))) g_vh.refused.push_back(l.substr(p + 9, 300));
        if (const size_t r = l.find("load report, plugins: "); r != string::npos && g_vh.plugins.empty()) g_vh.plugins = l.substr(r + 22);
        if (has("] ready: ")) g_vh.hooks = g_vh.ready = true;
    }
    if (g_vh.tick && !g_vh.hooks && GetTickCount64() - g_vh.tickAt > 1500) g_vh.hooks = true;  // the line after it has another text
    if (g_vh.file == INVALID_HANDLE_VALUE && g_vh.dll && !g_vh.mute && GetTickCount64() - g_vh.inAt > 15000) {
        g_vh.hooks = g_vh.mute = true;
        say("ViceHook writes no log, so the starter can't tell when it's ready. 15 s have to do. Is CNF's folder write-protected?");
    }
    ReleaseSRWLockExclusive(&g_vh.lock);
}
static void noteOldLog(const wstring& viceHook) {
    const HANDLE f = openViceHookLog(folderOf(viceHook) + L"\\ViceHook.log");
    g_oldLog = lookAt(f);
    if (f != INVALID_HANDLE_VALUE) CloseHandle(f);
}
static void giveGame(HMODULE viceHook) {
    auto set = reinterpret_cast<BOOL (*)(void*, uint64_t)>(GetProcAddress(viceHook, "gameImageSet"));
    const BOOL ok = set && set(reinterpret_cast<void*>(kBase), g_size);
    if (!ok) say(set ? "  ViceHook has found the game by itself" : "  this ViceHook is an old one that finds the game by itself");
    g_vh.inAt = GetTickCount64();
    g_vh.dll = viceHook;
    InterlockedExchange(&g_viceHookIn, 1);
}

// VISE calls this on its own thread through plugins\zz-cnf-starter.asi, as soon as it has found the game and before it changes the places that
// ViceHook looks for by their bytes. It comes back when ViceHook's hooks are in. So the order is the one that works in Tequila: ViceHook first.
extern "C" int __cdecl cnf_starter_vise_hold(const void*) {
    if (g_mods.empty()) return 0;  // the starter is off
    while (g_second) Sleep(1000);  // a second start, about to be closed: VISE's plugins don't start in it
    InterlockedExchange(&g_viseMatched, 1);
    const ULONGLONG t0 = GetTickCount64();
    ULONGLONG from = t0;
    const char* why = "the time limit";
    for (;;) {
        if (g_second || stillBefore()) from = GetTickCount64();  // the limit counts from the start of the work
        if (GetTickCount64() - from >= ULONGLONG(g_limitHold) * 1000) break;
        if (g_viseGo) { why = "there is no ViceHook to wait for"; break; }
        if (g_viceHookIn) {
            readViceHook();
            if (g_vh.hooks) { why = g_vh.mute ? "ViceHook has had its 15 s" : "ViceHook's hooks are in"; break; }
            if (g_vh.off) { why = "ViceHook stays off"; break; }
        } else if (g_dllsDone) { why = "ViceHook didn't start"; break; }
        Sleep(15);
    }
    say("VISE goes on after %.1f s: %s", double(GetTickCount64() - t0) / 1000, why);
    return 1;
}
extern "C" const char* __cdecl cnf_starter_version() { return STARTER_VERSION; }

// ------------------------------------------------------------------------------------------------ the work at the entry point
static BOOL CALLBACK oneWindow(HWND, LPARAM any) { return *reinterpret_cast<bool*>(any) = true, FALSE; }
static void nap(DWORD ms) {  // on the main thread: if it has windows, messages that other programs send to them get their answer
    bool any = false;
    EnumThreadWindows(GetCurrentThreadId(), oneWindow, reinterpret_cast<LPARAM>(&any));
    if (!any) return Sleep(ms);
    if (MsgWaitForMultipleObjectsEx(0, nullptr, ms, QS_SENDMESSAGE, 0) == WAIT_OBJECT_0) {
        MSG m;
        PeekMessageW(&m, nullptr, 0, 0, PM_NOREMOVE | PM_QS_SENDMESSAGE);
    }
}
static void readSettings() {
    g_ask = setting(L"starter", L"ask", 1) && variable(L"CNF_STARTER_ASK") != L"0";
    InterlockedExchange(&g_limitHold, setting(L"wait", L"vicehook_hooks", 180));
}
static void sayBuild() {
    if (g_build != kBuild) say("this is another build of the game (%08lX) than the one the starter was made for (%08lX). What it doesn't find as expected, it leaves alone", g_build, kBuild);
    wchar_t exe[2048];
    const DWORD n = GetModuleFileNameW(nullptr, exe, 2048);
    if (n && n < 2048 && !DllFile(exe).has(STARTER_CNF)) say("this is another CNF build than the one the starter was made for (" STARTER_CNF "). What it doesn't find as expected, it leaves alone");
}
static void waitForVise() {  // until it has found the game: mods change places that it knows the game by
    const bool asks = isFile(g_bin + L"\\plugins\\zz-cnf-starter.asi");
    const double t0 = seconds(), limit = setting(L"wait", L"vise_match", 20);
    double found = 0;
    for (;; nap(10)) {
        ViseStatus s{};
        const bool told = viseStatus(&s);
        if (g_viseMatched) return say("VISE has found the game (%.1f s)", seconds() - t0);
        if (told && s.image == kBase && !found) found = seconds();
        if (found && (!asks || seconds() - found > 3)) return g_viseAlone = true, say("VISE has found the game and goes on by itself: plugins\\zz-cnf-starter.asi %s", asks ? "didn't ask" : "isn't there");
        if (told && s.state == 3) return say("VISE says that it failed, see vise.log");
        if (seconds() - t0 > limit) return say("VISE hasn't found the game after %.0f s. Going on without it", limit);
    }
}
static void startDlls() {
    AddDllDirectory(g_bin.c_str());
    AddDllDirectory(g_mods.c_str());
    HMODULE ds = GetModuleHandleW(L"dstorage.dll");
    void** slot = importSlot(GetModuleHandleW(nullptr), "DSTORAGE.dll", "DStorageGetFactory");
    for (Mod& m : g_dlls) {
        void* before = ds ? reinterpret_cast<void*>(GetProcAddress(ds, "DStorageGetFactory")) : nullptr;
        if (same(m.name, L"ViceHook.dll") && !GetModuleHandleW(m.name.c_str())) noteOldLog(m.path);
        if (!start(m)) continue;
        // carswap changes dstorage.dll's table of exports. cnf.exe has looked there long ago, so its slot gets the new answer.
        void* after = ds ? reinterpret_cast<void*>(GetProcAddress(ds, "DStorageGetFactory")) : nullptr;
        if (after && after != before && slot && *slot != after && !writeSlot(slot, after)) say("  cnf.exe's DirectStorage slot couldn't be changed: %s may not see what the game reads", u8(m.name).c_str());
        if (same(m.name, L"ViceHook.dll")) giveGame(m.module);
        tellListeners();
    }
    InterlockedExchange(&g_dllsDone, 1);
}
static void waitForAll() {  // VISE and ViceHook, if they are there
    const double t0 = seconds(), limit = setting(L"wait", L"all", 240);
    double next = t0 + 10;
    for (;; nap(25)) {
        tellListeners();
        ViseStatus s{};
        const bool vise = !g_viseHere || (viseStatus(&s) && s.state >= 2) || (s.state == 1 && !g_viseMatched && !s.image);  // one that doesn't know this game never will
        if (g_viceHookIn) readViceHook();
        const bool hook = !g_viceHookIn || g_vh.ready || g_vh.off || g_vh.mute;
        if (vise && hook) return;
        const double t = seconds();
        if (t - t0 > limit) return say("still not ready after %.0f s:%s%s. The game starts now", limit, vise ? "" : " VISE", hook ? "" : " ViceHook");
        if (t > next) next = t + 30, say("still waiting for%s%s. If a mod has opened a window with a question, it waits for your answer", vise ? "" : " VISE", hook ? "" : " ViceHook");
    }
}
static DWORD call(FARPROC f) {
    __try {
        reinterpret_cast<void (*)()>(f)();
        return 0;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return GetExceptionCode();
    }
}
static void startAsis() {  // without ViceHook: the plain ones, and with VISE those for ViceHook too (VISE brings a ViceHook.dll of its own for them)
    const bool vise = viseActive(), bridge = vise && (GetModuleHandleW(L"ViceHook.dll") || isFile(g_bin + L"\\ViceHook.dll"));
    for (Mod& m : g_asis) {
        const DllFile f(m.path);
        if (m.state == Waiting && !GetModuleHandleW(m.name.c_str())) {
            if (f.exports("vise_plugin_init")) m.state = Failed, m.why = vise ? "this is a plugin for VISE. It belongs in bin\\plugins" : "this is a plugin for VISE (in bin\\plugins), and VISE doesn't run";
            else if (f.exports("shvi_plugin_load") || (f.imports(L"ViceHook.dll") && !bridge)) m.state = Failed, m.why = "it needs ViceHook, and there is none in the mods folder";
        }
        if (!start(m)) continue;
        if (FARPROC onLoad = f.imports(L"ViceHook.dll") ? GetProcAddress(m.module, "ViceHookOnLoad") : nullptr)
            if (const DWORD e = call(onLoad)) m.why = "its ViceHookOnLoad crashed", say("  %s: %s (%08lX)", u8(m.name).c_str(), m.why.c_str(), e);
        tellListeners();
    }
}

// ------------------------------------------------------------------------------------------------ the result
static int started(const std::vector<Mod>& l) {
    return int(std::count_if(l.begin(), l.end(), [](const Mod& m) { return m.state == In || (m.state == Elsewhere && !same(m.name, L"ViceHook.dll")); }));
}
static string result() {  // the last line of the log
    char b[600], vise[120] = "no VISE", hook[240] = "no ViceHook";
    ViseStatus s{};
    if (g_viseHere) {
        if (!viseStatus(&s)) strcpy_s(vise, "VISE gives no answer");
        else if (s.state != 2) sprintf_s(vise, "VISE NOT active (state %d)", s.state);
        else if (s.failed) sprintf_s(vise, "VISE active, %u plugins, %u FAILED", s.loaded, s.failed);
        else sprintf_s(vise, "VISE active, %u plugins", s.loaded);
    }
    if (g_viceHookIn) {
        if (g_vh.off) strcpy_s(hook, "ViceHook is OFF");
        else if (g_vh.mute && !g_vh.ready) strcpy_s(hook, "ViceHook started, but it writes no log");
        else sprintf_s(hook, "ViceHook %s, plugins: %.120s", g_vh.ready ? "ready" : "NOT ready", g_vh.plugins.empty() ? "no count yet" : g_vh.plugins.c_str());
    }
    sprintf_s(b, "%d of %zu DLLs | ", started(g_dlls), g_dlls.size());
    string r = (g_wrong.empty() ? "RESULT ok | " : "RESULT PROBLEM | ") + string(b);
    if (!g_viceHookIn && !g_asis.empty()) r += std::to_string(started(g_asis)) + " of " + std::to_string(g_asis.size()) + " ASIs | ";
    sprintf_s(b, "%s | %s | %.1f s", vise, hook, g_took);
    r += b;
    for (size_t i = 0; i < g_leftOut.size(); i++) r += (i ? ", " : " | left out: ") + u8(g_leftOut[i]);
    for (const string& w : g_wrong) r += " | " + w;
    for (const Mod& m : g_later)
        if (m.state == In || m.state == Elsewhere) r += " | " + u8(nameOf(m.name)) + " in";
    return r;
}
// [sign] X.dll=log|text: what a mod writes into its log when it works. Empty when it is there, or when the ini asks nothing of this mod.
static string signMissing(const Mod& m) {
    for (const Line& l : section(L"sign")) {
        const size_t bar = l.value.find(L'|');
        if (!same(l.key, nameOf(m.name)) || bar == wstring::npos) continue;
        const string log = u8(l.value.substr(0, bar)), text = u8(l.value.substr(bar + 1)), all = contents(g_mods + L"\\" + l.value.substr(0, bar));
        const size_t at = all.find(text);
        if (at == string::npos) return "it runs, but " + log + " doesn't say \"" + text + "\"";
        say("  %s: %s", log.c_str(), all.substr(at, std::min<size_t>(all.find_first_of(";\r\n", at) - at, 200)).c_str());
    }
    return string();
}
static void judge() {  // what is there and didn't start
    for (std::vector<Mod>* l : {&g_dlls, &g_asis}) {
        if (l == &g_asis && g_viceHookIn) continue;
        for (Mod& m : *l) {
            if (m.state == In && m.why.empty()) m.why = signMissing(m);
            if (m.state == Elsewhere && !same(m.name, L"ViceHook.dll")) continue;  // it runs, from another place
            if (!m.why.empty()) g_wrong.push_back(u8(m.name) + ": " + m.why);
        }
    }
    for (const Line& l : section(L"required")) {  // X.dll=what for. These have to run, so it counts too when their file is gone
        bool known = GetModuleHandleW(l.key.c_str()) != nullptr;
        for (const std::vector<Mod>* all : {&g_dlls, &g_asis, &g_later})
            for (const Mod& m : *all) known |= same(nameOf(m.name), l.key);
        if (!known) g_wrong.push_back(u8(l.key) + (l.value.empty() ? "" : " (" + u8(l.value.substr(0, l.value.find(L'|'))) + ")") + " isn't there or is switched off, and it is under [required] in cnf-starter.ini");
    }
    ViseStatus v{};
    if (g_viseHere) {
        if (!viseStatus(&v) || v.state < 2) g_wrong.push_back(v.state == 1 && !v.image ? "VISE didn't find the game, see vise.log. Maybe there is a newer VISE" : "VISE wasn't ready in time, see vise.log");
        else if (v.state != 2) g_wrong.push_back("VISE failed to start, see vise.log");
        else if (v.failed) g_wrong.push_back("a VISE plugin failed, see vise.log");
    }
    if (g_viceHookIn) {
        if (g_vh.off) g_wrong.push_back("ViceHook stays off: " + g_vh.why);
        else if (!g_vh.ready && !g_vh.mute) g_wrong.push_back("ViceHook wasn't ready in time, see mods\\ViceHook.log");
        for (const string& n : g_vh.refused) g_wrong.push_back("ViceHook didn't start " + n);
        if (g_viseAlone) g_wrong.push_back(string(isFile(g_bin + L"\\plugins\\zz-cnf-starter.asi") ? "this VISE is too old to know that it has to wait" : "plugins\\zz-cnf-starter.asi is missing, VISE didn't wait") + " for ViceHook. One of the two may not work");
    }
}
// One plain question when something is there and didn't start. True: go on. While the game RUNS already it's only a message: a key that was meant for the
// game must not end it.
static bool askUser(bool runs = false) {
    if (g_wrong.empty() || !g_ask) return true;
    string t = "These mods did not start:\n\n";
    for (size_t i = 0; i < g_wrong.size() && i < 8; i++) t += "- " + g_wrong[i] + "\n";  // a longer box wouldn't fit on the screen
    if (g_wrong.size() > 8) t += "- and " + std::to_string(g_wrong.size() - 8) + " more, see the log\n";
    t += "\nIf your save needs one of them, things could get lost (cars in a garage that a mod adds, for example). Better not load your save like this.\n\n" +
         string(runs ? "The game is running already. If you don't want to play like this, close it before you load your save." : "OK starts the game all the same.\nCancel closes it.") +
         "\n\nWhat happened is in bin\\mods\\cnf-starter.log.";
    say("%s (to stop this: ask=0 in cnf-starter.ini)", runs ? "telling the player" : "asking the player what to do");
    const int a = MessageBoxW(nullptr, wide(t).c_str(), L"CNF: some mods did not start", (runs ? MB_OK : MB_OKCANCEL | MB_DEFBUTTON2) | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST);
    if (runs) return true;
    say(a == IDOK ? "the player goes on" : "the player closes the game");
    return a == IDOK;
}

// mods\after-vise\*.dll: after VISE has hooked the function that they hook too. VISE only takes it untouched.
constexpr DWORD kShared = 0x258E220;  // RegisterStreamingFile, 1.0.2.1
static const BYTE kStart[16] = {0x41, 0x57, 0x41, 0x56, 0x41, 0x55, 0x41, 0x54, 0x56, 0x57, 0x55, 0x53, 0x48, 0x83, 0xEC, 0x48};
static int shared() {  // 1: untouched, 2: a jump over its start, 0: something else
    const auto* p = reinterpret_cast<const BYTE*>(kBase + kShared);
    BYTE b[16];
    SIZE_T got = 0;
    if (g_size < kShared + 16 || !runs(p) || !ReadProcessMemory(GetCurrentProcess(), p, b, 16, &got) || got != 16) return 0;
    if (!memcmp(b, kStart, 16)) return 1;
    return b[0] == 0xE9 && !memcmp(b + 6, kStart + 6, 10) ? 2 : 0;
}
static bool viseLeavesIt() {  // VISE's file plugin only hooks it when it has files to add. Its log, which begins anew at every start, says so
    return !isFile(g_bin + L"\\plugins\\vise-vfs.asi") || contents(g_bin + L"\\vise.log").find("[vise-vfs] standby: 0 stream assets") != string::npos;
}
static const char kLeaves[] = "VISE has no files of its own to add, so nobody else needs this place";
static void startLater(const char* why) {
    say("after-vise: %s", why);
    for (Mod& m : g_later) {
        if (!start(m) && m.state == Failed) g_wrong.push_back(u8(nameOf(m.name)) + ": " + m.why);
        tellListeners();
    }
}
static DWORD WINAPI later(void*) {
    const ULONGLONG t0 = GetTickCount64(), limit = ULONGLONG(setting(L"wait", L"after_vise", 600)) * 1000;
    ULONGLONG look = 0;
    const char* why;
    for (;; Sleep(2)) {
        const ULONGLONG t = GetTickCount64() - t0;
        const int is = shared();
        if (is == 2) { Sleep(100); why = "VISE's file hook is in"; break; }
        if (!g_viseHere && t > 8000) { why = "VISE isn't running"; break; }
        if (g_viseHere && t >= look && t < 30000) {
            look = t + 1000;
            if (viseLeavesIt()) { why = kLeaves; break; }
        }
        if (!is && t > 8000) { why = "this build of the game has another function there"; break; }
        if (t > limit) { why = "no file hook from VISE, starting them anyway"; break; }
    }
    say("%.0f s after the game's start:", double(GetTickCount64() - t0) / 1000);
    startLater(why);
    saySummary(result());
    return 0;
}
static void waitForLater() {  // on a thread of its own, while the game runs
    if (g_later.empty() || g_later[0].state != Waiting) return;
    if (HANDLE t = CreateThread(nullptr, 0, later, nullptr, 0, nullptr)) CloseHandle(t);
}
static bool secondStart() {  // two at once, with the memory that mods take, would bring the PC to a standstill
    BY_HANDLE_FILE_INFORMATION i{};
    HANDLE h = CreateFileW(g_bin.c_str(), 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    const bool ok = h != INVALID_HANDLE_VALUE && GetFileInformationByHandle(h, &i);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    if (!ok) return false;
    wchar_t name[64];
    swprintf_s(name, L"Local\\cnf-starter-%08lx%08lx", i.nFileIndexHigh, i.nFileIndexLow);  // the same folder, whatever path leads to it
    CreateMutexW(nullptr, FALSE, name);  // kept until the process ends
    const DWORD e = GetLastError();
    return e == ERROR_ALREADY_EXISTS || e == ERROR_ACCESS_DENIED;  // denied: the first one runs as administrator
}
// Memory, for the log: when nothing is left to hand out (RAM and page file together), any program ends with odd errors, "stack overflow" too.
static void sayMemory() {
    MEMORYSTATUSEX m{};
    m.dwLength = sizeof m;
    PROCESS_MEMORY_COUNTERS_EX p{};
    GlobalMemoryStatusEx(&m);
    K32GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&p), sizeof p);
    const double gb = 1024.0 * 1024 * 1024, left = double(m.ullAvailPageFile) / gb;
    say("memory: the mods and CNF take %.1f GB so far, the PC has %.1f GB of RAM free and %.1f GB left to hand out%s", double(p.PrivateUsage) / gb, double(m.ullAvailPhys) / gb, left,
        left < 12 ? ". THAT IS LITTLE, the game itself needs about 10 GB: close other programs" : "");
}
static __declspec(noinline) void work() {
    const double t0 = seconds();
    if (secondStart()) {
        InterlockedExchange(&g_second, 1);
        openLog(true);
        const string first = contents(g_mods + L"\\cnf-starter.log");
        const size_t at = first.rfind("RESULT ");
        say("(a second start while CNF was running with these mods: it was closed again)");
        if (at != string::npos) saySummary(first.substr(at, first.find('\r', at) - at));  // the first one's
        if (setting(L"starter", L"ask", 1) && variable(L"CNF_STARTER_ASK") != L"0")
            MessageBoxW(nullptr, L"CNF is already starting or running. With many mods it can take half a minute until the game's window comes.\n\n"
                                 L"This second start is closed now. If the first one hangs, end cnf.exe in the Task Manager and start again.",
                        L"CNF", MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST);
        TerminateProcess(GetCurrentProcess(), 0);
    }
    openLog();
    say("the game is about to start, the mods come first");
    sayBuild();
    readSettings();
    lookForVise();
    findMods(g_viseHere);
    if (g_hookFile == Hook::Real) say("%zu DLLs to start. ViceHook starts the ASIs (%zu)", g_dlls.size(), g_asis.size());
    else say("%zu DLLs and %zu ASIs to start", g_dlls.size(), g_asis.size()), InterlockedExchange(&g_viseGo, 1);
    if (g_viseHere) waitForVise();
    startDlls();
    waitForAll();
    if (!g_viceHookIn) startAsis();
    if (!g_later.empty() && viseActive() && viseLeavesIt()) startLater(kLeaves);
    g_took = seconds() - t0;
    if (const string names = foundGame(); !names.empty()) say("mods that looked for the game themselves and were given it: %s", names.c_str());
    sayMemory();
    judge();
    saySummary(result());
    if (!askUser()) TerminateProcess(GetCurrentProcess(), 0);
    waitForLater();
}

// ------------------------------------------------------------------------------------------------ the way in
static PVOID(WINAPI* g_realAdd)(ULONG, PVECTORED_EXCEPTION_HANDLER);  // what cnf.exe's slot for AddVectoredExceptionHandler led to

static LONG noted(const EXCEPTION_POINTERS* e) {
    say("the starter failed: exception %08lX at %p", e->ExceptionRecord->ExceptionCode, e->ExceptionRecord->ExceptionAddress);
    return EXCEPTION_EXECUTE_HANDLER;
}
static void sayFailure() {  // mods may be missing now, so the player is asked as always
    g_wrong.insert(g_wrong.begin(), "the starter itself failed, so more mods may be missing. Its log says what happened before");
    saySummary(result());
    if (!askUser()) TerminateProcess(GetCurrentProcess(), 0);
}
static void guardedWork() {
    __try {
        work();
    } __except (noted(GetExceptionInformation())) {
        __try {
            sayFailure();
        } __except (EXCEPTION_EXECUTE_HANDLER) {  // the game starts all the same
        }
    }
}
static intptr_t entered(void* a, void* b, void* c, void* d) {  // in place of the game's entry point
    auto real = reinterpret_cast<intptr_t (*)(void*, void*, void*, void*)>(g_entry);
    if (InterlockedCompareExchange(&g_placed, 2, 1) == 1 && !writeCode(g_entry, g_saved, sizeof g_saved)) {
        openLog();
        say("the game's entry point couldn't be restored (%s)", words(GetLastError()).c_str());
        MessageBoxW(nullptr, L"The mod starter couldn't start the game. Take wevtapi.dll out of CNF's bin folder and start it again.", L"CNF", MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST);
        TerminateProcess(GetCurrentProcess(), 1);
    }
    if (!InterlockedExchange(&g_ran, 1)) {
        guardedWork();
        InterlockedExchange(&g_dllsDone, 1);
        InterlockedExchange(&g_viseGo, 1);
        InterlockedExchange(&g_done, 1);
    }
    return real(a, b, c, d);
}
static PVOID WINAPI added(ULONG first, PVECTORED_EXCEPTION_HANDLER handler) {  // in place of cnf.exe's AddVectoredExceptionHandler
    PVOID r = g_realAdd(first, handler);
    const DWORD was = GetLastError();
    if (!g_placed && !g_ran) {
        if (const char* why = imageMissing()) say("CNF added an exception handler, but %s", why);
        else if (InterlockedCompareExchange(&g_placed, 1, 0) == 0) {
            if (setting(L"starter", L"paths", 1)) pathsOn();
            memcpy(g_saved, g_entry, sizeof g_saved);
            void* to = reinterpret_cast<void*>(&entered);
            g_jump[0] = 0xFF, g_jump[1] = 0x25;  // jmp [the next 8 bytes]
            memcpy(g_jump + 6, &to, 8);
            if (!writeCode(g_entry, g_jump, sizeof g_jump)) {
                say("the entry point couldn't be changed (%s)", words(GetLastError()).c_str());
                writeCode(g_entry, g_saved, sizeof g_saved);
                InterlockedExchange(&g_placed, 0);
            }
        }
    }
    SetLastError(was);
    return r;
}
// The fallback: the game runs, and the work at the entry point never came. Only the DLLs that may come late are started, and the player is told.
static void fallback() {
    openLog();
    say("this CNF starts the game in a way that the starter doesn't know. Only what may come late is started now");
    sayBuild();
    readSettings();
    lookForVise();
    findMods(g_viseHere);
    AddDllDirectory(g_mods.c_str());
    for (Mod& m : g_dlls) {
        const bool hook = same(m.name, L"ViceHook.dll");
        if (!hook && !same(m.name, L"Motels.dll")) m.state = Failed, m.why = "too late for it, the game runs already";
        if (hook && !GetModuleHandleW(m.name.c_str())) noteOldLog(m.path);
        if (start(m) && hook) giveGame(m.module);
    }
    for (Mod& m : g_asis) m.state = Failed, m.why = "too late for it, the game runs already";
    InterlockedExchange(&g_dllsDone, 1);
    waitForAll();
    judge();
    saySummary(result());
    askUser(true);
    waitForLater();
}
// Windows unloads the libraries of its COM system when the last user signs off. A mod that signs on and off again and again (NativeQuit 0.8.0 does it to
// look at the sound) takes them away from a thread that is still inside one, in a question for the controllers for example, and the game crashes, now and
// then and anywhere. cnf.exe itself only stays signed on from its first sound on. So the starter signs on before every mod and never signs off.
static void holdCom() {
    CO_MTA_USAGE_COOKIE c;
    const HRESULT r = setting(L"starter", L"com", 1) ? CoIncrementMTAUsage(&c) : S_FALSE;
    if (FAILED(r)) say("Windows' COM system couldn't be kept loaded (%08lX). Mods that sign on and off from it may crash the game", r);
    else detail("Windows' COM system %s", r == S_FALSE ? "isn't kept loaded (com=0 in cnf-starter.ini)" : "stays loaded for the whole run");
}
// It keeps COM loaded, finds the real wevtapi.dll early (not in the middle of a crash report), says what takes long, and calls the fallback.
static DWORD WINAPI watch(void*) {
    holdCom();
    for (int i = 0; i < kExports; i++)
        if (!g_real[i]) resolveExport(i);
    ULONGLONG complete = 0;
    double said = 0;
    for (; !g_done; Sleep(100)) {
        if (g_ran) {
            const Mod* now = g_now;
            if (!now || !said) said = seconds();
            else if (seconds() - said > 15) said = seconds(), say("still starting %s", u8(now->name).c_str());
        } else if (stillBefore()) {  // the jump waits for the game: nothing can be missed, so there is no limit
            complete = 0;
            if (!said) said = seconds();
            else if (seconds() - said > 15) said = seconds(), say("CNF hasn't started the game yet");
        } else if (imageMissing()) complete = 0;
        else if (!complete) complete = GetTickCount64();
        else if (GetTickCount64() - complete > 20000 && !InterlockedExchange(&g_ran, 1)) return fallback(), 0;  // the jump was never placed, or somebody wrote over it
    }
    return 0;
}

// The lines under [env]. They and the next one are set before any other code runs, because VISE's first plugins read them before the game starts.
static void setVariables() {
    for (const Line& l : section(L"env")) {
        if (!variable(l.key.c_str()).empty()) continue;
        SetEnvironmentVariableW(l.key.c_str(), l.value.c_str());
        say("variable %s=%s set for this process", u8(l.key).c_str(), u8(l.value).c_str());
    }
}
static wstring startedWith() {  // the folder of the game that CNF was started with: cnf.exe <the game's .exe> ...
    const wchar_t* c = GetCommandLineW();
    auto next = [&c] {
        wstring w;
        while (*c == L' ' || *c == L'\t') c++;
        for (bool quoted = false; *c && (quoted || (*c != L' ' && *c != L'\t')); c++)
            if (*c == L'"') quoted = !quoted;
            else w += *c;
        return w;
    };
    next();  // cnf.exe itself
    wchar_t full[2048];
    const DWORD n = GetFullPathNameW(next().c_str(), 2048, full, nullptr);
    return n && n < 2048 ? folderOf(wstring(full, n)) : wstring();
}
// VISE's plugins for pictures and archives read the player's own game files. They look into the variable VISE_GAME_DIR first, then beside cnf.exe, then into
// the settings of other launchers, where another copy of the game may be named. So they are told here which folder it is, unless somebody did it already.
static void tellGameFolder() {
    static const wchar_t kName[] = L"VISE_GAME_DIR";
    if (!isFile(g_bin + L"\\vise_core.dll")) return;
    if (const wstring is = variable(kName); !is.empty()) return say("VISE's plugins look for the game's files in %s (the variable VISE_GAME_DIR)", shown(is).c_str());
    auto holdsGame = [](const wstring& p) {
        const DWORD a = p.size() > 2 && (p[1] == L':' || starts(p, L"\\\\")) ? GetFileAttributesW((p + L"\\data\\ttdb").c_str()) : INVALID_FILE_ATTRIBUTES;
        return a != INVALID_FILE_ATTRIBUTES && (a & FILE_ATTRIBUTE_DIRECTORY) != 0;
    };
    wstring folder;
    const char* from = "game-dir.txt";
    for (const wstring& beside : {g_bin, folderOf(g_bin)}) {
        const wstring p = firstLine(beside + L"\\game-dir.txt");
        if (p.empty() || !folder.empty()) continue;
        if (holdsGame(p)) folder = p;
        else say("game-dir.txt names %s, but the game's files (data\\ttdb) aren't there", shown(p).c_str());
    }
    if (folder.empty()) folder = startedWith(), from = "the game that CNF was started with";
    if (!holdsGame(folder)) return say("the folder with the game's files (data\\ttdb) wasn't found. VISE's plugins look for it themselves");
    SetEnvironmentVariableW(kName, folder.c_str());
    say("VISE's plugins find the game's files in %s (from %s)", shown(folder).c_str(), from);
}

static bool cnfLoaderHere() {  // its avrt.dll beside cnf.exe. CNF's DLC pack has a file of this name too
    const wstring file = loadedFile(L"avrt.dll");
    return same(folderOf(file), g_bin) && DllFile(file).has("cnf_loader_first");
}
static void attach() {
    seconds();
    g_bin = folderOf(moduleFile(g_self));
    if (g_bin.empty() || !same(folderOf(moduleFile(nullptr)), g_bin)) return;  // another program's wevtapi.dll: only pass on
    readIni();
    g_mods = g_bin + L"\\mods";
    const bool on = setting(L"starter", L"on", 1) != 0;
    if (!on || cnfLoaderHere()) {
        say("CNF mod starter " STARTER_VERSION);
        say(on ? "cnf-loader is here too, so it starts the mods. This starter stays out." : "switched off: on=0 in cnf-starter.ini");
        openLog();
        g_mods.clear();  // for VISE's question
        return;
    }
    HMODULE cnf = GetModuleHandleW(nullptr);
    say("CNF mod starter " STARTER_VERSION " in %s", shown(moduleFile(cnf)).c_str());
    setVariables();
    tellGameFolder();
    if (setting(L"starter", L"guard", 1)) {
        const char* why = guardSlots(reinterpret_cast<BYTE*>(cnf));
        if (why) say("guard: off, %s. A mod that calls a function that CNF doesn't have ends the game", why);
        else say("guard: on. A mod that calls a function that CNF doesn't have gets an answer instead of ending the game");
    }
    if (setting(L"starter", L"storage", 1)) {
        const char* why = storageOn(cnf, say);
        if (why) say("DirectStorage for mods: off, %s", why);
        else say("DirectStorage for mods: on");
    }
    readFindGame();
    findGameOn();
    void** slot = importSlot(cnf, nullptr, "AddVectoredExceptionHandler");
    if (slot && *slot) {
        g_realAdd = reinterpret_cast<PVOID(WINAPI*)(ULONG, PVECTORED_EXCEPTION_HANDLER)>(*slot);
        if (!writeSlot(slot, reinterpret_cast<void*>(&added))) say("cnf.exe's import slot couldn't be changed (%s)", words(GetLastError()).c_str());
    } else
        say("this cnf.exe doesn't import AddVectoredExceptionHandler: the starter can only watch");
    if (HANDLE t = CreateThread(nullptr, 0, watch, nullptr, 0, nullptr)) CloseHandle(t);
}
BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_self = self;
        DisableThreadLibraryCalls(self);
        attach();
    }
    return TRUE;
}
