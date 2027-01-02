// paths.cpp: mod files on a drive D:, G: or T:.
//
// On the console the game's folder is G:, and it keeps its own files on D: and T:. So CNF sends every path that the game opens with one of these
// letters to folders of its own. But a mod hands the game its files by their full path, and when CNF lies on the PC's drive D:, that path has the same
// letter: the game would look in the wrong place and quietly take its own file. CNF only does this with a letter and a colon at the start. So a path
// that leads into CNF's own folder gets \\?\ in front, which means the same file for Windows, and CNF leaves it alone.
// The functions below go into the game's import table in front of CNF's, before any mod is loaded. Every other path passes as it is.
#include "starter.h"

static std::vector<wstring> g_places;  // folders whose files mods hand to the game
constexpr DWORD kLong = 1100;

static const wchar_t* real(const wchar_t* path, wchar_t (&out)[kLong]) {
    if (!path || !path[0] || path[1] != L':' || (path[2] != L'\\' && path[2] != L'/') || !wcschr(L"DGTdgt", path[0])) return path;
    const DWORD was = GetLastError(), n = GetFullPathNameW(path, kLong - 4, out + 4, nullptr);
    SetLastError(was);
    if (!n || n >= kLong - 4) return path;
    for (const wstring& p : g_places) {
        if (n < p.size() || (n > p.size() && out[4 + p.size()] != L'\\') || CompareStringOrdinal(out + 4, int(p.size()), p.c_str(), int(p.size()), TRUE) != CSTR_EQUAL) continue;
        return wmemcpy(out, L"\\\\?\\", 4);
    }
    return path;
}

static decltype(&CreateFileW) g_create;
static decltype(&GetFileAttributesW) g_attributes;
static decltype(&GetFileAttributesExW) g_attributesEx;
static decltype(&FindFirstFileW) g_findFirst;
static HANDLE WINAPI hCreate(LPCWSTR p, DWORD access, DWORD share, LPSECURITY_ATTRIBUTES sa, DWORD how, DWORD flags, HANDLE like) {
    wchar_t b[kLong];
    return g_create(real(p, b), access, share, sa, how, flags, like);
}
static DWORD WINAPI hAttributes(LPCWSTR p) {
    wchar_t b[kLong];
    return g_attributes(real(p, b));
}
static BOOL WINAPI hAttributesEx(LPCWSTR p, GET_FILEEX_INFO_LEVELS level, LPVOID out) {
    wchar_t b[kLong];
    return g_attributesEx(real(p, b), level, out);
}
static HANDLE WINAPI hFindFirst(LPCWSTR p, LPWIN32_FIND_DATAW out) {
    wchar_t b[kLong];
    return g_findFirst(real(p, b), out);
}

// DirectStorage: the game asks for a factory once. The factory's table of functions gets a new entry 4, OpenFile.
typedef HRESULT(WINAPI* Factory)(REFIID, void**);
typedef HRESULT(STDMETHODCALLTYPE* Open)(void* factory, LPCWSTR path, REFIID, void** out);
static Factory g_getFactory;
static Open g_openFile;
static SRWLOCK g_lock = SRWLOCK_INIT;
static HRESULT STDMETHODCALLTYPE hOpenFile(void* factory, LPCWSTR p, REFIID id, void** out) {
    wchar_t b[kLong];
    return g_openFile(factory, real(p, b), id, out);
}
static HRESULT WINAPI hGetFactory(REFIID id, void** out) {
    const HRESULT r = g_getFactory(id, out);
    if (FAILED(r) || !out || !*out) return r;
    AcquireSRWLockExclusive(&g_lock);
    if (!g_openFile) {
        void** table = *static_cast<void***>(*out);
        g_openFile = reinterpret_cast<Open>(table[4]);
        if (!writeSlot(&table[4], reinterpret_cast<void*>(&hOpenFile))) say("DirectStorage's OpenFile couldn't be changed: files of mods may not be found");
    }
    ReleaseSRWLockExclusive(&g_lock);
    return r;
}

static void* with(const char* name, void* now) {
    static const struct {
        const char* name;
        void** before;
        void* ours;
    } all[] = {
        {"CreateFileW", reinterpret_cast<void**>(&g_create), reinterpret_cast<void*>(&hCreate)},
        {"GetFileAttributesW", reinterpret_cast<void**>(&g_attributes), reinterpret_cast<void*>(&hAttributes)},
        {"GetFileAttributesExW", reinterpret_cast<void**>(&g_attributesEx), reinterpret_cast<void*>(&hAttributesEx)},
        {"FindFirstFileW", reinterpret_cast<void**>(&g_findFirst), reinterpret_cast<void*>(&hFindFirst)},
        {"DStorageGetFactory", reinterpret_cast<void**>(&g_getFactory), reinterpret_cast<void*>(&hGetFactory)},
    };
    for (const auto& a : all)
        if (!strcmp(a.name, name) && (!*a.before || *a.before == now)) return *a.before = now, a.ours;
    return nullptr;
}
static void addPlace(const wstring& p) {
    if (p.size() > 3 && p[1] == L':' && wcschr(L"DGTdgt", p[0])) g_places.push_back(p);  // D: and D:\ are a whole drive, no place
}
const char* pathsOn() {
    for (const wchar_t* sub : {L"", L"\\mods", L"\\plugins", L"\\scripts"}) addPlace(g_bin + sub), addPlace(realPath(g_bin + sub));
    if (g_places.empty()) return "CNF isn't on a drive D:, G: or T:";
    const int n = changeImports(reinterpret_cast<BYTE*>(kBase), with);
    say("CNF is on drive %c:, a letter that the game uses for folders of its own. Files of mods keep their real path (%d functions)", char(g_places[0][0]), n);
    return nullptr;
}
