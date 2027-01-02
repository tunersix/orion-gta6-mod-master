// mods.cpp: which files of the mods folder are mods, and starting one.
//
// Every .dll that lies in bin\mods itself is started, without being named anywhere. Every .asi too, when there is no ViceHook that does it.
// Left out are, and the log names them:
//   - files that are switched off: X.dll.off and X.dll.disabled don't end in .dll any more. Or X.dll=off under [mods] in the ini
//   - start files of other launchers: a .dll with a name that cnf.exe itself loads from Windows (avrt.dll, xinput1_4.dll ...) or that launchers
//     commonly use (dinput8.dll, version.dll ...)
//   - libraries: a .dll that another mod of the folder names in its import table (Windows loads it along with that mod), well-known ones by name,
//     and .NET and 32-bit files, which can't be started here
// What this can get wrong: a real mod that carries the name of a start file stays out (X.dll=on under [mods] starts it), and a library that isn't
// known and that its mod only loads later by itself is started too early. Libraries do nothing on their own, so that one does no harm.
#include "starter.h"
#include <algorithm>
#include <memory>

std::vector<Mod> g_dlls, g_asis, g_later;
std::vector<wstring> g_leftOut;
Mod* volatile g_now = nullptr;
Hook g_hookFile = Hook::None;

// ------------------------------------------------------------------------------------------------ a DLL on the disk
DllFile::DllFile(const wstring& path) {
    LARGE_INTEGER n{};
    HANDLE f = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE) return;
    HANDLE m = GetFileSizeEx(f, &n) && n.QuadPart >= 0x400 && n.QuadPart < (1ll << 31) ? CreateFileMappingW(f, nullptr, PAGE_READONLY, 0, 0, nullptr) : nullptr;
    CloseHandle(f);
    if (!m) return;
    bytes = static_cast<const BYTE*>(MapViewOfFile(m, FILE_MAP_READ, 0, 0, 0)), size = bytes ? size_t(n.QuadPart) : 0;
    CloseHandle(m);
    if (!bytes) return;
    const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(bytes);
    if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew < 64 || size_t(dos->e_lfanew) + sizeof(IMAGE_NT_HEADERS64) > size) return;
    const auto* h = reinterpret_cast<const IMAGE_NT_HEADERS64*>(bytes + dos->e_lfanew);
    if (h->Signature != IMAGE_NT_SIGNATURE) return;
    if (h->OptionalHeader.Magic == IMAGE_NT_OPTIONAL_HDR32_MAGIC) {
        kind = reinterpret_cast<const IMAGE_NT_HEADERS32*>(h)->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR].VirtualAddress ? Net : Bits32;
        return;
    }
    if (h->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC || h->FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64) return;
    if (reinterpret_cast<const BYTE*>(IMAGE_FIRST_SECTION(h) + h->FileHeader.NumberOfSections) > bytes + size) return;
    nt = h;
    kind = h->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR].VirtualAddress && !h->OptionalHeader.AddressOfEntryPoint ? Net : Good;
}
DllFile::~DllFile() {
    if (bytes) UnmapViewOfFile(bytes);
}
const BYTE* DllFile::at(DWORD rva, size_t n) const {
    const IMAGE_SECTION_HEADER* s = nt ? IMAGE_FIRST_SECTION(nt) : nullptr;
    for (int i = 0; s && i < nt->FileHeader.NumberOfSections; i++) {
        if (rva < s[i].VirtualAddress || rva - s[i].VirtualAddress >= s[i].SizeOfRawData) continue;
        const size_t o = size_t(s[i].PointerToRawData) + (rva - s[i].VirtualAddress);
        return o + n <= size ? bytes + o : nullptr;
    }
    return nullptr;
}
const char* DllFile::text(DWORD rva) const {  // a name that ends in the file, else an empty one
    const BYTE* p = at(rva, 1);
    return p && memchr(p, 0, std::min<size_t>(1024, size_t(bytes + size - p))) ? reinterpret_cast<const char*>(p) : "";
}
std::vector<string> DllFile::imports() const {
    std::vector<string> r;
    if (!nt) return r;
    const DWORD now = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress, later = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT].VirtualAddress;
    for (DWORD i = 0; now && i < 300; i++) {
        const auto* d = reinterpret_cast<const IMAGE_IMPORT_DESCRIPTOR*>(at(now + i * DWORD(sizeof(IMAGE_IMPORT_DESCRIPTOR)), sizeof(IMAGE_IMPORT_DESCRIPTOR)));
        if (!d || !d->Name) break;
        r.push_back(text(d->Name));
    }
    for (DWORD i = 0; later && i < 300; i++) {
        const auto* d = reinterpret_cast<const IMAGE_DELAYLOAD_DESCRIPTOR*>(at(later + i * DWORD(sizeof(IMAGE_DELAYLOAD_DESCRIPTOR)), sizeof(IMAGE_DELAYLOAD_DESCRIPTOR)));
        if (!d || !d->DllNameRVA) break;
        if (d->Attributes.AllAttributes & 1) r.push_back(text(d->DllNameRVA));
    }
    return r;
}
bool DllFile::imports(const wstring& dll) const {
    for (const string& n : imports())
        if (same(wide(n), dll)) return true;
    return false;
}
bool DllFile::exports(const char* function) const {
    const DWORD rva = nt ? nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXPORT].VirtualAddress : 0;
    const auto* e = rva ? reinterpret_cast<const IMAGE_EXPORT_DIRECTORY*>(at(rva, sizeof(IMAGE_EXPORT_DIRECTORY))) : nullptr;
    const auto* names = e && e->NumberOfNames < 65536 ? reinterpret_cast<const DWORD*>(at(e->AddressOfNames, 4 * size_t(e->NumberOfNames))) : nullptr;
    for (DWORD i = 0; names && i < e->NumberOfNames; i++)
        if (!strcmp(text(names[i]), function)) return true;
    return false;
}

// ------------------------------------------------------------------------------------------------ which files are mods
// Mods that build on each other start in this order, the one that works in Tequila too. All others follow by name.
static const wchar_t* const kOrder[] = {L"Motels.dll", L"ViceHook.dll", L"carswap.dll", L"district-logos.dll", L"vicerpf_mods.dll"};
// Mods that hook the function with which VISE adds files to the game. VISE only takes it untouched, so they wait for VISE, as if they were in after-vise.
static const wchar_t* const kAfterVise[] = {L"BriansMarina.dll"};
// Names that mod loaders commonly take, so that a program starts them in place of a file of Windows. vise-loader.dll starts VISE in launchers that have a
// mod loader of their own; in CNF VISE's xinput1_4.dll does it.
static const wchar_t* const kStartFiles[] = {
    L"avrt.dll", L"bink2w64.dll", L"d3d8.dll", L"d3d9.dll", L"d3d10.dll", L"d3d11.dll", L"d3d12.dll", L"ddraw.dll", L"dinput.dll", L"dinput8.dll", L"dsound.dll", L"dwmapi.dll",
    L"dxgi.dll", L"msacm32.dll", L"msvfw32.dll", L"opengl32.dll", L"version.dll", L"vorbisfile.dll", L"vise-loader.dll", L"wevtapi.dll", L"winhttp.dll", L"wininet.dll", L"winmm.dll", L"xinput*",
};
static const wchar_t* const kLibraries[] = {
    L"amd_fidelityfx_*", L"api-ms-win-*", L"avcodec-*", L"avformat-*", L"avutil-*", L"bass.dll", L"bass_fx.dll", L"bassmix.dll", L"concrt1*", L"d3d12core.dll", L"d3d12sdklayers.dll", L"d3dcompiler_*",
    L"discord_game_sdk.dll", L"dstorage.dll", L"dstoragecore.dll", L"dxcompiler.dll", L"dxil.dll", L"ffx_*", L"fmod.dll", L"fmodstudio.dll", L"hostfxr.dll", L"libcurl*", L"libxell*", L"libxess*", L"lua51.dll",
    L"lua54.dll", L"luajit.dll", L"minhook*", L"msvcp1*", L"nvngx_*", L"onnxruntime.dll", L"openal32.dll", L"sdl2*", L"sdl3*", L"sl.*", L"soft_oal.dll", L"sqlite3.dll", L"steam_api64.dll", L"swresample-*",
    L"swscale-*", L"ucrtbase.dll", L"vccorlib1*", L"vcruntime1*", L"vise_core.dll", L"vise_table_merge.dll", L"zlib*",
};
static bool fits(const wstring& name, const wchar_t* pattern) {
    const wstring p = pattern;
    return p.back() == L'*' ? starts(name, p.substr(0, p.size() - 1)) : same(name, p);
}
template <size_t N>
static bool among(const wstring& name, const wchar_t* const (&list)[N]) {
    return std::any_of(list, list + N, [&](const wchar_t* p) { return fits(name, p); });
}
static bool cnfLoads(const wstring& name) {  // does cnf.exe name this DLL in its own import table?
    const auto* b = reinterpret_cast<const BYTE*>(GetModuleHandleW(nullptr));
    for (const auto* d = importsOf(b); d && d->Name; d++)
        if (same(wide(reinterpret_cast<const char*>(b + d->Name)), name)) return true;
    return false;
}

struct Found {
    wstring name, word;  // the word of the ini: on, off, first, last, after-vise
    int rank = 0;
    bool asi = false;
    std::unique_ptr<DllFile> file;
};
// The ini's word for a file. [load] with 1 and 0 is the list of version 1.1.
static void askIni(Found& f) {
    for (const wchar_t* sec : {L"load", L"mods"}) {
        int at = 0;
        for (const Line& l : section(sec)) {
            at++;
            if (!same(l.key, f.name)) continue;
            f.word = same(l.value, L"0") || same(l.value, L"no") ? L"off" : same(l.value, L"1") || same(l.value, L"yes") ? L"on" : l.value;
            f.rank = same(f.word, L"first") ? at : same(f.word, L"last") ? 3000 + at : 0;
        }
    }
    for (int i = 0; !f.rank && i < int(sizeof kOrder / sizeof *kOrder); i++)
        if (same(f.name, kOrder[i])) f.rank = 1000 + i;
    if (!f.rank) f.rank = 2000;
}
static string leftOut(const Found& f, const std::vector<Found>& all) {  // empty: it's a mod
    if (same(f.word, L"off")) return "switched off in cnf-starter.ini";
    if (f.file->kind == DllFile::Net && !f.asi) return "a .NET file, nothing that can be started here";
    if (f.file->kind == DllFile::Bits32) return "a 32-bit file, and the game is a 64-bit program";
    if (!f.word.empty() || f.asi || f.rank < 2000) return string();  // wanted, or known
    if (same(f.name, L"after-vise.dll")) return "not needed, this starter does its job";
    const string how = " If it's a mod: write " + u8(f.name) + "=on under [mods] in cnf-starter.ini";
    if (among(f.name, kStartFiles) || cnfLoads(f.name)) return "it has the name of a file that launchers use to start mods." + how;
    if (among(f.name, kLibraries)) return "a library, not a mod";
    for (const Found& o : all)
        if (&o != &f && !same(o.word, L"off") && o.file->imports(f.name)) return "a library that " + u8(o.name) + " brings along";
    return string();
}
void findMods(bool vise) {
    const bool after = setting(L"starter", L"after_vise", 1) != 0;
    std::vector<Found> all;
    string off;
    WIN32_FIND_DATAW d;
    HANDLE h = FindFirstFileW((g_mods + L"\\*").c_str(), &d);
    for (BOOL more = h != INVALID_HANDLE_VALUE; more; more = FindNextFileW(h, &d)) {
        const wstring n = d.cFileName;
        if (d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
        for (const wchar_t* e : {L".dll.off", L".asi.off", L".dll.disabled", L".asi.disabled"})
            if (ends(n, e)) off += (off.empty() ? "" : ", ") + u8(n);
        if (!ends(n, L".dll") && !ends(n, L".asi")) continue;
        Found f;
        f.name = n, f.asi = ends(n, L".asi"), f.file = std::make_unique<DllFile>(g_mods + L"\\" + n);
        askIni(f);
        all.push_back(std::move(f));
    }
    if (h != INVALID_HANDLE_VALUE) FindClose(h);
    std::sort(all.begin(), all.end(), [](const Found& a, const Found& b) {
        return a.rank != b.rank ? a.rank < b.rank : CompareStringOrdinal(a.name.c_str(), -1, b.name.c_str(), -1, TRUE) == CSTR_LESS_THAN;
    });
    for (const Found& f : all) {
        if (const string why = leftOut(f, all); !why.empty()) {
            say("%s: left out, %s", u8(f.name).c_str(), why.c_str());
            if (!same(f.word, L"off")) g_leftOut.push_back(f.name);
            continue;
        }
        Mod m;
        m.name = f.name, m.path = g_mods + L"\\" + f.name;
        if (f.file->kind == DllFile::Broken) m.state = Failed, m.why = "this is no complete 64-bit DLL. Download the mod again";
        if (same(f.name, L"ViceHook.dll") && m.state != Failed) {
            g_hookFile = f.file->exports("vise_compat_vicehook_init") ? Hook::Bridge : Hook::Real;
            if (g_hookFile == Hook::Bridge) m.state = Failed, m.why = "this is the ViceHook.dll that comes with VISE. It belongs beside cnf.exe, not into the mods folder";
        }
        if (after && !f.asi && m.state != Failed && (same(f.word, L"after-vise") || (vise && f.word.empty() && among(f.name, kAfterVise)))) {
            say("%s: starts when VISE has its file hook in", u8(f.name).c_str());
            g_later.push_back(m);
            continue;
        }
        (f.asi ? g_asis : g_dlls).push_back(m);
    }
    if (!off.empty()) say("switched off: %s", off.c_str());

    h = after ? FindFirstFileW((g_mods + L"\\after-vise\\*").c_str(), &d) : INVALID_HANDLE_VALUE;
    for (BOOL more = h != INVALID_HANDLE_VALUE; more; more = FindNextFileW(h, &d)) {
        if (!ends(d.cFileName, L".dll") || (d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) continue;
        Mod m;
        m.name = wstring(L"after-vise\\") + d.cFileName, m.path = g_mods + L"\\" + m.name;
        g_later.push_back(m);
    }
    if (h != INVALID_HANDLE_VALUE) FindClose(h);
}

// ------------------------------------------------------------------------------------------------ starting one
static string missingPart(const wstring& path) {  // which DLL keeps a file from being loaded (error 126)
    string r;
    for (const string& n : DllFile(path).imports()) {
        if (n.empty() || GetModuleHandleA(n.c_str()) || isFile(folderOf(path) + L"\\" + wide(n)) || isFile(g_bin + L"\\" + wide(n))) continue;
        HMODULE d = LoadLibraryExA(n.c_str(), nullptr, LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
        if (d) FreeLibrary(d);
        else r += (r.empty() ? "it needs " : ", ") + n;
    }
    return r.empty() ? r : r + ", which isn't there";
}
static bool ofWindows(const wstring& file) {
    wchar_t w[MAX_PATH] = L"";
    return GetSystemWindowsDirectoryW(w, MAX_PATH) && starts(file, wstring(w) + L"\\");
}
bool start(Mod& m) {
    if (m.state == Failed) return say("%s: NOT STARTED, %s", u8(m.name).c_str(), m.why.c_str()), false;
    if (const wstring from = loadedFile(nameOf(m.name)); !from.empty() && !ofWindows(from)) {  // never twice. But a mod may have the name of a file of Windows
        m.module = GetModuleHandleW(nameOf(m.name).c_str()), m.state = sameFile(from, m.path) ? In : Elsewhere;
        if (m.state == Elsewhere) m.why = "another file of this name runs already, " + shown(from);
        say("%s: %s", u8(m.name).c_str(), m.state == In ? "runs already, somebody else started it" : m.why.c_str());
        return m.state == In;
    }
    DWORD mode = 0, error = 0;
    SetThreadErrorMode(GetThreadErrorMode() | SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX, &mode);  // for this thread, only added: a missing part is for our log, not for a box
    const double t = seconds();
    g_now = &m;
    HMODULE l = LoadLibraryExW(m.path.c_str(), nullptr, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_USER_DIRS | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!l) error = GetLastError();
    if (!l && (error == ERROR_MOD_NOT_FOUND || error == ERROR_INVALID_PARAMETER)) {
        l = LoadLibraryExW(m.path.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (!l) error = GetLastError();
    }
    g_now = nullptr;
    SetThreadErrorMode(mode, nullptr);
    m.module = l, m.state = l ? In : Failed;
    if (l) return say("%s: started (%.2f s)", u8(m.name).c_str(), seconds() - t), true;
    const string part = error == ERROR_MOD_NOT_FOUND ? missingPart(m.path) : string();
    m.why = !part.empty() ? part : error == ERROR_DLL_INIT_FAILED ? "its own start code said no or crashed" : words(error);
    say("%s: NOT STARTED, %s", u8(m.name).c_str(), m.why.c_str());
    return false;
}
