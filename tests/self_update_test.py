# Orion's own update, from the release file to the window that opens again: made-up folders, and a pretend GitHub on this PC.
# py -3 -I tests\self_update_test.py      (nothing of your own is read or changed, nothing goes to the internet)
# The release job runs it too, on Linux: there only what works without Windows is checked.
import atexit, ctypes, hashlib, importlib.util, io, json, os, re, shutil, ssl, subprocess, sys, tempfile, threading, time, traceback, types, zipfile


def alone():
    """Starts this test once more, on a Windows desktop of its own: none of its windows shows on yours, and none of Orion's there gets in its way."""
    class Startup(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("a", ctypes.c_wchar_p), ("desktop", ctypes.c_wchar_p), ("b", ctypes.c_wchar_p), ("c", ctypes.c_uint * 7),
                    ("flags", ctypes.c_uint), ("d", ctypes.c_uint), ("e", ctypes.c_void_p), ("std", ctypes.c_void_p * 3)]
    P, u, k = ctypes.c_void_p, ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    u.CreateDesktopW.restype = k.GetStdHandle.restype = P
    name, line = "OrionTest%d" % os.getpid(), ctypes.create_unicode_buffer(subprocess.list2cmdline([sys.executable, "-I", "-B", os.path.abspath(__file__), "--alone"]))
    desk, started, code = P(u.CreateDesktopW(ctypes.c_wchar_p(name), None, None, 0, 0x10000000, None)), (P * 3)(), ctypes.c_uint(1)
    s = Startup(desktop="winsta0\\" + name, flags=0x100)   # STARTF_USESTDHANDLES
    s.size = ctypes.sizeof(s)
    for i in range(3):
        s.std[i] = k.GetStdHandle(ctypes.c_uint(-10 - i & 0xFFFFFFFF))
        k.SetHandleInformation(P(s.std[i]), 1, 1)
    if not desk or not k.CreateProcessW(None, line, None, None, 1, 0, None, None, ctypes.byref(s), started):
        sys.exit("This test needs a desktop of its own, and Windows doesn't give it one.")
    k.WaitForSingleObject(P(started[0]), -1)
    k.GetExitCodeProcess(P(started[0]), ctypes.byref(code))
    sys.exit(code.value)


if os.name == "nt" and "--alone" not in sys.argv:
    alone()
TESTS = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(TESTS)
ROOT = tempfile.mkdtemp(prefix="orionSU")
WIN = os.name == "nt"
sys.dont_write_bytecode = True
sys.stdout.reconfigure(errors="replace")
sys.path[:0] = [TESTS, TOP]
from fake_github import GitHub, only_here
for k in ("ORION_HOME", "GITHUB_TOKEN", "VIRUSTOTAL_API_KEY", "MALWAREBAZAAR_AUTH_KEY"):
    os.environ.pop(k, None)
n = bad = 0


def ok(what, good, info=""):
    global n, bad
    n, bad = n + 1, bad + (not good)
    print("ok  " if good else "FAIL", what, "" if good else "-> " + str(info)[:900], flush=True)


def w(p, b="x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b if isinstance(b, bytes) else b.encode())


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def tree(d):
    """{name with /: bytes} of a folder (without the update's lock file: Windows doesn't let it be read while it's in use)"""
    return {os.path.relpath(os.path.join(a, f), d).replace(os.sep, "/"): rd(os.path.join(a, f)) for a, _, fs in os.walk(d) for f in fs if f != "lock"}


def gone(d):
    for a, _, fs in os.walk(d):
        for f in fs:
            if not os.path.islink(os.path.join(a, f)):
                os.chmod(os.path.join(a, f), 0o600)   # (git's files are read-only)
    shutil.rmtree(d, ignore_errors=True)


atexit.register(gone, ROOT)
sha = lambda b: hashlib.sha256(b).hexdigest()

# ---------------------------------------------------------------- the files of this Orion
# Never anything of your own, also when this runs in the folder Orion is used from.
# The CNF mod starter isn't part of Orion's zip either.
OWN = {"starter", "state", "reports", "backups", "mod-backups", "downloads", "car-builds", "tools", "lib", "build", "tracked.json", "config.json", "orion-files.json"}
ORION = {}
for a, ds, fs in os.walk(TOP):
    ds[:] = [d for d in ds if d not in ("__pycache__", ".git", ".venv", "venv", ".vscode", ".idea") and not (a == TOP and d in OWN)]
    for f in fs:
        if not (a == TOP and f in OWN) and not f.endswith((".pyc", ".log", ".tmp", ".part", ".bak", ".off", ".zip")):
            ORION[os.path.relpath(os.path.join(a, f), TOP).replace(os.sep, "/")] = rd(os.path.join(a, f))
wrong = []
for f, b in ORION.items():
    if f.endswith((".py", ".pyw")):
        try:
            compile(b, f, "exec")
        except (SyntaxError, ValueError) as e:
            wrong.append("%s: %s" % (f, e))
ok("every program file compiles", not wrong, wrong)

# ---------------------------------------------------------------- the release file
ENV = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid",
           GIT_AUTHOR_DATE="2027-01-01T12:00:01Z", GIT_COMMITTER_DATE="2027-01-01T12:00:01Z", GIT_TERMINAL_PROMPT="0")


def git(d, *args, **env):
    r = subprocess.run(["git", "-C", d, "-c", "commit.gpgsign=false", "-c", "protocol.file.allow=always", "-c", "core.fsync=none", "-c", "gc.auto=0", *args],
                       capture_output=True, env=dict(ENV, **env))
    if r.returncode:
        raise SystemExit("git %s: %s" % (args, r.stderr.decode("utf-8", "replace")))
    return r.stdout.decode("utf-8", "replace").strip()


def numbered(files, version):
    """These files as another version of Orion."""
    new = dict(files)
    new["gta6tools.py"] = re.sub(rb'(?m)^VERSION = "[^"]*"', b'VERSION = "%s"' % version.encode(), files["gta6tools.py"])
    new["CHANGELOG.md"] = re.sub(rb"(?m)^## ", b"## %s (2027-01-02)\n\n- A made-up version.\n\n## " % version.encode(), files["CHANGELOG.md"], count=1)
    new["docs/releases/v%s.md" % version] = b"A made-up version."
    return new


def commit(d, files, what, tag=None):
    """The folder is exactly these files, committed."""
    for f in tree(d):
        if not f.startswith(".git/"):
            os.remove(os.path.join(d, f))
    for f, b in files.items():
        w(os.path.join(d, f), b)
    git(d, "add", "-A")
    git(d, "commit", "-q", "--allow-empty", "-m", what)
    if tag:
        git(d, "tag", tag)
    return git(d, "rev-parse", "HEAD")


def release(d, *args, **env):
    """The release script of that clone. -> (ok, what it said, the zip's path)"""
    out = os.path.join(d, "build")
    shutil.rmtree(out, ignore_errors=True)
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(d, "release", "make_release.py"), *args], capture_output=True, text=True, env=dict(ENV, **env))
    zips = [os.path.join(out, f) for f in (os.listdir(out) if os.path.isdir(out) else ())]
    return r.returncode == 0, r.stdout + r.stderr, zips[0] if len(zips) == 1 else zips


SRC = os.path.join(ROOT, "src")
os.makedirs(SRC)
git(SRC, "init", "-q")
git(SRC, "config", "core.autocrlf", "true")   # (as Git for Windows sets it)
V1, V2 = "9.0.1", "9.0.2"
c1 = commit(SRC, numbered(ORION, V1), "one", "v" + V1)
good, said, z1 = release(SRC, "v" + V1)
ok("a release is made from a tag", good and os.path.basename(str(z1)) == "Orion-%s.zip" % V1, said)
if not good:
    sys.exit("Without a release file there's nothing else to check.")
ok("it says the size and the checksum", good and sha(rd(z1)) in said and str(os.path.getsize(z1)) in said and c1 in said, said)
b1 = rd(z1)
with zipfile.ZipFile(io.BytesIO(b1)) as z:
    infos, Z1 = z.infolist(), {i.filename: z.read(i) for i in z.infolist()}
T1 = "Orion-%s/" % V1
listed = json.loads(Z1[T1 + "orion-files.json"])
ok("everything is under Orion-<version>/", all(x.startswith(T1) for x in Z1), list(Z1)[:5])
OUT = re.compile(r"starter/|docs/releases/cnf-starter-")   # (the CNF mod starter has releases of its own: .gitattributes keeps its files out)
whole = git(SRC, "-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", "HEAD").split("\n")
ok("every committed file is in it but the CNF mod starter's, and only the list is new", sorted(x[len(T1):] for x in Z1) == sorted([x for x in whole if not OUT.match(x)] + ["orion-files.json"]))
ok("the list has every other file, with the checksum of its bytes in the zip",
   listed == {"version": V1, "files": {x[len(T1):]: sha(b) for x, b in Z1.items() if x != T1 + "orion-files.json"}})
ends = {x[len(T1):]: (b.count(b"\r\n"), b.count(b"\n"), b.count(b"\r")) for x, b in Z1.items() if b"\0" not in b}
ok("the .cmd files have CRLF, all other text has LF", len([x for x in ends if x.endswith(".cmd")]) > 9 and
   all((a == b == c and b) if x.endswith(".cmd") else not c for x, (a, b, c) in ends.items()), [x for x, e in ends.items() if e[2] and not x.endswith(".cmd")])
ok("no link or program flag in it", all(i.external_attr >> 16 == 0o100644 and not i.is_dir() for i in infos))

# the same commit on another PC: other line-ending settings, another time zone, a shallow clone with a detached HEAD as the release job has it
CI = os.path.join(ROOT, "ci")
os.makedirs(CI)
git(CI, "init", "-q")
git(CI, "config", "core.autocrlf", "false")
git(CI, "fetch", "-q", "--no-tags", "--depth=1", "file://" + ("/" if WIN else "") + SRC.replace(os.sep, "/"), "+%s:refs/tags/v%s" % (c1, V1))
git(CI, "checkout", "-q", "--force", "refs/tags/v" + V1)
time.sleep(1.1)
good, said, z = release(CI, "v" + V1, TZ="Asia/Tokyo")
ok("the same commit gives the same bytes there", good and git(CI, "rev-list", "--count", "HEAD") == "1" and rd(z) == b1, said)
good, said, z = release(SRC, c1[:12])
ok("and by its commit, and again", good and rd(z) == b1 and release(SRC)[0] and rd(z1) == b1, said)

# what it refuses
w(os.path.join(SRC, "README.md"), "changed")
good, said, z = release(SRC)
ok("a changed file that isn't committed: refused", not good and not z and "README.md" in said, said)
git(SRC, "checkout", "-q", "--", "README.md")
w(os.path.join(SRC, "forgotten.py"), "x = 1")
good, said, z = release(SRC)
ok("a new file that was forgotten: refused", not good and not z and "forgotten.py" in said, said)
os.remove(os.path.join(SRC, "forgotten.py"))
two = numbered(ORION, V1)
for what, files, name, word in (
        ("a tag that isn't VERSION", two, "v9.9.9", "has to be v" + V1),
        ("no text for the release", {k: b for k, b in two.items() if k != "docs/releases/v%s.md" % V1}, None, "docs/releases/v%s.md" % V1),
        ("a CHANGELOG that begins with another version", dict(two, **{"CHANGELOG.md": ORION["CHANGELOG.md"]}), None, "CHANGELOG.md"),
        ("a copy that can't update itself", dict(two, **{"self_update.py": re.sub(rb"(?m)^ENABLED = True", b"ENABLED = False", two.get("self_update.py", b""))}), None, "ENABLED"),
        ("a list that was committed", dict(two, **{"orion-files.json": b"{}"}), None, "orion-files.json")):
    commit(SRC, files, what, name)
    good, said, z = release(SRC, *([name] if name else []))
    ok(what + ": refused", not good and not z and word in said, said)
good, said, z = release(SRC, "v" + V1)
ok("a tag that isn't checked out: refused", not good and not z and "checkout" in said, said)
commit(SRC, two, "a link next")
git(SRC, "update-index", "--add", "--cacheinfo", "120000,%s,docs/link" % git(SRC, "hash-object", "-w", "LICENSE"))
git(SRC, "commit", "-q", "-m", "a link")
git(SRC, "checkout", "-q", "--force", "HEAD")
good, said, z = release(SRC)
ok("a link in the commit: refused", not good and not z and "docs/link" in said, said)

# ---------------------------------------------------------------- small versions of Orion with the real self_update.py in them
def module(name, path):
    m = importlib.util.module_from_spec(importlib.util.spec_from_file_location(name, path))
    m.__spec__.loader.exec_module(m)
    return m


PACK = module("make_release", os.path.join(TOP, "release", "make_release.py")).pack
WINDOW = """import os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import self_update as U


def note(s):
    with open(os.environ["ORION_TEST"] + "/notes.txt", "a", encoding="utf-8") as f:
        f.write(s + "\\n")


U._box = lambda text: note("box " + text)
U.at_start()
import gta6tools as T
if "--check" in sys.argv:
    print("Orion %s starts" % T.VERSION)
    sys.exit()
#HERE
U.opened()
note("window %s %s" % (T.VERSION, " ".join(sys.argv[1:])))
"""
A, B, C = "9.0.1", "9.0.2", "9.0.3"


def small(v, **more):   # (gta6tools.py has another size in each: Python tells its compiled copies apart by size and second, and this test is quick)
    f = {"self_update.py": ORION["self_update.py"], "gta6tools.py": 'VERSION = "%s"\n%s\n' % (v, "#" * int(v[-1])), "app/Orion.pyw": WINDOW, "app/index.html": "the page of " + v,
         "requirements.txt": "# a remark in %s\npywebview==6.2.1\n" % v, "README.md": "the same in all\n", "Start Orion.cmd": "rem %s\r\n" % v, "docs/only-%s.md" % v: v}
    return {k: b if isinstance(b, bytes) else b.encode() for k, b in dict(f, **more).items() if b is not None}


def package(v, **more):
    return PACK(small(v, **more), v, "0" * 40, 1798761600)


U0 = module("self_update", os.path.join(TOP, "self_update.py"))
ZIP = {v: package(v) for v in (A, B, C)}
WHOLE = {v: U0.read_package(ZIP[v], v) for v in ZIP}   # {version: {name: bytes}}, the list included
THEIRS = {"tracked.json": b'{"paths": {}, "mods": [{"name": "Mine"}]}', "config.json": b"{}", "state/settings.json": b'{"min_testers": 5}', "state/updates.json": b"{}",
          "state/toggles/history.log": b"on", "reports/updates.html": b"r", "backups/achievements/a.txt": b"a", "mod-backups/installed/X/x.asi": b"MZ", "downloads/mod.zip": b"PK",
          "tools/vicerpf.exe": b"MZ", "lib/mine.py": b"x = 1", "my notes.txt": b"n", "app/mine.png": b"p", "docs/mine.md": b"m"}
LEAKS, OFF, BOXES = [], [], []


def home(name, v=A, files=None):
    """A small Orion as a person has it: the release unpacked, and things of their own in the same folder."""
    d = os.path.join(ROOT, "homes", name)
    for f, b in dict(files or WHOLE[v], **THEIRS).items():
        w(os.path.join(d, f), b)
    return d


def engine(d, known={}):
    """That folder's self_update.py, as its window has it. Only the message box and the waiting times are this test's, and it doesn't wait for the drive."""
    u, b = types.ModuleType("self_update"), rd(os.path.join(d, "self_update.py"))
    u.__file__ = os.path.join(d, "self_update.py")
    exec(known.setdefault(b, compile(b, "self_update.py", "exec")), u.__dict__)
    u._box, u.WAIT_OPEN, u.WAIT_END, u.os = BOXES.append, 20, 5, Over(os, fsync=lambda fd: None)
    return u


def which(d, changed=(), real=False):
    """The version whose files are in that folder, all of them and nothing else, when the person's things are as they were; otherwise what's wrong.
    real: a whole Orion ran there, and it keeps more in its own folders."""
    now = {f: b for f, b in tree(d).items() if not f.startswith("state/self-update/") and f != "state/app.log" and "__pycache__/" not in f and
           not (real and f not in THEIRS and f.split("/")[0] in OWN - {"orion-files.json"})}
    theirs = {f: now.pop(f, None) for f in THEIRS}
    if theirs != THEIRS:
        return "changed things of the person: %s" % [f for f in THEIRS if theirs[f] != THEIRS[f]]
    off = {v: sorted(f for f in set(now) | set(t) if now.get(f) != t.get(f)) for v, t in WHOLE.items()}
    return next((v for v, o in off.items() if o == sorted(changed)), "not one whole version, what is off: %s" % off)


def left(u):
    """What a job leaves only as long as it isn't done."""
    return [x for x in ("ready.json", "new", "try", "swap.json", "opened") if os.path.exists(u._here(x))]


class Over:
    """A module with some names replaced."""
    def __init__(self, real, **new):
        self.__dict__.update(new, _real=real)

    def __getattr__(self, name):
        return getattr(self._real, name)


hub = GitHub(U0.REPO)
only_here(hub.port, LEAKS, OFF)
asks = lambda fn: (len(hub.asked), fn(), len(hub.asked))[::2]
asked = lambda fn: (lambda r: r[1] - r[0])(asks(fn))

# ---- names: what may be in a release, and what is the person's (.gitignore)
ok("every file of this Orion may be in a release", all(U0.program_file(f) for f in ORION), [f for f in ORION if not U0.program_file(f)])
mine = [x.strip() for x in ORION[".gitignore"].decode().splitlines() if x.strip() and not x.startswith("#")]
made = [x + "a.py" if x.endswith("/") else x.replace("*", "a").replace("[cod]", y) for x in mine for y in ("cod" if "[cod]" in x else "c")]
ok("nothing that .gitignore names may be", len(made) > 25 and not [x for x in made + ["app/" + x for x in made] + [x.upper() for x in made] if U0.program_file(x)],
   [x for x in made + ["app/" + x for x in made] + [x.upper() for x in made] if U0.program_file(x)])
ok("the only thing it takes from the environment is ORION_HOME, and of the settings only its own switch",
   set(re.findall(r"""environ(?:\.get\(|\[)["'](\w+)""", ORION["self_update.py"].decode())) == {"ORION_HOME"} and ORION["self_update.py"].count(b"settings.json") == 1)

# ---------------------------------------------------------------- what GitHub says
d = home("look")
U = engine(d)
s = U.status()
ok("before the first look", (s["version"], s["kind"], s["on"], s["new"], s["latest"], s["last"], s["back"], s["busy"], s["msg"], s["error"]) ==
   (A, "zip", True, False, None, None, None, False, None, None), s)
os.environ["GITHUB_TOKEN"] = "secret-token"
hub.release(B, ZIP[B], notes="# New\n<b>x</b>")
s = U.look()
ok("a newer version", s["new"] and not s["error"] and abs(s["last"] - time.time()) < 9 and s["latest"] ==
   {"version": B, "notes": "# New\n<b>x</b>", "url": "https://github.com/%s/releases/tag/v%s" % (U.REPO, B), "date": "2027-01-02T02:28:04Z", "size": len(ZIP[B])}, s)
host, path, sent = hub.asked[-1]
ok("what GitHub gets: one question, the name Orion, and no token", len(hub.asked) == 1 and (host, path) == ("api.github.com", "/repos/%s/releases/latest" % U.REPO) and
   sent["User-Agent"] == "Orion" and set(sent) <= {"Host", "User-Agent", "Accept", "Accept-Encoding", "Connection"} and "secret" not in str(sent), hub.asked)
os.environ.pop("GITHUB_TOKEN")

now = [time.time()]
U.time = Over(time, time=lambda: now[0])
U.look(True)
a = [asked(U.look)]
for more in (6 * 3600 - 60, 120):
    now[0] += more
    a.append(asked(U.look))
ok("asked again after 6 hours, not before", a == [0, 0, 1], a)
now[0] -= 86400
ok("a clock that was set back doesn't stop it", asked(U.look) == 1)
OFF.append(1)
now[0] += 7 * 3600
s = U.look()
ok("no network: said in words, and what was known stays", "can't be reached" in (s["error"] or "") and s["new"] and s["latest"]["version"] == B, s)
now[0] += 590
a = [asked(U.look)]
OFF.clear()
now[0] += 20
a.append(asked(U.look))
ok("after a look that failed it tries again in 10 minutes", a == [0, 1] and U.status()["error"] is None, a)
w(os.path.join(d, "state", "settings.json"), '{"self_update": false}')
now[0] += 7 * 3600
ok("switched off: it only asks when told to", asked(U.look) == 0 and not U.status()["on"] and asked(lambda: U.look(True)) == 1)
w(os.path.join(d, "state", "settings.json"), THEIRS["state/settings.json"])

for what, v, change in (("the same version", A, {}), ("an older one", "9.0.0", {}), ("10 is more than 9", "9.0.10", None), ("a draft", C, {"draft": True}), ("a prerelease", C, {"prerelease": True}),
                        ("a tag that isn't a version", C, {"tag_name": "nightly"}), ("a tag with something behind it", C, {"tag_name": "v9.0.3-beta"})):
    U = engine(home("look-" + re.sub(r"\W", "", what)))
    hub.release(v, ZIP[B], **(change or {}))
    s = U.look(True)
    ok(what + (": offered" if change is None else ": not offered"), s["new"] == (change is None) and not s["error"] and (change is None or not U.install()["ok"]), s)

U = engine(d)
hub.release(B, ZIP[B])
U.look(True)
r = U.skip(B)
s = U.look(True)
ok("skipped: not offered any more, but known", r["ok"] and not s["new"] and s["skipped"] == B and s["latest"]["version"] == B, s)
hub.release(C, ZIP[C])
ok("the version after it is offered", U.look(True)["new"] and U.status()["latest"]["version"] == C)
hub.release(B, ZIP[B])
U.look(True)
ok("a skip can be taken back", U.skip("")["ok"] and U.status()["new"] and U.status()["skipped"] is None, U.status())

U = engine(home("limit"))
hub.limit = True
s = U.look(True)
ok("GitHub's hourly limit: the release page tells the number", s["new"] and not s["error"] and (s["latest"]["version"], s["latest"]["notes"], s["latest"]["size"]) == (B, "", None), s)
r = U.install()
ok("but without a checksum nothing is downloaded", not r["ok"] and "an hour" in r["msg"] and hub.asked[-1][0] == "api.github.com", r)
hub.limit = "all"
s = U.look(True)
ok("when that page says no too: in words", "questions an hour" in (s["error"] or ""), s["error"])
hub.normal()
hub.html = "<html>Please log in to the hotel's network</html>"
s = U.look(True)
ok("a page instead of an answer: in words", s["error"] and not re.search(r"Expecting value|char \d|object has no|Error\b", s["error"]), s["error"])
hub.html = "[]"
s = U.look(True)
ok("an answer of another kind: in words", s["error"] and not re.search(r"Expecting value|char \d|object has no|Error\b", s["error"]), s["error"])
hub.normal()

# ---------------------------------------------------------------- what it refuses, and that nothing changed then
d = home("refuse")
U = engine(d)


def refused(what, word, data=None, no=(), asset=None, **how):
    hub.release(B, ZIP[B] if data is None else data, asset=asset or {})
    U.look(True)
    hub.__dict__.update(how)
    first = len(hub.asked)
    r = U.install()
    hub.normal()
    hosts = {x[0] for x in hub.asked[first:]}
    ok(what + ": refused", not r["ok"] and not r["restart"] and word in r["msg"] and which(d) == A and not left(U) and not hosts & set(no), (r["msg"], which(d), left(U), hosts))


refused("no checksum from GitHub", "no checksum", asset={"digest": None})
refused("a checksum of another kind", "no checksum", asset={"digest": "md5:" + "0" * 32})
refused("a wrong checksum", "checksum GitHub gives", asset={"digest": "sha256:" + "0" * 64})
refused("no file in the release", "no file", asset={"name": "Source.zip"})
refused("sent on to another host", "doesn't accept (https://evil.example", store="https://evil.example", no=["evil.example"])
refused("sent on to a host that only begins like GitHub's", "doesn't accept", store="https://github.com.evil.example", no=["github.com.evil.example"])
refused("GitHub's name as a user name", "doesn't accept", store="https://github.com@evil.example", no=["evil.example"])
refused("another port", "doesn't accept", store="https://github.com:8443", no=["github.com:8443"])
refused("sent on to http", "doesn't accept (http://", store="http://release-assets.githubusercontent.com")
refused("sent on to a file on this PC", "", store="file:///C:/Windows")
refused("sent around in a circle", "", hops=40)
refused("a file that is called too large", "bigger", asset={"size": 31 << 20})
refused("no size", "bigger", asset={"size": None})
hub.sent = 0
refused("a file that is larger than GitHub said", "bigger", data=ZIP[B] + b"\0" * (20 << 20), asset={"size": len(ZIP[B])})
ok("and it hung up before the end", hub.sent < 20 << 20, hub.sent)
refused("a download that breaks off", "cut off", cut=5000)
refused("one that breaks off without a length", "cut off", cut=5000, length="")
refused("a slow one arrives all the same (this one doesn't compile)", "doesn't work with this Python", package(B, **{"launchers.py": "def x(:\n"}), slow=0.1)
U.LONGEST = 0.2
refused("one that takes too long", "too slow", slow=0.15)
U.LONGEST = 900
was = U._opener
U._opener = lambda: Over(was(), open=lambda q, timeout=None: was().open(q, timeout=0.5))
refused("one that stands still", "can't be reached", slow=3)
U._opener = was
OFF.append(1)
r = U.install()
OFF.clear()
ok("no network in the middle: refused, in words", not r["ok"] and "can't be reached" in r["msg"] and which(d) == A and not left(U), r)


def zipped(top="Orion-9.0.2/", files=None, listed=None, lost=(), extra=(), version=B):
    """A zip like the release's, with something wrong in it. files: {name: bytes}; listed: other lines of its list; extra: (whole name, bytes, kind of file)"""
    files = dict(small(B), **(files or {}))
    sums = dict({f: sha(b) for f, b in files.items()}, **(listed or {}))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, b, mode in [(top + f, b, 0o100644) for f, b in files.items() if f not in lost] + [
                (top + "orion-files.json", json.dumps({"version": version, "files": sums}).encode(), 0o100644)][:None if "orion-files.json" not in lost else -1] + list(extra):
            i = zipfile.ZipInfo("x")
            i.filename, i.external_attr, i.compress_type = name, mode << 16, zipfile.ZIP_DEFLATED
            z.writestr(i, b)
    return out.getvalue()


ok("(the same zip with nothing wrong is fine)", U.read_package(zipped(), B).keys() == WHOLE[B].keys())
T2 = "Orion-9.0.2/"
for name in (T2 + "..\\..\\evil.py", T2 + "../evil.py", "../evil.py", "/evil.py", "C:/evil.py", T2 + "C:/evil.py", T2 + "README.md:evil", "\\\\host\\evil.py", T2 + "a\0.py", "Orion-9.0.1/evil.py", "evil.py"):
    refused("a file called %s" % json.dumps(name), "outside", zipped(extra=[(name, b"x", 0o100644)]))
refused("a link", "link", zipped(extra=[(T2 + "docs/link", b"../../evil", 0o120777)]))
for name in ("tracked.json", "config.json", "Tracked.JSON", "state/settings.json", "STATE/x.txt", "lib/webview.py", "tools/x.py", "backups/x.txt", "app/state/x.txt", "x.exe", "app/x.dll",
             "con.py", "docs/nul", "README.md ", "docs./x.md", "app//x.py", "./x.py", "x\u202e.py", "x" * 200):
    refused("a list with %s" % json.dumps(name[:30]), "isn't one of Orion's program files", zipped(files={name: b"x"}))
ok("the same files, not on the list: they stay in the zip", U.read_package(zipped(extra=[(T2 + x, b"x", 0o100644) for x in ("tracked.json", "config.json", "state/x", "lib/x.py")]), B).keys() == WHOLE[B].keys())
refused("another VERSION inside", "another version", zipped(files={"gta6tools.py": b'VERSION = "9.0.7"\n'}))
refused("a list for another version", "not for 9.0.2", zipped(version="9.0.7"))
refused("another folder on top", "outside", zipped(top="Orion-9.0.7/"))
refused("no folder on top", "outside", zipped(top=""))
refused("no list", "no list", zipped(lost=["orion-files.json"]))
refused("a file that is only on the list", "isn't there", zipped(lost=["README.md"]))
refused("a file with another checksum", "checksum its list gives", zipped(listed={"README.md": "0" * 64}))
refused("a package without the program", "isn't whole", PACK({f: b for f, b in small(B).items() if f != "app/Orion.pyw"}, B, "0", 1798761600))
refused("the same file twice", "twice", zipped(extra=[(T2 + "readme.MD", b"x", 0o100644)]))
refused("a file that unpacks to too much", "bigger", zipped(files={"docs/big.md": b"\0" * (11 << 20)}))
refused("too many files", "bigger", zipped(extra=[(T2 + "docs/%d" % i, b"", 0o100644) for i in range(1001)]))
refused("no zip at all", "can't be read", b"<html>Not Found</html>")
refused("half a zip", "can't be read", ZIP[B][:len(ZIP[B]) // 2])
i = ZIP[B].index(b"the same in all")
refused("a damaged file in the zip", "can't be read", ZIP[B][:i] + b"THE" + ZIP[B][i + 3:])
refused("a version that doesn't compile", "doesn't work with this Python", package(B, **{"launchers.py": "def x(:\n"}))

# the address it downloads from isn't taken from a file either
hub.release(B, ZIP[B])
U.look(True)
k = json.loads(rd(U._here("look.json")))
k["latest"]["address"] = "https://github.com/somebody/else/releases/download/v9.0.2/Orion-9.0.2.zip"
w(U._here("look.json"), json.dumps(k))
first = len(hub.asked)
U.install()
ok("another address in look.json: it still only asks this project", not [x for x in hub.asked[first:] if "somebody" in x[1]], [x[:2] for x in hub.asked[first:]])
U._clean("ready.json", "new")

# a clone, and the private build
w(os.path.join(d, ".git", "HEAD"), "ref")
ok("a git clone: told about the version, but not updated here", U.look(True)["new"] and U.status()["kind"] == "git" and not U.install()["ok"] and "git pull" in U.install()["msg"] and
   not U.go_back()["ok"] and not left(U), U.status())
shutil.rmtree(os.path.join(d, ".git"))
U = engine(home("private", files=dict(WHOLE[A], **{"self_update.py": re.sub(rb"(?m)^ENABLED = True", b"ENABLED = False", WHOLE[A]["self_update.py"])})))
ok("the private build: no question, no update", asked(lambda: U.look(True)) == 0 and U.status()["kind"] == "own" and not U.status()["new"] and not U.install()["ok"] and U.command() == "" and not left(U), U.status())
ok("nothing went anywhere but to GitHub's names over https", not LEAKS and {x[0] for x in hub.asked} <= set(U0.HOSTS), (LEAKS, {x[0] for x in hub.asked}))


if not WIN:
    print("%d checks, %d failed (without the parts that need Windows)" % (n, bad))
    sys.exit(bool(bad))

# ---------------------------------------------------------------- trying a version before it goes in
NOTES = os.path.join(ROOT, "notes.txt")
os.environ["ORION_TEST"] = ROOT


def notes(k=1, wait=60):
    """What the stand-in windows wrote, as soon as it's k lines."""
    until, got = time.time() + wait, []
    while len(got) < k and time.time() < until:
        time.sleep(0.05)
        got = rd(NOTES).decode("utf-8").splitlines() if os.path.exists(NOTES) else []
    if got:
        os.remove(NOTES)
    return got


d = home("try")
U = engine(d)
BOOM = {"app/Orion.pyw": "raise RuntimeError('boom')\n"}
refused("a version that compiles but doesn't start", "doesn't start on this PC, so it wasn't put in: RuntimeError: boom", package(B, **BOOM))
refused("one that says another version", "Orion 9.0.7 starts", package(B, **{"app/Orion.pyw": "print('Orion 9.0.7 starts')\n"}))
refused("one that says nothing", "it said nothing", package(B, **{"app/Orion.pyw": ""}))
U.subprocess = Over(subprocess, run=lambda *a, **k: subprocess.run(*a, **dict(k, timeout=1.5)))
refused("one that doesn't come to an end", "didn't come to an end", package(B, **{"app/Orion.pyw": "import time\ntime.sleep(60)\n"}))
U.subprocess = subprocess
pips, pip = [], U._pip
U._pip = lambda f: pips.append(rd(f))
NEEDS = {"requirements.txt": "pywebview==7.0\n"}
refused("one that needs other packages and doesn't start", "boom", package(B, **dict(NEEDS, **BOOM)))
ok("the packages came first, and those of before came back", pips == [b"pywebview==7.0\n", WHOLE[A]["requirements.txt"]], pips)


def no_packages(*a, **k):
    pips.append(a[0])
    runs_in.append(k.get("cwd"))
    return subprocess.CompletedProcess(a[0], 1, "", "a line\nERROR: No matching distribution found for pywebview==7.0\n")


del pips[:]
runs_in = []
U._pip, U.subprocess = pip, Over(subprocess, run=no_packages)
refused("one whose packages can't be installed", "couldn't be installed: ERROR: No matching distribution", package(B, **NEEDS))
ok("they are asked for as the README says", len(pips) == 2 and pips[0][1:-1] == ["-m", "pip", "install", "--no-input", "-r"] and pips[0][-1].startswith(U._here("new")), pips)
ok("pip runs in the folder of that list: in the one Orion was started from, a file called pip.py or re.py would be run instead", runs_in == [U._here("new"), d], runs_in)
U.subprocess = subprocess
del pips[:]
U._pip = lambda f: pips.append(rd(f))
hub.release(B, package(B, **NEEDS))
U.look(True)
ok("one whose packages are there is fine", U.install()["ok"] and len(pips) == 1 and json.loads(rd(U._here("ready.json")))["packages"] is True, pips)
del pips[:]

# ---------------------------------------------------------------- Python can't check GitHub's certificate: curl.exe does it with Windows' own list, and is as strict
d = home("curl")
U = engine(d)
curls = []


def played(fn):
    """subprocess.run or Popen, with fake_github.py in curl.exe's place (as a program of its own)."""
    def f(cmd, *a, **k):
        if os.path.basename(cmd[0]).lower().startswith("curl"):
            curls.append(list(cmd))
            cmd = [sys.executable, "-I", "-B", os.path.join(TESTS, "fake_github.py"), str(hub.port), *cmd[1:]]
        return fn(cmd, *a, **k)
    return f


U.subprocess = Over(subprocess, run=played(subprocess.run), Popen=played(subprocess.Popen))
OFF.append(ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired (_ssl.c:1000)"))
hub.release(B, ZIP[B])
first = len(hub.asked)
s, r = U.look(True), U.install()
sent = hub.asked[first:]
ok("an old certificate: curl.exe takes over, for the question and for the download", s["new"] and not s["error"] and r["ok"] and {x[2]["User-Agent"] for x in sent} == {"Orion"} and
   [x[0] for x in sent] == ["api.github.com", "github.com", "release-assets.githubusercontent.com"], (s["error"], r["msg"], sent))
U._clean("ready.json", "new")
if curls:   # (the real one, with an address on this PC that doesn't speak https: it gets as far as that when it knows every option)
    real = subprocess.run([re.sub("^https://.*", "https://127.0.0.1:%d/" % hub.port, x) for x in curls[-1]], capture_output=True, timeout=60)
    ok("it's the curl.exe of Windows, and that one knows the options", {c[0].lower() for c in curls} == {os.path.join(os.environ["SystemRoot"], "System32", "curl.exe").lower()} and
       real.returncode not in (0, 2), (curls[-1], real.returncode, real.stderr))
refused("with curl.exe, sent on to another host", "", store="https://evil.example", no=["evil.example"])
refused("with curl.exe, sent on to http", "", store="http://release-assets.githubusercontent.com", no=["http.release-assets.githubusercontent.com"])
refused("with curl.exe, a wrong checksum", "", asset={"digest": "sha256:" + "0" * 64})
refused("with curl.exe, a file that is larger than GitHub said", "", data=ZIP[B] + b"\0" * (20 << 20), asset={"size": len(ZIP[B])})
refused("with curl.exe, a download that breaks off", "", cut=5000)
hub.limit = True
s = U.look(True)
ok("with curl.exe, GitHub's hourly limit: the release page tells the number", s["new"] and not s["error"], s["error"])
hub.normal()
U.subprocess = Over(subprocess, run=lambda c, *a, **k: subprocess.CompletedProcess(c, 60, b"", b"curl: (60) SSL certificate problem"), Popen=lambda *a, **k: subprocess.Popen(
    [sys.executable, "-I", "-c", "import sys; sys.exit(60)"], **k))
s = U.look(True)
ok("when curl.exe can't check it either: no way around that, in words", "can't be reached" in (s["error"] or ""), s["error"])
OFF.clear()

# ---------------------------------------------------------------- the swap itself, called here. The windows it starts are programs of their own.
child = subprocess.Popen([sys.executable, "-I", "-c", ""])
child.wait()
DEAD = child.pid   # the "window" that has ended already


def ready(name, data=None, version=B, changed=None, files=None):
    """A folder in which install() has got a version ready. -> (the folder, its engine)"""
    d = home(name, files=files)
    for f, b in (changed or {}).items():
        w(os.path.join(d, f), b)
    u = engine(d)
    hub.release(version, data or ZIP[version])
    u.look(True)
    said = []
    r = u.install(lambda text, part=None: said.append(part))
    parts = [x for x in said if x is not None]
    if not r["ok"] or not r["restart"] or left(u) != ["ready.json", "new"] or parts != sorted(parts) or parts[-1:] != [1.0] or which(d, changed or ()) != A and not files:
        ok(name + ": got ready", False, (r, left(u), parts, which(d, changed or ())))
    return d, u


CHANGED = {"README.md": b"my own words\n", "docs/only-9.0.1.md": b"mine too"}
d, U = ready("Orion f\u00fcr mich", changed=CHANGED)
U.swap(d, DEAD)
got = notes()
ok("the swap: the new version is in and its window is open, the person's things are as they were", got == ["window 9.0.2 --updated"] and which(d) == B and not left(U) and not BOXES, (got, which(d), left(U), BOXES))
U = engine(d)
s = U.status()
kept = U._here("before-9.0.2", "files")
ok("program files the person had changed: kept in the backup, and the message says where", {f: rd(os.path.join(kept, f)) for f in CHANGED} == CHANGED and
   all(x in s["msg"] for x in ("9.0.2", "9.0.1", "README.md", "docs/only-9.0.1.md", kept)), s["msg"])
ok("the message comes once, and there's a way back", U.status()["msg"] is None and s["back"] == A and not s["new"], s)

r = U.go_back()
ok("going back is tried first as well", r["ok"] and r["restart"] and left(U) == ["ready.json"] and which(d) == B, r)
U.swap(d, DEAD)
got, s = notes(), engine(d).status()
ok("back: every file as it was, the changed ones too", got == ["window 9.0.1 --updated"] and which(d, CHANGED) == A and not left(U), (got, which(d, CHANGED), left(U)))
ok("the version that was left isn't offered again", "9.0.1" in s["msg"] and s["skipped"] == B and not U.look(True)["new"] and s["back"] is None, s)
U = engine(d)
ok("but it can be put in again", U.install()["ok"])
U.swap(d, DEAD)
got = notes()
olds = [x for x in os.listdir(U._here()) if x.startswith("before-9.0.2")]
ok("and the backup of the first time stays", got == ["window 9.0.2 --updated"] and which(d) == B and len(olds) == 2, (got, which(d), olds))
hub.release(C, ZIP[C])
U = engine(d)
ok("the next version is offered after all that", U.look(True)["new"] and U.install()["ok"])
U.swap(d, DEAD)
got = notes()
ok("two updates in a row, and the way back is the one before", got == ["window 9.0.3 --updated"] and which(d) == C and engine(d).status()["back"] == B, (got, which(d)))
w(U._here("before-9.0.3", "files", "app", "index.html"), "damaged")
r = engine(d).go_back()
ok("a backup that isn't whole any more: refused", not r["ok"] and "isn't whole" in r["msg"] and "app/index.html" in r["msg"] and which(d) == C and not left(U), r)
r = engine(home("first")).go_back()
ok("no version to go back to: said", not r["ok"] and "no version to go back" in r["msg"], r)

# a version that starts in the try, but not for real
for name, what, trouble in (("ends", "ends before its window is there", "raise RuntimeError('boom')"), ("hangs", "never gets a window", "note('pid %d' % os.getpid())\ntime.sleep(60)")):
    d, U = ready(name, package(B, **{"app/Orion.pyw": WINDOW.replace("#HERE", trouble)}))
    U.WAIT_OPEN = 3
    U.swap(d, DEAD)
    got = notes(2 if name == "hangs" else 1)
    ok("a version that %s: the old one is back and open" % what, got[-1:] == ["window 9.0.1 "] and which(d) == A and not left(U) and not BOXES, (got, which(d), left(U), BOXES))
    s = engine(d).status()
    ok("it says so, and doesn't offer that version again", "didn't open" in (s["msg"] or "") and "9.0.1 is back" in s["msg"] and s["skipped"] == B and not s["new"], s)
    if name == "hangs":
        ok("and the one that hung is gone", U._ended(int(got[0].split()[1]), 0), got)
d = home("packages")
U = engine(d)
U._pip = lambda f: pips.append(rd(f))
hub.release(B, package(B, **dict(NEEDS, **{"app/Orion.pyw": WINDOW.replace("#HERE", "raise RuntimeError('boom')")})))
U.look(True)
U.install()
U.swap(d, DEAD)
ok("other packages: those of before come back with it", notes() == ["window 9.0.1 "] and which(d) == A and pips == [b"pywebview==7.0\n", WHOLE[A]["requirements.txt"]], pips)

# a folder from GitHub's "Source code" zip: no list of its files
d = home("source", files={f: b for f, b in WHOLE[A].items() if f != "orion-files.json"})
U = engine(d)
hub.release(B, ZIP[B])
U.look(True)
U.install()
U.swap(d, DEAD)
ok("a folder without the list: updated too, only files that are gone in the new version stay", notes() == ["window 9.0.2 --updated"] and which(d, ["docs/only-9.0.1.md"]) == B, which(d, ["docs/only-9.0.1.md"]))

# the person's data in a folder of its own (ORION_HOME)
os.environ["ORION_HOME"] = os.path.join(ROOT, "data elsewhere")
d, U = ready("apart")
U.swap(d, DEAD)
ok("with ORION_HOME everything of the update is there, not in Orion's folder", notes() == ["window 9.0.2 --updated"] and which(d) == B and not os.path.exists(os.path.join(d, "state", "self-update")) and
   os.path.exists(os.path.join(ROOT, "data elsewhere", "state", "self-update", "before-9.0.2", "before.json")), which(d))
del os.environ["ORION_HOME"]

# ---------------------------------------------------------------- something goes wrong at each step of the swap
STEP = ready("step")[0]
READY = tree(STEP)


def steps(u, at, how):
    """Makes the engine's step number `at` fail. how: "once"; "full" = from there on no file can be written; "power" = from there on nothing happens any more.
    -> the steps, as they come. (An open for writing leaves an empty file, as in real life.)"""
    seen = []

    def step(fn, writes=False, quiet=False):
        def f(*a, **k):
            seen.append("%s %s" % (fn.__name__, os.path.relpath(str(a[0]), u.ROOT)))
            i = len(seen)
            if not at or i < at or i > at and (how == "once" or how == "full" and not writes):
                return fn(*a, **k)
            if writes and i == at:
                fn(*a, **k).close()
            if not quiet:
                raise OSError(28, "No space left on device", str(a[0]))
        return f
    u.open = lambda path, mode="r", *a, **k: (step(open, True) if "w" in mode else open)(path, mode, *a, **k)
    u.os = Over(os, fsync=lambda fd: None, **{x: step(getattr(os, x)) for x in ("replace", "remove", "rename")})
    u.shutil = Over(shutil, rmtree=step(shutil.rmtree, quiet=True), copyfile=step(shutil.copyfile, True))
    return seen


def play(at, how):
    """One swap with that fault, then the next start of Orion. -> (the steps, what is wrong or "")"""
    d, now = STEP, tree(STEP)
    for f in set(now) - set(READY):
        os.remove(os.path.join(d, f))
    for f, b in READY.items():
        if now.get(f) != b:
            w(os.path.join(d, f), b)
    u, opens, crash = engine(d), [], ""
    u._opens, u._start = lambda: opens.append("new") or True, lambda *a: opens.append("old")
    del BOXES[:]
    seen = steps(u, at, how)
    try:
        u.swap(d, DEAD)
    except OSError as e:
        crash = str(e)
    there, wrong = which(d), ""
    if how != "power":
        if not opens and not BOXES:
            wrong = "Orion closed, didn't open again and said nothing (%s)" % crash
        elif not BOXES and there != {"new": B, "old": A}[opens[-1]]:
            wrong = "the %s one was opened last, but there is: %s" % (opens[-1], there)
        elif opens == ["new", "old"]:
            wrong = "the new window was open, and the old files were put back under it"
    u, again = engine(d), []   # the next start, when all is well again
    u._start_swap, u._opens, u._start = lambda: again.append("swap"), lambda: True, lambda *a: again.append("old")
    try:
        u.at_start()
    except SystemExit:
        u.swap(d, DEAD)
    there, rest = which(d), [x for x in left(u) if x != "new"]   # (an unpacked package may stay: the next one replaces it)
    if there not in (A, B) or rest:
        wrong += " | after the next start: %s %s" % (there, rest)
    return seen, wrong


N = len(play(0, "once")[0])
ok("the swap has its steps", N > 30, N)
for how, what in (("once", "one step fails"), ("full", "the drive is full from one step on"), ("power", "the power goes at one step")):
    wrong = {}
    for i in range(1, N + 1):
        seen, w1 = play(i, how)
        if w1:
            wrong["%d %s" % (i, seen[i - 1] if i <= len(seen) else "")] = w1
    ok("%s (each of %d): always one whole version, the person's things as they were, and Orion opens again or says why" % (what, N), not wrong, json.dumps(wrong, indent=1))
del BOXES[:]

# ---------------------------------------------------------------- locked files, and programs that are still there
d, U = ready("locked")
with open(os.path.join(d, "app", "index.html"), "rb"):
    U.swap(d, DEAD)
got, s = notes(), engine(d).status()
ok("a program file that another program holds: the old version is back and open, and the file is named", got == ["window 9.0.1 "] and which(d) == A and not left(U) and "app/index.html" in s["msg"], (got, which(d), s["msg"]))
d, U = ready("held a moment")
f = open(os.path.join(d, "app", "index.html"), "rb")
threading.Timer(1, f.close).start()
U.swap(d, DEAD)
ok("one that is only held for a second: updated", notes() == ["window 9.0.2 --updated"] and which(d) == B and not left(U), which(d))
d, U = ready("locked on the way back")
held = []
U._opens = lambda: held.append(open(os.path.join(d, "app", "index.html"), "rb")) or False
U.swap(d, DEAD)
ok("held on the way back: it says what to do, and remembers it", len(BOXES) == 1 and "start Orion again" in BOXES[0] and "swap.json" in left(U) and not notes(wait=0.5), (BOXES, left(U)))
del BOXES[:]
held[0].close()


def done(u, wait=40):
    """Waits until the swap that runs as a program of its own has ended."""
    until = time.time() + wait
    while time.time() < until:
        me = u._lock(0)
        if me:
            me.close()
            if not os.path.exists(u._here("swap.json")):
                return True
        time.sleep(0.1)


orion = lambda d, *a: subprocess.run([sys.executable, "-B", os.path.join(d, "app", "Orion.pyw"), *a], timeout=60).returncode
r = orion(d)
got = notes()
ok("the next start puts the rest back, in a program of its own, and opens the old version", r == 0 and done(U) and got == ["window 9.0.1 "] and which(d) == A and not left(U) and
   "cut off" in engine(d).status()["msg"], (r, got, which(d), left(U)))

d, U = ready("two")
me = U._lock(0)   # (a swap is at work)
w(U._here("swap.json"), "{}")
was = tree(d)
r = orion(d), orion(d, "--updated")
got = notes(2)
ok("a second Orion during a swap: a word, and it ends; the one the swap started goes on", r == (0, 0) and len(got) == 2 and "being updated" in got[0] and got[1] == "window 9.0.1 --updated", (r, got))
os.remove(U._here("opened"))
engine(d).swap(d, DEAD)
ok("a second swap does nothing", tree(d) == was)
ok("and nothing can be started from the command line", "being updated" in engine(d).command())
me.close()
os.remove(U._here("swap.json"))

# a drive without file locks, as some network and cloud folders are: Windows gives another error there than for a lock that is taken
locks = U.msvcrt
U.msvcrt, went, was = Over(locks, locking=lambda *a: (_ for _ in ()).throw(OSError(22, "Invalid argument"))), [], U._start_swap
U._start_swap = lambda: went.append(1)
r = U.restart()
U.at_start()
ok("a drive without file locks: Orion and its commands work, only the update says no", U.command() == "" and not r["ok"] and "no file locks" in r["msg"] and not went and
   not BOXES and which(d) == A, (U.command(), r, went, BOXES))
U.msvcrt, U._start_swap = locks, was

job = subprocess.Popen([sys.executable, "-I", "-c", "import importlib.util as i, sys\ns = i.spec_from_file_location('u', sys.argv[1])\nu = i.module_from_spec(s)\ns.loader.exec_module(u)\n"
                        "print(repr(u.command()), flush=True)\nsys.stdin.read()", os.path.join(d, "self_update.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
said, went = job.stdout.readline().strip(), []
U._start_swap = lambda: went.append(1)
r = U.restart()
ok("a command that is at work: no restart yet", said == b"''" and not r["ok"] and "still at work" in r["msg"] and not went, (said, r))
U.WAIT_END = 1
U.swap(d, DEAD)
got = notes()
ok("one that begins later and doesn't end: nothing changes, and the old version opens", got == ["window 9.0.1 "] and which(d) == A and not left(U) and "Nothing was changed" in U.status()["msg"], (got, which(d), left(U)))
job.stdin.close()
job.wait()
job.stdout.close()
d, U = ready("still open")
U.WAIT_END = 1
U.swap(d, os.getpid())
ok("a window that doesn't close: nothing changes", which(d) == A and not left(U) and "didn't close" in U.status()["msg"] and not notes(wait=0.5), (which(d), left(U)))
ok("and restart() has nothing to do then", not U.restart()["ok"])
U.swap(d, DEAD)
ok("a swap whose job is gone (a second Orion took it away): Orion opens again and says why", notes() == ["window 9.0.1 "] and which(d) == A and "second time" in U.status()["msg"])
U._JOB.acquire()
ok("a second install at the same time: refused", "already under way" in U.install()["msg"] and U.status()["busy"])
U._JOB.release()

# ---------------------------------------------------------------- what was found after 1.3.1 (point 11 is in cnf_test.py, 9 further down)
def point(fn):
    """An error in one of these is a failed check, and the others go on."""
    try:
        fn()
    except Exception:
        ok(fn.__doc__, False, traceback.format_exc()[-900:])


user = ctypes.WinDLL("user32")
user.FindWindowExW.restype = ctypes.c_void_p


def sign(kind="OrionUpdateSign", close=False):
    """What the small window says that shows while Orion is closed. None: there is none. (kind "#32770": a message box)"""
    top, texts, h = user.FindWindowExW(None, None, ctypes.c_wchar_p(kind), None), [], None
    while top:
        h = user.FindWindowExW(ctypes.c_void_p(top), ctypes.c_void_p(h), None, None)
        if not h:
            if close:
                user.PostMessageW(ctypes.c_void_p(top), 0x10, None, None)   # WM_CLOSE
            return " ".join(texts).strip() if user.IsWindowVisible(ctypes.c_void_p(top)) else None
        b = ctypes.create_unicode_buffer(500)
        user.SendMessageW(ctypes.c_void_p(h), 0x0D, 500, b)   # WM_GETTEXT
        texts.append(b.value)


def signs(fn):
    """-> the texts the small window had while fn ran, in their order"""
    seen, end = [], threading.Event()

    def look():
        while not end.is_set():
            t = sign()
            if t and seen[-1:] != [t]:
                seen.append(t)
            time.sleep(0.02)
    t = threading.Thread(target=look)
    t.start()
    try:
        fn()
    finally:
        end.set()
        t.join()
    return seen


def soon(what, wait=10):
    """Waits until that's so. -> is it?"""
    until = time.time() + wait
    while not what() and time.time() < until:
        time.sleep(0.05)
    return bool(what())


def full(u):
    """From now on that engine's drive has no room."""
    def f(path, mode="r", *a, **k):
        if "w" in mode:
            open(path, mode, *a, **k).close()
            raise OSError(28, "No space left on device", str(path))
        return open(path, mode, *a, **k)
    u.open = f


class Held:
    """Another program has that file open. alone: nobody else can even read it."""
    def __init__(self, path, alone=False):
        k = ctypes.WinDLL("kernel32")
        k.CreateFileW.restype = ctypes.c_void_p
        self.h, self.k = ctypes.c_void_p(k.CreateFileW(ctypes.c_wchar_p(path), 0x80000000, 0 if alone else 1, None, 3, 0, None)), k
        assert self.h.value != ctypes.c_void_p(-1).value, path

    def let_go(self):
        self.k.CloseHandle(self.h)


kept = lambda u: json.loads(rd(u._here("look.json")))


def waiting(name):
    """A home where a message waits, and a new version is known."""
    u = engine(home(name))
    hub.release(B, ZIP[B])
    u.look(True)
    w(u._here("look.json"), json.dumps(dict(kept(u), msg="hello")))
    return u


def p1():
    """1. a full drive while a message waits"""
    u = waiting("full")
    full(u)
    s = [u.status(), u.status()]
    ok("1. a full drive while a message waits: it's shown, once, and the window gets its answer", [x["msg"] for x in s] == ["hello", None] and s[1]["new"], s)
    hub.release(C, ZIP[C])
    s = u.look(True)
    ok("1. a look on a full drive: the newer version is known all the same", s["new"] and s["latest"]["version"] == C and not s["error"], s)
    r = u.skip(C)
    ok("1. a skip on a full drive: it holds, and it says for how long", r["ok"] and "until Orion is closed" in r["msg"] and not u.status()["new"] and not u.look(True)["new"], r)
    r = u.install()
    ok("1. an update on a full drive: refused in words", not r["ok"] and not r["restart"], r)
    u.open = open
    u.look(True)
    k = kept(u)
    ok("1. when there's room again, all of that gets into the file", (k["msg"], k["skip"], k["latest"]["version"]) == (None, C, C) and "until" not in u.skip("")["msg"], k)


def p6():
    """6. look.json is held while a message waits"""
    u = waiting("held look")
    h, t = Held(u._here("look.json")), time.time()
    s = u.status()
    t = time.time() - t
    ok("6. another program holds look.json while a message waits: the window gets its answer, and soon", s["msg"] == "hello" and t < 2 and u.status()["msg"] is None, (s, t))
    h.let_go()
    u.look(True)
    ok("6. and the next one that can writes it", kept(u)["msg"] is None, kept(u))
    u = waiting("held look 2")
    h = Held(u._here("look.json"), alone=True)
    s = u.status()
    h.let_go()
    ok("6. one that can't even be read: no message now, but it isn't lost", s["msg"] is None and s["version"] == A and u.status()["msg"] == "hello", s)


def p2():
    """2. swap.json can't be taken away at the end"""
    d, u = ready("held swap")
    opens, held = u._opens, []
    u.WAIT_HELD, u._opens = 1, lambda: (opens(), held.append(Held(u._here("swap.json"))))[0] or True
    u.swap(d, DEAD)
    got = notes()
    ok("2. another program holds swap.json at the end: the new version stays", got == ["window 9.0.2 --updated"] and which(d) == B and "swap.json" in left(u) and not BOXES, (got, which(d), left(u), BOXES))
    u = engine(d)
    hub.release(C, ZIP[C])
    u.look(True)
    r = u.install()
    ok("2. as long as it does, no other update begins, and it says which file", not r["ok"] and "swap.json" in r["msg"] and "Restart the PC" in r["msg"], r)
    ok("2. Orion opens as always then, and its commands work", u.command() == "" and orion(d) == 0 and notes() == ["window 9.0.2 "] and which(d) == B and not BOXES, which(d))
    held[0].let_go()
    ok("2. the next start after that tidies up", orion(d) == 0 and notes() == ["window 9.0.2 "] and which(d) == B and not left(u), (which(d), left(u)))
    d, u = ready("held swap back")
    u._opens = lambda: held.append(Held(u._here("swap.json")))
    u.swap(d, DEAD)
    got = notes()
    again = orion(d), notes()
    held[1].let_go()
    ok("2. held while the old version comes back: that one opens, now and the next time", got == ["window 9.0.1 "] and again == (0, got) and which(d) == A and not BOXES, (got, again, which(d), BOXES))
    ok("2. and that is tidied up, too", orion(d) == 0 and notes() == got and which(d) == A and not left(u), (which(d), left(u)))


def p3():
    """3. the small window while Orion is closed"""
    slow = {"app/Orion.pyw": WINDOW.replace("#HERE", "time.sleep(1.5)")}
    d, u = ready("sign", package(B, **slow))
    s = signs(lambda: u.swap(d, DEAD))
    ok("3. during the swap a small window says what goes on, and it's gone when Orion is open", len(s) == 1 and "Orion is being updated to 9.0.2." in s[0] and "opens by itself" in s[0] and
       notes() == ["window 9.0.2 --updated"] and soon(lambda: not sign()), (s, sign()))
    u = engine(d)
    u.go_back()
    s = signs(lambda: u.swap(d, DEAD))
    ok("3. the same on the way back", len(s) == 1 and "going back to 9.0.1" in s[0] and notes() == ["window 9.0.1 --updated"] and soon(lambda: not sign()), (s, sign()))
    d, u = ready("sign back", package(B, **{"app/Orion.pyw": WINDOW.replace("#HERE", "time.sleep(1)\nraise RuntimeError('boom')")}))
    s = signs(lambda: u.swap(d, DEAD))
    ok("3. an update that is taken back: it says that, and is gone then, too", len(s) == 2 and "updated to 9.0.2" in s[0] and "9.0.1 is being put back" in s[1] and notes() == ["window 9.0.1 "] and
       soon(lambda: not sign()), (s, sign()))
    d, u = ready("sign waits")
    u.WAIT_END = 1
    s = signs(lambda: u.swap(d, os.getpid()))
    ok("3. a window that doesn't close: gone as well", len(s) == 1 and soon(lambda: not sign()), (s, sign()))
    d, u = ready("sign box")
    held = []
    u._opens = lambda: held.append(open(os.path.join(d, "app", "index.html"), "rb")) or False
    at_box = []
    u._box = lambda text: at_box.append((soon(lambda: not sign()), text))
    u.swap(d, DEAD)
    held[0].close()
    ok("3. it's gone before a message comes", len(at_box) == 1 and at_box[0][0], at_box)
    d, u = ready("sign ends")
    mine = []
    u.subprocess = Over(subprocess, Popen=lambda *a, **k: mine.append(subprocess.Popen(*a, **k)))
    u._start_swap()   # (its "window" is this test, which doesn't end: it waits)
    there = soon(sign, 20)
    mine[0].kill()
    mine[0].wait(10)
    ok("3. a swap that is ended from outside takes it along", there and soon(lambda: not sign()), (there, sign()))
    d = home("sign of the new one", files=U0.read_package(package(B, **slow), B))   # (the swap of 1.3.1 shows nothing, but the new Orion knows that it's the one it waits for)
    u = engine(d)
    me = u._lock(0)
    w(u._here("swap.json"), "{}")
    s = signs(lambda: orion(d, "--updated"))
    me.close()
    ok("3. when the swap shows none, as that of 1.3.1, the new Orion does until its window is there", len(s) == 1 and "updated to 9.0.2" in s[0] and notes() == ["window 9.0.2 --updated"] and not sign(), (s, sign()))


def p4():
    """4. a new version that falls over a moment after its window has opened"""
    def falls(end):
        return package(B, **{"app/Orion.pyw": WINDOW + "time.sleep(1)\n" + end})
    d, u = ready("falls", falls("os._exit(5)\n"))
    s = signs(lambda: u.swap(d, DEAD))
    got, s2 = notes(2), engine(d).status()
    ok("4. a version that opens and falls over a moment later: the one before is back and open", got == ["window 9.0.2 --updated", "window 9.0.1 "] and which(d) == A and not left(u) and not BOXES and
       not os.path.exists(u._here("watching")), (got, which(d), left(u), BOXES))
    ok("4. it says so, and doesn't offer that version again", "ended by itself" in (s2["msg"] or "") and "9.0.1 is back" in s2["msg"] and s2["skipped"] == B and not s2["new"], s2)
    ok("4. the small window is there meanwhile, and gone afterwards", len(s) == 2 and "put back" in s[1] and soon(lambda: not sign()), (s, sign()))
    for name, end in (("closed by the person", "U.closed()\nos._exit(5)\n"), ("ends without an error", "os._exit(0)\n")):
        d, u = ready(name, falls(end))
        u.swap(d, DEAD)
        got = notes(1)
        WHOLE["x"] = U0.read_package(falls(end), B)
        ok("4. one that is %s: it stays" % name, got == ["window 9.0.2 --updated"] and which(d) == "x" and not left(u) and "is 9.0.2 now" in engine(d).status()["msg"], (got, which(d), left(u)))
    d, u = ready("later", falls("time.sleep(2)\nos._exit(5)\n"))
    u.WAIT_FALL, t = 0.5, time.time()
    u.swap(d, DEAD)
    got = notes(1)
    time.sleep(3)
    WHOLE["x"] = U0.read_package(falls("time.sleep(2)\nos._exit(5)\n"), B)
    ok("4. one that falls over after that time: it stays, and nothing waits for it any more", got == ["window 9.0.2 --updated"] and which(d) == "x" and not left(u) and not os.path.exists(u._here("watching")), (got, which(d)))
    del WHOLE["x"]
    d, u = ready("falls on a full drive", falls("os._exit(5)\n"))
    over = u._over
    u._over = lambda: (over(), full(u))
    u.swap(d, DEAD)
    ok("4. when there's no room to go back: the new one stays as a whole", notes(1) == ["window 9.0.2 --updated"] and len([f for f in tree(d) if f.endswith(".orion-new")]) == 0 and u.version_of(d) == B, u.version_of(d))


def p5():
    """5. a file of the backup is missing"""
    def cut(name, **more):
        """A swap that is cut off when the new files are in and the window isn't open yet, and then a file of the backup gets lost."""
        d, u = ready(name, **more)

        def power():
            raise KeyboardInterrupt
        u._opens = power
        try:
            u.swap(d, DEAD)
        except KeyboardInterrupt:
            pass
        u._no_sign() if hasattr(u, "_no_sign") else None
        os.remove(u._here("before-9.0.2", "files", "app", "index.html"))
        return d, engine(d)
    d, u = cut("lost")
    u.swap(d, DEAD)
    got, s = notes(), engine(d).status()
    ok("5. a backup that isn't whole any more, and the new version is: that one opens and says why", got == ["window 9.0.2 --updated"] and which(d) == B and not left(u) and not BOXES and
       all(x in s["msg"] for x in ("9.0.1 couldn't come back", "app/index.html", "You have Orion 9.0.2 now")), (got, which(d), left(u), BOXES, s["msg"]))
    ok("5. and the next start is like any other", orion(d) == 0 and notes() == ["window 9.0.2 "] and engine(d).status()["msg"] is None)
    d, u = cut("lost half")
    os.remove(os.path.join(d, "gta6tools.py"))
    os.remove(os.path.join(d, "README.md"))
    r = orion(d)
    got = notes()
    ok("5. cut off in the middle, and the unpacked new version is still there: it's put in to the end", r == 0 and done(u) and got == ["window 9.0.2 --updated"] and which(d) == B and not left(u), (r, got, which(d), left(u)))
    d, u = cut("lost both")
    os.remove(os.path.join(d, "gta6tools.py"))
    shutil.rmtree(u._here("new"))
    del BOXES[:]
    u.swap(d, DEAD)
    ok("5. neither is whole: a message that names the way out, and nothing else changes", len(BOXES) == 1 and all(x in BOXES[0] for x in (u.PAGE, d, "app/index.html", "way out", "settings stay")) and
       "swap.json" in left(u) and not notes(wait=0.5), (BOXES, left(u)))
    del BOXES[:]
    for f, b in WHOLE[C].items():   # (what the message says)
        w(os.path.join(d, f), b)
    r = orion(d)
    got = notes()
    ok("5. and after that Orion opens", r == 0 and done(u) and got == ["window 9.0.3 --updated"] and which(d, ["docs/only-9.0.2.md"]) == C and not left(u), (r, got, which(d), left(u)))
    d, u = cut("held")
    w(u._here("before-9.0.2", "files", "app", "index.html"), WHOLE[A]["app/index.html"])
    h = Held(u._here("before-9.0.2", "files", "app", "index.html"), alone=True)
    u.swap(d, DEAD)
    h.let_go()
    ok("5. one that is only held right now isn't lost: it says what to do, and goes on the next time", len(BOXES) == 1 and "start Orion again" in BOXES[0] and orion(d) == 0 and done(u) and
       notes() == ["window 9.0.1 "] and which(d) == A, (BOXES, which(d)))
    del BOXES[:]


def p7():
    """7. a folder with a very long path"""
    top = os.path.join(ROOT, "homes", "l" * 100)
    os.makedirs(top, exist_ok=True)
    last = max(len("\\state\\self-update\\before-9.0.2\\files\\" + f) for f in {*WHOLE[A], *WHOLE[B]})
    room = 259 - last   # so long may the path of Orion's folder be
    name = lambda k: os.path.join("l" * 100, "m" * (k - len(top) - 1))
    try:
        w(os.path.join(ROOT, "t" * 150, "t" * 150))   # (some PCs have no such limit)
        limit = False
    except OSError:
        limit = True
    d = home(name(room + 1))
    u = engine(d)
    hub.release(B, ZIP[B])
    u.look(True)
    r = u.install()
    ok("7. a folder whose path is too long for the backup: said in words, with the length that fits" if limit else "7. (this PC has no limit for paths: nothing to refuse)",
       (not r["ok"] and all(x in r["msg"] for x in ("too long for Windows", "%d letters" % (room + 1), "up to %d leave" % room, "shorter place", "mod list and settings")) and "Errno" not in r["msg"] if limit else r["ok"]) and
       which(d) == A and (not limit or not left(u)) and not [x for x in os.listdir(u._here()) if "test" in x], (len(d), r, left(u)))
    d, u = ready(name(room))
    u.swap(d, DEAD)
    ok("7. one letter less: that works", notes() == ["window 9.0.2 --updated"] and which(d) == B and not left(u), (len(d), which(d)))


def p8():
    """8. old backups"""
    d = home("backups", C)
    u, t = engine(d), time.time() - 9000

    def backup(name, v, age, had=None, **more):
        files = dict(WHOLE[v], **more)
        for f, b in files.items():
            if b is not None:
                w(u._here(name, "files", f), b)
        w(u._here(name, "before.json"), json.dumps({"version": v, "files": {f: sha(b) for f, b in files.items() if b is not None}}))
        os.utime(u._here(name, "before.json"), (t - age, t - age))
    backup("before-9.0.3", B, 90)   # what Go back puts in
    backup("before-9.1.1", A, 1)
    backup("undone-9.1.0", A, 2)
    for name in ("before-9.0.9", "undone-9.0.8", "before-9.0.8-20270101-120000"):
        backup(name, A, 10)
    backup("before-9.0.7", A, 11, **{"README.md": b"my own words"})   # the person had changed that one
    backup("before-9.0.6", A, 12)
    w(u._here("before-9.0.6", "files", "mine.txt"))
    backup("before-9.0.5", A, 13, **{"orion-files.json": None})
    backup("before-9.0.4", A, 14)
    outside = os.path.join(ROOT, "outside")
    w(os.path.join(outside, "before.json"), rd(u._here("before-9.0.4", "before.json")))
    for f, b in WHOLE[A].items():
        w(os.path.join(outside, "files", f), b)
    import _winapi
    shutil.rmtree(u._here("before-9.0.4", "files", "docs"))
    _winapi.CreateJunction(os.path.join(outside, "files", "docs"), u._here("before-9.0.4", "files", "docs"))
    _winapi.CreateJunction(outside, u._here("before-9.0.2"))
    os.utime(os.path.join(outside, "before.json"), (t - 20, t - 20))
    backup("before christmas", A, 30)
    backup("before-9.0.1x", A, 31)
    w(u._here("before-9.0.0", "files", "README.md"))   # (one that isn't finished: no before.json)
    was, out = set(os.listdir(u._here())), tree(outside)
    going = {"before-9.0.9", "undone-9.0.8", "before-9.0.8-20270101-120000"}
    w(u._here("swap.json"), "{}")
    u.opened()
    time.sleep(0.5)
    os.remove(u._here("swap.json"))
    ok("8. in the middle of an update nothing is tidied", set(os.listdir(u._here())) - {"opened", "watching"} == was)
    u._clean("opened")
    u.opened()
    soon(lambda: not going & set(os.listdir(u._here())))
    time.sleep(0.5)
    now = set(os.listdir(u._here()))
    ok("8. of the old backups the newest two stay, and the one that Go back needs; older ones of Orion go", was - now == going and u.status()["back"] == B, (sorted(was - now), sorted(now)))
    ok("8. one with something of the person in it stays as it is, and nothing outside is touched", tree(outside) == out and rd(u._here("before-9.0.7", "files", "README.md")) == b"my own words" and
       os.path.exists(u._here("before-9.0.6", "files", "mine.txt")) and which(d) == C, which(d))
    for link in ("before-9.0.2", os.path.join("before-9.0.4", "files", "docs")):
        os.rmdir(u._here(link))
    backup("before-9.0.9", A, 10)
    os.remove(u._here("before-9.0.9", "files", "README.md"))
    os.remove(u._here("before-9.0.9", "files", "app", "index.html"))
    u.opened()
    ok("8. one that was only half gone goes the next time", soon(lambda: not os.path.exists(u._here("before-9.0.9"))), os.listdir(u._here()))


def p10():
    """10. Install with 6Mods during an update"""
    link = "gta6mods://install/abc123"
    links = lambda u: [json.loads(rd(os.path.join(os.path.dirname(u._here()), "links", x)))["url"] for x in sorted(os.listdir(os.path.join(os.path.dirname(u._here()), "links")))
                       if x.endswith(".json")] if os.path.isdir(os.path.join(os.path.dirname(u._here()), "links")) else []
    d, u = ready("link")
    me = u._lock(0)
    r = orion(d, link)
    got = notes()
    ok("10. Install with 6Mods during an update: the link waits for the next window, and it says so", r == 0 and links(u) == [link] and "being updated" in got[0] and "gets the mod" in got[0], (r, links(u), got))
    shutil.rmtree(os.path.join(d, "state", "links"), ignore_errors=True)
    w(os.path.join(d, "state", "links"))   # (a file in the folder's place: it can't be kept)
    orion(d, link)
    got = notes()
    os.remove(os.path.join(d, "state", "links"))
    ok("10. when it can't be kept: it says to press it again", "once more" in got[0], got)
    orion(d, "http://example.invalid/")
    ok("10. nothing else is kept", notes()[0].endswith("in a moment.") and links(u) == [])
    me.close()
    d, u = ready("link cut")
    u._opens = lambda: (_ for _ in ()).throw(KeyboardInterrupt())
    try:
        u.swap(d, DEAD)
    except KeyboardInterrupt:
        pass
    u._no_sign() if hasattr(u, "_no_sign") else None
    r = orion(d, link)
    there = links(u)
    gone(os.path.join(d, "state", "links"))
    ok("10. pressed when the last update was cut off: the same", notes() == ["window 9.0.1 "] and done(u) and there == [link] and which(d) == A, (there, which(d)))


def p12():
    """12. two versions within one second"""
    d, u = ready("second")
    times = lambda: {f: int(os.stat(os.path.join(d, f)).st_mtime) for f in ("gta6tools.py", "self_update.py", "app/Orion.pyw") if os.path.exists(os.path.join(d, f))}
    a, b = U0.read_package(package(A, **{"gta6tools.py": 'VERSION = "9.0.1"\n'}), A), U0.read_package(package(B, **{"gta6tools.py": 'VERSION = "9.0.2"\n'}), B)
    for name, files in (("a", a), ("b", b)):
        for f, x in files.items():
            w(u._here(name, f), x)
    mixed = []
    for i in range(3):
        for name, files in (("a", a), ("b", b)):
            was = times()
            u._put({f: sha(x) for f, x in files.items()}, u._here(name), [])
            mixed += [name] if times()["gta6tools.py"] == was["gta6tools.py"] else []
            said = subprocess.run([sys.executable, "-c", "import gta6tools; print(gta6tools.VERSION)"], cwd=d, capture_output=True, text=True).stdout.strip()
            mixed += [said] if said != {"a": A, "b": B}[name] else []
    ok("12. two versions of a file, as long as each other and written within one second: Python's compiled copies aren't mixed up", not mixed, mixed)


for fn in (p1, p2, p3, p4, p5, p6, p7, p8, p10, p12):
    point(fn)

# ---------------------------------------------------------------- the whole way, with the real Orion: only pywebview is a stand-in (in its lib folder)
PAGE = """import ctypes, json, os, sys, threading, time
windows, closed = [], threading.Event()
D, kernel = os.environ["ORION_TEST"], ctypes.windll.kernel32
sys.path.append(os.environ["ORION_TEST_CODE"])
from fake_github import only_here
LEAKS = []
only_here(int(os.environ["ORION_TEST_PORT"]), LEAKS)
mutex = kernel.CreateMutexW
kernel.CreateMutexW = lambda a, b, name: mutex(a, b, name + "-test")   # (your own Orion may be open)


def note(*what):
    with open(D + "/notes.txt", "a", encoding="utf-8") as f:
        f.write(json.dumps(what) + "\\n")


ctypes.windll.user32.MessageBoxW = lambda h, text, *a: note("box", text)


class FileDialog:
    OPEN, FOLDER, SAVE = 10, 20, 30


class Window:
    def destroy(self):
        windows.clear()
        closed.set()

    def restore(self):
        pass
    show = minimize = restore


def create_window(title, js_api=None, **k):
    windows.append(Window())
    windows[0].api = js_api


def start(**k):
    api, wish = windows[0].api, D + "/wish.txt"
    first = api.load()
    links = api.poll().get("links")
    if links:
        note("links", links)
    look = api.orion_look(False)
    note("window", first["version"], sys.argv[1:], first["orion"]["msg"], look["new"], look["latest"] and look["latest"]["version"], look["back"], LEAKS)
    if not os.path.exists(wish):
        return
    with open(wish) as f:
        do = f.read()
    os.remove(wish)
    beside, _, do = do.rpartition("+")
    if beside:   # another job is at work meanwhile, and it takes long
        threading.Thread(target=api._job, args=(beside, lambda p: time.sleep(300)), daemon=beside != "mods").start()
        time.sleep(0.5)
    r = getattr(api, do)()
    note(do, r["ok"], r["msg"], LEAKS)
    if r["ok"]:
        closed.wait(30)
"""
d = os.path.join(ROOT, "My Orion \u00fc")
for v, files in ((V1, numbered(ORION, V1)), (V2, numbered(ORION, V2))):
    commit(SRC, files, "real " + v, "r" + v)
    good, said, z = release(SRC)
    if not good:
        ok("the real Orion as " + v, False, said)
    with zipfile.ZipFile(z) as f:
        ZIP[v], WHOLE[v] = rd(z), {x.split("/", 1)[1]: f.read(x) for x in f.namelist()}
V3 = "9.0.3"
files = numbered(ORION, V3)
x = b"    single_instance(quiet=bool(link))\n"
ok("(the made-up mistake fits)", files["app/Orion.pyw"].count(x) == 1)
files["app/Orion.pyw"] = files["app/Orion.pyw"].replace(x, b"    raise RuntimeError('made to fail')\n")
ZIP[V3] = PACK(files, V3, "0" * 40, 1798761600)
THEIRS = dict(THEIRS, **{"lib/webview.py": PAGE.encode(), "tracked.json": b'{"paths": {}, "mods": []}'})
home(d, files=WHOLE[V1])
away = {x: os.path.join(ROOT, "pc", x) for x in ("LOCALAPPDATA", "APPDATA", "USERPROFILE")}
for x in away.values():
    os.makedirs(x)
os.environ.update(away, ORION_TEST_CODE=TESTS, ORION_TEST_PORT=str(hub.port))
U = engine(d)


def press(button=None, lines=1):
    """Orion is opened as a person does, and one button is pressed. -> what the windows said until all is quiet"""
    if button:
        w(os.path.join(ROOT, "wish.txt"), button)
    subprocess.Popen([U._python(w=True), os.path.join(d, "app", "Orion.pyw")]).wait(90)
    got = [json.loads(x) for x in notes(lines, 90)]
    done(U)
    return got


hub.release(V2, ZIP[V2])
first = len(hub.asked)
got = press("orion_install", 3)
ok("the whole way: Orion finds the new version, puts it in, and opens again as that", got == [
    ["window", V1, [], None, True, V2, None, []], ["orion_install", True, "Orion closes now and opens again as %s." % V2, []],
    ["window", V2, ["--updated"], "Orion is %s now (it was %s)." % (V2, V1), False, V2, V1, []]], got)
ok("its files are exactly those of the release, and the person's are as they were", which(d, real=True) == V2 and not left(U), (which(d, real=True), left(U)))
ok("GitHub was asked once, and for one file", [x[0] for x in hub.asked[first:]] == ["api.github.com", "github.com", "release-assets.githubusercontent.com"], [x[:2] for x in hub.asked[first:]])
got = press("orion_back", 3)
ok("and the whole way back", [x[1] for x in got] == [V2, True, V1] and got[2][3:6] == ["Orion is %s now (it was %s)." % (V1, V2), False, V2] and which(d, real=True) == V1 and not left(U), (got, which(d, real=True), left(U)))
hub.release(V3, ZIP[V3])
w(U._here("look.json"), "{}")
got = press("orion_install", 3)
ok("a version whose window doesn't open: a program of its own puts the old one back", [x[1] for x in got] == [V1, True, V1] and got[2][2] == [] and
   got[2][3] == "Orion %s was put in, but its window didn't open, so Orion %s is back. Your own files weren't touched." % (V3, V1) and not got[2][4] and which(d, real=True) == V1 and not left(U),
   (got, which(d, real=True), left(U), rd(os.path.join(d, "state", "app.log")).decode("utf-8", "replace")[-1500:]))
ok("and nothing went out to the internet", not LEAKS and not [x for x in got if x[-1]], (LEAKS, got))

# 4, 9 and 10 with the real window's code
w(U._here("look.json"), "{}")
hub.release(V2, ZIP[V2])
got = press("install+orion_install", 2)
ok("9. beside a job that changes something: no update, and it says which", len(got) == 2 and not got[1][1] and "still busy (install)" in got[1][2] and which(d, real=True) == V1, got)
t = time.time()
got = press("mods+orion_install", 3)
ok("9. the first search for new mods doesn't keep an update waiting", [x[1] for x in got] == [V1, True, V2] and which(d, real=True) == V2 and not left(U), (got, which(d, real=True)))
ok("9. nor does the swap wait for it", time.time() - t < 60, time.time() - t)
looks = re.search(rb"const LOOKS = /\^\(([a-z|]+)\)\$/", ORION["app/index.html"])
same = re.search(rb"self\._busy - \{([^}]*)\}", ORION["app/Orion.pyw"])
ok("9. the page and the window mean the same jobs", looks and same and set(looks[1].decode().split("|")) == set(json.loads("[%s]" % same[1].decode())), (looks, same))
ok("4. a window that the person closes isn't taken for one that fell over", soon(lambda: not os.path.exists(U._here("watching"))) and which(d, real=True) == V2)
V4 = "9.0.4"
files = numbered(ORION, V4)
x = b"    SU.closed()"
ok("4. (the window's program says when it was closed)", files["app/Orion.pyw"].count(x) == 1)
files["app/Orion.pyw"] = files["app/Orion.pyw"].replace(x, b"    os._exit(5)\n" + x)
ZIP[V4] = PACK(files, V4, "0" * 40, 1798761600)
hub.release(V4, ZIP[V4])
w(U._here("look.json"), "{}")
got = press("orion_install", 4)
ok("4. the real Orion falls over after its window has opened: the one before is back", [x[1] for x in got] == [V2, True, V4, V2] and "ended by itself" in (got[3][3] or "") and which(d, real=True) == V2 and not left(U),
   (got, which(d, real=True), left(U)))
me = U._lock(0)
w(U._here("ready.json"), "{}")
link = "gta6mods://install/abc123"
p = subprocess.Popen([U._python(w=True), os.path.join(d, "app", "Orion.pyw"), link])
soon(lambda: sign("#32770"), 60)
box = sign("#32770", close=True)
p.wait(60)
me.close()
got = press(None, 2)
ok("10. a link from gta6-mods.fr that came during an update gets into the next window", "being updated" in (box or "") and got[0] == ["links", [link]], (box, got))
ok("and still nothing went out to the internet", not LEAKS and not [x for x in got if x[0] == "window" and x[-1]], (LEAKS, got))

print("%d checks, %d failed" % (n, bad))
sys.exit(bool(bad))
