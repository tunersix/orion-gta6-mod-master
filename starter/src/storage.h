// DirectStorage for mods on CNF: CNF's own queue only reads from files, and it refuses the game's first SetStagingBufferSize while a mod's queue
// is open. Both end the game (exit code 3 and 4). This part answers for both, so official mod files run as they are.
#pragma once
#include <windows.h>

// Called once by starter.cpp in attach(), when Windows loads the starter: before CNF's first instruction, so nobody has asked for DirectStorage yet.
// It reads cnf.exe's image and changes one address in it; it loads nothing and waits for nothing.
// cnf: cnf.exe's image. say: writes a line into cnf-starter.log (printf style); it is used later too, from any thread.
// -> nullptr when it's on, else why not, in one plain sentence. Then nothing was changed.
const char* storageOn(HMODULE cnf, void (*say)(const char* fmt, ...));
