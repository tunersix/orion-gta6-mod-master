// storage.cpp: DirectStorage for mods on CNF. storage.h says how it is switched on.
//
// CNF answers the console's DirectStorage itself, with Windows' dstorage.dll behind it. Two of its rules end the game as soon as a mod with textures
// is there. Other launchers don't have these rules, so the mods don't know them:
//  - A queue that was made for files takes no request that reads from memory (exit code 3).
//  - SetStagingBufferSize is refused while any queue or file is open. The game calls it once, right after DStorageGetFactory, and gives up when it
//    fails (exit code 4). One mod that was quicker and has a queue open is enough for that.
//
// The way in: CNF fills the game's imports from a list in cnf.exe (DLL, function, address). storageOn() changes one address in that list before CNF's
// first instruction. So the game and every mod get getFactory() below, whoever asks first. The factory's table of functions leads here before the
// first one has the factory, and the queues' table before the first one has a queue. A mod that changes these tables too, or hooks the functions that
// it finds in them, lies in front of this file: what it makes of a request has happened when the request gets here.
//
// CNF's places are found by their names and by what they answer, never by an address of a certain cnf.exe. If one is different, it is left alone and
// the log says why.
#include "storage.h"
#include <intrin.h>
#include <stdint.h>
#include <string.h>

// ------------------------------------------------------------------------------------------------ the console's DirectStorage
struct Request {
    uint64_t options;  // bit 0: zlib, 1 to 4: BCPack, 5 to 20: the order of a texture's bytes, 21 and 23: physical pages, 22: the source is memory
    void* destination;
    uint64_t pageOffset;
    uint32_t destinationSize, unused;
    const void* source;  // a file object, or the bytes themselves
    uint64_t offset;
    uint32_t sourceSize, intermediateSize;
    uint64_t tag;
    const char* name;
};
static_assert(sizeof(Request) == 0x48, "the console's DSTORAGE_REQUEST");
struct QueueDesc {
    uint64_t from;  // 0: files, 1: memory
    uint16_t room;  // for so many requests
    int8_t priority;
    const char* name;
    uint64_t flags;  // 1: nothing starts before Submit
};
constexpr uint64_t kFromMemory = 1 << 22, kPacked = (1 << 21) - 1;  // bits 0 to 20: there is something to unpack or to put in order
constexpr uint16_t kLeastRoom = 128;  // the smallest queue that Windows' DirectStorage makes
constexpr HRESULT kLocked = HRESULT(0x8924001F), kBadSize = HRESULT(0x89240020);
static const GUID kUnknown = {0, 0, 0, {0xC0, 0, 0, 0, 0, 0, 0, 0x46}};

// The numbers of the functions: of every object, of the factory, of a queue, of an array of states
enum { Query = 0, Release = 2 };
enum { CreateQueue = 3, CreateStates = 5, SetBuffer = 8, CreateQueue1 = 10 };
enum { Enqueue = 3, EnqueueState = 4, Submit = 6, EnqueueEvent = 12 };  // number 5, a fence, doesn't exist in CNF: whoever calls it ends the game
enum { IsDone = 3, StateOf = 4 };

static void** tableOf(void* object) { return *static_cast<void***>(object); }
template <class R, class... A> static R call(void* object, int function, A... a) {
    return reinterpret_cast<R (*)(void*, A...)>(tableOf(object)[function])(object, a...);
}

// ------------------------------------------------------------------------------------------------ small things
static void (*g_say)(const char* fmt, ...);
static const BYTE* g_cnf;

static const IMAGE_NT_HEADERS64* headers() {
    return reinterpret_cast<const IMAGE_NT_HEADERS64*>(g_cnf + reinterpret_cast<const IMAGE_DOS_HEADER*>(g_cnf)->e_lfanew);
}
static bool isCnfCode(const void* p) {
    const IMAGE_SECTION_HEADER* s = IMAGE_FIRST_SECTION(headers());
    for (int i = 0; i < headers()->FileHeader.NumberOfSections; i++)
        if ((s[i].Characteristics & IMAGE_SCN_MEM_EXECUTE) && uintptr_t(p) - uintptr_t(g_cnf) - s[i].VirtualAddress < s[i].Misc.VirtualSize) return true;
    return false;
}
template <class F> static bool put(void** place, F* function) {
    DWORD old = 0, back = 0;
    if (!VirtualProtect(place, sizeof(void*), PAGE_READWRITE, &old)) return false;
    InterlockedExchangePointer(place, reinterpret_cast<void*>(function));
    VirtualProtect(place, sizeof(void*), old, &back);
    return true;
}
static void* moduleAt(const void* code) {  // null for the game: its image isn't one of Windows' modules
    void* m = nullptr;
    return RtlPcToFileHeader(const_cast<void*>(code), &m);
}
struct Name {
    char text[64];
};
static Name nameOf(void* module) {  // for the log: the file's name, without its folder. It is the last one that had the request in its hands: with
    Name n = {"the game's own code"};  // several mods, one of the others may have made it
    char p[MAX_PATH] = "";
    if (module && GetModuleFileNameA(static_cast<HMODULE>(module), p, MAX_PATH)) {
        const char* last = strrchr(p, '\\');
        strncpy_s(n.text, last ? last + 1 : p, _TRUNCATE);
    }
    return n;
}

// ------------------------------------------------------------------------------------------------ requests that read from memory
static void (*g_enqueue)(void* queue, const Request* r);  // CNF's own functions
static void (*g_enqueueState)(void* queue, void* states, uint32_t number);
static void (*g_enqueueEvent)(void* queue, HANDLE event);
static void (*g_submit)(void* queue);
static void* volatile g_memoryQueues[256];                // queues that were made for memory. The game has some: they stay entirely CNF's
static volatile LONG g_memoryQueuesEnd;

static bool takesMemory(void* queue) {
    for (LONG i = 0; i < g_memoryQueuesEnd; i++)
        if (g_memoryQueues[i] == queue) return true;
    return false;
}
static __declspec(noinline) bool copy(void* to, const void* from, size_t bytes) {
    __try {
        memcpy(to, from, bytes);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}
static __declspec(noinline) bool canRead(const void* from, size_t bytes) {  // one look into every page
    const volatile BYTE* p = static_cast<const volatile BYTE*>(from);
    __try {
        for (size_t at = 0; at < bytes; at += 0x1000) (void)p[at];
        (void)p[bytes - 1];
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

// Packed data: CNF can unpack it from memory too, but only in a queue that was made for memory. This is one. The request goes in as it is and is
// waited for, so its bytes are there before anything in the game's own queue says so. What CNF refuses, it refuses here too.
static void *g_factory, *g_ownQueue, *g_ownState;
typedef HRESULT (*MakeQueue)(void* factory, const QueueDesc* d, const GUID* id, void** out);
static MakeQueue g_createQueue, g_createQueue1;  // CNF's own functions

static HRESULT ownQueue() {
    const QueueDesc d = {1, kLeastRoom, 0, "cnf-starter", 1};
    HRESULT hr = g_ownState ? S_OK : call<HRESULT>(g_factory, CreateStates, 1u, d.name, &kUnknown, &g_ownState);
    if (hr >= 0 && !g_ownQueue) hr = g_createQueue1(g_factory, &d, &kUnknown, &g_ownQueue);
    return hr;
}
static HRESULT unpack(const Request* r) {  // one at a time, g_waitLock is held
    HRESULT hr = ownQueue();
    if (hr >= 0) {
        g_enqueue(g_ownQueue, r);
        g_enqueueState(g_ownQueue, g_ownState, 0);
        g_submit(g_ownQueue);
        const ULONGLONG start = GetTickCount64();
        ULONGLONG again = 20;
        for (bool told = false; !call<BYTE>(g_ownState, IsDone, 0u);) {  // CNF sets it back to "pending" in g_enqueueState already
            const ULONGLONG ms = GetTickCount64() - start;
            if (ms > 10000 && !told) told = true, g_say("storage: CNF has been unpacking %u bytes from memory for 10 s. The starter goes on waiting", r->sourceSize);
            if (ms > again) again *= 2, g_submit(g_ownQueue);  // Windows' DirectStorage sometimes oversleeps a Submit for 5 s. Another one wakes it
            Sleep(ms < 20 ? 0 : 1);
        }
        hr = call<HRESULT>(g_ownState, StateOf, 0u);
    }
    return hr;
}

static void* volatile g_known[16];  // the modules that had their line in the log
static volatile LONG64 g_requests, g_bytes;

static bool isNew(void* module) {
    if (!module) module = &g_factory;  // the game. Null means a free place here
    for (auto& k : g_known) {
        void* was = InterlockedCompareExchangePointer(&k, module, nullptr);
        if (!was) return true;
        if (was == module) return false;
    }
    return false;
}

// Windows' DirectStorage ends the program when a request has no address or no size, or two sizes although nothing is packed (C0000409, and a box that
// talks of a "stack-based buffer"). Nothing like that may get there through the starter: it goes back to CNF's queue, which has a clear answer of its
// own. Whatever else can be wrong with a request (too big, broken) has an error code there.
static bool canBeRight(const Request* r) {
    if (r->options & ~(kFromMemory | kPacked)) return false;  // physical pages, or bits that mean nothing: CNF takes neither
    if (!(r->options & kPacked)) return r->sourceSize == r->destinationSize;
    return r->destination && r->destinationSize && r->sourceSize && canRead(r->source, r->sourceSize);  // nobody would catch it in the threads that unpack
}
static void carryOut(void* queue, const Request* r, void* mod) {
    const bool packed = (r->options & kPacked) != 0;
    HRESULT hr = E_INVALIDARG;
    if (canBeRight(r)) hr = packed ? unpack(r) : copy(r->destination, r->source, r->sourceSize) ? S_OK : E_POINTER;
    if (hr < 0) {
        g_say("storage: a request from memory that came through %s can't be carried out (%08lX; options %llX, %u bytes that become %u). CNF decides now: normally it ends the game (exit code 3)",
              nameOf(mod).text, hr, r->options, r->sourceSize, r->destinationSize);
        return g_enqueue(queue, r);
    }
    const LONG64 n = InterlockedIncrement64(&g_requests), bytes = InterlockedAdd64(&g_bytes, r->destinationSize);
    if (n == 1000 || n == 10000 || n == 100000) g_say("storage: %lld requests from memory carried out so far, %lld MB", n, bytes >> 20);
}

// A mod made such a request out of one of the game's. It waits here until the game puts something behind it that tells when the data has arrived (a
// state or an event), or until Submit. It can't be carried out earlier: the game makes its requests first and only then gets the memory for a part
// of them, in one go, right before that state and Submit. Memory that it gives back and takes again is emptied in between.
struct Waiting {
    Waiting* volatile next;
    void *queue, *mod;
    Request r;
};
static SRWLOCK g_waitLock = SRWLOCK_INIT;
static Waiting* volatile g_waiting;  // in the order in which they came. One that is being carried out is still in here
static Waiting* volatile* g_waitingEnd = &g_waiting;

static __declspec(noinline) void fromMemory(void* queue, const Request* r, const void* from) {
    void* mod = moduleAt(from);
    if (isNew(mod))
        g_say("storage: data from memory comes through %s (the first time: %u bytes%s). CNF takes that from files only, so the starter does it", nameOf(mod).text, r->destinationSize,
              r->options & kPacked ? ", packed" : "");
    auto* w = static_cast<Waiting*>(HeapAlloc(GetProcessHeap(), 0, sizeof(Waiting)));
    if (!w) return g_enqueue(queue, r);  // no memory left at all: CNF's own answer
    w->next = nullptr, w->queue = queue, w->mod = mod, w->r = *r;
    AcquireSRWLockExclusive(&g_waitLock);
    *g_waitingEnd = w, g_waitingEnd = &w->next;
    ReleaseSRWLockExclusive(&g_waitLock);
}
static __declspec(noinline) void endWaiting(void* queue, bool closed) {  // whoever comes meanwhile waits at the lock until the data is there
    AcquireSRWLockExclusive(&g_waitLock);
    for (Waiting* volatile* at = &g_waiting; Waiting* w = *at;) {
        if (w->queue != queue) {
            at = &w->next;
            continue;
        }
        if (!closed) carryOut(queue, &w->r, w->mod);
        if (!w->next) g_waitingEnd = at;
        *at = w->next;
        HeapFree(GetProcessHeap(), 0, w);
    }
    ReleaseSRWLockExclusive(&g_waitLock);
}
// In place of CNF's functions. For the game's own requests one look is all
static void enqueue(void* queue, const Request* r) {
    if ((r->options & kFromMemory) && !takesMemory(queue)) return fromMemory(queue, r, _ReturnAddress());
    g_enqueue(queue, r);
}
static void enqueueState(void* queue, void* states, uint32_t number) {
    if (g_waiting) endWaiting(queue, false);
    g_enqueueState(queue, states, number);
}
static void enqueueEvent(void* queue, HANDLE event) {
    if (g_waiting) endWaiting(queue, false);
    g_enqueueEvent(queue, event);
}
static void submit(void* queue) {
    if (g_waiting) endWaiting(queue, false);
    g_submit(queue);
}

// ------------------------------------------------------------------------------------------------ the factory
static SRWLOCK g_lock = SRWLOCK_INIT;

static void queueIsMade(void* queue, bool memory) {  // nobody has it yet
    endWaiting(queue, true);  // what an earlier one at the same address never submitted is gone, as with CNF
    AcquireSRWLockExclusive(&g_lock);
    LONG free = g_memoryQueuesEnd;
    for (LONG i = 0; i < g_memoryQueuesEnd; i++) {
        if (g_memoryQueues[i] == queue) g_memoryQueues[i] = nullptr;  // an earlier one had the same address
        if (!g_memoryQueues[i]) free = i;
    }
    if (memory && free < LONG(ARRAYSIZE(g_memoryQueues))) {
        g_memoryQueues[free] = queue;
        if (free == g_memoryQueuesEnd) InterlockedIncrement(&g_memoryQueuesEnd);
    }
    void** q = tableOf(queue);
    static bool looked;
    if (!looked) {  // CNF has one table for all its queues
        looked = true;
        g_enqueue = reinterpret_cast<decltype(g_enqueue)>(q[Enqueue]), g_enqueueState = reinterpret_cast<decltype(g_enqueueState)>(q[EnqueueState]);
        g_enqueueEvent = reinterpret_cast<decltype(g_enqueueEvent)>(q[EnqueueEvent]), g_submit = reinterpret_cast<decltype(g_submit)>(q[Submit]);
        if (!isCnfCode(q[Enqueue]) || !isCnfCode(q[EnqueueState]) || !isCnfCode(q[EnqueueEvent]) || !isCnfCode(q[Submit]) || !put(&q[EnqueueState], &enqueueState) ||
            !put(&q[EnqueueEvent], &enqueueEvent) || !put(&q[Submit], &submit) || !put(&q[Enqueue], &enqueue))  // the requests last: without them the others do nothing
            g_say("storage: CNF's queues look different from what is expected and stay as they are. A mod that hands over data from memory ends the game (exit code 3)");
    }
    ReleaseSRWLockExclusive(&g_lock);
}
static HRESULT makeQueue(MakeQueue cnf, void* factory, const QueueDesc* d, const GUID* id, void** out, const void* from) {
    if (!d || !out) return cnf(factory, d, id ? id : &kUnknown, out);
    // Mods make a queue only to find its table of functions. They ask without an id, with the factory's id, or with room for 16 requests. Other
    // launchers don't mind.
    const GUID* real = id ? id : &kUnknown;
    HRESULT hr = cnf(factory, d, real, out);
    void* same = nullptr;
    if (hr == E_NOINTERFACE && call<HRESULT>(factory, Query, id, &same) >= 0 && same) {
        call<ULONG>(same, Release);
        hr = cnf(factory, d, real = &kUnknown, out);
    }
    QueueDesc bigger = *d;
    if (hr < 0 && d->room < kLeastRoom) {
        bigger.room = kLeastRoom;
        hr = cnf(factory, &bigger, real, out);
    }
    if (hr < 0 || !*out) return hr;
    if (real != id || bigger.room != d->room)
        g_say("storage: a mod asked for a queue in a way that CNF doesn't take (through %s, %s, room for %u requests). It got one", nameOf(moduleAt(from)).text,
              !id ? "without an id" : real != id ? "with the factory's id" : "with the right id", d->room);
    queueIsMade(*out, d->from == 1);
    return hr;
}
static HRESULT createQueue(void* factory, const QueueDesc* d, const GUID* id, void** out) { return makeQueue(g_createQueue, factory, d, id, out, _ReturnAddress()); }
static HRESULT createQueue1(void* factory, const QueueDesc* d, const GUID* id, void** out) { return makeQueue(g_createQueue1, factory, d, id, out, _ReturnAddress()); }

// CNF looks at the size and at what is open, and does nothing else: its buffer always has 128 MB, more than can be asked for here. So "yes" is true,
// whatever is open. The game asks before it opens anything itself: when it is refused, a mod was quicker.
static HRESULT (*g_setBuffer)(void* factory, uint32_t bytes);
static HRESULT setBuffer(void* factory, uint32_t bytes) {
    const HRESULT hr = g_setBuffer(factory, bytes);
    if (hr != kLocked) return hr;
    g_say("storage: a queue or a file was open already when the size of DirectStorage's buffer was set (%u MB). CNF refuses that and the game ends (exit code 4). Now it's a yes: the buffer is big enough",
          bytes >> 20);
    return S_OK;
}

static const char* changeFactory(void* factory) {  // null, or why it stays as it is
    void** f = tableOf(factory);
    if (!isCnfCode(f[CreateQueue]) || !isCnfCode(f[CreateStates]) || !isCnfCode(f[SetBuffer]) || !isCnfCode(f[CreateQueue1])) return "its functions aren't where they should be";
    if (call<HRESULT>(factory, SetBuffer, 1u) != kBadSize) return "it takes a buffer of 1 byte";  // a question without an effect, its answer is known
    g_factory = factory;
    g_createQueue = reinterpret_cast<MakeQueue>(f[CreateQueue]), g_createQueue1 = reinterpret_cast<MakeQueue>(f[CreateQueue1]);
    g_setBuffer = reinterpret_cast<decltype(g_setBuffer)>(f[SetBuffer]);
    return put(&f[CreateQueue], &createQueue) && put(&f[CreateQueue1], &createQueue1) && put(&f[SetBuffer], &setBuffer) ? nullptr : "its table can't be changed";
}
static HRESULT (*g_getFactory)(const GUID* id, void** out);  // CNF's DStorageGetFactory
static volatile bool g_ready;
static HRESULT getFactory(const GUID* id, void** out) {
    const HRESULT hr = g_getFactory(id, out);
    if (g_ready || hr < 0 || !out || !*out) return hr;
    AcquireSRWLockExclusive(&g_lock);  // whoever comes second waits here until the first one is through
    if (!g_ready) {
        const char* why = changeFactory(*out);
        if (why) g_say("storage: CNF's DirectStorage looks different from what is expected (%s) and stays as it is. A mod with textures may end the game (exit code 3 or 4)", why);
        else g_say("storage: DirectStorage has started. Mods may hand over data from memory and have queues of their own");
        g_ready = true;
    }
    ReleaseSRWLockExclusive(&g_lock);
    return hr;
}

// ------------------------------------------------------------------------------------------------ CNF's list
struct Listed {  // a function that the game gets from cnf.exe instead of from a DLL
    const char* dll;
    size_t dllLength;
    const char* name;
    size_t nameLength;
    void* function;
};
static const char kDll[] = "XCRDAPI.dll", kName[] = "DStorageGetFactory";

static int findListed(Listed*& found) {  // how many there are: it has to be one
    const IMAGE_SECTION_HEADER* s = IMAGE_FIRST_SECTION(headers());
    const uintptr_t size = headers()->OptionalHeader.SizeOfImage;
    const auto inside = [&](const char* p) { return uintptr_t(p) - uintptr_t(g_cnf) < size - 64; };
    int n = 0;
    for (int i = 0; i < headers()->FileHeader.NumberOfSections; i++) {
        if (!(s[i].Characteristics & IMAGE_SCN_MEM_WRITE)) continue;  // it holds addresses that Windows filled in, and CNF keeps it with its variables
        const size_t bytes = s[i].Misc.VirtualSize < s[i].SizeOfRawData ? s[i].Misc.VirtualSize : s[i].SizeOfRawData;
        for (size_t at = 0; at + sizeof(Listed) <= bytes; at += sizeof(void*)) {
            auto* l = reinterpret_cast<Listed*>(const_cast<BYTE*>(g_cnf) + s[i].VirtualAddress + at);
            if (l->dllLength != sizeof kDll - 1 || l->nameLength != sizeof kName - 1 || !inside(l->dll) || !inside(l->name)) continue;
            if (!_strnicmp(l->dll, kDll, sizeof kDll - 1) && !memcmp(l->name, kName, sizeof kName - 1)) found = l, n++;
        }
    }
    return n;
}
const char* storageOn(HMODULE cnf, void (*say)(const char* fmt, ...)) {
    g_say = say, g_cnf = reinterpret_cast<const BYTE*>(cnf);
    Listed* l = nullptr;
    __try {
        if (findListed(l) != 1) return "this cnf.exe has no list with DirectStorage in it, or more than one";
        if (!isCnfCode(l->function)) return "something else has already taken the place of CNF's DirectStorage";
        g_getFactory = reinterpret_cast<decltype(g_getFactory)>(l->function);
        return put(&l->function, &getFactory) ? nullptr : "CNF's list can't be changed";
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return "cnf.exe can't be read";
    }
}
