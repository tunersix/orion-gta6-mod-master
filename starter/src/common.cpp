// common.cpp: texts, files, the log and cnf-starter.ini.
#include "starter.h"
#include <stdarg.h>
#include <stdio.h>
#include <algorithm>

wstring g_bin, g_mods;

double seconds() {
    static LARGE_INTEGER freq, begin;
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq), begin = t;  // the first call comes from DllMain
    return double(t.QuadPart - begin.QuadPart) / double(freq.QuadPart);
}

// ------------------------------------------------------------------------------------------------ texts
string u8(const wstring& w) {
    const int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), int(w.size()), nullptr, 0, nullptr, nullptr);
    string s(n > 0 ? size_t(n) : 0, '\0');
    if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w.c_str(), int(w.size()), &s[0], n, nullptr, nullptr);
    return s;
}
static wstring widen(const char* s, size_t size, UINT page, DWORD flags) {
    const int n = size ? MultiByteToWideChar(page, flags, s, int(size), nullptr, 0) : 0;
    wstring w(n > 0 ? size_t(n) : 0, L'\0');
    if (n > 0) MultiByteToWideChar(page, flags, s, int(size), &w[0], n);
    return w;
}
wstring wide(const string& s) { return widen(s.data(), s.size(), CP_UTF8, 0); }
bool same(const wstring& a, const wstring& b) { return CompareStringOrdinal(a.c_str(), int(a.size()), b.c_str(), int(b.size()), TRUE) == CSTR_EQUAL; }
bool starts(const wstring& s, const wstring& with) { return !with.empty() && s.size() >= with.size() && same(s.substr(0, with.size()), with); }
bool ends(const wstring& s, const wstring& with) { return s.size() >= with.size() && same(s.substr(s.size() - with.size()), with); }
wstring folderOf(const wstring& p) {
    const size_t at = p.find_last_of(L"\\/");
    return at == wstring::npos ? wstring() : p.substr(0, at);
}
wstring nameOf(const wstring& p) {
    const size_t at = p.find_last_of(L"\\/");
    return at == wstring::npos ? p : p.substr(at + 1);
}
bool holds(const void* bytes, size_t size, const char* text) {
    const auto* b = static_cast<const BYTE*>(bytes);
    const size_t n = strlen(text);
    for (const BYTE *p = b, *end = b + size; (p = static_cast<const BYTE*>(memchr(p, text[0], size_t(end - p)))) != nullptr; p++) {
        if (size_t(end - p) < n) return false;
        if (!memcmp(p, text, n)) return true;
        size_t i = 0;
        while (i < n && size_t(end - p) >= 2 * n && p[2 * i] == BYTE(text[i]) && !p[2 * i + 1]) i++;
        if (i == n) return true;
    }
    return false;
}

// ------------------------------------------------------------------------------------------------ files
wstring moduleFile(HMODULE m) {
    wchar_t p[2048];
    const DWORD n = GetModuleFileNameW(m, p, 2048);
    return n && n < 2048 ? wstring(p, n) : wstring();
}
wstring loadedFile(const wstring& name) {
    HMODULE m = GetModuleHandleW(name.c_str());
    return m ? moduleFile(m) : wstring();
}
static HANDLE look(const wstring& p) {  // at a file or a folder, without opening its content
    return CreateFileW(p.c_str(), 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, nullptr);
}
wstring realPath(const wstring& p) {
    wchar_t b[2048];
    HANDLE h = look(p);
    if (h == INVALID_HANDLE_VALUE) return wstring();
    const DWORD n = GetFinalPathNameByHandleW(h, b, 2048, FILE_NAME_NORMALIZED | VOLUME_NAME_DOS);
    CloseHandle(h);
    if (!n || n >= 2048) return wstring();
    const wstring r(b, n);
    if (starts(r, L"\\\\?\\UNC\\")) return L"\\\\" + r.substr(8);
    return starts(r, L"\\\\?\\") ? r.substr(4) : r;
}
bool isFile(const wstring& p) {
    const DWORD a = GetFileAttributesW(p.c_str());
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}
string contents(const wstring& p) {
    string b;
    HANDLE f = CreateFileW(p.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (f == INVALID_HANDLE_VALUE) return b;
    char part[8192];
    for (DWORD n = 0; b.size() < (1u << 20) && ReadFile(f, part, sizeof part, &n, nullptr) && n;) b.append(part, n);
    CloseHandle(f);
    return b;
}
bool sameFile(const wstring& a, const wstring& b) {
    if (same(a, b)) return true;
    BY_HANDLE_FILE_INFORMATION i{}, j{};
    HANDLE h = look(a), k = look(b);
    const bool ok = h != INVALID_HANDLE_VALUE && k != INVALID_HANDLE_VALUE && GetFileInformationByHandle(h, &i) && GetFileInformationByHandle(k, &j);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    if (k != INVALID_HANDLE_VALUE) CloseHandle(k);
    return ok && i.dwVolumeSerialNumber == j.dwVolumeSerialNumber && i.nFileIndexHigh == j.nFileIndexHigh && i.nFileIndexLow == j.nFileIndexLow;
}
wstring variable(const wchar_t* name) {
    wchar_t v[2048];
    const DWORD n = GetEnvironmentVariableW(name, v, 2048);
    return n && n < 2048 ? wstring(v, n) : wstring();
}
string shown(const wstring& p) {
    static const wstring home = variable(L"USERPROFILE");
    if (starts(p, g_bin + L"\\")) return u8(p.substr(g_bin.size() + 1));
    if (starts(p, home)) return "%USERPROFILE%" + u8(p.substr(home.size()));
    return u8(p);
}
string words(DWORD e) {
    wchar_t b[400] = L"";
    DWORD n = FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, e, MAKELANGID(LANG_ENGLISH, SUBLANG_ENGLISH_US), b, 400, nullptr);
    if (!n) n = FormatMessageW(FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, e, 0, b, 400, nullptr);
    while (n && (b[n - 1] == L'\r' || b[n - 1] == L'\n' || b[n - 1] == L' ')) n--;
    string t = u8(wstring(b, n));
    if (const size_t at = t.find("%1"); at != string::npos) t.replace(at, 2, "the file");  // Windows' place for the name
    return "Windows' error " + std::to_string(e) + (t.empty() ? "" : ": " + t);
}

// ------------------------------------------------------------------------------------------------ the log
static SRWLOCK g_logLock = SRWLOCK_INIT;
static HANDLE g_log = INVALID_HANDLE_VALUE;
static string g_early;  // lines from before the log is opened. cnf.exe also runs without a game (--help ...): no log then
static string g_sum;    // the summary. It stays the last line: when something is said later, it comes once more behind it
static bool g_logOn = false, g_details = false;

static void line(const char* fmt, va_list a) {
    char b[2400];
    SYSTEMTIME t;
    const DWORD was = GetLastError();
    GetLocalTime(&t);
    int n = sprintf_s(b, "[%02u:%02u:%02u.%03u] ", t.wHour, t.wMinute, t.wSecond, t.wMilliseconds);
    const int m = _vsnprintf_s(b + n, sizeof b - size_t(n) - 2, _TRUNCATE, fmt, a);
    n = m < 0 ? int(strlen(b)) : n + m;
    b[n++] = '\r', b[n++] = '\n';
    DWORD wrote;
    AcquireSRWLockExclusive(&g_logLock);
    if (g_log != INVALID_HANDLE_VALUE) {
        const string all = string(b, size_t(n)) + (g_sum.empty() ? "" : string(b, 15) + g_sum);  // 15: the time
        WriteFile(g_log, all.data(), DWORD(all.size()), &wrote, nullptr);
    } else if (!g_logOn && g_early.size() < 16384) g_early.append(b, size_t(n));
    ReleaseSRWLockExclusive(&g_logLock);
    SetLastError(was);
}
void say(const char* fmt, ...) {
    va_list a;
    va_start(a, fmt);
    line(fmt, a);
    va_end(a);
}
void saySummary(const string& s) {
    AcquireSRWLockExclusive(&g_logLock);
    g_sum.clear();
    ReleaseSRWLockExclusive(&g_logLock);
    say("%s", s.c_str());
    AcquireSRWLockExclusive(&g_logLock);
    g_sum = s + "\r\n";
    ReleaseSRWLockExclusive(&g_logLock);
}
void detail(const char* fmt, ...) {
    if (!g_details) return;
    va_list a;
    va_start(a, fmt);
    line(fmt, a);
    va_end(a);
}
void openLog(bool second) {  // a second start adds to the log of the first
    AcquireSRWLockExclusive(&g_logLock);
    if (!g_logOn) {
        g_logOn = true;
        const wstring p = g_mods + L"\\cnf-starter.log";
        if (second) g_early.clear();
        else MoveFileExW(p.c_str(), (g_mods + L"\\cnf-starter.previous.log").c_str(), MOVEFILE_REPLACE_EXISTING);
        CreateDirectoryW(g_mods.c_str(), nullptr);  // only if there is none
        g_log = CreateFileW(p.c_str(), FILE_APPEND_DATA | SYNCHRONIZE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, second ? OPEN_ALWAYS : CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
        DWORD wrote;
        if (g_log != INVALID_HANDLE_VALUE) WriteFile(g_log, g_early.data(), DWORD(g_early.size()), &wrote, nullptr);
        g_early.clear();
    }
    ReleaseSRWLockExclusive(&g_logLock);
}

// ------------------------------------------------------------------------------------------------ cnf-starter.ini
// Read once, by the starter itself: Windows' own functions for .ini files don't know UTF-8, so a name with an accent would get lost.
static std::vector<Line> g_lines;

static wstring trim(const wstring& s) {
    const size_t a = s.find_first_not_of(L" \t\r"), z = s.find_last_not_of(L" \t\r");
    return a == wstring::npos ? wstring() : s.substr(a, z - a + 1);
}
static wstring textOf(const string& b) {  // UTF-16, UTF-8 with or without its mark, or the PC's own code page
    if (b.size() >= 2 && BYTE(b[0]) == 0xFF && BYTE(b[1]) == 0xFE) return wstring(reinterpret_cast<const wchar_t*>(b.data()) + 1, b.size() / 2 - 1);
    const size_t skip = b.compare(0, 3, "\xEF\xBB\xBF") ? 0 : 3;
    const wstring w = widen(b.data() + skip, b.size() - skip, CP_UTF8, MB_ERR_INVALID_CHARS);
    return w.empty() ? widen(b.data() + skip, b.size() - skip, CP_ACP, 0) : w;
}
wstring firstLine(const wstring& p) {
    const wstring all = textOf(contents(p)), l = trim(all.substr(0, all.find(L'\n')));
    return l.size() > 1 && l.front() == L'"' && l.back() == L'"' ? l.substr(1, l.size() - 2) : l;
}
void readIni() {  // without the file every key has its standard value
    const wstring all = textOf(contents(g_bin + L"\\mods\\cnf-starter.ini"));
    wstring in;
    for (size_t at = 0, end; at < all.size(); at = end + 1) {
        end = std::min(all.find(L'\n', at), all.size());
        const wstring l = trim(all.substr(at, end - at));
        if (l.empty() || l[0] == L';' || l[0] == L'#') continue;
        if (l[0] == L'[') {
            in = trim(l.substr(1, l.find(L']') - 1));
            continue;
        }
        const size_t eq = l.find(L'=');
        wstring value = eq == wstring::npos ? wstring() : l.substr(eq + 1);
        if (const size_t c = value.find(L" ;"); c != wstring::npos) value.resize(c);  // a remark behind the value
        g_lines.push_back({in, trim(l.substr(0, eq)), trim(value)});
    }
    g_details = setting(L"starter", L"details", 0) != 0;
}
std::vector<Line> section(const wchar_t* name) {
    std::vector<Line> r;
    for (const Line& l : g_lines)
        if (same(l.section, name)) r.push_back(l);
    return r;
}
int setting(const wchar_t* sec, const wchar_t* key, int standard) {
    for (const Line& l : g_lines) {
        if (!same(l.section, sec) || !same(l.key, key) || l.value.empty()) continue;
        if (same(l.value, L"on") || same(l.value, L"yes")) return 1;
        if (same(l.value, L"off") || same(l.value, L"no")) return 0;
        return int(wcstol(l.value.c_str(), nullptr, 10));
    }
    return standard;
}
