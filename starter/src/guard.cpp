// guard.cpp: functions that CNF doesn't have answer a mod instead of ending the game.
//
// CNF hands out the console's interfaces with holes. Each empty slot leads to one of 256 little functions in cnf.exe, one per slot number. They
// write "the title called ... slot ..., which the runtime does not implement" and end the process (exit code 3). The game never gets there, but a
// mod may: it knows these interfaces from the console. CNF fills all its tables from one list of 256 addresses. That list gets addresses of ours
// (forward.asm) before CNF uses it: calls from the game and from cnf.exe go on to CNF's function as before, a mod gets an answer, the game goes on.
#include "starter.h"
#include <intrin.h>
#include <algorithm>
#include <initializer_list>

extern "C" {
void* g_gapWas[256] = {};                    // CNF's own 256 functions
uintptr_t g_gapHost = 0, g_gapHostSize = 0;  // where cnf.exe lies
extern const BYTE gapStubs[];                // ours, 16 bytes each
uintptr_t __cdecl gapAnswer(void* object, void** first, uint32_t slot, const void* from);
}
constexpr size_t kGapList = 0x6232B0;  // in CNF 2.0, build ee424ca0e9. In another one it is searched
typedef void*(__cdecl* GapName)(void* text, void* object);
static GapName g_gapName;  // cnf.exe's own function: writes the name of an object's interface (a std::string)

static bool isGapList(void* const* list, const BYTE* b, size_t size) {
    const BYTE* f = static_cast<const BYTE*>(list[0]);
    if (f < b + 0x1000 || f + 256 * 128 > b + size) return false;
    for (int i = 0; i < 256; i++, f += 128) {  // sub rsp,88h; ...; mov qword ptr [rsp+20h],<number>; mov rdx,rcx; lea rcx,[rsp+50h]; call <the name>
        static const BYTE head[7] = {0x48, 0x81, 0xEC, 0x88, 0, 0, 0}, number[5] = {0x48, 0xC7, 0x44, 0x24, 0x20}, call[9] = {0x48, 0x8B, 0xD1, 0x48, 0x8D, 0x4C, 0x24, 0x50, 0xE8};
        if (list[i] != f || memcmp(f, head, 7) || memcmp(f + 22, number, 5) || *reinterpret_cast<const int*>(f + 27) != i || memcmp(f + 31, call, 9)) return false;
    }
    return true;
}
static void** findGapList(BYTE* b, size_t size) {
    __try {
        auto** list = reinterpret_cast<void**>(b + kGapList);
        if (kGapList + 2048 < size && isGapList(list, b, size)) return list;
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(b + reinterpret_cast<const IMAGE_DOS_HEADER*>(b)->e_lfanew);
        const IMAGE_SECTION_HEADER* s = IMAGE_FIRST_SECTION(nt);
        for (int i = 0; i < nt->FileHeader.NumberOfSections; i++) {
            if (memcmp(s[i].Name, ".rdata", 6) || size_t(s[i].VirtualAddress) + s[i].Misc.VirtualSize > size) continue;
            for (size_t o = 0; o + 2048 <= s[i].Misc.VirtualSize; o += 8) {
                list = reinterpret_cast<void**>(b + s[i].VirtualAddress + o);
                if (uintptr_t(list[255]) - uintptr_t(list[0]) == 255 * 128 && isGapList(list, b, size)) return list;
            }
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return nullptr;
}
const char* guardSlots(BYTE* b) {
    const size_t size = reinterpret_cast<const IMAGE_NT_HEADERS64*>(b + reinterpret_cast<const IMAGE_DOS_HEADER*>(b)->e_lfanew)->OptionalHeader.SizeOfImage;
    void** list = findGapList(b, size);
    if (!list) return "this cnf.exe has no such list";
    void* ours[256];
    for (int i = 0; i < 256; i++) g_gapWas[i] = list[i], ours[i] = const_cast<BYTE*>(gapStubs) + 16 * i;
    const BYTE* f = static_cast<const BYTE*>(list[0]);
    g_gapName = reinterpret_cast<GapName>(const_cast<BYTE*>(f + 44 + *reinterpret_cast<const int*>(f + 40)));
    g_gapHost = uintptr_t(b), g_gapHostSize = size;
    DWORD old = 0, back = 0;
    if (!VirtualProtect(list, sizeof ours, PAGE_READWRITE, &old)) return "the list can't be changed";
    memcpy(list, ours, sizeof ours);
    VirtualProtect(list, sizeof ours, old, &back);
    return nullptr;
}
// What a mod gets. Functions of a controller's reading or of a device mostly return a number, a pointer or yes/no: "nothing there" (0) is right for
// them. Everything else returns Windows' "not implemented".
static SRWLOCK g_gapLock = SRWLOCK_INIT;
static struct { void* table; char name[48]; } g_gapSeen[64];
static struct { void* table; uint32_t slot; HMODULE by; } g_gapSaid[128];
static int g_gapSeenN, g_gapSaidN;

static void gapAsk(void* object, void* table, char (&name)[48]) {  // under the lock
    struct { union { char here[16]; const char* there; }; size_t n, room; } t{};  // a std::string of cnf.exe. It stays: its memory is cnf.exe's
    __try {
        if (g_gapName && table) g_gapName(&t, object);
        const char* s = t.room > 15 ? t.there : t.here;
        if (t.n && t.n < sizeof name) memcpy(name, s, t.n), name[t.n] = 0;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
}
static void* gapTable(void* object) {
    __try {
        return *static_cast<void**>(object);
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return nullptr;
    }
}
static void gapClear(void** out) {
    __try {
        if (out) *out = nullptr;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
}
extern "C" uintptr_t __cdecl gapAnswer(void* object, void** first, uint32_t slot, const void* from) {
    const DWORD was = GetLastError();
    void* const table = gapTable(object);
    char name[48] = "an unknown interface";
    AcquireSRWLockExclusive(&g_gapLock);
    int i = 0;
    while (i < g_gapSeenN && g_gapSeen[i].table != table) i++;
    if (i < g_gapSeenN) strcpy_s(name, g_gapSeen[i].name);
    else {
        gapAsk(object, table, name);
        if (i < 64) g_gapSeen[i].table = table, strcpy_s(g_gapSeen[i].name, name), g_gapSeenN++;
    }
    const auto in = [slot](std::initializer_list<uint32_t> l) { return std::find(l.begin(), l.end(), slot) != l.end(); };
    uintptr_t answer = 0x80004001;
    if (!strcmp(name, "IGameInputReading")) {
        answer = 0;
        if (slot == 6) gapClear(first);  // GetDevice: no device
    } else if (!strcmp(name, "IGameInputDevice")) {
        if (in({3, 4, 5, 7, 8, 10, 11, 12, 13, 20, 21})) answer = 0;
    } else if (!strcmp(name, "IGameInput") && in({3, 12, 13, 21})) answer = 0;
    HMODULE by = nullptr;
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, static_cast<LPCWSTR>(from), &by);
    int k = 0;
    while (k < g_gapSaidN && !(g_gapSaid[k].table == table && g_gapSaid[k].slot == slot && g_gapSaid[k].by == by)) k++;
    const bool news = k == g_gapSaidN && k < 128;
    if (news) g_gapSaid[k].table = table, g_gapSaid[k].slot = slot, g_gapSaid[k].by = by, g_gapSaidN++;
    ReleaseSRWLockExclusive(&g_gapLock);
    if (news)
        say("guard: %s called %s slot %u, which CNF doesn't have. It got \"%s\" as an answer (CNF alone ends the game here, exit code 3)", by ? u8(nameOf(moduleFile(by))).c_str() : "code outside of any file",
            name, slot, answer ? "not implemented" : "nothing there");
    SetLastError(was);
    return answer;
}
