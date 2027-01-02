// image.cpp: the game's image in memory, and import tables.
#include "starter.h"

size_t g_size;
BYTE* g_entry;
DWORD g_build;
constexpr size_t kLeast = 64u << 20;  // a game's image is never smaller

bool runs(const void* p) {
    MEMORY_BASIC_INFORMATION m;
    return VirtualQuery(p, &m, sizeof m) && m.State == MEM_COMMIT &&
           (m.Protect & (PAGE_EXECUTE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY)) && !(m.Protect & PAGE_GUARD);
}
const char* imageMissing() {
    const auto* b = reinterpret_cast<const BYTE*>(kBase);
    MEMORY_BASIC_INFORMATION m;
    if (!VirtualQuery(b, &m, sizeof m) || m.State != MEM_COMMIT || (m.Protect & (PAGE_NOACCESS | PAGE_GUARD))) return "there is no image at 0x140000000";
    __try {
        const auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(b);
        if (dos->e_magic != IMAGE_DOS_SIGNATURE || dos->e_lfanew < 64 || dos->e_lfanew > 0x800) return "there is no image at 0x140000000";
        const auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(b + dos->e_lfanew);
        if (nt->Signature != IMAGE_NT_SIGNATURE || nt->FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64) return "the image at 0x140000000 is no x64 program";
        const size_t size = nt->OptionalHeader.SizeOfImage;
        const DWORD entry = nt->OptionalHeader.AddressOfEntryPoint;
        if (size < kLeast || entry < 0x1000 || entry > size - 64) return "the image at 0x140000000 isn't the game";
        if (!runs(b + entry) || !runs(b + 0x1000)) return "the game's code isn't ready to run yet";
        const IMAGE_DATA_DIRECTORY& dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
        if (!dir.VirtualAddress || dir.VirtualAddress > size - 64) return "the game's import table isn't where it should be";
        int bound = 0;
        for (const auto* d = reinterpret_cast<const IMAGE_IMPORT_DESCRIPTOR*>(b + dir.VirtualAddress); d->Name && bound < 200; d++) {
            if (d->FirstThunk > size - 8 || d->OriginalFirstThunk > size - 8) return "the game's import table looks different";
            const uint64_t is = *reinterpret_cast<const uint64_t*>(b + d->FirstThunk);
            const uint64_t was = d->OriginalFirstThunk ? *reinterpret_cast<const uint64_t*>(b + d->OriginalFirstThunk) : 0;
            if (!is || is == was) return "the game's imports aren't filled yet";
            bound++;
        }
        if (!bound) return "the game's import table is empty";
        g_entry = const_cast<BYTE*>(b) + entry, g_build = nt->FileHeader.TimeDateStamp, g_size = size;
        return nullptr;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return "the image at 0x140000000 can't be read";
    }
}
bool inGame(const void* p) { return g_size && uintptr_t(p) >= kBase && uintptr_t(p) < kBase + g_size; }

bool writeCode(BYTE* at, const BYTE* bytes, size_t n) {
    DWORD old = 0, back = 0;
    if (!VirtualProtect(at, n, PAGE_EXECUTE_READWRITE, &old)) return WriteProcessMemory(GetCurrentProcess(), at, bytes, n, nullptr) && !memcmp(at, bytes, n);
    memcpy(at, bytes, n);
    VirtualProtect(at, n, old, &back);
    FlushInstructionCache(GetCurrentProcess(), at, n);
    return !memcmp(at, bytes, n);
}
bool writeSlot(void** slot, void* value) {
    DWORD old = 0, back = 0;
    if (!VirtualProtect(slot, sizeof(void*), PAGE_READWRITE, &old)) return false;
    InterlockedExchangePointer(slot, value);
    VirtualProtect(slot, sizeof(void*), old, &back);
    return *slot == value;
}

static const IMAGE_NT_HEADERS64* headers(const BYTE* b) { return reinterpret_cast<const IMAGE_NT_HEADERS64*>(b + reinterpret_cast<const IMAGE_DOS_HEADER*>(b)->e_lfanew); }
const IMAGE_IMPORT_DESCRIPTOR* importsOf(const BYTE* b) {
    const DWORD at = headers(b)->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT].VirtualAddress;
    return at ? reinterpret_cast<const IMAGE_IMPORT_DESCRIPTOR*>(b + at) : nullptr;
}
void** importSlot(HMODULE module, const char* dll, const char* function) {
    auto* b = reinterpret_cast<BYTE*>(module);
    __try {
        for (const auto* d = importsOf(b); d && d->Name; d++) {
            if (!d->OriginalFirstThunk || (dll && _stricmp(reinterpret_cast<const char*>(b + d->Name), dll))) continue;
            const auto* name = reinterpret_cast<const IMAGE_THUNK_DATA64*>(b + d->OriginalFirstThunk);
            auto* slot = reinterpret_cast<void**>(b + d->FirstThunk);
            for (; name->u1.AddressOfData; name++, slot++)
                if (!IMAGE_SNAP_BY_ORDINAL64(name->u1.Ordinal) && !strcmp(reinterpret_cast<const IMAGE_IMPORT_BY_NAME*>(b + name->u1.AddressOfData)->Name, function)) return slot;
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return nullptr;
}
int changeImports(BYTE* b, void* (*with)(const char* name, void* now)) {
    int changed = 0;
    __try {
        for (const auto* d = importsOf(b); d && d->Name; d++) {
            if (!d->OriginalFirstThunk) continue;
            const auto* name = reinterpret_cast<const IMAGE_THUNK_DATA64*>(b + d->OriginalFirstThunk);
            auto* slot = reinterpret_cast<void**>(b + d->FirstThunk);
            for (; name->u1.AddressOfData; name++, slot++) {
                if (IMAGE_SNAP_BY_ORDINAL64(name->u1.Ordinal) || uint64_t(*slot) == name->u1.AddressOfData) continue;  // by number, or not filled
                void* to = with(reinterpret_cast<const IMAGE_IMPORT_BY_NAME*>(b + name->u1.AddressOfData)->Name, *slot);
                if (to && to != *slot && writeSlot(slot, to)) changed++;
            }
        }
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return changed;
}
bool hasExport(const BYTE* b, const char* function) {
    __try {
        const DWORD at = headers(b)->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_EXPORT].VirtualAddress;
        if (!at) return false;
        const auto* e = reinterpret_cast<const IMAGE_EXPORT_DIRECTORY*>(b + at);
        const auto* names = reinterpret_cast<const DWORD*>(b + e->AddressOfNames);
        for (DWORD i = 0; i < e->NumberOfNames; i++)
            if (!strcmp(reinterpret_cast<const char*>(b + names[i]), function)) return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
    }
    return false;
}
