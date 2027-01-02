"""Orion updates itself: it looks for a new release on GitHub, checks it, tries it, puts it in, and takes it back when it doesn't work.

Standard library only, and nothing of Orion's is imported: the swap is done by a copy of this file, in a process of its own, while the window is
closed (see swap). Two kinds of places are written to: state\\self-update, and Orion's own program files, those only in _put. (And one link into
state\\links, when somebody presses "Install with 6Mods" just then: see _hold_link.)

What every later version must keep, because the version before it relies on it:
  - the release's file is Orion-<version>.zip, with one folder Orion-<version>/ in it, and in that orion-files.json:
    {"version": "1.3.1", "files": {"app/Orion.pyw": "<sha256>", ...}} with every file but itself;
  - app\\Orion.pyw --check loads everything, opens nothing, prints its version and ends with 0;
  - app\\Orion.pyw --updated is the first start after a swap, and opened() is called when its window is there;
  - closed() is called when the person closes the window. A new version that ends within its first minute without that, and not with exit code 0, has
    fallen over, and the one before comes back.
"""
import ctypes
import errno
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import string
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile
try:
    import msvcrt
except ImportError:   # (the release script also runs on GitHub's Linux, and only needs read_package)
    msvcrt = None

REPO = "tunersix/orion-gta6-mod-master"
ENABLED = True
API = "https://api.github.com/repos/%s/releases/latest" % REPO
PAGE = "https://github.com/%s/releases/latest" % REPO
HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
FILES = "orion-files.json"
MUST = ("gta6tools.py", "self_update.py", "app/Orion.pyw", "app/index.html")   # a package without these isn't Orion
EVERY, AGAIN = 6 * 3600, 600   # seconds until the next look nobody asked for: after a good one, after a failed one
LONGEST = 900   # seconds a download may take
WAIT_END, WAIT_OPEN, WAIT_FALL = 120, 120, 60   # seconds the swap waits for the old program to end, for the new one's window, and whether that one stays
WAIT_HELD = 30   # and for a program that holds swap.json at the end (Orion 1.3.1, to which somebody may go back, takes its being there for a cut-off swap)
BACKUPS = 2   # so many stay, the newest ones (see _tidy)
SIGN = "OrionUpdateSign"   # the small window that says what is going on while there's no other: its class, so that every Orion program finds it
MAX_ZIP, MAX_FILE, MAX_ALL, MAX_COUNT = 30 << 20, 10 << 20, 60 << 20, 1000
ROOT = os.path.dirname(os.path.abspath(__file__))   # Orion's folder (the swap runs from a copy and gets it told)
BESIDE = ".orion-new"   # a new file waits beside the old one under this name
COMMANDS = 0x7FFFFFF0   # how many bytes of the lock file belong to commands
NO_WINDOW = 0x08000000
_JOB = threading.Lock()   # one install() or go_back() at a time
_KEPT = threading.RLock()   # look.json
_unsaved = {}   # what look.json should say too, but couldn't be written into it
_says = [None]   # the text on the small window, if this program shows one
_command = None


class Refused(Exception):
    """Not done, and why, in words for the person."""


# ---------------------------------------------------------------- places and small helpers

def _here(*p):
    """A path in state\\self-update."""
    return os.path.join(os.path.abspath(os.environ.get("ORION_HOME") or ROOT), "state", "self-update", *p)


def _at(top, name):
    return os.path.join(top, *name.split("/"))


def _load(*p):
    """What is in that file, {} when it isn't there or is damaged. OSError: it's there, but can't be read right now."""
    try:
        with _patient(open, _here(*p), "rb") as f:
            d = json.loads(f.read())
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _read(*p):
    try:
        return _load(*p)
    except OSError:
        return {}


def _save(d, *p, tries=20):
    os.makedirs(os.path.dirname(_here(*p)), exist_ok=True)
    with open(_here(*p) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    _patient(os.replace, _here(*p) + ".tmp", _here(*p), tries=tries)


def _clean(*names):
    """Takes away what this file made itself: an unpacked package, a job, a mark. Backups stay."""
    for n in names:
        if os.path.isdir(_here(n)):
            shutil.rmtree(_here(n), ignore_errors=True)
        elif os.path.exists(_here(n)):
            _patient(os.remove, _here(n))


def _patient(fn, *args, tries=20):
    """A virus scanner may hold a file for a moment: try for 3 seconds."""
    for i in range(tries):
        try:
            return fn(*args)
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.15)


def _anyway(fn, *args, **more):
    """For what must not stop Orion from opening again: a full drive, a file somebody holds."""
    try:
        return fn(*args, **more)
    except Exception:
        _log(traceback.format_exc())


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _sha_of(path):
    try:
        with open(path, "rb") as f:
            return _sha(f.read())
    except FileNotFoundError:
        return None


def _same(path, want, unsure=False):
    """Is that file there, with this checksum? unsure: the answer when it can't be read right now."""
    try:
        return _sha_of(path) == want
    except OSError:
        return unsure


def _log(msg):
    try:
        with open(os.path.join(os.path.dirname(_here()), "app.log"), "a", encoding="utf-8") as f:
            f.write("%s  self-update: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def _box(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Orion", 0x40)


def _num(v):
    return tuple(int(x) for x in v.split("."))


def _version_in(text):
    m = re.findall(r'(?m)^VERSION = "(\d+\.\d+\.\d+)"\r?$', text)
    return m[0] if len(m) == 1 else None


def version_of(folder):
    """The version of the Orion in that folder, read from its gta6tools.py (never run)."""
    try:
        with open(os.path.join(folder, "gta6tools.py"), encoding="utf-8", newline="") as f:
            return _version_in(f.read())
    except (OSError, ValueError):
        return None


def _python(w=False):
    """The Python this runs in: python.exe, or with w the one without a console."""
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe" if w else "python.exe")
    return exe if os.path.exists(exe) else sys.executable


def _lock(first, count=1):
    """Orion's programs keep out of each other's way with one file. Byte 0 belongs to the swap, the others to commands at work (each takes the byte
    of its process number). Windows lets go when a program ends, however it ends. -> the open file, or None when another program has it"""
    os.makedirs(_here(), exist_ok=True)
    f = open(_here("lock"), "ab")
    try:
        os.lseek(f.fileno(), first, os.SEEK_SET)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, count)
        return f
    except OSError as e:
        f.close()
        if not isinstance(e, PermissionError):   # (a drive without locks, as some network and cloud folders are: only updates don't work there)
            raise
        return None


# ---------------------------------------------------------------- which files are Orion's

_PLAIN = re.compile(r"[A-Za-z0-9._+()-][A-Za-z0-9 ._+()-]*")
_DEVICE = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d) *(\..*)?")
# The person's own things: everything .gitignore names (tests\self_update_test.py compares the two)
_THEIR_FOLDERS = {"state", "reports", "backups", "mod-backups", "downloads", "car-builds", "tools", "locks", "build", "lib", "__pycache__", "venv", ".venv",
                  ".git", ".vscode", ".idea"}
_THEIR_FILES = re.compile(r"(?i)tracked\.json|config\.json|thumbs\.db|desktop\.ini|.*\.(log|tmp|part|bak|off|py[cod]|exe|dll|asi|rpf|zip|7z|rar)")


def program_file(name):
    """May a release bring a file of this name? Only plain names inside Orion's folder, and nothing that is the person's."""
    parts = name.split("/") if isinstance(name, str) and len(name) < 150 else [""]
    return not _THEIR_FILES.fullmatch(parts[-1]) and all(
        _PLAIN.fullmatch(p) and p[-1] not in ". " and not _DEVICE.fullmatch(p) and p.lower() not in _THEIR_FOLDERS for p in parts)


def _listed(folder):
    """What the version in that folder brought along (its orion-files.json) -> {name: sha256}, {} when there's no list."""
    try:
        with open(os.path.join(folder, FILES), "rb") as f:
            b = f.read()
        files = json.loads(b)["files"]
        return dict({n: h for n, h in files.items() if program_file(n)}, **{FILES: _sha(b)})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def read_package(data, version):
    """The bytes of a release's zip -> {name: bytes}: the files its own list names, each with the right checksum, and the list itself.
    Anything that isn't as it should be: Refused. Files that aren't on the list are left in the zip."""
    top, entries = "Orion-%s/" % version, {}
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
        if len(infos) > MAX_COUNT or sum(i.file_size for i in infos) > MAX_ALL or any(i.file_size > MAX_FILE for i in infos):
            raise Refused("The package is bigger than an Orion can be.")
        for i in infos:
            name, kind = i.orig_filename, i.external_attr >> 16 & 0o170000
            if "\\" in name or ":" in name or "\0" in name or not name.startswith(top) or ".." in name.split("/"):
                raise Refused("The package has a file that points outside its folder (%s)." % name[:100])
            if kind not in (0, 0o100000, 0o040000) or i.flag_bits & 1:
                raise Refused("The package has a link or a locked file in it (%s)." % name[:100])
            if name.lower() in {n.lower() for n in entries}:
                raise Refused("The package has the same file twice (%s)." % name[:100])
            entries[name] = i

        def get(name):
            with z.open(entries[top + name]) as f:
                b = f.read(MAX_FILE + 1)
            if len(b) > MAX_FILE:
                raise Refused("The package is bigger than an Orion can be.")
            return b
        if top + FILES not in entries:
            raise Refused("The package has no list of its files (%s)." % FILES)
        out = {FILES: get(FILES)}
        listed = json.loads(out[FILES])
        if listed["version"] != version:
            raise Refused("The package's list is for Orion %s, not for %s." % (listed["version"], version))
        for name, want in listed["files"].items():
            if not program_file(name) or name == FILES:
                raise Refused("The package wants to replace %s, which isn't one of Orion's program files." % name[:100])
            if top + name not in entries:
                raise Refused("The package's list names %s, but the file isn't there." % name)
            out[name] = get(name)
            if _sha(out[name]) != want:
                raise Refused("%s in the package doesn't have the checksum its list gives." % name)
        lost = [n for n in MUST if n not in out]
        if lost:
            raise Refused("The package isn't whole: %s isn't in it." % ", ".join(lost))
        if _version_in(out["gta6tools.py"].decode("utf-8")) != version:
            raise Refused("The package is called %s, but the program in it has another version." % version)
        return out
    except Refused:
        raise
    except Exception as e:   # (a damaged zip shows itself in a dozen ways)
        raise Refused("The package can't be read (%s)." % (str(e) or type(e).__name__)[:150])


# ---------------------------------------------------------------- GitHub

def _allowed(url):
    """Every address, also the ones GitHub sends on to: https, and only GitHub's own. -> the address, put together from the parts that were checked"""
    try:
        u = urllib.parse.urlsplit(url)
        good = u.scheme == "https" and u.hostname in HOSTS and u.port in (None, 443) and not u.username and not u.password
    except ValueError:
        good = False
    if not good:
        raise Refused("GitHub sent Orion on to an address it doesn't accept (%s), so it stopped there." % url.split("?")[0][:100])
    return urllib.parse.urlunsplit(("https", u.hostname, u.path, u.query, ""))


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _allowed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    return urllib.request.build_opener(_Redirects)


_BIG, _SLOW = "GitHub's answer is bigger than it can be, so Orion stopped reading it.", "GitHub is too slow right now. Try again later."


def _get(url, limit, got=None):
    """-> the answer (never more than `limit` bytes) and the address it came from. The request says nothing about the person, the PC or the version."""
    url, until = _allowed(url), time.time() + LONGEST
    try:
        with _opener().open(urllib.request.Request(url, headers={"User-Agent": "Orion", "Accept": "*/*"}), timeout=30) as r:
            _allowed(r.geturl())
            return _fill(r.read, limit, got, until), r.geturl()
    except urllib.error.URLError as e:
        if isinstance(e, urllib.error.HTTPError) or "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
    return _by_curl(url, limit, got, until)


def _fill(read, limit, got, until):
    b = bytearray()
    while True:
        if time.time() > until:
            raise Refused(_SLOW)
        part = read(1 << 16)
        if not part:
            return bytes(b)
        b += part
        if len(b) > limit:
            raise Refused(_BIG)
        if got:
            got(len(b))


def _curl():
    """Windows' own curl.exe. Windows itself says where its folder is, so no PATH and no variable can name another one. (A list: the test puts its own there.)"""
    b = ctypes.create_unicode_buffer(300)
    ctypes.windll.kernel32.GetSystemDirectoryW(b, 300)
    return [os.path.join(b.value, "curl.exe")]


def _by_curl(url, limit, got, until):
    """The same request with Windows' own curl.exe, only when Python refuses the certificate: many PCs still have an expired copy of the root that GitHub's
    certificates end at. Python takes that one, Windows finds the good one. curl checks the certificate as strictly (there's no -k here), and every rule
    of _get stays: https only, each address it is sent on to goes through _allowed first (there's no -L), a limit for size and time, and the name Orion
    is all it says. -q: no settings file of the person's changes any of this."""
    curl = _curl()
    if not os.path.exists(curl[0]):
        raise Refused("This Windows is missing certificates that GitHub needs, so Orion can't get anything from there. New versions are at %s" % PAGE)
    for _ in range(6):   # sent on 5 times at most
        with subprocess.Popen([*curl, "-q", "-sSig", "--proto", "=https", "--suppress-connect-headers", "--max-filesize", str(limit), "--connect-timeout", "30",
                               "--speed-limit", "1", "--speed-time", "30", "--max-time", str(max(1, int(until - time.time()))), "-A", "Orion", url],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW) as p:
            try:
                first = re.match(rb"HTTP/\S+ (\d{3})", p.stdout.readline(1000))
                code, headers = int(first[1]) if first else 0, http.client.parse_headers(p.stdout)
                if code in (301, 302, 303, 307, 308):
                    to = urllib.parse.urljoin(url, headers.get("Location", ""))
                    url = _allowed(urllib.parse.quote(to, encoding="iso-8859-1", safe=string.punctuation))   # (as Python does it)
                    continue
                if code not in (0, 200):
                    raise urllib.error.HTTPError(url, code, "", headers, io.BytesIO())
                b = _fill(p.stdout.read1, limit, got, until)
                said, end = p.stderr.read().decode("utf-8", "replace").strip(), p.wait(30)
            finally:
                p.kill()   # (does nothing when it has ended)
        if end in (28, 63):
            raise Refused(_SLOW if end == 28 else _BIG)
        if end not in (0, 18):   # (18: it broke off. install() sees that by the size, as it does with Python)
            raise urllib.error.URLError(said or "curl: error %d" % end)
        return b, url
    raise Refused("GitHub sent Orion on too many times, so it stopped there.")


def _limited(e):
    return isinstance(e, urllib.error.HTTPError) and e.code in (403, 429)


def _plain(e):
    """An error in words."""
    if _limited(e):
        try:
            at = ", it works again at %s" % time.strftime("%H:%M", time.localtime(int(e.headers.get("x-ratelimit-reset"))))
        except (TypeError, ValueError, OSError, AttributeError):
            at = ", try again in an hour"
        return "GitHub allows only so many questions an hour (the checks of your mods count too)%s." % at
    if isinstance(e, Refused):
        return str(e)
    if isinstance(e, urllib.error.HTTPError):
        return "GitHub answered with an error (HTTP %s)." % e.code
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return "GitHub can't be reached (%s)." % str(getattr(e, "reason", e))[:150]
    if isinstance(e, http.client.HTTPException):
        return _UNREADABLE
    return (str(e) or type(e).__name__)[:300]


_UNREADABLE = "GitHub's answer can't be read. Try again later."
_TAG = r"v(\d{1,4}\.\d{1,4}\.\d{1,4})"


def _ask():
    """GitHub's newest release -> what look.json keeps of it, None when that isn't a finished version of Orion."""
    b = _get(API, 4 << 20)[0]
    try:
        d = json.loads(b)
        m = re.fullmatch(_TAG, str(d.get("tag_name")))
        if not m or d.get("draft") is not False or d.get("prerelease") is not False:
            return None
        rel = _known(m[1])
        files = [a for a in d.get("assets") or [] if a.get("name") == "Orion-%s.zip" % m[1]]
        rel.update(notes=str(d.get("body") or "")[:20000], date=d.get("published_at"))
        if len(files) == 1:
            rel.update(file=files[0]["name"], size=files[0].get("size"), digest=files[0].get("digest"))
        return rel
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise Refused(_UNREADABLE)


def _known(version):
    """What is known about a release by its number alone. The addresses are put together here, never taken from an answer."""
    return {"version": version, "notes": "", "url": "https://github.com/%s/releases/tag/v%s" % (REPO, version), "date": None, "size": None, "file": None,
            "digest": None}


def _file(version):
    """Where that version is downloaded: put together each time, never taken from an answer or from look.json."""
    return "https://github.com/%s/releases/download/v%s/Orion-%s.zip" % (REPO, version, version)


def look(force=False):
    """Asks GitHub for the newest release, at most every 6 hours unless force. Never raises. -> status() (but leaves its msg for status())"""
    now = time.time()
    with _KEPT:
        if _unsaved:
            _keep()
        k = _look()
        fresh = 0 <= now - (k.get("last") or 0) < EVERY or 0 <= now - (k.get("asked") or 0) < AGAIN
        if kind() == "own" or not force and (fresh or not _on()):
            return _status()
        _keep(asked=now)
    try:
        try:
            rel = _ask()
        except urllib.error.HTTPError as e:
            if not _limited(e):
                raise
            # the hourly limit: the release page of the project isn't counted, and its address ends with the number
            m = re.fullmatch(re.escape("https://github.com/%s/releases/tag/" % REPO) + _TAG, urllib.parse.unquote(_get(PAGE, 8 << 20)[1]))
            if not m:
                raise
            rel = k.get("latest") or {}
            rel = rel if rel.get("version") == m[1] else _known(m[1])
        _keep(last=now, error=None, **({"latest": rel} if rel else {}))
    except Exception as e:
        _keep(error=_plain(e))
    return _status()


# ---------------------------------------------------------------- what the window shows

def kind():
    """"own": the private build. "git": a clone. "zip": everything else, the only kind that is updated here."""
    return "own" if not ENABLED else "git" if os.path.exists(os.path.join(ROOT, ".git")) else "zip"


def _on():
    try:
        with open(os.path.join(os.path.dirname(_here()), "settings.json"), encoding="utf-8") as f:
            return json.load(f).get("self_update", True) is not False
    except (OSError, ValueError, AttributeError):
        return True


def _look():
    """look.json, and what couldn't be written into it."""
    with _KEPT:
        return dict(_read("look.json"), **_unsaved)


def _keep(tries=20, **new):
    """Writes this into look.json. -> did that work? A full drive, or a file that another program holds, must not stop Orion: as long as it's open it knows
    the new all the same, and writes it along with the next."""
    with _KEPT:
        _unsaved.update(new)
        try:
            _save(dict(_load("look.json"), **_unsaved), "look.json", tries=tries)
        except OSError as e:
            _log("look.json couldn't be written (%s), this goes along the next time: %s" % (e, ", ".join(sorted(_unsaved))))
            return False
        _unsaved.clear()
        return True


def _status(k=None):
    k, v = _look() if k is None else k, version_of(ROOT) or "?"
    rel, back = k.get("latest"), _read("before-" + v, "before.json").get("version")
    try:
        higher = bool(rel) and _num(rel["version"]) > _num(v)
    except (ValueError, KeyError, TypeError):
        rel, higher = None, False
    return {"version": v, "kind": kind(), "on": _on(), "last": k.get("last"), "latest": rel and {x: rel.get(x) for x in ("version", "notes", "url", "date", "size")},
            "new": higher and k.get("skip") != rel["version"], "skipped": k.get("skip"), "back": back if kind() == "zip" else None, "busy": _JOB.locked(),
            "msg": None, "error": k.get("error")}


def status():
    """What the window shows about Orion itself: from the last look, no network. A msg is given out once."""
    with _KEPT:
        k = _look()
        out = dict(_status(k), msg=k.get("msg"))
        if out["msg"]:
            _keep(tries=2, msg=None)   # (the window waits for this answer)
    return out


def skip(version):
    """Don't offer this version again (a later one will be). "" takes it back."""
    kept = _keep(skip=version or None)
    return {"ok": True, "msg": ("Orion %s won't be offered again. The next version will." % version if version else "Skipped versions are offered again.") + (
        "" if kept else " But only until Orion is closed: that couldn't be saved. Is the drive full?")}


# ---------------------------------------------------------------- getting a version ready (while the window is open: nothing of Orion's changes yet)

def _no(msg):
    return {"ok": False, "msg": msg, "restart": False}


def _guarded(fn):
    """One at a time, and every way it can fail becomes a sentence."""
    if kind() != "zip":
        return _no("This copy is a git clone: use git pull." if kind() == "git" else "This Orion is your own build: a public version would replace it.")
    if os.path.exists(_here("swap.json")):
        if not _done(_read("swap.json")):
            return _no("The last update isn't finished yet. Close Orion and open it again.")
        _over()
        if os.path.exists(_here("swap.json")):
            return _no("Another program holds a file of the last update (%s), so no new one can begin. Restart the PC, then try again." % _here("swap.json"))
    if not _JOB.acquire(blocking=False):
        return _no("An update is already under way.")
    try:
        return fn()
    except Exception as e:
        if not isinstance(e, (Refused, OSError)):
            _log(traceback.format_exc())
        _anyway(_clean, "ready.json", "new", "try")
        _log("not done: " + _plain(e))
        return _no("Nothing was changed. " + _plain(e))
    finally:
        _JOB.release()


def install(progress=None):
    """Download, check, unpack beside, try. Then restart() can put it in. progress(text, 0..1 or None)"""
    say = progress or (lambda *a: None)

    def run():
        # size and checksum are GitHub's, as the last look kept them in look.json. That file is as safe as the program files beside it, not safer
        now, rel = version_of(ROOT), _look().get("latest") or {}
        if not rel.get("digest"):   # only the number is known, or nothing
            say("Asking GitHub...", None)
            rel = _ask() or {}
            if rel:
                _keep(latest=rel, last=time.time(), error=None)
        if not now or not rel or _num(rel["version"]) <= _num(now):
            raise Refused("There's no newer version than %s." % now)
        v, by_hand = rel["version"], " You can get it by hand: %s" % rel["url"]
        if not rel.get("file"):
            raise Refused("The release %s has no file Orion-%s.zip yet. Try again later." % (v, v))
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", str(rel.get("digest"))):
            raise Refused("GitHub gives no checksum for Orion %s, so the download can't be checked.%s" % (v, by_hand))
        if not isinstance(rel.get("size"), int) or not 0 < rel["size"] <= MAX_ZIP:
            raise Refused("The file of Orion %s is bigger than it can be.%s" % (v, by_hand))
        say("Downloading Orion %s..." % v, 0.0)
        data, _ = _get(_file(v), rel["size"], lambda n: say("Downloading Orion %s..." % v, 0.7 * n / rel["size"]))
        if len(data) != rel["size"]:
            raise Refused("The download was cut off. Try again.")
        if "sha256:" + _sha(data) != rel["digest"]:
            raise Refused("The download doesn't have the checksum GitHub gives for it, so it wasn't used. Press Check now, then try again.")
        files = read_package(data, v)
        _fits({*files, *_listed(ROOT)}, "before-" + v)
        _clean("ready.json", "new")
        if os.path.exists(_here("new")):
            raise Refused("The folder %s can't be emptied. Delete it, then try again." % _here("new"))
        for name, b in files.items():
            os.makedirs(os.path.dirname(_at(_here("new"), name)), exist_ok=True)
            with open(_at(_here("new"), name), "wb") as f:
                f.write(b)
        return _prepare(say, now, v, ["new"], {n: _sha(b) for n, b in files.items()}, "before-" + v, False)
    return _guarded(run)


def go_back():
    """The version before this one, from its backup. Then restart() puts it in."""
    def run():
        now = version_of(ROOT)
        old = _read("before-%s" % now, "before.json")
        if not old.get("files"):
            raise Refused("There's no version to go back to.")
        source = ["before-%s" % now, "files"]
        bad = [n for n, h in old["files"].items() if not program_file(n) or _sha_of(_at(_here(*source), n)) != h]
        if bad:
            raise Refused("The backup of Orion %s isn't whole any more (%s)." % (old["version"], ", ".join(bad[:5])))
        _fits({*old["files"], *_listed(ROOT)}, "undone-" + now)
        return _prepare(lambda *a: None, now, old["version"], source, old["files"], "undone-%s" % now, True)
    return _guarded(run)


def _fits(names, keep):
    """Most PCs stop at paths of 260 letters, and those in the backup `keep` are the longest. Tried here, in a folder whose name is as long, while nothing
    has changed yet: some PCs have no such limit."""
    top, test = os.path.dirname(os.path.dirname(_here())), ("path-test-" + keep)[:len(keep)]
    paths = [_at(_here(test, "files"), n) for n in names]
    longest, deepest = max(paths, key=len), max(paths, key=lambda p: len(os.path.dirname(p)))
    room = min(259 - len(longest), 247 - len(os.path.dirname(deepest)))   # (for folders Windows stops 12 letters earlier)
    if room > 20:
        return
    try:
        for p in (longest, deepest):
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w"):
                pass
    except OSError as e:
        if isinstance(e, PermissionError) or e.errno == errno.ENOSPC:
            raise
        raise Refused("The path of Orion's folder is too long for Windows: it has %d letters, and up to %d leave room for the backup that is made in there. Close "
                      "Orion, move its folder to a shorter place (%s, for example) and start it there. Your mod list and settings come along, only the shortcut has "
                      "to be made again (Set up Orion shortcut.cmd)." % (len(top), len(top) + room, os.path.join(os.path.splitdrive(top)[0] + os.sep, "Orion")))
    finally:
        _anyway(_clean, test)


def _prepare(say, now, to, source, files, keep, back):
    """Try the version in `source`, then write down what the swap has to do. keep: the name of the backup it makes; back: the older version comes back"""
    folder, other = _here(*source), _needs(_here(*source)) != _needs(ROOT)
    for name in files:
        if name.endswith((".py", ".pyw")):
            with open(_at(folder, name), "rb") as f:
                try:
                    compile(f.read(), name, "exec", dont_inherit=True)
                except (SyntaxError, ValueError) as e:
                    raise Refused("Orion %s doesn't work with this Python (%s: %s)." % (to, name, e))
    try:
        if other:
            say("Installing the packages Orion %s needs..." % to, 0.75)
            _pip(os.path.join(folder, "requirements.txt"))
        say("Trying Orion %s..." % to, 0.85)
        trouble = _trouble(folder, to)
        if trouble:
            raise Refused("Orion %s doesn't start on this PC, so it wasn't put in: %s" % (to, trouble))
    except Refused:
        if other:
            _packages_back(os.path.join(ROOT, "requirements.txt"))
        raise
    _save({"from": now, "to": to, "source": source, "files": files, "keep": keep, "back": back, "packages": other}, "ready.json")
    _log("%s -> %s is ready" % (now, to))
    say("Ready.", 1.0)
    return {"ok": True, "msg": "Orion closes now and opens again as %s." % to, "restart": True}


def _needs(folder):
    """What requirements.txt asks for, without its remarks."""
    try:
        with open(os.path.join(folder, "requirements.txt"), encoding="utf-8") as f:
            return sorted(x for x in (line.split("#")[0].strip() for line in f) if x)
    except OSError:
        return []


def _pip(file):
    """The README's command for the first start, with the new version's file. It runs in that file's folder: Python looks for modules in the folder it
    runs in first, and the one Orion was started from can have anything in it."""
    try:
        r = subprocess.run([_python(), "-m", "pip", "install", "--no-input", "-r", file], cwd=os.path.dirname(file), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=900, creationflags=NO_WINDOW)
        said = (r.stderr or r.stdout or "pip said nothing").strip().splitlines()[-1][:300] if r.returncode else ""
    except (OSError, subprocess.SubprocessError) as e:
        said = str(e)[:300]
    if said:
        raise Refused("The new version needs other Python packages, and they couldn't be installed: %s" % said)


def _packages_back(file):
    try:
        _pip(file)
    except Refused as e:
        _log("the packages of before didn't come back: %s" % e)


def _trouble(folder, version):
    """Does the version in that folder start here? It loads everything, with an empty folder for its data, and opens nothing. -> "" or what it said"""
    _clean("try")
    os.makedirs(_here("try"), exist_ok=True)
    env, lib = dict(os.environ, ORION_HOME=_here("try")), os.path.join(ROOT, "lib")
    if os.path.isdir(lib):   # (a program has its packages from Orion's lib folder, if there is one)
        env["PYTHONPATH"] = os.pathsep.join(x for x in (lib, env.get("PYTHONPATH")) if x)
    try:
        r = subprocess.run([_python(), "-B", os.path.join(folder, "app", "Orion.pyw"), "--check"], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, errors="replace", timeout=180, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        return "it didn't come to an end"
    finally:
        _clean("try")
    if r.returncode == 0 and version in r.stdout.split():
        return ""
    _log("the try of %s: exit code %s\n%s" % (version, r.returncode, (r.stdout + r.stderr)[-3000:]))
    return ((r.stderr or r.stdout).strip() or "it said nothing").splitlines()[-1][:300]


# ---------------------------------------------------------------- the swap (the window is closed, this is a process of its own)

def restart():
    """Starts the swap. The window has to close then: the swap waits until its process has ended."""
    if kind() != "zip" or not _read("ready.json"):
        return {"ok": False, "msg": "There's nothing to put in."}
    try:
        free = _lock(1, COMMANDS)
    except OSError:
        return {"ok": False, "msg": "Orion can't update itself in this folder: its drive has no file locks, as some network and cloud folders. Nothing was changed."}
    if not free:
        return {"ok": False, "msg": "Another part of Orion is still at work (a black window). Let it finish, then try again."}
    free.close()
    _start_swap()
    return {"ok": True, "msg": ""}


def _start_swap():
    """The copy is the old version's file, made anew each time: after a cut-off swap from the backup, because Orion's folder may hold the new one."""
    old, copy, half = os.path.join(ROOT, "self_update.py"), _here("run", "self_update.py"), _read("swap.json")
    if half and not _lost(half):   # (if something of the backup is lost, the newest of these files knows best what to do: this one)
        kept = _here(half["keep"], "files", "self_update.py")
        old = kept if os.path.exists(kept) and _sha_of(kept) == half["had"].get("self_update.py") else old
    _copy(old, copy, _sha_of(old))
    subprocess.Popen([_python(w=True), "-I", "-B", copy, "swap", ROOT, str(os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=0x00000208)   # DETACHED_PROCESS, a group of its own


def swap(root, pid):
    """The whole swap. It runs the code of the OLD version, from a copy, so it also works when the new files can't be imported:
    wait for the window's process to end, back up, put the files in, start the new Orion, wait for its window. If anything of that fails, the old
    files come back and the old Orion starts and says why. swap.json is there from before the first file changes until the new window is open: when it
    is still there at a start, the swap was cut off, and everything goes back (unless _done says that nothing is left to do). Then it stays for a
    minute, to see whether the new Orion does."""
    global ROOT
    ROOT = root
    me, cut, job = _lock(0), os.path.exists(_here("swap.json")), _read("ready.json")
    if not me or kind() != "zip":
        return
    try:
        half = _load("swap.json")
    except OSError as e:
        return _box("Orion can't read how far its last update came (%s).\n\nClose what uses that file, or restart the PC, then start Orion again: it goes on by itself." % _plain(e))
    _sign(_back_text(half, cut) if cut else "Orion is starting again." if not job else "Orion is %s %s." % ("going back to" if job["back"] else "being updated to", job["to"]))
    if not _ended(pid, WAIT_END):
        _no_sign()
        if not cut:
            _anyway(_clean, "ready.json", "new")
            _keep(msg="Orion didn't close, so the update wasn't put in. Nothing was changed.")
        return _log("the window's program didn't end")
    commands = _quiet()
    try:
        if cut:
            raise Refused("The change to Orion %s was cut off" % half["to"] if half else "A change of version was cut off. Get Orion from its page once more")
        if not job:   # (at_start of a second Orion took it. The window has closed for it, so Orion has to open again)
            raise Refused("Orion was started a second time just as the update began, and that stopped it")
        if not commands:
            raise Refused("Another part of Orion didn't come to an end")
        half = _put_in(job)
        commands.close()   # from here on the new version's own commands may run
        new = _opens()
        if not new:
            commands = _lock(1, COMMANDS)
            raise Refused("Orion %s was put in, but its window didn't open" % job["to"])
    except Exception as e:
        return _undo(half, e, cut, (me, commands))
    _no_sign()
    _over()
    until = time.time() + WAIT_HELD
    while os.path.exists(_here("swap.json")) and time.time() < until:
        _over()
    _log("%s is in and its window is open" % job["to"])
    me.close()   # (nothing is locked while it only watches: the new Orion may update itself or go back right away)
    fell = not job["back"] and _fell(new)   # (an older version, to which somebody goes back, may not know closed() yet)
    _anyway(_clean, "watching")
    if not fell:
        return
    me = _lock(0)
    if not me or os.path.exists(_here("ready.json")):   # somebody has begun another change of version meanwhile
        return
    _sign(_back_text(half, cut))
    commands, half = _quiet(), dict(half, undo=True)
    try:
        _save(half, "swap.json")   # (without it a power cut from here on would leave files of both versions)
    except OSError:
        _no_sign()
        return _log("%s ended by itself, and it can't go back:\n%s" % (job["to"], traceback.format_exc()))
    _undo(half, Refused("Orion %s ended by itself a moment after its window had opened" % job["to"]), False, (me, commands))


def _quiet():
    """Waits until no command of Orion's is at work any more, and keeps new ones out. -> the lock, or None when one didn't end in time"""
    until = time.time() + WAIT_END
    commands = _lock(1, COMMANDS)
    while not commands and time.time() < until:
        time.sleep(0.5)
        commands = _lock(1, COMMANDS)
    return commands


def _undo(half, e, cut, locks):
    """Something went wrong: the version before comes back, opens, and says why."""
    _log("going back: " + (str(e) if isinstance(e, Refused) else traceback.format_exc()))
    half, why = half or _read("swap.json"), _plain(e).rstrip(".")
    lost = _lost(half)
    if lost:
        return _stay(half, why, lost, cut)
    _anyway(_clean, "opened")
    _anyway(_clean, "new")   # (makes room, if it was a full drive)
    if half:
        _sign(_back_text(half, cut))
        half["undo"] = True
        _anyway(_save, half, "swap.json")
        try:
            _take_back(half)
        except Exception as e2:
            _log(traceback.format_exc())
            _no_sign()
            return _box("Orion couldn't put its files back (%s).\n\nClose what uses them, or restart the PC, then start Orion again: it goes on by itself." % _plain(e2))
    for n in ("swap.json", "ready.json", "opened"):
        _anyway(_clean, n)
    _keep(msg="%s, so Orion %s is back. Your own files weren't touched." % (why, half["from"]) if half else why + "." + ("" if cut else " Nothing was changed."),
          **({"skip": half["to"]} if half and not half["back"] else {}))
    if os.path.exists(_here("swap.json")) and not _done(half):   # (at_start would send the next Orion back here, again and again)
        _no_sign()
        return _box("Another program holds a file of Orion's last update, so Orion can't open:\n%s\n\nRestart the PC, then start Orion again." % _here("swap.json"))
    for f in locks:
        if f:
            f.close()
    _till_open(_start())


def _lost(half):
    """What would have to come back from the backup, but isn't in it any more as it was."""
    return [n for n, h in (half.get("had") or {}).items() if not _same(_at(ROOT, n), h) and not _same(_at(_here(half["keep"], "files"), n), h, unsure=True)]


def _stay(half, why, lost, cut):
    """The version before can't come back, because something of its backup is lost. So the new one stays, if it's there as a whole, or can be (`new` still
    has its files), and if its window opens. If not, the person is told the way out, and the next start comes here again: then a whole Orion is there."""
    lost, now = "its backup isn't whole any more (%s)" % ", ".join(lost[:5] + ["..."] * (len(lost) > 5)), _whole(ROOT)
    files, source, new = half["files"], _here(*half["source"]), None
    _log("no way back: " + lost)
    try:
        if not now and all(_same(_at(ROOT, n), h) or _same(_at(source, n), h) for n, h in files.items()):
            _put(files, source, _without(half["had"], files))
            now, cut = half["to"], True
        if now and cut:   # (otherwise it's the one whose window just didn't open)
            _sign("Orion is being updated to %s." % now)
            _keep(msg="%s. Orion %s couldn't come back, because %s. You have Orion %s now." % (why, half["from"], lost, now))
            new = _opens()
    except Exception:
        _log(traceback.format_exc())
    _no_sign()
    if new:
        _over()
        _anyway(_clean, "watching")
        return _log("%s stays, and its window is open" % now)
    _box("%s, and Orion %s can't come back: %s.\n\nThe way out: get Orion from\n%s\nand copy everything from the folder in that zip over the old files in\n%s\n\n"
         "Then start Orion. Your mod list and settings stay." % (why, half["from"], lost, PAGE, ROOT))


def _whole(folder):
    """The version of the Orion in that folder, if every file that its own list names is there and as it was released. Else None."""
    files = _listed(folder)
    return version_of(folder) if files and all(_same(_at(folder, n), h) for n, h in files.items()) else None


def _done(half):
    """swap.json is still there. Is there nothing left to do all the same, and only that file couldn't be taken away? "in": the window of the new version has
    opened. "back": every file of the version before is in its place (again). "": there is."""
    if not half.get("had"):
        return ""
    try:
        with _patient(open, _here("opened"), "rb") as f:
            if not half.get("undo") and f.read().decode() == half["to"] == version_of(ROOT):
                return "in"
    except (OSError, ValueError):
        pass
    return "back" if all(_same(_at(ROOT, n), h) for n, h in half["had"].items()) and not [
        n for n in _without(half["files"], half["had"]) if os.path.exists(_at(ROOT, n))] else ""


def _over():
    """The new version is in. (In this order, and no further when one can't go: as long as swap.json is there, the mark has to be, too. See _done.)"""
    _anyway(_clean, "swap.json", "ready.json", "new", "opened")


def _put_in(job):
    """Backup first, then the files. -> what swap.json holds: all that _take_back needs"""
    new, now = job["files"], _listed(ROOT)
    had = {n: _sha_of(_at(ROOT, n)) for n in sorted(set(new) | set(now)) if os.path.isfile(_at(ROOT, n))}
    if os.path.exists(_here(job["keep"])):   # an older backup of that name stays, under another one
        os.rename(_here(job["keep"]), _here("%s-%s" % (job["keep"], time.strftime("%Y%m%d-%H%M%S"))))
    for n, h in had.items():
        _copy(_at(ROOT, n), _at(_here(job["keep"], "files"), n), h)
    _save({"version": job["from"], "files": had}, job["keep"], "before.json")
    half = dict(job, had=had)
    _clean("opened")
    _save(half, "swap.json")
    _put(new, _here(*job["source"]), _without(now, new))
    changed = [n for n, h in had.items() if now and h != now.get(n) and h != new.get(n)]
    msg = "Orion is %s now (it was %s)." % (job["to"], job["from"])
    if changed:
        msg += " You had changed %s: your version is in %s." % (", ".join(changed), _here(job["keep"], "files"))
    _anyway(_keep, msg=msg, skip=job["from"] if job["back"] else None)
    _log("%s -> %s: %d files%s" % (job["from"], job["to"], len(new), ", changed by the person: " + ", ".join(changed) if changed else ""))
    return half


def _without(names, others):
    """The names that aren't among the others. On Windows README.md and readme.md are the same file."""
    low = {n.lower() for n in others}
    return [n for n in names if n.lower() not in low]


def _take_back(half):
    if half.get("packages"):   # (first: _done takes "every file is back" for the end)
        _packages_back(_here(half["keep"], "files", "requirements.txt"))
    _put(half["had"], _here(half["keep"], "files"), _without(half["files"], half["had"]))
    _log("%s is back" % half["from"])


def _put(files, source, gone):
    """The one place where Orion's program files change: `files` ({name: sha256}) come from the folder `source`, those in `gone` go (the backup has them).
    All new files are written beside the old ones first, so a full drive or a missing right shows before anything is replaced."""
    wrong = [n for n in list(files) + gone if not program_file(n)]
    if wrong:
        raise Refused("%s isn't one of Orion's program files" % ", ".join(wrong[:5]))
    todo, n = [n for n, h in files.items() if _sha_of(_at(ROOT, n)) != h], ""
    try:
        for n in todo:
            _copy(_at(source, n), _at(ROOT, n) + BESIDE, files[n])
            _later(_at(ROOT, n) + BESIDE, _at(ROOT, n))
        for n in sorted(todo, key=lambda n: n in MUST):   # the program itself last
            _patient(os.replace, _at(ROOT, n) + BESIDE, _at(ROOT, n))
        for n in gone:
            if os.path.exists(_at(ROOT, n)):
                _patient(os.remove, _at(ROOT, n))
    except PermissionError:
        _log(traceback.format_exc())
        raise Refused("%s can't be changed: another program uses it, or Orion may not write in its folder" % n)
    finally:
        for n in list(files) + gone:   # (all of them: a swap that was cut off while writing beside leaves some)
            if os.path.exists(_at(ROOT, n) + BESIDE):
                _patient(os.remove, _at(ROOT, n) + BESIDE)
    bad = [n for n, h in files.items() if _sha_of(_at(ROOT, n)) != h] + [n for n in gone if os.path.exists(_at(ROOT, n))]
    if bad:
        raise OSError("%s isn't as it should be afterwards" % ", ".join(bad[:5]))


def _later(new, old):
    """Python knows its compiled copy of a file by the file's size and second. Two versions of it that were written within one second (one that ends at
    once, and the one before back again) would be mixed up, so the second one gets another time."""
    try:
        at = int(os.stat(new).st_mtime)
        if at == int(os.stat(old).st_mtime):
            os.utime(new, (at + 1, at + 1))
    except OSError:   # (mostly: the old one isn't there)
        pass


def _copy(src, dst, want):
    with open(src, "rb") as f:
        b = f.read()
    if _sha(b) != want:
        raise OSError("%s changed in the meantime" % src)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "wb") as f:
        f.write(b)
        f.flush()
        os.fsync(f.fileno())


def _ended(pid, seconds):
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000, False, pid)   # SYNCHRONIZE: only to wait for it
    if not h:
        return True
    try:
        return k.WaitForSingleObject(ctypes.c_void_p(h), int(seconds * 1000)) == 0
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def _start(*args):
    return subprocess.Popen([_python(w=True), os.path.join(ROOT, "app", "Orion.pyw"), *args])


def _opens():
    """Starts the new Orion and waits for the mark that opened() writes. Without one in time it is ended (it was started here). -> the program, or None"""
    _anyway(_mark, "watching")
    p, until = _start("--updated"), time.time() + WAIT_OPEN
    while time.time() < until and p.poll() is None and not os.path.exists(_here("opened")):
        time.sleep(0.2)
    if os.path.exists(_here("opened")):
        return p
    if p.poll() is None:
        p.kill()
        p.wait(10)


def _mark(name):
    with open(_here(name), "w") as f:
        f.write(version_of(ROOT) or "?")


def _fell(p):
    """Did the new Orion end by itself within a minute after its window had opened? When the person closes the window, closed() takes "watching" away first.
    (So an end with an error while it closes down isn't taken for one, nor is the end of everything when Windows shuts down.)"""
    until = time.time() + WAIT_FALL
    while time.time() < until and os.path.exists(_here("watching")):
        if p.poll() is not None:
            return p.returncode != 0 and os.path.exists(_here("watching")) and not ctypes.windll.user32.GetSystemMetrics(0x2000)   # SM_SHUTTINGDOWN
        time.sleep(0.2)
    return False


# ---------------------------------------------------------------- the small window while no window of Orion's is there

def _back_text(half, cut):
    return "%s, so Orion %s is being put back." % ("The last update was cut off" if cut else "That didn't work", half.get("from") or "")


def _sign(text):
    """Shows it with this text, in the place of the one before. It belongs to a thread of this program, so it's gone as soon as that ends, however it does.
    When it can't be shown, everything goes on without it."""
    def run():
        try:
            _show(text, made)
        except Exception:
            _log(traceback.format_exc())
        finally:
            made.set()
    if _says[0] == text and _sign_there():
        return
    _no_sign()
    _says[0], made = text, threading.Event()
    threading.Thread(target=run, daemon=True).start()
    made.wait(3)


def _sign_there():
    """Its handle, whichever of Orion's programs shows it. None: there is none."""
    find = ctypes.WinDLL("user32").FindWindowW
    find.restype = ctypes.c_void_p
    return find(ctypes.c_wchar_p(SIGN), None)


def _no_sign():
    """Takes it away, whoever shows it. (A thread that hasn't made its window yet looks at _says first.)"""
    _says[0], found, u = None, [None], ctypes.WinDLL("user32")
    u.FindWindowExW.restype = ctypes.c_void_p
    while len(found) < 9 and (found[-1] or len(found) == 1):
        found.append(u.FindWindowExW(None, ctypes.c_void_p(found[-1]), ctypes.c_wchar_p(SIGN), None))
    for h in found:
        if h:
            u.PostMessageW(ctypes.c_void_p(h), 0x10, None, None)   # WM_CLOSE


def _till_open(p):
    """It stays until the window of the Orion that was started again is there (opened() takes it away then), that program has ended, or the time is over."""
    until = time.time() + WAIT_OPEN
    while p and p.poll() is None and time.time() < until and _sign_there():
        time.sleep(0.2)
    _no_sign()


def _show(text, made):
    """One plain window in Windows' own colours, with Orion's icon, in the middle of the screen the mouse is on. Nothing in it can be pressed."""
    P, I, U, S = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_wchar_p
    words = text + "\nIt opens by itself when that's done. This can take a minute."

    class Class(ctypes.Structure):
        _fields_ = [("style", U), ("proc", P), ("extra", I * 2), ("module", P), ("icon", P), ("cursor", P), ("brush", P), ("menu", S), ("name", S)]

    class Point(ctypes.Structure):
        _fields_ = [("x", I), ("y", I)]
    u, g, k = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
    for fn, *kinds in ((k.GetModuleHandleW, P, S), (u.LoadImageW, P, P, S, U, I, I, U), (u.LoadIconW, P, P, P), (u.LoadCursorW, P, P, P), (u.RegisterClassW, ctypes.c_ushort, P),
                       (u.CreateWindowExW, P, U, S, S, U, I, I, I, I, P, P, P, P), (u.GetDC, P, P), (g.GetDeviceCaps, I, P, I), (g.SelectObject, P, P, P),
                       (g.CreateFontW, P, I, I, I, I, I, U, U, U, U, U, U, U, U, S), (u.DrawTextW, I, P, S, I, P, U), (u.ReleaseDC, I, P, P),
                       (u.MonitorFromPoint, P, Point, U), (u.GetMonitorInfoW, I, P, P), (u.AdjustWindowRectEx, I, P, U, I, U), (u.ShowWindow, I, P, I),
                       (u.SendMessageW, P, P, U, P, P), (u.UpdateWindow, I, P), (u.IsWindow, I, P), (u.DestroyWindow, I, P), (u.GetMessageW, I, P, P, U, U),
                       (u.DispatchMessageW, P, P)):
        fn.restype, fn.argtypes = kinds[0], kinds[1:]
    u.SetProcessDPIAware()
    dc, here = u.GetDC(None), k.GetModuleHandleW(None)
    edge, icon, gap, letters, widest = (n * g.GetDeviceCaps(dc, 88) // 96 for n in (20, 32, 16, 16, 460))   # LOGPIXELSX: the person's scale
    font, size = g.CreateFontW(-letters, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI"), (I * 4)(0, 0, widest, 0)
    g.SelectObject(dc, font)
    u.DrawTextW(dc, words, -1, size, 0x0C10)   # DT_CALCRECT, DT_NOPREFIX, DT_WORDBREAK
    u.ReleaseDC(None, dc)
    wide, high = size[2], max(size[3], icon)
    picture = u.LoadImageW(None, os.path.join(ROOT, "app", "icon.ico"), 1, icon, icon, 0x10) or u.LoadIconW(None, 32516)   # (IDI_INFORMATION)
    u.RegisterClassW(ctypes.byref(Class(0, ctypes.cast(u.DefWindowProcW, P), (I * 2)(), here, picture, u.LoadCursorW(None, 32512), 16, None, SIGN)))   # COLOR_BTNFACE + 1
    style, r = 0x00C00000, (I * 4)(0, 0, edge * 2 + icon + gap + wide, edge * 2 + high)   # WS_CAPTION
    u.AdjustWindowRectEx(r, style, 0, 0)
    w, h = r[2] - r[0], r[3] - r[1]
    at, screen = Point(), (I * 10)(40)   # (MONITORINFO: its size, the whole screen, the part without the taskbar, a flag)
    u.GetCursorPos(ctypes.byref(at))
    u.GetMonitorInfoW(u.MonitorFromPoint(at, 1), screen)
    top = u.CreateWindowExW(0, SIGN, "Orion", style, (screen[5] + screen[7] - w) // 2, (screen[6] + screen[8] - h) // 2, w, h, None, None, here, None)
    if not top:
        raise OSError("the small window can't be made")
    u.SendMessageW(u.CreateWindowExW(0, "STATIC", None, 0x50000003, edge, edge, icon, icon, top, None, here, None), 0x170, picture, None)   # SS_ICON, STM_SETICON
    u.SendMessageW(u.CreateWindowExW(0, "STATIC", words, 0x50000080, edge + icon + gap, edge, wide, high, top, None, here, None), 0x30, font, None)   # SS_NOPREFIX, WM_SETFONT
    made.set()
    if _says[0] != text:   # (it was taken away again before it was there)
        u.DestroyWindow(top)
        return
    u.ShowWindow(top, 1)
    u.UpdateWindow(top)
    msg = ctypes.create_string_buffer(64)
    while u.IsWindow(top) and u.GetMessageW(msg, None, 0, 0) > 0:
        u.DispatchMessageW(msg)


# ---------------------------------------------------------------- what the programs call

def opened():
    """The window is there and its page works. After a swap that is what the swap waits for; at any other start there's time to tidy up."""
    if not ENABLED:
        return
    _anyway(_no_sign)
    if os.path.exists(_here("swap.json")):
        _mark("opened")
    else:
        threading.Thread(target=_anyway, args=(_tidy,), daemon=True).start()


def closed():
    """The person has closed the window, and Orion ends now. (Right after a swap an end without this means that the new version fell over: see _fell.)"""
    _anyway(_clean, "watching")


def at_start():
    """Orion.pyw calls this before it loads anything else. Nearly always there's nothing to do."""
    if not ENABLED or not (os.path.exists(_here("swap.json")) or os.path.exists(_here("ready.json"))):
        return
    try:
        me = _lock(0)
    except OSError:   # (no locks there, so no swap either)
        return
    if not me:   # a swap is at work
        if "--updated" in sys.argv and os.path.exists(_here("swap.json")):   # and this is the start it waits for
            if not _anyway(_sign_there):   # (the swap of 1.3.1 shows nothing)
                _anyway(_sign, "Orion is being updated to %s." % version_of(ROOT))
            return
        link = _hold_link()
        _box("Orion is being updated. It opens by itself in a moment%s." % ("" if link is None else ", and then it gets the mod from gta6-mods.fr" if link else
                                                                              ". Press Install with 6Mods once more then"))
        sys.exit(0)
    me.close()
    if not os.path.exists(_here("swap.json")):   # got ready, but the window was closed before the restart
        return _anyway(_clean, "ready.json", "new", "try")
    half = _read("swap.json")
    done = _done(half)
    if done:
        if done == "back":   # (nothing is replaced then, only what lay beside goes)
            _anyway(_put, half["had"], _here(half["keep"], "files"), _without(half["files"], half["had"]))
        _over()
        if done == "back" and not half.get("undo") and not os.path.exists(_here("swap.json")):
            _keep(msg="The change to Orion %s was cut off, so you still have Orion %s." % (half["to"], half["from"]))
        return
    _hold_link()
    if half and not _lost(half):
        _anyway(_clean, "new")   # (makes room, if it was a full drive)
    try:
        _start_swap()   # cut off: the copy of the old version puts everything back and starts Orion
    except OSError as e:
        _box("The last update of Orion was cut off, and putting the version before back can't begin (%s).\n\nMake room on the drive, then start Orion again." % _plain(e))
    sys.exit(0)


def _hold_link():
    """Somebody has pressed "Install with 6Mods" on gta6-mods.fr, and the Orion that got the link ends right away. It waits where gta6tools.link_drop puts
    such links, for the next window. (gta6tools.py itself may just be changing.) -> is it there? None: there was none"""
    link = next((a for a in sys.argv[1:] if re.match(r"(?i)(gta6mods|sixmods):", a)), None)
    if not link:
        return None
    p = os.path.join(os.path.dirname(_here()), "links", "%d-%d.json" % (time.time() * 1000, os.getpid()))
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"url": link}, f)
        os.replace(p + ".tmp", p)
        return True
    except OSError as e:
        _log("the link from gta6-mods.fr couldn't be kept: %s" % e)
        return False


def _tidy():
    """Backups take room. The newest two stay, and the one that Go back needs. Of the others only those go in which nothing but Orion is: see _only_orion."""
    found = []
    for name in os.listdir(_here()) if os.path.isdir(_here()) else ():
        if re.fullmatch(r"(before|undone)-\d+\.\d+\.\d+(-\d{8}-\d{6})?", name) and os.path.isfile(_here(name, "before.json")):
            found.append((os.path.getmtime(_here(name, "before.json")), name))
    for _, name in sorted(found, reverse=True)[BACKUPS:]:
        files, folders = _only_orion(name) if name != "before-%s" % version_of(ROOT) else ([], [])
        for p in files:
            os.remove(p)
        for p in folders:
            os.rmdir(p)
        if files:
            _log("the old backup %s was removed, the newest %d stay" % (name, BACKUPS))


def _only_orion(name):
    """-> (its files, its folders), each in the order in which they can go, if that backup is exactly what _put_in makes of an Orion nobody changed. Anything
    else (a file more, a program file the person had changed, a link to somewhere else): ([], []), and it isn't touched."""
    top, listed = _here(name), _listed(_here(name, "files"))
    had = _read(name, "before.json").get("files")
    if not listed or not isinstance(had, dict) or any(listed.get(n) != h for n, h in had.items()):
        return [], []
    want, files, folders = {os.path.normcase(_at(_here(name, "files"), n)): h for n, h in had.items()}, [], []
    for folder, inside, names in os.walk(top):
        if os.lstat(folder).st_file_attributes & 0x400 or any(os.lstat(os.path.join(folder, x)).st_file_attributes & 0x400 for x in inside + names):   # a link
            return [], []
        folders.insert(0, folder)
        files += [os.path.join(folder, x) for x in names]
    last = [_here(name, "files", FILES), _here(name, "before.json")]   # (if it's interrupted, the next time still knows what this is)
    for p in files:
        if p != last[1] and not _same(p, want.get(os.path.normcase(p), "-")):
            return [], []
    return [p for p in files if p not in last] + last, folders


def command():
    """gta6tools.py calls this before it does what was typed. -> "", or why not now. No swap begins until that program has ended."""
    global _command
    if not ENABLED:
        return ""
    try:
        _command = _lock(os.getpid())
    except OSError:   # (no lock file can be written there: then there's no swap either)
        return ""
    if _command and (not os.path.exists(_here("swap.json")) or _done(_read("swap.json"))):
        return ""
    return "Orion is being updated. Start Orion, wait for its window, then try again."


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "swap":
        try:
            swap(sys.argv[2], int(sys.argv[3]))
        except Exception:
            _log(traceback.format_exc())
            raise
