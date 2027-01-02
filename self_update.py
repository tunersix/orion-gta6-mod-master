"""Orion updates itself: it looks for a new release on GitHub, checks it, tries it, puts it in, and takes it back when it doesn't work.

Standard library only, and nothing of Orion's is imported: the swap is done by a copy of this file, in a process of its own, while the window is
closed (see swap). Two kinds of places are written to: state\\self-update, and Orion's own program files, those only in _put.

What every later version must keep, because the version before it relies on it:
  - the release's file is Orion-<version>.zip, with one folder Orion-<version>/ in it, and in that orion-files.json:
    {"version": "1.3.1", "files": {"app/Orion.pyw": "<sha256>", ...}} with every file but itself;
  - app\\Orion.pyw --check loads everything, opens nothing, prints its version and ends with 0;
  - app\\Orion.pyw --updated is the first start after a swap, and opened() is called when its window is there.
"""
import ctypes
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
WAIT_END, WAIT_OPEN = 120, 120   # seconds the swap waits for the old program to end, and for the new one's window
MAX_ZIP, MAX_FILE, MAX_ALL, MAX_COUNT = 30 << 20, 10 << 20, 60 << 20, 1000
ROOT = os.path.dirname(os.path.abspath(__file__))   # Orion's folder (the swap runs from a copy and gets it told)
BESIDE = ".orion-new"   # a new file waits beside the old one under this name
COMMANDS = 0x7FFFFFF0   # how many bytes of the lock file belong to commands
NO_WINDOW = 0x08000000
_JOB = threading.Lock()   # one install() or go_back() at a time
_KEPT = threading.RLock()   # look.json
_command = None


class Refused(Exception):
    """Not done, and why, in words for the person."""


# ---------------------------------------------------------------- places and small helpers

def _here(*p):
    """A path in state\\self-update."""
    return os.path.join(os.path.abspath(os.environ.get("ORION_HOME") or ROOT), "state", "self-update", *p)


def _at(top, name):
    return os.path.join(top, *name.split("/"))


def _read(*p):
    try:
        with _patient(open, _here(*p), "rb") as f:
            d = json.loads(f.read())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d, *p):
    os.makedirs(os.path.dirname(_here(*p)), exist_ok=True)
    with open(_here(*p) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    _patient(os.replace, _here(*p) + ".tmp", _here(*p))


def _clean(*names):
    """Takes away what this file made itself: an unpacked package, a job, a mark. Backups stay."""
    for n in names:
        if os.path.isdir(_here(n)):
            shutil.rmtree(_here(n), ignore_errors=True)
        elif os.path.exists(_here(n)):
            _patient(os.remove, _here(n))


def _patient(fn, *args):
    """A virus scanner may hold a file for a moment: try for 3 seconds."""
    for i in range(20):
        try:
            return fn(*args)
        except PermissionError:
            if i == 19:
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
        k = _read("look.json")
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


def _keep(**new):
    with _KEPT:
        _save(dict(_read("look.json"), **new), "look.json")


def _status():
    k, v = _read("look.json"), version_of(ROOT) or "?"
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
        out = _status()
        out["msg"] = _read("look.json").get("msg")
        if out["msg"]:
            _keep(msg=None)
    return out


def skip(version):
    """Don't offer this version again (a later one will be). "" takes it back."""
    _keep(skip=version or None)
    return {"ok": True, "msg": "Orion %s won't be offered again. The next version will." % version if version else "Skipped versions are offered again."}


# ---------------------------------------------------------------- getting a version ready (while the window is open: nothing of Orion's changes yet)

def _no(msg):
    return {"ok": False, "msg": msg, "restart": False}


def _guarded(fn):
    """One at a time, and every way it can fail becomes a sentence."""
    if kind() != "zip":
        return _no("This copy is a git clone: use git pull." if kind() == "git" else "This Orion is your own build: a public version would replace it.")
    if os.path.exists(_here("swap.json")):
        return _no("The last update isn't finished yet. Close Orion and open it again.")
    if not _JOB.acquire(blocking=False):
        return _no("An update is already under way.")
    try:
        return fn()
    except Exception as e:
        if not isinstance(e, (Refused, OSError)):
            _log(traceback.format_exc())
        _clean("ready.json", "new", "try")
        _log("not done: " + _plain(e))
        return _no("Nothing was changed. " + _plain(e))
    finally:
        _JOB.release()


def install(progress=None):
    """Download, check, unpack beside, try. Then restart() can put it in. progress(text, 0..1 or None)"""
    say = progress or (lambda *a: None)

    def run():
        # size and checksum are GitHub's, as the last look kept them in look.json. That file is as safe as the program files beside it, not safer
        now, rel = version_of(ROOT), _read("look.json").get("latest") or {}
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
        return _prepare(lambda *a: None, now, old["version"], source, old["files"], "undone-%s" % now, True)
    return _guarded(run)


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
    if half:
        kept = _here(half["keep"], "files", "self_update.py")
        old = kept if os.path.exists(kept) and _sha_of(kept) == half["had"].get("self_update.py") else old
    _copy(old, copy, _sha_of(old))
    subprocess.Popen([_python(w=True), "-I", "-B", copy, "swap", ROOT, str(os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=0x00000208)   # DETACHED_PROCESS, a group of its own


def swap(root, pid):
    """The whole swap. It runs the code of the OLD version, from a copy, so it also works when the new files can't be imported:
    wait for the window's process to end, back up, put the files in, start the new Orion, wait for its window. If anything of that fails, the old
    files come back and the old Orion starts and says why. swap.json is there from before the first file changes until the new window is open: when it
    is still there at a start, the swap was cut off, and everything goes back."""
    global ROOT
    ROOT = root
    me, cut, job = _lock(0), os.path.exists(_here("swap.json")), _read("ready.json")
    if not me or kind() != "zip":
        return
    half = _read("swap.json")
    if not _ended(pid, WAIT_END):
        if not cut:
            _clean("ready.json", "new")
            _keep(msg="Orion didn't close, so the update wasn't put in. Nothing was changed.")
        return _log("the window's program didn't end")
    until = time.time() + WAIT_END
    commands = _lock(1, COMMANDS)
    while not commands and time.time() < until:
        time.sleep(0.5)
        commands = _lock(1, COMMANDS)
    try:
        if cut:
            raise Refused("The change to Orion %s was cut off" % half["to"] if half else "A change of version was cut off. Get Orion from its page once more")
        if not job:   # (at_start of a second Orion took it. The window has closed for it, so Orion has to open again)
            raise Refused("Orion was started a second time just as the update began, and that stopped it")
        if not commands:
            raise Refused("Another part of Orion didn't come to an end")
        half = _put_in(job)
        commands.close()   # from here on the new version's own commands may run
        if not _opens():
            commands = _lock(1, COMMANDS)
            raise Refused("Orion %s was put in, but its window didn't open" % job["to"])
    except Exception as e:
        _log("going back: " + (str(e) if isinstance(e, Refused) else traceback.format_exc()))
        half = half or _read("swap.json")
        _anyway(_clean, "new")   # (makes room, if it was a full drive)
        try:
            if half:
                _take_back(half)
        except Exception as e2:
            _log(traceback.format_exc())
            return _box("Orion couldn't put its files back (%s).\n\nClose what uses them, or restart the PC, then start Orion again: it goes on by itself." % _plain(e2))
        why = _plain(e).rstrip(".")
        _anyway(_clean, "swap.json", "ready.json", "opened")
        _anyway(_keep, msg="%s, so Orion %s is back. Your own files weren't touched." % (why, half["from"]) if half else why + "." + ("" if cut else " Nothing was changed."),
                **({"skip": half["to"]} if half and not half["back"] else {}))
        _start()
    else:
        _clean("swap.json", "ready.json", "new", "opened")
        _log("%s is in and its window is open" % job["to"])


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
    _put(half["had"], _here(half["keep"], "files"), _without(half["files"], half["had"]))
    if half.get("packages"):
        _packages_back(os.path.join(ROOT, "requirements.txt"))
    _clean("swap.json")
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
    """Starts the new Orion and waits for the mark that opened() writes. Without one in time it is ended (it was started here)."""
    p, until = _start("--updated"), time.time() + WAIT_OPEN
    while time.time() < until and p.poll() is None and not os.path.exists(_here("opened")):
        time.sleep(0.2)
    good = os.path.exists(_here("opened"))
    if not good and p.poll() is None:
        p.kill()
        p.wait(10)
    return good


# ---------------------------------------------------------------- what the programs call

def opened():
    """The window is there and its page works. Only a first start after a swap has anything to do here."""
    if ENABLED and os.path.exists(_here("swap.json")):
        with open(_here("opened"), "w") as f:
            f.write(version_of(ROOT) or "?")


def at_start():
    """Orion.pyw calls this before it loads anything else. Nearly always there's nothing to do."""
    if not ENABLED or not (os.path.exists(_here("swap.json")) or os.path.exists(_here("ready.json"))):
        return
    try:
        me = _lock(0)
    except OSError:   # (no locks there, so no swap either)
        return
    if not me:   # a swap is at work
        if "--updated" in sys.argv and os.path.exists(_here("swap.json")):
            return   # and this is the start it waits for
        _box("Orion is being updated. It opens by itself in a moment.")
        sys.exit(0)
    me.close()
    if not os.path.exists(_here("swap.json")):   # got ready, but the window was closed before the restart
        return _anyway(_clean, "ready.json", "new", "try")
    _anyway(_clean, "new")   # (makes room, if it was a full drive)
    try:
        _start_swap()   # cut off: the copy of the old version puts everything back and starts Orion
    except OSError as e:
        _box("The last update of Orion was cut off, and putting the version before back can't begin (%s).\n\nMake room on the drive, then start Orion again." % _plain(e))
    sys.exit(0)


def command():
    """gta6tools.py calls this before it does what was typed. -> "", or why not now. No swap begins until that program has ended."""
    global _command
    if not ENABLED:
        return ""
    try:
        _command = _lock(os.getpid())
    except OSError:   # (no lock file can be written there: then there's no swap either)
        return ""
    if _command and not os.path.exists(_here("swap.json")):
        return ""
    return "Orion is being updated. Start Orion, wait for its window, then try again."


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "swap":
        try:
            swap(sys.argv[2], int(sys.argv[3]))
        except Exception:
            _log(traceback.format_exc())
            raise
