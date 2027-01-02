// zz-cnf-starter.asi: lets VISE wait for ViceHook on CNF 2.0. A part of the CNF mod starter.
//
// VISE calls vise_plugin_start_early on its own thread as soon as it has found the game, and goes on when it returns. This one asks the starter
// (wevtapi.dll beside cnf.exe), which comes back when ViceHook's hooks are in. Without the starter or without ViceHook it returns at once.
// The name begins with zz so that VISE's own early plugins come first: it calls them in alphabetical order.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

extern "C" __declspec(dllexport) void __cdecl vise_plugin_start_early(const void* image) {
    HMODULE starter = GetModuleHandleW(L"wevtapi.dll");
    auto hold = starter ? reinterpret_cast<int(__cdecl*)(const void*)>(GetProcAddress(starter, "cnf_starter_vise_hold")) : nullptr;
    if (hold) hold(image);
}
BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) DisableThreadLibraryCalls(self);
    return TRUE;
}
