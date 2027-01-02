// starter.h: what the parts of the CNF mod starter share.
//
//   starter.cpp   when things happen: the way in, the order, the waiting, the question, the last line of the log
//   common.cpp    texts, files, the log, cnf-starter.ini
//   image.cpp     the game's image in memory, and import tables
//   mods.cpp      which files of the mods folder are mods, and starting one
//   findgame.cpp  mods that look for the game among Windows' modules
//   paths.cpp     mod files on a drive D:, G: or T:
//   guard.cpp     functions that CNF doesn't have
//   storage.cpp   DirectStorage for mods (see storage.h)
//   forward.asm   Windows' own wevtapi.dll, passed on
#pragma once
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define PSAPI_VERSION 2
#include <windows.h>
#include <stdint.h>
#include <string.h>
#include <string>
#include <vector>
#include "version.h"

using std::string;
using std::wstring;

// ------------------------------------------------------------------------------------------------ common.cpp
extern wstring g_bin, g_mods;  // CNF's bin folder and its mods folder, without a backslash at the end

double seconds();  // since Windows loaded the starter
string u8(const wstring& w);
wstring wide(const string& s);
bool same(const wstring& a, const wstring& b);  // big and small letters count as the same
bool starts(const wstring& s, const wstring& with);
bool ends(const wstring& s, const wstring& with);
wstring folderOf(const wstring& path);
wstring nameOf(const wstring& path);
wstring moduleFile(HMODULE m);          // null: cnf.exe
wstring loadedFile(const wstring& name);  // the file of a loaded module. Empty: none of this name is loaded
wstring realPath(const wstring& path);  // with all links followed. Empty when it isn't there
bool isFile(const wstring& path);
string contents(const wstring& path);               // of a small file, 1 MB at most. Empty when it isn't there
wstring firstLine(const wstring& path);             // ... as text, without blanks and quotes around it
bool sameFile(const wstring& a, const wstring& b);  // one file, whatever path leads to it
wstring variable(const wchar_t* name);              // of the environment
string shown(const wstring& path);                  // for the log: without the folder, without the user's name
string words(DWORD error);                          // Windows' error in words
bool holds(const void* bytes, size_t size, const char* text);  // the text as it is or as Windows' wide text

void say(const char* fmt, ...);     // a line for cnf-starter.log
void detail(const char* fmt, ...);  // a line that is only there with details=1
void saySummary(const string& s);   // the RESULT line: it stays the last one
void openLog(bool second = false);

struct Line {
    wstring section, key, value;
};
void readIni();
std::vector<Line> section(const wchar_t* name);
int setting(const wchar_t* section, const wchar_t* key, int standard);  // on, yes = 1; off, no = 0

// ------------------------------------------------------------------------------------------------ image.cpp
constexpr uintptr_t kBase = 0x140000000;  // the address that the game is linked for; CNF always puts it there
constexpr DWORD kBuild = 0x6AF783D4;      // the game, Xbox Series 1.0.2.1
extern size_t g_size;                     // size of the game's image. 0: it isn't complete yet
extern BYTE* g_entry;                     // its entry point
extern DWORD g_build;

const char* imageMissing();  // null when the game's image is complete, else what is missing. Sets the three values above
bool inGame(const void* p);
bool runs(const void* p);  // code may run there
bool writeCode(BYTE* at, const BYTE* bytes, size_t n);
bool writeSlot(void** slot, void* value);
const IMAGE_IMPORT_DESCRIPTOR* importsOf(const BYTE* image);
void** importSlot(HMODULE module, const char* dll, const char* function);  // found by name. dll: null for any
// Goes through a module's import table. WITH gets a function's name and where it leads, and says where it shall lead (null: as it is).
int changeImports(BYTE* image, void* (*with)(const char* name, void* now));
bool hasExport(const BYTE* image, const char* function);

// ------------------------------------------------------------------------------------------------ mods.cpp
enum State { Waiting, In, Failed, Elsewhere };  // Elsewhere: another file of the same name was loaded first
struct Mod {
    wstring name, path;  // the name counts from the mods folder on
    State state = Waiting;
    HMODULE module = nullptr;
    string why;
};
extern std::vector<Mod> g_dlls, g_asis, g_later;  // what is to be started: .dll, .asi without ViceHook, mods\after-vise\*.dll
extern std::vector<wstring> g_leftOut;            // taken for something else than a mod: for the last line of the log
extern Mod* volatile g_now;                       // is being started right now

struct DllFile {  // a DLL on the disk, read without loading it
    explicit DllFile(const wstring& path);
    ~DllFile();
    DllFile(const DllFile&) = delete;
    DllFile& operator=(const DllFile&) = delete;
    enum Kind { Broken, Bits32, Net, Good } kind = Broken;
    std::vector<string> imports() const;     // the DLLs that it names in its import tables
    bool imports(const wstring& dll) const;  // names this one
    bool exports(const char* function) const;
    bool has(const char* text) const { return bytes && holds(bytes, size, text); }

private:
    const BYTE* at(DWORD rva, size_t n) const;
    const char* text(DWORD rva) const;
    const BYTE* bytes = nullptr;
    size_t size = 0;
    const IMAGE_NT_HEADERS64* nt = nullptr;
};
enum class Hook { None, Real, Bridge };  // what mods\ViceHook.dll is. Bridge: VISE's own, it belongs beside cnf.exe
extern Hook g_hookFile;

void findMods(bool vise);  // is VISE there?
bool start(Mod& m);

// ------------------------------------------------------------------------------------------------ findgame.cpp
void findGameOn();     // in DllMain: from now on every mod that Windows loads gets the game as an answer
void readFindGame();   // its part of the ini
void tellListeners();  // mods that wait for the "load" of the game hear of it, each once
string foundGame();    // the names of the mods that asked

// ------------------------------------------------------------------------------------------------ paths.cpp
const char* pathsOn();  // null, or why it isn't needed. Before any mod is loaded, when the game's image is complete

// ------------------------------------------------------------------------------------------------ guard.cpp
const char* guardSlots(BYTE* cnf);  // null, or why not
