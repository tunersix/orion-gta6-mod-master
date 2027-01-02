"""Orion's backend: mod manager, update checker, new-mod finder, runner news, achievements fixer.

The desktop app, Orion (app\\Orion.pyw), uses these functions; they also work from the command line:
  py gta6tools.py updates           check the tracked mods (tracked.json) for new releases
  py gta6tools.py newmods           look on GitHub and GTAHub for gameplay mods you haven't seen
  py gta6tools.py runners           newest releases of the runners people actually use (PortWatch list)
  py gta6tools.py achievements      show achievement progress and any mass unlocks
  py gta6tools.py achievements fix  undo mass unlocks (game must be closed)
  py gta6tools.py achievements undo put back the file from before the last fix
  py gta6tools.py watch <link>      add a mod's GitHub or GTAHub page to the update checker
  py gta6tools.py unwatch <name>    take a watch-only mod off the list
  py gta6tools.py vise-fix          re-apply the VISE car-hook fix (keeps SixM car spawns working)
  py gta6tools.py dstorage          show whether Vodka's file cache matches the read-time patch mods that are on
  py gta6tools.py dstorage sync     ...and move it aside if it doesn't (game closed)
  py gta6tools.py paths             show the configured folders and whether they look right
  py gta6tools.py paths detect      fill in the folders that can be found automatically
  py gta6tools.py paths set <key> <folder>   set one folder (keys: see "paths")
  py gta6tools.py launchers                  your launchers, their folders, and which one is the main one
  py gta6tools.py launchers main <id>        make another launcher the main one (game closed)
  py gta6tools.py launchers undo             take the last change of main launcher back
  py gta6tools.py launchers add <exe> [name]            add a launcher Orion doesn't know yet
  py gta6tools.py launchers set <id> <place> <folder>   where it keeps things (places: home, mods, asi, vise, loader)
  py gta6tools.py launchers remove <id>      forget a launcher you added
  py gta6tools.py badges            the full-detail car packs' badge textures and Orion's rebuilt stores
  py gta6tools.py badges rebuild    rebuild those stores in the loader's rpf folder now (game closed)
  py gta6tools.py cars-check        check every installed car pack's models against the game's 64 KB rule
  py gta6tools.py cars-check --fix  ...and pad the ones that break it (game closed; originals kept)
  py gta6tools.py zft-check <file>...   the 64 KB check of single streamed model files

Your data (tracked.json, state\\, reports\\, backups\\, mod-backups\\) lives next to this file, or in the
folder the ORION_HOME environment variable names.
"""
import contextlib
import ctypes
import ctypes.wintypes as wt
import datetime as dt
import email.message
import hashlib
import html
import io
import json
import filecmp
import functools
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:   # (run with py -I, or loaded by its path, this file doesn't find the ones beside it)
    sys.path.append(HERE)
import cnf_launcher as CNF  # noqa: E402
DATA = os.path.abspath(os.environ.get("ORION_HOME") or HERE)   # where your own data lives (never in the code folder's git)
TRACKED = os.path.join(DATA, "tracked.json")
STATE = os.path.join(DATA, "state")
REPORTS = os.path.join(DATA, "reports")
BACKUPS = os.path.join(DATA, "backups")
ACH_BACKUPS = os.path.join(BACKUPS, "achievements")
UPDATES_CACHE = os.path.join(STATE, "updates.json")
MODS_CACHE = os.path.join(STATE, "mods.json")
SEEN_MODS = os.path.join(STATE, "seen-mods.json")
RUNNERS_CACHE = os.path.join(STATE, "runners.json")
SEEN_RUNNERS = os.path.join(STATE, "seen-runners.json")
SETTINGS = os.path.join(STATE, "settings.json")
GOOD = os.path.join(STATE, "achievements-good.txt")
VERSION = "1.4.0"
UA = "Orion/%s (mod update checker)" % VERSION   # generic: no personal contact details
GTAHUB = "https://git.gtahub.st"
GTA6FR = "https://gta6-mods.fr"  # a WordPress mod site: its REST list of mods, and each mod's page for the version
GTA6FR_LINK = r"https?://(www\.)?gta6-mods\.fr/(?:[a-z]{2}(?:-[a-z]{2})?/)?([a-z0-9][a-z0-9-]*)/?"
VM6 = "https://vicemods6.com"  # Vice Mods VI: its sitemap lists every mod; the mod pages carry version + dates (robots: no /api/, /files/)
VM6_LINK = r"https?://(www\.)?vicemods6\.com/mods/([^/\s#?]+)/([^/\s#?]+)"
LC = "https://libertycity.net"  # LibertyCity: the GTA 6 file listing pages carry each file's details (schema.org data)
LC_LINK = r"https?://(www\.)?libertycity\.net/files/gta-6/(\d+-[a-z0-9-]+)\.html"
PORTWATCH = "https://portwatch-vi.xyz/data/community.json"   # (its GitHub copy stopped on 2026-12-11)
PORTWATCH_PAGE = "https://portwatch-vi.xyz/lab/"
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: no console flashes when run from the app
RATE = {"github_remaining": None, "github_reset": None}
FILE_LOCK = threading.RLock()

for _d in (STATE, REPORTS, BACKUPS, ACH_BACKUPS):
    os.makedirs(_d, exist_ok=True)


# ---------------------------------------------------------------- helpers

def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat()


_LOOK = threading.local()


@contextlib.contextmanager
def one_look():
    """While the list is made, each folder is read once instead of asking Windows about every file in it (this thread only).
    Only for looking: code that changes files asks Windows itself."""
    if getattr(_LOOK, "seen", None) is not None:
        yield
        return
    _LOOK.seen = {}
    try:
        yield
    finally:
        _LOOK.seen = None


def _seen(path):
    """What this look's folder listing says about a path: its entry, None (not there), or False (ask Windows)."""
    seen = getattr(_LOOK, "seen", None)
    d, n = os.path.split(path)
    if seen is None or not d or not n or n[-1] in ". " or "~" in n or not n.isascii():
        return False
    if d not in seen:
        try:
            with os.scandir(d) as it:
                seen[d] = {e.name.lower(): e for e in it}
        except (FileNotFoundError, NotADirectoryError):
            seen[d] = {}
        except OSError:
            seen[d] = None
    if seen[d] is None:
        return False
    e = seen[d].get(n.lower())
    return False if e and e.stat(follow_symlinks=False).st_file_attributes & 0x400 else e   # (a link: Windows follows it)


def exists(path):
    e = _seen(path)
    return os.path.exists(path) if e is False else e is not None


def stat(path):
    """Size and times (no file number or link count: those need os.stat)."""
    e = _seen(path)
    return e.stat(follow_symlinks=False) if e else os.stat(path)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def save_json(path, data):
    with FILE_LOCK:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)


def _p(progress, msg):
    if progress:
        progress(msg)


def short_err(e):
    s = str(e)
    if isinstance(e, urllib.error.HTTPError):
        s = "HTTP %s" % e.code + (
            " (GitHub's hourly limit; try again later)" if e.code in (403, 429) and "api.github.com" in (e.filename or "") else
            " (the site turned it away; try again later)" if e.code in (403, 429) else
            " (that page is gone)" if e.code in (404, 410) else " (taken down)" if e.code == 451 else
            " (the site is having trouble; try again later)" if e.code >= 500 else "")
    return s[:160]


def _note_rate(url, headers):
    if "api.github.com" in url and headers is not None and headers.get("X-RateLimit-Remaining") is not None:
        RATE["github_remaining"] = int(headers.get("X-RateLimit-Remaining"))
        RATE["github_reset"] = int(headers.get("X-RateLimit-Reset") or 0)


GH_ETAGS = os.path.join(STATE, "github-etags.json")
_etag_lock = threading.Lock()
_etags = None


def _etag_cache():
    global _etags
    if _etags is None:
        _etags = load_json(GH_ETAGS, {})
    return _etags


# ---- being a polite client of the mod sites
# A minimum gap between two requests to the same site, and paths the sites ask programs to stay off
# (vicemods6.com's robots rules: no /api/ or /files/; libertycity.net's /go/ download redirects are for people).
HOST_GAP = {"gta6-mods.fr": 1.0, "vicemods6.com": 1.5, "libertycity.net": 2.0, "git.gtahub.st": 0.5,
            "api.github.com": 0.2, "github.com": 0.5, "raw.githubusercontent.com": 0.2}
NO_ROBOTS = {"vicemods6.com": ("/api/", "/files/"), "libertycity.net": ("/go/",)}
_host_lock = threading.Lock()
_host_last = {}


def _site(host):
    host = (host or "").lower()
    return next((h for h in set(HOST_GAP) | set(NO_ROBOTS) if host == h or host.endswith("." + h)), host)


def polite(url):
    """Refuse paths a site keeps programs off, and wait so one site never gets requests back to back."""
    u = urllib.parse.urlparse(url)
    site = _site(u.hostname)
    path = (u.path or "/").lower()
    if any(path.startswith(p) or ("/" + p.strip("/") + "/") in path for p in NO_ROBOTS.get(site, ())):
        raise ValueError("%s asks programs not to fetch %s: open it in your browser instead" % (site, u.path))
    gap = HOST_GAP.get(site, 0.3)
    with _host_lock:
        wait = _host_last.get(site, 0) + gap - time.time()
        _host_last[site] = max(time.time(), _host_last.get(site, 0) + gap)
    if wait > 0:
        time.sleep(wait)


def _still_latest(url, body):
    """At GitHub's hourly limit: is the release list kept from an earlier check still current? The project's own
    releases/latest page answers that without the limit."""
    m = re.match(r"https://api\.github\.com/repos/([^/]+/[^/]+)/releases", url)
    if not m:
        return False
    page = "https://github.com/%s/releases/latest" % m.group(1)
    try:
        polite(page)
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")   # (see http_get's end)
        r = subprocess.run([curl, "-sSfL", "--max-time", "25", "-A", UA, "-o", "NUL", "-w", "%{url_effective}", page],
                           capture_output=True, text=True, timeout=40, creationflags=0x08000000)
        tag = urllib.parse.unquote(r.stdout.strip().partition("/releases/tag/")[2]) if r.returncode == 0 else ""
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return bool(tag) and json.dumps(tag) in re.sub(r'"tag_name"\s*:\s*', '"tag_name":', body)


def http_get(url, accept="application/vnd.github+json"):
    polite(url)
    headers = {"User-Agent": UA, "Accept": accept}
    token = os.environ.get("GITHUB_TOKEN") or secret("github_token")
    if token and "api.github.com" in url:
        headers["Authorization"] = "Bearer " + token
    # GitHub answers "not changed" (304) to a repeat question without counting it against the hourly limit
    cacheable = "api.github.com/repos/" in url
    if cacheable:
        with _etag_lock:
            hit = _etag_cache().get(url)
        if hit:
            headers["If-None-Match"] = hit[0]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            _note_rate(url, r.headers)
            body = r.read().decode("utf-8", "replace")
            if cacheable and r.headers.get("ETag"):
                with _etag_lock:
                    c = _etag_cache()
                    c[url] = [r.headers["ETag"], body]
                    save_json(GH_ETAGS, c)
            return body
    except urllib.error.HTTPError as e:
        _note_rate(url, e.headers)
        if e.code == 304 and cacheable and hit:
            return hit[1]
        if e.code in (403, 429) and cacheable and hit and _still_latest(url, hit[1]):
            return hit[1]
        raise
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
    # Python's certificate check trips on some newer certificate chains (GTAHub's); Windows' own
    # curl.exe verifies with the Windows certificate store instead. Still a full certificate check.
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    fd, hdr = tempfile.mkstemp(prefix="http-", suffix=".headers", dir=STATE)
    os.close(fd)
    cmd = [curl, "-sS", "-L", "--max-time", "25", "-D", hdr]
    for k, v in headers.items():
        if k != "Authorization":   # never put the token on a command line (other programs can read those)
            cmd += ["-H", "%s: %s" % (k, v)]
    stdin = None
    if headers.get("Authorization"):   # curl reads it from its standard input instead
        cmd += ["--config", "-"]
        stdin = ('header = "Authorization: %s"\n' % headers["Authorization"].replace("\\", "").replace('"', "")).encode("utf-8")
    try:
        out = subprocess.run(cmd + [url], input=stdin, capture_output=True, timeout=40, creationflags=NO_WINDOW)
        with open(hdr, encoding="latin-1") as f:
            lines = f.read().splitlines()
    finally:
        try:
            os.remove(hdr)
        except OSError:
            pass
    if out.returncode != 0:
        raise urllib.error.URLError("curl: " + out.stderr.decode("utf-8", "replace").strip())
    code, got = 0, email.message.Message()
    for line in lines:   # a redirect writes one block of headers per answer: the last one counts
        m = re.match(r"HTTP/[\d.]+\s+(\d{3})", line)
        if m:
            code, got = int(m.group(1)), email.message.Message()
        elif ":" in line:
            k, v = line.split(":", 1)
            got[k.strip()] = v.strip()
    _note_rate(url, got)
    if code == 304 and cacheable and hit:   # "not changed" comes without a body: the saved answer is the answer
        return hit[1]
    if not 200 <= code < 300:   # callers look at .code (404, 451, 403...), as with Python's own errors
        raise urllib.error.HTTPError(url, code, "from curl", got, io.BytesIO(out.stdout))
    body = out.stdout.decode("utf-8", "replace")
    if cacheable and got.get("ETag"):
        with _etag_lock:
            c = _etag_cache()
            c[url] = [got["ETag"], body]
            save_json(GH_ETAGS, c)
    return body


def get_json(url):
    return json.loads(http_get(url))


def file_version(path):
    """ProductVersion from a Windows file's version resource, else FileVersion."""
    ver = ctypes.windll.version
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return None
    ptr = ctypes.c_void_p()
    ln = ctypes.c_uint()
    if ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) and ln.value >= 4:
        lang, cp = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_uint16 * 2)).contents
        for key in ("ProductVersion", "FileVersion"):
            sub = "\\StringFileInfo\\%04x%04x\\%s" % (lang, cp, key)
            if ver.VerQueryValueW(buf, sub, ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                val = ctypes.wstring_at(ptr, ln.value).strip("\x00 ")
                if val:
                    return val.split("+")[0]
    return None


def nums(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or ""))


def pick(regex, text):
    m = re.search(regex, text or "")
    if not m:
        return None
    return ".".join(g for g in m.groups() if g) if m.groups() else m.group(0)


class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD), ("cntThreads", wt.DWORD),
                ("th32ParentProcessID", wt.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def process_names():
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = k.CreateToolhelp32Snapshot(2, 0)
    if not snap or snap == wt.HANDLE(-1).value:
        return None
    names, e = set(), _PE32()
    e.dwSize = ctypes.sizeof(e)
    try:
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            names.add(e.szExeFile.lower())
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return names


RUNNER_EXES = ("vodka.exe", "vodka-continued.exe", "tequila.exe", "tequila-native.exe", "darner.exe", "cnf.exe")   # every program name that means "the game is running"


def game_running():
    names = process_names()
    exes = set(RUNNER_EXES) | {k["exe"].lower() for k in launchers().values()}
    if names is not None:
        return any(r in names for r in exes)
    try:
        out = subprocess.run(["tasklist", "/NH"], capture_output=True,
                             text=True, timeout=15, creationflags=NO_WINDOW).stdout
        return any(r in out.lower() for r in exes)
    except Exception:
        return False


def open_file(path):
    try:
        os.startfile(path)
    except Exception:
        pass


def local_date(iso):
    if not iso:
        return ""
    try:
        t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return t.astimezone().strftime("%b %d, %Y")
    except ValueError:
        return iso[:10]


def html_to_text(s):
    s = html.unescape(s or "")
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def md_to_text(s):
    s = s or ""
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)               # images
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)            # links -> text
    s = re.sub(r"(?m)^#{1,6}\s*", "", s)                      # headings
    s = re.sub(r"\*\*|__|`", "", s)
    s = re.sub(r"(?m)^\s*[*+]\s+", "- ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def esc(s):
    return html.escape(str(s or ""))


SOURCES = {  # the sites Orion reads, each with its own switch in Settings
    "github": "GitHub", "gtahub": "GTAHub (git.gtahub.st)", "forgejo": "Runners' own Forgejo / Gitea sites",
    "gta6modsfr": "gta6-mods.fr", "vicemods6": "vicemods6.com", "libertycity": "libertycity.net", "portwatch": "PortWatch (runner list)"}
SECRETS = ("github_token", "virustotal_api_key", "malwarebazaar_auth_key")   # kept encrypted for your Windows account


def load_settings():
    s = {"guard": True, "check_on_open": True, "min_testers": 30, "ignore_bursts_until": 0,
         "check_hours": 0.5, "runner_hours": 3, "self_update": True, "sources": {}}
    s.update(load_json(SETTINGS, {}))
    s["sources"] = dict({k: True for k in SOURCES}, **(s.get("sources") or {}))
    return s


def save_setting(key, value):
    with FILE_LOCK:
        s = load_settings()
        if key in SECRETS:
            value = _protect(value.strip()) if isinstance(value, str) and value.strip() else ""
            _secret_cache.clear()
        s[key] = value
        save_json(SETTINGS, s)
    return s


def public_settings():
    """Settings for the window: secrets only as 'is one saved', never their values."""
    s = load_settings()
    for k in SECRETS:
        s[k + "_set"] = bool(s.pop(k, ""))
    s["github_token_env"] = bool(os.environ.get("GITHUB_TOKEN"))
    try:   # this install also falls back to Security Companion's VirusTotal / MalwareBazaar keys (only whether they exist)
        import modscan
        vt, mb = modscan._companion_keys()
        s["virustotal_api_key_companion"], s["malwarebazaar_auth_key_companion"] = bool(vt), bool(mb)
    except Exception:
        pass
    s["source_labels"] = dict(SOURCES)
    return s


def source_on(key):
    return bool(load_settings()["sources"].get(key, True))


# ---- secrets at rest: Windows DPAPI (CryptProtectData), readable only by this Windows account on this PC
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    import base64
    raw = data.encode("utf-8") if protect else base64.b64decode(data)
    src = _Blob(len(raw), ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0x01, ctypes.byref(out)):   # CRYPTPROTECT_UI_FORBIDDEN
        raise OSError("Windows couldn't %s the secret" % ("protect" if protect else "read"))
    try:
        res = ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)
    return "dpapi:" + base64.b64encode(res).decode("ascii") if protect else res.decode("utf-8")


def _protect(value):
    try:
        return _dpapi(value, True)
    except Exception:
        return "plain:" + value   # DPAPI unavailable: still only in your own state folder


_secret_cache = {}


def secret(key):
    """A saved token or key ('' if none). Environment variables win: GITHUB_TOKEN, VIRUSTOTAL_API_KEY, MALWAREBAZAAR_AUTH_KEY."""
    env = os.environ.get(key.upper())
    if env:
        return env.strip()
    try:
        stamp = os.stat(SETTINGS).st_mtime
    except OSError:
        return ""
    if _secret_cache.get("stamp") != stamp:
        _secret_cache.clear()
        _secret_cache["stamp"] = stamp
    if key not in _secret_cache:
        v = load_json(SETTINGS, {}).get(key) or ""
        try:
            v = _dpapi(v[6:], False) if v.startswith("dpapi:") else v[6:] if v.startswith("plain:") else v
        except Exception:
            v = ""
        _secret_cache[key] = v
    return _secret_cache[key]


# ---------------------------------------------------------------- releases

def repo_page(source):
    if "github" in source:
        return "https://github.com/" + source["github"]
    if "gtahub" in source:
        return "%s/%s" % (GTAHUB, source["gtahub"])
    if "forgejo" in source:
        return "https://" + source["forgejo"]
    if "gta6modsfr" in source:
        return "%s/en/%s/" % (GTA6FR, source["gta6modsfr"])
    if "vicemods6" in source:
        return "%s/mods/%s" % (VM6, source["vicemods6"])
    if "libertycity" in source:
        return "%s/files/gta-6/%s.html" % (LC, source["libertycity"])
    return ""


def _vm6_releases(path):
    """vicemods6.com: the mod page's own data (version, last change), as one release."""
    page = "%s/mods/%s" % (VM6, path)
    t = http_get(page, accept="text/html")
    m = re.search(r'"dateModified"\s*:\s*"([^"]+)"\s*,\s*"version"\s*:\s*"([^"]+)"', t)
    date, ver = (m.group(1), m.group(2)) if m else (pick(r'"dateModified"\s*:\s*"([^"]+)"', t), None)
    title = html.unescape(pick(r'<meta property="og:title" content="([^"]+)"', t) or path.rsplit("/", 1)[-1])
    title = re.split(r"\s+[\u2013\u2014-]\s+GTA VI", title)[0].strip()
    notes = html.unescape(pick(r'<meta name="description" content="([^"]+)"', t) or "")
    return [{"tag": ver or (date or "?")[:10], "title": ("%s %s" % (title, ver)) if ver else title, "url": page,
             "date": date, "prerelease": False, "notes": notes, "repos": repo_links(t)}]


def _lc_ld(t):
    """The schema.org blocks of a libertycity.net page."""
    out = []
    for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t, re.S):
        try:
            out.append(json.loads(b))
        except ValueError:
            pass
    return out


def _lc_releases(path):
    """libertycity.net: one release from the file page: its version, or the day its file was uploaded."""
    page = "%s/files/gta-6/%s.html" % (LC, path)
    t = http_get(page, accept="text/html")
    app = next((x for x in _lc_ld(t) if x.get("@type") == "SoftwareApplication"), None)
    if not app:
        return []
    name = app.get("name") or path
    # the version: at the end of the name, in the page's own list of versions, in brackets in the name, or in the name of
    # the zip its steps mention. Without one the day the file was uploaded, not the page's date: that also changes when
    # only the text was edited.
    listed = [v for v in re.findall(r'"[vV]?\.?\s?(\d+(?:\.\d+)+[a-z]?)"', pick(r'"versions":\[([^\]]*)\]', t) or "")]
    ver = (pick(r"(?i)\bv?(\d+(?:\.\d+)+[a-z]?)\s*$", name) or (max(listed, key=nums) if listed else None)
           or pick(r"(?i)\bv(\d+(?:\.\d+)+[a-z]?)\s*\)", name) or pick(r"(?i)[\w-]-v(\d+(?:\.\d+)+)\.(?:zip|rar|7z)\b", t))
    sent = pick(r"_(1[789]\d{8})_\d+\.(?:zip|rar|7z)\b", t)
    date = (dt.datetime.fromtimestamp(int(sent), dt.timezone.utc).strftime("%Y-%m-%d") if sent
            else app.get("dateModified") or app.get("datePublished"))
    return [{"tag": ver or (date or "?")[:10], "title": name, "url": page, "date": date, "prerelease": False,
             "notes": html_to_text(app.get("description") or ""), "repos": repo_links(t)}]


def _gta6fr_releases(slug):
    """gta6-mods.fr has no releases: the mod page's "Version" and "Updated" lines, and its newest changelog entry."""
    page = "%s/en/%s/" % (GTA6FR, slug)
    raw = http_get(page, accept="text/html")
    text = html_to_text(raw)
    ver = pick(r"\bVersion\s+[vV]?\.?\s?([0-9][0-9A-Za-z.\-]*)", text)  # "V3.9" too
    date = pick(r"\bUpdated\s+(\d{4}-\d{2}-\d{2})", text) or pick(r"\bPublished\s+(\d{4}-\d{2}-\d{2})", text)
    title = slug.replace("-", " ").title()
    try:
        r = get_json(GTA6FR + "/wp-json/wp/v2/mods?slug=%s&_fields=title,modified_gmt" % urllib.parse.quote(slug))
        if r:
            title = html_to_text(r[0]["title"]["rendered"]).strip() or title
            date = date or (r[0].get("modified_gmt") or "")[:10] or None
    except Exception:
        pass
    notes = ""
    if ver:
        i = text.rfind(ver + " ")
        notes = text[i:i + 600] if i >= 0 else ""
    return [{"tag": ver or (date or "?"), "title": ("%s %s" % (title, ver)) if ver else title, "url": page,
             "date": date, "prerelease": False, "notes": notes, "repos": repo_links(raw)}]


def _rss_releases(base, repo):
    xml = http_get("%s/%s/releases.rss" % (base, repo), accept="application/rss+xml")
    out = []
    for it in ET.fromstring(xml).findall("./channel/item"):
        title = it.findtext("title") or ""
        link = it.findtext("link") or ""
        tag = urllib.parse.unquote(link.rsplit("/tag/", 1)[-1]) if "/tag/" in link else title
        date = it.findtext("pubDate")
        try:
            date = dt.datetime.strptime(date, "%a, %d %b %Y %H:%M:%S %z").isoformat()
        except (TypeError, ValueError):
            pass
        pre = bool(re.search(r"(?i)\b(rc|beta|alpha|pre|preview|test)\b", title + " " + tag))
        out.append({"tag": tag, "title": title, "url": link, "date": date, "prerelease": pre,
                    "notes": html_to_text(it.findtext("description") or "")[:2000]})
    return out


def _api_releases(rels):
    return [{"tag": r["tag_name"], "title": r.get("name") or r["tag_name"], "url": r["html_url"],
             "date": r.get("published_at"), "prerelease": bool(r.get("prerelease")),
             "notes": md_to_text(r.get("body") or "")[:2000],
             "assets": [{"name": a.get("name", ""), "url": a.get("browser_download_url", ""), "size": a.get("size", 0)}
                        for a in r.get("assets") or [] if a.get("browser_download_url")]}
            for r in rels if not r.get("draft")]


def _github_releases(repo):
    try:
        rels = get_json("https://api.github.com/repos/%s/releases?per_page=8" % repo)
    except urllib.error.HTTPError as e:
        if e.code not in (404, 451):
            raise
        # taken down (451) or gone (404) on GitHub: GTAHub keeps read-only copies of many GTA 6 repos
        why = "taken down on GitHub" if e.code == 451 else "not on GitHub any more"
        for mirror in ("github/" + repo.replace("/", "--"), repo):
            try:
                return _rss_releases(GTAHUB, mirror)
            except Exception:
                pass
        raise RuntimeError(why + ", and GTAHub has no copy")
    out = _api_releases(rels)
    if out:
        return out
    tags = get_json("https://api.github.com/repos/%s/tags?per_page=1" % repo)
    return [{"tag": t["name"], "title": t["name"], "url": "https://github.com/%s/tags" % repo, "date": None,
             "prerelease": False, "notes": ""} for t in tags[:1]]


def latest_release(source):
    """The newest release (skipping pre-releases unless source['prerelease']), or None."""
    off = next((k for k in SOURCES if k in source and not source_on(k)), None)
    if off:
        raise RuntimeError("checks on %s are turned off in Settings" % SOURCES[off])
    if "github" in source and source.get("asset"):
        rel = _release_with_assets(source)   # a repo holding several mods: follow one file's own version
        if not rel:
            return None
        a = rel["assets"][0]
        v = re.findall(r"(?<![A-Za-z\d])\d+(?:[.-]\d+)+", a["name"])  # not the 2 of Pack2-1.0
        return dict(rel, tag=v[-1].replace("-", ".") if v else rel["tag"], title="%s (%s)" % (a["name"], rel["title"]))
    if "github" in source:
        rels = _github_releases(source["github"])
    elif "gtahub" in source:
        rels = _rss_releases(GTAHUB, source["gtahub"])
    elif "forgejo" in source:  # a runner's own Forgejo/Gitea site (LarpCity)
        host, repo = source["forgejo"].split("/", 1)
        rels = _api_releases(get_json("https://%s/api/v1/repos/%s/releases?limit=8" % (host, repo)))
    elif "gta6modsfr" in source:
        rels = _gta6fr_releases(source["gta6modsfr"])
    elif "vicemods6" in source:
        rels = _vm6_releases(source["vicemods6"])
    elif "libertycity" in source:
        rels = _lc_releases(source["libertycity"])
    else:
        raise ValueError("source needs github, gtahub, forgejo, gta6modsfr, vicemods6 or libertycity")
    if not rels:
        return None
    if source.get("prerelease"):
        return rels[0]
    return next((r for r in rels if not r["prerelease"]), rels[0])


# ---------------------------------------------------------------- one mod on several sites
# A tracked mod's "source" is its main page. "extra_sources" lists the same mod on other sites, e.g.
#   "source": {"gta6modsfr": "mod-slug"}, "extra_sources": [{"github": "owner/repo"}]
# The update check reads every one of them; Download uses whichever has the newest version, and a direct
# download (GitHub, GTAHub, Forgejo) wins a tie over a site that has to be opened in the browser.

SITE_KEYS = ("github", "gtahub", "forgejo", "gta6modsfr", "vicemods6", "libertycity")
DIRECT_SITES = ("github", "gtahub", "forgejo")
SITE_LABEL = {"github": "GitHub", "gtahub": "GTAHub", "forgejo": "Forgejo", "gta6modsfr": "gta6-mods.fr",
              "vicemods6": "vicemods6", "libertycity": "libertycity.net"}


def src_site(source):
    """github / gtahub / ... : which site a source dict points at (None for {})."""
    return next((k for k in SITE_KEYS if isinstance(source, dict) and source.get(k)), None)


def src_label(source):
    return SITE_LABEL.get(src_site(source), "?")


def is_direct(source):
    return src_site(source) in DIRECT_SITES


def site_key(source):
    """'github:owner/repo', 'gta6modsfr:slug'...: the same keys the New mods search uses."""
    k = src_site(source)
    return "%s:%s" % (k, source[k].lower()) if k else None


def mod_sources(m):
    """Every source of a tracked mod: its main one first, then extra_sources (duplicates dropped)."""
    out, seen = [], set()
    for s in [(m or {}).get("source") or {}] + list((m or {}).get("extra_sources") or []):
        k = site_key(s)
        if k and k + "#" + (s.get("asset") or "").lower() not in seen:
            seen.add(k + "#" + (s.get("asset") or "").lower())
            out.append(s)
    return out


def source_from_key(key, full_name=None):
    """A New-mods key back into a source dict ('gta6modsfr:slug' -> {'gta6modsfr': 'slug'})."""
    site, _, rest = (key or "").partition(":")
    return {site: full_name or rest} if site in SITE_KEYS and rest else None


_VTOKEN = re.compile(r"(?:^|(?<=[^A-Za-z0-9]))v?(\d+(?:[._-]\d+)*)", re.I)
_VDATE = re.compile(r"^(20\d\d)[._-]?(0[1-9]|1[0-2])[._-]?(0[1-9]|[12]\d|3[01])$")
_VPRE = re.compile(r"^[._-]?(alpha|beta|preview|pre|rc|a|b)(?![a-z])[._-]?(\d*)", re.I)
_PRE_RANK = {"alpha": 0, "a": 0, "beta": 1, "b": 1, "pre": 1, "preview": 1, "rc": 2}


def ver_key(v):
    """('ver', (1, 3), pre, rest) for v1.3, 1.3.0, 1-3 or s21carloader-v1.3 (the 21 inside a word isn't a version);
    pre is (rank, n) for -alpha/-beta/-rc.N, rest the numbers after it (build 5). ('date', '2026-12-20') for
    2026-12-20, 2026.12.20 or 20261220. None when there's no number."""
    s = v or ""
    for mt in _VTOKEN.finditer(s):
        tok = mt.group(1)
        d = _VDATE.match(tok)
        if d:
            return ("date", "-".join(d.groups()))
        n = [int(x) for x in re.split(r"[._-]", tok)]
        while len(n) > 1 and n[-1] == 0:
            n.pop()
        after = s[mt.end():]
        pm = _VPRE.match(after)
        pre = (_PRE_RANK[pm.group(1).lower()], int(pm.group(2) or 0)) if pm else None
        rest = nums(after[pm.end():] if pm else after)
        return ("ver", tuple(n), pre, rest)
    return None


def ver_label(v):
    """The version part of a tag, for showing: s21carloader-v1.3 -> 1.3, v0.2.0-rc.25 -> 0.2.0-rc.25."""
    s = v or ""
    mt = _VTOKEN.search(s)
    if not mt:
        return s
    pm = _VPRE.match(s[mt.end():])
    return mt.group(1) + (pm.group(0) if pm else "")


def _cmp(a, b):
    return (a > b) - (a < b)


def ver_cmp(a, b):
    """1 if version a is newer than b, -1 if older, 0 if the same; None when they can't be compared
    (a version against a date, or no number at all). 0.7.44-beta and 0.7.44 count as the same (a site often
    drops the label), but rc.25 < rc.26 when both carry one; numbers after it (build 5 / build 6) count too."""
    ka, kb = ver_key(a), ver_key(b)
    if not (ka and kb and ka[0] == kb[0]):
        return None
    if ka[0] == "date":
        return _cmp(ka[1], kb[1])
    c = _cmp(ka[1], kb[1])
    if not c and ka[2] and kb[2]:
        c = _cmp(ka[2], kb[2])
    if not c and ka[3] and kb[3]:
        c = _cmp(ka[3], kb[3])
    return c


def _found_cmp(a, b):
    """Two sources' newest releases: by version, else (a version against an upload date) by release day."""
    c = ver_cmp(a.get("latest"), b.get("latest"))
    if c is None:
        da, db = (a.get("date") or "")[:10], (b.get("date") or "")[:10]
        c = _cmp(da, db) if da and db else 0
    return c


def best_found(found):
    """Index of the source with the newest release (a direct download wins a tie, then the main source), or None."""
    best = None
    for i, f in enumerate(found):
        if f.get("err") or not f.get("latest"):
            continue
        if best is None:
            best = i
            continue
        c = _found_cmp(f, found[best])
        if c > 0 or (c == 0 and f.get("direct") and not found[best].get("direct")):
            best = i
    return best


def release_info(source, regex=None):
    """(release, summary) of one source's newest release; summary carries the error instead when it can't be read."""
    try:
        rel, err = latest_release(source), ""
    except Exception as e:  # network or site trouble: report, keep going
        rel, err = None, "could not check: " + short_err(e)
    latest_v = None
    if rel:
        latest_v = (pick(regex, rel["tag"] + " " + rel["title"]) if regex else None) or rel["tag"]
    return rel, {"site": src_label(source), "key": site_key(source), "page": repo_page(source), "direct": is_direct(source),
                 "latest": latest_v, "ver": ver_label(latest_v) if latest_v else None, "title": rel["title"] if rel else "", "url": rel["url"] if rel else "",
                 "date": rel["date"] if rel else None, "notes": rel["notes"] if rel else "", "err": err}


def pick_source(sources, regex=None, progress=None):
    """Look up every source now and return {"source", "from", "found"} for the newest one (None if none answered)."""
    found = []
    for i, s in enumerate(sources):
        _p(progress, "Checking %s..." % src_label(s))
        found.append(release_info(s, regex if i == 0 else s.get("latest_regex"))[1])
    b = best_found(found)
    if b is None:
        return None
    return {"source": sources[b], "from": "%s (%s)" % (found[b]["site"], found[b]["ver"]), "found": found}


# ---- a browser-only site's page that links the mod's own GitHub / GTAHub repo
_REPO_LINK = re.compile(r"https?://(?:www\.)?(github\.com|git\.gtahub\.st)/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
_NOT_OWNERS = {"orgs", "sponsors", "settings", "topics", "marketplace", "features", "login", "apps", "user-attachments",
               "about", "pricing", "explore", "search", "notifications", "collections", "assets", "api"}


def repo_links(page_html):
    """The GitHub / GTAHub repos a mod page links to, as source dicts (in page order)."""
    out, seen = [], set()
    for host, owner, repo in _REPO_LINK.findall(page_html or ""):
        repo = re.sub(r"\.git$", "", repo).rstrip(".")
        if owner.lower() in _NOT_OWNERS or not repo:
            continue
        s = {"github" if host == "github.com" else "gtahub": "%s/%s" % (owner, repo)}
        if site_key(s) not in seen:
            seen.add(site_key(s))
            out.append(s)
    return out


def _mod_key(x):
    """A mod name boiled down for matching across sites (s21's CarLoader = s21carloader)."""
    return _same_mod_name(re.sub(r"(?i)['\u2019]s\b", "", html.unescape(x or "")))


def _names_match(a, b):
    a, b = _mod_key(a), _mod_key(b)
    if len(a) < 5 or len(b) < 5:
        return False
    return a == b or ((a.startswith(b) or b.startswith(a)) and min(len(a), len(b)) / max(len(a), len(b)) >= 0.6)


def app_log(msg):
    """A line in Orion's app.log (state\\app.log), the same file the app writes."""
    try:
        with open(os.path.join(STATE, "app.log"), "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def _discover_repo(m, rel, page_source):
    """A tracked mod with only browser-only sources whose page links a repo with the mod's own name and
    downloadable releases: that repo becomes an extra source (in tracked.json and app.log). Returns it or None."""
    have = {site_key(s) for s in mod_sources(m)}
    names = [m["name"], rel.get("title", "").rsplit(" ", 1)[0] if rel.get("tag") and rel.get("title", "").endswith(rel["tag"]) else rel.get("title", ""),
             (page_source.get(src_site(page_source)) or "").rsplit("/", 1)[-1]]
    try:
        others = {site_key(s) for e in load_tracked()["mods"] if e["name"] != m["name"] for s in mod_sources(e)}
    except Exception:
        others = set()
    for cand in rel.get("repos") or []:
        k = site_key(cand)
        if k in have or k in others:  # already one of its sources, or another tracked mod (a requirement it links to)
            continue
        if not any(_names_match(cand[src_site(cand)].split("/", 1)[1], n) for n in names if n):
            continue
        if not source_on(src_site(cand)):
            continue
        try:
            got = _release_with_assets(cand)
        except Exception:
            continue
        if not got or not _pick_asset(got.get("assets") or []):
            continue  # no release with a Windows download: nothing to gain
        with FILE_LOCK:
            data = load_json(TRACKED, None)  # read again, as it is on disk: others may have changed the list since
            e = next((x for x in (data or {}).get("mods", []) if x.get("name") == m["name"]), None)
            if not e or k in {site_key(s) for s in mod_sources(e)}:
                return None
            new = dict(cand, via="linked on its %s page" % src_label(page_source))
            e.setdefault("extra_sources", []).append(new)
            save_json(TRACKED, data)
        m.setdefault("extra_sources", []).append(new)
        app_log("%s: added %s %s as a second source (linked on its %s page; newest release %s)"
                % (m["name"], src_label(cand), cand[src_site(cand)], src_label(page_source), got.get("tag")))
        return new
    return None


# ---------------------------------------------------------------- tracked mods

def load_tracked():
    """tracked.json: your folders ("paths") and your mods. A first run starts with an empty one."""
    data = load_json(TRACKED, None)
    if data is None:
        if os.path.exists(TRACKED):
            raise SystemExit("tracked.json isn't valid JSON (%s). Fix it or move it away to start fresh." % TRACKED)
        data = {"paths": {}, "mods": []}
        save_json(TRACKED, data)
    data["paths"] = {k: os.path.expandvars(v) if isinstance(v, str) else v for k, v in (data.get("paths") or {}).items()}
    data.setdefault("mods", [])
    return data


# ---------------------------------------------------------------- launchers: the programs that run the game
# One launcher is the MAIN one: mods are installed, updated and switched in its folders ({runner}, {larp_mods}). The others
# get a view with switches of their own (launchers.py, which also changes which one is the main one).
#   exe     the program that runs while you play, in its home folder; every other place is relative to home
#   vise    the folder with VISE's plugins\, scripts\ and profiles\ ({runner})
#   mods    the folder its .dll mods load from ({larp_mods}); asi: the one for .asi mods ({runner}\mods), when that's another
#   loader  the file that starts VISE ({runner}\mods\vise-loader.dll), when that's another
#   maps    other mod paths that belong somewhere else in it (the longest match wins)
#   park    what is renamed to switch every mod of it off at once: (off name, on name)
#   cache   it keeps decoded game files in cache\dstorage, stale once a mod that changes them changes (None: if the folder's there)
#   like    a launcher it's the same as, or close to: mods made for that one work in it
#   sub     its program is in this folder of its own one, and that folder is its home here (CNF: bin)
#   bare    it starts no mods by itself: they need a mod loader of their own beside its program (CNF, see cnf_launcher.py)
# Another launcher is one more entry here, or one added in Settings > Launchers (tracked.json, "launchers": {"<id>": {...}}).
# On this PC: paths["main"] is the main one's id, paths["<id>"] a launcher's home, paths["<id>_mods"] its .dll mods folder
# when that's outside home (Vodka's LARP_MODS_DIR). runner and larp_mods follow the main one.
APART = "@mods"
LAUNCHERS = {
    "vodka": {"name": "Vodka", "exe": "vodka.exe", "cache": True},
    "vodka-continued": {"name": "Vodka Continued", "exe": "vodka-continued.exe", "cache": True, "like": "vodka"},
    "tequila": {"name": "Tequila", "exe": "tequila.exe", "loader": "xinput1_4.dll", "cache": True,
                "park": [("mods.off", "mods"), ("vise_core.dll.off", "vise_core.dll"), ("xinput1_4.dll.off", "xinput1_4.dll")]},
    "darner": {"name": "Darner", "exe": "darner.exe", "vise": "native", "asi": "mods", "loader": r"native\xinput1_4.dll", "cache": False,
               "maps": {r"{runner}\mods\stream": r"native\mods\stream", r"{runner}\mods\mtx-radio": r"native\mods\mtx-radio",
                        r"{runner}\mods\bluetooth-plus": r"native\mods\bluetooth-plus"},
               "park": [("mods.off", "mods"), (r"native\xinput1_4.dll.off", r"native\xinput1_4.dll")]},
    "cnf": {"name": "CNF", "exe": "cnf.exe", "sub": "bin", "bare": True, "like": "tequila", "loader": CNF.CORE, "cache": False,   # (VISE's core:
            # cnf-loader starts that file, and VISE's own xinput1_4.dll does nothing without it, so it's VISE's switch with either)
            "park": [("mods.off", "mods"), ("vise_core.dll.off", "vise_core.dll"), ("xinput1_4.dll.off", "xinput1_4.dll")]},
}
PLACES = ("mods", "asi", "vise", "loader")   # what a launcher added by hand can keep somewhere of its own
_KNOWN, _WHERE = {}, {}


def _below(top, name):
    return top + "\\" + name if top else name


def _launcher(k):
    """A launcher's entry with every place filled in, and "maps" as a list, longest first."""
    given, k = k, dict({"vise": "", "mods": "mods", "park": [], "cache": None}, **k)
    apart = {}

    def at(tag, v):   # a place outside home goes by a name of its own ("@mods"), so lists of files stay relative
        v = os.path.normpath(os.path.expandvars(v)) if v else ""
        if os.path.isabs(v):
            apart["@" + tag] = v
            return "@" + tag
        return "" if v == "." else v
    vise, mods = at("vise", k["vise"]), at("mods", k["mods"])
    asi = at("asi", k["asi"]) if k.get("asi") is not None else _below(vise, "mods")
    loader = at("loader", k["loader"]) if k.get("loader") else _below(asi, "vise-loader.dll")
    maps = {"{larp_mods}": mods, "{runner}": vise}
    if asi != _below(vise, "mods"):
        maps[r"{runner}\mods"] = asi
    if loader != _below(asi, "vise-loader.dll"):
        maps[r"{runner}\mods\vise-loader.dll"] = loader
    maps.update(k.get("maps") or {})
    if k.get("custom") and "park" not in given:   # its mods folders and VISE's loader, when they're folders of its own
        tops = [x for x in dict.fromkeys((mods, asi)) if x and not x.startswith("@")]
        tops = [x for x in tops if not any(x != y and x.startswith(y + "\\") for y in tops)]
        if tops and not loader.startswith("@") and not any(loader.startswith(x + "\\") for x in tops):
            tops.append(loader)
        k["park"] = [(x + ".off", x) for x in tops]
    k.update(vise=vise, mods=mods, asi=asi, loader=loader, apart=apart, maps=sorted(maps.items(), key=lambda x: -len(x[0])))
    return k


def launchers():
    """{id: its entry, every place filled in}: the launchers Orion knows, and the ones added by hand."""
    try:
        st = os.stat(TRACKED)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        key = None
    if "all" not in _KNOWN or _KNOWN["key"] != key:
        own = (load_json(TRACKED, None) or {}).get("launchers") if key else None
        every = {i: _launcher(k) for i, k in LAUNCHERS.items()}
        for i, k in (own.items() if isinstance(own, dict) else ()):
            k = dict(LAUNCHERS.get(i) or {}, **k) if isinstance(k, dict) else {}
            bare = next((j for j, x in LAUNCHERS.items() if x.get("bare") and x["exe"] == str(k.get("exe")).lower()), None)
            if bare:   # added by hand before Orion knew it: its places are known now, and it isn't listed twice
                k = dict(LAUNCHERS[bare], name=LAUNCHERS[bare]["name"] if (k.get("name") or bare).lower() == bare else k["name"])
                if i != bare:
                    every.pop(bare, None)
            if k.get("exe"):
                every[i] = _launcher(dict(k, name=k.get("name") or i, custom=i not in LAUNCHERS))
        _KNOWN.update(key=key, all=every)
        _WHERE.clear()
    return _KNOWN["all"]


class Where:
    """Where things are in one launcher on this PC: its home, its layout, and what is renamed while all its mods are off."""

    def __init__(self, lid, home, paths):
        k = launchers()[lid]
        self.id, self.kind, self.home, self.away = lid, k, os.path.normpath(home), []
        self.maps, self.mods, self.apart = k["maps"], k["mods"], dict(k["apart"])
        own = paths.get(lid + "_mods")
        if own and _norm(own) != _norm(self.path(self.mods)):   # its .dll mods folder is somewhere else (LARP_MODS_DIR)
            self.mods, self.apart[APART] = APART, os.path.normpath(own)
            self.maps = [(a, APART if a == "{larp_mods}" else b) for a, b in self.maps]
        self.depth = max(a.count("\\") for a, _ in self.maps) + 1
        self.away = [(off, on) for off, on in k["park"] if self._parked(off, on)]
        if k.get("bare") and [on for _, on in self.away] == [k["loader"]]:   # only VISE is off there, by its own switch
            self.away = []

    def _parked(self, off, on):
        a, b = os.path.join(self.home, off), os.path.join(self.home, on)
        if not os.path.exists(a):
            return False
        return not os.path.exists(b) or (os.path.isdir(b) and not os.listdir(b))

    def path(self, rel):
        """A path inside this launcher, wherever it is right now (its mods folder is renamed while everything is off)."""
        if rel.startswith("@"):
            tag, _, rest = rel.partition("\\")
            if tag in self.apart:
                return _below(self.apart[tag], rest) if rest else self.apart[tag]
        low = rel.lower()
        for off, on in self.away:
            if low == on.lower() or low.startswith(on.lower() + "\\"):
                rel = off + rel[len(on):]
                break
        return self.home + "\\" + rel if rel else self.home

    def rel(self, tmpl):
        """Where a mod path ({runner}\\..., {larp_mods}\\...) belongs here, relative to home; None when it has no such place."""
        t = os.path.normpath(tmpl.replace("/", "\\"))
        for a, b in self.maps:
            if t.lower() == a.lower():
                return b
            if t.lower().startswith(a.lower() + "\\"):
                return (b + "\\" if b else "") + t[len(a) + 1:]
        return None

    def back(self, dest, rel):
        """The other way round: which file of a mod that goes to dest is this one? None when it can't be one of its files."""
        for a, b in self.maps:
            if b and not rel.lower().startswith(b.lower() + "\\"):
                continue
            t = a + "\\" + (rel[len(b) + 1:] if b else rel)
            if t.lower().startswith(dest.lower() + "\\") and (self.rel(t) or "").lower() == rel.lower():
                return t[len(dest) + 1:]
        return None


def where(paths):
    """The main launcher's Where when its layout matters; None when {runner} and {larp_mods} alone say where things are."""
    lid = paths.get("main")
    if not lid or not paths.get(lid):
        return None
    key, known = (lid, paths[lid], paths.get(lid + "_mods")), launchers()
    hit = _WHERE.get(key)
    if hit and time.monotonic() - hit[0] < 1:   # (looked at again every second: a tool may have switched all its mods off)
        return hit[1]
    w = Where(lid, paths[lid], paths) if lid in known else None
    if w and len(w.maps) == 2 and not w.kind["park"]:
        w = None
    _WHERE[key] = (time.monotonic(), w)
    return w


def main_id(paths=None):
    """The main launcher: the one chosen, else the one whose program is in the runner folder."""
    paths = paths if paths is not None else load_tracked()["paths"]
    known = launchers()
    if paths.get("main") in known:
        return paths["main"]
    run = paths.get("runner") or ""
    return next((i for i, k in known.items() if run and os.path.exists(os.path.join(run, k["exe"]))), "vodka")


def main_name(paths=None):
    return launchers()[main_id(paths)]["name"]


def main_home(paths):
    """The main launcher's own folder (with its program), or ""."""
    return paths.get(paths.get("main") or "") or paths.get("runner") or ""


def is_vodka(paths=None):
    """Is the main launcher Vodka, or a build of it? (SixM, car packs with a patches.txt and the source rebuild are only for that.)"""
    lid = main_id(paths)
    return "vodka" in (lid, launchers()[lid].get("like"))


def is_bare(paths=None):
    """Does the main launcher start no mods by itself (CNF)? For a whole list ask once: it costs a look at tracked.json."""
    return bool(launchers()[main_id(paths)].get("bare"))


def launcher_paths(paths, lid, home):
    """These folders with that launcher as the main one: the engine's functions then work in it."""
    w = Where(lid, home, paths)
    return dict(paths, main=lid, runner=w.path(w.kind["vise"]), larp_mods=w.path(w.mods), **{lid: w.home})


def works_in(m, lid):
    """Can this launcher use the mod at all? ("only": [launcher ids] on a mod in tracked.json: made for those.) A launcher added by
    hand may try them all; car packs with a patches.txt need Vodka's own support for them."""
    k = launchers().get(lid) or {}
    mine = {lid, k.get("like")}
    if (m.get("installer") or {}).get("kind") == "car-pack":
        return "vodka" in mine
    return not m.get("only") or bool(mine & set(m["only"])) or bool(k.get("custom"))


def _not_here(m, paths):
    """Why the main launcher can't use this mod."""
    n = main_name(paths)
    if (m.get("installer") or {}).get("kind") == "car-pack":
        return "It's a car pack with a patches.txt: those only work with Vodka as the main launcher."
    return (m.get("only_note") if n in (m.get("only_note") or "") else "") or "It doesn't work in %s, so it stays out." % n


def closed(paths=None):
    """Why no mod can be changed right now, or ""."""
    if game_running():
        return "Close the game first: mods are picked up when it starts."
    paths = paths if paths is not None else load_tracked()["paths"]
    w = where(paths)
    return "All of %s's mods are switched off. Put them back first." % w.kind["name"] if w and w.away else ""


def no_loader(paths, lid=None, home=None, files=()):
    """Why no mod would start in a launcher (the main one, if none is named), or "". Only CNF needs a mod loader of its own.
    files: names of files that are about to be switched on there (VISE's core makes VISE the loader)."""
    lid, home = lid or main_id(paths), home or main_home(paths)
    if not home or not (launchers().get(lid) or {}).get("bare") or Where(lid, home, paths).away:   # (all off: the loader may be, too)
        return ""
    return CNF.why_not(home, files)


def cnf_home(paths):
    """CNF's folder on this PC (the one with cnf.exe), or ""."""
    import launchers as L
    here = dict({main_id(paths): main_home(paths)}, **L.find(paths))
    return next((h for i, h in here.items() if h and (launchers().get(i) or {}).get("bare")), "")


def path_defaults():
    """Folders that have a sensible value without any setup."""
    return {"localappdata": os.environ.get("LOCALAPPDATA", ""), "downloads": _known_downloads(),
            "mod_backups": os.path.join(DATA, "mod-backups")}


def expand(path, paths):
    """A path of a mod's record with its {folder} filled in. {runner} and {larp_mods} are the main launcher's, laid out its way."""
    if path.startswith(("{runner}", "{larp_mods}")):
        w = where(paths)
        r = w.rel(path) if w else None
        if r is not None:
            return w.path(r)
    for k, v in dict(path_defaults(), **{k: os.path.expandvars(v) for k, v in paths.items() if isinstance(v, str) and v}).items():
        path = path.replace("{" + k + "}", v)
    return path


def unresolved(path):
    """The {folder} a path still needs from Settings, or None."""
    m = re.search(r"\{([a-z_]+)\}", path or "")
    return m.group(1) if m else None


def in_folder(paths, key, *parts):
    """A path inside one of the configured folders; "" when that folder isn't set (so it never means the current folder)."""
    base = paths.get(key)
    if base and key in ("runner", "larp_mods") and where(paths):
        return expand("\\".join(("{%s}" % key,) + parts), paths)
    return os.path.join(base, *parts) if base else ""


def placer(dest, paths):
    """fn(file) -> its full path, for the files of a mod whose folder is dest. (A launcher may keep some of a folder's own
    folders elsewhere, so where a file goes is asked with its path, not only for the folder.)"""
    w = where(paths)
    if not w:
        top = expand(dest, paths)
        return lambda rel: os.path.join(top, rel)
    seen = {}

    def at(rel):
        rel = rel.replace("/", "\\")
        k = "\\".join(rel.split("\\")[:w.depth])   # (the maps only look at the first parts of a path)
        if k not in seen:
            seen[k] = expand(dest + "\\" + k, paths)
        return seen[k] + rel[len(k):]
    return at


def need_folder(key):
    label = PATH_FIELDS.get(key, (key,))[0]
    return "Set the %s in Settings > Folders first. Nothing changed." % label.lower()


# ---------------------------------------------------------------- folders (Settings > Folders, and first-run setup)
# key: (label, what it is, file or folder)
PATH_FIELDS = {
    "game": ("Game folder", "The folder with the game's files (levels.rpf is in it). Car packs are checked against it.", "dir"),
    "runner": ("Runner folder", "Your main launcher's folder: the one with its program (vodka.exe, tequila.exe, darner.exe and so on; for "
                                "a Vodka build its target\\release folder). Most mods go in the mods\\, plugins\\ and scripts\\ folders in it.", "dir"),
    "larp_mods": ("Runner mods folder", "The folder that launcher loads its .dll mods from. Empty: the mods folder in the runner folder.", "dir"),
    "achievements_dir": ("Achievements mod folder", "The achievements mod's folder (has progress.txt). Used by the achievement guard.", "dir"),
    "downloads": ("Downloads folder", "Where your browser saves files. The installer lists mods from here and picks up site downloads.", "dir"),
    "mod_backups": ("Backups folder", "Where installed mods are kept while they're off, and old versions after an update.", "dir"),
    "runner_source": ("Runner source folder", "Optional: Vodka's source (Cargo.toml, .git). Only for Restore car support; "
                                               "found next to the runner folder when it's a launcher build.", "dir"),
    "tequila": ("Tequila folder", "Optional: a second launcher beside the runner above. The folder with tequila.exe; "
                                  "found by itself in the usual places. My mods then has a view for each launcher.", "dir"),
    "darner": ("Darner folder", "Optional: the same for Darner, the folder with darner.exe.", "dir"),
    "cnf": ("CNF folder", "Optional: the same for CNF, its bin folder with cnf.exe. Mods need a mod loader there: CNF starts none by itself.", "dir"),
    "americas_exe": ("Americas Launcher", "Optional: AmericasLauncher.exe, for the header's Open Americas Launcher button.", "file"),
}
_downloads_cache = []


def _known_downloads():
    """Windows' own Downloads folder (it can be moved), else %USERPROFILE%\\Downloads."""
    if _downloads_cache:
        return _downloads_cache[0]
    p = os.path.join(os.environ.get("USERPROFILE", ""), "Downloads")
    try:
        class GUID(ctypes.Structure):
            _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
        g = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_ubyte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
            p = out.value or p
            ctypes.windll.ole32.CoTaskMemFree(out)
    except Exception:
        pass
    _downloads_cache.append(p)
    return p


def downloads_dir():
    return expand("{downloads}", load_tracked()["paths"])


def program_dir(v):
    """The folder with a launcher's program, when the one above it was picked (CNF's program is in bin)."""
    ks = launchers().values()
    sub = next((k["sub"] for k in ks if k.get("sub") and os.path.isfile(os.path.join(v, k["sub"], k["exe"]))), "")
    return os.path.join(v, sub) if sub and not any(os.path.isfile(os.path.join(v, k["exe"])) for k in ks) else v


def check_path(key, value):
    """(state, message): state is "ok", "warn" (usable, but read the message) or "bad"."""
    v = (value or "").strip().strip('"')
    if not v:
        return ("bad" if key in ("game", "runner") else "warn"), "Not set."
    kind = PATH_FIELDS.get(key, ("", "", "dir"))[2]
    if kind == "file":
        if not os.path.isfile(v):
            return "bad", "That file doesn't exist."
        return ("ok", "Found.") if v.lower().endswith(".exe") else ("warn", "That isn't an .exe.")
    if not os.path.isdir(v):
        if key == "mod_backups" and os.path.isdir(os.path.dirname(v.rstrip("\\/")) or "."):
            return "warn", "Doesn't exist yet: it's made when a mod is first installed."
        return "bad", "That folder doesn't exist."
    if key == "runner" or key in launchers():
        v = program_dir(v)
    has = lambda *n: os.path.exists(os.path.join(v, *n))
    if key == "game":
        return ("ok", "Game files found.") if has("levels.rpf") else ("warn", "levels.rpf isn't in this folder: is it the game folder?")
    if key == "runner":
        lid, exe = next(((i, k["exe"]) for i, k in launchers().items() if has(k["exe"])), (None, None))
        if exe:
            ver, need = file_version(os.path.join(v, exe)), no_loader({}, lid, v)
            return "warn" if need else "ok", "%s found%s.%s" % (exe, " (%s)" % ver if ver else "", " " + need if need else "")
        exes = [f for f in os.listdir(v) if f.lower().endswith(".exe")][:3]
        return "warn", ("No launcher Orion knows is here (found %s). If it's one of these, add it in Settings > Launchers." % ", ".join(exes)
                        if exes else "No launcher here. Pick the folder with its program (for a Vodka build: target\\release).")
    if key in launchers():
        exe, need = launchers()[key]["exe"], no_loader({}, key, v)
        return (("warn", exe + " found. " + need) if need else ("ok", exe + " found.")) if has(exe) else ("bad", exe + " isn't in this folder.")
    if key == "achievements_dir":
        return ("ok", "progress.txt found.") if has("progress.txt") else \
            ("warn", "No progress.txt yet: it appears once the game has run with the achievements mod.")
    if key == "runner_source":
        return ("ok", "Source found.") if has("Cargo.toml") and has(".git") else ("warn", "No Cargo.toml and .git here.")
    return "ok", "Folder found."


def detect_paths():
    """Suggestions for the folders Orion can find on its own: {key: folder} (only ones that differ from what's saved)."""
    found = {}
    paths = load_tracked()["paths"]
    known = launchers()
    # the runner, from a running game
    exe = running_exe(known[main_id(paths)]["exe"]) or (None if paths.get("runner") else next(filter(None, (running_exe(k["exe"]) for k in known.values())), None))
    if exe and _norm(os.path.dirname(exe)) != _norm(main_home(paths) or "."):
        found["runner"] = os.path.dirname(exe)
    run = paths.get("runner") or found.get("runner")
    roots = []
    for p in (run, paths.get("americas_exe"), paths.get("game"), paths.get("larp_mods")):
        p = os.path.dirname(p) if p and os.path.isfile(p) else p
        for _ in range(6):   # this folder and up to five above it
            if p and p not in roots:
                roots.append(p)
            p = os.path.dirname(p) if p and os.path.dirname(p) != p else None
    if not run:   # Americas Launcher's layout: <folder>\runners\sources\vodka\target\release
        for r in roots:
            c = os.path.join(r, "runners", "sources", "vodka", "target", "release")
            if os.path.isfile(os.path.join(c, "vodka.exe")):
                found["runner"] = run = c
                break
    if not run:   # another launcher Orion knows: <folder>\<its id>, there or in a runners folder
        local = os.environ.get("LOCALAPPDATA") or ""
        tops = [os.path.join(i, k.get("sub", "")).rstrip("\\") for i, k in known.items()]   # (CNF's program is in cnf\bin)
        spots = [os.path.join(a, i) for r in roots for a in (r, os.path.join(r, "runners")) for i in tops] + \
            [os.path.join(local, i) for i in [i + s for i in known for s in ("-n", "")] + tops if local]
        run = next((c for c in spots if any(os.path.isfile(os.path.join(c, k["exe"])) for k in known.values())), None)
        if run:
            found["runner"] = run
    if run and not paths.get("runner_source"):
        src = _vodka_source({"runner": run})
        if src:
            found["runner_source"] = src
    if not paths.get("game"):   # a folder with levels.rpf beside (or one level under) those folders
        for r in roots:
            try:
                subs = [os.path.join(r, d) for d in os.listdir(r)][:200]
            except OSError:
                continue
            g = next((s for s in [r] + subs if os.path.isfile(os.path.join(s, "levels.rpf"))), None)
            if g:
                found["game"] = g
                break
    # the achievements mod keeps its progress in %LOCALAPPDATA%\larp\achievements (or beside the runner's mods)
    cands = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "larp", "achievements")]
    for m in (paths.get("larp_mods"), run):
        if m:
            cands += [os.path.join(os.path.dirname(m), "data", "achievements"), os.path.join(m, "achievements")]
    a = next((c for c in cands if os.path.isfile(os.path.join(c, "progress.txt"))), None)
    if a and not paths.get("achievements_dir"):
        found["achievements_dir"] = a
    if not paths.get("americas_exe"):
        for r in roots:   # in one of those folders or one level under
            try:
                subs = [os.path.join(r, d) for d in os.listdir(r)][:200]
            except OSError:
                continue
            c = next((os.path.join(s, "AmericasLauncher.exe") for s in [r] + subs
                      if os.path.isfile(os.path.join(s, "AmericasLauncher.exe"))), None)
            if c:
                found["americas_exe"] = c
                break
    return {k: v for k, v in found.items() if v and os.path.normcase(v) != os.path.normcase(paths.get(k) or "")}


def detect_apply():
    """Save every folder detect_paths finds that isn't set yet (or doesn't exist any more)."""
    paths = load_tracked()["paths"]
    done = []
    for k, v in detect_paths().items():
        if not paths.get(k) or check_path(k, paths[k])[0] == "bad":
            if set_path(k, v)["ok"]:
                done.append(PATH_FIELDS[k][0])
    return {"ok": True, "found": done,
            "msg": ("Found: " + ", ".join(done) + ".") if done else "Nothing new found: set the rest with Browse."}


def paths_view():
    """Every folder setting: what's saved, what's used, and whether it looks right."""
    paths = load_tracked()["paths"]
    defaults = path_defaults()
    out = []
    for k, (label, about, kind) in PATH_FIELDS.items():
        if k == main_id(paths) and paths.get("runner") or k == "runner_source" and not paths.get(k) and paths.get("main") and not is_vodka(paths):
            continue   # (the main launcher's folder is the runner folder; the source folder is only Vodka's)
        saved = (main_home(paths) if k == "runner" else paths.get(k)) or ""
        used = saved or defaults.get(k, "")
        state, msg = check_path(k, used)
        if not saved and used:
            msg = "Default. " + msg
        out.append({"key": k, "label": label, "about": about, "kind": kind, "value": saved, "used": used,
                    "state": state, "msg": msg})
    return {"fields": out, "data": DATA, "first_run": not (paths.get("game") or paths.get("runner"))}


def set_path(key, value):
    """Save one folder (empty: back to its default / unset). A folder that doesn't exist isn't saved."""
    if key not in PATH_FIELDS:
        return {"ok": False, "msg": "Unknown folder setting."}
    v = (value or "").strip().strip('"')
    if v:
        v = os.path.normpath(os.path.abspath(os.path.expandvars(v)))
        v = program_dir(v) if key == "runner" or key in launchers() else v
    state, msg = check_path(key, v) if v else ("ok", "Back to its default.")
    if state == "bad":
        return {"ok": False, "msg": "%s: %s Nothing saved." % (PATH_FIELDS[key][0], msg)}
    with FILE_LOCK:
        data = load_tracked()
        p = data["paths"]
        lid = next((i for i, k in launchers().items() if key == "runner" and v and os.path.isfile(os.path.join(v, k["exe"]))), None)
        if lid and lid != main_id(p) and p.get("runner") and any(m.get("toggle") for m in data["mods"]):
            return {"ok": False, "msg": "That's %s's folder, and %s is the main launcher now, with your mods in it. To change that: "
                                        "Settings > Launchers, Make it the main launcher. Nothing saved." % (launchers()[lid]["name"], main_name(p))}
        if v:
            p[key] = v
        else:
            p.pop(key, None)
        lid = lid or (main_id(p) if p.get("main") else None)
        if key == "larp_mods" and lid:   # that launcher's own setting, remembered for when another one is the main one
            p.pop(lid + "_mods", None)
            if v:
                p[lid + "_mods"] = v
        if key in ("runner", "larp_mods") and lid:   # every folder of the main launcher follows from its home and its layout
            home = v if key == "runner" and v else main_home(p)
            if key == "runner" and p.get("larp_mods") and not p.get("main") and _norm(p["larp_mods"]) != _norm(os.path.join(home, "mods")):
                p[lid + "_mods"] = p["larp_mods"]
            if home and os.path.isdir(home):
                p.update(launcher_paths(p, lid, home))
        save_json(TRACKED, data)
    _VODKA_CARS.clear()
    return {"ok": True, "state": state, "msg": "%s saved. %s" % (PATH_FIELDS[key][0], msg)}


def running_exe(name):
    """Full path of a running program (first match), or None."""
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k.OpenProcess.restype = wt.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    snap = k.CreateToolhelp32Snapshot(2, 0)
    if not snap or snap == wt.HANDLE(-1).value:
        return None
    e = _PE32()
    e.dwSize = ctypes.sizeof(e)
    try:
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == name.lower():
                h = k.OpenProcess(0x1000, False, e.th32ProcessID)   # PROCESS_QUERY_LIMITED_INFORMATION
                if h:
                    try:
                        buf, n = ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
                        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                            return buf.value
                    finally:
                        k.CloseHandle(h)
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return None


def installed_version(spec, paths):
    """Returns (version_text, version_label, note)."""
    kind = spec.get("type", "none")
    if kind == "none":
        return spec.get("had"), spec.get("label", "not installed (watching)"), ""
    if kind == "file_version":
        p = expand(spec["path"], paths)
        if not os.path.exists(p) and os.path.exists(p + OFF):
            p += OFF  # turned off in the mod manager: still has its version
        if not os.path.exists(p):
            return None, "not found", p
        v = file_version(p)
        return v, v or "?", ""
    if kind == "regex_file":
        p = expand(spec["path"], paths)
        if not os.path.exists(p):
            return None, "not found", p
        with open(p, encoding="utf-8", errors="replace") as f:
            text = f.read()
        found = re.findall(spec["regex"], text)
        if not found:
            return None, "?", ""
        v = found[-1] if spec.get("last") else found[0]
        if isinstance(v, tuple):
            v = ".".join(v)
        return v, spec.get("label", "{}").format(v), ""
    if kind == "file_exists":  # a file with no version inside: the version is the release that was copied in
        if not os.path.exists(expand(spec["path"], paths)):
            return None, "not installed", ""
        return spec["version"], spec["version"], ""
    if kind == "vicerpf_mod":  # an archive mod installed with vicerpf (its mods.json lists it)
        listed = load_json(expand(spec["mods_json"], paths), {}).get("mods", [])
        if not any(x.get("name") == spec["name"] for x in listed):
            return None, "not installed", ""
        return spec["version"], spec["version"], ""
    if kind == "vise":
        bundle = load_json(expand(spec["bundle"], paths), {})
        v = bundle.get("version")
        loader = expand(spec["loader"], paths)
        if not v:
            return None, "not installed", ""
        state = "on" if os.path.exists(loader) else "off" if os.path.exists(loader + ".off") else "loader missing"
        note = "" if not is_vodka(paths) or vise_profile_patched(paths) else "car-hook fix missing: Settings > VISE car hook"
        return v, "%s (%s)" % (v, state), note
    if kind == "sixm":  # the build is found by the DLL's hash: SixM no longer writes it in its log
        return _sixm_version(spec, paths)
    if kind == "sha256_known":  # a DLL with no version inside (vicerpf_mods.dll): its SHA-256 looked up in "known"
        p = expand(spec["path"], paths)
        if not os.path.exists(p) and os.path.exists(p + OFF):
            p += OFF
        if not os.path.exists(p):
            return None, "not found", p
        v = (spec.get("known") or {}).get(_sha256(p))
        return (v, v, "") if v else (None, "?", "this file matches no release Orion knows")
    if kind == "cnf_loader":  # cnf-loader's file beside cnf.exe, known by what is in it (CNF's DLC pack has the same file name)
        home = cnf_home(paths)
        a = CNF.avrt(os.path.join(home, "avrt.dll")) if home else None
        if not a or a[0] != "cnf-loader":
            return None, "not installed", ""
        known, v = max(CNF.LOADERS.values(), key=nums), a[1]
        if not v:   # (a release after the newest one on that list: does Windows find a version in the file?)
            v = file_version(os.path.join(home, "avrt.dll"))
            v = v if nums(v) > nums(known) else ""
        return (v, v, "") if v else (None, "newer than %s or unknown" % known, "Orion knows the avrt.dll of cnf-loader's releases up to %s. This one is none of them, "
                                     "and doesn't name its version." % known)
    if kind == "vcs_set":  # Vice City Studio's installed set: how many mods, by name
        ms = vcs_mods(paths)
        if not ms and not vcs_active(paths):
            return None, "nothing installed", ""
        return "-", "%d mod%s: %s" % (len(ms), "" if len(ms) == 1 else "s", ", ".join(m["name"] for m in ms[:4]) or "?"), ""
    return None, "?", "unknown installed type " + kind


SIXM_BUILDS = os.path.join(STATE, "sixm-builds.json")


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sixm_version(spec, paths):
    """SixM's build: the installed sixm.dll's SHA-256 looked up in the builds SixM itself downloaded
    (update.json) and in the SHA256SUMS.txt of FasterMP's releases (fetched once per unknown hash, kept)."""
    dll = expand(spec["path"], paths)
    if not os.path.exists(dll) and os.path.exists(dll + OFF):
        dll += OFF
    if not os.path.exists(dll):
        return None, "not found", dll
    known = load_json(SIXM_BUILDS, {"hashes": {}, "files": {}})
    st = os.stat(dll)
    stamp = "%d:%d" % (st.st_size, int(st.st_mtime))
    rec = known["files"].get(dll)
    if rec and rec.get("stamp") == stamp:
        digest = rec["sha256"]
    else:
        digest = _sha256(dll)
        known["files"][dll] = {"stamp": stamp, "sha256": digest}
    staged = load_json(expand(spec["staged"], paths), {}) if spec.get("staged") else {}
    if staged.get("sha256") and staged.get("build"):
        known["hashes"][staged["sha256"].lower()] = str(staged["build"])
    if digest not in known["hashes"] and known.get("asked", {}).get(digest, 0) < time.time() - 3600:
        try:  # an hour between tries for a hash no release lists
            for r in get_json("https://api.github.com/repos/%s/releases?per_page=12" % spec["repo"]):
                b = re.search(r"build (\d+)", r.get("name") or "")
                sums = next((a["browser_download_url"] for a in r.get("assets") or [] if a.get("name") == "SHA256SUMS.txt"), None)
                if not b or not sums:
                    continue
                for line in http_get(sums, accept="text/plain").splitlines():
                    parts = line.split()
                    if len(parts) == 2 and parts[1].lstrip("*") == "sixm.dll":
                        known["hashes"][parts[0].lower()] = b.group(1)
                if digest in known["hashes"]:
                    break
        except Exception:
            pass
        known.setdefault("asked", {})[digest] = time.time()
    save_json(SIXM_BUILDS, known)
    v = known["hashes"].get(digest)
    note = ""
    if staged.get("build") and staged.get("sha256", "").lower() != digest and (not v or int(staged["build"]) > int(v)):
        note = ("build %s is downloaded and waiting: SixM puts it in once the server you join runs it "
                "(or F9 > update now in game)" % staged["build"])
    if not v:
        return None, "build ?", note or "this sixm.dll matches no release"
    return v, spec.get("label", "{}").format(v), note


def _remote(m, discover=True):
    """The newest release of one tracked mod, as the cache keeps it. A mod on several sites is looked up on each:
    "sources" lists what each one has, and the top-level fields are the newest one's ("best" is its index)."""
    srcs = mod_sources(m)
    if not srcs:  # installed from a file with no project link
        return {"latest": None, "title": "", "url": "", "date": None, "notes": "", "err": ""}
    found, rels = [], []
    for i, s in enumerate(srcs):
        rel, f = release_info(s, m.get("latest_regex") if i == 0 else s.get("latest_regex"))
        found.append(f)
        rels.append(rel)
    if discover and not any(is_direct(s) for s in srcs):
        # only browser-only pages so far: one that links the mod's own GitHub/GTAHub repo adds it as a second source
        for s, rel in zip(list(srcs), rels):
            new = _discover_repo(m, rel, s) if rel and rel.get("repos") else None
            if new:
                srcs.append(new)
                found.append(release_info(new, new.get("latest_regex"))[1])
                break
    if len(found) == 1:
        return {k: found[0][k] for k in ("latest", "title", "url", "date", "notes", "err")}
    b = best_found(found)
    if b is None:  # none of them answered
        out = {k: found[0][k] for k in ("latest", "title", "url", "date", "notes")}
        out["err"] = "; ".join("%s: %s" % (f["site"], f["err"]) for f in found if f["err"]) or found[0]["err"]
    else:
        out = {k: found[b][k] for k in ("latest", "title", "url", "date", "notes")}
        out["err"] = ""
    out["best"] = b
    out["from"] = "%s (%s)" % (found[b]["site"], found[b]["ver"]) if b is not None else ""
    out["sources"] = [{k: f[k] for k in ("site", "key", "page", "direct", "latest", "ver", "url", "date", "err")} for f in found]
    return out


def _mtime_iso(path):
    try:
        return dt.datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(timespec="seconds")
    except OSError:
        return None


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _newer(latest_v, inst_v, m, paths):
    """Is the newest release newer than what's installed? A site that only gives an upload date (gta6-mods.fr
    without a version) is compared with the day it was installed here, not with the version number."""
    if _DATE.match(latest_v or "") and not _DATE.match(inst_v or ""):
        when = ((m.get("installer") or {}).get("when") or "")[:10]
        if not when:
            p = expand((m.get("installed") or {}).get("path", ""), paths)
            when = (_mtime_iso(p) or _mtime_iso(p + OFF) or "")[:10] if p else ""
        return bool(when) and latest_v > when
    c = ver_cmp(latest_v, inst_v)  # v1.3 = 1.3.0 = s21carloader-v1.3
    return c > 0 if c is not None else nums(latest_v) > nums(inst_v)


NOT_HERE = "not installed"


def compared(latest_v, inst_v, m, paths):
    """What to say about an installed version next to the newest release: (status, class)."""
    if not inst_v:
        return "installed version unknown", "bad"
    if not latest_v:
        return "no release to compare with", "watch"
    if _newer(latest_v, inst_v, m, paths):
        return "update available", "up"
    return "up to date", "ok"


def _row(m, paths, remote, bare, need):
    """One mod's row: what's on this PC (read now) and its newest release (from the last check). bare, need: is_bare(paths) and
    no_loader(paths), asked once for the whole list."""
    spec = m.get("installed", {})
    inst_v, inst_label, note = installed_version(spec, paths)
    aside = disabled_files(m, paths) if bare else []
    state = "off" if aside else mod_state(m, paths)
    if state == "off":
        inst_v = inst_v or spec.get("version") or spec.get("had")
        if "(off)" not in inst_label:
            inst_label = "%s (off)" % (inst_v or "?")
    watch = spec.get("type", "none") == "none" and state is None
    r = remote or {}
    latest_v, err = r.get("latest"), r.get("err", "")
    car_pack = (m.get("installer") or {}).get("kind") == "car-pack"
    car_kind = _car_kind(m)
    loader = vicerpf_loader_state(paths) if car_kind == "car-stream" and state == "on" else "on"
    if car_pack and state == "on" and not vodka_has_cars(paths):
        status, cls = "Vodka lost car support: press Restore car support", "bad"
    elif loader != "on":
        status, cls = "vicerpf_mods loader %s" % loader, "bad"
        note = "; ".join(x for x in (note, "the game shows the stock car until vicerpf_mods.dll is back on "
                                           "(Two-Car Garages' switch)") if x)
    elif car_kind and not mod_sources(m):
        status, cls = "your build", "watch"   # the Custom cars section shows a newer staged build
    elif not mod_sources(m):
        status, cls = "no update link", "watch"
    elif remote is None:
        status, cls = "not checked yet", "watch"
    elif err:
        status, cls = "couldn't check", "bad"
    elif watch:
        had = nums(inst_v)
        c = ver_cmp(latest_v, inst_v) if had and latest_v else None
        if had and latest_v and (c > 0 if c is not None else nums(latest_v) > had):
            status, cls = "newer than the %s you had" % inst_v, "up"
        else:
            status, cls = "watching", "watch"
    elif not inst_v and inst_label in ("not installed", "not found", "nothing installed"):
        status, cls = NOT_HERE, "watch"
    else:
        status, cls = compared(latest_v, inst_v, m, paths)
    # where it lives on this PC, and when that last changed
    t = m.get("toggle", {})
    cands = [expand(spec[k], paths) for k in ("bundle", "mods_json") if spec.get(k)]
    cands += [expand(f, paths) for f in t.get("files", [])]
    cands += [c + OFF for c in cands if c.lower().endswith((".dll", ".asi"))]
    if t.get("store"):
        man = load_json(_manifest_path(m["name"]), None)
        cands += [placer(t["dest"], paths)(f) for f in (man or {}).get("files", [])[:1]]
        cands.append(expand(t["store"], paths))
    if spec.get("path"):
        cands.append(expand(spec["path"], paths))
    main = next((c for c in cands if os.path.exists(c)), None)
    if m.get("app"):
        group = "app"
    elif state in ("on", "mixed") or (state is None and inst_v and not watch):
        group = "on"
    elif state == "off":
        group = "off"
    else:
        group = "none"
    if m.get("loader") or (m.get("installer") or {}).get("kind") == "vcs-set":
        warn = vcs_check(paths)
        if warn:
            note = "; ".join(x for x in [note] + warn if x)
            if m.get("loader") and any("Vice City Studio's build" in w for w in warn):
                status, cls = "VCS's loader is in: no loose files", "bad"
    srcs = r.get("sources") or []
    row = {"name": m["name"], "only": False, "page": repo_page(m.get("source") or {}), "installed": inst_label,
            "latest": latest_v, "title": r.get("title", ""), "url": r.get("url", ""), "date": r.get("date"),
            "notes": r.get("notes", ""), "status": status, "cls": cls, "kept": r.get("kept", ""),
            "note": "; ".join(x for x in (note, err, r.get("kept"), t.get("note", "") if state else "") if x),
            "how": m.get("how_to_update", ""), "watch_only": watch, "state": state, "group": group,
            "can_toggle": bool(t) and state in ("on", "off"), "changed": _mtime_iso(main) if main else None,
            "can_install": bool(mod_sources(m)) and not m.get("manual_install") and ((bool(t.get("store")) and state in ("on", "off")) or watch),
            # a mod on several sites: what each has, and the one the Download button uses ("GitHub (1.3)")
            "sources": [{k: x.get(k) for k in ("site", "key", "latest", "ver", "direct", "page", "url", "err")} for x in srcs],
            "dl_from": r.get("from", "") if len(srcs) > 1 else "",
            "can_uninstall": bool(t.get("store")) and state in ("on", "off"),
            "car_pack": bool(car_kind), "car_kind": car_kind,
            "loader": bool(m.get("loader")), "can_revert": bool(m.get("loader")) and bool(_loader_backups(paths)),
            "folder": (main if os.path.isdir(main) else os.path.dirname(main)) if main else None}
    said = []
    if aside:   # (its files have cnf-loader's names for a mod that's off: switch it on before it's updated or uninstalled)
        said.append("switched off by cnf-loader's own manager")
        row.update(can_install=False, can_uninstall=False)
    if bare and state and not m.get("app"):
        if not m.get("cnf_setup"):   # (not for VISE and Kerosene, which cnf_setup.py put there: see its own words at the top of My mods)
            said += CNF.warn(main_home(paths), m["name"], mod_files(m, paths), inst_v, page=repo_page(m.get("source") or {}))
        left = CNF.left_out(main_home(paths), _places(m, paths)) if state == "on" else []
        if left or state == "on" and need:
            row.update(status="not started by %s" % main_name(paths), cls="watch")
        said = left + said + ([_partly_off(m, paths)] if state == "mixed" else [])
    if state == "on":
        status, say = viper_says(m, paths)
        said.append(say)
        if status and row["cls"] != "up":
            row.update(status=status, cls="watch")
    row["note"] = "; ".join([x for x in [row["note"]] if x] + [x for x in said if x and x not in row["note"]]).replace(".; ", ". ")
    if state != "on" and not m.get("app") and not works_in(m, main_id(paths)):   # made for another launcher: no switch and no Download here
        row["own"] = {k: row[k] for k in ("status", "cls", "note", "can_install")}   # (what a launcher it's for shows)
        row.update(only=True, status="not for %s" % main_name(paths), cls="watch", note=_not_here(m, paths), group="other",
                   can_toggle=False, can_install=False)
    return row


def _app_gone(m, paths):
    """The entry of a launcher that isn't on this PC any more (Vodka's own, once its source folder is gone)."""
    p = (m.get("installed") or {}).get("path") or ""
    return bool(m.get("app")) and p.startswith("{runner_source}") and not is_vodka(paths) and not os.path.exists(expand(p, paths))


def manager_view():
    """Every tracked mod with its on/off state read now, and the newest releases from the last check."""
    with one_look():
        return _manager_view()


def _manager_view():
    data = load_tracked()
    paths = data.get("paths", {})
    cache = load_json(UPDATES_CACHE, None) or {}
    remote = {}
    for x in cache.get("rows", []):  # (older caches kept the release fields on the row itself)
        remote[x["name"]] = x.get("remote") or ({k: x.get(k) for k in ("latest", "title", "url", "date", "notes")}
                                                if "latest" in x else None)
        if "remote" not in x and remote[x["name"]] is not None:
            remote[x["name"]]["err"] = x["note"] if x.get("status") == "couldn't check" else ""
    try:
        with FILE_LOCK:
            if vcs_sync(data):
                save_json(TRACKED, data)
                data = load_tracked()
    except Exception:
        pass
    bare = is_bare(paths)
    need = no_loader(paths) if bare else ""
    rows = [_row(m, paths, remote.get(m["name"]), bare, need) for m in data["mods"] if not _app_gone(m, paths)]
    try:
        cars = cars_view(data, rows)
        vrows, vcars = _vcs_rows(data, rows)
        if vcars:  # VCS cars join the choosers of the GTA car they replace
            cars.update(vcars)
            state = {r["name"]: r["state"] for r in rows + vrows}
            by_host = {}
            for n, c in cars.items():
                by_host.setdefault(c["host"], []).append(n)
            for n, c in cars.items():
                ns = sorted(by_host.get(c["host"], []))
                c["shares"] = [{"name": x, "short": cars[x]["short"], "state": state.get(x)} for x in ns] if len(ns) > 1 else []
            rows = rows + vrows
    except Exception as e:  # the Custom cars details are extras: never break the list
        cars = {"error": short_err(e)}
    try:
        presets = presets_view({r["name"]: r["state"] == "on" for r in rows if r["can_toggle"]})
    except Exception as e:
        presets = {"presets": [], "current": None, "error": short_err(e)}
    return {"checked": cache.get("checked"), "game_running": game_running(), "rows": rows, "cars": cars, "presets": presets}


# ---------------------------------------------------------------- Custom cars (car packs): what each one is at a glance
# Your own car builds, if you make any: <Orion's data folder>\car-builds\cars\<car>\port.json (pack_name, title, host) and
# renders\*.png, finished zips in staged\, a FIXLIST.md table. All optional: downloaded packs work without the folder.
CARPORT = next((p for p in (os.path.join(DATA, "car-builds"), os.path.join(DATA, "carport")) if os.path.isdir(p)),
               os.path.join(DATA, "car-builds"))


def _host_titles(paths):
    """{model: in-game name} from Kerosene's vehicles.txt (category|model|key|title=...;...)."""
    out = {}
    try:
        lines = _read_text(in_folder(paths, "runner", "mods", "Kerosene", "vehicles.txt")).splitlines()
    except Exception:
        return out
    for line in lines:
        parts = line.strip().split("|")
        if line.startswith("#") or len(parts) < 4:
            continue
        kv = dict(x.split("=", 1) for x in parts[3].split(";") if "=" in x)
        t = kv.get("title") or kv.get("name")
        if t and (parts[1].lower() not in out or "title" in kv and not out[parts[1].lower()][1]):
            out[parts[1].lower()] = (t, "title" in kv)
    return {k: v[0] for k, v in out.items()}


def _fixlist():
    """[(car cell, problem, status)] from car-builds\\FIXLIST.md's tables."""
    rows = []
    try:
        text = _read_text(os.path.join(CARPORT, "FIXLIST.md"))
    except Exception:
        return rows
    for line in (text or "").splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(c) >= 4 and c[0] not in ("Car", "") and not set(c[0]) <= set("-"):
            rows.append((c[0], c[1], c[-1]))
    return rows


@functools.lru_cache(maxsize=4096)
def _fix_cell(cell):
    """A FIXLIST row's Car cell taken apart: (is it about a full-detail build, its GTA cars, its car names)."""
    vcs = bool(re.search(r"\bVCS\b|full detail", cell, re.I))
    cell = re.sub(r"\bVCS\b|full detail", "", cell, flags=re.I)  # build tags, not car names
    hosts = re.findall(r"\(([^)]*)\)", cell)
    return vcs, hosts, [_alnum(x) for x in re.sub(r"\([^)]*\)", "", cell).split(",") if _alnum(x)]


def _fix_hits(cell, car, by_host):
    """Is a FIXLIST row (its Car cell, e.g. '992 Turbo S (comet7)' or 'RC F, RS3, E63, RSX') about this car?"""
    vcs, hosts, names = _fix_cell(cell)
    if vcs and car.get("kind") == "car-stream" and any(h.strip().lower() == car["host"] for h in hosts):
        return True  # a full-detail row names its GTA car: one full-detail pack per car
    short, title = _alnum(car["short"]), _alnum(car["real"])
    by_name = any(n == short or short.startswith(n) or n.startswith(short) or (len(n) > 3 and n in title) for n in names)
    if any(h.strip().lower() == car["host"] for h in hosts):
        return by_name or len(by_host.get(car["host"], [])) == 1
    return by_name and not hosts


def cars_view(data, rows):
    """{tracked name: car details} for every car pack: real car, the GTA car it replaces, staged builds, fix-list items."""
    paths = data.get("paths", {})
    state = {r["name"]: r["state"] for r in rows}
    ports = _own_builds()
    cars_dir = os.path.join(CARPORT, "cars")
    staged = {}
    sdir = os.path.join(CARPORT, "staged")
    # staged\STAGED-STATUS.json: {zip: {"state": "superseded"|"held", "why": ...}}. Superseded zips are older than the
    # live pack (its fixes went on as hot-swaps: installing would undo them); held ones are alternates kept off on purpose.
    sstat = load_json(os.path.join(sdir, "STAGED-STATUS.json"), {}) if os.path.isdir(sdir) else {}
    held = {}
    for f in os.listdir(sdir) if os.path.isdir(sdir) else []:
        mm = re.match(r"(.+)-(\d[\w.]*)\.zip$", f, re.I)
        s = (sstat.get(f) or {}).get("state")
        if mm and s == "held":
            held.setdefault(mm.group(1).lower(), []).append({"version": mm.group(2), "why": sstat[f].get("why", "")})
        if s in ("held", "superseded"):
            continue
        if mm and (mm.group(1).lower() not in staged or nums(mm.group(2)) > nums(staged[mm.group(1).lower()][0])):
            staged[mm.group(1).lower()] = (mm.group(2), os.path.join(sdir, f))
    titles = _host_titles(paths)
    out = {}
    loader = None
    for m in data["mods"]:
        kind = _car_kind(m)
        if not kind:
            continue
        t = m.get("toggle") or {}
        pack = os.path.basename(expand(t.get("dest", ""), paths)) if t.get("dest") else ""
        own = m.get("car") or {}
        d, pj = ports.get(pack.lower(), (None, {}))
        if not d and own.get("port"):  # a full-detail pack names its car-builds folder
            d = own["port"] if os.path.isdir(os.path.join(cars_dir, own["port"])) else None
            pj = load_json(os.path.join(cars_dir, d, "port.json"), {}) if d else {}
        pt = pj.get("title", "")
        src = own.get("source") or ("FH6 · your mod" if "user's FH6 mod" in pt else "FH6 · mod" if re.search(r"FH6 mod", pt)
                                    else "FH6 · stock car" if "Forza Horizon 6" in pt else "downloaded pack")
        real = own.get("title") or re.sub(r"\s+from (Forza Horizon 6|an FH6 mod)$", "", pt) or m["name"]
        real = re.sub(r"\s*\((user's )?FH6 mod\)", "", real).strip()
        host = (own.get("host") or pj.get("host") or (pack.rsplit("-", 1)[-1] if "-" in pack else "")).lower()
        ver = (m.get("installer") or {}).get("version") or (m.get("installed") or {}).get("version") or ""
        st = staged.get(pack.lower())
        renders = os.path.join(cars_dir, d, "renders") if d else ""
        out[m["name"]] = {"real": real, "short": own.get("short") or pj.get("short") or m["name"].split()[0],
                          "host": host, "host_title": titles.get(host, host.capitalize()), "version": ver,
                          "origin": own.get("origin") or ("your build" if d else "download"),
                          "staged": {"version": st[0], "path": st[1]} if st and ver and nums(st[0]) > nums(ver) else None,
                          "held": held.get(pack.lower(), []), "pack": pack,
                          "renders": renders if renders and os.path.isdir(renders) else None, "dir": d,
                          "source": src, "about": own.get("about", ""), "kind": kind}
        if kind == "car-stream":
            loader = loader or vicerpf_loader_state(paths)
            out[m["name"]].update(detail="full detail", loader=loader)
    try:  # badge textures (store textures) of full-detail packs 1.1+: count and whether they're in game
        for n, b in storetex_view(data).items():
            if n in out:
                out[n]["badges"] = b
    except Exception as e:
        for n in out:
            if out[n]["kind"] == "car-stream":
                out[n].setdefault("badges_error", short_err(e))
    by_host = {}
    for n, c in out.items():
        by_host.setdefault(c["host"], []).append(n)
    fixes = _fixlist()
    for n, c in out.items():
        c["shares"] = [{"name": x, "short": out[x]["short"], "state": state.get(x)} for x in sorted(by_host.get(c["host"], []))] \
            if len(by_host.get(c["host"], [])) > 1 else []
        # full-detail (VCS) packs and the old squeezed packs are separate builds: each shows only its own rows
        # (a row about the VCS build says "VCS" or "full detail" in its Car cell)
        c["fixes"] = [{"car": cell, "problem": prob, "status": s} for cell, prob, s in fixes
                      if _fix_cell(cell)[0] == (c["kind"] == "car-stream") and _fix_hits(cell, c, by_host)
                      and not s.lower().startswith(("fixed", "done"))]
        c["open"] = sum(1 for f in c["fixes"] if f["status"].lower() != "note")
    # car-builds\OPEN-NOW.json: the curated list of what is really still open per pack (FIXLIST.md is the full history,
    # so many of its rows are long done or replaced). When a pack has an entry there, Orion shows that instead.
    now = load_json(os.path.join(CARPORT, "OPEN-NOW.json"), {})
    packs = now.get("packs", {}) if isinstance(now, dict) else {}
    for n, c in out.items():
        pk = next((k for k in packs if k.lower() == (c.get("pack") or "").lower()), None)
        if pk is not None:
            c["fixes"] = [{"car": c["short"], "problem": f.get("problem", ""), "status": f.get("status", "")} for f in packs[pk]]
            c["open"] = sum(1 for f in c["fixes"] if f["status"].lower() != "note")
            c["fixes_checked"] = now.get("checked", "")
    return out


_THUMB_CARS = {}


def car_thumb(name):
    """A small picture of a car pack (from car-builds\\cars\\<car>\\renders) as a data: URL, or None. Cached in state\\car-thumbs."""
    import base64
    data = load_tracked()
    if _THUMB_CARS.get("t", 0) < time.time() - 5:   # (the page asks for every car's picture, one after the other)
        _THUMB_CARS.update(v=cars_view(data, []), t=time.time())
    c = _THUMB_CARS["v"].get(name) or {}
    rd = c.get("renders")
    pics = []
    # an in-game photo from the car test (car-builds\ingame-shots\latest\<host>.jpg) wins when it is newer than the
    # installed build, so the card shows the car as it looks in the game
    shot = os.path.join(CARPORT, "ingame-shots", "latest", "%s.jpg" % c.get("host", ""))
    if c.get("host") and os.path.isfile(shot):
        inst = expand((next((m for m in data["mods"] if m["name"] == name), {}).get("toggle") or {}).get("dest", ""), data.get("paths", {}))
        if inst and os.path.exists(inst) and os.path.getmtime(shot) >= os.path.getmtime(inst):   # only the pack that is on (two packs can share a host)
            pics.append(shot)
    if rd:
        pics += [os.path.join(rd, "%s_%s.png" % (c["dir"], k)) for k in ("card", "hi_front34", "views", "hi")]
        pics += sorted(os.path.join(rd, f) for f in os.listdir(rd) if re.search(r"_hi.*\.png$", f, re.I))
    pic = next((p for p in pics if os.path.isfile(p)), None)
    if not pic:
        return None
    out = os.path.join(STATE, "car-thumbs", "%s-%s%d-640.jpg" % (c.get("dir") or c.get("host"), "ig-" if pic.endswith(".jpg") else "", int(os.path.getmtime(pic))))   # 640 wide: sharp in the hover preview
    if not os.path.isfile(out):
        try:
            from PIL import Image
        except ImportError:
            return None
        os.makedirs(os.path.dirname(out), exist_ok=True)
        im = Image.open(pic).convert("RGB")
        im.thumbnail((640, 400))
        bg = (20, 23, 29)  # the renders' magenta backdrop -> Orion's panel colour
        if not pic.endswith(".jpg"):
            im.putdata([bg if r > 150 and b > 150 and g < 110 and abs(r - b) < 90 else (r, g, b) for r, g, b in im.getdata()])
        im.save(out, "JPEG", quality=82)
    with open(out, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()


def car_choose(host, name=None):
    """Which car pack replaces one GTA car: name, or None for the stock car. Switches the others off first, then name on."""
    if game_running():
        return {"ok": False, "msg": "Close the game first: mods are picked up when it starts."}
    data = load_tracked()
    packs = [n for n, c in cars_view(data, []).items() if c["host"] == (host or "").lower()]
    if name and name not in packs:
        if name.startswith("VCS: "):
            return {"ok": False, "msg": "VCS cars are switched in Vice City Studio's Mod Manager (or all at once with %s)." % VCS_NAME}
        return {"ok": False, "msg": "%s doesn't replace the %s." % (name, host)}
    vh = _vcs_hosts(data["paths"]).get((host or "").lower())
    if vh and name:
        return {"ok": False, "msg": "Nothing switched: the VCS mod %s replaces the %s now. Uninstall it in Vice City Studio, or "
                                    "switch %s off, first." % (vh, host, VCS_NAME)}
    now = _switchable(data)
    msgs = []
    for n in packs:
        if n != name and now.get(n):
            r = mod_set(n, False)
            if not r["ok"]:
                return {"ok": False, "msg": "Nothing more changed: %s" % r["msg"]}
            msgs.append("%s off" % n)
    if name and not now.get(name):
        r = mod_set(name, True)
        if not r["ok"]:
            return {"ok": False, "msg": r["msg"] + (" (%s)" % ", ".join(msgs) if msgs else "")}
        msgs.append("%s on" % name)
    if not msgs:
        return {"ok": True, "msg": "Already set: nothing switched."}
    return {"ok": True, "msg": "%s: %s. It takes effect next time the game starts." % (host.capitalize(), ", ".join(msgs))}


def refresh_one(name):
    """Look up one mod's newest release now (after an install) so its row is right straight away."""
    m = next((x for x in load_tracked()["mods"] if x["name"] == name), None)
    if not m:
        return
    rem = _remote(m)
    with FILE_LOCK:
        cache = load_json(UPDATES_CACHE, None) or {"checked": None, "rows": []}
        cache["rows"] = [r for r in cache["rows"] if r.get("name") != name] + [{"name": name, "remote": rem}]
        save_json(UPDATES_CACHE, cache)


def check_updates(progress=None):
    data = load_tracked()
    rows = []
    last = {x["name"]: x for x in (load_json(UPDATES_CACHE, None) or {}).get("rows", [])}
    for m in data["mods"]:
        _p(progress, "Checking %s..." % m["name"])
        r, key = _remote(m), [site_key(s) for s in mod_sources(m)]
        old = last.get(m["name"]) or {}
        if r.get("err") and old.get("key") == key and old.get("remote") and not old["remote"].get("err"):
            r = dict(old["remote"], err="", kept=r["err"] + "; this is the release from an earlier check")
        rows.append({"name": m["name"], "key": key, "remote": r})
    save_json(UPDATES_CACHE, {"checked": now_iso(), "rows": rows})
    return manager_view()


# ---------------------------------------------------------------- mod manager: turning mods on and off
# A mod is switched off one of two ways (its "toggle" in tracked.json):
#   files: each file is renamed to <name>.off (the runner and ViceHook only load .dll/.asi);
#   store: the mod's files sit in a backup folder while off and are moved into place to turn it on
#          (a list of what was moved is kept in state\toggles, so turning it off moves exactly those back).

OFF = ".off"
TOGGLES = os.path.join(STATE, "toggles")


def _manifest_path(name):
    return os.path.join(TOGGLES, re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") + ".json")


def _store_files(store):
    out = []
    for root, _dirs, files in os.walk(store):
        d = root[len(store):].lstrip("\\/")
        out += [d + "\\" + f for f in files] if d else files
    return out


def _any_file(store):
    return any(files for _root, _dirs, files in os.walk(store))


def _prune(top, rels):
    """Remove folders under top that the moved files leave empty (never top itself)."""
    dirs = set()
    for r in rels:
        d = os.path.dirname(r)
        while d:
            dirs.add(d)
            d = os.path.dirname(d)
    for d in sorted(dirs, key=len, reverse=True):
        p = os.path.join(top, d)
        try:
            if os.path.isdir(p) and not os.listdir(p):
                os.rmdir(p)
        except OSError:
            pass


def _prune_at(files, paths, dest):
    """Remove the folders these files left empty, but none a launcher starts its mods from."""
    stay = {_norm(p) for p in [expand(dest, paths), main_home(paths), in_folder(paths, "larp_mods"), in_folder(paths, "runner")]
            + [in_folder(paths, "runner", x) for x in RUNNER_DIRS] if p}
    for d in sorted({os.path.dirname(f) for f in files}, key=len, reverse=True):
        try:
            while d and _norm(d) not in stay and os.path.isdir(d) and not os.listdir(d):
                os.rmdir(d)
                d = os.path.dirname(d)
        except OSError:
            pass


def mod_state(m, paths):
    """'on', 'off', 'mixed', 'missing', or None when the mod has no on/off switch."""
    t = m.get("toggle")
    if not t:
        return None
    if "files" in t:
        fs = [expand(f, paths) for f in t["files"]]
        on = sum(exists(f) for f in fs)
        off = sum(exists(f + OFF) for f in fs)
        if on == len(fs) and not off:
            return "on"
        if off == len(fs) and not on:
            return "off"
        return "missing" if not on and not off else "mixed"
    store, dest = expand(t["store"], paths), expand(t["dest"], paths)
    if t.get("whole"):  # everything in dest (the VCS rebuilt set): no list of files, VCS changes it on its own
        here = os.path.isdir(dest) and bool(_whole_files(dest, paths))  # (not Orion's badge-texture stores)
        stored = _any_file(store)
        return "mixed" if here and stored else "on" if here else "off" if stored else "missing"
    man = load_json(_manifest_path(m["name"]), None)
    stored = _any_file(store)
    if man:
        at = placer(t["dest"], paths)
        here = all(exists(at(r)) for r in man["files"])
        return "on" if here and not stored else "mixed"
    return "off" if stored else "missing"


def mod_files(m, paths):
    """The names of a mod's files: where it's on by its list, else from its kept copy."""
    t = m.get("toggle") or {}
    if t.get("files"):
        return [os.path.basename(f) for f in t["files"]]
    man = load_json(_manifest_path(m["name"]), None) if t.get("store") else None
    return (man or {}).get("files") or (_store_files(expand(t["store"], paths)) if t.get("store") and not t.get("whole") else [])


def _places(m, paths):
    """Where the files of a mod that's in the main launcher belong, each with its full path (by its switch, or by the list of what went in)."""
    t = m.get("toggle") or {}
    if t.get("files"):
        return [expand(f, paths) for f in t["files"]]
    man = load_json(_manifest_path(m["name"]), None) if t.get("store") and not t.get("whole") else None
    at = placer(t["dest"], paths) if man else None
    return [at(f) for f in man["files"]] if man else []


def disabled_files(m, paths, part=False):
    """[(its name while it's off, its own name)] when cnf-loader's own manager switched this mod off. Only asked when CNF is the main
    launcher. It isn't off while anything of it would still start. part: whatever that manager switched off, even if it isn't all of it."""
    fs = _places(m, paths)
    off = [(f + CNF.OFF, f) for f in fs if not exists(f) and exists(f + CNF.OFF)]
    if part or not off:
        return off
    here = [f for f in fs if exists(f)]
    return off if len(off) + len(here) == len(fs) and not any(f.lower().endswith((".dll", ".asi", ".luau", ".lua")) for f in here) else []


def _partly_off(m, paths):
    """Why a mod is half on, half off in CNF, if cnf-loader's own manager did it; else ""."""
    off = [os.path.basename(a) for a, _ in disabled_files(m, paths, True)]
    return "Some of its files were switched off by cnf-loader's own manager (%s): switch them on there." % ", ".join(off[:4]) if off else ""


VIPER_NOTE = "It's made for VIper (github.com/viper-community/viper): only VIper's own loader starts it, no launcher does that by itself."
VIPER_ELSEWHERE = ("It's made for VIper, and VIper is on this PC. Its usual install starts the mods in %LOCALAPPDATA%\\VIper\\mods, though, so this one's .dll "
                   "has to be there too (see VIper's read-me).")


@functools.lru_cache(maxsize=256)
def _viper_table(path, size, mtime):
    """Does a DLL export VIPER_LINK, the table that VIper's loader fills in the mods made for it? (Only its headers and its list of
    exports are read. 32-bit and most .NET files have none: the game can't load those anyway.)"""
    with open(path, "rb") as f:
        def get(at, form):
            f.seek(at)
            return struct.unpack(form, f.read(struct.calcsize(form)))
        try:
            pe = get(60, "<I")[0]
            sig, n, opt, magic = get(pe, "<4s2xH12xH2xH")
            if sig != b"PE\0\0" or magic != 0x20B:
                return False
            parts = [get(pe + 32 + opt + 40 * i, "<4I") for i in range(n)]   # size in memory, address, size and place in the file
            at = lambda a: next((a - v + p for m, v, r, p in parts if v <= a < v + max(m, r)), size)   # (an address in none of them: the file's end)
            count, _, names = get(at(get(pe + 136, "<I")[0]) + 24, "<3I")
            for a in get(at(names), "<%dI" % min(count, 5000)):
                f.seek(at(a))
                if f.read(11) == b"VIPER_LINK\0":
                    return True
        except struct.error:   # (the file ends before that)
            pass
    return False


def is_viper(path):
    try:
        st = os.stat(path)
        return _viper_table(path, st.st_size, st.st_mtime_ns)
    except OSError:
        return False


def viper_at(paths):
    """Where VIper itself is: "here" when it's in the main launcher (it then starts the mods there), "own" when it's only in the folder its
    installer makes, or "". Its viper_core.dll says so: it's always with the small file that starts it, or in a viper\\core folder there."""
    has = lambda d: bool(d) and any(os.path.isfile(os.path.join(d, x, "viper_core.dll")) for x in ("", r"viper\core"))
    if any(has(d) for d in (in_folder(paths, "larp_mods"), in_folder(paths, "runner", "mods"), main_home(paths))):
        return "here"
    local = os.environ.get("LOCALAPPDATA")
    return "own" if local and has(os.path.join(local, "VIper")) else ""


def viper_says(m, paths, path=""):
    """(status, note) for a mod that only VIper can start; both "" for any other mod, and when VIper is there for it. path: its .dll, if
    that isn't where the main launcher has it."""
    if (m.get("installer") or {}).get("kind") != "vodka-dll":
        return "", ""
    path = path or expand((m.get("installed") or {}).get("path") or "", paths)
    if not path.lower().endswith(".dll") or not is_viper(path):
        return "", ""
    return {"here": ("", ""), "own": ("", VIPER_ELSEWHERE)}.get(viper_at(paths), ("needs VIper", VIPER_NOTE))


def _history(msg):
    os.makedirs(TOGGLES, exist_ok=True)
    with open(os.path.join(TOGGLES, "history.log"), "a", encoding="utf-8") as f:
        f.write("%s  %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))


SIGN_MODS = ("Real Miami Signage", "Welcome to Miami")


def mod_set(name, on):
    """Turn one mod on or off. Nothing is deleted: files are renamed or moved, and moved back on failure."""
    data = load_tracked()
    paths = data["paths"]
    if closed(paths):
        return {"ok": False, "msg": closed(paths)}
    m = next((x for x in data["mods"] if x["name"] == name), None)
    if not m or not m.get("toggle"):
        return {"ok": False, "msg": "%s can't be switched on or off here." % name}
    want = "on" if on else "off"
    gap = next((g for g in (unresolved(expand(x, paths)) for x in list(m["toggle"].get("files", []))
                                + [m["toggle"].get("store", ""), m["toggle"].get("dest", "")]) if g), None)
    if gap:
        return {"ok": False, "msg": need_folder(gap)}
    bare = is_bare(paths)
    need = no_loader(paths, files=[os.path.basename(f) for f in _places(m, paths)]) if on and bare else ""
    if need:
        return {"ok": False, "msg": "Nothing changed: " + need}
    aside = disabled_files(m, paths) if bare else []   # switched off by cnf-loader's own manager: its files only have another name
    state = "off" if aside else mod_state(m, paths)
    if state == want:
        return {"ok": True, "msg": "%s is already %s." % (name, want)}
    if bare and state == "mixed" and _partly_off(m, paths):
        return {"ok": False, "msg": "Nothing changed: %s is half on, half off. %s" % (name, _partly_off(m, paths))}
    if state not in ("on", "off"):
        return {"ok": False, "msg": "Nothing changed: %s's files look %s (some on, some off, or gone). Put them all back as .dll/.asi or all as .off by hand, then try again." % (name, state)}
    if on and not works_in(m, main_id(paths)):
        return {"ok": False, "msg": "Nothing changed: %s isn't for %s. %s" % (name, main_name(paths), _not_here(m, paths))}
    fp0 = read_patch_fingerprint(paths)[0]
    combo_on = bool((load_json(COMBO_STATE, None) or {}).get("active"))
    toggled = {os.path.basename(expand(x, paths)).lower() for x in m["toggle"].get("files", [])}
    if on and combo_on and toggled & {"s21carloader.dll", "carloader.dll"}:
        return {"ok": False, "msg": "Nothing changed: the %s set is on, and %s would take over the same game reads. "
                                    "Turn the set off first." % (COMBO_NAME.lower(), name)}
    if on and name in SIGN_MODS:  # both rewrite the same city signs: one at a time
        rival = next((x["name"] for x in data["mods"] if x["name"] in SIGN_MODS and x["name"] != name and mod_state(x, paths) != "off"
                      and not (bare and disabled_files(x, paths))), None)
        if rival:
            return {"ok": False, "msg": "Nothing changed: %s changes the same signs. Switch it off first (or use a preset)." % rival}
    if on:
        other = _car_clash(m, paths)
        if other:
            return {"ok": False, "msg": "Nothing changed: the car pack %s already replaces the same car. Switch it off first (only one car per original car)." % other}
    t = m["toggle"]
    done = []
    os.makedirs(TOGGLES, exist_ok=True)
    try:
        if aside:
            for a, b in aside:
                os.replace(a, b)
                done.append((a, b))
        elif "files" in t:
            for f in (expand(x, paths) for x in t["files"]):
                a, b = (f + OFF, f) if on else (f, f + OFF)
                os.replace(a, b)
                done.append((a, b))
        else:
            store, dest, at = expand(t["store"], paths), expand(t["dest"], paths), placer(t["dest"], paths)
            mp = _manifest_path(name)
            if t.get("whole"):  # move everything (same drive: renames, even for a 76 GB levels.rpf)
                a_dir, b_dir = (store, dest) if on else (dest, store)
                rels = _whole_files(a_dir, paths)  # Orion's badge-texture stores in the rpf folder stay where they are
                if os.path.isdir(b_dir) and _whole_files(b_dir, paths):
                    return {"ok": False, "msg": "Nothing changed: %s already has files (VCS installed something new while "
                                                "these were off?). Move them out by hand first." % b_dir}
                both = [r for r in rels if os.path.exists(os.path.join(b_dir, r))]
                if both:
                    return {"ok": False, "msg": "Nothing changed: Orion's badge textures use %s, and the VCS set has its own copy. "
                                                "Switch the car packs with badges off first." % both[0]}
                for r in rels:
                    a, b = os.path.join(a_dir, r), os.path.join(b_dir, r)
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.move(a, b)
                    done.append((a, b))
                _prune(a_dir, rels)
            elif on:
                rels = _store_files(store)
                clash = [r for r in rels if os.path.exists(at(r))]
                if clash:
                    return {"ok": False, "msg": "Nothing changed: turning it on would replace %d file(s) already there, like %s." % (len(clash), clash[0])}
                for r in rels:
                    a, b = os.path.join(store, r), at(r)
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.move(a, b)
                    done.append((a, b))
                save_json(mp, {"files": rels, "store": store, "dest": dest, "when": now_iso()})
                _prune(store, rels)
            else:
                rels = load_json(mp, {})["files"]
                clash = [r for r in rels if os.path.exists(os.path.join(store, r))]
                if clash:
                    return {"ok": False, "msg": "Nothing changed: the backup folder already has %s." % clash[0]}
                for r in rels:
                    a, b = at(r), os.path.join(store, r)
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.move(a, b)
                    done.append((a, b))
                os.remove(mp)
                _prune_at([a for a, _ in done], paths, t["dest"])
    except Exception as e:
        for a, b in reversed(done):  # put back what already moved
            try:
                shutil.move(b, a)
            except Exception:
                pass
        if "store" in t:  # folders the moved files had to make
            top = expand(t["store"], paths)
            _prune(top, [os.path.relpath(x, top) for pair in done for x in pair if _norm(x).startswith(_norm(top) + os.sep)])
            _prune_at([x for pair in done for x in pair if not _norm(x).startswith(_norm(top) + os.sep)], paths, t["dest"])
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    _history("%s %s (%d file%s)" % (name, want, len(done), "" if len(done) == 1 else "s"))
    extra = ""
    if not on and any(os.path.basename(f).lower() == LOADER_DLL for f in t.get("files", [])):
        full = [x["name"] for x in data["mods"] if _car_kind(x) == "car-stream" and mod_state(x, paths) == "on"]
        if full:  # the loader serves the full-detail car packs too
            extra += " The vicerpf_mods loader is off with it, so %s show%s the stock car until it's back on." % (
                ", ".join(full), "s" if len(full) == 1 else "")
    if t.get("kerosene_pose"):  # this mod needs the game's pose writer that Kerosene's Body Shape extras hook
        r = kerosene_pose_extras(park=on, paths=paths)
        extra += (" " + r["msg"]) if r.get("msg") else ""
    if combo_on and not on and "carswap.dll" in toggled:
        extra += " The %s set's add-on cars are gone with it until it's back on: sell them and save first next time." % COMBO_NAME.lower()
    if read_patch_fingerprint(paths)[0] != fp0:  # a read-patch mod changed, so the dstorage cache is stale
        extra += dstorage_sync(paths, why="%s %s" % (name, want))
    if bare:
        fs, ver, home = mod_files(m, paths), installed_version(m.get("installed") or {}, paths)[0], main_home(paths)
        known = CNF.warn(home, name, fs, ver, page=repo_page(m.get("source") or {})) + CNF.left_out(home, _places(m, paths)) if on and not m.get("cnf_setup") else []
        extra += CNF.empty_cache(fs) + ("" if on else CNF.garage(fs)) + "".join(" " + x for x in known)
    say = viper_says(m, paths)[1] if on else ""
    extra += " " + say if say else ""
    return {"ok": True, "msg": "%s is %s. It takes effect next time the game starts.%s" % (name, want, extra)}


def _car_clash(m, paths):
    """Turning car pack m on: the name of an installed pack that already replaces the same spots (same original car), or None."""
    t = m.get("toggle") or {}
    kind = _car_kind(m)
    if (m.get("installer") or {}).get("kind") == "vcs-set":  # switching every VCS mod on: none of its cars may be taken
        hosts = {h for v in vcs_mods(paths) for h in v["hosts"]}
        return next((x["name"] for x in load_tracked()["mods"] if _car_kind(x) and mod_state(x, paths) == "on"
                     and _car_host(x, paths) in hosts), None)
    if not kind or not t.get("store"):
        return None
    if kind == "car-stream":  # one pack per GTA car across both kinds, and no streamed file another loose mod has
        names = list(_stream_files(expand(t["store"], paths)))
        hit = _stream_clash(m, paths, names=names)
        return hit[0][0] if hit else None
    host = _car_host(m, paths)
    if host and _vcs_hosts(paths).get(host):  # a VCS car (in a rebuilt levels.rpf) has it
        return "%s (Vice City Studio)" % _vcs_hosts(paths)[host]
    stream_on = next((x["name"] for x in load_tracked()["mods"] if _car_kind(x) == "car-stream" and x["name"] != m["name"]
                      and host and _car_host(x, paths) == host and mod_state(x, paths) == "on"), None)
    if stream_on:  # a full-detail pack has this car (car pack vs car pack stays the spots check below)
        return stream_on
    try:
        mine = {(a, o) for a, o, _, _ in _car_manifest(_read_text(os.path.join(expand(t["store"], paths), "patches.txt")) or "")}
    except ValueError:
        return None
    cars, own = in_folder(paths, "runner", "cars"), os.path.basename(expand(t["dest"], paths))
    for other in sorted(os.listdir(cars)) if mine and os.path.isdir(cars) else []:
        if _norm(other) == _norm(own):
            continue
        try:
            if mine & {(a, o) for a, o, _, _ in _car_manifest(_read_text(os.path.join(cars, other, "patches.txt")) or "")}:
                return other
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- presets: named sets of which mods are on
# state\presets.json: {"presets": [{"name", "mods": {mod name: true/false}, "saved"}]}. Applying one switches only the
# mods it lists whose state differs (off first, then on, so two car packs on the same car can swap); mods it doesn't
# list (installed after it was saved) stay as they are.
PRESETS = os.path.join(STATE, "presets.json")


def _presets(on=None):
    """on: another launcher (launchers.py) with presets, switches and states of its own; None = the main one."""
    return load_json(on.presets if on else PRESETS, None) or {"presets": []}


def _presets_save(d, on=None):
    p = on.presets if on else PRESETS
    os.makedirs(os.path.dirname(p), exist_ok=True)
    save_json(p, d)


def _switchable(data=None):
    """{mod name: True/False} for every mod that can be switched and is cleanly on or off right now."""
    data = data or load_tracked()
    out = {}
    lid, bare = main_id(data["paths"]), is_bare(data["paths"])
    for m in data["mods"]:
        if m.get("toggle"):
            s = "off" if bare and disabled_files(m, data["paths"]) else mod_state(m, data["paths"])
            if s == "on" or s == "off" and works_in(m, lid):
                out[m["name"]] = s == "on"
    return out


def presets_view(now=None, on=None):
    now = (on.switchable() if on else _switchable()) if now is None else now
    out, current = [], None
    for p in _presets(on)["presets"]:
        mods = p.get("mods", {})
        diff = [n for n, on in mods.items() if n in now and now[n] != bool(on)]
        gone = [n for n in mods if n not in now]
        extra = [n for n in now if n not in mods]
        out.append({"name": p["name"], "saved": p.get("saved"), "on": sum(1 for v in mods.values() if v),
                    "off": sum(1 for v in mods.values() if not v), "diff": diff, "gone": gone, "unlisted": extra})
        if not diff and current is None:
            current = p["name"]
    return {"presets": out, "current": current}


def preset_save(name, mods=None, overwrite=False, on=None):
    """Save the mods' current on/off states (or the given {name: on}) as a preset."""
    name = (name or "").strip()
    if not name:
        return {"ok": False, "msg": "Give the preset a name."}
    with FILE_LOCK:
        d = _presets(on)
        old = next((p for p in d["presets"] if p["name"].lower() == name.lower()), None)
        if old and not overwrite:
            return {"ok": False, "exists": True, "msg": "There's already a preset called %s." % old["name"]}
        snap = dict(mods) if mods is not None else on.switchable() if on else _switchable()
        entry = {"name": old["name"] if old else name, "mods": snap, "saved": now_iso()}
        if old:
            d["presets"][d["presets"].index(old)] = entry
        else:
            d["presets"].append(entry)
        _presets_save(d, on)
    return {"ok": True, "msg": "Saved %s (%d on, %d off)." % (name, sum(snap.values()), len(snap) - sum(snap.values()))}


def preset_rename(old, new, on=None):
    new = (new or "").strip()
    if not new:
        return {"ok": False, "msg": "Give it a name."}
    with FILE_LOCK:
        d = _presets(on)
        p = next((x for x in d["presets"] if x["name"] == old), None)
        if not p:
            return {"ok": False, "msg": "No preset called %s." % old}
        if any(x is not p and x["name"].lower() == new.lower() for x in d["presets"]):
            return {"ok": False, "msg": "There's already a preset called %s." % new}
        p["name"] = new
        _presets_save(d, on)
    return {"ok": True, "msg": "Renamed to %s." % new}


def preset_delete(name, on=None):
    with FILE_LOCK:
        d = _presets(on)
        keep = [x for x in d["presets"] if x["name"] != name]
        if len(keep) == len(d["presets"]):
            return {"ok": False, "msg": "No preset called %s." % name}
        d["presets"] = keep
        _presets_save(d, on)
    return {"ok": True, "msg": "Deleted the preset %s (no mods were switched)." % name}


def preset_apply(name, on=None):
    """Switch the mods a preset lists to its on/off states (only those that differ; off first, then on)."""
    if game_running():
        return {"ok": False, "msg": "Close the game first: mods are picked up when it starts."}
    p = next((x for x in _presets(on)["presets"] if x["name"] == name), None)
    if not p:
        return {"ok": False, "msg": "No preset called %s." % name}
    if not on and p.get("car_mods") == "off" and (load_json(os.path.join(STATE, "car-mods-off.json"), None) or {}).get("state") != "off":
        # the car mods are more than their packs (light points, badge stores, add-on set): their own switch takes all out
        r = subprocess.run([sys.executable.replace("pythonw", "python"), os.path.join(HERE, "car_mods_switch.py"), "off"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        if r.returncode:
            return {"ok": False, "msg": "The car mods couldn't be switched off, so the preset wasn't applied: %s" % (r.stderr or r.stdout).strip()[-300:]}
    now = on.switchable() if on else _switchable()
    want = {n: bool(v) for n, v in p.get("mods", {}).items() if n in now and now[n] != bool(v)}
    order = [n for n, v in want.items() if not v] + [n for n, v in want.items() if v]
    need = no_loader(on.main, on.id, on.home) if on else no_loader(load_tracked()["paths"])
    if need and any(want.values()):   # (said once, not for every mod)
        return {"ok": False, "msg": "Nothing changed: " + need}
    done, failed = [], []
    for n in order:
        r = on.set(n, want[n]) if on else mod_set(n, want[n])
        (done if r["ok"] else failed).append((n, r["msg"]))
    _history("preset %s: %d switched, %d failed" % (name, len(done), len(failed)))
    skipped = len([n for n in p.get("mods", {}) if n not in now])
    if not order:
        msg = "%s is already how things are: nothing switched." % name
    else:
        msg = "%s: switched %d mod%s (%d on, %d off). It takes effect next time the game starts." % (
            name, len(done), "" if len(done) == 1 else "s", sum(1 for n, _ in done if want[n]), sum(1 for n, _ in done if not want[n]))
    if failed:
        msg += " Not switched: " + "; ".join("%s (%s)" % (n, m) for n, m in failed[:4])
    if skipped:
        msg += " %d mod%s in the preset %s no longer on your list (or half on/off, or not for %s) and %s left alone." % (
            skipped, "" if skipped == 1 else "s", "is" if skipped == 1 else "are", on.name if on else main_name(), "was" if skipped == 1 else "were")
    return {"ok": not failed, "msg": msg, "switched": [n for n, _ in done], "failed": [n for n, _ in failed]}


# ---- Kerosene Body Shape extras (bounce, face, fit, standing) ----
# They run through Kerosene's hook on the game's pose writer; vise-skate needs that same function and won't
# install while Kerosene holds it. While such a mod is on, those lines wait in state\ and go back exactly as they were.
KERO_POSE_KEYS = re.compile(r"^\s*(jason|lucia)\.(bounce|face|fit|stand)\.", re.I)
KERO_PARKED = os.path.join(STATE, "kerosene-bodyshape-extras-parked.json")


KERO_OWN_SIZE = {"jason": "1.027", "lucia": "0.942"}  # the characters' own size on screen (vise-skate log: sv_set_character scale)


def kerosene_pose_extras(park, paths=None):
    paths = paths or load_tracked()["paths"]
    ini = in_folder(paths, "runner", "mods", "Kerosene", "bodyshape.ini")
    if not os.path.exists(ini):
        return {"ok": True, "msg": ""}
    raw = open(ini, "rb").read()
    nl = "\r\n" if b"\r\n" in raw else "\n"
    lines = raw.decode("utf-8", "replace").splitlines()
    if park:
        take = [x for x in lines if KERO_POSE_KEYS.match(x)]
        # Standing (on by default) also needs the pose hook when a character's size on screen isn't their saved own_size;
        # with none saved Kerosene assumes 1.0, and Jason is 1.027: give each character their real size (removed again on unpark)
        have = {x.split("=", 1)[0].strip().lower() for x in lines if "=" in x}
        add = ["%s.own_size=%s" % (c, v) for c, v in KERO_OWN_SIZE.items() if "%s.own_size" % c not in have]
        if not take and not add:
            return {"ok": True, "msg": ""}
        parked = load_json(KERO_PARKED, {})
        old = parked.get("lines", [])
        keys = {x.split("=", 1)[0].strip().lower() for x in take}
        keep_old = [x for x in old if x.split("=", 1)[0].strip().lower() not in keys]
        shutil.copy2(ini, os.path.join(STATE, "kerosene-bodyshape-before-park.ini"))
        save_json(KERO_PARKED, {"lines": keep_old + take, "added": parked.get("added", []) + add, "file": ini, "when": now_iso()})
        open(ini, "wb").write((nl.join([x for x in lines if not KERO_POSE_KEYS.match(x)] + add) + nl).encode("utf-8"))
        _history("Kerosene Body Shape extras set aside (%d line%s%s)" % (len(take), "" if len(take) == 1 else "s", (", added " + ", ".join(add)) if add else ""))
        return {"ok": True, "msg": "Kerosene's bounce / face / fit / standing are set aside while it's on (your other Body Shape settings stay)."}
    parked = load_json(KERO_PARKED, {})
    saved = parked.get("lines", [])
    added = {x.strip().lower() for x in parked.get("added", [])}
    if not saved and not added:
        return {"ok": True, "msg": ""}
    lines = [x for x in lines if x.strip().lower() not in added]  # our own_size lines, if Kerosene didn't change them
    have = {x.split("=", 1)[0].strip().lower() for x in lines if "=" in x}
    back = [x for x in saved if x.split("=", 1)[0].strip().lower() not in have]  # a value set again in the game since wins
    open(ini, "wb").write((nl.join(lines + back) + nl).encode("utf-8"))
    os.remove(KERO_PARKED)
    _history("Kerosene Body Shape extras put back (%d line%s)" % (len(back), "" if len(back) == 1 else "s"))
    return {"ok": True, "msg": "Kerosene's bounce and other Body Shape extras are back."}


def watch_add(link, name=""):
    link = (link or "").strip().strip('"')
    fr = re.match(GTA6FR_LINK, link)
    if fr:
        slug = fr.group(2)
        with FILE_LOCK:
            data = load_tracked()
            for e in data["mods"]:
                if "gta6modsfr:" + slug.lower() in {site_key(s) for s in mod_sources(e)}:
                    return {"ok": False, "msg": "Already on the list as " + e["name"] + "."}
            try:
                rel = latest_release({"gta6modsfr": slug})
            except Exception:
                rel = None
            name = (name or "").strip() or (rel["title"].rsplit(" ", 1)[0] if rel and rel["tag"] in rel["title"] else slug.replace("-", " ").title())
            data["mods"].append({"name": name, "source": {"gta6modsfr": slug},
                                 "installed": {"type": "none", "label": "not installed (watching)"},
                                 "how_to_update": "Download it from its gta6-mods.fr page."})
            save_json(TRACKED, data)
        return {"ok": True, "msg": "Added %s%s." % (name, (" (newest: %s)" % rel["tag"]) if rel else "")}
    site = _source_from_link(link)
    if site and ("vicemods6" in site or "libertycity" in site):
        k = next(iter(site))
        with FILE_LOCK:
            data = load_tracked()
            for e in data["mods"]:
                if site_key(site) in {site_key(s) for s in mod_sources(e)}:
                    return {"ok": False, "msg": "Already on the list as " + e["name"] + "."}
            try:
                rel = latest_release(site)
            except Exception:
                rel = None
            title = rel["title"] if rel else site[k].rsplit("/", 1)[-1].split("-", 1)[-1].replace("-", " ").title()
            if rel and rel["tag"] in title:
                title = re.sub(r"\s*v?" + re.escape(rel["tag"]) + r"\s*$", "", title).strip() or title
            name = (name or "").strip() or title
            data["mods"].append({"name": name, "source": site,
                                 "installed": {"type": "none", "label": "not installed (watching)"},
                                 "how_to_update": "Download it from its %s page." % ("vicemods6.com" if k == "vicemods6" else "libertycity.net")})
            save_json(TRACKED, data)
        return {"ok": True, "msg": "Added %s%s." % (name, (" (newest: %s)" % rel["tag"]) if rel else "")}
    m = re.match(r"https?://(www\.)?(github\.com|git\.gtahub\.st)/([^/\s]+)/([^/\s#?]+)", link)
    if not m:
        return {"ok": False, "msg": "That isn't a github.com, git.gtahub.st, gta6-mods.fr, vicemods6.com or libertycity.net mod link."}
    host, owner, repo = m.group(2), m.group(3), re.sub(r"\.git$", "", m.group(4))
    full = "%s/%s" % (owner, repo)
    src = {"github": full} if host == "github.com" else {"gtahub": full}
    with FILE_LOCK:
        data = load_tracked()
        for e in data["mods"]:
            if {"github:" + full.lower(), "gtahub:" + full.lower()} & {site_key(s) for s in mod_sources(e)}:
                return {"ok": False, "msg": "Already on the list as " + e["name"] + "."}
        name = (name or "").strip() or repo.replace("-", " ").replace("_", " ")
        try:
            rel = latest_release(src) or latest_release(dict(src, prerelease=True))
            if rel and rel["prerelease"]:
                src["prerelease"] = True
        except Exception:
            rel = None
        entry = {"name": name, "source": src, "installed": {"type": "none", "label": "not installed (watching)"},
                 "how_to_update": "Watching only."}
        if src.get("github", "").lower() == LOADER_REPO.lower():  # the vicerpf_mods loader: Orion can update it in place
            entry = dict(_loader_new_entry(), source=src)
            name = entry["name"]
        elif src.get("github", "").lower() == CNF.REPO:  # a part of CNF, not a mod: no switch, and cnf_setup.py updates it
            name = "cnf-loader (starts the mods in CNF)"
            entry.update(name=name, app=True, installed={"type": "cnf_loader"}, how_to_update="Updates for it show at the top of My mods, while CNF is shown there.")
        data["mods"].append(entry)
        save_json(TRACKED, data)
    return {"ok": True, "msg": "Added %s%s." % (name, (" (newest: %s)" % rel["title"]) if rel else "")}


def watch_remove(name):
    with FILE_LOCK:
        data = load_tracked()
        keep = [e for e in data["mods"] if not (e["name"] == name and e.get("installed", {}).get("type", "none") == "none")]
        if len(keep) == len(data["mods"]):
            return {"ok": False, "msg": "Only watch-only mods can be removed here."}
        data["mods"] = keep
        save_json(TRACKED, data)
    cache = load_json(UPDATES_CACHE, None)
    if cache:
        cache["rows"] = [r for r in cache["rows"] if r["name"] != name]
        save_json(UPDATES_CACHE, cache)
    return {"ok": True, "msg": "Removed %s." % name}


# ---------------------------------------------------------------- installer
# Install a mod from a zip (or a loose .asi/.dll/.luau): look inside, show where each file would go, and only then
# copy it in, as a "store" mod: its files are kept in mod-backups\installed\<Name> while it's off, so the switch
# turns it on and off, an update swaps the kept files (the old version stays next to them), and Uninstall turns it
# off and takes it off the list (the files stay in mod-backups). Nothing from a download is ever run.

INSTALLS = os.path.join(STATE, "install")
SEVEN_ZIP_DEFAULT = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "7-Zip", "7z.exe")


def seven_zip():
    """7-Zip (only needed for .7z and .rar mods): on PATH or in its usual folder."""
    return shutil.which("7z") or (SEVEN_ZIP_DEFAULT if os.path.isfile(SEVEN_ZIP_DEFAULT) else None)

ARCHIVES = (".zip", ".7z", ".rar")
LOOSE = (".asi", ".dll", ".luau")
MAX_UNPACKED = 3 * 1024 ** 3
MAX_DOWNLOAD = 1024 ** 3
DOC_EXT = (".md", ".txt", ".pdf", ".url", ".htm", ".html", ".rtf")
DOC_NAMES = ("license", "licence", "readme", "changelog", "changes", "credits", "notice", "authors", "copying")
ROOT_SKIP = ("src", "source", "docs", "doc", ".github", ".git", "screenshots", "images", "media")
RUNS = (".bat", ".cmd", ".ps1", ".psm1", ".exe", ".msi", ".py", ".pyw", ".vbs", ".js", ".sh", ".reg", ".lnk", ".scr", ".com")
SOURCE_FILES = ("cmakelists.txt", "cargo.toml", "package.json", "build.zig", "meson.build", "makefile")
SOURCE_EXT = (".sln", ".vcxproj", ".cpp", ".c", ".h", ".hpp", ".rs", ".cs")
ARCHIVE_MOD = (".rpf", ".ytd", ".yft", ".ydr", ".ybn", ".ycd", ".ymap", ".ytyp", ".awc")
RUNNER_DIRS = ("mods", "plugins", "scripts", "profiles", "packages")
KINDS = {  # kind: (what it is, where it goes, note)
    "vise-script": ("VISE script (.luau)", "{runner}\\scripts", "Needs VISE on."),
    "vise-plugin": ("VISE plugin (.asi)", "{runner}\\plugins", "Needs VISE on."),
    "vicehook": ("ViceHook plugin (.asi)", "{runner}\\mods", ""),
    "hook-by-vise": ("ViceHook plugin (.asi), started by VISE", "{runner}\\plugins", "Needs VISE on."),   # (in CNF: see CNF.led_to_vise)
    "vodka-dll": ("Launcher mod (.dll)", "{larp_mods}", ""),
    "runner": ("Files for the runner's mods / plugins / scripts folders", "{runner}", ""),
    "car-pack": ("Car pack (patches.txt: replaces a car's files as the game reads them)", "{runner}\\cars",
                 "Needs Vodka's car-pack support (an Orion patch to Vodka: a Vodka update removes it, and Orion says so)."),
    "car-stream": ("Full-detail car pack (loose streamed models, all LODs, read by the vicerpf_mods loader)", "{larp_mods}\\loose",
                   "Needs the vicerpf_mods loader on (vicerpf_mods.dll in the runner mods folder)."),
}
SPECIAL = {"vise-loader.dll": "VISE", "vise-bundle.json": "VISE", "vise-luau.asi": "VISE", "vicehook.dll": "Kerosene",
           "kerosene.asi": "Kerosene", "sixm.dll": "SixM", "sixm_host.dll": "SixM", "vicerpf_mods.dll": "vicerpf_mods",
           "achievements.dll": "SumoNoir"}


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-") or "mod"


def _alnum(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _norm(p):
    return os.path.normcase(os.path.normpath(p))


def _src_key(source):
    for k in ("github", "gtahub", "forgejo", "gta6modsfr", "vicemods6", "libertycity"):
        if source and source.get(k):
            return "%s:%s" % (k, source[k].lower()) + ("#" + source["asset"].lower() if source.get("asset") else "")
    return None


def _is_doc(name):
    n = name.lower()
    return n.endswith(DOC_EXT) or os.path.splitext(n)[0] in DOC_NAMES or n.startswith(DOC_NAMES)


def _unpack(src, out):
    """Unpack an archive (or copy a loose file) into out, refusing anything that would land outside it."""
    os.makedirs(out)
    ext = os.path.splitext(src)[1].lower()
    if ext in LOOSE:  # "VOptimize (1).asi" (a second download of the same file) goes in as VOptimize.asi
        shutil.copy2(src, os.path.join(out, _dedup_name(os.path.basename(src))))
        return
    if ext == ".zip":
        with zipfile.ZipFile(src) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > MAX_UNPACKED:
                raise ValueError("it unpacks to over 3 GB")
            for i in infos:
                name = i.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p not in ("", ".")]
                if not parts:
                    continue
                if ".." in parts or ":" in name or name.startswith("/"):
                    raise ValueError("it has a file path that points outside its folder (%s)" % i.filename)
                dest = os.path.join(out, *parts)
                if i.is_dir():
                    os.makedirs(dest, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(i) as a, open(dest, "wb") as b:
                    shutil.copyfileobj(a, b)
    elif ext in (".7z", ".rar"):
        SEVEN_ZIP = seven_zip()
        if not SEVEN_ZIP:
            raise ValueError("opening %s files needs 7-Zip" % ext)
        r = subprocess.run([SEVEN_ZIP, "x", "-y", "-snl-", "-o" + out, "--", src], capture_output=True, timeout=900,
                           creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise ValueError("7-Zip couldn't open it")
    else:
        raise ValueError("pick a .zip, .7z, .rar, .asi, .dll or .luau file")
    real = os.path.realpath(out)
    for root, dirs, files in os.walk(out):
        for f in files + dirs:
            if not os.path.realpath(os.path.join(root, f)).startswith(real + os.sep):
                raise ValueError("it has a file that points outside its folder")


def _package_root(out):
    """Step into wrapper folders (Mod-1.0/...) until the mod's own files show."""
    root = out
    for _ in range(4):
        ents = [e for e in os.listdir(root) if not _is_doc(e)]
        if any(e.lower() in ("patches.txt", STREAM_MANIFEST) for e in os.listdir(root)):  # a car pack's own folder
            break
        if len(ents) == 1 and os.path.isdir(os.path.join(root, ents[0])) and ents[0].lower() not in RUNNER_DIRS:
            root = os.path.join(root, ents[0])
        else:
            break
    return root


def _list(root):
    """(files to install, files left out): read-me's and source/doc folders at the top level are left out."""
    files, skipped = [], []
    for dirpath, dirs, names in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        for n in names:
            rel = n if rel_dir == "." else rel_dir + "/" + n
            top = rel.split("/")[0].lower()
            if (rel_dir == "." and _is_doc(n)) or ("/" in rel and top in ROOT_SKIP):
                skipped.append(rel)
            else:
                files.append(rel)
    return sorted(files), sorted(skipped)


def _dedup_name(fname):
    """A file name without the " (1)" Windows / the browser add to a second download of the same name."""
    return re.sub(r" \(\d+\)(?=\.[^.]+$)", "", fname)


def _name_version(src_name):
    stem = os.path.splitext(_dedup_name(os.path.basename(src_name)))[0]
    stem = re.sub(r"(?i)[-_ ]6mods$", "", stem)   # gta6-mods.fr's own ending: Subwoofer-1-6-4-6Mods.zip
    stem = re.sub(r"_\d{10}_\d{4,7}$", "", stem)   # libertycity.net's own ending: my-mod-1-2-3_1798591673_514152.zip
    stem = re.sub(r"(?i)[-_ .](windows|win64|win32|win|x64|x86_64|amd64|release)(?=$|[-_ .])", "", stem)
    m = re.match(r"^(.*?)[-_ .]+v?(\d+(?:\.\d+)+(?:[-+.]?[A-Za-z0-9]+)*)$", stem) or \
        re.match(r"^(.*?)[-_ .]+v(\d+(?:[-_]\d+){1,3})$", stem, re.I) or \
        re.match(r"^(.*?)[-_ ]+(\d+(?:[-_]\d+){2,3})$", stem)   # v1-0-0 / 0-4-1 (gta6-mods.fr file names)
    name, ver = (m.group(1), re.sub(r"[-_]", ".", m.group(2)) if "." not in m.group(2) else m.group(2)) if m else (stem, None)
    return re.sub(r"[-_]+", " ", name).strip() or stem, ver


def _finder_source(name):
    """The project link for a mod the New mods search has seen with this name."""
    want = _alnum(name)
    for x in (load_json(MODS_CACHE, None) or {}).get("items", []):
        if want and _alnum(x.get("name")) == want and ":" in x.get("key", ""):
            return source_from_key(x["key"], x.get("full_name"))
    return None


INI_ORIG = os.path.join(STATE, "ini-originals")  # each installed mod's .ini files as they came in the package


def _ini_read(text, keep_case=False):
    """{(section, key): value} from an .ini's text (lower-case names unless keep_case, comments skipped)."""
    out, sec = {}, ""
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s[0] in ";#":
            continue
        if s.startswith("[") and "]" in s:
            sec = s[1:s.index("]")].strip().lower()
        elif "=" in s:
            k, v = s.split("=", 1)
            out[(sec, k.strip() if keep_case else k.strip().lower())] = re.split(r"\s+[;#]", v.strip(), 1)[0].strip()
    return out


def _ini_write(text, values):
    """The .ini text with these {(section, key): value} set on the lines that are already there."""
    lines, sec = text.splitlines(True), ""
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s[0] in ";#":
            continue
        if s.startswith("[") and "]" in s:
            sec = s[1:s.index("]")].strip().lower()
        elif "=" in s:
            k = s.split("=", 1)[0].strip()
            if (sec, k.lower()) in values:
                body = line.rstrip("\r\n")
                end = line[len(body):]
                head, val = body.split("=", 1)
                m = re.search(r"\s+[;#]", val)  # an inline comment stays as it is in the new file
                gap = re.match(r"\s*", val).group(0)
                lines[i] = head + "=" + gap + values[(sec, k.lower())] + (val[m.start():] if m else "") + end
    return "".join(lines)


def _read_text(p):
    try:
        with open(p, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return None


def _ini_pristine(m, rel):
    """The .ini at rel (path inside the mod's folder) as it came in the package that's installed now, if known."""
    t = _read_text(os.path.join(INI_ORIG, _slug(m["name"]), *rel.split("/")))
    if t is not None:
        return t
    pkg = os.path.join(downloads_dir(), (m.get("installer") or {}).get("file", ""))
    if not (pkg.lower().endswith(".zip") and os.path.isfile(pkg)):
        return None
    try:
        with zipfile.ZipFile(pkg) as z:
            want = rel.lower().split("/")
            best = None
            for n in z.namelist():
                parts = n.replace("\\", "/").lower().split("/")
                if parts[-1] == want[-1] and (best is None or parts[-len(want):] == want):
                    best = n
            return z.read(best).decode("utf-8", "replace") if best else None
    except (OSError, zipfile.BadZipFile, KeyError):
        return None


def _ini_changes(m, rel, current, new_text):
    """The settings the user changed in their copy (vs the package's own) that the new .ini still has."""
    pristine = _ini_pristine(m, rel)
    if pristine is None or current is None:
        return None
    mine, orig, new = _ini_read(current), _ini_read(pristine), _ini_read(new_text)
    return {k: v for k, v in mine.items() if k in new and orig.get(k) != v and new[k] != v}


def _ini_keys_for(m, root, files, prefix, paths):
    """For the install preview: which .ini files will keep the user's settings, as 'GoreVI.ini (StopKey)'."""
    t = m.get("toggle") or {}
    out = set()
    for f in files:
        if not f.lower().endswith(".ini"):
            continue
        rel = prefix + f
        cur = None
        for p in (placer(t.get("dest", ""), paths)(rel), os.path.join(expand(t.get("store", ""), paths), *rel.split("/"))):
            cur = cur if cur is not None else _read_text(p)
        ch = _ini_changes(m, rel, cur, _read_text(os.path.join(root, *f.split("/"))))
        if ch:
            case = {k.lower(): k for _, k in _ini_read(cur, True)}
            out.add("%s (%s)" % (f.rsplit("/", 1)[-1], ", ".join(sorted(case.get(k, k) for _, k in ch))))
    return out


def _save_ini_originals(name, root, files, prefix):
    d = os.path.join(INI_ORIG, _slug(name))
    shutil.rmtree(d, ignore_errors=True)
    for f in files:
        if f.lower().endswith(".ini"):
            b = os.path.join(d, *(prefix + f).split("/"))
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(os.path.join(root, *f.split("/")), b)


INSTALLER_SCRIPT = (".cmd", ".bat", ".ps1")
INSTALLER_BAD = re.compile(r"(?i)\breg(\.exe)?\s+(add|delete|import)|invoke-webrequest|\biwr\b|invoke-restmethod|\birm\b|\bcurl\b|wget|"
                           r"bitsadmin|downloadfile|downloadstring|webclient|start-process|\bmsiexec|regsvr32|rundll32|mshta|"
                           r"schtasks|\bsetx\b|set-itemproperty|new-itemproperty|expand-archive|\bpython|\bpip\b|certutil|"
                           r"invoke-expression|\biex\b|frombase64|-enc(odedcommand)?\b|add-mppreference|\.exe\b(?<!vodka\.exe)")


def _simple_installer(root, runs):
    """A mod's install script that only copies its files (and maybe switches settings in vise.ini): the
    vise.ini settings it sets, as {key: value}. None if it does anything else, or isn't a script."""
    sets = {}
    for r in runs:
        if not r.lower().endswith(INSTALLER_SCRIPT):
            return None
        text = _read_text(os.path.join(root, *r.split("/"))) or ""
        if INSTALLER_BAD.search(re.sub(r"(?im)^\s*(echo|rem|::|#).*$", "", text)):
            return None
        if "vise.ini" in text.lower():
            for k, v in re.findall(r"(?i)\b(enable_[a-z_]+)\s*=\s*(true|false)\b", text):
                sets[k.lower()] = v.lower()
    return sets


def _in_bin(f):
    """A packed file's place in the runner folder: some zips keep everything in bin\\."""
    f = f.replace("\\", "/").lower()
    return f[4:] if f.startswith("bin/") else f


def _own_helpers(runs, data):
    """Programs in this zip that an installed mod already has in the same place (SUBWOOFER++'s MixSub++.exe plays its
    bass): they're part of that mod, not an installer. The usual checks still refuse replacing another mod's files."""
    inside = {_in_bin(r) for r in runs if "/" in _in_bin(r) and not INSTALLER_NAME.search(r.rsplit("/", 1)[-1])}
    have = set()
    for m in data["mods"] if inside else []:
        t = m.get("toggle") or {}
        if t.get("store"):
            man = load_json(_manifest_path(m["name"]), None)
            have |= {_in_bin(r) for r in (man["files"] if man else _store_files(expand(t["store"], data["paths"])))}
    return inside & have


def _packed_helpers(files, runs):
    """Programs kept in a subfolder of the mod's own mods\\ or plugins\\ folder, beside its plugin: the plugin starts them,
    so they go in with it (the preview says so). Not installers, scripts, or a program at the top of the zip."""
    if not any(_in_bin(f).split("/")[0] in RUNNER_DIRS and f.lower().endswith(".asi") for f in files):
        return set()
    out = set()
    for r in runs:
        parts, name = _in_bin(r).split("/"), r.rsplit("/", 1)[-1]
        if len(parts) >= 3 and parts[0] in ("mods", "plugins") and name.lower().endswith(".exe") \
                and not INSTALLER_NAME.search(name) and not HELPER_NAME.search(os.path.splitext(name)[0]):
            out.add("/".join(parts))
    return out


def _carry_edits(m, store):
    """Put this mod's own edits (tracked.json "edits": file, find, put) into a new version. -> (how many went in, what didn't)"""
    done, lost = 0, []
    for e in m.get("edits") or []:
        p = os.path.join(store, *e["file"].replace("\\", "/").split("/"))
        try:
            with open(p, encoding="utf-8", newline="") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            text = ""
        find, put = (x.replace("\n", "\r\n") if "\r\n" in text else x for x in (e["find"], e["put"]))
        if put in text:
            done += 1
        elif text.count(find) == 1:
            with open(p, "w", encoding="utf-8", newline="") as fh:
                fh.write(text.replace(find, put))
            done += 1
        else:
            lost.append(e.get("what") or e["file"])
    return done, lost


INSTALLER_NAME = re.compile(r"(?i)install|setup|updat(e|er)\b")
HELPER_NAME = re.compile(r"(?i)^((get|collect|make|save|send|show|open|view)[-_ ]?)?(logs?|reports?|diag(nostics?|nose)?)$|^remove\b")
INSTALLER_DATA = ARCHIVE_MOD + (".vicerpf", ".oiv", ".zft", ".zip", ".7z", ".rar", ".cab", ".pak")


def _without_installer(root, files, skipped, runs, vise_ini, hand):
    """A mod that comes with an installer or other programs Orion won't run: can its plain files go in without them?
    -> (why not, []) or (None, notes for the preview). The programs are never run and never copied."""
    rest = [f for f in files if f not in runs]
    names = ", ".join(r.rsplit("/", 1)[-1] for r in runs[:4]) + (" and %d more" % (len(runs) - 4) if len(runs) > 4 else "")
    no = lambda why: ("It comes with its own install scripts or programs (%s) %s" % (names, why + hand), [])
    mods = [f for f in rest if f.lower().endswith(LOOSE)]
    if not mods:
        return no("and has no plain mod file (.asi, .dll or .luau) to put in without them, so it needs a hand install")
    data = [f for f in rest + skipped if f.lower().endswith(INSTALLER_DATA)]
    if data:
        return no("and game data that needs them (%s), so it needs a hand install" % data[0].rsplit("/", 1)[-1])
    odd = [r for r in runs if not (INSTALLER_NAME.search(r.rsplit("/", 1)[-1]) or HELPER_NAME.search(os.path.splitext(r.rsplit("/", 1)[-1])[0]))]
    inside = next((r for r in odd if "/" in r), None)
    if inside:   # not an installer by its name, and kept among the mod's files: the mod may start it itself
        return no("and one is among the mod's own files (%s), so it may not work without it: it needs a hand install" % inside)
    placed = all(f.split("/")[0].lower() in RUNNER_DIRS + ("bin",) for f in mods)
    if odd and not placed and any(f.lower().endswith(".dll") for f in mods):   # a program with its own .dll files, not a mod
        return no("and Orion can't tell its .dll files from the program's own, so it needs a hand install")
    notes = ["Left out, never run and not copied into the game: %s. Only the plain mod files go in, so any settings "
             "the installer would have made are not made." % names]
    text = "\n".join(_read_text(os.path.join(root, *f.split("/"))) or "" for f in
                     [s for s in skipped if "/" not in s and s.lower().endswith((".txt", ".md"))]
                     + [r for r in runs if r.lower().endswith(INSTALLER_SCRIPT)])
    said = {}
    for k, v in re.findall(r"(?i)\b(enable_[a-z_]+)\s*=\s*(true|false)\b", text):
        said.setdefault(k.lower(), set()).add(v.lower())
    have = _ini_read(vise_ini or "")
    want = sorted(k for k, v in said.items() if v == {"true"} and (have.get(("vise", k)) or "").strip().lower() != "true")
    if want:
        notes.append("It asks for %s in vise.ini, which isn't set there now: set it by hand if the mod doesn't show up." % (
            ", ".join(k + " = true" for k in want)))
    return None, notes


def _vise_ini_apply(sets, paths, ts):
    """Set these top-level [vise] keys in the runner's vise.ini (a copy of the old file goes to state)."""
    p = in_folder(paths, "runner", "vise.ini")
    text = _read_text(p)
    if text is None:
        return []
    have = _ini_read(text)
    todo = {("vise", k): v for k, v in sets.items() if have.get(("vise", k)) != v}
    if not todo:
        return []
    shutil.copy2(p, os.path.join(STATE, "vise-before-install-%s.ini" % ts))
    new = _ini_write(text, todo)
    left = {k: v for k, v in todo.items() if ("vise", k[1]) not in have}
    if left:
        nl = "\r\n" if "\r\n" in text else "\n"
        new = new.rstrip("\r\n") + nl + "".join("%s = %s%s" % (k[1], v, nl) for k, v in left.items())
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    return ["%s = %s" % (k[1], v) for k, v in todo.items()]


def _how(data, who):
    m = next((x for x in data["mods"] if who.lower() in x["name"].lower()), None)
    return (m or {}).get("how_to_update") or "see its project page."


VODKA_CARS_MARK = b"rpf_patch: car pack loaded"


def vodka_has_cars(paths):
    """Does the runner's vodka.exe serve car packs (cars\\<pack>\\patches.txt)? Cached by the exe's size and time."""
    exe = in_folder(paths, "runner", "vodka.exe")
    try:
        st = os.stat(exe)
    except OSError:
        return False
    key = (exe, st.st_size, st.st_mtime)
    if _VODKA_CARS.get("key") != key:
        with open(exe, "rb") as f:
            data = f.read()
        _VODKA_CARS.update(key=key, ok=VODKA_CARS_MARK in data)
    return _VODKA_CARS["ok"]


_VODKA_CARS = {}


def _car_manifest(text):
    """[(archive suffix, offset, size, file)] from a car pack's patches.txt (VIda's format)."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [x.strip() for x in line.split("\t")]
        if len(parts) < 4:
            raise ValueError("a patches.txt line isn't archive / offset / size / file: " + line[:80])
        off = int(parts[1][2:] if parts[1].lower().startswith("0x") else parts[1], 16)
        out.append((parts[0].lower().replace("/", "\\"), off, int(parts[2]), parts[3].replace("\\", "/")))
    return out


def _car_pack_check(pack_dir, files, paths, skip=None):
    """Problems with a car pack: missing or wrong-size files, spots past the end of the game's archive,
    or spots another installed pack already replaces. [] when it's fine."""
    text = _read_text(os.path.join(pack_dir, "patches.txt"))
    try:
        rows = _car_manifest(text)
    except ValueError as e:
        return [str(e)]
    if not rows:
        return ["its patches.txt lists nothing"]
    probs = []
    for arc, off, size, f in rows:
        p = os.path.join(pack_dir, *f.split("/"))
        if not os.path.isfile(p):
            probs.append("%s is missing" % f)
        elif os.path.getsize(p) != size:
            probs.append("%s is %d bytes, patches.txt says %d" % (f, os.path.getsize(p), size))
        game_arc = in_folder(paths, "game", *arc.split("\\"))
        if os.path.isfile(game_arc) and off + 1 > os.path.getsize(game_arc):
            probs.append("%s: offset %#x is past the end of the game's %s (made for another game build?)" % (f, off, arc))
    mine = {(a, o) for a, o, _, _ in rows}
    cars = in_folder(paths, "runner", "cars")
    for other in sorted(os.listdir(cars)) if os.path.isdir(cars) else []:
        if skip and _norm(other) == _norm(skip):
            continue
        try:
            theirs = {(a, o) for a, o, _, _ in _car_manifest(_read_text(os.path.join(cars, other, "patches.txt")) or "")}
        except ValueError:
            continue
        both = mine & theirs
        if both:
            probs.append("it replaces %d of the same spots as the car pack %s (only one car per original car)" % (len(both), other))
    return probs[:6]


def _plan_car_pack(src, out, root, files, man, source, data):
    """A VIda car pack: its folder (patches.txt + the files it names) goes to the runner's cars\\<pack>."""
    paths = data["paths"]
    if not is_vodka(paths):
        return {"ok": False, "msg": "This car pack (patches.txt) only works in Vodka, and your main launcher is %s. Look for a full-detail "
                                    "version of the car (carstream.json) instead." % main_name(paths)}
    sub = man.rsplit("/", 1)[0] if "/" in man else ""
    pack_root = os.path.join(root, *sub.split("/")) if sub else root
    pack = (sub.rsplit("/", 1)[-1] if sub else "") or _name_version(src)[0].replace(" ", "-")
    pfiles = sorted(f[len(sub) + 1:] if sub else f for f in files if not sub or f.startswith(sub + "/"))
    skipped = [f for f in files if sub and not f.startswith(sub + "/")]
    name, version = _name_version(src)
    readme = _read_text(os.path.join(pack_root, "README.txt")) or ""
    version = version or pick(r"(?i)\b(\d+(?:\.\d+)+)\b", readme.split("\n", 1)[0]) or \
        dt.datetime.fromtimestamp(os.path.getmtime(src)).strftime("%Y-%m-%d") if os.path.isfile(src) else version
    target = next((m for m in data["mods"] if (m.get("toggle") or {}).get("dest") == "{runner}\\cars\\" + pack
                   or (m.get("installed") or {}).get("path", "").lower() == ("{runner}\\cars\\%s\\patches.txt" % pack).lower()), None)
    probs = _car_pack_check(pack_root, pfiles, paths, skip=pack)
    if probs:
        return {"ok": False, "msg": "This car pack can't go in: " + "; ".join(probs) + ". Nothing was changed."}
    dest_key = "{runner}\\cars\\" + pack
    dest = expand(dest_key, paths)
    if unresolved(dest):
        return {"ok": False, "msg": need_folder(unresolved(dest))}
    notes = []
    if not vodka_has_cars(paths):
        notes.append("Vodka doesn't serve car packs right now (an update rebuilt it without the car-pack patch): the car stays "
                     "the original until you press Restore car support.")
    action = "install"
    if target:
        action = "update" if (target.get("toggle") or {}).get("store") else "install"
        name = target["name"]
        notes.append("Updates %s. The old version is kept in mod-backups." % name)
    elif os.path.exists(dest):
        return {"ok": False, "msg": "There's already a folder cars\\%s that Orion doesn't know: move it away first." % pack}
    first = (readme.strip().splitlines() or [""])[0][:200]
    if first:
        notes.append(first)
    label, _, kind_note = KINDS["car-pack"]
    return {"ok": True, "name": name if not target else target["name"], "version": version, "kind": "car-pack",
            "kind_label": label, "dest_key": dest_key, "dest": dest, "root": os.path.relpath(pack_root, os.path.dirname(out)),
            "files": pfiles, "skipped": skipped, "prefix": "", "version_guess": False, "vise_set": {}, "main": "patches.txt",
            "action": action, "target": target["name"] if target else None, "source": source, "notes": notes,
            "kind_note": kind_note, "file": os.path.basename(src), "page": repo_page(source or {})}


# ---- full-detail car packs (kind car-stream): loose streamed models for the vicerpf_mods loader
# A pack is a folder with carstream.json (port info) and stream\<model>.<ext> files, each a loose resource: the 16-byte
# RSC8 header, then the entry uncompressed (vicerpf FORMAT.md "Loose resources"). Installed, it is
# {larp_mods}\loose\<pack>\ and the loader serves every file there in place of the game's file of that name (models match
# by their name key, so _hi, _mid and the base model are separate files: a pack ships each LOD it changes). The loader reads
# them once, at start. Two mods with a file of the same name: the first folder by name wins, so Orion keeps one pack per car.
STREAM_MANIFEST = "carstream.json"
STREAM_LOOSE = "{larp_mods}\\loose"
LOADER_DLL = "vicerpf_mods.dll"
STREAM_DOCS = ("readme", "license", "licence", "changelog", "credits", "notice")


def _rsc8_problem(path):
    """Why the vicerpf_mods loader would refuse (or mis-read) this loose streamed file, or None.
    The same check as the loader's looseResourceProblem, but a file without RSC8 is refused too: a compressed or
    plain file under stream\\ isn't a model (vicerpf: a deflated .ztyp crashed the game)."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            h = f.read(16)
    except OSError as e:
        return "can't be read (%s)" % short_err(e)
    if h[:4] != b"RSC8":
        return "isn't a loose resource (no RSC8 header)"
    if len(h) < 16 or not h[4]:
        return "its RSC8 header is cut short or has version 0"
    w0, w1 = struct.unpack_from("<II", h, 8)
    want = 16 + (w0 & 0x7FFFFFF0) + (w1 & 0xFFFFFFF0)
    if size != want:
        return "its RSC8 header says %d bytes, the file has %d" % (want, size)
    if h[4] != ((w0 & 0xF) << 4 | (w1 & 0xF)):
        return "its RSC8 version byte doesn't match its size words"
    return None


# ---- the 64 KB rule of streamed models (models that break it can crash the game)
# The game maps a loose resource from its RSC8 header's own size words, and allocates each block as two separate pieces:
# V & 0x7FFF0000 (whole 64 KB pages) and V & 0xFFF0 (the rest) for the virtual block, the same for the physical one. A
# struct lying across the line between the two pieces is read past the end of the first (larp-image+0x32532E). The
# game's own files never have one there; a converted model whose virtual block grew past a 64 KB line can (zion2,
# dominator7, vectre_mid did). Vice City Studio's installer pads every virtual block it changes to whole 64 KB pages, so
# there is one piece and no line: Orion does the same to full-detail car packs as it installs them. The padding goes
# between the virtual and the physical block: pointers into the physical block count from its own start (0x60000000),
# so none move. The vicerpf_mods loader only checks size == 16 + virtual + physical and a nonzero version byte.
ZFT_PAGE = 0x10000
ZFT_TOC = os.path.join(CARPORT, "cache", "toc")   # decrypted game TOCs, if you have them: the stock entries' sizes
ZFT_PAD_KEY = "{mod_backups}\\zft-pad"                     # the originals of padded files
_ZFT_COL_NAME, _ZFT_COL_LOC = 0x73BCB72DCE74F11F, 0xBA180AFB232D1B4B
_ZFT_STOCK = {}


def _zft_name64(name):
    """The archive entry name hash of a file name without its extension (MurmurHash3 x64_128, low 64 bits)."""
    m, data = 0xFFFFFFFFFFFFFFFF, name.lower().encode("ascii", "replace")
    c1, c2 = 0x87c37b91114253d5, 0x4cf5ad432745937f
    rotl = lambda x, r: ((x << r) | (x >> (64 - r))) & m

    def fmix(k):
        k ^= k >> 33
        k = (k * 0xff51afd7ed558ccd) & m
        k ^= k >> 33
        k = (k * 0xc4ceb9fe1a85ec53) & m
        return k ^ (k >> 33)
    h1 = h2 = 0
    n, nb = len(data), len(data) // 16
    for i in range(nb):
        k1, k2 = struct.unpack_from("<QQ", data, i * 16)
        h1 ^= (rotl((k1 * c1) & m, 31) * c2) & m
        h1 = (rotl(h1, 27) + h2) & m
        h1 = (h1 * 5 + 0x52dce729) & m
        h2 ^= (rotl((k2 * c2) & m, 33) * c1) & m
        h2 = (rotl(h2, 31) + h1) & m
        h2 = (h2 * 5 + 0x38495ab5) & m
    tail, k1, k2 = data[nb * 16:], 0, 0
    for i in range(len(tail) - 1, 7, -1):
        k2 ^= tail[i] << ((i - 8) * 8)
    if len(tail) > 8:
        h2 ^= (rotl((k2 * c2) & m, 33) * c1) & m
    for i in range(min(len(tail), 8) - 1, -1, -1):
        k1 ^= tail[i] << (i * 8)
    if tail:
        h1 ^= (rotl((k1 * c1) & m, 31) * c2) & m
    h1 ^= n
    h2 ^= n
    h1 = (h1 + h2) & m
    h2 = (h2 + h1) & m
    h1, h2 = fmix(h1), fmix(h2)
    return (h1 + h2) & m


def _zft_toc_sizes(d):
    """{name hash: (virtual size, physical size)} of every resource of a decrypted TOC (vicerpf FORMAT.md)."""
    ncol, ntr = struct.unpack_from("<HH", d, 0x20)
    nent = struct.unpack_from("<I", d, 0x24)[0]
    w, na, bsz = d[0x2C], struct.unpack_from("<H", d, 0x1A)[0], struct.unpack_from("<I", d, 0x1C)[0]
    c = (0x40 + ((na * 8 + 15) & ~15) + bsz + 15) & ~15
    cols = [struct.unpack_from("<QIIHHI", d, c + 24 * i) for i in range(ncol)]
    dstart = (c + 24 * ncol + w - 1) // w * w
    nmain = ncol - ntr
    e = (dstart + nent * nmain * w + 7) & ~7
    fmt = {1: "B", 2: "H", 4: "I"}[w]
    ci = {cols[i][0]: i for i in range(nmain)}
    if _ZFT_COL_NAME not in ci or _ZFT_COL_LOC not in ci:
        return {}

    def val(ent, col):
        i = ci[col]
        idx = struct.unpack_from("<" + fmt, d, dstart + (ent * nmain + i) * w)[0]
        if idx == (1 << (8 * w)) - 1:
            return None
        at = e + cols[i][2] + cols[i][3] * idx
        return d[at:at + cols[i][3]]
    out = {}
    for k in range(nent):
        loc, nm = val(k, _ZFT_COL_LOC), val(k, _ZFT_COL_NAME)
        if loc is not None and nm is not None:
            w0, w1 = struct.unpack_from("<II", loc, 0)
            out.setdefault(struct.unpack_from("<Q", nm)[0], (w0 & 0x7FFFFFF0, w1 & 0xFFFFFFF0))
    return out


def zft_stock_size(name):
    """(virtual, physical) size of the game's own entry a streamed file of this name replaces, or None (car-builds' TOC
    cache of the vehicles archives is missing, or the game has no such entry: an added part)."""
    tocs = sorted(os.path.join(ZFT_TOC, n) for n in (os.listdir(ZFT_TOC) if os.path.isdir(ZFT_TOC) else [])
                  if n.startswith("vehicles_") and ".rpf-" in n and n.endswith(".bin"))
    key = tuple((p, os.path.getmtime(p)) for p in tocs)
    if _ZFT_STOCK.get("key") != key:
        rows = {}
        for p in tocs:
            try:
                with open(p, "rb") as f:
                    for h, s in _zft_toc_sizes(f.read()).items():
                        rows.setdefault(h, s)
            except Exception:
                pass
        _ZFT_STOCK.update(key=key, rows=rows)
    return _ZFT_STOCK["rows"].get(_zft_name64(os.path.splitext(os.path.basename(name))[0]))


def _zft_pieces(size, base):
    """The pieces the game allocates for a block of this size at this address: [(start, size)]."""
    out = []
    for n in (size & 0x7FFF0000, size & 0xFFF0):
        if n:
            out.append((base, n))
            base += n
    return out


def _zft_straddles(d, virt, phys):
    """Meta items (the 'meta' structs and the list each points at) lying across the line between two pieces:
    [(block, address, what, line)]. Found by their magic, 8-aligned, ."""
    pieces = _zft_pieces(virt, 0x50000000) + _zft_pieces(phys, 0x60000000)

    def piece(a):
        return next((i for i, (s, n) in enumerate(pieces) if s <= a < s + n), None)

    def off(a):
        if 0x50000000 <= a < 0x50000000 + virt:
            return 16 + a - 0x50000000
        if 0x60000000 <= a < 0x60000000 + phys:
            return 16 + virt + a - 0x60000000
        return None
    out = []
    i = d.find(b"atem", 20)
    while i != -1:
        st = i - 4
        if (st - 16) % 8 == 0 and st + 0x28 <= len(d):
            src = 0x50000000 + st - 16 if st - 16 < virt else 0x60000000 + st - 16 - virt
            ptr = struct.unpack_from("<Q", d, st + 0x20)[0]
            o = off(ptr)
            for a, n, what in ((src, 0x40, "a meta struct"),) + (((ptr, 8 + d[o + 4] * 8, "a meta item list"),)
                                                                     if o is not None and o + 8 <= len(d) else ()):
                p1, p2 = piece(a), piece(a + n - 1)
                if p1 is not None and p2 is not None and p1 != p2:
                    out.append(("virtual" if a < 0x60000000 else "physical", a, what, pieces[p2][0]))
        i = d.find(b"atem", i + 1)
    return out


def zft_layout_check(path, stock_sizes=None, deep=True):
    """How a loose streamed model (.zft and the like) fares with the game's 64 KB pieces. stock_sizes: None looks up
    the game's own entry of that name (car-builds' TOC cache), a (virtual, physical) pair uses that, False compares to
    nothing. deep also looks for meta items lying across a line (reads the whole file).
    level: 'ok'; 'pad' (a changed virtual block that isn't whole 64 KB: Vice City Studio pads these, Orion too);
    'crash' (it grew past a 64 KB line, or something lies across one: the known crash); 'bad' (the header is wrong)."""
    r = {"file": os.path.basename(path), "path": path, "header_ok": False, "problem": None, "virt": None, "phys": None,
         "stock_virt": None, "stock_phys": None, "virt_changed": None, "phys_changed": None, "virt_rest": 0,
         "phys_rest": 0, "virt_split": False, "phys_split": False, "crosses_line": False, "straddles": [],
         "needs_pad": False, "fixable": True, "level": "ok", "why": ""}
    why = _rsc8_problem(path)
    if why:
        return dict(r, problem=why, level="bad", fixable=False, why=why)
    with open(path, "rb") as f:
        d = f.read() if deep else f.read(16)
    w0, w1 = struct.unpack_from("<II", d, 8)
    V, P = w0 & 0x7FFFFFF0, w1 & 0xFFFFFFF0
    st = zft_stock_size(path) if stock_sizes is None else tuple(stock_sizes) if stock_sizes else None
    sV, sP = st if st else (None, None)
    r.update(header_ok=True, virt=V, phys=P, stock_virt=sV, stock_phys=sP, virt_rest=V & 0xFFF0, phys_rest=P & 0xFFF0,
             virt_changed=None if sV is None else V != sV, phys_changed=None if sP is None else P != sP,
             virt_split=V > ZFT_PAGE and bool(V % ZFT_PAGE), phys_split=P > ZFT_PAGE and bool(P % ZFT_PAGE),
             crosses_line=sV is not None and bool(V % ZFT_PAGE) and V // ZFT_PAGE > sV // ZFT_PAGE)
    if deep:
        r["straddles"] = [{"block": b, "at": "%#x" % a, "what": w, "line": "%#x" % ln} for b, a, w, ln in _zft_straddles(d, V, P)]
    vstr = [s for s in r["straddles"] if s["block"] == "virtual"]
    pstr = [s for s in r["straddles"] if s["block"] == "physical"]
    r["needs_pad"] = bool(V % ZFT_PAGE) and ((sV is not None and V > sV) or (sV is None and r["virt_split"]) or bool(vstr))
    whys = []
    if r["crosses_line"]:
        whys.append("its virtual block grew from %#x to %#x, past the 64 KB line at %#x (the known crash)" % (sV, V, V & ~0xFFFF))
    elif r["needs_pad"] and sV is not None and V > sV:
        whys.append("its virtual block grew from %#x to %#x and isn't whole 64 KB" % (sV, V))
    elif r["needs_pad"] and sV is None and r["virt_split"]:
        whys.append("the game has no stock size for it and its virtual block (%#x) is split at %#x" % (V, V & ~0xFFFF))
    for s in vstr + pstr:
        whys.append("%s at %s lies across the %s block's line at %s" % (s["what"], s["at"], s["block"], s["line"]))
    if pstr:
        whys.append("padding the virtual block doesn't fix a physical one")
    r["level"] = "crash" if r["crosses_line"] or vstr or pstr else "pad" if r["needs_pad"] else "ok"
    r["fixable"] = not pstr
    r["why"] = "; ".join(whys)
    return r


def zft_pad(path, backup_dir=None):
    """Pad a loose streamed model's virtual block with zeros to whole 64 KB pages (rewriting the header's virtual size,
    flag bits kept), so the game maps it as one piece. The original is copied to backup_dir first (default
    {mod_backups}\\zft-pad\\<time>; never the mods folder). Checked by reading it back; put back on any doubt."""
    name = os.path.basename(path)
    why = _rsc8_problem(path)
    if why:
        return {"ok": False, "padded": False, "msg": "%s %s, so it wasn't padded." % (name, why)}
    with open(path, "rb") as f:
        d = f.read()
    w0, w1 = struct.unpack_from("<II", d, 8)
    V, P = w0 & 0x7FFFFFF0, w1 & 0xFFFFFFF0
    if not V % ZFT_PAGE:
        return {"ok": True, "padded": False, "virt": V, "msg": "%s: its virtual block is already whole 64 KB." % name}
    nV = (V // ZFT_PAGE + 1) * ZFT_PAGE
    if nV > 0x7FFF0000:
        return {"ok": False, "padded": False, "msg": "%s: its virtual block would pass 2 GB." % name}
    paths = load_tracked()["paths"]
    if backup_dir is None:
        backup_dir = os.path.join(expand(ZFT_PAD_KEY, paths), dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    mods = in_folder(paths, "larp_mods")
    bd = _norm(os.path.abspath(backup_dir))
    if (mods and (bd + os.sep).startswith(_norm(os.path.abspath(mods)) + os.sep)) or bd == _norm(os.path.dirname(os.path.abspath(path))):
        return {"ok": False, "padded": False, "msg": "%s: the backup can't go in the mods folder or beside the file." % name}
    os.makedirs(backup_dir, exist_ok=True)
    stem, ext = os.path.splitext(name)
    bak = next(x for x in [os.path.join(backup_dir, name)] + [os.path.join(backup_dir, "%s-%d%s" % (stem, i, ext))
                                                                for i in range(2, 1000)] if not os.path.exists(x))
    shutil.copy2(path, bak)
    new = d[:8] + struct.pack("<II", (w0 & 0x8000000F) | nV, w1) + d[16:16 + V] + bytes(nV - V) + d[16 + V:]
    tmp = path + ".zftpad"
    try:
        with open(tmp, "wb") as f:
            f.write(new)
        shutil.copystat(path, tmp)
        os.replace(tmp, path)
        with open(path, "rb") as f:
            back = f.read()
        c = zft_layout_check(path, stock_sizes=False, deep=False)
        good = (back == new and c["header_ok"] and c["virt"] == nV and c["phys"] == P and back[4] == d[4]
                and back[16:16 + V] == d[16:16 + V] and back[16 + nV:] == d[16 + V:] and not back[16 + V:16 + nV].strip(b"\0"))
    except Exception as e:
        good, c = False, {"why": short_err(e)}
    if not good:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
            shutil.copy2(bak, path)
        except OSError:
            pass
        return {"ok": False, "padded": False, "backup": bak, "msg": "%s: padding didn't check out (%s), so it's as it was."
                                                                   % (name, c.get("why") or c.get("problem") or "read back differs")}
    return {"ok": True, "padded": True, "virt_before": V, "virt": nV, "added": nV - V, "backup": bak,
            "msg": "%s: virtual block %#x -> %#x (+%d bytes of zeros)." % (name, V, nV, nV - V)}


def _zft_gate(pack_root, stream):
    """The 64 KB check of a car pack's stream files (paths relative to pack_root): (to pad, warnings)."""
    pad, warn = [], []
    for f in stream:
        try:
            c = zft_layout_check(os.path.join(pack_root, *f.split("/")))
        except Exception as e:
            warn.append("%s couldn't be checked (%s)" % (f.rsplit("/", 1)[-1], short_err(e)))
            continue
        if c["needs_pad"] and c["fixable"]:
            pad.append(f)
        if c["level"] == "crash" or (c["level"] == "pad" and not c["fixable"]):
            warn.append("%s: %s" % (c["file"], c["why"]))
    return pad, warn


def car_files_check(fix=False, progress=None):
    """Check the streamed models of every installed full-detail car pack (and any other folder in the loader's loose
    folder) against the 64 KB rule. fix pads the ones that need it where they are (game closed; originals kept in
    {mod_backups}\\zft-pad). Returns {"ok", "msg", "packs": [{name, folder, state, files, bad: [check...]}]}."""
    if fix and game_running():
        return {"ok": False, "msg": "Close the game first."}
    data = load_tracked()
    paths = data["paths"]
    folders, seen = [], set()
    for m in data["mods"]:
        if _car_kind(m) != "car-stream":
            continue
        t, st = m.get("toggle") or {}, mod_state(m, paths)
        top = expand(t.get("dest", "") if st in ("on", "mixed") else t.get("store", ""), paths)
        folders.append((m["name"], top, st))
        seen.add(_norm(expand(t.get("dest", ""), paths)))
    loose = in_folder(paths, "larp_mods", "loose")
    for d in sorted(os.listdir(loose)) if loose and os.path.isdir(loose) else []:
        p = os.path.join(loose, d)
        if os.path.isdir(p) and _norm(p) not in seen:
            folders.append(("%s (loose folder Orion doesn't track)" % d, p, "on"))
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    packs, nfiles, fixed, failed = [], 0, [], []
    for name, top, st in folders:
        if not top or unresolved(top) or not os.path.isdir(top):
            packs.append({"name": name, "folder": top, "state": st, "files": 0, "bad": [], "missing": True})
            continue
        _p(progress, "Checking %s..." % name)
        bad, files = [], _stream_files(top)
        for n, rel in sorted(files.items()):
            if os.path.splitext(n)[1].lower() not in (".zft", ".zdr", ".zdd", ".ztd", ".zbn", ".zmt", ".ztyp"):
                continue
            nfiles += 1
            c = zft_layout_check(os.path.join(top, rel))
            if c["level"] == "ok":
                continue
            c["rel"] = rel
            if fix and c["needs_pad"] and c["fixable"]:
                r = zft_pad(c["path"], os.path.join(expand(ZFT_PAD_KEY, paths), "%s-%s" % (_slug(os.path.basename(top)), ts)))
                (fixed if r["ok"] else failed).append("%s (%s)" % (r["msg"], name))
                if r["ok"]:
                    c = dict(zft_layout_check(c["path"]), rel=rel, padded=r)
                    if c["level"] == "ok":
                        continue
            bad.append(c)
        packs.append({"name": name, "folder": top, "state": st, "files": len(files), "bad": bad})
    bad = [(p["name"], c) for p in packs for c in p["bad"]]
    crash = [x for x in bad if x[1]["level"] == "crash"]
    if not bad:
        msg = "Checked %d model file%s in %d car pack%s: none breaks the 64 KB rule.%s" % (
            nfiles, "" if nfiles == 1 else "s", len(packs), "" if len(packs) == 1 else "s",
            " Padded %d." % len(fixed) if fixed else "")
    else:
        msg = "%d of %d model files break the 64 KB rule (%d of them the known crash): %s.%s" % (
            len(bad), nfiles, len(crash), "; ".join("%s in %s: %s" % (c["file"], n, c["why"]) for n, c in (crash or bad)[:4]),
            " Reinstall those packs (the installer pads them now), or run  gta6tools.py cars-check --fix  with the game closed."
            if not fix else "")
    if fixed:
        _history("Crash guard (Check car files): padded %d streamed model(s) to whole 64 KB virtual blocks: %s"
                 % (len(fixed), "; ".join(fixed)))
    if failed:
        msg += " Couldn't pad: " + "; ".join(failed[:4]) + "."
    return {"ok": not bad and not failed, "msg": msg, "packs": packs, "checked": nfiles, "fixed": fixed, "failed": failed}


def _stream_files(folder):
    """{file name lower-case: path relative to folder} of every file under folder\\stream (the loader matches by name)."""
    out = {}
    top = os.path.join(folder, "stream")
    for dirpath, _dirs, names in os.walk(top):
        for n in names:
            out.setdefault(n.lower(), os.path.relpath(os.path.join(dirpath, n), folder))
    return out


def vicerpf_loader_state(paths):
    """'on', 'off' (renamed .off: Two-Car Garages' switch) or 'missing': the loader that serves loose files."""
    p = in_folder(paths, "larp_mods", LOADER_DLL)
    if not p:
        return "missing"
    return "on" if os.path.isfile(p) else "off" if os.path.isfile(p + OFF) else "missing"


_PORTS = {}


def _own_builds():
    """{pack name lower-case: (car-builds folder, port.json)} for car-builds' own builds (cached for a few seconds)."""
    if _PORTS.get("t", 0) > time.time() - 5:
        return _PORTS["v"]
    ports = {}
    cars_dir = os.path.join(CARPORT, "cars")
    for d in os.listdir(cars_dir) if os.path.isdir(cars_dir) else []:
        pj = load_json(os.path.join(cars_dir, d, "port.json"), None)
        if pj and pj.get("pack_name"):
            ports[pj["pack_name"].lower()] = (d, pj)
    _PORTS.update(t=time.time(), v=ports)
    return ports


def _car_kind(m):
    k = (m.get("installer") or {}).get("kind")
    return k if k in ("car-pack", "car-stream") else None


def _car_host(m, paths, ports=None):
    """The GTA car a car pack (either kind) replaces, lower-case, or ''."""
    own = m.get("car") or {}
    if own.get("host"):
        return own["host"].lower()
    t = m.get("toggle") or {}
    pack = os.path.basename(expand(t.get("dest", ""), paths)) if t.get("dest") else ""
    if _car_kind(m) == "car-stream":
        for top in (expand(t.get("dest", ""), paths), expand(t.get("store", ""), paths)):
            info = load_json(os.path.join(top, STREAM_MANIFEST), None) if top else None
            if info and info.get("host"):
                return str(info["host"]).lower()
    d, pj = (ports if ports is not None else _own_builds()).get(pack.lower(), (None, {}))
    return (pj.get("host") or (pack.rsplit("-", 1)[-1] if "-" in pack else "")).lower()


def _stream_clash(m, paths, host=None, names=None, skip=None):
    """Who is in the way of car pack m (or of a new pack with this host / these stream file names) being on:
    [(name, why)]. Another car pack of either kind that is on for the same GTA car, and for streamed files any
    other loose mod with a file of the same name (the loader would use only the first)."""
    data = load_tracked()
    host = host if host is not None else (_car_host(m, paths) if m else "")
    out = []
    ports = _own_builds()
    for x in data["mods"]:
        if (m and x["name"] == m["name"]) or (skip and x["name"] == skip) or not _car_kind(x):
            continue
        if host and _car_host(x, paths, ports) == host and mod_state(x, paths) == "on":
            out.append((x["name"], "it replaces the %s too" % host))
    vh = _vcs_hosts(paths).get(host) if host else None
    if vh:
        out.append(("%s (Vice City Studio)" % vh, "it replaces the %s too: uninstall it in VCS, or switch %s off" % (host, VCS_NAME)))
    if names:
        loose = in_folder(paths, "larp_mods", "loose")
        own = {_norm(expand((m or {}).get("toggle", {}).get("dest", ""), paths))} if m else set()
        if skip:
            sm = next((x for x in data["mods"] if x["name"] == skip), None)
            if sm and (sm.get("toggle") or {}).get("dest"):
                own.add(_norm(expand(sm["toggle"]["dest"], paths)))
        for d in sorted(os.listdir(loose)) if loose and os.path.isdir(loose) else []:
            p = os.path.join(loose, d)
            if _norm(p) in own or not os.path.isdir(p):
                continue
            both = set(names) & set(_stream_files(p))
            if both:
                who = next((x["name"] for x in data["mods"] if _norm(expand((x.get("toggle") or {}).get("dest", ""), paths)) == _norm(p)), d)
                if not any(o == who for o, _ in out):
                    out.append((who, "it has %d of the same streamed files (like %s)" % (len(both), sorted(both)[0])))
    return out


def _plan_car_stream(src, out, root, files, man, source, data):
    """A full-detail car pack: carstream.json + stream\\ files go to {larp_mods}\\loose\\<pack>."""
    paths = data["paths"]
    sub = man.rsplit("/", 1)[0] if "/" in man else ""
    pack_root = os.path.join(root, *sub.split("/")) if sub else root
    pfiles = sorted(f[len(sub) + 1:] if sub else f for f in files if not sub or f.startswith(sub + "/"))
    skipped = [f for f in files if sub and not f.startswith(sub + "/")]
    # vcsadd\ (the Studio's .vcsadd data: hide lists, lamp points) needs a rebuilt archive that our loader can't take
    # from a loose folder yet; it stays in the pack's zip and is not placed in the game
    held = [f for f in pfiles if f.lower().startswith("vcsadd/")]
    pfiles = [f for f in pfiles if f not in held]
    skipped += [(sub + "/" if sub else "") + f for f in held]
    try:
        with open(os.path.join(pack_root, STREAM_MANIFEST), encoding="utf-8-sig") as fh:
            info = json.load(fh)
        if not isinstance(info, dict):
            raise ValueError("not an object")
    except Exception as e:
        return {"ok": False, "msg": "Its carstream.json doesn't read (%s). Nothing was changed." % short_err(e)}
    host = str(info.get("host") or "").strip().lower()
    if not re.match(r"^[a-z0-9_]{2,40}$", host):
        return {"ok": False, "msg": "Its carstream.json doesn't say which GTA car it replaces (\"host\", like \"sultan\"). Nothing was changed."}
    name0, ver0 = _name_version(src)
    pack = _slug(str(info.get("pack_name") or (sub.rsplit("/", 1)[-1] if sub else "") or name0.replace(" ", "-")))
    if pack.lower() in ("rpf", "stream") or len(pack) > 60:
        return {"ok": False, "msg": "The pack name %s can't be used. Nothing was changed." % pack}
    version = str(info.get("version") or ver0 or "") or (
        dt.datetime.fromtimestamp(os.path.getmtime(src)).strftime("%Y-%m-%d") if os.path.isfile(src) else "?")
    stream = [f for f in pfiles if f.lower().startswith("stream/")]
    declared = {str(e.get("file") or "").replace("\\", "/").lower() for e in info.get("store_textures") or []
                if isinstance(e, dict)} if isinstance(info.get("store_textures"), list) else set()
    other = [f for f in pfiles if f not in stream and f.lower() != STREAM_MANIFEST and f.lower() not in declared
             and not ("/" not in f and os.path.splitext(f.lower())[0].startswith(STREAM_DOCS))]
    if other:
        return {"ok": False, "msg": "A full-detail car pack holds only carstream.json, stream\\ files, the badge pictures its "
                                    "carstream.json lists and a read-me, and this one also has %s. Nothing was changed: ask "
                                    "." % other[0]}
    tex, tprobs = _storetex_check(info, pack_root, pfiles, paths)
    if tprobs:
        return {"ok": False, "msg": "Its badge textures can't go in: " + "; ".join(tprobs[:4]) + ". Nothing was changed."}
    if not stream:
        return {"ok": False, "msg": "Its stream folder is empty: there's no model in it. Nothing was changed."}
    probs, names = [], {}
    for f in stream:
        n = f.rsplit("/", 1)[-1].lower()
        if n in names:
            probs.append("two files are called %s (the loader would use one)" % n)
        names[n] = f
        why = _rsc8_problem(os.path.join(pack_root, *f.split("/")))
        if why:
            probs.append("%s %s" % (f, why))
    if probs:
        return {"ok": False, "msg": "This car pack can't go in: " + "; ".join(probs[:5]) + ". Nothing was changed."}
    zft_pad_list, zft_warn = _zft_gate(pack_root, stream)
    dest_key = STREAM_LOOSE + "\\" + pack
    dest = expand(dest_key, paths)
    if unresolved(dest):
        return {"ok": False, "msg": need_folder(unresolved(dest))}
    target = next((m for m in data["mods"] if _norm((m.get("toggle") or {}).get("dest", "")) == _norm(dest_key)), None)
    notes = []
    if target:
        if _car_kind(target) != "car-stream" or not (target.get("toggle") or {}).get("store"):
            return {"ok": False, "msg": "%s already uses loose\\%s another way: move that folder away first." % (target["name"], pack)}
        state = mod_state(target, paths)
        if state not in ("on", "off"):
            return {"ok": False, "msg": "%s's files look %s right now (some on, some off, or gone): sort that out by hand first." % (target["name"], state)}
        notes.append("Updates %s from %s to %s. The old version is kept in mod-backups." % (
            target["name"], (target.get("installer") or {}).get("version") or "?", version))
        if state == "off":
            notes.append("It's turned off, so it stays off: switch it on when you want it.")
    elif os.path.exists(dest):
        return {"ok": False, "msg": "There's already a folder loose\\%s that Orion doesn't know: move it away first." % pack}
    if zft_pad_list or zft_warn:  # the 64 KB rule : see zft_layout_check
        bad = [f.rsplit("/", 1)[-1] for f in zft_pad_list]
        notes.append("WARNING, crash guard: %s%s" % (
            "%d model file%s break%s the game's 64 KB rule (%s%s). Orion pads %s with zeros to whole 64 KB blocks as it "
            "installs (as Vice City Studio's installer does), and keeps the originals in mod-backups\\zft-pad. " % (
                len(bad), "" if len(bad) == 1 else "s", "s" if len(bad) == 1 else "", ", ".join(bad[:6]),
                " and %d more" % (len(bad) - 6) if len(bad) > 6 else "", "it" if len(bad) == 1 else "them") if bad else "",
            "Found: " + "; ".join(zft_warn[:4]) + "." if zft_warn else ""))
    clash = _stream_clash(None, paths, host=host, names=list(names), skip=target["name"] if target else None)
    start_off = bool(clash) and not target
    if clash:
        notes.append("%s: %s. %s" % (clash[0][0], clash[0][1], "It goes in switched off: pick it in Custom cars." if start_off
                                     else "Turning it on will need that one off first (pick it in Custom cars)."))
    loader = vicerpf_loader_state(paths)
    if loader != "on":
        notes.append("The vicerpf_mods loader is %s, so the game shows the stock %s until it's on (Two-Car Garages' switch, "
                     "or put vicerpf_mods.dll back in the runner mods folder)." % (loader, host))
    if tex:  # badge pictures: each car has its own donor textures, never another pack's
        keys = {(e["store"], e["texture"]) for e in tex}
        for x in data["mods"]:
            if target and x["name"] == target["name"]:
                continue
            hit = next((e for e in (x.get("store_textures") or {}).get("list") or [] if (e["store"], e["texture"]) in keys), None)
            if hit:
                return {"ok": False, "msg": "%s already uses the badge texture %s in %s, and each car needs its own. Nothing was "
                                            "changed: switch one of them off." % (x["name"], hit["texture"], hit["store"])}
        stores = sorted({e["store"] for e in tex})
        notes.append("Badges: %d decal%s (store textures) in %s. While it's on, Orion rebuilds %s into the loader's rpf folder "
                     "(about 1.3 GB each, game closed)." % (len(tex), "" if len(tex) == 1 else "s", ", ".join(stores),
                                                            "that store" if len(stores) == 1 else "those stores"))
        mine = _storetex_mine(paths)
        for s in stores:
            others = _storetex_others(data, s, mine)
            if others:
                notes.append("But %s already has its own rebuilt %s, and Orion never overwrites another mod's store, so the "
                             "badges stay stock until that's gone." % (others[0][0], s))
    lods = sorted(n for n in names if n.startswith(host))
    notes.append("Models: %s (%d file%s, %.1f MB)." % (", ".join(lods[:6]) or ", ".join(sorted(names)[:6]), len(names),
                 "" if len(names) == 1 else "s", sum(os.path.getsize(os.path.join(pack_root, *f.split("/"))) for f in stream) / 1048576.0))
    if not lods:
        notes.append("None of its files is named after the %s, so check it really replaces that car." % host)
    car = {k: str(info[k]) for k in ("title", "short", "about", "source", "origin", "port") if info.get(k)}
    car["host"] = host
    label, _, kind_note = KINDS["car-stream"]
    nm = target["name"] if target else (str(info.get("name") or "") or "%s %s (full detail)" % (car.get("short") or name0, host))
    return {"ok": True, "name": nm, "version": version, "kind": "car-stream", "kind_label": label, "dest_key": dest_key,
            "dest": dest, "root": os.path.relpath(pack_root, os.path.dirname(out)), "files": pfiles, "skipped": skipped,
            "prefix": "", "version_guess": False, "vise_set": {}, "main": STREAM_MANIFEST,
            "action": "update" if target else "install", "target": target["name"] if target else None, "source": source,
            "notes": notes, "kind_note": kind_note, "file": os.path.basename(src), "page": repo_page(source or {}),
            "car": car, "start_off": start_off, "store_textures": tex, "zft_pad": zft_pad_list, "zft_warn": zft_warn}


# ---- badge textures of full-detail car packs (carstream.json "store_textures", packs 1.1 on)
# Badges and decals live in the game's texture stores (data\ttdb\...\*.ttpf), not in the models. A pack lists each picture
# it changes: {"store": "data/ttdb/props/ttdb_props_3_3.ttpf", "texture": "<16 hex>", "file": "textures/<store>/<texture>.png",
# "sha1": ...}, one donor texture per car (never shared). Those PNGs aren't loose files: Orion keeps them in
# {mod_backups}\store-textures\<pack>\<store>\<texture>.png (vicerpf's own layout) and, whenever a pack goes on or off,
# merges the switched-on packs' pictures into one tree (on D:) and rebuilds each store they touch with
# `vicerpf mod pack` into the loader's rpf folder ({larp_mods}\rpf), which the vicerpf_mods loader serves in place of the
# game's store (about 1.2-1.3 GB each). Orion never overwrites a store another mod put there (VCS, other vicerpf mods, a
# loose whole file): it refuses and says who has it. state\storetex\owned.json lists the stores Orion wrote (size and time),
# so only those are ever replaced or removed, and the one before is kept in {mod_backups}\store-textures\previous.
STORETEX = os.path.join(STATE, "storetex")
STORETEX_OWNED = os.path.join(STORETEX, "owned.json")
STORETEX_LAST = os.path.join(STORETEX, "last.json")
STORETEX_KEY = "{mod_backups}\\store-textures"
STORETEX_LOCK = threading.Lock()
STORETEX_MAX_PNG = 64 * 1024 ** 2
VICERPF_EXES = (os.path.join(DATA, "tools", "vicerpf.exe"),   # github.com/0x000NULL/vicerpf 0.5.0, put there by you
                os.path.join(DATA, "tools", "vicerpf-0.5.0", "vicerpf-v0.5.0-windows-x64", "vicerpf.exe"),
                os.path.join(os.path.dirname(DATA), "Vice City Studio", "tools", "vicerpf.exe"))
BELOW_NORMAL = 0x00004000  # BELOW_NORMAL_PRIORITY_CLASS: the rebuild yields to the game and to other work


def _sha1(path):
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _storetex_check(info, pack_root, pfiles, paths):
    """carstream.json's "store_textures", checked against the pack's files and the game: (entries, problems)."""
    raw = info.get("store_textures")
    if raw in (None, []):
        return [], []
    if not isinstance(raw, list):
        return [], ["its store_textures isn't a list"]
    have = {f.lower(): f for f in pfiles}
    game = paths.get("game") or ""
    out, probs, seen = [], [], set()
    for i, e in enumerate(raw, 1):
        if not isinstance(e, dict):
            probs.append("store_textures item %d isn't an object" % i)
            continue
        store = str(e.get("store") or "").replace("\\", "/").strip("/").lower()
        tex = str(e.get("texture") or "").lower()
        f = str(e.get("file") or "").replace("\\", "/")
        sha = str(e.get("sha1") or "").lower()
        if ".." in store or not re.match(r"^[a-z0-9_]+(/[a-z0-9_]+)*\.ttpf$", store):
            probs.append("item %d names the store %r (want a game path like data/ttdb/props/ttdb_props_3_3.ttpf)" % (i, store))
            continue
        if not re.match(r"^[0-9a-f]{16}$", tex):
            probs.append("item %d's texture %r isn't a 16-digit hex name" % (i, tex))
            continue
        if f.lower() != "textures/%s/%s.png" % (store, tex):
            probs.append("item %d's file should be textures/%s/%s.png" % (i, store, tex))
            continue
        if not re.match(r"^[0-9a-f]{40}$", sha):
            probs.append("item %d has no sha1" % i)
            continue
        if (store, tex) in seen:
            probs.append("texture %s is listed twice" % tex)
            continue
        seen.add((store, tex))
        real = have.get(f.lower())
        p = os.path.join(pack_root, *real.split("/")) if real else ""
        if not real or not os.path.isfile(p):
            probs.append("%s isn't in the pack" % f)
            continue
        if os.path.getsize(p) > STORETEX_MAX_PNG:
            probs.append("%s is unexpectedly big" % f)
            continue
        with open(p, "rb") as fh:
            if fh.read(8) != b"\x89PNG\r\n\x1a\n":
                probs.append("%s isn't a PNG" % f)
                continue
        if _sha1(p) != sha:
            probs.append("%s doesn't match its sha1 (damaged or changed)" % f)
            continue
        if game and os.path.isdir(game) and not os.path.isfile(os.path.join(game, *store.split("/"))):
            probs.append("the game has no %s" % store)
            continue
        out.append({"store": store, "texture": tex, "file": real, "sha1": sha})
    return out, probs


def _storetex_copy(root, tex, tdir):
    """The pack's badge PNGs into tdir\\<store>\\<texture>.png, each checked against its sha1."""
    for e in tex:
        b = os.path.join(tdir, *e["store"].split("/"), e["texture"] + ".png")
        os.makedirs(os.path.dirname(b), exist_ok=True)
        shutil.copy2(os.path.join(root, *e["file"].split("/")), b)
        if _sha1(b) != e["sha1"]:
            raise ValueError("%s changed while it was copied" % e["file"])


def _storetex_rpf(paths):
    """The loader's rpf folder (the vicerpf_mods loader serves the rebuilt files there), or ''."""
    return in_folder(paths, "larp_mods", "rpf")


def _storetex_mine(paths):
    """{store: full path} of the rebuilt stores Orion wrote into the loader's rpf folder that are still as it left them."""
    rpf = _storetex_rpf(paths)
    out = {}
    for s, rec in ((load_json(STORETEX_OWNED, None) or {}).get("stores") or {}).items():
        p = os.path.join(rpf, *s.split("/")) if rpf else ""
        try:
            st = os.stat(p) if p and _norm(rec.get("rpf", "")) == _norm(rpf) else None
        except OSError:
            st = None
        if st and st.st_size == rec.get("size") and int(st.st_mtime) == rec.get("mtime"):
            out[s] = p
    return out


def _whole_files(top, paths):
    """_store_files(top) less Orion's badge-texture stores (VCS's switch moves the rpf folder, but only VCS's files)."""
    mine = {_norm(p) for p in _storetex_mine(paths).values()}
    return [r for r in _store_files(top) if _norm(os.path.join(top, r)) not in mine]


def _storetex_wanted(data):
    """{store: [{pack, texture, sha1, png}]} of the switched-on full-detail packs with badge textures."""
    paths = data["paths"]
    out = {}
    for m in data["mods"]:
        st = m.get("store_textures") or {}
        if _car_kind(m) != "car-stream" or not st.get("list") or mod_state(m, paths) != "on":
            continue
        top = expand(st["dir"], paths)
        for e in st["list"]:
            out.setdefault(e["store"], []).append({"pack": m["name"], "texture": e["texture"], "sha1": e["sha1"],
                                                   "png": os.path.join(top, *e["store"].split("/"), e["texture"] + ".png")})
    return out


def _storetex_sig(items):
    return sorted("%s:%s" % (x["texture"], x["sha1"]) for x in items)


def _storetex_others(data, store, mine):
    """Who else gives the game its own copy of this store: [(who, where)]. Orion never overwrites any of them."""
    paths = data["paths"]
    rel = store.split("/")
    out = []
    rpf = _storetex_rpf(paths)
    p = os.path.join(rpf, *rel) if rpf else ""
    if p and os.path.exists(p) and store not in mine:
        st = load_json(os.path.join(in_folder(paths, "larp_mods"), "vicerpf", "mods.json"), None) or {}
        who = [str(v.get("name")) for v in st.get("mods") or [] if isinstance(v, dict)
               and any(str(f).replace("\\", "/").lower().startswith(store) for f in v.get("files") or [])]
        out.append(("Vice City Studio / vicerpf mod%s %s" % ("s" if len(who) > 1 else "", ", ".join(who)) if who
                    else "a mod Orion doesn't know (not Orion's own)", p))
    vset = next((m for m in data["mods"] if (m.get("installer") or {}).get("kind") == "vcs-set"), None)
    if vset and (vset.get("toggle") or {}).get("store"):
        q = os.path.join(expand(vset["toggle"]["store"], paths), *rel)
        if os.path.exists(q):
            out.append(("%s (switched off now: it comes back when switched on)" % VCS_NAME, q))
    loose = in_folder(paths, "larp_mods", "loose")
    for d in sorted(os.listdir(loose)) if loose and os.path.isdir(loose) else []:
        q = os.path.join(loose, d, *rel)
        if os.path.exists(q):  # the loader serves a whole file below the game folder from loose\<mod>\ too
            who = next((x["name"] for x in data["mods"] if _norm(expand((x.get("toggle") or {}).get("dest", ""), paths))
                        == _norm(os.path.join(loose, d))), d)
            out.append(("%s (a loose whole store)" % who, q))
    return out


def _vicerpf_exe():
    return next((p for p in VICERPF_EXES if os.path.isfile(p)), None)


def _vicerpf_names():
    """vicerpf's name list, from a copy on Orion's drive (state\\storetex\\names.txt) so the rebuild doesn't read C:."""
    src = os.path.join(os.environ.get("LOCALAPPDATA", ""), "vicerpf", "names.txt")
    dst = os.path.join(STORETEX, "names.txt")
    try:
        if os.path.isfile(src) and (not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(src)):
            shutil.copyfile(src, dst + ".tmp")
            os.replace(dst + ".tmp", dst)
    except OSError:
        pass
    return dst if os.path.isfile(dst) else None


def _vicerpf_run(exe, args, timeout=1800):
    """vicerpf at below-normal priority, its temp files on Orion's drive. -> (exit code, output)."""
    tmp = os.path.join(STORETEX, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = dict(os.environ, TEMP=tmp, TMP=tmp)
    r = subprocess.run([exe] + args, capture_output=True, timeout=timeout, env=env, cwd=STORETEX,
                       creationflags=NO_WINDOW | BELOW_NORMAL)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def _storetex_keep(path, store, paths):
    """Move Orion's own store aside into {mod_backups}\\store-textures\\previous (one kept per store)."""
    prev = os.path.join(expand(STORETEX_KEY, paths), "previous", *store.split("/"))
    os.makedirs(os.path.dirname(prev), exist_ok=True)
    if os.path.exists(prev):
        os.remove(prev)
    shutil.move(path, prev)
    return prev


def storetex_pending(data=None):
    """Would storetex_sync change anything? Quick: no hashing, no vicerpf."""
    data = data or load_tracked()
    wanted = _storetex_wanted(data)
    owned = (load_json(STORETEX_OWNED, None) or {}).get("stores") or {}
    if not wanted and not owned:
        return False
    mine = _storetex_mine(data["paths"])
    return any(s not in mine or (owned.get(s) or {}).get("sig") != _storetex_sig(items) for s, items in wanted.items()) \
        or any(s not in wanted for s in owned)


def storetex_view(data):
    """{pack name: {count, stores, state, cls}} for the full-detail packs with badge textures (Custom cars)."""
    paths = data["paths"]
    owned = (load_json(STORETEX_OWNED, None) or {}).get("stores") or {}
    mine, last, out = None, None, {}
    for m in data["mods"]:
        lst = (m.get("store_textures") or {}).get("list") or []
        if _car_kind(m) != "car-stream" or not lst:
            continue
        stores = sorted({e["store"] for e in lst})
        state, cls = "", ""
        if mod_state(m, paths) == "on":
            mine = _storetex_mine(paths) if mine is None else mine
            last = (load_json(STORETEX_LAST, None) or {}) if last is None else last
            if all(e["store"] in mine and "%s:%s" % (e["texture"], e["sha1"]) in (owned.get(e["store"]) or {}).get("sig", [])
                   for e in lst):
                state, cls = "in game", "ok"
            else:
                why = next((p["msg"] for p in last.get("problems") or [] if p.get("store") in stores), None)
                state, cls = ("not in game: " + why, "bad") if why else ("waiting for a rebuild (Rebuild badges)", "watch")
        out[m["name"]] = {"count": len(lst), "stores": stores, "state": state, "cls": cls}
    return out


def storetex_sync(progress=None, force=False):
    """Make the loader's rpf folder hold exactly the badge-texture stores the switched-on packs need (game closed).
    force rebuilds the needed stores even when they look current. -> {ok, msg, changed}"""
    if not STORETEX_LOCK.acquire(blocking=False):
        return {"ok": False, "msg": "Badge textures: a rebuild is already running.", "changed": False, "busy": True}
    try:
        os.makedirs(STORETEX, exist_ok=True)
        r = _storetex_sync(progress, force)
    except Exception as e:
        r = {"ok": False, "msg": "Badge textures: nothing more changed (%s)." % short_err(e), "changed": False, "problems": []}
    finally:
        STORETEX_LOCK.release()
    if r.get("changed") or r.get("problems") or not r["ok"]:
        save_json(STORETEX_LAST, {"when": now_iso(), "ok": r["ok"], "msg": r["msg"], "problems": r.get("problems") or []})
    return r


def _storetex_sync(progress, force):
    say = lambda s: _p(progress, s)
    if game_running():
        return {"ok": False, "msg": "Badge textures: close the game first (nothing changed).", "changed": False}
    data = load_tracked()
    paths = data["paths"]
    rec = load_json(STORETEX_OWNED, None) or {"stores": {}}
    owned = rec.setdefault("stores", {})
    wanted = _storetex_wanted(data)
    if not wanted and not owned:
        return {"ok": True, "msg": "", "changed": False}
    rpf = _storetex_rpf(paths)
    if not rpf:
        return {"ok": False, "msg": "Badge textures: " + need_folder("larp_mods"), "changed": False}
    mine = _storetex_mine(paths)
    problems, build = [], {}
    for store, items in sorted(wanted.items()):
        dup = sorted({x["texture"] for x in items if sum(y["texture"] == x["texture"] for y in items) > 1})
        if dup:
            problems.append({"store": store, "msg": "two switched-on packs (%s) change the same texture %s in %s: switch one off" % (
                ", ".join(sorted({x["pack"] for x in items if x["texture"] in dup})), dup[0], store)})
            continue
        if not force and store in mine and owned.get(store, {}).get("sig") == _storetex_sig(items):
            continue  # already in place
        others = _storetex_others(data, store, mine)
        if others:
            problems.append({"store": store, "msg": "%s already has its own rebuilt %s (%s), and Orion never overwrites another "
                                                    "mod's store" % (others[0][0], store, others[0][1])})
            continue
        build[store] = items
    remove = [s for s in owned if s not in wanted]
    game = paths.get("game") or ""
    if build:
        exe = _vicerpf_exe()
        if not exe:
            return {"ok": False, "msg": "Badge textures: vicerpf.exe not found (%s): nothing changed." % VICERPF_EXES[0], "changed": False}
        if not os.path.isdir(game):
            return {"ok": False, "msg": "Badge textures: " + need_folder("game"), "changed": False}
        if os.path.splitdrive(os.path.abspath(STORETEX))[0].upper() == "C:":
            return {"ok": False, "msg": "Badge textures: Orion's data folder is on C:, and the rebuild only runs on another drive "
                                        "(each store is about 1.3 GB). Nothing changed.", "changed": False}
        need = sum(os.path.getsize(os.path.join(game, *s.split("/"))) for s in build)
        for where in {os.path.splitdrive(os.path.abspath(STORETEX))[0].upper(): STORETEX,
                      os.path.splitdrive(os.path.abspath(rpf))[0].upper(): os.path.dirname(rpf)}.values():
            free = shutil.disk_usage(where).free
            if free < need * 1.1 + 2 * 1024 ** 3:
                return {"ok": False, "msg": "Badge textures: %s has %.1f GB free and the rebuild needs about %.1f GB. Nothing changed." % (
                    os.path.splitdrive(os.path.abspath(where))[0] or where, free / 1024 ** 3, (need * 1.1 + 2 * 1024 ** 3) / 1024 ** 3),
                        "changed": False}
    done, removed, notes = [], [], []
    if build:
        tree, out = os.path.join(STORETEX, "tree"), os.path.join(STORETEX, "build")
        for d in (tree, out):
            if os.path.isdir(d):
                shutil.rmtree(d)  # (this function's own work folders)
        say("Badge textures: checking %d picture%s..." % (sum(map(len, build.values())), "" if sum(map(len, build.values())) == 1 else "s"))
        for store in sorted(build):
            bad = None
            for x in build[store]:
                if not os.path.isfile(x["png"]) or _sha1(x["png"]) != x["sha1"]:
                    bad = "%s's picture %s is missing or damaged (%s): reinstall it" % (x["pack"], x["texture"], x["png"])
                    break
                dst = os.path.join(tree, *store.split("/"), x["texture"] + ".png")
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(x["png"], dst)
            if bad:
                problems.append({"store": store, "msg": bad})
                shutil.rmtree(os.path.join(tree, *store.split("/")), ignore_errors=True)
                del build[store]
    if build:
        names = _vicerpf_names()
        say("Badge textures: rebuilding %s (about 30 s and 1.3 GB each)..." % ", ".join(sorted(build)))
        code, txt = _vicerpf_run(exe, ["mod", "pack"] + (["--names", names] if names else []) + ["--out", out, game, tree])
        if code:
            return {"ok": False, "msg": "Badge textures: vicerpf mod pack failed, nothing changed: " + txt.strip()[-500:],
                    "changed": False, "problems": problems}
        for store in sorted(build):
            built = os.path.join(out, *store.split("/"))
            why = None if os.path.isfile(built) else "vicerpf didn't write it"
            if not why:
                code, txt = _vicerpf_run(exe, ["verify", built], timeout=600)
                why = ("it didn't verify: " + txt.strip()[-300:]) if code else None
            for x in build[store] if not why else []:  # each picture read back from the rebuilt store
                back = os.path.join(STORETEX, "readback")
                shutil.rmtree(back, ignore_errors=True)
                code, txt = _vicerpf_run(exe, ["convert", os.path.join(built, x["texture"]), "-o", back]
                                         + (["--names", names] if names else []), timeout=600)
                if code or not any(f.lower() == x["texture"] + ".png" for _, _, fs in os.walk(back) for f in fs):
                    why = "%s didn't read back from it" % x["texture"]
                    break
            if why:
                problems.append({"store": store, "msg": "the rebuilt %s was left out: %s" % (store, why)})
                del build[store]
        if game_running():
            return {"ok": False, "msg": "Badge textures: the game started during the rebuild, so nothing changed. Close it and "
                                        "press Rebuild badges.", "changed": False, "problems": problems}
        for store in sorted(build):  # into the loader's rpf folder: only over Orion's own store, which is kept aside first
            target = os.path.join(rpf, *store.split("/"))
            if os.path.exists(target) and store not in _storetex_mine(paths):
                problems.append({"store": store, "msg": "something else wrote %s meanwhile, so Orion left it alone" % target})
                continue
            if os.path.exists(target):
                _storetex_keep(target, store, paths)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.move(os.path.join(out, *store.split("/")), target)
            st = os.stat(target)
            owned[store] = {"rpf": rpf, "size": st.st_size, "mtime": int(st.st_mtime), "sig": _storetex_sig(build[store]),
                            "packs": sorted({x["pack"] for x in build[store]}), "built": now_iso()}
            rec["rpf"] = rpf
            save_json(STORETEX_OWNED, rec)
            done.append(store)
        for d in (tree, out, os.path.join(STORETEX, "readback")):
            shutil.rmtree(d, ignore_errors=True)
    if (remove or done) and game_running():
        remove = []
    for store in remove:  # no switched-on pack has pictures for it: Orion's own copy goes (kept aside), anything else stays
        target = os.path.join(rpf, *store.split("/"))
        if store in _storetex_mine(paths):
            _storetex_keep(target, store, paths)
            _prune(rpf, [store.replace("/", os.sep)])
            removed.append(store)
        elif os.path.exists(target):
            notes.append("%s isn't Orion's any more (something replaced it), so it was left there" % target)
        owned.pop(store, None)
        save_json(STORETEX_OWNED, rec)
    if done or removed:
        _history("badge textures: %s%s%s" % ("rebuilt " + ", ".join(done) if done else "", "; " if done and removed else "",
                                              "removed " + ", ".join(removed) if removed else ""))
    parts = []
    if done:
        n = sum(len(owned[s]["sig"]) for s in done)
        parts.append("%d badge picture%s in %s. It takes effect next time the game starts." % (n, "" if n == 1 else "s", ", ".join(done)))
    if removed:
        parts.append("Took out Orion's rebuilt %s (no car pack that's on needs it; kept in mod-backups\\store-textures\\previous)." % ", ".join(removed))
    for p in problems:
        parts.append("Not applied: %s." % p["msg"])
    parts += [n + "." for n in notes]
    return {"ok": not problems, "msg": ("Badge textures: " + " ".join(parts)) if parts else "", "changed": bool(done or removed),
            "problems": problems, "built": done, "removed": removed}


# ---- the vicerpf_mods loader itself: updated from its GitHub release, checked against the release's SHA-256 (both the
# .sha256 file and GitHub's own digest of the asset) and the safety scan; the old DLL is kept in mod-backups\vicerpf-loader.
LOADER_REPO = "0x000NULL/vicerpf-modloader"
LOADER_MAX = 8 * 1024 ** 2


def _loader_entry(data):
    return next((m for m in data["mods"] if m.get("loader")), None)


def _loader_known():
    """{SHA-256: version} of vicerpf_mods.dll in every release, from the checksums GitHub keeps for release files."""
    out = {}
    for r in get_json("https://api.github.com/repos/%s/releases?per_page=30" % LOADER_REPO):
        for a in r.get("assets") or []:
            if a.get("name") == LOADER_DLL and (a.get("digest") or "").startswith("sha256:"):
                out[a["digest"][7:].lower()] = r["tag_name"].lstrip("vV")
    return out


def _loader_new_entry():
    """The tracked.json entry for the loader (made when you watch its GitHub page)."""
    try:
        known = _loader_known()
    except Exception:
        known = {}   # Update loader fills in the version it puts in
    return {"name": "vicerpf_mods loader", "loader": True, "source": {"github": LOADER_REPO},
            "installed": {"type": "sha256_known", "path": "{larp_mods}\\" + LOADER_DLL, "known": known},
            "how_to_update": "Press Update loader (game closed): the download is checked against its release's SHA-256 and the "
                             "safety scan, and the old DLL is kept (Undo update puts it back).",
            "toggle": {"files": ["{larp_mods}\\" + LOADER_DLL]}}


def _loader_backups(paths):
    """[(path, version)] of the loader DLLs Orion kept, newest first."""
    d = expand("{mod_backups}\\vicerpf-loader", paths)
    log = load_json(os.path.join(d, "backups.json"), {"backups": []})["backups"]
    return [(os.path.join(d, b["file"]), b.get("version") or "?") for b in reversed(log) if os.path.isfile(os.path.join(d, b["file"]))]


def _loader_swap(paths, new_file, new_version, why):
    """Put new_file in as vicerpf_mods.dll (or .dll.off when it's switched off: it stays off), keeping the old one."""
    dll = in_folder(paths, "larp_mods", LOADER_DLL)
    if not dll:
        raise ValueError(need_folder("larp_mods"))
    cur = dll if os.path.isfile(dll) else dll + OFF if os.path.isfile(dll + OFF) else None
    bdir = expand("{mod_backups}\\vicerpf-loader", paths)
    os.makedirs(bdir, exist_ok=True)
    data = load_tracked()
    m = _loader_entry(data) or {}
    known = (m.get("installed") or {}).get("known") or {}
    old_v = known.get(_sha256(cur), "unknown") if cur else None
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    log = load_json(os.path.join(bdir, "backups.json"), {"backups": []})
    if cur:
        keep = "vicerpf_mods-%s-%s.dll" % (_slug(old_v), ts)
        shutil.copy2(cur, os.path.join(bdir, keep))
        log["backups"].append({"file": keep, "version": old_v, "sha256": _sha256(cur), "when": now_iso(), "why": why})
        save_json(os.path.join(bdir, "backups.json"), log)
    target = cur or dll
    shutil.copy2(new_file, target + ".new")
    os.replace(target + ".new", target)
    _history("vicerpf_mods loader %s -> %s (%s; old one kept in %s)" % (old_v or "none", new_version, why, bdir))
    return old_v, target


def loader_update(progress=None):
    """Download the newest vicerpf_mods release and put it in place of the installed loader (game closed)."""
    if game_running():
        return {"ok": False, "msg": "Close the game first: the loader is read when it starts."}
    data = load_tracked()
    paths = data["paths"]
    m = _loader_entry(data)
    if not m:
        return {"ok": False, "msg": "The vicerpf_mods loader isn't on your list: watch github.com/%s first." % LOADER_REPO}
    try:
        _p(progress, "Looking up the newest vicerpf_mods release...")
        rels = [r for r in get_json("https://api.github.com/repos/%s/releases?per_page=8" % LOADER_REPO)
                if not r.get("draft") and not r.get("prerelease")]
        if not rels:
            return {"ok": False, "msg": "vicerpf_mods has no release on GitHub."}
        rel = rels[0]
        ver = rel["tag_name"].lstrip("vV")
        assets = {a["name"]: a for a in rel.get("assets") or []}
        a_dll, a_sum = assets.get(LOADER_DLL), assets.get(LOADER_DLL + ".sha256")
        if not a_dll or not a_sum:
            return {"ok": False, "msg": "Its %s release has no vicerpf_mods.dll with a .sha256 beside it: nothing changed." % rel["tag_name"]}
        if a_dll.get("size", 0) > LOADER_MAX:
            return {"ok": False, "msg": "Its vicerpf_mods.dll is unexpectedly big (%d bytes): nothing changed." % a_dll["size"]}
        dl = os.path.join(DATA, "downloads", "vicerpf-modloader-" + _slug(ver))
        os.makedirs(dl, exist_ok=True)
        f_dll, f_sum = os.path.join(dl, LOADER_DLL), os.path.join(dl, LOADER_DLL + ".sha256")
        _download(a_sum["browser_download_url"], f_sum, progress)
        want = (_read_text(f_sum) or "").split()[0].lower() if (_read_text(f_sum) or "").split() else ""
        if not (os.path.isfile(f_dll) and _sha256(f_dll) == want):
            _download(a_dll["browser_download_url"], f_dll, progress)
        got = _sha256(f_dll)
        digest = (a_dll.get("digest") or "").lower()
        if not re.match(r"^[0-9a-f]{64}$", want) or got != want or (digest and digest != "sha256:" + got):
            os.replace(f_dll, f_dll + ".bad")
            return {"ok": False, "msg": "The downloaded vicerpf_mods.dll doesn't match its release's SHA-256, so it wasn't used "
                                        "(kept as %s.bad)." % f_dll}
        with open(f_dll, "rb") as fh:
            if fh.read(2) != b"MZ":
                return {"ok": False, "msg": "The downloaded vicerpf_mods.dll isn't a Windows DLL: nothing changed."}
        try:
            import modscan
            modscan.KEY_SOURCE = lambda: (secret("virustotal_api_key"), secret("malwarebazaar_auth_key"))
            scan = modscan.scan(f_dll, None, progress=lambda s: _p(progress, s))
        except Exception as e:
            scan = {"verdict": "caution", "summary": "the safety check itself failed (%s)" % short_err(e)}
        if scan.get("verdict") == "danger":
            return {"ok": False, "msg": "The safety check flagged vicerpf_mods.dll %s: not installed. %s" % (ver, scan.get("summary", ""))}
        with FILE_LOCK:
            data = load_tracked()
            m = _loader_entry(data)
            known = m.setdefault("installed", {}).setdefault("known", {})
            known[got] = ver
            save_json(TRACKED, data)
        dll = in_folder(paths, "larp_mods", LOADER_DLL)
        cur = dll if dll and os.path.isfile(dll) else dll + OFF if dll and os.path.isfile(dll + OFF) else None
        if cur and _sha256(cur) == got:
            return {"ok": True, "msg": "You already have vicerpf_mods %s." % ver}
        if cur and is_bare(paths) and CNF.made_for(cur) and not CNF.made_for(f_dll):
            return {"ok": False, "msg": "Nothing changed: the vicerpf_mods.dll there is a build made for CNF, and release %s isn't." % ver}
        if game_running():
            return {"ok": False, "msg": "Close the game first: the loader is read when it starts."}
        old_v, target = _loader_swap(paths, f_dll, ver, "update from " + rel["html_url"])
    except Exception as e:
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    refresh_one(m["name"])
    return {"ok": True, "msg": "vicerpf_mods is now %s (was %s)%s. It takes effect next time the game starts. The old DLL is in "
                               "mod-backups\\vicerpf-loader: Undo puts it back." % (
                                   ver, old_v or "not installed", " and stays off" if target.endswith(OFF) else "")}


def loader_revert():
    """Put back the loader DLL the last update replaced (the current one is kept too)."""
    if game_running():
        return {"ok": False, "msg": "Close the game first."}
    paths = load_tracked()["paths"]
    b = _loader_backups(paths)
    if not b:
        return {"ok": False, "msg": "There's no earlier vicerpf_mods.dll in mod-backups\\vicerpf-loader."}
    path, ver = b[0]
    try:
        bdir = os.path.dirname(path)
        tmp = os.path.join(bdir, "restore-%s.tmp" % dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(path, tmp)
        log = load_json(os.path.join(bdir, "backups.json"), {"backups": []})
        # used up (kept as .restored); the DLL it replaces is kept as the newest backup, so a second Undo swaps back
        log["backups"] = [x for x in log["backups"] if x["file"] != os.path.basename(path)]
        save_json(os.path.join(bdir, "backups.json"), log)
        os.replace(path, path + ".restored")
        _loader_swap(paths, tmp, ver, "undo")
        os.remove(tmp)
    except Exception as e:
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    return {"ok": True, "msg": "vicerpf_mods %s is back. It takes effect next time the game starts." % ver}


# ---- Vice City Studio (github.com/DVS-code/Vice-City-Studio) and other vicerpf-managed mods
# VCS's Mod Manager runs its own vicerpf (`mod install`): packages in <mods>\vicerpf\packages\<name>, the installed set
# in <mods>\vicerpf\mods.json ({"mods": [vicerpf-mod.json manifests, load order], "deployed": [...], "built_for", ...}),
# and every installed mod merged into rebuilt archives in <mods>\rpf (a car means a rebuilt levels.rpf, ~76 GB). The
# loader serves <its own folder>\rpf, and Vodka loads vicerpf_mods.dll from LARP_MODS_DIR first (a second file of that
# name beside vodka.exe is skipped), so VCS's mods folder has to be the runner mods folder ({larp_mods}). One VCS mod
# can't be switched alone without a rebuild: Orion switches the whole rebuilt set (moves rpf\ out and back) and lists
# each VCS car in Custom cars so the one-pack-per-car check sees it.
VCS_NAME = "Vice City Studio mods"
VCS_MARK = "host open".encode("utf-16-le")   # only VCS's builds of vicerpf_mods.dll log this (VCS's RefreshLoader checks it too)
VCS_CAR = re.compile(r"/vehicles_[a-z0-9_]+\.rpf/([a-z0-9_]+?)(?:_hi|_mid|_lo)?\.zft$", re.I)


def vcs_mods(paths, folder=None):
    """[{name, version, author, hosts, files}] in the installed set of a mods folder (default: the runner mods folder)."""
    folder = folder or in_folder(paths, "larp_mods")
    st = load_json(os.path.join(folder, "vicerpf", "mods.json"), None) if folder else None
    out = []
    for m in (st or {}).get("mods") or []:
        if not isinstance(m, dict) or not m.get("name"):
            continue
        files = [str(f).replace("\\", "/") for f in m.get("files") or []]
        hosts = sorted({mm.group(1).lower() for f in files for mm in [VCS_CAR.search(f)] if mm})
        out.append({"name": str(m["name"]), "version": str(m.get("version") or ""), "author": str(m.get("author") or ""),
                    "hosts": hosts, "files": len(files), "levels": any(f.lower().startswith("levels.rpf/") for f in files)})
    return out


def vcs_active(paths):
    """Is the rebuilt set in the loader's rpf folder (switched on)?"""
    rpf = in_folder(paths, "larp_mods", "rpf")
    if not rpf or not os.path.isdir(rpf):
        return False
    mine = {_norm(p) for p in _storetex_mine(paths).values()}  # Orion's badge-texture stores aren't VCS's
    return any(f.lower().endswith((".rpf", ".ttpf")) and _norm(os.path.join(d, f)) not in mine for d, _, fs in os.walk(rpf) for f in fs)


def _vcs_hosts(paths):
    """{GTA car: VCS mod name} for the VCS cars the game gets now."""
    if not vcs_active(paths):
        return {}
    return {h: v["name"] for v in vcs_mods(paths) for h in v["hosts"]}


def vcs_check(paths):
    """Warnings about how VCS and the loader are set up on this PC ([] when fine)."""
    out = []
    dll = in_folder(paths, "larp_mods", LOADER_DLL)
    for p in (dll, dll + OFF) if dll else ():
        try:
            if os.path.isfile(p) and VCS_MARK in open(p, "rb").read():
                out.append("the vicerpf_mods.dll in the runner mods folder is Vice City Studio's build: it has no loose files, so "
                           "Two-Car Garages and the full-detail car packs don't load. Press Update loader to put the upstream one back "
                           "(it serves VCS's rebuilt archives too).")
        except OSError:
            pass
    beside = in_folder(paths, "runner", "mods")
    if beside and _norm(beside) != _norm(in_folder(paths, "larp_mods") or beside + "x"):
        if os.path.isfile(os.path.join(beside, "vicerpf", "mods.json")) or os.path.isdir(os.path.join(beside, "rpf")):
            out.append("Vice City Studio installed mods beside your launcher (%s), but the loader is loaded from %s, so the game never "
                       "gets them. In VCS's Settings pick Custom and the folder %s, then install them again." % (
                           beside, in_folder(paths, "larp_mods"), in_folder(paths, "larp_mods")))
        if os.path.isfile(os.path.join(beside, LOADER_DLL)):
            out.append("There's a second vicerpf_mods.dll beside your launcher; it loads the one in %s and skips that." % in_folder(paths, "larp_mods"))
    if vcs_active(paths) and any(v["levels"] for v in vcs_mods(paths)):
        packs = [m["name"] for m in load_tracked()["mods"] if _car_kind(m) == "car-pack" and mod_state(m, paths) == "on"]
        if packs:
            out.append("Untested mix: VCS rebuilt levels.rpf, and Vodka's car packs (%s%s) replace levels.rpf reads by offset, which "
                       "may not line up in the rebuilt copy. Full-detail packs (loose) don't have this problem." % (
                           ", ".join(packs[:3]), " and %d more" % (len(packs) - 3) if len(packs) > 3 else ""))
    return out


def vcs_sync(data):
    """Put the 'Vice City Studio mods' switch on the list once VCS (or vicerpf) has installed something here. Returns True
    when tracked.json changed."""
    paths = data["paths"]
    if any((m.get("installer") or {}).get("kind") == "vcs-set" for m in data["mods"]):
        return False
    if not vcs_mods(paths) and not vcs_active(paths):
        return False
    data["mods"].append({
        "name": VCS_NAME, "source": {}, "installed": {"type": "vcs_set"},
        "how_to_update": "Vice City Studio's Mod Manager installs and uninstalls these (each change rebuilds the archives). "
                         "This switch moves all of them out of the loader's rpf folder and back, at once.",
        "toggle": {"store": "{mod_backups}\\installed\\vcs-rpf", "dest": "{larp_mods}\\rpf", "whole": True,
                   "note": "All VCS mods at once (they're merged into the same rebuilt archives)."},
        "installer": {"kind": "vcs-set", "when": now_iso()}})
    return True


def _vcs_rows(data, rows):
    """Synthetic rows (Custom cars) and car details for each VCS mod that replaces a car."""
    paths = data["paths"]
    set_row = next((r for r in rows if r["name"] == VCS_NAME), None)
    state = set_row["state"] if set_row else ("on" if vcs_active(paths) else "off")
    titles = _host_titles(paths)
    out_rows, cars = [], {}
    for v in vcs_mods(paths):
        for h in v["hosts"]:
            n = "VCS: %s" % v["name"] + ("" if len(v["hosts"]) == 1 else " (%s)" % h)
            out_rows.append({"name": n, "page": None, "installed": v["version"] or "?", "latest": None, "title": "", "url": "",
                             "date": None, "notes": "", "status": "Vice City Studio", "cls": "watch",
                             "note": "Switch it in Vice City Studio's Mod Manager (or every VCS mod with '%s')." % VCS_NAME,
                             "how": "Made with Vice City Studio", "watch_only": False, "state": state,
                             "group": "on" if state == "on" else "off", "can_toggle": False, "changed": None,
                             "can_install": False, "can_uninstall": False, "car_pack": True, "car_kind": "vcs",
                             "loader": False, "can_revert": False, "folder": None})
            cars[n] = {"real": v["name"], "short": v["name"].split()[0] if v["name"].split() else v["name"], "host": h,
                       "host_title": titles.get(h, h.capitalize()), "version": v["version"], "origin": "Vice City Studio",
                       "staged": None, "renders": None, "dir": None, "source": "VCS mod", "about": v["author"] and "by " + v["author"],
                       "kind": "vcs", "detail": "VCS (rebuilt archives)", "shares": [], "fixes": [], "open": 0}
    return out_rows, cars


DGTEX_PLUGIN = "vise-textures.asi"   # VISE's runtime texture swapper: reads {runner}\mods\textures\**\*.dgtex


def _dgtex_target(path):
    """(store, texture) a VISE .dgtex override names in its header, e.g. ("data/ttdb/props/ttdb_props_3_3.ttpf",
    "3969bfefcccedd9f"), or None when it isn't one."""
    with open(path, "rb") as f:
        head = f.read(4096)
    m = re.search(rb"data[\\/]ttdb[\\/][A-Za-z0-9_\\/]+\.ttpf", head)
    if head[:4] != b"DGTX" or len(head) < 24 or not m:
        return None
    return m.group(0).decode().replace("\\", "/").lower(), "%016x" % struct.unpack_from("<Q", head, 16)[0]


def _dgtex_check(root, files, data):
    """A runner package with .dgtex texture overrides: (why it can't go in, or None; notes). It can't go in when it
    changes a texture another installed .dgtex mod changes, or a store Orion rebuilds for the car badges (the loader
    serves Orion's rebuilt copy of that store, VISE patches the game's own: they'd fight over it)."""
    mine = {f.lower(): f for f in files if f.lower().startswith("mods/textures/") and f.lower().endswith(".dgtex")}
    if not mine:
        return None, []
    paths = data["paths"]
    runner = in_folder(paths, "runner")
    targets = {}
    for low, f in mine.items():
        t = _dgtex_target(os.path.join(root, *f.split("/")))
        if not t:
            return "%s isn't a texture file VISE can read (.dgtex)." % f, []
        targets.setdefault(t, f)
    # the same texture changed by a .dgtex already there (this mod's own files, on an update, don't count)
    tex_dir = in_folder(paths, "runner", "mods", "textures")
    for dirpath, _, names in os.walk(tex_dir) if runner and os.path.isdir(tex_dir) else []:
        for n in names:
            p = os.path.join(dirpath, n)
            rel = "mods/textures/" + os.path.relpath(p, tex_dir).replace(os.sep, "/").lower()
            if not n.lower().endswith((".dgtex", ".dgtex" + OFF)) or rel.replace(OFF, "") in mine:
                continue
            try:
                t = _dgtex_target(p)
            except OSError:
                continue
            if t in targets:
                return "It clashes with another texture mod: %s changes the same texture as %s, which is already in %s. Nothing was changed: switch that mod off first." % (targets[t].rsplit("/", 1)[-1], n, os.path.dirname(p)), []
    # the badge stores
    owned = (load_json(STORETEX_OWNED, None) or {}).get("stores") or {}
    badge = {s: sorted({x["pack"] for x in items}) for s, items in _storetex_wanted(data).items()}
    for s, rec in owned.items():
        badge.setdefault(s, rec.get("packs") or ["an earlier badge rebuild"])
    hit = sorted({s for s, _ in targets} & set(badge))
    allowed = hit and set(hit) <= set(load_settings().get("dgtex_badge_ok") or [])
    if hit and allowed:
        badge_note = "Shares %s with your car badges (you chose to test it): if those signs or the badges look wrong in game, take those textures out of the mod." % (
            " and ".join(s.rsplit("/", 1)[-1] for s in hit))
    if hit and not allowed:
        which = [f.rsplit("/", 1)[-1] for (s, _), f in sorted(targets.items()) if s in hit]
        return "It clashes with your car badges: %d of its textures (%s) change %s, which Orion rebuilds for the badges of %s. VISE patches the game's own " \
               "copy of a store while the vicerpf_mods loader serves Orion's rebuilt one, so they could fight over it. Nothing " \
               "was changed (it can go in without those textures, or with the badge packs off)." % (
                   len(which), ", ".join(which), " and ".join(s.rsplit("/", 1)[-1] for s in hit),
                   ", ".join(sorted({p for s in hit for p in badge[s]}))), []
    notes = ["%d texture override%s for VISE's %s (%s): nothing in the game's files changes." % (
        len(targets), "" if len(targets) == 1 else "s", DGTEX_PLUGIN, ", ".join(sorted({s.rsplit("/", 1)[-1] for s, _ in targets})))]
    if hit:
        notes.append(badge_note)
    if not os.path.isfile(os.path.join(runner, "plugins", DGTEX_PLUGIN)):
        parked = os.path.isfile(os.path.join(runner, "plugins", ".disabled", DGTEX_PLUGIN))
        notes.append("They only show once %s is on: it's %s. Move it into plugins to switch it on." % (
            DGTEX_PLUGIN, "parked in plugins\\.disabled" if parked else "not in the runner's plugins folder (it comes with VISE 0.9.5+)"))
    if not (os.path.isdir(os.path.join(runner, "data", "ttdb"))
            or os.path.isdir(os.path.join(os.path.dirname(runner), "game", "data", "ttdb"))):
        notes.append("%s looks for the game's data\\ttdb beside the runner and finds none here, so it stays in standby until "
                     "there's a link to it (its own installer makes runner\\data\\ttdb a junction to the game's; Orion doesn't)." % DGTEX_PLUGIN)
    return None, notes


S21_PAGE = GTA6FR + "/en/s21s-carloader/"


def _s21car_check(root, files, main, data):
    """An add-on car for s21's CarLoader (<name>.dll switch + <name>\\s21car.json, maybe carloader\\<host>.ctex textures
    for Czft's carloader.dll): (kind label, kind note, notes), or None when it isn't one."""
    stem = os.path.splitext(main)[0].lower()
    low = {f.lower() for f in files}
    if stem + "/s21car.json" not in low:
        return None
    paths = data["paths"]
    mods = in_folder(paths, "larp_mods")
    have = lambda n: os.path.exists(os.path.join(mods, n)) or os.path.exists(os.path.join(mods, n + OFF))
    notes = ["An add-on car: s21's CarLoader adds it as a new car (no car is replaced). Spawn it with a trainer (Menyoo); "
             "it isn't in traffic or shops."]
    if not have("s21carloader.dll"):
        notes.append("It won't load: s21's CarLoader isn't in %s (s21carloader.dll and its s21carloader folder, with game= in "
                     "s21carloader.ini set to your game folder). Get it from %s." % (mods, S21_PAGE))
    ctex = sorted(f for f in files if f.lower().startswith("carloader/") and f.lower().endswith(".ctex"))
    if ctex and not have("carloader.dll"):
        notes.append("Its textures (%s) need Czft's carloader.dll in the mods folder, which isn't there." % ", ".join(ctex))
    for f in ctex:
        host = os.path.splitext(f.rsplit("/", 1)[-1])[0].lower()
        packs = [m["name"] for m in data["mods"] if (m.get("car") or m.get("toggle")) and _car_kind(m) in ("car-pack", "car-stream")
                 and _car_host(m, paths) == host and mod_state(m, paths) == "on"]
        if packs:
            notes.append("It borrows the %s's textures slot (%s), and %s replaces the %s: check both cars in game." % (
                host, f, ", ".join(packs), host))
    return ("Add-on car (s21's CarLoader)",
            "An add-on car: sell it in game and save before switching it off, or that save loads to a black screen.", notes)


def _vise_package(root):
    """The mods.json VISE's own packages carry at their top (name, version and files of the mod), or {}."""
    d = load_json(os.path.join(root, "mods.json"), None)
    return d if isinstance(d, dict) and str(d.get("schema", "")).startswith("vise.mod_package") else {}


def _package_id(root):
    """A VISE package by itself: the id in its vise.mod.json. VISE finds it only in packages\\<id>. "" when it isn't one, None when VISE wouldn't
    take that id (its rule: core/include/vise/mod_package.hpp)."""
    try:
        with open(os.path.join(root, "vise.mod.json"), encoding="utf-8-sig") as f:
            pid = str(json.load(f)["id"])
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, KeyError, TypeError):
        return None
    good = r"(?ai)(?!(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)|(lib|examples)$)(?!.*\.\.)[a-z0-9]([a-z0-9._-]{0,62}[a-z0-9_-])?"
    return pid if re.fullmatch(good, pid) else None


def _plan(src, out, source, data, to_vise=None):
    """Work out what an unpacked mod is and where its files go. Returns the plan, or ok False with why not. to_vise: in CNF, whether a mod made for
    ViceHook goes into the plugins folder; None: where it starts right now."""
    paths = data["paths"]
    root = _package_root(out)
    files, skipped = _list(root)
    if not files:
        return {"ok": False, "msg": "There's nothing in it to install."}
    pack = _package_id(root)
    if pack:   # all of it belongs to the mod
        files, skipped = sorted(files + skipped), []
    low = [f.lower() for f in files]
    base = {f.rsplit("/", 1)[-1] for f in low}
    bare, known, home = is_bare(paths), base & set(SPECIAL), main_home(paths)   # (known: a part of VISE and so on, named further down)
    at_now = lambda f: os.path.join(root, *f.split("/"))

    def no(why):   # in CNF with what is known about the mod there: for one that has to be put in by hand, how
        return {"ok": False, "msg": " ".join([why] + (CNF.warn(home, _name_version(src)[0], files, "", at_now, repo_page(source or {})) if bare else []))}
    part = CNF.package(files, at_now, bare and not known, cnf_home(paths) if "avrt.dll" in base else "")
    if part or no_loader(paths):
        return no(part) if part else {"ok": False, "msg": "Not installed: " + no_loader(paths)}
    if pack is None:
        return no("It's a VISE package, but VISE wouldn't start it: its vise.mod.json has no id that VISE takes. Look for a newer release of the mod.")
    mans = [f for f in files + skipped if f.lower().rsplit("/", 1)[-1] == "patches.txt"]
    streams = [f for f in files + skipped if f.lower().rsplit("/", 1)[-1] == STREAM_MANIFEST]
    if streams:  # a full-detail car pack: carstream.json + stream\ files for the vicerpf_mods loader
        if len(streams) > 1 or mans:
            return {"ok": False, "msg": "It has %s, so Orion can't tell which car pack it is." % (
                "more than one carstream.json" if len(streams) > 1 else "both a carstream.json and a patches.txt")}
        return _plan_car_stream(src, out, root, sorted(files + skipped), streams[0], source, data)
    if len(mans) == 1:  # a top-level patches.txt counts as a read-me in _list: a car pack needs it (and keeps its README)
        return _plan_car_pack(src, out, root, sorted(files + skipped), mans[0], source, data)
    for b, who in SPECIAL.items():
        if b in base:
            if bare and who == "Kerosene":
                return {"ok": False, "msg": "%s %s" % ("This is Kerosene." if "kerosene.asi" in base else "It brings ViceHook along.", CNF.KEROSENE_BY)}
            return no("This is part of %s, which updates its own way: %s%s" % (who, _how(data, who), CNF.VISE_BY if bare and who == "VISE" else ""))
    linux = [f for f in files if "/" in f and f.split("/")[0].lower() == "linux"]   # the same mod for Linux, in the same zip
    if linux and len(linux) < len(files):
        files, skipped = [f for f in files if f not in linux], skipped + linux
        low = [f.lower() for f in files]
        base = {f.rsplit("/", 1)[-1] for f in low}
    runs = [f for f in files if f.lower().endswith(RUNS)]
    helpers = _own_helpers(runs, data) if runs else set()
    brought = _packed_helpers(files, runs) - helpers
    helpers |= brought
    runs = [f for f in runs if _in_bin(f) not in helpers]
    vise_set, left_notes = {}, []
    if runs:
        vise_set = _simple_installer(root, runs)
        if vise_set is None:   # an installer, or a script that does more than copy: only the plain mod files, without it
            why, left_notes = _without_installer(root, files, skipped, runs, _read_text(in_folder(paths, "runner", "vise.ini")), " (follow its read-me).")
            if why:
                return no(why)
            vise_set = {}
        links = not left_notes and any(re.search(r"(?i)-itemtype\s+['\"]?(junction|symboliclink|hardlink)|\bmklink\b", _read_text(os.path.join(root, *r.split("/"))) or "")
                    for r in runs)   # (only scripts get here)
        # only a copy-the-files script (plus a vise.ini switch or two): its files go in here and the script is never run
        files = [f for f in files if f not in runs]
        skipped += runs
        low = [f.lower() for f in files]
        base = {f.rsplit("/", 1)[-1] for f in low}
        if not files:
            return {"ok": False, "msg": "There's nothing in it to install besides its script."}
    if any(f.rsplit("/", 1)[-1] in SOURCE_FILES or f.endswith(SOURCE_EXT) for f in low):
        return {"ok": False, "msg": "That's the mod's source code, not a ready-to-use release. Look for a release download on its page."}
    if any(f.endswith(ARCHIVE_MOD) for f in low):
        return {"ok": False, "msg": "It's a game-archive mod (vicerpf). Those need a hand install (follow its read-me)."}
    top_dirs = {f.split("/")[0].lower() for f in files if "/" in f}
    top_files = [f for f in files if "/" not in f]
    dlls, asis = ([f for f in files if f.lower().endswith(x)] for x in (".dll", ".asi"))
    hooked = bare and not dlls and not {f.removeprefix("mods/").split("/")[0] for f in low} & CNF.VISE_READS and [at_now(f) for f in asis]
    second, to_vise = to_vise is not None, bool(hooked) and (CNF.led_to_vise(home, hooked) if to_vise is None else to_vise)
    if top_dirs == {"mods"} and not top_files and (dlls and not asis or to_vise or second):
        root = os.path.join(root, "mods")  # a Vodka mod packed in a mods\ folder, or in CNF one that belongs into the plugins folder
        files, more = _list(root)
        skipped += ["mods/" + s for s in more]
        top_dirs, top_files = {f.split("/")[0].lower() for f in files if "/" in f}, [f for f in files if "/" not in f]
    if top_dirs == {"bin"} and not top_files and {f.split("/")[1].lower() for f in files if f.count("/") >= 2} <= set(RUNNER_DIRS) \
            and not any(f.count("/") == 1 for f in files):
        root = os.path.join(root, "bin")  # a release laid out as the runner folder (bin\mods\..., bin\plugins\...), as VISE's own
        files, more = _list(root)
        skipped += ["bin/" + s for s in more]
        top_dirs, top_files = {f.split("/")[0].lower() for f in files if "/" in f}, [f for f in files if "/" not in f]
    again = [f for f in files if f.lower().endswith(RUNS) and _in_bin(f) not in helpers]   # stepping into mods\ or bin\ listed the files again
    if again:
        files, top_files = [f for f in files if f not in again], [f for f in top_files if f not in again]
        top_dirs = {f.split("/")[0].lower() for f in files if "/" in f}
    card = _vise_package(root)
    if card:   # it only describes the package
        files, top_files = [f for f in files if f != "mods.json"], [f for f in top_files if f != "mods.json"]
        skipped.append("mods.json")
        papers = {d for d in top_dirs - set(RUNNER_DIRS)
                  if all(re.search(r"(?i)\.(txt|md|pdf|html?)$", f) for f in files if f.lower().startswith(d + "/"))}
        skipped += [f for f in files if f.split("/")[0].lower() in papers and "/" in f]   # its licenses\ or docs\ folder
        files, top_dirs = [f for f in files if f not in skipped], top_dirs - papers
    of = lambda ext: sorted(f for f in top_files if f.lower().endswith(ext))
    luau, asi, dll = of(".luau"), of(".asi"), of(".dll")
    if pack:
        kind, main = "runner", "vise.mod.json"
    elif top_dirs and top_dirs <= set(RUNNER_DIRS) and not top_files:
        kind = "runner"   # (a package is known by its vise.mod.json, however the next release is packed)
        main = next((f for x in ("/vise.mod.json", ".asi", LOOSE) for f in files if f.lower().endswith(x)), files[0])
    elif luau and not asi and not dll:
        kind, main = "vise-script", luau[0]
    elif asi and not luau:
        vise = [b"vise_plugin_init\x00" in open(os.path.join(root, f), "rb").read() for f in asi]
        if any(vise) and not all(vise):
            return {"ok": False, "msg": "It has both VISE and ViceHook plugins in it, so it needs a hand install (follow its read-me)."}
        kind, main = ("vise-plugin" if all(vise) else "hook-by-vise" if to_vise else "vicehook"), asi[0]
    elif dll and not asi and not luau:
        kind, main = "vodka-dll", dll[0]
    else:
        return no("Couldn't tell where this one goes (no single .asi, .dll or .luau at its top level): install it by hand (follow its read-me).")
    label, dest_key, kind_note = KINDS[kind] if not pack else ("VISE package, into packages\\" + pack, "{runner}", "Needs VISE on.")
    dest = expand(dest_key, paths)
    if unresolved(dest):
        return {"ok": False, "msg": need_folder(unresolved(dest))}
    extra = []   # what this kind of package needs to work, for the preview
    if kind == "runner":
        why, extra = _dgtex_check(root, files, data)
        if why:
            return {"ok": False, "msg": why}
    elif kind == "vodka-dll":
        s21 = _s21car_check(root, files, main, data)
        if s21:
            label, kind_note, extra = s21
        elif any(is_viper(os.path.join(root, f)) for f in dll):
            label, kind_note = "VIper mod (.dll)", VIPER_NOTE
            extra = {"here": [], "own": [VIPER_ELSEWHERE]}.get(viper_at(paths), [VIPER_NOTE + " Without VIper it does nothing in the game."])
    name, version = _name_version(src)
    name, version = str(card.get("name") or name)[:60], str(card.get("version") or version or "")[:30] or None
    if not version:
        p = os.path.join(root, main)
        version = file_version(p) if p.lower().endswith((".dll", ".asi")) else None
        if not version and p.lower().endswith(".luau"):
            with open(p, encoding="utf-8", errors="replace") as f:
                version = pick(r'(?m)^local\s+VERSION\s*=\s*"([^"]+)"', f.read(4000))
    guess = not version
    if guess and os.path.isfile(src):  # no version anywhere: the download's date stands in for one
        version = dt.datetime.fromtimestamp(os.path.getmtime(src)).strftime("%Y-%m-%d")
    source = source or _finder_source(name)
    # is it a mod that's already on the list?
    prefix = "packages/%s/" % pack if pack else ""
    main_dest = _norm(placer(dest_key, paths)(prefix + main))
    target = None
    for m in data["mods"]:
        spec = m.get("installed", {})
        if ((_src_key(source) and _src_key(source) in {_src_key(x) for x in mod_sources(m)})
                or (spec.get("path") and _norm(expand(spec["path"], paths)) == main_dest)
                or (len(_alnum(name)) >= 4 and _alnum(m["name"]).startswith(_alnum(name)))):
            target = m
            break
    notes, action = [], "install"
    if target:
        t = target.get("toggle") or {}
        watch = target.get("installed", {}).get("type", "none") == "none" and not t
        if watch:
            action = "watch"  # on the list as watch-only: it becomes an installed mod
            name, source = target["name"], target.get("source") or source
        elif t.get("store"):
            lies = {os.path.basename(os.path.dirname(f)).lower() for f in _places(target, paths) if f.lower().endswith(".asi")}
            if hooked and not second and lies in ({"mods"}, {"plugins"}) and lies != {"plugins" if to_vise else "mods"} and all(CNF._for_hook(f) for f in hooked):
                return _plan(src, out, source, data, lies == {"plugins"})   # (an update goes where the mod is: ViceHook may have come or gone since)
            tdest = expand(t["dest"], paths)
            inside = dest_key.lower().startswith(t["dest"].lower() + "\\")   # (by name first: a launcher may keep the inner folder elsewhere)
            if inside:
                prefix = dest_key[len(t["dest"]) + 1:].replace("\\", "/") + "/"
                dest, dest_key = tdest, t["dest"]
            elif _norm(tdest) == _norm(dest):   # the same folder by another name ({larp_mods} and {runner}\mods are one in Tequila)
                dest_key = t["dest"]
            else:
                if not _norm(dest).startswith(_norm(tdest) + os.sep):
                    return {"ok": False, "msg": "%s is already installed in a different folder (%s), so this needs a hand update." % (target["name"], tdest)}
                # the old copy came packed in a folder (mods\ ...) and this one has its files loose: same place, one level down
                prefix = os.path.relpath(dest, tdest).replace(os.sep, "/") + "/"
                dest, dest_key = tdest, t["dest"]
            state = mod_state(target, paths)
            if bare and state not in ("on", "off") and disabled_files(target, paths, True):
                return {"ok": False, "msg": "%s was switched off by cnf-loader's own manager. Switch it on first, then update it." % target["name"]}
            if state not in ("on", "off"):
                return {"ok": False, "msg": "%s's files look %s right now (some on, some off, or gone): sort that out by hand first." % (target["name"], state)}
            action, name, source = "update", target["name"], target.get("source") or source
            had = installed_version(target.get("installed", {}), paths)[0] or target.get("installed", {}).get("version")
            if had and version and nums(had) == nums(version):
                notes.append("You already have %s %s: this puts a fresh copy in. The old files are kept in mod-backups." % (name, had))
            else:
                notes.append("Updates %s%s to %s. The old version is kept in mod-backups." % (name, " from " + had if had else "", version or "this version"))
            if state == "off":
                notes.append("It's turned off, so it stays off: switch it on when you want it.")
        else:
            return {"ok": False, "msg": "%s is already installed another way. %s" % (target["name"], target.get("how_to_update", ""))}
    # files that are already there (and aren't this mod's own)
    own = set()
    if action == "update":
        t = target["toggle"]
        man = load_json(_manifest_path(target["name"]), None)
        own = {_norm(r) for r in (man["files"] if man else _store_files(expand(t["store"], paths)))}
    at = placer(dest_key, paths)
    clash = [prefix + f for f in files if _norm((prefix + f).replace("/", os.sep)) not in own
             and (os.path.exists(at(prefix + f)) or os.path.exists(at(prefix + f) + OFF))]
    if clash:
        return {"ok": False, "msg": "It would replace %d file%s already in %s, like %s. Nothing was changed: install it by hand if that's what you want." % (
            len(clash), "" if len(clash) == 1 else "s", dest, clash[0])}
    if action == "update":
        keys = _ini_keys_for(target, root, files, prefix, paths)
        if keys:
            notes.append("Your settings in %s carry over." % ", ".join(sorted(keys)))
    if kind in ("vise-script", "vise-plugin", "hook-by-vise") or any((prefix + f).lower().startswith(("plugins/", "scripts/", "packages/")) for f in files):
        loader = in_folder(paths, "runner", "mods", "vise-loader.dll")
        luau_on = os.path.exists(in_folder(paths, "runner", "plugins", "vise-luau.asi"))
        if not os.path.exists(loader):
            notes.append("VISE is off or missing, so this won't load until VISE is on.")
        elif any(f.lower().endswith(".luau") for f in files) and not luau_on:
            notes.append("VISE's Luau plugin (vise-luau.asi) is parked, so scripts won't run until it's back in plugins.")
    if brought:
        notes.append("It brings a program of its own, which goes in with it: %s. Orion doesn't run it, but the mod can. Only go on "
                     "if you trust the mod." % ", ".join(sorted(f.rsplit("/", 1)[-1] for f in files if _in_bin(f) in brought)))
    notes += left_notes
    if runs and not left_notes:
        notes.append("Its install script (%s) isn't run: it copies these files%s, which this does instead%s." % (
            ", ".join(r.rsplit("/", 1)[-1] for r in runs),
            " and sets " + ", ".join("%s = %s" % kv for kv in sorted(vise_set.items())) + " in vise.ini" if vise_set else "",
            " (it also makes a folder link, which this doesn't)" if links else ""))
        have = _ini_read(_read_text(in_folder(paths, "runner", "vise.ini")) or "")
        todo = {k: v for k, v in vise_set.items() if have.get(("vise", k)) != v}
        if todo:
            notes.append("vise.ini will get %s (a copy of the old one is kept)." % ", ".join("%s = %s" % kv for kv in sorted(todo.items())))
    notes += extra
    g_notes, hold = loader_guard(root, files, data, target["name"] if target else None)  # loaders that switch others off
    notes += g_notes
    if bare:
        notes += CNF.warn(home, name, files, version, at_now, repo_page(source or {}))
        put = {at(prefix + f): at_now(f) for f in files}
        notes += CNF.left_out(home, put, put.get)
        notes += [x for x in [CNF.empty_cache(files).strip()] if x]
    if skipped:
        notes.append("Left out: %s%s." % (", ".join(skipped[:6]), " and %d more" % (len(skipped) - 6) if len(skipped) > 6 else ""))
    return {"ok": True, "name": name, "version": version, "kind": kind, "hold": hold, "kind_label": label, "dest_key": dest_key,
            "dest": dest, "root": os.path.relpath(root, os.path.dirname(out)), "files": files, "skipped": skipped,
            "prefix": prefix, "version_guess": guess, "vise_set": vise_set, "main": main, "action": action, "target": target["name"] if target else None, "source": source,
            "notes": notes, "kind_note": kind_note, "file": os.path.basename(src), "page": repo_page(source or {})}


def _clean_installs(hours=24):
    if not os.path.isdir(INSTALLS):
        return
    for e in os.scandir(INSTALLS):
        try:
            if e.is_dir() and time.time() - e.stat().st_mtime > hours * 3600:
                shutil.rmtree(e.path, ignore_errors=True)
        except OSError:
            pass


def _same_as_installed(data):
    """For the safety check of an update: is this unpacked file byte for byte one that an installed mod already has?"""
    have = {}
    for m in data["mods"]:
        t = m.get("toggle") or {}
        if t.get("store"):
            man, store = load_json(_manifest_path(m["name"]), None), expand(t["store"], data["paths"])
            at = placer(t.get("dest", ""), data["paths"]) if man else (lambda r, store=store: os.path.join(store, r))
            for r in (man["files"] if man else _store_files(store)):
                have.setdefault(_in_bin(r), []).append(at(r))

    def same(rel, p):
        for q in have.get(_in_bin(rel), []):
            try:
                if os.path.getsize(p) == os.path.getsize(q) and filecmp.cmp(p, q, shallow=False):
                    return True
            except OSError:
                pass
        return False
    return same


def install_inspect(path, source=None, progress=None):
    """Unpack a mod into a staging folder, check it is safe (modscan), and say what would be installed where.
    Changes nothing in the game."""
    path = (path or "").strip().strip('"')
    if not os.path.isfile(path):
        return {"ok": False, "msg": "File not found: " + path}
    need = no_loader(load_tracked()["paths"])
    if need and not re.match(r"(?i)avrt|cnf", os.path.basename(path)):   # (a loader itself is looked at, to say where it goes)
        return {"ok": False, "msg": "Not installed: " + need}
    _clean_installs()
    sid = "%s-%s" % (dt.datetime.now().strftime("%Y%m%d-%H%M%S"), _slug(os.path.splitext(os.path.basename(path))[0])[:40])
    work = os.path.join(INSTALLS, sid)
    scan = None
    try:
        _p(progress, "Unpacking...")
        _unpack(path, os.path.join(work, "files"))
        try:
            import modscan
            modscan.KEY_SOURCE = lambda: (secret("virustotal_api_key"), secret("malwarebazaar_auth_key"))
            scan = modscan.scan(path, None if os.path.splitext(path)[1].lower() in LOOSE else os.path.join(work, "files"),
                                progress=lambda m: _p(progress, m), same=_same_as_installed(load_tracked()))
        except Exception as e:
            scan = {"verdict": "caution", "summary": "The safety check itself failed (%s), so this file is unchecked." % short_err(e),
                    "findings": [], "defender": "error"}
        plan = _plan(path, os.path.join(work, "files"), source, load_tracked())
    except Exception as e:
        plan = {"ok": False, "msg": "Can't install %s: %s" % (os.path.basename(path), short_err(e))}
    plan["scan"] = scan
    if not plan["ok"]:
        shutil.rmtree(work, ignore_errors=True)
        return plan
    plan["id"], plan["src_path"] = sid, path
    save_json(os.path.join(work, "plan.json"), plan)
    return plan


def _copy_in(root, files, store, prefix=""):
    for f in files:
        b = os.path.join(store, *(prefix + f).split("/"))
        os.makedirs(os.path.dirname(b), exist_ok=True)
        shutil.copy2(os.path.join(root, *f.split("/")), b)


def install_apply(sid, name=None, force=False):
    """Install (or update) the mod staged by install_inspect. A mod the safety check called dangerous needs force."""
    if closed():
        return {"ok": False, "msg": closed()}
    work = os.path.join(INSTALLS, os.path.basename(sid or ""))
    plan = load_json(os.path.join(work, "plan.json"), None)
    if not plan:
        return {"ok": False, "msg": "That install has expired: pick the file again."}
    if (plan.get("scan") or {}).get("verdict") == "danger" and not force:
        return {"ok": False, "msg": "The safety check flagged this mod as dangerous, so it wasn't installed."}
    with FILE_LOCK:
        data = load_tracked()
        # look again: something may have changed since the plan was made
        fresh = _plan(plan["file"], os.path.join(work, "files"), plan["source"], data)
        if not fresh["ok"]:
            return fresh
        if fresh.get("hold") and not force:
            return {"ok": False, "hold": fresh["hold"], "msg": "Not installed: " + fresh["hold"]}
        fp0, kept0 = read_patch_fingerprint(data["paths"])[0], dstorage_status(data["paths"])["older_kept"]
        plan = dict(plan, **{k: fresh[k] for k in ("action", "target", "name", "notes", "files", "root", "prefix", "dest", "dest_key", "kind_label", "kind_note")
                             + ("car", "start_off", "store_textures") if k in fresh})
        paths = data["paths"]
        root = os.path.join(work, plan["root"])
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        main_key = plan["dest_key"] + "\\" + (plan.get("prefix", "") + plan["main"]).replace("/", "\\")
        installer = {"file": plan["file"], "kind": plan["kind"], "version": plan["version"], "when": now_iso()}
        padded = []
        if fresh.get("kind") == "car-stream" and fresh.get("zft_pad"):  # crash guard: whole 64 KB virtual blocks
            pb = os.path.join(expand(ZFT_PAD_KEY, paths), "%s-%s" % (_slug(os.path.basename(fresh["dest"])), ts))
            for f in fresh["zft_pad"]:
                pr = zft_pad(os.path.join(root, *f.split("/")), pb)
                if not pr["ok"]:
                    return {"ok": False, "msg": "Nothing was installed: %s" % pr["msg"]}
                if pr.get("padded"):
                    padded.append(pr["msg"])
            if padded:
                _history("Crash guard: padded %d streamed model(s) of %s to whole 64 KB virtual blocks before installing "
                         "(originals in %s): %s" % (len(padded), plan["file"], pb, " ".join(padded)))
        if plan["action"] == "update":
            r = _apply_update(data, plan, root, ts, main_key, installer)
        else:
            r = _apply_new(data, plan, root, ts, main_key, installer, (name or "").strip())
        if r["ok"] and fresh.get("vise_set"):
            try:
                done = _vise_ini_apply(fresh["vise_set"], paths, ts)
                if done:
                    r["msg"] += " Set %s in vise.ini." % ", ".join(done)
                    _history("vise.ini: " + ", ".join(done) + " (for %s)" % r.get("name"))
            except Exception as e:
                r["msg"] += " Couldn't set vise.ini (%s): set it by hand." % short_err(e)
        if r["ok"] and read_patch_fingerprint(paths)[0] != fp0:
            r["msg"] += dstorage_sync(paths, why="installed " + str(r.get("name") or plan["name"]))
        if r["ok"] and padded:
            r["msg"] += " Crash guard: padded %d model file%s to whole 64 KB blocks (originals in mod-backups\\zft-pad)." % (
                len(padded), "" if len(padded) == 1 else "s")
        if r["ok"] and "moved aside" not in r["msg"] and dstorage_status(paths)["older_kept"] != kept0:   # switching it on did it
            r["msg"] += " Vodka's file cache was moved aside because the read-patch mods changed, so the first load takes longer."
        if r["ok"] and is_bare(paths):
            r["msg"] += CNF.empty_cache(plan["files"])
    if r["ok"]:
        shutil.rmtree(work, ignore_errors=True)
    return r


def _apply_new(data, plan, root, ts, main_key, installer, name):
    paths = data["paths"]
    name = plan["name"] if plan["action"] == "watch" else (name or plan["name"])
    taken = {m["name"] for m in data["mods"] if not (plan["action"] == "watch" and m["name"] == plan["target"])}
    while name in taken:
        name += " (2)"
    store_key = "{mod_backups}\\installed\\" + _slug(name)
    if os.path.exists(expand(store_key, paths)):
        store_key += "-" + ts
    store = expand(store_key, paths)
    src = plan["source"] or {}
    old = next((m for m in data["mods"] if plan["action"] == "watch" and m["name"] == plan["target"]), None)
    extra = []   # the same mod on other sites: kept from the watched entry, the download's choice, the New mods search
    for x in list((old or {}).get("extra_sources") or []) + list(plan.get("extra_sources") or []) + (sibling_sources(src) if src else []):
        if site_key(x) and site_key(x) != site_key(src) and site_key(x) not in {site_key(y) for y in extra}:
            extra.append(x)
    entry = {"name": name, "source": src,
             "installed": {"type": "file_exists", "path": main_key, "version": plan["version"] or "?"},
             "how_to_update": "Press Download & install here, or install the new zip with Install a mod." if src
                              else "Install the new zip with Install a mod.",
             "toggle": {"store": store_key, "dest": plan["dest_key"]}, "installer": installer}
    if extra:
        entry["extra_sources"] = extra
    if plan["kind_note"]:
        entry["toggle"]["note"] = plan["kind_note"]
    if plan.get("car"):  # a full-detail car pack: what it is, for Custom cars and the one-pack-per-car check
        entry["car"] = plan["car"]
    tex = plan.get("store_textures") or []  # badge pictures: kept apart (not loose files), the rebuild reads them
    tex_files = {e["file"] for e in tex}
    files = [f for f in plan["files"] if f not in tex_files]
    tdir = None
    if tex:
        tkey = STORETEX_KEY + "\\" + _slug(name)
        if os.path.exists(expand(tkey, paths)):
            tkey += "-" + ts
        tdir = expand(tkey, paths)
        entry["store_textures"] = {"dir": tkey, "list": [{k: e[k] for k in ("store", "texture", "sha1")} for e in tex]}
    before = json.loads(json.dumps(data))
    try:
        _copy_in(root, files, store, plan.get("prefix", ""))
        if tex:
            _storetex_copy(root, tex, tdir)
        _save_ini_originals(name, root, files, plan.get("prefix", ""))
    except Exception as e:
        shutil.rmtree(store, ignore_errors=True)
        if tdir:
            shutil.rmtree(tdir, ignore_errors=True)
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    i = next((k for k, m in enumerate(data["mods"]) if plan["action"] == "watch" and m["name"] == plan["target"]), None)
    if i is None:
        data["mods"].append(entry)
    else:
        data["mods"][i] = entry
    save_json(TRACKED, data)
    if plan.get("start_off"):  # another pack has this car right now: it stays in mod-backups (off) until picked
        _history("%s %s installed from %s (%d files, kept in %s), left off" % (name, plan["version"] or "", plan["file"], len(plan["files"]), store))
        return {"ok": True, "name": name, "msg": "Installed %s%s, switched off: another car pack replaces the same car now. "
                                                  "Pick it in Custom cars." % (name, " " + plan["version"] if plan["version"] else "")}
    r = mod_set(name, True)
    if not r["ok"]:
        save_json(TRACKED, before)
        shutil.rmtree(store, ignore_errors=True)
        if tdir:
            shutil.rmtree(tdir, ignore_errors=True)
        return {"ok": False, "msg": r["msg"]}
    _history("%s %s installed from %s (%d files, kept in %s)" % (name, plan["version"] or "", plan["file"], len(plan["files"]), store))
    return {"ok": True, "name": name, "msg": "Installed %s%s. It takes effect next time the game starts.%s" % (
        name, " " + plan["version"] if plan["version"] else "", " " + plan["kind_note"] if plan["kind_note"] else "")}


def _apply_update(data, plan, root, ts, main_key, installer):
    paths = data["paths"]
    m = next(x for x in data["mods"] if x["name"] == plan["target"])
    name, store = m["name"], expand(m["toggle"]["store"], paths)
    before = json.loads(json.dumps(data))
    was_on = mod_state(m, paths) == "on"
    if was_on:
        r = mod_set(name, False)
        if not r["ok"]:
            return r
    had = (m.get("installed") or {}).get("version") or (m.get("installer") or {}).get("version") or "old"
    old = "%s-old-%s-%s" % (store.rstrip("\\/"), _slug(had), ts)
    old = next(x for x in [old] + ["%s-%d" % (old, i) for i in range(2, 100)] if not os.path.exists(x))  # (two updates in a second)
    prefix, kept = plan.get("prefix", ""), []
    tex = plan.get("store_textures") or []  # badge pictures: the old ones are kept beside the new, like the files
    tex_files = {e["file"] for e in tex}
    tkey = (m.get("store_textures") or {}).get("dir") or (STORETEX_KEY + "\\" + _slug(name))
    tdir = expand(tkey, paths)
    told = None
    if (tex or m.get("store_textures")) and os.path.isdir(tdir):
        told = "%s-old-%s-%s" % (tdir.rstrip("\\/"), _slug(had), ts)
        told = next(x for x in [told] + ["%s-%d" % (told, i) for i in range(2, 100)] if not os.path.exists(x))
    try:
        os.replace(store, old)
        _copy_in(root, [f for f in plan["files"] if f not in tex_files], store, prefix)
        if told:
            os.replace(tdir, told)
        if tex:
            _storetex_copy(root, tex, tdir)
        if plan["file"].lower().endswith(LOOSE):  # a single file (a release's .asi alone): the mod's other files stay
            new = {_norm((prefix + f).replace("/", os.sep)) for f in plan["files"]}
            for r in _store_files(old):
                if _norm(r) not in new:
                    os.makedirs(os.path.dirname(os.path.join(store, r)), exist_ok=True)
                    shutil.copy2(os.path.join(old, r), os.path.join(store, r))
        for f in plan["files"]:  # the user's own settings go into the new .ini files
            if not f.lower().endswith(".ini"):
                continue
            rel = prefix + f
            new_p = os.path.join(store, *rel.split("/"))
            new_t = _read_text(new_p)
            ch = _ini_changes(m, rel, _read_text(os.path.join(old, *rel.split("/"))), new_t)
            if ch:
                with open(new_p, "w", encoding="utf-8", newline="") as fh:
                    fh.write(_ini_write(new_t, ch))
                kept.append("%s (%d setting%s)" % (f.rsplit("/", 1)[-1], len(ch), "" if len(ch) == 1 else "s"))
        _save_ini_originals(name, root, plan["files"], prefix)
        edits, lost = _carry_edits(m, store)
        if edits:
            kept.append("%d edit%s of your own" % (edits, "" if edits == 1 else "s"))
    except Exception as e:
        if os.path.isdir(old):  # (only when the old files were moved aside: else store is still the old one)
            shutil.rmtree(store, ignore_errors=True)
            os.replace(old, store)
        if told and os.path.isdir(told):  # (told is a new name: it exists only once the old pictures were moved aside)
            shutil.rmtree(tdir, ignore_errors=True)
            os.replace(told, tdir)
        elif tex and not told:  # a pictures folder this update started
            shutil.rmtree(tdir, ignore_errors=True)
        if was_on:
            mod_set(name, True)
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    spec = m.setdefault("installed", {})
    if spec.get("type") in ("file_exists", None):
        spec.update({"type": "file_exists", "path": main_key, "version": plan["version"] or "?"})
    m["installer"] = installer
    if plan.get("car"):
        m["car"] = dict(m.get("car") or {}, **plan["car"])
    if tex:
        m["store_textures"] = {"dir": tkey, "list": [{k: e[k] for k in ("store", "texture", "sha1")} for e in tex]}
    else:
        m.pop("store_textures", None)
    save_json(TRACKED, data)
    if was_on:
        r = mod_set(name, True)
        if not r["ok"]:  # put the old version back as it was
            shutil.rmtree(store, ignore_errors=True)
            os.replace(old, store)
            if tex:
                shutil.rmtree(tdir, ignore_errors=True)
            if told and os.path.isdir(told):
                os.replace(told, tdir)
            save_json(TRACKED, before)
            mod_set(name, True)
            return {"ok": False, "msg": "Nothing changed: " + r["msg"]}
    _history("%s updated to %s from %s (old files kept in %s%s)" % (name, plan["version"], plan["file"], old,
                                                                     "; kept settings: " + ", ".join(kept) if kept else ""))
    return {"ok": True, "name": name, "msg": "Updated %s to %s.%s%s The old version is kept in %s." % (
        name, plan["version"] or "the new version",
        " It takes effect next time the game starts." if was_on else " It's still off: switch it on when you want it.",
        " Your settings carried over: %s." % ", ".join(kept) if kept else "", old)
        + (" WARNING, your own edits that no longer fit this version and are not in it: %s." % ", ".join(lost) if lost else "")}


def mod_uninstall(name):
    """Turn a store mod off and take it off the list. Its files stay in mod-backups."""
    if closed():
        return {"ok": False, "msg": closed()}
    with FILE_LOCK:
        data = load_tracked()
        m = next((x for x in data["mods"] if x["name"] == name), None)
        t = (m or {}).get("toggle") or {}
        if not t.get("store"):
            return {"ok": False, "msg": "Only mods installed here (or kept in mod-backups) can be uninstalled here."}
        state = mod_state(m, data["paths"])
        if state == "on":
            r = mod_set(name, False)
            if not r["ok"]:
                return r
        elif state != "off":
            return {"ok": False, "msg": "Nothing changed: %s's files look %s. Sort them out by hand first." % (name, state)}
        store = expand(t["store"], data["paths"])
        data = load_tracked()
        data["mods"] = [x for x in data["mods"] if x["name"] != name]
        save_json(TRACKED, data)
    cache = load_json(UPDATES_CACHE, None)
    if cache:
        cache["rows"] = [r for r in cache["rows"] if r["name"] != name]
        save_json(UPDATES_CACHE, cache)
    _history("%s uninstalled (files kept in %s)" % (name, store))
    return {"ok": True, "msg": "Uninstalled %s. Its files are kept in %s if you ever want it back." % (name, store)}


def downloads_list(days=30):
    """Mod-looking files in Downloads from the last month, newest first."""
    done = {(m.get("installer") or {}).get("file", "").lower() for m in load_tracked()["mods"]}
    out = []
    try:
        entries = list(os.scandir(downloads_dir()))
    except OSError:
        return out
    for e in entries:
        if not (e.is_file() and e.name.lower().endswith(ARCHIVES + LOOSE)):
            continue
        st = e.stat()
        if time.time() - st.st_mtime > days * 86400 or st.st_size > 500 * 1024 ** 2:
            continue
        out.append({"name": e.name, "path": e.path, "size": st.st_size, "installed": e.name.lower() in done,
                    "date": dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")})
    return sorted(out, key=lambda x: x["date"], reverse=True)[:15]


# ---------------------------------------------------------------- Real Car Names: the switched-on car packs' own names
# Real Car Names (a VISE script) renames GTA cars to their real ones, but a car pack turns a GTA car into another real
# car (the 22B on the sultan, which Real Car Names calls a Lexus IS). Its own-names file, scripts\.data\real_car_names.json
# ({"overrides": {"GTA name": "Real name"}}), gets each switched-on pack's real car; the keys Orion wrote are listed in
# "orion_keys", so the user's own keys are never touched. carnames_hosts.json (beside this file) says which override keys
# reach only one GTA car's labels (made from Real Car Names 0.0.4's name table): "Buffalo" alone isn't one.
RCN_HOSTS = os.path.join(HERE, "carnames_hosts.json")
RCN_PENDING = os.path.join(STATE, "carnames-pending.json")
RCN_BACKUP = os.path.join(STATE, "real_car_names-before-orion.json")
RCN_MAKES = sorted(("Mercedes-AMG", "Mercedes-Benz", "Alfa Romeo", "Aston Martin", "Land Rover", "Rolls-Royce", "Acura", "Audi",
                    "BMW", "Bugatti", "Buick", "Cadillac", "Chevrolet", "Chrysler", "Dodge", "Ferrari", "Fiat", "Ford", "GMC",
                    "Honda", "Hyundai", "Infiniti", "Jaguar", "Jeep", "Kia", "Koenigsegg", "Lamborghini", "Lancia", "Lexus",
                    "Lincoln", "Lotus", "Maserati", "Mazda", "McLaren", "Mercedes", "Mini", "Mitsubishi", "Nissan", "Pagani",
                    "Peugeot", "Plymouth", "Pontiac", "Porsche", "Ram", "Renault", "Shelby", "Subaru", "Tesla", "Toyota",
                    "Volkswagen", "Volvo"), key=len, reverse=True)


def _rcn_file(paths):
    return in_folder(paths, "runner", "scripts", ".data", "real_car_names.json")


def _rcn_on(paths):
    return os.path.isfile(in_folder(paths, "runner", "scripts", "real_car_names.luau"))


def _rcn_norm(s):
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def car_real_name(m, paths):
    """(full name, name without the make) of the real car a pack makes, as Real Car Names writes them:
    ("Dodge Charger SRT Hellcat (2015)", "Charger SRT Hellcat (2015)"). None when its title doesn't start with a make
    (set "real_name" in the pack's "car" entry then)."""
    own = m.get("car") or {}
    title = own.get("real_name") or own.get("title")
    t = m.get("toggle") or {}
    for key in () if title else ("dest", "store"):   # a full-detail pack's carstream.json, wherever its files are now
        top = expand(t[key], paths) if t.get(key) else ""
        title = title or (top and (load_json(os.path.join(top, STREAM_MANIFEST), None) or {}).get("title"))
    if not title:
        return None
    title = re.sub(r"\s*\(full detail\)|\s+from (Forza Horizon 6|an FH6 mod)$", "", title).strip()
    y = re.match(r"^(.*?)\s+'(\d\d)((?:\s*\([^)]*\))*)$", title)   # Dodge Charger SRT Hellcat '15 -> ... (2015)
    if y:
        yy = int(y.group(2))
        title = "%s (%d)%s" % (y.group(1), 1900 + yy if yy >= 30 else 2000 + yy, y.group(3))
    make = next((k for k in RCN_MAKES if title.lower().startswith(k.lower() + " ")), None)
    return (title, title[len(make):].strip()) if make else None


def carnames_wanted(data):
    """({override key: real name} for the switched-on car packs, [packs it couldn't name])."""
    paths = data["paths"]
    table = load_json(RCN_HOSTS, {})
    hosts, gta = table.get("hosts") or {}, table.get("gta_names") or {}
    out, missed = {}, []
    for m in data["mods"]:
        if _car_kind(m) not in ("car-pack", "car-stream") or mod_state(m, paths) != "on":
            continue
        host = _car_host(m, paths)
        real, keys = car_real_name(m, paths), hosts.get(host)
        if not real or not keys:
            missed.append(m["name"])
            continue
        show = gta.get(host, "")
        cased = lambda k: show[show.lower().find(k):show.lower().find(k) + len(k)] if k in show.lower() else k
        out.update({cased(k): real[0] for k in keys.get("combined", [])})
        out.update({cased(k): real[1] for k in keys.get("model", [])})
    return out, missed


def carnames_pending():
    return os.path.exists(RCN_PENDING)


def carnames_sync():
    """Real Car Names' own-names file gets the switched-on car packs' names (only while the game is closed: else it's
    marked pending and done when the game closes). -> {ok, msg, changed, pending}"""
    with FILE_LOCK:
        data = load_tracked()
        paths = data["paths"]
        if not _rcn_on(paths):
            if os.path.exists(RCN_PENDING):
                os.remove(RCN_PENDING)
            return {"ok": True, "msg": "", "changed": False}
        path = _rcn_file(paths)
        cur = load_json(path, None)
        if cur is None and os.path.exists(path) or cur is not None and not isinstance(cur, dict):
            return {"ok": False, "msg": "Car names: %s isn't readable JSON, so Orion left it alone." % path, "changed": False}
        cur = cur or {}
        ov = cur.get("overrides") if isinstance(cur.get("overrides"), dict) else {}
        had = set(cur.get("orion_keys") or [])
        user = {k: v for k, v in ov.items() if k not in had}   # the user's own names: never touched
        taken = {_rcn_norm(k) for k in user}
        wanted, missed = carnames_wanted(data)
        mine = {k: v for k, v in wanted.items() if _rcn_norm(k) not in taken}
        new = dict(user, **mine)
        if new == ov and sorted(mine) == sorted(had):
            if os.path.exists(RCN_PENDING):
                os.remove(RCN_PENDING)
            return {"ok": True, "msg": "", "changed": False, "missed": missed}
        if game_running():
            save_json(RCN_PENDING, {"when": now_iso()})
            return {"ok": True, "pending": True, "changed": False, "missed": missed,
                    "msg": "Car names: the car packs' names go into Real Car Names when the game closes."}
        if os.path.exists(path) and not os.path.exists(RCN_BACKUP):
            shutil.copy2(path, RCN_BACKUP)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        save_json(path, dict(cur, overrides=new, orion_keys=sorted(mine),
                             orion_note="Orion keeps the switched-on car packs' names here (the keys in orion_keys); "
                                        "your own keys in overrides stay as you set them and win over Orion's."))
        if os.path.exists(RCN_PENDING):
            os.remove(RCN_PENDING)
    _history("Real Car Names: car-pack names set (%d keys%s)" % (len(mine), "; no name for " + ", ".join(missed) if missed else ""))
    return {"ok": True, "changed": True, "missed": missed,
            "msg": "Car names: Real Car Names now shows your car packs' real names (%d key%s). It takes effect next time the game "
                   "starts." % (len(mine), "" if len(mine) == 1 else "s")}


# ---------------------------------------------------------------- failed downloads and installs (the Install panel's list)
FAILED = os.path.join(STATE, "failed.json")
FAILED_LOCK = threading.Lock()
FAILED_SKIP = ("Close the game first", "Wait for the update check", "Already running.")   # not the mod's fault: try again


def _failed_match(e, key, name, path):
    return e.get("key") == key or (len(_alnum(name)) >= 3 and _alnum(e.get("name")) == _alnum(name)) \
        or bool(path and e.get("path") and os.path.basename(e["path"]).lower() == os.path.basename(path).lower())


def failed_add(name=None, link=None, source=None, path=None, error="", stage="install", site=None):
    """Remember a download or install that didn't work (one row per mod: a repeat counts as another attempt).
    -> the row, or None for a hiccup that isn't the mod's (the game was running, a check was busy)."""
    error = (error or "").strip() or "It didn't work (no reason given)."
    if error.startswith(FAILED_SKIP):
        return None
    source = source or _source_from_link(link)
    link = link or (repo_page(source) if source else "") or None
    name = name or (_name_version(path)[0] if path else None) or link or "A mod"
    key = _src_key(source) or ("link:" + link.lower().rstrip("/") if link else None) or "name:" + _alnum(name)
    with FAILED_LOCK:
        items = load_json(FAILED, {}).get("items") or []
        e = next((x for x in items if _failed_match(x, key, name, path)), None)
        if e is None:
            e = {"key": key, "name": name, "first": now_iso(), "attempts": 0}
            items.append(e)
        elif not e.get("key", "").startswith(("github:", "gtahub:", "forgejo:", "gta6modsfr:", "vicemods6:", "libertycity:")):
            e["key"] = key   # a better key (its source) once one is known
        e.update({"link": link or e.get("link"), "path": path or e.get("path"), "error": error, "stage": stage, "site": site,
                  "when": now_iso(), "attempts": e.get("attempts", 0) + 1})
        if not e["name"] or e["name"] == e.get("link") or e["name"] == "A mod":
            e["name"] = name
        save_json(FAILED, {"items": items})
    return e


def failed_note(r, name=None, link=None, source=None, path=None, stage="install", site=None):
    """After a download / check / install: a failure goes on the list (an ok result changes nothing here). -> r"""
    if isinstance(r, dict) and not r.get("ok") and not r.get("browser") and (r.get("msg") or r.get("error")):
        try:
            failed_add(name or r.get("name"), link, source or r.get("source"),
                       path or (os.path.join(downloads_dir(), r["downloaded"]) if r.get("downloaded") else None),
                       r.get("msg") or r.get("error"), stage, site)
        except Exception:
            pass   # the list is a convenience: never let it break an install
    return r


def failed_clear(name=None, source=None, path=None):
    """A mod that installed: its row goes. -> how many went."""
    key = _src_key(source)
    with FAILED_LOCK:
        items = load_json(FAILED, {}).get("items") or []
        keep = [x for x in items if not _failed_match(x, key or "\0", name, path)]
        if len(keep) != len(items):
            save_json(FAILED, {"items": keep})
    return len(items) - len(keep)


def failed_dismiss(key):
    with FAILED_LOCK:
        items = load_json(FAILED, {}).get("items") or []
        keep = [x for x in items if x.get("key") != key]
        save_json(FAILED, {"items": keep})
    return {"ok": len(keep) != len(items)}


def failed_view():
    """The rows for the Install panel, newest first: name, a short reason, when, attempts, what Retry does."""
    names = {m["name"] for m in load_tracked()["mods"]}
    out = []
    for e in load_json(FAILED, {}).get("items") or []:
        err = e.get("error") or ""
        short = re.split(r"(?<=[.!?:])\s", err, 1)[0].rstrip(":")
        short = short if len(short) <= 140 else short[:137].rstrip() + "..."
        path_ok = bool(e.get("path") and os.path.isfile(e["path"]))
        retry = "file" if path_ok else "link" if e.get("link") else "name" if e.get("name") in names else None
        out.append(dict(e, reason=short, path_ok=path_ok, retry=retry))
    return sorted(out, key=lambda x: x.get("when") or "", reverse=True)


def download_matches(fname, name, link=None):
    """Does a downloaded file's name look like the mod we're waiting for? (site authors name files their own way)"""
    norm = lambda t: re.sub(r"[^a-z0-9]", "", (t or "").lower())
    f = norm(os.path.splitext(fname)[0])
    words = [norm(w) for w in re.split(r"[\s_\-&/.,()+]+", name or "") if len(norm(w)) >= 3]
    slug = ""
    fr = re.match(GTA6FR_LINK, (link or "").strip())
    if fr:
        slug = fr.group(2)
    else:
        m = re.match(r"https?://[^/]+/[^/]+/([^/#?]+)", link or "")
        slug = m.group(1) if m else ""
    keys = [norm(name), norm(slug)] + [norm(w) for w in slug.split("-") if len(w) >= 4]
    if any(k and len(k) >= 4 and k in f for k in keys[:2]):
        return True
    if words and all(w in f for w in words):
        return True
    return sum(1 for k in keys[2:] + words if k and len(k) >= 4 and k in f) >= 2


def download_arrived(since, name=None, link=None):
    """A mod file that landed in Downloads after `since` (seconds), once the browser has finished writing it."""
    best = None
    try:
        entries = list(os.scandir(downloads_dir()))
    except OSError:
        return None
    for e in entries:
        if not (e.is_file() and e.name.lower().endswith(ARCHIVES + LOOSE)):
            continue
        st = e.stat()
        if st.st_mtime >= since - 5 and time.time() - st.st_mtime > 1.5 and (best is None or st.st_mtime > best[0]):
            best = (st.st_mtime, e.path, e.name, st.st_size)
    if not best:
        return None
    return {"path": best[1], "name": best[2], "size": best[3], "matches": download_matches(best[2], name, link) if name else True}


def _source_from_link(link):
    v = re.match(VM6_LINK, (link or "").strip().strip('"'))
    if v:
        return {"vicemods6": "%s/%s" % (v.group(2), v.group(3))}
    lc = re.match(LC_LINK, (link or "").strip().strip('"'))
    if lc:
        return {"libertycity": lc.group(2)}
    fr = re.match(GTA6FR_LINK, (link or "").strip().strip('"'))
    if fr and fr.group(2) not in ("en", "wp-json", "wp-content", "category", "profile"):
        return {"gta6modsfr": fr.group(2)}
    m = re.match(r"https?://(www\.)?(github\.com|git\.gtahub\.st)/([^/\s]+)/([^/\s#?]+)", (link or "").strip().strip('"'))
    if not m:
        return None
    full = "%s/%s" % (m.group(3), re.sub(r"\.git$", "", m.group(4)))
    return {"github": full} if m.group(2) == "github.com" else {"gtahub": full}


def _release_with_assets(source):
    if "github" in source:
        rels = _api_releases(get_json("https://api.github.com/repos/%s/releases?per_page=8" % source["github"]))
    elif "gtahub" in source:
        rels = _api_releases(get_json("%s/api/v1/repos/%s/releases?limit=8" % (GTAHUB, source["gtahub"])))
    elif "forgejo" in source:
        host, repo = source["forgejo"].split("/", 1)
        rels = _api_releases(get_json("https://%s/api/v1/repos/%s/releases?limit=8" % (host, repo)))
    else:
        return None
    want = (source.get("asset") or "").lower()
    if want:
        rels = [dict(r, assets=[a for a in r["assets"] if want in a["name"].lower()]) for r in rels]
        rels = [r for r in rels if r["assets"]]
    if not rels:
        return None
    return rels[0] if source.get("prerelease") else next((r for r in rels if not r["prerelease"]), rels[0])


def _pick_asset(assets):
    bad = re.compile(r"(?i)(source|src|debug|symbols|pdb|linux|macos|darwin|arm64|sdk)")
    ok = [a for a in assets if a["name"].lower().endswith(ARCHIVES + LOOSE) and not bad.search(a["name"])]
    ok.sort(key=lambda a: (not re.search(r"(?i)win|x64", a["name"]), not a["name"].lower().endswith(".zip")))
    return ok[0] if ok else None


def _download_curl(url, dest, tmp, progress=None):
    """Python's certificate list can hold an expired one; Windows' curl.exe checks with Windows' own list.
    Still a full certificate check, https only, 1 GB cap."""
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    _p(progress, "Downloading %s" % os.path.basename(dest))
    cmd = [curl, "-sS", "-f", "-L", "--max-redirs", "6", "--proto", "=https", "--proto-redir", "=https", "--max-time", "1500",
           "--max-filesize", str(MAX_DOWNLOAD), "-H", "User-Agent: " + UA, "-H", "Accept: application/octet-stream", "-o", tmp, url]
    out = subprocess.run(cmd, capture_output=True, timeout=1530, creationflags=NO_WINDOW)
    if out.returncode != 0:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise urllib.error.URLError("curl: " + out.stderr.decode("utf-8", "replace").strip()[:200])
    os.replace(tmp, dest)


def _download(url, dest, progress=None):
    host = urllib.parse.urlparse(url).hostname or ""
    if not url.startswith("https://") or not (host == "github.com" or host.endswith(".github.com") or host == "git.gtahub.st"):
        raise ValueError("downloads only come from github.com or git.gtahub.st")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/octet-stream"})
    tmp = dest + ".part"
    try:
        r0 = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        return _download_curl(url, dest, tmp, progress)
    with r0 as r:
        total = int(r.headers.get("Content-Length") or 0)
        if total > MAX_DOWNLOAD:
            raise ValueError("it's over 1 GB")
        got = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_DOWNLOAD:
                    raise ValueError("it's over 1 GB")
                f.write(chunk)
                _p(progress, "Downloading %s: %.1f%s MB" % (os.path.basename(dest), got / 1048576.0,
                                                           " of %.1f" % (total / 1048576.0) if total else ""))
    if total and got != total:
        raise ValueError("the download was cut off (%.1f of %.1f MB): try again" % (got / 1048576.0, total / 1048576.0))
    os.replace(tmp, dest)


# ---------------------------------------------------------------- gta6-mods.fr "Install with 6Mods" links
# The site's button runs Cloudflare's human check in the browser, gets a one-time ticket for that one mod
# and opens a gta6mods:// link with it. Registered to this app, the link lands here: the ticket fetches the
# file the site offers (nothing is skipped: the person passed the check), then the usual safety scan runs.
SIXMODS_SCHEMES = ("gta6mods", "sixmods")
SIXMODS_REST = GTA6FR + "/wp-json/sixmods/v1/"
LINKS = os.path.join(STATE, "links")
SIXMODS_DL = os.path.join(DATA, "downloads", "6mods")
FETCH_HOSTS = ("gta6-mods.fr", "github.com", "githubusercontent.com", "git.gtahub.st", "vicemods6.com", "libertycity.net")


def is_sixmods_link(a):
    return isinstance(a, str) and a.lower().split(":", 1)[0] in SIXMODS_SCHEMES and ":" in a


def link_drop(url):
    """Hand a link to the open app (or the one about to open)."""
    os.makedirs(LINKS, exist_ok=True)
    p = os.path.join(LINKS, "%d-%d.json" % (int(time.time() * 1000), os.getpid()))
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"url": url}, f)
    os.replace(p + ".tmp", p)


def links_take():
    out = []
    try:
        names = sorted(n for n in os.listdir(LINKS) if n.endswith(".json"))
    except OSError:
        return out
    for n in names:
        p = os.path.join(LINKS, n)
        try:
            with open(p, encoding="utf-8") as f:
                url = json.load(f).get("url")
            os.remove(p)
        except (OSError, ValueError):
            continue
        if is_sixmods_link(url):
            out.append(url)
    return out


def redact_link(url):
    """The link's shape for the log, without the ticket."""
    return re.sub(r"([=/])([A-Za-z0-9_\-.%]{12,})", lambda m: m.group(1) + m.group(2)[:4] + "…", url or "")


def _fetch_ok(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return url.startswith("https://") and any(host == h or host.endswith("." + h) for h in FETCH_HOSTS)


# gta6-mods.fr hands its files out from its own Cloudflare R2 bucket (signed, short-lived links).
# Allowed ONLY as the end of a redirect from a gta6-mods.fr download, never as a starting link.
SIXMODS_STORAGE = ("d9df643c0cd79bd026eb3204a7ac21c0.us.r2.cloudflarestorage.com",)


def _sixmods_storage_ok(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return url.startswith("https://") and host in SIXMODS_STORAGE


def sixmods_fetch(url, progress=None):
    """Download the mod a gta6mods:// link is for. Returns {path, source, name, version}."""
    u = urllib.parse.urlparse(url)
    if not is_sixmods_link(url):
        raise ValueError("that isn't a 6Mods link")
    flat = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items() if v}
    for k, v in list(flat.items()):   # a link nested inside the link
        if v.startswith("https://") and "?" in v and not _fetch_ok(v):
            raise ValueError("the link points somewhere other than gta6-mods.fr")
    direct = next((v for v in flat.values() if v.startswith("https://") and _fetch_ok(v)), None)
    parts = [x for x in (u.netloc + "/" + u.path).split("/") if x]
    mod_id = flat.get("mod") or flat.get("id") or flat.get("mod_id") or next((x for x in parts if x.isdigit()), None)
    info = {}
    if mod_id and str(mod_id).isdigit():
        try:
            info = get_json(SIXMODS_REST + "mod/%s" % mod_id) or {}
        except Exception:
            info = {}
    if direct:
        file_url = direct
    elif u.query:
        file_url = SIXMODS_REST + "file?" + u.query
    else:
        tick = next((x for x in reversed(parts) if not x.isdigit() and len(x) >= 12), None)
        if not tick:
            raise ValueError("the link has no ticket in it")
        file_url = SIXMODS_REST + "file?" + urllib.parse.urlencode({"ticket": tick, **({"mod": mod_id} if mod_id else {})})
    _p(progress, "Getting %s from gta6-mods.fr..." % (info.get("title") or "the mod"))
    return _sixmods_get(file_url, info, None, progress, hops=2)


def _cd_name(cd):
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";\r\n]+)", cd or "")
    return urllib.parse.unquote(m.group(1)).strip() if m else None


def _sixmods_get(url, info, name, progress, hops):
    """curl.exe (Windows' certificate store: Python's check fails on gta6-mods.fr's chain), https only, 1 GB cap."""
    if not _fetch_ok(url):
        raise ValueError("the download isn't on gta6-mods.fr or GitHub, so it was stopped")
    os.makedirs(SIXMODS_DL, exist_ok=True)
    tmp = os.path.join(SIXMODS_DL, "incoming-%d.part" % os.getpid())
    hdr = tmp + ".headers"
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    cmd = [curl, "-sS", "-L", "--max-redirs", "6", "--proto", "=https", "--proto-redir", "=https", "--max-time", "300",
           "--max-filesize", str(MAX_DOWNLOAD), "-H", "User-Agent: " + UA, "-H", "Accept: application/octet-stream, application/zip, */*",
           "-D", hdr, "-o", tmp, "-w", "%{http_code}\n%{url_effective}\n%{content_type}", url]
    out = subprocess.run(cmd, capture_output=True, timeout=330, creationflags=NO_WINDOW)
    try:
        if out.returncode != 0:
            raise ValueError("the download failed: " + out.stderr.decode("utf-8", "replace").strip()[:200])
        # (Windows' curl ends these lines with \r\n: splitting on \n alone made every good answer read "200\r", a refusal)
        code, final, ctype = ([x.strip() for x in out.stdout.decode("utf-8", "replace").splitlines()] + ["", "", ""])[:3]
        if not (_fetch_ok(final) or _sixmods_storage_ok(final)):
            raise ValueError("the download moved to an unexpected site (%s), so it was stopped. Download it by hand from its page instead."
                             % ((urllib.parse.urlparse(final).hostname or "unknown")))
        with open(tmp, "rb") as f:
            head = f.read(4096)
        if code != "200":
            try:
                msg = json.loads(open(tmp, encoding="utf-8", errors="replace").read()).get("message") or ""
            except Exception:
                msg = ""
            raise ValueError("gta6-mods.fr said no (%s%s). A ticket works once and runs out fast: press the button on the site again."
                             % (code, ": " + msg if msg else ""))
        if "json" in ctype.lower() or head.lstrip()[:1] == b"{":   # an answer with a link to the file
            if hops <= 0:
                raise ValueError("gta6-mods.fr kept answering with links instead of the file")
            d = json.loads(open(tmp, encoding="utf-8", errors="replace").read())
            nxt = d.get("url") or d.get("file") or d.get("download")
            if not isinstance(nxt, str):
                raise ValueError("gta6-mods.fr's answer had no file in it")
            return _sixmods_get(nxt, info, d.get("file_name") or d.get("name"), progress, hops - 1)
        cds = [l.split(":", 1)[1] for l in open(hdr, encoding="latin-1").read().splitlines() if l.lower().startswith("content-disposition:")]
        name = name or (cds and _cd_name(cds[-1])) or info.get("file_name") or os.path.basename(urllib.parse.urlparse(final).path)
        name = re.sub(r'[<>:"/\\|?*]', "_", os.path.basename(name or "")) or "6mods-download.zip"
        dest = os.path.join(SIXMODS_DL, name)
        os.replace(tmp, dest)
        _p(progress, "Downloaded %s (%.1f MB)" % (name, os.path.getsize(dest) / 1048576.0))
        return _sixmods_finish(dest, info)
    finally:
        for x in (tmp, hdr):
            try:
                os.remove(x)
            except OSError:
                pass


def _sixmods_finish(path, info):
    m = re.match(GTA6FR_LINK, info.get("url") or "")
    slug = m.group(2) if m and m.group(2) not in ("en", "wp-json") else None
    return {"path": path, "source": {"gta6modsfr": slug} if slug else None,
            "name": html_to_text(info.get("title") or "") or None, "version": info.get("version")}


def gta6fr_download_page(slug):
    """The mod's download page on gta6-mods.fr (the file itself sits behind Cloudflare's human check there)."""
    page = "%s/en/%s/" % (GTA6FR, slug)
    m = re.search(r'href="(https://gta6-mods\.fr/(?:en/)?[a-z0-9-]+/(?:telechargement|download)/\d+/)"', http_get(page, accept="text/html"))
    return m.group(1) if m else page


def sibling_sources(source):
    """This source plus the same mod on other sites: from the tracked entry that has it (its own source dicts, with
    their prerelease/asset settings), else from the New mods search's merged card. The given one comes first."""
    key = site_key(source)
    out = [source]

    def add(s):
        if s and site_key(s) and site_key(s) not in {site_key(x) for x in out}:
            out.append(s)
    try:
        for e in load_tracked()["mods"]:
            ss = mod_sources(e)
            if key in {site_key(s) for s in ss}:
                out = [next(s for s in ss if site_key(s) == key)]
                for s in ss:
                    add(s)
                break   # then the sites its Repos card lists
    except Exception:
        pass
    for it in (load_json(MODS_CACHE, None) or {}).get("items", []):
        also = it.get("also") or []
        keys = {it.get("key")} | {a.get("key") or site_key(_source_from_link(a.get("url"))) for a in also}
        if key in keys:
            for a in [it] + also:
                add(source_from_key(a.get("key"), a.get("full_name")) if a.get("key") else _source_from_link(a.get("url")))
    return out


def source_options(name=None, link=None):
    """The sites a download can come from, for the button's picker: [{key, site, direct, page, ver, date, err, best}]."""
    if link:
        s = _source_from_link(link)
        sources, regex = sibling_sources(s) if s else [], None
    else:
        m = next((x for x in load_tracked()["mods"] if x["name"] == name), None)
        sources, regex = mod_sources(m), (m or {}).get("latest_regex")
    found = [release_info(s, regex if i == 0 else s.get("latest_regex"))[1] for i, s in enumerate(sources)]
    b = best_found(found)
    return [dict({k: f[k] for k in ("key", "site", "direct", "page", "latest", "ver", "date", "err")}, best=i == b)
            for i, f in enumerate(found)]


def download_latest(name=None, link=None, progress=None, site=None):
    """Download the newest release of a mod on the list (or a project link) into Downloads, then inspect it.
    site: a site_key ("github:owner/repo") you picked; without it, the site with the newest version is used."""
    need = no_loader(load_tracked()["paths"])
    if need:
        return {"ok": False, "msg": "Not downloaded: " + need}
    m = None
    if link:
        source = _source_from_link(link)
        if not source:
            return {"ok": False, "msg": "That isn't a github.com, git.gtahub.st, gta6-mods.fr, vicemods6.com or libertycity.net mod link."}
        sources = sibling_sources(source)
    else:
        m = next((x for x in load_tracked()["mods"] if x["name"] == name), None)
        source = (m or {}).get("source")
        sources = mod_sources(m)
    picked = ""
    if site:
        source = next((s for s in sources if site_key(s) == site.lower()), None)
        if not source:
            return {"ok": False, "msg": "That site isn't one of this mod's sources any more. Press Refresh and pick again."}
        picked = src_label(source)
    elif len(sources) > 1:
        # the same mod on several sites: download from whichever has the newest version (a direct download wins a tie)
        choice = pick_source(sources, (m or {}).get("latest_regex"), progress)
        if choice:
            source, picked = choice["source"], choice["from"]
        else:
            source = sources[0]
    extra = [s for s in sources if site_key(s) != site_key(source)]
    direct = bool(source) and any(k in source for k in ("github", "gtahub", "forgejo"))  # a release download beats opening a page
    if source and not direct and ("vicemods6" in source or "libertycity" in source):
        # these sites' downloads are for people (their robots rules keep programs off the files): open the mod's page;
        # the app picks the file up when it lands in Downloads, as for gta6-mods.fr
        k = "vicemods6" if "vicemods6" in source else "libertycity"
        page = repo_page(source)
        return {"ok": True, "browser": page, "since": time.time(), "link": page, "from": picked, "picked": bool(site),
                "name": name or source[k].rsplit("/", 1)[-1].split("-", 1)[-1].replace("-", " ").title()}
    if source and not direct and "gta6modsfr" in source:
        # no direct downloads there: open its download page; the app picks the file up when it lands in Downloads
        _p(progress, "Finding its download page...")
        try:
            url = gta6fr_download_page(source["gta6modsfr"])
        except Exception as e:
            return {"ok": False, "msg": "Couldn't reach gta6-mods.fr: " + short_err(e)}
        return {"ok": True, "browser": url, "since": time.time(), "link": "%s/en/%s/" % (GTA6FR, source["gta6modsfr"]),
                "from": picked, "picked": bool(site), "name": name or source["gta6modsfr"].replace("-", " ").title()}
    if not source:
        return {"ok": False, "msg": "%s has no project link to download from." % name}
    _p(progress, "Looking up the newest release...")
    try:
        rel = _release_with_assets(source)
    except Exception as e:
        return {"ok": False, "msg": "Couldn't look up its releases: " + short_err(e)}
    if not rel:
        return {"ok": False, "msg": "It has no releases to download."}
    asset = _pick_asset(rel.get("assets", []))
    if not asset:
        return {"ok": False, "msg": "Its newest release (%s) has no Windows download, only source code. Open its page to see what to get." % rel["title"],
                "url": rel["url"]}
    fname = re.sub(r'[<>:"/\\|?*]', "_", os.path.basename(asset["name"]))
    dest = os.path.join(downloads_dir(), fname)
    loose = [x for x in rel.get("assets", []) if x["name"].lower().endswith(LOOSE + (".ini",))]
    if asset["name"].lower().endswith(LOOSE) and len(loose) > 1:
        # several loose files (VOptimize.asi + VOptimize.ini): fetched together into one zip named for the release
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", os.path.splitext(asset["name"])[0])
        ver = re.sub(r"(?i)^v(?=\d)", "", rel.get("tag") or "")
        dest = os.path.join(downloads_dir(), "%s-%s.zip" % (stem, ver) if ver else "%s.zip" % stem)
        try:
            if not os.path.exists(dest):
                tmpdir = os.path.join(INSTALLS, "dl-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
                os.makedirs(tmpdir, exist_ok=True)
                try:
                    for x in loose:
                        _download(x["url"], os.path.join(tmpdir, os.path.basename(x["name"])), progress)
                    with zipfile.ZipFile(dest + ".part", "w", zipfile.ZIP_DEFLATED) as z:
                        for x in loose:
                            z.write(os.path.join(tmpdir, os.path.basename(x["name"])), os.path.basename(x["name"]))
                    os.replace(dest + ".part", dest)
                finally:
                    shutil.rmtree(tmpdir, ignore_errors=True)
        except Exception as e:
            try:
                os.remove(dest + ".part")
            except OSError:
                pass
            return {"ok": False, "msg": "Download failed: " + short_err(e)}
    elif not (os.path.exists(dest) and asset.get("size") and os.path.getsize(dest) == asset["size"]):
        stem, ext = os.path.splitext(dest)
        k = 1
        while os.path.exists(dest):
            dest = "%s (%d)%s" % (stem, k, ext)
            k += 1
        try:
            _download(asset["url"], dest, progress)
        except Exception as e:
            try:
                os.remove(dest + ".part")
            except OSError:
                pass
            return {"ok": False, "msg": "Download failed: " + short_err(e)}
    plan = install_inspect(dest, source, progress)
    plan.update({"downloaded": os.path.basename(dest), "release": rel["title"], "release_url": rel["url"], "from": picked, "picked": bool(site)})
    if plan.get("ok") and plan.get("id") and extra:  # the mod's other sites go on its entry too (Install keeps them)
        plan["extra_sources"] = extra
        save_json(os.path.join(INSTALLS, plan["id"], "plan.json"), plan)
    if plan.get("ok") and plan.get("version_guess") and rel.get("tag"):  # the file has no version in it: the release's own
        was, plan["version"] = plan["version"], re.sub(r"(?i)^v(?=\d)", "", rel["tag"])
        plan["notes"] = [n.replace("to %s." % was, "to %s." % plan["version"]) for n in plan.get("notes", [])]
        save_json(os.path.join(INSTALLS, plan["id"], "plan.json"), plan)
    if (plan.get("scan") or {}).get("verdict") == "danger":
        # the app fetched it, so the app doesn't keep it: a dangerous download is deleted straight away
        try:
            os.remove(dest)
            plan["scan"]["summary"] += " The download was deleted."
        except OSError:
            plan["scan"]["summary"] += " Delete %s from Downloads." % os.path.basename(dest)
        if plan.get("id"):
            shutil.rmtree(os.path.join(INSTALLS, plan["id"]), ignore_errors=True)
        plan["ok"], plan["msg"] = False, "Not installed: the safety check found something dangerous."
    return plan


def tracked_keys():
    """The New-mods keys of every source of every tracked mod (an entry without a source has none)."""
    return {site_key(s) for e in load_tracked()["mods"] for s in mod_sources(e)}


# ---------------------------------------------------------------- new mods finder

GITHUB_QUERIES = [
    "topic:gta6", "topic:gtavi", "topic:gta-vi", "topic:gta-6-mods", "topic:gta-vi-mods",
    "topic:vise", "vise luau", "topic:vicehook", "gta vi mod in:description",
]

# Gameplay themes: what a mod adds to play (the kind of mod Hot CofVIe, Leonida Patrol and Homestead are).
ACTIVITY = r"""\b(police|cops?|patrol|dispatch|911|missions?|jobs?|careers?|heists?|robber(y|ies)|bank|zombies?|undead|survival|horror|
pets?|dogs?|cats?|companions?|followers?|gangs?|syndicate|crime|drugs?|propert(y|ies)|house|homes?|homestead|safehouses?|furnish\w*|
business(es)?|economy|shops?|weapons?|melee|katana|guns?|dual[- ]wield|hostage|garages?|vehicles?|cars?|bikes?|motorcycles?|glid\w*|
trailers?|boats?|aircraft|planes?|helicopters?|taxi|ride[- ]hailing|delivery|racing|races?|drift\w*|stunts?|parkour|fishing|hunting|
casino|poker|minigames?|activit(y|ies)|roleplay|co-?op|wanted|siren|lightbar|ems|firefight\w*|ambulance|realism|rebalance|ragdoll|
combat|fight\w*|dating|romance|hot coffee|transmission|traffic|npcs?|chaos|nemesis|needs|hunger|sleep|nap|living|life|fpv|drones?|
outfits?|clothing|gloves|baggage|morph|first response|lspdfr|lpdfr|speeding|bounty|hitman|assassinations?|smuggl\w*|towing|tow truck)\b"""
# Signs it belongs to the GTA 6 PC mod scene (and is not spam).
PLATFORM = r"\b(vise|vicehook|luau|asi|larp|larpcity|vodka|kerosene|darner|victory|scripthook\w*|story[- ]mode|1\.0\.2\.1|vicerpf|gta[ -]?vi|gta[ -]?6|leonida)\b"
QOL = r"""\b(hud|speedometer|meters?|camera|radio|music|spotify|deezer|podcasts?|subtitles?|tv|gps|controls|keyboard|mouse|presence|discord|rpc|
narrator|map tracker|translation|yama|language|accessibility|dualsense|haptics?|graphics|reshade|preset|textures?|shaders?)\b"""
SPAM = r"\b(free download|download free|crack(ed)?|keygen|cvv|visa|filmora|full version|apk|torrent|activation key|license key|serial key)\b"
RUNNER = r"""\b(runtime|emulat\w*|compatibility|translation layer|runners?|xbox series|xbox >|ps5|playstation 5|linux|rdna|amd|nvidia|dlss|
fork|port of|native port|recompil\w*|dxil|direct3d|d3d12|vulkan|proton|wine|launcher|build of|builds)\b"""
RUNNER_NAMES = r"^(larp|vodka|victory|clancy|mothercore|foxhound|darner|pengvin|jaxe|oceanbay|kyty|blackwall|palmline|vivid|omega|apex|fidelity|x2win|vibox|kestrel|sauce|mandy|nyxara|vine-)"
MULTI = r"\b(multiplayer|dedicated[- ]server|fivem|mp platform|roleplay platform|game[- ]server|discord bot|bot)\b"
MENU = r"\b(trainer|mod menu|cheat menu|cheats?)\b"
FRAMEWORK_NAMES = r"^(vicehook|vicerpf|vise|kerosene|scripthookvi|unvise|keystone|riptide|viper-mod-manager|vi-menu)$"
TOOL = r"""\b(mod manager|mod loader|asi loader|plugin loader|script extender|script hook|template|save editor|map editor|editor|
port tracker|countdown|awesome|reverse engineering|mcp|sdk|framework|library|toolkit|tools|installer|rpf archive|documentation|wiki|guide|
notebook|database|dumps?|hash(es)?|checksums?|news|rich presence|rpc)\b"""


def rx(pattern):
    """Patterns are written over several lines; join them (spaces inside phrases stay literal)."""
    return re.compile(re.sub(r"\s*\n\s*", "", pattern))


ACTIVITY, PLATFORM, QOL, SPAM, RUNNER, MULTI, MENU, TOOL = map(rx, (ACTIVITY, PLATFORM, QOL, SPAM, RUNNER, MULTI, MENU, TOOL))
CATEGORIES = ["gameplay", "qol", "menu", "multiplayer", "tool", "other"]


def classify(item):
    name = item["name"].lower()
    text = " ".join([name.replace("-", " ").replace("_", " "), item["description"], " ".join(item["topics"])]).lower()
    if SPAM.search(text) or (not PLATFORM.search(text) and item["source"] == "GitHub"):
        return "spam"
    act = len(set(m.group(0) for m in ACTIVITY.finditer(text)))
    # mod managers and other tools talk about runners and launchers too: their name or topic decides first
    if re.search(r"mod-?(manager|master|loader)", name) or "mod-manager" in item["topics"]:
        return "tool"
    if re.search(RUNNER_NAMES, name) and act < 3:
        return "runner"
    if RUNNER.search(text) and act < 2:
        return "runner"
    if re.search(FRAMEWORK_NAMES, name) or re.search(
            r"(guide|database|awesome|editor|template|tracker|rpc|presence|countdown|news|dumps?|hash|mod-?manager|companion$)", name):
        return "tool"
    if TOOL.search(text) and act < 2:
        return "tool"
    if MENU.search(text) and act < 3:
        return "menu"
    if MULTI.search(text) and act < 3:
        return "multiplayer"
    if act >= 1:
        return "gameplay"
    return "qol" if QOL.search(text) else "other"


def skip_reason(item):
    d = item["description"].lower()
    if item["fork"]:
        return "fork"
    if item["mirror"] or item["owner"].lower() in ("github", "gtahub"):
        return "mirror"
    if d.startswith(("read-only copy", "mirror of", "unofficial backup mirror")) or "backup mirror" in d:
        return "mirror"
    if item["archived"]:
        return "archived"
    return None


def from_github(r):
    return {"key": "github:" + r["full_name"].lower(), "source": "GitHub", "full_name": r["full_name"],
            "name": r["name"], "owner": r["owner"]["login"], "url": r["html_url"],
            "description": r.get("description") or "", "topics": r.get("topics") or [],
            "updated": r.get("pushed_at") or r.get("updated_at"), "created": r.get("created_at"),
            "stars": r.get("stargazers_count", 0), "fork": r.get("fork", False), "mirror": False,
            "archived": r.get("archived", False), "thumb": ""}


def from_gtahub(r):
    return {"key": "gtahub:" + r["full_name"].lower(), "source": "GTAHub", "full_name": r["full_name"],
            "name": r["name"], "owner": r["owner"]["login"], "url": r["html_url"],
            "description": r.get("description") or "", "topics": r.get("topics") or [],
            "updated": r.get("updated_at"), "created": r.get("created_at"),
            "stars": r.get("stars_count", 0), "fork": r.get("fork", False), "mirror": r.get("mirror", False),
            "archived": r.get("archived", False), "thumb": ""}


def gta6fr_all(progress=None):
    """Every mod on gta6-mods.fr (REST, 100 a page) with its preview picture's 480 px version."""
    items, page = [], 1
    while page <= 20:
        _p(progress, "Reading gta6-mods.fr (page %d)..." % page)
        try:
            batch = get_json(GTA6FR + "/wp-json/wp/v2/mods?per_page=100&page=%d&orderby=modified&order=desc"
                             "&_fields=id,slug,title,date_gmt,modified_gmt,date,modified,mod_category,class_list,featured_media,author" % page)
        except urllib.error.HTTPError as e:
            if e.code == 400:  # past the last page
                break
            raise
        items += batch
        if len(batch) < 100:
            break
        page += 1
    ids = [r["featured_media"] for r in items if r.get("featured_media")]
    thumbs = {}
    for i in range(0, len(ids), 100):
        _p(progress, "Reading gta6-mods.fr's preview pictures...")
        try:
            for m in get_json(GTA6FR + "/wp-json/wp/v2/media?per_page=100&include=%s&_fields=id,source_url,media_details"
                              % ",".join(str(x) for x in ids[i:i + 100])):
                sizes = (m.get("media_details") or {}).get("sizes") or {}
                pick_ = sizes.get("gta-mod-480") or sizes.get("medium") or sizes.get("thumbnail") or sizes.get("gta-mod-960") or {}
                thumbs[m["id"]] = pick_.get("source_url") or m.get("source_url") or ""
        except Exception:
            pass
    # who posted each one (a name to match the same mod on GitHub by), a request per 100 authors
    authors = sorted({r["author"] for r in items if r.get("author")})
    names = {}
    for i in range(0, len(authors), 100):
        try:
            for u in get_json(GTA6FR + "/wp-json/wp/v2/users?per_page=100&include=%s&_fields=id,name,slug"
                              % ",".join(str(x) for x in authors[i:i + 100])):
                names[u["id"]] = html_to_text(u.get("name") or u.get("slug") or "").strip()
        except Exception:
            pass
    for r in items:
        r["thumb"] = thumbs.get(r.get("featured_media"), "")
        r["author_name"] = names.get(r.get("author"), "")
    return items


def from_gta6fr(r):
    """One entry of gta6-mods.fr's REST list: no description there, so its categories stand in for one."""
    cats = [c.split("-", 1)[1].replace("-", " ") for c in r.get("class_list") or []
            if c.startswith(("mod_category-", "sous-categories-", "sous-categorie-", "types-"))]
    cats = [c.split(" ", 1)[1] if c.split(" ", 1)[0] in ("categories", "categorie", "armes", "de") and " " in c else c for c in cats]
    title = html_to_text((r.get("title") or {}).get("rendered", "")).strip()
    return {"key": "gta6modsfr:" + r["slug"].lower(), "source": "gta6-mods.fr", "full_name": r["slug"],
            "name": title or r["slug"], "owner": r.get("author_name", ""), "url": "%s/en/%s/" % (GTA6FR, r["slug"]),
            "description": ", ".join(dict.fromkeys(cats)), "topics": ["gta6"],
            "updated": (r.get("modified_gmt") or r.get("modified") or "") + "Z", "created": (r.get("date_gmt") or r.get("date") or "") + "Z",
            "stars": 0, "fork": False, "mirror": False, "archived": False, "thumb": r.get("thumb", "")}


GTA6FR_NAMES = {"armes": "Weapons", "divers": "Miscellaneous", "graphiques": "Graphics", "joueur": "Player", "maps": "Maps",
                "outils": "Tools", "peintures": "Paint jobs", "scripts": "Scripts", "vehicules": "Vehicles", "gameplay": "Gameplay",
                "interface-hud": "Interface & HUD", "missions": "Missions", "monde-environnement": "World & environment",
                "pnj-ia": "NPCs & AI", "police-urgence": "Police & emergency", "trainer": "Trainer", "autres": "Other",
                "skins": "Skins", "vetements-accessoires": "Clothing & accessories", "sons": "Sounds", "maniabilite": "Handling",
                "packs-de-vehicules": "Vehicle packs", "textures": "Textures", "eclairage": "Lighting", "meteo-atmosphere": "Weather",
                "apparence": "Appearance", "arme": "Weapons", "autres-apparence": "Other appearance", "batiment-structure": "Buildings",
                "compatibilite-configuration": "Compatibility & config", "debug-diagnostic": "Debug & diagnostics", "developpeur": "Developer",
                "editeur-darchives-fichiers-du-jeu": "Game file editor", "editeur-de-map": "Map editor", "editeur-de-maps": "Map editor",
                "effets-visuels": "Visual effects", "gants": "Gloves", "gestionnaire-de-mods": "Mod manager", "hauts": "Tops",
                "interieur": "Interiors", "map-complete-overhaul": "Full map overhaul", "melee": "Melee", "mod-graphique-global": "Graphics overhaul",
                "sacs": "Bags", "script-hook": "Script hook", "son": "Sounds", "sons-divers": "Misc sounds", "telephone": "Phone",
                "traductions": "Translations", "visage": "Face", "jason": "Jason", "lucia": "Lucia"}
CATALOG = os.path.join(STATE, "gta6fr-catalog.json")


def _fr_name(slug):
    return GTA6FR_NAMES.get(slug) or slug.replace("-", " ").capitalize()


def _save_catalog(site, cats=None):
    """The gta6-mods.fr tab's list, from gta6fr_all's raw entries."""
    if cats is None:
        cats = get_json(GTA6FR + "/wp-json/wp/v2/mod_category?per_page=100&_fields=id,slug,count")
    cat_of = {c["id"]: c["slug"] for c in cats}
    items = []
    for r in site:
        main = next((cat_of[c] for c in r.get("mod_category") or [] if c in cat_of), "divers")
        subs = [c.split("-", 2)[2] for c in r.get("class_list") or []
                if re.match(r"(sous-categories?|types)-[a-z]+-", c) and len(c.split("-", 2)) == 3]
        subs = [re.sub(r"^(script|scripts|joueur|armes|maps|vehicules|peinture|divers|graphismes|de-vehicules)-", "", x) for x in subs]
        items.append({"id": r["id"], "slug": r["slug"], "name": html_to_text(r["title"]["rendered"]).strip() or r["slug"],
                      "url": "%s/en/%s/" % (GTA6FR, r["slug"]), "cat": main, "sub": [_fr_name(x) for x in dict.fromkeys(subs)],
                      "updated": (r.get("modified_gmt") or "") + "Z", "created": (r.get("date_gmt") or "") + "Z", "thumb": r.get("thumb", "")})
    stats = {}
    for i in range(0, len(items), 100):
        try:
            stats.update(get_json(GTA6FR + "/wp-json/gta6-df/v1/mods-stats?ids=" + ",".join(str(x["id"]) for x in items[i:i + 100])))
        except Exception:
            pass
    for x in items:
        st = stats.get(str(x["id"])) or {}
        x.update({"downloads": st.get("downloads", 0), "likes": st.get("likes", 0), "rating": st.get("rating", 0)})
    counts = {}
    for x in items:
        counts[x["cat"]] = counts.get(x["cat"], 0) + 1
    res = {"checked": now_iso(), "items": items,
           "cats": sorted(({"slug": k, "name": _fr_name(k), "count": n} for k, n in counts.items()), key=lambda c: -c["count"])}
    save_json(CATALOG, res)
    return res


def site_catalog(progress=None):
    """Every mod on gta6-mods.fr with its category, sub-category, dates, download counts and preview picture."""
    if not source_on("gta6modsfr"):
        raise RuntimeError("gta6-mods.fr is turned off in Settings")
    return _save_catalog(gta6fr_all(progress))


def catalog_view():
    res = load_json(CATALOG, None)
    if not res:
        return None
    tk = tracked_keys()
    groups = _tracked_groups()
    for x in res["items"]:
        k = "gta6modsfr:" + x["slug"].lower()
        x["tracked"] = k in tk
        g = next((g for g in groups if k in [site_key(s) for s in g]), None)
        if g:  # a mod you track on several sites: its other pages (Download picks the newest of them)
            x["also"] = [{"source": src_label(s), "url": repo_page(s), "key": site_key(s)} for s in g if site_key(s) != k]
    return res


def _ts(iso):
    try:
        return dt.datetime.fromisoformat((iso or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def vm6_all(progress=None):
    """Every mod on vicemods6.com from its sitemap: [(creator, slug, last change)]."""
    _p(progress, "Reading vicemods6.com...")
    idx = http_get(VM6 + "/sitemap.xml", accept="application/xml")
    out = []
    for loc in re.findall(r"<loc>([^<]+/sitemaps/mods-[^<]+)</loc>", idx):
        sm = http_get(html.unescape(loc), accept="application/xml")
        for u in re.findall(r"<url>(.*?)</url>", sm, re.S):
            m = re.search(r"<loc>%s/mods/([^/<]+)/([^/<]+)</loc>" % re.escape(VM6), u)
            if m:
                out.append((m.group(1), m.group(2), pick(r"<lastmod>([^<]+)</lastmod>", u) or ""))
    return out


def from_vm6(creator, slug, lastmod):
    name = re.sub(r"\s+", " ", slug.replace("-", " ")).strip()
    name = " ".join(w if any(c.isupper() for c in w) or w.lower() in ("gta", "vi") else w.capitalize() for w in name.split())
    return {"key": "vicemods6:%s/%s" % (creator.lower(), slug.lower()), "source": "vicemods6", "full_name": "%s/%s" % (creator, slug),
            "name": name, "owner": creator, "url": "%s/mods/%s/%s" % (VM6, creator, slug), "description": "", "topics": ["gta6"],
            "updated": lastmod, "created": lastmod, "stars": 0, "fork": False, "mirror": False, "archived": False,
            "thumb": "%s/og/mods/%s/%s.png" % (VM6, creator, slug)}


def lc_all(progress=None, pages=4):
    """The newest GTA 6 files on libertycity.net: its listing pages' schema.org data (about 10 files a page)."""
    out = []
    for n in range(1, pages + 1):
        _p(progress, "Reading libertycity.net (page %d)..." % n)
        t = http_get("%s/files/gta-6/%s" % (LC, "" if n == 1 else "page%d/" % n), accept="text/html")
        parts = [x for b in _lc_ld(t) if b.get("@type") == "CollectionPage" for x in b.get("hasPart") or []]
        if not parts:
            break
        out += parts
    return out


def from_lc(x):
    m = re.search(r"/files/gta-6/(\d+-[a-z0-9-]+)\.html", x.get("downloadUrl") or "")
    if not m:
        return None
    img = x.get("image")
    img = (img[0] if isinstance(img, list) and img else img) or ""
    cat = (x.get("category") or "").replace("GTA 6 / ", "")
    date = (x.get("dateModified") or x.get("datePublished") or "")[:10]
    return {"key": "libertycity:" + m.group(1), "source": "libertycity.net", "full_name": m.group(1),
            "name": html.unescape(x.get("name") or m.group(1)), "owner": ((x.get("author") or {}).get("name") or ""),
            "url": "%s/files/gta-6/%s.html" % (LC, m.group(1)),
            "description": (cat + ": " if cat else "") + html.unescape(re.sub(r"\.\.\..*$", "...", x.get("description") or "")),
            "topics": ["gta6"], "updated": date + "T00:00:00Z" if date else "", "created": date + "T00:00:00Z" if date else "",
            "stars": 0, "fork": False, "mirror": False, "archived": False, "thumb": img if isinstance(img, str) else ""}


def _same_mod_name(x):
    """A mod's name boiled down, to spot the same mod on two sites."""
    x = re.sub(r"(?i)\b(gta ?(vi|6)|mod|for|the|by \w+|v?\d+(\.\d+)*)\b", "", (x or "").replace("-", " ").replace("_", " "))
    return re.sub(r"[^a-z0-9]", "", x.lower())


def _tracked_groups():
    """The source lists of tracked mods that are on more than one site."""
    try:
        return [ss for ss in (mod_sources(e) for e in load_tracked()["mods"]) if len(ss) > 1]
    except Exception:
        return []


def _absorb(keep, it):
    """Card `it` is the same mod as card `keep`: it becomes one of keep's "also" sources."""
    also = keep.setdefault("also", [])
    have = {keep["key"]} | {a.get("key") for a in also}
    for a in [{"source": it["source"], "url": it["url"], "key": it["key"], "full_name": it.get("full_name")}] + (it.get("also") or []):
        if a.get("key") not in have:
            have.add(a.get("key"))
            also.append(a)
    if not keep.get("thumb") and it.get("thumb"):
        keep["thumb"] = it["thumb"]
    if _ts(it.get("updated")) > _ts(keep.get("updated")):
        keep["updated"] = it["updated"]


def _merge_twins(found):
    """One card per mod when it's on GitHub/GTAHub and gta6-mods.fr. Matched conservatively: the sources of one
    tracked mod (you put them together), or the same name posted by the same author (one card per site at most).
    The kept card is the direct-download one. Returns how many cards were folded in."""
    groups = [[site_key(s) for s in ss] for ss in _tracked_groups()]
    by = {}
    for k, it in found.items():
        n, o = _mod_key(it["name"]), _alnum(it.get("owner"))
        if len(n) >= 5 and len(o) >= 2:
            by.setdefault((n, o), []).append(k)
    for ks in by.values():
        sites = [k.split(":", 1)[0] for k in ks]
        if len(ks) > 1 and len(set(sites)) == len(sites):
            groups.append(ks)
    merged = 0
    for ks in groups:
        here = [k for k in ks if k in found]
        if not here:
            continue
        keep = next((k for k in here if k.split(":", 1)[0] in DIRECT_SITES), here[0])
        for k in here:
            if k != keep:
                _absorb(found[keep], found.pop(k))
                merged += 1
        also = found[keep].setdefault("also", [])
        for k in ks:  # a tracked source the search didn't turn up (not every repo is tagged gta6)
            if k not in here and k not in {a.get("key") for a in also} and k != keep:
                s = source_from_key(k)
                also.append({"source": src_label(s), "url": repo_page(s), "key": k})
        if not also:
            del found[keep]["also"]
    return merged


class _Off(Exception):
    """A source turned off in Settings."""


def find_mods(progress=None):
    found, problems = {}, []
    on = load_settings()["sources"]
    for i, q in enumerate(GITHUB_QUERIES if on.get("github", True) else []):
        _p(progress, "Searching GitHub (%d of %d)..." % (i + 1, len(GITHUB_QUERIES)))
        if i:
            time.sleep(6.5)  # GitHub allows 10 searches a minute without a token
        url = "https://api.github.com/search/repositories?q=%s&sort=updated&order=desc&per_page=50" % urllib.parse.quote(q)
        for attempt in (1, 2):
            try:
                for r in get_json(url).get("items", []):
                    it = from_github(r)
                    found.setdefault(it["key"], it)
                break
            except urllib.error.HTTPError as e:
                if e.code in (403, 429) and attempt == 1:
                    _p(progress, "GitHub asked to slow down; waiting a minute...")
                    time.sleep(62)
                    continue
                problems.append("GitHub search '%s': %s" % (q, short_err(e)))
                break
            except Exception as e:
                problems.append("GitHub search '%s': %s" % (q, short_err(e)))
                break
    _p(progress, "Searching GTAHub...")
    try:
        if not on.get("gtahub", True):
            raise _Off()
        # one request per run: the 50 most recently updated projects
        d = get_json(GTAHUB + "/api/v1/repos/search?sort=updated&order=desc&limit=50")
        for r in d.get("data", []):
            it = from_gtahub(r)
            found.setdefault(it["key"], it)
    except _Off:
        pass
    except Exception as e:
        problems.append("GTAHub: " + short_err(e))

    try:
        if not on.get("gta6modsfr", True):
            raise _Off()
        # every mod on the site: 3 small requests for ~220 mods, plus one for their preview pictures' addresses
        site = gta6fr_all(progress)
        meta = {x["slug"]: x for x in _save_catalog(site)["items"]}
        for r in site:
            it = from_gta6fr(r)
            x = meta.get(r["slug"]) or {}
            # the site's own category in English, its kinds, and how popular it is (for the Repos tab)
            it.update({"site_cat": _fr_name(x.get("cat", "divers")), "sub": x.get("sub", []), "downloads": x.get("downloads", 0),
                       "likes": x.get("likes", 0), "description": ", ".join([_fr_name(x.get("cat", "divers"))] + x.get("sub", []))})
            found.setdefault(it["key"], it)
    except _Off:
        pass
    except Exception as e:
        problems.append("gta6-mods.fr: " + short_err(e))

    # the same mod on GitHub/GTAHub and gta6-mods.fr: one card with every source (Download picks the newest)
    _merge_twins(found)

    # vicemods6.com and libertycity.net: many of their mods are also on GitHub / gta6-mods.fr; those stay one card
    # (the one that can be checked for updates best), with the other sites' links on it
    names = {}
    for k, it in found.items():
        n = _same_mod_name(it["name"])
        if len(n) >= 5:
            names.setdefault(n, k)
    extra = []
    try:
        if on.get("vicemods6", True):
            extra += [from_vm6(*r) for r in vm6_all(progress)]
    except Exception as e:
        problems.append("vicemods6.com: " + short_err(e))
    try:
        if on.get("libertycity", True):
            extra += [x for x in (from_lc(r) for r in lc_all(progress)) if x]
    except Exception as e:
        problems.append("libertycity.net: " + short_err(e))
    for it in extra:
        n = _same_mod_name(it["name"])
        twin = names.get(n) if len(n) >= 5 else None
        if twin and twin != it["key"]:
            found[twin].setdefault("also", []).append({"source": it["source"], "url": it["url"], "key": it["key"], "full_name": it["full_name"]})
            if not found[twin].get("thumb") and it.get("thumb"):
                found[twin]["thumb"] = it["thumb"]
            continue
        found.setdefault(it["key"], it)
        if len(n) >= 5:
            names.setdefault(n, it["key"])

    # GitHub has no screenshots without a request per project; many of these mods are also on gta6-mods.fr, so borrow its picture
    def _nm(x):
        return re.sub(r"[^a-z0-9]", "", re.sub(r"(?i)\b(gta ?(vi|6)|mod|for|the|v?\d+(\.\d+)*)\b", "", x.replace("-", " ").replace("_", " ")).lower())
    fr_pics = {}
    for it in found.values():
        if it["source"] == "gta6-mods.fr" and it.get("thumb") and len(_nm(it["name"])) >= 5:
            fr_pics.setdefault(_nm(it["name"]), it["thumb"])
    for it in found.values():
        if not it.get("thumb"):
            n = _nm(it["name"])
            if len(n) >= 5:
                it["thumb"] = fr_pics.get(n) or next((t for k, t in fr_pics.items() if min(len(n), len(k)) >= 7 and min(len(n), len(k)) / max(len(n), len(k)) >= 0.55
                                                    and (k.startswith(n) or n.startswith(k))), "")

    seen = load_json(SEEN_MODS, {"last_check": None, "mods": {}})
    first_run = not seen["mods"]
    for site, pre in (("vm6_all", "vicemods6:"), ("lc_all", "libertycity:")):
        if not seen.get(site):  # a new site's whole list comes in at once: what's there now counts as seen, later ones are new
            seen[site] = now_iso()
            old = [k for k in found if k.startswith(pre) and k not in seen["mods"]]
            seen["read"] = sorted(set(seen.get("read", [])) | set(old))
    if not seen.get("fr_all"):  # the whole site came in at once: only what was posted in the last 3 days is "new"
        seen["fr_all"] = now_iso()
        old = [k for k, it in found.items() if k.startswith("gta6modsfr:") and k not in seen["mods"] and time.time() - _ts(it["created"]) > 3 * 86400]
        seen["read"] = sorted(set(seen.get("read", [])) | set(old))
    now = now_iso()
    if first_run or "ack" not in seen:
        seen["ack"] = seen.get("last_check") or now  # what was found before counts as seen
    items, hidden = [], {"runner": 0, "fork": 0, "mirror": 0, "archived": 0, "spam": 0}
    for it in found.values():
        why = skip_reason(it)
        cat = why or classify(it)
        if cat in hidden:
            hidden[cat] += 1
            continue
        it["cat"] = cat
        it["new"] = it["key"] not in seen["mods"]
        seen["mods"].setdefault(it["key"], now)
        it["first_seen"] = seen["mods"][it["key"]]
        items.append(it)
    prev = seen.get("last_check")
    seen["last_check"] = now
    seen["runs"] = [r for r in _runs(seen) if r != now][-9:] + [now]  # the last 10 searches: "new" lasts NEW_RUNS of them
    save_json(SEEN_MODS, seen)
    items.sort(key=lambda x: -_ts(x["updated"]))
    result = {"checked": now, "prev": prev, "first_run": first_run, "items": items, "hidden": hidden, "problems": problems}
    save_json(MODS_CACHE, result)
    return result


NEW_RUNS = 2  # a mod stays "new" for the search that found it and the next one, then it counts as seen


def _runs(seen):
    """When the searches ran (older records only have each mod's first-seen time: those are search times too)."""
    if seen.get("runs"):
        return seen["runs"]
    return sorted(set(seen.get("mods", {}).values()) | ({seen["last_check"]} if seen.get("last_check") else set()))[-10:]


def mods_view():
    """The last search with read / hidden / tracked flags as they are now."""
    res = load_json(MODS_CACHE, None)
    if not res:
        return None
    seen = load_json(SEEN_MODS, {"mods": {}})
    ack = seen.get("ack") or seen.get("first_check") or ""
    read, hide = set(seen.get("read", [])), set(seen.get("hidden", []))
    runs = _runs(seen)
    fresh = runs[-NEW_RUNS] if len(runs) >= NEW_RUNS else ""  # found before this search: no longer new
    tk = tracked_keys()
    for it in res["items"]:
        fs = it.get("first_seen") or ""
        it["unread"] = fs > ack and fs >= fresh and it["key"] not in read
        it["hidden_by_you"] = it["key"] in hide
        it["tracked"] = it["key"] in tk or any(a.get("key") in tk for a in it.get("also") or [])
    return res


def mods_mark(keys=None, hidden=None):
    """keys=None: mark everything seen. hidden=True/False: hide or unhide those keys."""
    with FILE_LOCK:
        seen = load_json(SEEN_MODS, {"mods": {}})
        if hidden is not None:
            h = set(seen.get("hidden", []))
            h = h | set(keys) if hidden else h - set(keys)
            seen["hidden"] = sorted(h)
        elif keys is None:
            seen["ack"], seen["read"] = now_iso(), []
        else:
            seen["read"] = sorted(set(seen.get("read", [])) | set(keys))
        save_json(SEEN_MODS, seen)


# ---------------------------------------------------------------- runner news

RUNNER_OVERRIDES = {  # builds PortWatch lists without a page Orion can read releases from, or with one that has moved
    "larpcity": {"forgejo": "git.larpcity.xyz/larpcity/larp"},
    "darner": {"gtahub": "TrustNo1/Darner"},
    "coroq": {"gtahub": "InternalEXE/coroq"},
    "vodka-continued": {"gtahub": "ClemEsBot1/vodka-continued"},
    "wingvin": {"gtahub": "wingvindev/WingVIn"},
}
OWN_RUNNERS = {  # the launchers Orion knows: shown while they're on this PC, whatever PortWatch says about them
    "tequila": {"github": "recompdev/tequila"},
    "darner": {"gtahub": "TrustNo1/Darner"},
    "vodka": {"gtahub": "skuza/vodka"},
    "vodka-continued": {"gtahub": "ClemEsBot1/vodka-continued"},
}
PORTWATCH_KEPT = os.path.join(STATE, "portwatch.json")   # the last list that could be read


def _runner_source(name, repo):
    o = RUNNER_OVERRIDES.get((name or "").lower())
    if o:
        return dict(o)
    repo = (repo or "").strip().strip("/")
    if re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return {"github": repo}
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+/[\w.-]+/[\w.-]+", repo) and not repo.lower().startswith("gitlab."):
        return {"forgejo": repo}
    return None   # Radicle, GitLab or no page at all: nothing Orion can read releases from


def _portwatch_list(problems):
    """PortWatch's list of builds, or the last one that could be read."""
    if not source_on("portwatch"):
        return {}
    try:
        pw = json.loads(http_get(PORTWATCH, accept="application/json"))
        if not pw.get("builds"):
            raise ValueError("its list is empty")
        save_json(PORTWATCH_KEPT, pw)
        return pw
    except Exception as e:
        problems.append("PortWatch: " + short_err(e))
        return load_json(PORTWATCH_KEPT, None) or {}


def _runners_here(paths):
    """The launchers on this PC: {id: name}."""
    import launchers as L
    out = {k: launchers()[k]["name"] for k in L.find(paths)}
    if main_home(paths):
        out[main_id(paths)] = main_name(paths)
    return out


def runner_news(progress=None):
    _p(progress, "Reading PortWatch's list...")
    problems = []
    pw, settings, tracked = _portwatch_list(problems), load_settings(), load_tracked()
    mine = {s["github"].lower() for e in tracked["mods"] for s in mod_sources(e) if s.get("github")}
    here = _runners_here(tracked["paths"])
    builds = {}
    for key, b in (pw.get("builds") or {}).items():
        n = (b.get("name") or key).lower()
        old = builds.get(n)   # one name twice: the one still being tested
        if not old or (b.get("status") != "retired", b.get("testers") or 0) > (old[1].get("status") != "retired", old[1].get("testers") or 0):
            builds[n] = (key, b)
    picks = []
    for lid, name in here.items():
        key, b = builds.pop(lid.lower(), None) or builds.pop(name.lower(), None) or ("", {})
        src = OWN_RUNNERS.get(lid) or _runner_source(b.get("name"), b.get("repo"))
        if src or b:
            picks.append((name, key, src, b, True))
    for key, b in builds.values():
        if b.get("status") != "testing" or (b.get("testers") or 0) < settings["min_testers"]:
            continue
        src = _runner_source(b.get("name"), b.get("repo"))
        picks.append((b.get("name") or key, key, src, b, bool(src) and (src.get("github") or "").lower() in mine))
    before = {r["key"]: r for r in (load_json(RUNNERS_CACHE, None) or {}).get("runners") or []}
    runners = []
    for i, (name, key, src, b, yours) in enumerate(picks):
        _p(progress, "Checking %s (%d of %d)..." % (name, i + 1, len(picks)))
        lab, gta = b.get("lab") or {}, b.get("gta") or {}
        r = {"key": json.dumps(src, sort_keys=True) if src else "portwatch:" + key, "name": name,
             "page": repo_page(src) if src else PORTWATCH_PAGE, "yours": yours, "status": b.get("status"),
             "testers": b.get("testers"), "reports": b.get("reports"), "lab": lab.get("score"),
             "reached": lab.get("reached"), "fps": gta.get("fps"), "crashes": b.get("crashesPerHour"),
             "works": b.get("worksShare"), "release": None, "error": "" if src else "No release page Orion can check. The name opens PortWatch."}
        try:
            r["release"] = latest_release(dict(src, prerelease=True)) if src else None
        except Exception as e:
            r["release"], r["error"] = (before.get(r["key"]) or {}).get("release"), short_err(e)   # what was known, not an empty card
            if getattr(e, "code", 0) in (404, 410, 451):
                r["error"] = "Its download page is gone, so there are no new versions of it."
        runners.append(r)
    runners.sort(key=lambda r: (not r["yours"], -_ts((r["release"] or {}).get("date")), -(r["testers"] or 0)))
    seen = load_json(SEEN_RUNNERS, None)
    if seen is None:  # first run: everything counts as read
        save_json(SEEN_RUNNERS, {r["key"]: (r["release"] or {}).get("tag") for r in runners})
    result = {"checked": now_iso(), "portwatch_updated": pw.get("updated"), "reference": pw.get("reference"),
              "runners": runners, "problems": problems}
    save_json(RUNNERS_CACHE, result)
    return result


def runners_view():
    res = load_json(RUNNERS_CACHE, None)
    if not res:
        return None
    seen = load_json(SEEN_RUNNERS, {})
    for r in res["runners"]:
        tag = (r["release"] or {}).get("tag")
        r["unread"] = bool(tag) and r["key"] in seen and seen[r["key"]] != tag or (bool(tag) and r["key"] not in seen)
    return res


def runners_mark(keys=None):
    with FILE_LOCK:
        res = load_json(RUNNERS_CACHE, {"runners": []})
        seen = load_json(SEEN_RUNNERS, {})
        for r in res["runners"]:
            if keys is None or r["key"] in keys:
                seen[r["key"]] = (r["release"] or {}).get("tag")
        save_json(SEEN_RUNNERS, seen)


# ---------------------------------------------------------------- achievements

BURST_GAP = 30     # seconds between unlocks that count as one burst
BURST_SIZE = 10    # this many unlocks in one burst = the game reported everything at once (online)
ONLINE_SIZE = 30   # ...but only a burst this big, or one with the "everything" achievement (1000), is the
                   # online kind: loading a real save also re-sends what it has earned, in a smaller burst
ALL_DONE_ID = 1000


def ach_dir():
    return load_tracked()["paths"].get("achievements_dir") or ""


def ach_path():
    d = ach_dir()
    return os.path.join(d, "progress.txt") if d else ""


def read_progress(path):
    entries, header = {}, "# id percent unlocked_unix"
    with open(path, encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            if s.startswith("#"):
                header = s
                continue
            parts = s.split()
            if len(parts) >= 3:
                entries[int(parts[0])] = (int(parts[1]), int(parts[2]))
    return header, entries


def write_progress(path, header, entries):
    lines = [header] + ["%d %d %d" % (k, v[0], v[1]) for k, v in sorted(entries.items())]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def find_bursts(entries):
    events = sorted((ts, i) for i, (pct, ts) in entries.items() if ts > 0)
    bursts, cur = [], []
    for ts, i in events:
        if cur and ts - cur[-1][0] > BURST_GAP:
            bursts.append(cur)
            cur = []
        cur.append((ts, i))
    if cur:
        bursts.append(cur)
    return [b for b in bursts if len(b) >= BURST_SIZE
            and (len(b) >= ONLINE_SIZE or any(i == ALL_DONE_ID for _, i in b))]


def ach_backups():
    try:
        return sorted((f for f in os.listdir(ACH_BACKUPS) if f.endswith(".txt")), reverse=True)
    except OSError:
        return []


def ach_status():
    path = ach_path()
    running = game_running()
    res = {"path": path, "configured": bool(path), "exists": bool(path) and os.path.exists(path), "unlocked": 0, "in_progress": 0, "bursts": [],
           "game_running": running, "backups": ach_backups()[:10], "checked": now_iso()}
    if not res["exists"]:
        return res
    header, e = read_progress(path)
    res["unlocked"] = sum(1 for v in e.values() if v[0] >= 100 and v[1] > 0)
    res["in_progress"] = sum(1 for v in e.values() if 0 < v[0] < 100)
    bursts = find_bursts(e)
    ignore = load_settings().get("ignore_bursts_until", 0)
    res["bursts"] = [{"count": len(b), "when": dt.datetime.fromtimestamp(b[0][0]).astimezone().isoformat(),
                      "ignored": b[-1][0] <= ignore} for b in bursts]
    if not bursts and not running:
        write_progress(GOOD, header, e)  # clean: remember it as the good copy
    return res


def ach_fix(auto=False):
    if game_running():
        return {"ok": False, "fixed": 0, "msg": "Close the game first: the mod keeps progress in memory and would write it back."}
    path = ach_path()
    if not path:
        return {"ok": False, "fixed": 0, "msg": need_folder("achievements_dir")}
    if not os.path.exists(path):
        return {"ok": False, "fixed": 0, "msg": "No progress file at " + path}
    header, cur = read_progress(path)
    bursts = find_bursts(cur)
    if auto:
        ignore = load_settings().get("ignore_bursts_until", 0)
        bursts = [b for b in bursts if b[-1][0] > ignore]
    if not bursts:
        if not find_bursts(cur):
            write_progress(GOOD, header, cur)
        return {"ok": True, "fixed": 0, "msg": "Nothing to fix."}
    good = read_progress(GOOD)[1] if os.path.exists(GOOD) else {}
    fixed, reverted = dict(cur), []
    for i in {i for b in bursts for _, i in b}:
        if i in good and good[i][1] > 0:
            fixed[i] = good[i]            # was really unlocked before: keep the real date
            continue
        reverted.append(i)
        if i in good:
            fixed[i] = good[i]            # back to its real partial progress
        else:
            fixed.pop(i, None)            # no progress before: back to locked
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = os.path.join(ACH_BACKUPS, "progress-before-fix-%s.txt" % stamp)
    write_progress(backup, header, cur)
    write_progress(path, header, fixed)
    write_progress(GOOD, header, fixed)
    left = sum(1 for v in fixed.values() if v[1] > 0 and v[0] >= 100)
    return {"ok": True, "fixed": len(reverted), "backup": backup,
            "msg": "Locked %d achievements again that unlocked all at once online. %d unlocked now." % (len(reverted), left)}


def ach_undo():
    """Put back the file from before the newest fix (and tell the guard to leave that burst alone)."""
    if game_running():
        return {"ok": False, "msg": "Close the game first."}
    fixes = [f for f in ach_backups() if f.startswith("progress-before-fix-")]
    if not fixes:
        return {"ok": False, "msg": "There's no fix to undo."}
    path = ach_path()
    if not path or not os.path.exists(path):
        return {"ok": False, "msg": "No achievements progress file to put back into (Settings > Folders)."}
    header, cur = read_progress(path)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    write_progress(os.path.join(ACH_BACKUPS, "progress-before-undo-%s.txt" % stamp), header, cur)
    h2, old = read_progress(os.path.join(ACH_BACKUPS, fixes[0]))
    write_progress(path, h2, old)
    last = max((b[-1][0] for b in find_bursts(old)), default=0)
    save_setting("ignore_bursts_until", max(last, load_settings().get("ignore_bursts_until", 0)))
    n = sum(1 for v in old.values() if v[1] > 0 and v[0] >= 100)
    return {"ok": True, "msg": "Put back the file from before the fix (%d unlocked). The guard will leave that unlock burst alone." % n}


# ---------------------------------------------------------------- VISE car-hook fix

VISE_SUBMIT = '"scan": "41 56 56 57 53 48 81 EC 68 08 00 00 C5 78 29 BC 24 50 08'
VISE_BLOCK = '"scan": "0F 0B 0F 0B 0F 0B 0F 0B 41 56 56 57 53 48 81 EC 68 08 00 00 C5 78 29 BC 24 50 08'


def vise_profile(paths):
    return os.path.join(paths["runner"], "profiles", "1.0.2.1.json") if paths.get("runner") else ""


def vise_profile_patched(paths):
    try:
        with open(vise_profile(paths), encoding="utf-8") as f:
            t = f.read()
    except OSError:
        return True
    return VISE_BLOCK in t or VISE_SUBMIT not in t


def vise_fix():
    paths = load_tracked()["paths"]
    p = vise_profile(paths)
    if not p:
        return {"ok": False, "msg": need_folder("runner")}
    if not os.path.exists(p):
        return {"ok": False, "msg": "No VISE profile at " + p}
    with open(p, encoding="utf-8") as f:
        t = f.read()
    if VISE_BLOCK in t:
        return {"ok": True, "msg": "Already applied: VISE leaves the game's car-creation code to SixM."}
    if t.count(VISE_SUBMIT) != 1:
        return {"ok": False, "msg": "This VISE version's profile looks different, so the fix doesn't fit it. Nothing changed."}
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(BACKUPS, "vise-profile")
    os.makedirs(bdir, exist_ok=True)
    shutil.copy2(p, os.path.join(bdir, "1.0.2.1-%s.json" % stamp))
    t = t.replace(VISE_SUBMIT, VISE_BLOCK)
    json.loads(t)  # still valid JSON
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(t)
    return {"ok": True, "msg": "Applied: VISE skips its car hook, so SixM can register your cars. (Restart the game if it's open.)"}


# ---------------------------------------------------------------- Vodka car support (car packs)
# Car packs (cars\<pack>\patches.txt) need a feature Vodka doesn't have on its own: patches\vodka-*-car-packs.patch
# (rpf_patch in larp-hle's dstorage.rs; GPL-3.0-or-later like Vodka itself, see patches\README.md).
# A Vodka update rebuilds it without that, and every car pack then shows its stock car. This puts it back:
# apply the saved change to Vodka's source, build into a separate folder, put the source back as it was (so
# the launcher's own updates are never blocked by a changed file), back up vodka.exe, and swap the new one in.
VODKA_CARS_PATCH = os.path.join(HERE, "patches", "vodka-0.8.1-car-packs.patch")
VODKA_CARS_BUILD = os.path.join(DATA, "build", "vodka-car-support")   # cargo's build folder (a few GB; reused, so rebuilds are quicker)
VODKA_CARS_LOG = os.path.join(STATE, "vodka-car-support-build.log")
VODKA_EXE_BACKUPS = os.path.join(STATE, "vodka-backups")


def _vodka_source(paths):
    """The Vodka source tree (Settings > Folders, or the one the runner …\\vodka\\target\\release was built in), or None."""
    own = paths.get("runner_source")
    if own and os.path.isfile(os.path.join(own, "Cargo.toml")) and os.path.isdir(os.path.join(own, ".git")):
        return own
    if not paths.get("runner"):
        return None
    run = os.path.normpath(paths.get("runner", ""))
    src = os.path.dirname(os.path.dirname(run))
    if os.path.basename(os.path.dirname(run)).lower() == "target" and \
            os.path.isfile(os.path.join(src, "Cargo.toml")) and os.path.isdir(os.path.join(src, ".git")):
        return src
    return None


def _tool(name, extra):
    found = shutil.which(name)
    if found:
        return found
    for c in extra:
        if os.path.isfile(c):
            return c
    return None


def vodka_cars_status():
    paths = load_tracked()["paths"]
    packs = [m["name"] for m in load_tracked()["mods"] if (m.get("installer") or {}).get("kind") == "car-pack"
             and mod_state(m, paths) == "on"]
    return {"on": vodka_has_cars(paths), "vodka": is_vodka(paths), "packs": packs, "source": _vodka_source(paths) if is_vodka(paths) else None,
            "log": VODKA_CARS_LOG if os.path.exists(VODKA_CARS_LOG) else None}


VODKA_CARS_SEEN = os.path.join(STATE, "vodka-car-support-seen.json")


def vodka_cars_alert():
    """A warning the first time Orion sees a vodka.exe without car support while car packs are on (once per vodka.exe:
    a Vodka update). None when there's nothing new to say."""
    paths = load_tracked()["paths"]
    exe = in_folder(paths, "runner", "vodka.exe")
    try:
        st = os.stat(exe)
    except OSError:
        return None
    key = "%d-%d" % (st.st_size, int(st.st_mtime))
    seen = load_json(VODKA_CARS_SEEN, {})
    if seen.get("exe") == key:
        return None
    c = vodka_cars_status()
    save_json(VODKA_CARS_SEEN, {"exe": key, "on": c["on"], "when": now_iso()})
    if c["on"] or not c["packs"]:
        return None
    return {"packs": c["packs"],
            "msg": "Vodka was updated and lost car support: %s now show%s the stock car%s. Close the game and press "
                   "Restore car support (in My mods or Settings)." % (", ".join(c["packs"]), "s" if len(c["packs"]) == 1 else "",
                                                                      "" if len(c["packs"]) == 1 else "s")}


def vodka_cars_restore(progress=None, force=False, swap=True):
    """Rebuild Vodka with car-pack support and swap it in (game closed). force: rebuild even if it has it now;
    swap=False: build and check only (vodka.exe untouched)."""
    paths = load_tracked()["paths"]
    if swap and game_running():
        return {"ok": False, "msg": "Close the game first: Vodka can't be swapped while it runs."}
    if not paths.get("runner"):
        return {"ok": False, "msg": need_folder("runner")}
    if not is_vodka(paths):
        return {"ok": False, "msg": "This is only for Vodka, and your main launcher is %s. Nothing changed." % main_name(paths)}
    if vodka_has_cars(paths) and not force:
        return {"ok": True, "msg": "Car support is already on: nothing to do."}
    src = _vodka_source(paths)
    if not src:
        return {"ok": False, "msg": "Couldn't find Vodka's source folder next to the runner (%s). Nothing changed." % paths.get("runner")}
    git = _tool("git", [r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files\Git\bin\git.exe"])
    cargo = _tool("cargo", [os.path.join(os.path.expanduser("~"), ".cargo", "bin", "cargo.exe")])
    if not git or not cargo:
        return {"ok": False, "msg": "Needs %s to rebuild Vodka. Nothing changed." % " and ".join(
            n for n, t in (("Git", git), ("Rust (cargo)", cargo)) if not t)}
    if not os.path.isfile(VODKA_CARS_PATCH):
        return {"ok": False, "msg": "The saved Vodka change is missing (%s). Nothing changed." % VODKA_CARS_PATCH}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def g(*a):
        return subprocess.run([git, "-C", src] + list(a), capture_output=True, text=True, creationflags=flags)

    _p(progress, "Applying the car-pack patch to Vodka's source...")
    applied_here = False
    if g("apply", "--check", VODKA_CARS_PATCH).returncode == 0:
        r = g("apply", VODKA_CARS_PATCH)
        if r.returncode:
            return {"ok": False, "msg": "Couldn't apply the change (%s). Nothing changed." % short_err(r.stderr.strip())}
        applied_here = True
    elif g("apply", "--check", "-R", VODKA_CARS_PATCH).returncode != 0:
        return {"ok": False, "msg": "This Vodka version changed too much for the car-pack patch to fit, so Vodka was left "
                                    "alone. Car packs show their stock cars until the patch is updated for this Vodka version."}
    try:
        _p(progress, "Building Vodka (about 10 minutes)...")
        env = dict(os.environ, RUSTFLAGS="-C target-cpu=x86-64-v3",
                   CARGO_TARGET_DIR=VODKA_CARS_BUILD)
        os.makedirs(STATE, exist_ok=True)
        with open(VODKA_CARS_LOG, "w", encoding="utf-8", errors="replace") as log:
            proc = subprocess.Popen([cargo, "build", "--release", "--locked", "-p", "larp"], cwd=src, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                    creationflags=flags)
            for line in proc.stdout:
                log.write(line)
                t = line.strip()
                if t.startswith(("Compiling", "Finished")):
                    _p(progress, "Building Vodka: " + t[:80])
            rc = proc.wait()
        if rc:
            return {"ok": False, "msg": "The Vodka build failed, so Vodka was left alone. The build log is in %s." % VODKA_CARS_LOG}
    finally:
        if applied_here:
            g("apply", "-R", VODKA_CARS_PATCH)   # the source goes back as the launcher left it
    new = os.path.join(env["CARGO_TARGET_DIR"], "release", "vodka.exe")
    with open(new, "rb") as f:
        if VODKA_CARS_MARK not in f.read():
            return {"ok": False, "msg": "The new build doesn't have car support (unexpected), so Vodka was left alone."}
    if not swap:
        return {"ok": True, "msg": "Built and checked (vodka.exe not swapped): " + new}
    if game_running():
        return {"ok": False, "msg": "The game started during the build, so Vodka wasn't swapped. Close it and press Restore again (it'll be quick)."}
    exe = os.path.join(paths["runner"], "vodka.exe")
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(VODKA_EXE_BACKUPS, exist_ok=True)
    back = os.path.join(VODKA_EXE_BACKUPS, "vodka-%s.exe" % ts)
    shutil.copy2(exe, back)
    olds = sorted(f for f in os.listdir(VODKA_EXE_BACKUPS) if f.startswith("vodka-") and f.endswith(".exe"))
    for f in olds[:-3]:   # keep the last three
        os.remove(os.path.join(VODKA_EXE_BACKUPS, f))
    shutil.copy2(new, exe + ".new")
    os.replace(exe + ".new", exe)
    # the game reads its replacement shaders from release\shader-replace (the launcher's copy, refreshed only by a
    # successful launcher build): bring the ones this source built along, or 0.9 lighting breaks on 0.8 shaders
    built = os.path.join(src, "target", "shader-replace")
    live = os.path.join(paths["runner"], "shader-replace")
    if os.path.isdir(built) and os.path.isdir(live):
        shutil.copytree(live, os.path.join(VODKA_EXE_BACKUPS, "shader-replace-%s" % ts))
        for f in os.listdir(built):
            if os.path.isfile(os.path.join(built, f)):
                shutil.copy2(os.path.join(built, f), os.path.join(live, f))
    _VODKA_CARS.clear()
    ok = vodka_has_cars(paths)
    _history("Vodka car support restored (old vodka.exe kept as %s)" % back)
    return {"ok": ok, "msg": ("Car support is back: car packs work next time the game starts. The old vodka.exe is kept in %s." % back)
                             if ok else "Swapped, but the check failed. The old vodka.exe is in %s: copy it back if the game misbehaves." % back}


# ---------------------------------------------------------------- command line (and the HTML reports)

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>{title}</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;background:#15171c;color:#e6e6e6;margin:24px;max-width:1100px}}
h1{{font-size:22px;margin:0 0 4px}} h2{{font-size:17px;margin:26px 0 8px;color:#f0c46c}}
.sub{{color:#9aa0aa;margin-bottom:16px}} a{{color:#7fb6ff}}
table{{border-collapse:collapse;width:100%}} th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #2b2f38;vertical-align:top}}
th{{color:#9aa0aa;font-weight:600;font-size:13px}}
.ok{{color:#7ad48a}} .up{{color:#ffb454;font-weight:700}} .watch{{color:#9aa0aa}} .bad{{color:#ff6b6b;font-weight:700}}
.card{{background:#1d2027;border:1px solid #2b2f38;border-radius:8px;padding:12px 14px;margin:8px 0}}
.card b{{font-size:15px}} .meta{{color:#9aa0aa;font-size:12px;margin-top:4px}} .new{{background:#f0c46c;color:#111;border-radius:4px;padding:1px 6px;font-size:11px;margin-left:6px}}
.tags{{color:#8b93a1;font-size:12px}} details summary{{cursor:pointer;color:#9aa0aa;margin:14px 0 6px}} .note{{color:#9aa0aa;font-size:13px}}
details.more summary{{margin:0;list-style:none}} details.more summary::-webkit-details-marker{{display:none}} details.more .tg{{color:#7fb6ff;margin-left:4px}}
details.more .tg::before{{content:"Show details"}} details.more[open] .tg::before{{content:"Hide"}} details.more[open] .ell{{display:none}} details.more .rest{{margin-top:3px;overflow-wrap:anywhere}}
</style></head><body>{body}</body></html>"""


def note_html(text, cls="meta"):
    """A long note for the reports: the first sentence (or about 120 characters) shows, the rest folds under
    "Show details" (same rule as noteBlock in app\\index.html; the text itself is unchanged)."""
    t = (text or "").strip()
    if not t:
        return ""
    if len(t) <= 160:
        return "<div class='%s'>%s</div>" % (cls, esc(t))
    cut, mid = -1, False
    for m in re.finditer(r"[.!?](?=\s)", t):
        if m.start() + 1 > 160:
            break
        if m.start() + 1 >= 30:
            cut = m.start() + 1
            break
    if cut < 0:
        cut = t.rfind(" ", 0, 121)
        cut, mid = (cut if cut >= 60 else 120), True
    return ("<details class='more %s'><summary>%s%s<span class='tg'></span></summary><div class='rest'>%s</div></details>"
            % (cls, esc(t[:cut]), "<span class='ell'>…</span>" if mid else "", esc(t[cut:].strip())))


def write_report(name, title, body):
    path = os.path.join(REPORTS, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(PAGE.format(title=esc(title), body=body))
    return path


def cmd_updates(args):
    res = check_updates(lambda m: print("  " + m))
    print()
    for r in res["rows"]:
        print("  %-28s %-34s latest %-24s %s" % (r["name"], r["installed"][:34], (r["latest"] or "-")[:24], r["status"]))
        if r["note"]:
            print("  %28s %s" % ("", r["note"]))
    ach = ach_status()
    print("\nAchievements: %d unlocked%s" % (ach["unlocked"], ", mass unlock found: run 'gta6tools.py achievements fix'" if ach["bursts"] else ""))
    stamp = dt.datetime.now().strftime("%b %d, %Y %I:%M %p")
    body = ["<h1>GTA 6 mod updates</h1><div class='sub'>Checked %s</div><table>" % esc(stamp),
            "<tr><th>Mod</th><th>On this PC</th><th>Newest release</th><th>Status</th><th>How to update</th></tr>"]
    for r in res["rows"]:
        latest = ("<a href='%s'>%s</a><div class='meta'>%s</div>" % (esc(r["url"]), esc(r["title"]), esc(local_date(r["date"])))) if r["url"] else "-"
        note = note_html(r["note"], "meta bad")
        body.append("<tr><td><b>%s</b></td><td>%s%s</td><td>%s</td><td class='%s'>%s</td><td class='note'>%s</td></tr>"
                    % (esc(r["name"]), esc(r["installed"]), note, latest, r["cls"], esc(r["status"]), esc(r["how"])))
    body.append("</table>")
    path = write_report("updates.html", "GTA 6 mod updates", "".join(body))
    print("Report: " + path)
    if "--no-open" not in args:
        open_file(path)


def cmd_newmods(args):
    res = find_mods(lambda m: print("  " + m))
    gp = [x for x in res["items"] if x["cat"] == "gameplay"]
    new_gp = [x for x in gp if x["new"]]
    if res["first_run"]:
        print("\nFirst run: %d gameplay mods found (all marked as seen now)." % len(gp))
    else:
        print("\nNew gameplay mods since %s: %d" % (local_date(res["prev"]), len(new_gp)))
        for x in new_gp:
            print("  + %s by %s: %s" % (x["name"], x["owner"], x["description"][:80]))
    for p in res["problems"]:
        print("  ! " + p)

    def card(x):
        tag = "<span class='new'>NEW</span>" if x["new"] and not res["first_run"] else ""
        return ("<div class='card'><b><a href='%s'>%s</a></b>%s<div>%s</div><div class='meta'>by %s · %s · updated %s · %s stars</div></div>"
                % (esc(x["url"]), esc(x["name"]), tag, esc(x["description"]), esc(x["owner"]), x["source"],
                   esc(local_date(x["updated"])), x["stars"]))
    body = ["<h1>GTA 6 gameplay mods</h1>"]
    labels = {"gameplay": "Gameplay", "qol": "Quality of life, audio and visuals", "menu": "Menus and trainers",
              "multiplayer": "Multiplayer", "tool": "Tools, loaders and editors", "other": "Other"}
    for k in CATEGORIES:
        xs = sorted((x for x in res["items"] if x["cat"] == k), key=lambda x: not x["new"])
        if xs:
            body.append(("<h2>%s (%d)</h2>%s" if k == "gameplay" else "<details><summary>%s: %d</summary>%s</details>")
                        % (labels[k], len(xs), "".join(card(x) for x in xs)))
    path = write_report("new-mods.html", "GTA 6 gameplay mods", "".join(body))
    print("Report: " + path)
    if "--no-open" not in args:
        open_file(path)


def cmd_runners(args):
    res = runner_news(lambda m: print("  " + m))
    print()
    for r in res["runners"]:
        rel = r["release"] or {}
        print("  %-22s %-40s %s  lab %s  testers %s%s" % (r["name"][:22], (rel.get("title") or r["error"] or "-")[:40],
                                                        local_date(rel.get("date")), r["lab"], r["testers"], "  (yours)" if r["yours"] else ""))


def cmd_achievements(args):
    sub = args[0] if args else ""
    if sub == "fix":
        r = ach_fix()
        print(r["msg"])
        if r.get("backup"):
            print("Before-fix copy: " + r["backup"])
        return
    if sub == "undo":
        print(ach_undo()["msg"])
        return
    s = ach_status()
    print("Achievements: %d unlocked, %d in progress (%s)" % (s["unlocked"], s["in_progress"], s["path"]))
    for b in s["bursts"]:
        print("  mass unlock: %d at once on %s" % (b["count"], local_date(b["when"])))
    if s["bursts"]:
        print("\nRun 'gta6tools.py achievements fix' (game closed) to undo the mass unlock.")


def cmd_paths(args):
    if args[:1] == ["detect"]:
        print(detect_apply()["msg"])
    elif args[:1] == ["set"] and len(args) >= 2:
        print(set_path(args[1], " ".join(args[2:]))["msg"])
        return
    v = paths_view()
    print("Data folder: %s\n" % v["data"])
    for f in v["fields"]:
        print("  %-17s %-5s %s\n  %17s       %s" % (f["key"], f["state"], f["used"] or "-", "", f["msg"]))
    if v["first_run"]:
        print("\nNot set up yet: run  gta6tools.py paths detect  or open Orion and use Settings > Folders.")


def cmd_badges(args):
    if args[:1] == ["rebuild"]:
        r = storetex_sync(print, force=True)
        print(r["msg"] or "Badge textures: no car pack that's on has any, and Orion has no store in the loader's rpf folder.")
        sys.exit(0 if r["ok"] else 1)
    data = load_tracked()
    view = storetex_view(data)
    if not view:
        print("No installed full-detail car pack has badge textures (store_textures).")
    for n, b in sorted(view.items()):
        print("  %-40s %d decal%s in %s  %s" % (n, b["count"], "" if b["count"] == 1 else "s", ", ".join(b["stores"]), b["state"] or "off"))
    rec = load_json(STORETEX_OWNED, None) or {}
    for s, o in sorted((rec.get("stores") or {}).items()):
        print("Orion's rebuilt %s (%s): %s" % (s, ", ".join(o.get("packs") or []), o.get("built")))
    print("A rebuild is %sneeded." % ("" if storetex_pending(data) else "not "))


def cmd_cars_check(args):
    r = car_files_check(fix="--fix" in args, progress=print)
    for p in r.get("packs") or []:
        print("  %-48s %-6s %4d files  %s" % (p["name"][:48], p.get("state") or "-", p["files"], "missing" if p.get("missing")
                                              else "%d bad" % len(p["bad"]) if p["bad"] else "ok"))
        for c in p["bad"]:
            print("      %-5s %s: %s" % (c["level"], c.get("rel") or c["file"], c["why"]))
    for f in r.get("fixed") or []:
        print("  padded " + f)
    print(r["msg"])
    sys.exit(0 if r["ok"] else 1)


def cmd_zft_check(args):
    bad = 0
    for a in args:
        c = zft_layout_check(a)
        bad += c["level"] != "ok"
        print("%-5s %s  virt %s (stock %s)  phys %s (stock %s)%s" % (
            c["level"], a, hex(c["virt"]) if c["virt"] is not None else "-", hex(c["stock_virt"]) if c["stock_virt"] is not None else "?",
            hex(c["phys"]) if c["phys"] is not None else "-", hex(c["stock_phys"]) if c["stock_phys"] is not None else "?",
            "  " + c["why"] if c["why"] else ""))
    sys.exit(1 if bad else 0)


# ---------------------------------------------------------------------------------------------------------------
# Read-time patch mods, the loaders that fight over the game, and the combined set
# ---------------------------------------------------------------------------------------------------------------
# Vodka keeps decoded dstorage reads in vodka\cache\dstorage keyed by a file's path, size and write time, not by the
# bytes it read. Mods that change bytes at read time (Real Car Logos' carswap.dll, s21carloader.dll,
# Czft's carloader.dll pictures) don't touch the game files, so a decode cached under one set of them is served under
# another, which can crash the game. Orion moves the cache aside whenever that set changes, keeping one older copy.
READ_PATCH_DLLS = ("carswap.dll", "s21carloader.dll", "carloader.dll")
READ_PATCH_SERVED = {"carswap.dll": (("carswap", ".carpatch"),), "s21carloader.dll": (("s21carloader\\cache", ".carpatch"),),
                     "carloader.dll": (("carloader", ""),)}
DSTORAGE_LOG = os.path.join(STATE, "dstorage-rotations.log")
COMBO_NAME = "Combined car patches"
COMBO_STATE = os.path.join(STATE, "combined-car-patches.json")


def _cache_home(paths):
    """The folder with the main launcher's cache\\dstorage, or "" for one that keeps no such cache."""
    if is_vodka(paths):
        mods = in_folder(paths, "larp_mods")
        return os.path.dirname(mods) if mods else ""
    keeps, home = launchers()[main_id(paths)]["cache"], main_home(paths)
    return home if keeps or keeps is None and os.path.isdir(os.path.join(home, "cache", "dstorage")) else ""


def read_patch_fingerprint(paths):
    """(fingerprint, inputs): every read-time patch DLL that is on, and the files it serves (name, size, write time)."""
    mods = in_folder(paths, "larp_mods")
    items = []
    if not mods or not os.path.isdir(mods):
        return None, items
    for dll in READ_PATCH_DLLS:
        p = os.path.join(mods, dll)
        if not os.path.isfile(p):
            continue
        st = os.stat(p)
        items.append([dll, st.st_size, int(st.st_mtime)])
        for sub, ext in READ_PATCH_SERVED[dll]:
            d = os.path.join(mods, sub)
            if os.path.isdir(d):
                for n in sorted(os.listdir(d)):
                    q = os.path.join(d, n)
                    if os.path.isfile(q) and n.lower().endswith(ext) and not n.lower().endswith(".log"):
                        st = os.stat(q)
                        items.append([sub + "\\" + n, st.st_size, int(st.st_mtime)])
    for n in sorted(os.listdir(mods)):  # s21 cars: <mods>\<car>.dll beside <mods>\<car>\s21car.json
        if n.lower().endswith(".dll") and os.path.isfile(os.path.join(mods, n[:-4], "s21car.json")):
            items.append(["car:" + n, 0, 0])
    return hashlib.sha256(json.dumps(items).encode()).hexdigest()[:16], items


def _dstorage_log(msg):
    os.makedirs(STATE, exist_ok=True)
    with open(DSTORAGE_LOG, "a", encoding="utf-8") as f:
        f.write("%s  %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))


def dstorage_status(paths=None):
    paths = paths if paths is not None else load_tracked()["paths"]
    home = _cache_home(paths)
    rec = load_json(os.path.join(home, "cache", "dstorage-profile.json"), None) if home else None
    fp, items = read_patch_fingerprint(paths)
    prev = sorted(n for n in os.listdir(os.path.join(home, "cache")) if n.startswith("dstorage.prev-")) \
        if home and os.path.isdir(os.path.join(home, "cache")) else []
    return {"fingerprint": fp, "cache_built_under": (rec or {}).get("fingerprint"), "match": bool(rec) and rec.get("fingerprint") == fp,
            "inputs": items, "older_kept": prev, "log": DSTORAGE_LOG}


def dstorage_sync(paths=None, why=""):
    """After read-patch mods changed: move the launcher's dstorage cache aside (one older copy kept, the one before it removed)
    so the game decodes afresh. Returns a sentence for the user, or "" when nothing had to change. Game must be closed."""
    paths = paths if paths is not None else load_tracked()["paths"]
    home = _cache_home(paths)
    if not home or not os.path.isdir(home):
        return ""
    cache_dir = os.path.join(home, "cache")
    cache, rec_path = os.path.join(cache_dir, "dstorage"), os.path.join(cache_dir, "dstorage-profile.json")
    fp, items = read_patch_fingerprint(paths)
    if fp is None:
        return ""
    rec = load_json(rec_path, None)
    if rec and rec.get("fingerprint") == fp:
        return ""
    if game_running():
        _dstorage_log("NOT rotated (game running) fp %s -> %s%s" % ((rec or {}).get("fingerprint"), fp, " (%s)" % why if why else ""))
        return " %s's cache" % main_name(paths) + " still has reads from the old patch set: close the game, then run 'py gta6tools.py dstorage sync' to clear it."
    if not rec:  # first sight: Orion doesn't know what the cache was built under, so it starts fresh once
        old = "unknown"
    else:
        old = rec["fingerprint"]
    moved = ""
    if os.path.isdir(cache) and os.listdir(cache):
        for n in os.listdir(cache_dir):  # one older cache is kept: the one before it goes
            if n.startswith("dstorage.prev-"):
                shutil.rmtree(os.path.join(cache_dir, n), ignore_errors=True)
                _dstorage_log("removed the older cache %s" % n)
        moved = "dstorage.prev-%s-%s" % (old, dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.rename(cache, os.path.join(cache_dir, moved))
    os.makedirs(cache_dir, exist_ok=True)   # (a runner that never made a cache yet)
    save_json(rec_path, {"fingerprint": fp, "when": now_iso(), "why": why, "inputs": items})
    _dstorage_log("rotated: cache built under %s -> %s for %s%s" % (old, moved or "(no cache to move)", fp, " (%s)" % why if why else ""))
    _history("%s dstorage cache %s (read-patch mods changed%s)" % (main_name(paths), "moved to " + moved if moved else "marked fresh", ": " + why if why else ""))
    return (" %s's file cache was moved aside (%s) because the read-patch mods changed, so the first load builds it"
            " again and takes longer." % (main_name(paths), moved)) if moved else ""


# -- install guard: loaders that would switch the car packs off --------------------------------------------------
def _hookscan():
    import hookscan
    return hookscan


def _mods_on_scan(paths, skip=()):
    """hookscan of every DLL that is on in the mods folder (not .off), minus the names in skip."""
    mods = in_folder(paths, "larp_mods")
    out = []
    if not mods or not os.path.isdir(mods):
        return out
    hs = _hookscan()
    for n in sorted(os.listdir(mods)):
        if n.lower().endswith(".dll") and n.lower() not in skip:
            try:
                r = hs.scan(os.path.join(mods, n))
            except OSError:
                r = None
            if r:
                out.append(r)
    return out


def loader_guard(root, files, data, target=None, dest=None):
    """(notes, hold): what the DLL/ASI files of a mod would do to the loaders that are on. hold is the reason the
    install needs a second yes (it would switch something off), or None."""
    paths = data["paths"]
    hs = _hookscan()
    mods = in_folder(paths, "larp_mods")
    kinds = {}
    for f in files:
        if f.lower().endswith((".dll", ".asi")):
            try:
                r = hs.scan(os.path.join(root, *f.split("/")))
            except OSError:
                r = None
            if r and r["findings"]:
                kinds[f] = {x["kind"] for x in r["findings"]}
    if not kinds:
        return [], None
    # what this mod replaces is not "another" loader (an update of the same mod)
    own = {f.rsplit("/", 1)[-1].lower() for f in files}
    if target:
        tm = next((m for m in data["mods"] if m["name"] == target), {})
        own |= {os.path.basename(expand(x, paths)).lower() for x in (tm.get("toggle") or {}).get("files", [])}
        own |= {os.path.basename(expand(tm.get("installed", {}).get("path", ""), paths)).lower()} - {""}
    on = _mods_on_scan(paths, skip=own)
    on_kinds = {r["file"]: {x["kind"] for x in r["findings"]} for r in on}
    notes, holds = [], []
    streams = [m["name"] for m in data["mods"] if _car_kind(m) == "car-stream" and mod_state(m, paths) == "on"]
    loader_on = any("stream-loader" in k for k in on_kinds.values())
    for f, k in sorted(kinds.items()):
        n = f.rsplit("/", 1)[-1]
        if "stream-hook" in k and "stream-loader" not in k:
            if loader_on:
                holds.append("%s hooks the game's streamed-file register, which the vicerpf_mods loader has to find untouched: "
                             "with both in, the loader turns loose car files off, so %s show%s the stock car%s"
                             "." % (
                                 n, ", ".join(streams[:4]) + (" and %d more" % (len(streams) - 4) if len(streams) > 4 else "")
                                 if streams else "your full-detail car packs and Two-Car Garages", "s" if len(streams) == 1 else "",
                                 "" if len(streams) == 1 else "s"))
            else:
                notes.append("%s hooks the game's streamed-file register: if the vicerpf_mods loader goes back in, one of "
                             "the two stops working." % n)
        if "read-hook" in k:
            others = [x for x, ok in on_kinds.items() if "read-hook" in ok]
            if others:
                holds.append("%s and %s both serve .carpatch patches by taking over the game's file reads; only the one "
                             "loaded last works, so the other's patches stop (the s21 CarLoader / Real Car Logos clash). "
                             "Orion's %s set runs both mods' patches through one engine instead." % (n, " and ".join(others), COMBO_NAME.lower()))
            if os.path.isfile(COMBO_STATE) and (load_json(COMBO_STATE, {}) or {}).get("active") and n.lower() != "carswap.dll":
                holds.append("The %s set is on, and it needs carswap.dll to be the only read-patch engine." % COMBO_NAME.lower())
            notes.append("%s changes game bytes as they are read: Orion moves %s's file cache aside after installing it, "
                         "so the first load is slower." % (n, main_name(paths)))
    return notes, (" ".join(holds) or None)


# -- the combined car patches set (combined-patches\compose_run.py builds it; this puts it in and takes it out) --------
def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(16 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _carpatch_snapshot(folder):
    return {n: _sha256_file(os.path.join(folder, n)) for n in sorted(os.listdir(folder)) if n.lower().endswith(".carpatch")} \
        if os.path.isdir(folder) else {}


def combo_status(paths=None):
    """On/off, and whether a game file the set was built on changed since (an in-place patch): then the loader would
    leave some of its files unused and the add-on cars would be half there, so it must be rebuilt or turned off."""
    st = load_json(COMBO_STATE, None) or {}
    stale = []
    if st.get("active"):
        paths = paths if paths is not None else load_tracked()["paths"]
        plan = load_json(os.path.join(st.get("staged", ""), "compose.json"), None) or {}
        for rel, (size, mt) in (plan.get("game_files") or {}).items():
            try:
                s = os.stat(os.path.join(paths.get("game", ""), rel))
                if s.st_size != size or s.st_mtime_ns != mt:
                    stale.append(rel)
            except OSError:
                stale.append(rel)
    msg = ("%s is ON (since %s, set %s)." % (COMBO_NAME, st.get("when"), st.get("staged")) if st.get("active") else "%s is off." % COMBO_NAME)
    if stale:
        msg += (" WARNING: %s changed since the set was built, so the add-on cars are only half there: don't spawn them. "
                "Rebuild the set (combined-patches\\compose_run.py) or turn it off." % ", ".join(stale))
    return {"ok": not stale, "active": bool(st.get("active")), "stale": stale, "state": st, "msg": msg}


def combo_check(staged, data=None):
    """Can the staged combined set go in as it is? {"ok", "msg", "problems", "plan"} - changes nothing."""
    data = data or load_tracked()
    paths = data["paths"]
    probs = []
    plan = load_json(os.path.join(staged, "compose.json"), None)
    ver = load_json(os.path.join(staged, "verify.json"), None)
    if not plan or not ver:
        return {"ok": False, "msg": "No combined set in %s (compose.json and verify.json)." % staged, "problems": []}
    if not (plan.get("verify") or {}).get("pass") or not ver.get("pass"):
        probs.append("its offline check failed (see verify.json): it isn't installable")
    mods = in_folder(paths, "larp_mods")
    cs = os.path.join(mods, "carswap")
    if (load_json(COMBO_STATE, None) or {}).get("active"):
        probs.append("a combined set is already on: turn it off first")
    if not os.path.isfile(os.path.join(mods, "carswap.dll")):
        probs.append("Real Car Logos' carswap.dll isn't on (the set runs through it)")
    for other in ("s21carloader.dll", "carloader.dll"):
        if os.path.isfile(os.path.join(mods, other)):
            probs.append("%s is on: it takes over the same reads, so switch it off first" % other)
    for a in plan["adds"]:
        p = os.path.join(staged, a["file"])
        if not os.path.isfile(p) or _sha256_file(p) != a["sha256"]:
            probs.append("%s isn't the file the check passed" % a["file"])
        if os.path.exists(os.path.join(cs, a["file"])):
            probs.append("carswap already has a %s" % a["file"])
    now = _carpatch_snapshot(cs)
    if now != plan.get("base_snapshot"):
        changed = sorted(set(now) ^ set(plan.get("base_snapshot") or {}) | {n for n in now if (plan.get("base_snapshot") or {}).get(n) not in (None, now[n])})
        probs.append("Real Car Logos' patches changed since the set was built (%s): build it again" % ", ".join(changed[:4]))
    game = paths.get("game", "")
    for rel, (size, mt) in (plan.get("game_files") or {}).items():
        p = os.path.join(game, rel)
        try:
            st = os.stat(p)
        except OSError:
            probs.append("game file %s is gone" % rel)
            continue
        if st.st_size != size or st.st_mtime_ns != mt:
            probs.append("game file %s changed since the set was built (an in-place patch?): build it again" % rel)
    ok = not probs
    return {"ok": ok, "problems": probs, "plan": plan,
            "msg": ("Ready: %d files go into carswap, %d of Real Car Logos' move to mod-backups." % (len(plan["adds"]), len(plan["replaces"]))
                    if ok else "Can't put the combined set in: " + "; ".join(probs) + ".")}


def combo_apply(staged):
    """Put the staged combined set in: the Logos patches it replaces move to mod-backups (kept byte-exact), its files go
    into carswap, Vodka's cache is moved aside. Exactly undone by combo_revert()."""
    if game_running():
        return {"ok": False, "msg": "Close the game first."}
    with FILE_LOCK:
        data = load_tracked()
        paths = data["paths"]
        chk = combo_check(staged, data)
        if not chk["ok"]:
            return chk
        plan = chk["plan"]
        cs = in_folder(paths, "larp_mods", "carswap")
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        store = os.path.join(expand("{mod_backups}", paths), "combined-car-patches", ts)
        os.makedirs(os.path.join(store, "originals"))
        before = _carpatch_snapshot(cs)
        save_json(os.path.join(store, "before.json"), before)
        done = []
        try:
            for r in plan["replaces"]:
                a, b = os.path.join(cs, r["file"]), os.path.join(store, "originals", r["file"])
                if before.get(r["file"]) != r["sha256"]:
                    raise RuntimeError("%s isn't the file the set was built on" % r["file"])
                os.replace(a, b)
                done.append(("move", a, b))
            for x in plan["adds"]:
                b = os.path.join(cs, x["file"])
                shutil.copy2(os.path.join(staged, x["file"]), b)
                done.append(("copy", None, b))
                if _sha256_file(b) != x["sha256"]:
                    raise RuntimeError("the copy of %s doesn't match" % x["file"])
        except Exception as e:
            for kind, a, b in reversed(done):
                try:
                    os.remove(b) if kind == "copy" else os.replace(b, a)
                except OSError:
                    pass
            back = _carpatch_snapshot(cs) == before
            return {"ok": False, "msg": "Nothing changed (%s)%s." % (short_err(e), "" if back else "; carswap isn't as it was: reinstall Real Car Logos")}
        st = {"active": True, "when": now_iso(), "staged": staged, "store": store, "cars": (plan.get("verify") or {}).get("cars"),
              "adds": plan["adds"], "replaces": plan["replaces"]}
        save_json(COMBO_STATE, st)
        save_json(os.path.join(store, "state.json"), st)
        _history("%s on: %d files into carswap, %d Real Car Logos patches kept in %s" % (COMBO_NAME, len(plan["adds"]), len(plan["replaces"]), store))
        extra = dstorage_sync(paths, why=COMBO_NAME + " on")
    return {"ok": True, "msg": "%s is on: %s ride on Real Car Logos' engine. It takes effect next time the game starts.%s" % (
        COMBO_NAME, ", ".join(st["cars"] or []) or "the add-on cars", extra)}


def combo_revert():
    """Take the combined set out: carswap goes back to exactly the files (and bytes) it had before."""
    if game_running():
        return {"ok": False, "msg": "Close the game first."}
    with FILE_LOCK:
        st = load_json(COMBO_STATE, None) or {}
        if not st.get("active"):
            return {"ok": True, "msg": "%s is already off." % COMBO_NAME}
        paths = load_tracked()["paths"]
        cs = in_folder(paths, "larp_mods", "carswap")
        store = st["store"]
        before = load_json(os.path.join(store, "before.json"), None)
        if before is None:
            return {"ok": False, "msg": "Nothing changed: the record of carswap before the set (%s) is missing." % store}
        for x in st["adds"]:
            p = os.path.join(cs, x["file"])
            if not os.path.isfile(p) or _sha256_file(p) != x["sha256"]:
                return {"ok": False, "msg": "Nothing changed: carswap\\%s isn't the set's file any more." % x["file"]}
        for r in st["replaces"]:
            p = os.path.join(store, "originals", r["file"])
            if not os.path.isfile(p) or _sha256_file(p) != r["sha256"]:
                return {"ok": False, "msg": "Nothing changed: the kept original %s is missing or changed." % r["file"]}
            if os.path.exists(os.path.join(cs, r["file"])):
                return {"ok": False, "msg": "Nothing changed: carswap has a new %s (Real Car Logos reinstalled?): move it out first." % r["file"]}
        os.makedirs(os.path.join(store, "removed"), exist_ok=True)
        for x in st["adds"]:  # moved out, not deleted
            os.replace(os.path.join(cs, x["file"]), os.path.join(store, "removed", x["file"]))
        for r in st["replaces"]:
            os.replace(os.path.join(store, "originals", r["file"]), os.path.join(cs, r["file"]))
        after = _carpatch_snapshot(cs)
        exact = after == before
        st.update({"active": False, "reverted": now_iso(), "exact": exact})
        save_json(COMBO_STATE, st)
        save_json(os.path.join(store, "state.json"), st)
        _history("%s off: carswap %s (%s)" % (COMBO_NAME, "back exactly as before" if exact else "NOT as before", store))
        extra = dstorage_sync(paths, why=COMBO_NAME + " off")
    if not exact:
        return {"ok": False, "msg": "%s is out, but carswap doesn't match its record from before (%s): reinstall Real Car Logos." % (COMBO_NAME, store)}
    return {"ok": True, "msg": "%s is off: Real Car Logos' own patches are back, byte for byte. Sell the add-on cars and save "
                               "before this next time, or a save that has one loads to a black screen.%s" % (COMBO_NAME, extra)}


def cmd_combo(args):
    sub = args[0] if args else "status"
    if sub == "check":
        r = combo_check(args[1])
    elif sub == "on":
        r = combo_apply(args[1])
    elif sub == "off":
        r = combo_revert()
    else:
        r = combo_status()
    print(r["msg"])
    sys.exit(0 if r["ok"] else 1)


def cmd_dstorage(args):
    if args and args[0] == "sync":
        print(dstorage_sync(why="by hand").strip() or "The cache already matches the read-patch mods.")
    else:
        print(json.dumps(dstorage_status(), indent=1))


def cmd_launchers(args):
    import launchers as L
    sub = args[0] if args else ""
    r = L.make_main(args[1]) if sub == "main" and len(args) > 1 else L.undo_main() if sub == "undo" else \
        L.add(args[1], " ".join(args[2:])) if sub == "add" and len(args) > 1 else \
        L.place(args[1], args[2], " ".join(args[3:])) if sub == "set" and len(args) > 2 else \
        L.remove(args[1]) if sub == "remove" and len(args) > 1 else None
    if r:
        print(r["msg"])
        sys.exit(0 if r["ok"] else 1)
    for x in L.launchers_view()["launchers"]:
        print("%-5s %-16s %-18s %-9s %s" % ("MAIN" if x["main"] else "", x["id"], x["name"], x["version"], x["folder"] or "not found"))
        if x["folder"]:
            print("%-22s .dll mods %s | .asi mods %s | plugins and scripts %s" % ("", x["places"]["mods"], x["places"]["asi"], x["places"]["vise"]))
        for t in x.get("say") or []:
            print("%-22s %s" % ("", t))


def main():
    cmds = {"paths": cmd_paths, "launchers": cmd_launchers, "updates": cmd_updates, "newmods": cmd_newmods, "runners": cmd_runners, "achievements": cmd_achievements,
            "badges": cmd_badges, "cars-check": cmd_cars_check, "zft-check": cmd_zft_check,
            "watch": lambda a: print(watch_add(a[0] if a else "", a[1] if len(a) > 1 else "")["msg"]),
            "unwatch": lambda a: print(watch_remove(" ".join(a))["msg"]),
            "vise-fix": lambda a: print(vise_fix()["msg"]), "combo": cmd_combo, "dstorage": cmd_dstorage}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        print(__doc__)
        return
    import self_update   # Orion's own update waits until this command has ended, and nothing starts while its files are being changed
    why = self_update.command()
    if why:
        sys.exit(why)
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    cmds[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
