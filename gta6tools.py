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
  py gta6tools.py paths             show the configured folders and whether they look right
  py gta6tools.py paths detect      fill in the folders that can be found automatically
  py gta6tools.py paths set <key> <folder>   set one folder (keys: see "paths")

Your data (tracked.json, state\\, reports\\, backups\\, mod-backups\\) lives next to this file, or in the
folder the ORION_HOME environment variable names.
"""
import ctypes
import ctypes.wintypes as wt
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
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
VERSION = "1.0.0"
UA = "Orion/%s (mod update checker)" % VERSION   # generic: no personal contact details
GTAHUB = "https://git.gtahub.st"
GTA6FR = "https://gta6-mods.fr"  # a WordPress mod site: its REST list of mods, and each mod's page for the version
GTA6FR_LINK = r"https?://(www\.)?gta6-mods\.fr/(?:[a-z]{2}(?:-[a-z]{2})?/)?([a-z0-9][a-z0-9-]*)/?"
VM6 = "https://vicemods6.com"  # Vice Mods VI: its sitemap lists every mod; the mod pages carry version + dates (robots: no /api/, /files/)
VM6_LINK = r"https?://(www\.)?vicemods6\.com/mods/([^/\s#?]+)/([^/\s#?]+)"
LC = "https://libertycity.net"  # LibertyCity: the GTA 6 file listing pages carry each file's details (schema.org data)
LC_LINK = r"https?://(www\.)?libertycity\.net/files/gta-6/(\d+-[a-z0-9-]+)\.html"
PORTWATCH = "https://raw.githubusercontent.com/4lwayz/portwatch-vi/main/data/community.json"
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW: no console flashes when run from the app
RATE = {"github_remaining": None, "github_reset": None}
FILE_LOCK = threading.RLock()

for _d in (STATE, REPORTS, BACKUPS, ACH_BACKUPS):
    os.makedirs(_d, exist_ok=True)


# ---------------------------------------------------------------- helpers

def now_iso():
    return dt.datetime.now(dt.timezone.utc).isoformat()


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
        s = "HTTP %s" % e.code + (" (GitHub's hourly limit; try again later)" if e.code in (403, 429) else "")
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
        raise
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
    # Python's certificate check trips on some newer certificate chains (GTAHub's); Windows' own
    # curl.exe verifies with the Windows certificate store instead. Still a full certificate check.
    curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
    cmd = [curl, "-sS", "-f", "-L", "--max-time", "25"]
    for k, v in headers.items():
        if k != "Authorization":   # never put the token on a command line (other programs can read those)
            cmd += ["-H", "%s: %s" % (k, v)]
    out = subprocess.run(cmd + [url], capture_output=True, timeout=40, creationflags=NO_WINDOW)
    if out.returncode != 0:
        raise urllib.error.URLError("curl: " + out.stderr.decode("utf-8", "replace").strip())
    return out.stdout.decode("utf-8", "replace")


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


def game_running():
    names = process_names()
    if names is not None:
        return "vodka.exe" in names
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq vodka.exe", "/NH"], capture_output=True,
                             text=True, timeout=15, creationflags=NO_WINDOW).stdout
        return "vodka.exe" in out.lower()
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
         "check_hours": 0.5, "runner_hours": 3, "sources": {}}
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
             "date": date, "prerelease": False, "notes": notes}]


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
    """libertycity.net: the file page's name (which carries the version) and its date, as one release."""
    page = "%s/files/gta-6/%s.html" % (LC, path)
    app = next((x for x in _lc_ld(http_get(page, accept="text/html")) if x.get("@type") == "SoftwareApplication"), None)
    if not app:
        return []
    name = app.get("name") or path
    ver = pick(r"(?i)\bv?(\d+(?:\.\d+)+[a-z]?)\s*$", name)
    date = app.get("dateModified") or app.get("datePublished")
    return [{"tag": ver or (date or "?")[:10], "title": name, "url": page, "date": date, "prerelease": False,
             "notes": html_to_text(app.get("description") or "")}]


def _gta6fr_releases(slug):
    """gta6-mods.fr has no releases: the mod page's "Version" and "Updated" lines, and its newest changelog entry."""
    page = "%s/en/%s/" % (GTA6FR, slug)
    text = html_to_text(http_get(page, accept="text/html"))
    ver = pick(r"\bVersion\s+([0-9][0-9A-Za-z.\-]*)", text)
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
             "date": date, "prerelease": False, "notes": notes}]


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


def path_defaults():
    """Folders that have a sensible value without any setup."""
    return {"localappdata": os.environ.get("LOCALAPPDATA", ""), "downloads": _known_downloads(),
            "mod_backups": os.path.join(DATA, "mod-backups")}


def expand(path, paths):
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
    return os.path.join(base, *parts) if base else ""


def need_folder(key):
    label = PATH_FIELDS.get(key, (key,))[0]
    return "Set the %s in Settings > Folders first. Nothing changed." % label.lower()


# ---------------------------------------------------------------- folders (Settings > Folders, and first-run setup)
# key: (label, what it is, file or folder)
PATH_FIELDS = {
    "game": ("Game folder", "The folder with the game's files (levels.rpf is in it). Car packs are checked against it.", "dir"),
    "runner": ("Runner folder", "The folder with vodka.exe (for a launcher build: its target\\release folder). "
                                "Its mods\\, plugins\\, scripts\\ and profiles\\ folders are where most mods go.", "dir"),
    "larp_mods": ("Runner mods folder", "The folder the runner loads its own .dll mods from (SixM and the like).", "dir"),
    "achievements_dir": ("Achievements mod folder", "The achievements mod's folder (has progress.txt). Used by the achievement guard.", "dir"),
    "downloads": ("Downloads folder", "Where your browser saves files. The installer lists mods from here and picks up site downloads.", "dir"),
    "mod_backups": ("Backups folder", "Where installed mods are kept while they're off, and old versions after an update.", "dir"),
    "runner_source": ("Runner source folder", "Optional: Vodka's source (Cargo.toml, .git). Only for Restore car support; "
                                               "found next to the runner folder when it's a launcher build.", "dir"),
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
    has = lambda *n: os.path.exists(os.path.join(v, *n))
    if key == "game":
        return ("ok", "Game files found.") if has("levels.rpf") else ("warn", "levels.rpf isn't in this folder: is it the game folder?")
    if key == "runner":
        if has("vodka.exe"):
            ver = file_version(os.path.join(v, "vodka.exe"))
            return "ok", "vodka.exe found%s." % (" (%s)" % ver if ver else "")
        exes = [f for f in os.listdir(v) if f.lower().endswith(".exe")][:3]
        return "warn", ("vodka.exe isn't here (found %s). Game-running checks and car support look for vodka.exe." % ", ".join(exes)
                        if exes else "No vodka.exe here. Pick the folder that has it (a launcher build's target\\release).")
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
    exe = running_exe("vodka.exe")   # the runner, from a running game
    if exe:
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
        saved = paths.get(k) or ""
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
    state, msg = check_path(key, v) if v else ("ok", "Back to its default.")
    if state == "bad":
        return {"ok": False, "msg": "%s: %s Nothing saved." % (PATH_FIELDS[key][0], msg)}
    with FILE_LOCK:
        data = load_tracked()
        if v:
            data["paths"][key] = v
        else:
            data["paths"].pop(key, None)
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
        note = "" if vise_profile_patched(paths) else "car-hook fix missing: Settings > VISE car hook"
        return v, "%s (%s)" % (v, state), note
    if kind == "sixm":  # the build is found by the DLL's hash: SixM no longer writes it in its log
        return _sixm_version(spec, paths)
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


def _remote(m):
    """The newest release of one tracked mod, as the cache keeps it."""
    if not m.get("source"):  # installed from a file with no project link
        return {"latest": None, "title": "", "url": "", "date": None, "notes": "", "err": ""}
    try:
        rel, err = latest_release(m["source"]), ""
    except Exception as e:  # network or site trouble: report, keep going
        rel, err = None, "could not check: " + short_err(e)
    latest_v = None
    if rel:
        latest_v = (pick(m["latest_regex"], rel["tag"] + " " + rel["title"]) if m.get("latest_regex") else None) or rel["tag"]
    return {"latest": latest_v, "title": rel["title"] if rel else "", "url": rel["url"] if rel else "",
            "date": rel["date"] if rel else None, "notes": rel["notes"] if rel else "", "err": err}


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
    return nums(latest_v) > nums(inst_v)


def _row(m, paths, remote):
    """One mod's row: what's on this PC (read now) and its newest release (from the last check)."""
    spec = m.get("installed", {})
    inst_v, inst_label, note = installed_version(spec, paths)
    state = mod_state(m, paths)
    if state == "off":
        inst_v = inst_v or spec.get("version") or spec.get("had")
        if "(off)" not in inst_label:
            inst_label = "%s (off)" % (inst_v or "?")
    watch = spec.get("type", "none") == "none" and state is None
    r = remote or {}
    latest_v, err = r.get("latest"), r.get("err", "")
    if not m.get("source"):
        status, cls = "no update link", "watch"
    elif remote is None:
        status, cls = "not checked yet", "watch"
    elif err:
        status, cls = "couldn't check", "bad"
    elif watch:
        had = nums(inst_v)
        if had and latest_v and nums(latest_v) > had:
            status, cls = "newer than the %s you had" % inst_v, "up"
        else:
            status, cls = "watching", "watch"
    elif not inst_v:
        status, cls = "installed version unknown", "bad"
    elif (m.get("installer") or {}).get("kind") == "car-pack" and state == "on" and not vodka_has_cars(paths):
        status, cls = "Vodka lost car support: press Restore car support", "bad"
    elif latest_v and _newer(latest_v, inst_v, m, paths):
        status, cls = "update available", "up"
    else:
        status, cls = "up to date", "ok"
    # where it lives on this PC, and when that last changed
    t = m.get("toggle", {})
    cands = [expand(spec[k], paths) for k in ("bundle", "mods_json") if spec.get(k)]
    cands += [expand(f, paths) for f in t.get("files", [])]
    cands += [c + OFF for c in cands if c.lower().endswith((".dll", ".asi"))]
    if t.get("store"):
        man = load_json(_manifest_path(m["name"]), None)
        cands += [os.path.join(expand(t["dest"], paths), f) for f in (man or {}).get("files", [])[:1]]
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
    return {"name": m["name"], "page": repo_page(m["source"]), "installed": inst_label,
            "latest": latest_v, "title": r.get("title", ""), "url": r.get("url", ""), "date": r.get("date"),
            "notes": r.get("notes", ""), "status": status, "cls": cls,
            "note": "; ".join(x for x in (note, err, t.get("note", "") if state else "") if x),
            "how": m.get("how_to_update", ""), "watch_only": watch, "state": state, "group": group,
            "can_toggle": bool(t) and state in ("on", "off"), "changed": _mtime_iso(main) if main else None,
            "can_install": bool(m.get("source")) and not m.get("manual_install") and ((bool(t.get("store")) and state in ("on", "off")) or watch),
            "can_uninstall": bool(t.get("store")) and state in ("on", "off"),
            "car_pack": (m.get("installer") or {}).get("kind") == "car-pack",
            "folder": (main if os.path.isdir(main) else os.path.dirname(main)) if main else None}


def manager_view():
    """Every tracked mod with its on/off state read now, and the newest releases from the last check."""
    data = load_tracked()
    paths = data.get("paths", {})
    cache = load_json(UPDATES_CACHE, None) or {}
    remote = {}
    for x in cache.get("rows", []):  # (older caches kept the release fields on the row itself)
        remote[x["name"]] = x.get("remote") or ({k: x.get(k) for k in ("latest", "title", "url", "date", "notes")}
                                                if "latest" in x else None)
        if "remote" not in x and remote[x["name"]] is not None:
            remote[x["name"]]["err"] = x["note"] if x.get("status") == "couldn't check" else ""
    return {"checked": cache.get("checked"), "game_running": game_running(),
            "rows": [_row(m, paths, remote.get(m["name"])) for m in data["mods"]]}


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
    for m in data["mods"]:
        _p(progress, "Checking %s..." % m["name"])
        rows.append({"name": m["name"], "remote": _remote(m)})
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
        out += [os.path.relpath(os.path.join(root, f), store) for f in files]
    return out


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


def mod_state(m, paths):
    """'on', 'off', 'mixed', 'missing', or None when the mod has no on/off switch."""
    t = m.get("toggle")
    if not t:
        return None
    if "files" in t:
        fs = [expand(f, paths) for f in t["files"]]
        on = sum(os.path.exists(f) for f in fs)
        off = sum(os.path.exists(f + OFF) for f in fs)
        if on == len(fs) and not off:
            return "on"
        if off == len(fs) and not on:
            return "off"
        return "missing" if not on and not off else "mixed"
    store, dest = expand(t["store"], paths), expand(t["dest"], paths)
    man = load_json(_manifest_path(m["name"]), None)
    stored = os.path.isdir(store) and bool(_store_files(store))
    if man:
        here = all(os.path.exists(os.path.join(dest, r)) for r in man["files"])
        return "on" if here and not stored else "mixed"
    return "off" if stored else "missing"


def _history(msg):
    os.makedirs(TOGGLES, exist_ok=True)
    with open(os.path.join(TOGGLES, "history.log"), "a", encoding="utf-8") as f:
        f.write("%s  %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))


def mod_set(name, on):
    """Turn one mod on or off. Nothing is deleted: files are renamed or moved, and moved back on failure."""
    if game_running():
        return {"ok": False, "msg": "Close the game first: mods are picked up when it starts."}
    data = load_tracked()
    paths = data["paths"]
    m = next((x for x in data["mods"] if x["name"] == name), None)
    if not m or not m.get("toggle"):
        return {"ok": False, "msg": "%s can't be switched on or off here." % name}
    want = "on" if on else "off"
    gap = next((g for g in (unresolved(expand(x, paths)) for x in list(m["toggle"].get("files", []))
                                + [m["toggle"].get("store", ""), m["toggle"].get("dest", "")]) if g), None)
    if gap:
        return {"ok": False, "msg": need_folder(gap)}
    state = mod_state(m, paths)
    if state == want:
        return {"ok": True, "msg": "%s is already %s." % (name, want)}
    if state not in ("on", "off"):
        return {"ok": False, "msg": "Nothing changed: %s's files look %s (some on, some off, or gone). Put them all back as .dll/.asi or all as .off by hand, then try again." % (name, state)}
    t = m["toggle"]
    done = []
    os.makedirs(TOGGLES, exist_ok=True)
    try:
        if "files" in t:
            for f in (expand(x, paths) for x in t["files"]):
                a, b = (f + OFF, f) if on else (f, f + OFF)
                os.replace(a, b)
                done.append((a, b))
        else:
            store, dest = expand(t["store"], paths), expand(t["dest"], paths)
            mp = _manifest_path(name)
            if on:
                rels = _store_files(store)
                clash = [r for r in rels if os.path.exists(os.path.join(dest, r))]
                if clash:
                    return {"ok": False, "msg": "Nothing changed: turning it on would replace %d file(s) already there, like %s." % (len(clash), clash[0])}
                for r in rels:
                    a, b = os.path.join(store, r), os.path.join(dest, r)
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
                    a, b = os.path.join(dest, r), os.path.join(store, r)
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.move(a, b)
                    done.append((a, b))
                os.remove(mp)
                _prune(dest, rels)
    except Exception as e:
        for a, b in reversed(done):  # put back what already moved
            try:
                shutil.move(b, a)
            except Exception:
                pass
        if "store" in t:  # folders the moved files had to make
            for top in (expand(t["store"], paths), expand(t["dest"], paths)):
                _prune(top, [os.path.relpath(x, top) for pair in done for x in pair if _norm(x).startswith(_norm(top) + os.sep)])
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    _history("%s %s (%d file%s)" % (name, want, len(done), "" if len(done) == 1 else "s"))
    extra = ""
    if t.get("kerosene_pose"):  # this mod needs the game's pose writer that Kerosene's Body Shape extras hook
        r = kerosene_pose_extras(park=on, paths=paths)
        extra = " " + r["msg"] if r.get("msg") else ""
    return {"ok": True, "msg": "%s is %s. It takes effect next time the game starts.%s" % (name, want, extra)}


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
                if e["source"].get("gta6modsfr") == slug:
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
                if (e["source"].get(k) or "").lower() == site[k].lower():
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
            if e["source"].get("github", "").lower() == full.lower() or e["source"].get("gtahub", "").lower() == full.lower():
                return {"ok": False, "msg": "Already on the list as " + e["name"] + "."}
        name = (name or "").strip() or repo.replace("-", " ").replace("_", " ")
        try:
            rel = latest_release(src) or latest_release(dict(src, prerelease=True))
            if rel and rel["prerelease"]:
                src["prerelease"] = True
        except Exception:
            rel = None
        data["mods"].append({"name": name, "source": src,
                             "installed": {"type": "none", "label": "not installed (watching)"},
                             "how_to_update": "Watching only."})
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
RUNNER_DIRS = ("mods", "plugins", "scripts", "profiles")
KINDS = {  # kind: (what it is, where it goes, note)
    "vise-script": ("VISE script (.luau)", "{runner}\\scripts", "Needs VISE on."),
    "vise-plugin": ("VISE plugin (.asi)", "{runner}\\plugins", "Needs VISE on."),
    "vicehook": ("ViceHook plugin (.asi)", "{runner}\\mods", ""),
    "vodka-dll": ("Vodka mod (.dll)", "{larp_mods}", ""),
    "runner": ("Files for the runner's mods / plugins / scripts folders", "{runner}", ""),
    "car-pack": ("Car pack (patches.txt: replaces a car's files as the game reads them)", "{runner}\\cars",
                 "Needs Vodka's car-pack support (an Orion patch to Vodka: a Vodka update removes it, and Orion says so)."),
}
SPECIAL = {"vise-loader.dll": "VISE", "vise-bundle.json": "VISE", "vise-luau.asi": "VISE", "vicehook.dll": "Kerosene",
           "kerosene.asi": "Kerosene", "sixm.dll": "SixM", "sixm_host.dll": "SixM", "vicerpf_mods.dll": "Two-Car",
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
        if any(e.lower() == "patches.txt" for e in os.listdir(root)):  # a car pack's own folder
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
            host, full = x["key"].split(":", 1)
            return {"github" if host == "github" else "gtahub": x.get("full_name") or full}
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
        for top in (expand(t.get("dest", ""), paths), expand(t.get("store", ""), paths)):
            cur = cur if cur is not None else _read_text(os.path.join(top, *rel.split("/")))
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


def _plan(src, out, source, data):
    """Work out what an unpacked mod is and where its files go. Returns the plan, or ok False with why not."""
    paths = data["paths"]
    root = _package_root(out)
    files, skipped = _list(root)
    if not files:
        return {"ok": False, "msg": "There's nothing in it to install."}
    low = [f.lower() for f in files]
    base = {f.rsplit("/", 1)[-1] for f in low}
    mans = [f for f in files + skipped if f.lower().rsplit("/", 1)[-1] == "patches.txt"]
    if len(mans) == 1:  # a top-level patches.txt counts as a read-me in _list: a car pack needs it (and keeps its README)
        return _plan_car_pack(src, out, root, sorted(files + skipped), mans[0], source, data)
    for b, who in SPECIAL.items():
        if b in base:
            return {"ok": False, "msg": "This is part of %s, which updates its own way: %s" % (who, _how(data, who))}
    runs = [f for f in files if f.lower().endswith(RUNS)]
    vise_set = {}
    if runs:
        vise_set = _simple_installer(root, runs)
        if vise_set is None:
            return {"ok": False, "msg": "It comes with its own install scripts or programs (%s), so it needs a hand install (follow its read-me)." % runs[0]}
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
    if top_dirs == {"mods"} and not top_files and any(f.endswith(".dll") for f in low) and not any(f.endswith(".asi") for f in low):
        root = os.path.join(root, "mods")  # a Vodka mod packed in a mods\ folder
        files, more = _list(root)
        skipped += ["mods/" + s for s in more]
        top_dirs, top_files = {f.split("/")[0].lower() for f in files if "/" in f}, [f for f in files if "/" not in f]
    of = lambda ext: sorted(f for f in top_files if f.lower().endswith(ext))
    luau, asi, dll = of(".luau"), of(".asi"), of(".dll")
    if top_dirs and top_dirs <= set(RUNNER_DIRS) and not top_files:
        kind = "runner"
        main = next((f for f in files if f.lower().endswith(LOOSE)), files[0])
    elif luau and not asi and not dll:
        kind, main = "vise-script", luau[0]
    elif asi and not luau:
        vise = [b"vise_plugin_init\x00" in open(os.path.join(root, f), "rb").read() for f in asi]
        if any(vise) and not all(vise):
            return {"ok": False, "msg": "It has both VISE and ViceHook plugins in it, so it needs a hand install (follow its read-me)."}
        kind, main = ("vise-plugin" if all(vise) else "vicehook"), asi[0]
    elif dll and not asi and not luau:
        kind, main = "vodka-dll", dll[0]
    else:
        return {"ok": False, "msg": "Couldn't tell where this one goes (no single .asi, .dll or .luau at its top level): install it by hand (follow its read-me)."}
    label, dest_key, kind_note = KINDS[kind]
    dest = expand(dest_key, paths)
    if unresolved(dest):
        return {"ok": False, "msg": need_folder(unresolved(dest))}
    name, version = _name_version(src)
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
    main_dest = _norm(os.path.join(dest, main))
    target = None
    for m in data["mods"]:
        spec = m.get("installed", {})
        if ((_src_key(source) and _src_key(m.get("source")) == _src_key(source))
                or (spec.get("path") and _norm(expand(spec["path"], paths)) == main_dest)
                or (len(_alnum(name)) >= 4 and _alnum(m["name"]).startswith(_alnum(name)))):
            target = m
            break
    notes, action, prefix = [], "install", ""
    if target:
        t = target.get("toggle") or {}
        watch = target.get("installed", {}).get("type", "none") == "none" and not t
        if watch:
            action = "watch"  # on the list as watch-only: it becomes an installed mod
            name, source = target["name"], target.get("source") or source
        elif t.get("store"):
            tdest = expand(t["dest"], paths)
            if _norm(tdest) != _norm(dest):
                if not _norm(dest).startswith(_norm(tdest) + os.sep):
                    return {"ok": False, "msg": "%s is already installed in a different folder (%s), so this needs a hand update." % (target["name"], tdest)}
                # the old copy came packed in a folder (mods\ ...) and this one has its files loose: same place, one level down
                prefix = os.path.relpath(dest, tdest).replace(os.sep, "/") + "/"
                dest, dest_key = tdest, t["dest"]
            state = mod_state(target, paths)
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
    clash = [prefix + f for f in files if _norm((prefix + f).replace("/", os.sep)) not in own
             and (os.path.exists(os.path.join(dest, prefix + f)) or os.path.exists(os.path.join(dest, prefix + f) + OFF))]
    if clash:
        return {"ok": False, "msg": "It would replace %d file%s already in %s, like %s. Nothing was changed: install it by hand if that's what you want." % (
            len(clash), "" if len(clash) == 1 else "s", dest, clash[0])}
    if action == "update":
        keys = _ini_keys_for(target, root, files, prefix, paths)
        if keys:
            notes.append("Your settings in %s carry over." % ", ".join(sorted(keys)))
    if kind in ("vise-script", "vise-plugin") or any((prefix + f).lower().startswith(("plugins/", "scripts/")) for f in files):
        loader = in_folder(paths, "runner", "mods", "vise-loader.dll")
        luau_on = os.path.exists(in_folder(paths, "runner", "plugins", "vise-luau.asi"))
        if not os.path.exists(loader):
            notes.append("VISE is off or missing, so this won't load until VISE is on.")
        elif any(f.lower().endswith(".luau") for f in files) and not luau_on:
            notes.append("VISE's Luau plugin (vise-luau.asi) is parked, so scripts won't run until it's back in plugins.")
    if runs:
        notes.append("Its install script (%s) isn't run: it only copies these files%s, which this does instead." % (
            ", ".join(r.rsplit("/", 1)[-1] for r in runs),
            " and sets " + ", ".join("%s = %s" % kv for kv in sorted(vise_set.items())) + " in vise.ini" if vise_set else ""))
        have = _ini_read(_read_text(in_folder(paths, "runner", "vise.ini")) or "")
        todo = {k: v for k, v in vise_set.items() if have.get(("vise", k)) != v}
        if todo:
            notes.append("vise.ini will get %s (a copy of the old one is kept)." % ", ".join("%s = %s" % kv for kv in sorted(todo.items())))
    if skipped:
        notes.append("Left out: %s." % ", ".join(skipped[:6]) + (" and %d more" % (len(skipped) - 6) if len(skipped) > 6 else ""))
    return {"ok": True, "name": name, "version": version, "kind": kind, "kind_label": label, "dest_key": dest_key,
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


def install_inspect(path, source=None, progress=None):
    """Unpack a mod into a staging folder, check it is safe (modscan), and say what would be installed where.
    Changes nothing in the game."""
    path = (path or "").strip().strip('"')
    if not os.path.isfile(path):
        return {"ok": False, "msg": "File not found: " + path}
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
                                progress=lambda m: _p(progress, m))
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
    plan["id"] = sid
    save_json(os.path.join(work, "plan.json"), plan)
    return plan


def _copy_in(root, files, store, prefix=""):
    for f in files:
        b = os.path.join(store, *(prefix + f).split("/"))
        os.makedirs(os.path.dirname(b), exist_ok=True)
        shutil.copy2(os.path.join(root, *f.split("/")), b)


def install_apply(sid, name=None, force=False):
    """Install (or update) the mod staged by install_inspect. A mod the safety check called dangerous needs force."""
    if game_running():
        return {"ok": False, "msg": "Close the game first: mods are picked up when it starts."}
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
        plan = dict(plan, **{k: fresh[k] for k in ("action", "target", "name", "notes", "files", "root", "prefix", "dest", "dest_key")})
        paths = data["paths"]
        root = os.path.join(work, plan["root"])
        ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        main_key = plan["dest_key"] + "\\" + (plan.get("prefix", "") + plan["main"]).replace("/", "\\")
        installer = {"file": plan["file"], "kind": plan["kind"], "version": plan["version"], "when": now_iso()}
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
    entry = {"name": name, "source": src,
             "installed": {"type": "file_exists", "path": main_key, "version": plan["version"] or "?"},
             "how_to_update": "Press Download & install here, or install the new zip with Install a mod." if src
                              else "Install the new zip with Install a mod.",
             "toggle": {"store": store_key, "dest": plan["dest_key"]}, "installer": installer}
    if plan["kind_note"]:
        entry["toggle"]["note"] = plan["kind_note"]
    before = json.loads(json.dumps(data))
    try:
        _copy_in(root, plan["files"], store, plan.get("prefix", ""))
        _save_ini_originals(name, root, plan["files"], plan.get("prefix", ""))
    except Exception as e:
        shutil.rmtree(store, ignore_errors=True)
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    i = next((k for k, m in enumerate(data["mods"]) if plan["action"] == "watch" and m["name"] == plan["target"]), None)
    if i is None:
        data["mods"].append(entry)
    else:
        data["mods"][i] = entry
    save_json(TRACKED, data)
    r = mod_set(name, True)
    if not r["ok"]:
        save_json(TRACKED, before)
        shutil.rmtree(store, ignore_errors=True)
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
    prefix, kept = plan.get("prefix", ""), []
    try:
        os.replace(store, old)
        _copy_in(root, plan["files"], store, prefix)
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
    except Exception as e:
        shutil.rmtree(store, ignore_errors=True)
        if os.path.isdir(old):
            os.replace(old, store)
        if was_on:
            mod_set(name, True)
        return {"ok": False, "msg": "Nothing changed (%s)." % short_err(e)}
    spec = m.setdefault("installed", {})
    if spec.get("type") in ("file_exists", None):
        spec.update({"type": "file_exists", "path": main_key, "version": plan["version"] or "?"})
    m["installer"] = installer
    save_json(TRACKED, data)
    if was_on:
        r = mod_set(name, True)
        if not r["ok"]:  # put the old version back as it was
            shutil.rmtree(store, ignore_errors=True)
            os.replace(old, store)
            save_json(TRACKED, before)
            mod_set(name, True)
            return {"ok": False, "msg": "Nothing changed: " + r["msg"]}
    _history("%s updated to %s from %s (old files kept in %s%s)" % (name, plan["version"], plan["file"], old,
                                                                     "; kept settings: " + ", ".join(kept) if kept else ""))
    return {"ok": True, "name": name, "msg": "Updated %s to %s.%s%s The old version is kept in %s." % (
        name, plan["version"] or "the new version",
        " It takes effect next time the game starts." if was_on else " It's still off: switch it on when you want it.",
        " Your settings carried over: %s." % ", ".join(kept) if kept else "", old)}


def mod_uninstall(name):
    """Turn a store mod off and take it off the list. Its files stay in mod-backups."""
    if game_running():
        return {"ok": False, "msg": "Close the game first."}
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


def _download(url, dest, progress=None):
    host = urllib.parse.urlparse(url).hostname or ""
    if not url.startswith("https://") or not (host == "github.com" or host.endswith(".github.com") or host == "git.gtahub.st"):
        raise ValueError("downloads only come from github.com or git.gtahub.st")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/octet-stream"})
    tmp = dest + ".part"
    with urllib.request.urlopen(req, timeout=60) as r:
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
        code, final, ctype = (out.stdout.decode("utf-8", "replace").split("\n") + ["", "", ""])[:3]
        if not _fetch_ok(final):
            raise ValueError("the download moved to an unexpected site, so it was stopped")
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


def download_latest(name=None, link=None, progress=None):
    """Download the newest release of a mod on the list (or a project link) into Downloads, then inspect it."""
    if link:
        source = _source_from_link(link)
        if not source:
            return {"ok": False, "msg": "That isn't a github.com, git.gtahub.st, gta6-mods.fr, vicemods6.com or libertycity.net mod link."}
    else:
        m = next((x for x in load_tracked()["mods"] if x["name"] == name), None)
        source = (m or {}).get("source")
    if source and ("vicemods6" in source or "libertycity" in source):
        # these sites' downloads are for people (their robots rules keep programs off the files): open the mod's page;
        # the app picks the file up when it lands in Downloads, as for gta6-mods.fr
        k = "vicemods6" if "vicemods6" in source else "libertycity"
        page = repo_page(source)
        return {"ok": True, "browser": page, "since": time.time(), "link": page,
                "name": name or source[k].rsplit("/", 1)[-1].split("-", 1)[-1].replace("-", " ").title()}
    if source and "gta6modsfr" in source:
        # no direct downloads there: open its download page; the app picks the file up when it lands in Downloads
        _p(progress, "Finding its download page...")
        try:
            url = gta6fr_download_page(source["gta6modsfr"])
        except Exception as e:
            return {"ok": False, "msg": "Couldn't reach gta6-mods.fr: " + short_err(e)}
        return {"ok": True, "browser": url, "since": time.time(), "link": "%s/en/%s/" % (GTA6FR, source["gta6modsfr"]),
                "name": name or source["gta6modsfr"].replace("-", " ").title()}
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
    plan.update({"downloaded": os.path.basename(dest), "release": rel["title"], "release_url": rel["url"]})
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
    keys = set()
    for e in load_tracked()["mods"]:
        if "github" in e["source"]:
            keys.add("github:" + e["source"]["github"].lower())
        if "gtahub" in e["source"]:
            keys.add("gtahub:" + e["source"]["gtahub"].lower())
        if "gta6modsfr" in e["source"]:
            keys.add("gta6modsfr:" + e["source"]["gta6modsfr"].lower())
        for k in ("vicemods6", "libertycity"):
            if k in e["source"]:
                keys.add("%s:%s" % (k, e["source"][k].lower()))
    return keys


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
                             "&_fields=id,slug,title,date_gmt,modified_gmt,date,modified,mod_category,class_list,featured_media" % page)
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
    for r in items:
        r["thumb"] = thumbs.get(r.get("featured_media"), "")
    return items


def from_gta6fr(r):
    """One entry of gta6-mods.fr's REST list: no description there, so its categories stand in for one."""
    cats = [c.split("-", 1)[1].replace("-", " ") for c in r.get("class_list") or []
            if c.startswith(("mod_category-", "sous-categories-", "sous-categorie-", "types-"))]
    cats = [c.split(" ", 1)[1] if c.split(" ", 1)[0] in ("categories", "categorie", "armes", "de") and " " in c else c for c in cats]
    title = html_to_text((r.get("title") or {}).get("rendered", "")).strip()
    return {"key": "gta6modsfr:" + r["slug"].lower(), "source": "gta6-mods.fr", "full_name": r["slug"],
            "name": title or r["slug"], "owner": "", "url": "%s/en/%s/" % (GTA6FR, r["slug"]),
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
    for x in res["items"]:
        x["tracked"] = ("gta6modsfr:" + x["slug"]) in tk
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
            found[twin].setdefault("also", []).append({"source": it["source"], "url": it["url"]})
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
        it["tracked"] = it["key"] in tk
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

RUNNER_OVERRIDES = {  # builds PortWatch lists without a repo, or with one that has moved
    "gimmzy": {"gtahub": "gimzzy/GimzzyLarp"},
    "darner": {"gtahub": "TrustNo1/Darner"},
}
EXTRA_RUNNERS = [  # runners Americas Launcher offers that PortWatch doesn't rate
    {"name": "larp-more-better", "source": {"github": "larp-more-better/larp-more-better"}},
]


def _runner_source(name, repo):
    o = RUNNER_OVERRIDES.get((name or "").lower())
    if o:
        return dict(o)
    if not repo:
        return None
    return {"forgejo": repo} if repo.count("/") >= 2 else {"github": repo}


def runner_news(progress=None):
    _p(progress, "Reading the PortWatch community list...")
    problems, pw = [], {}
    try:
        if source_on("portwatch"):
            pw = json.loads(http_get(PORTWATCH, accept="application/json"))
    except Exception as e:
        problems.append("PortWatch: " + short_err(e))
    settings = load_settings()
    mine = {e["source"]["github"].lower() for e in load_tracked()["mods"] if e["source"].get("github")}
    picks = []
    for key, b in (pw.get("builds") or {}).items():
        if b.get("status") == "retired" or (b.get("testers") or 0) < settings["min_testers"]:
            continue
        src = _runner_source(b.get("name"), b.get("repo"))
        if src:
            picks.append((b.get("name") or key, src, b))
    have = {json.dumps(p[1], sort_keys=True).lower() for p in picks}
    for x in EXTRA_RUNNERS:
        if json.dumps(x["source"], sort_keys=True).lower() not in have:
            picks.append((x["name"], x["source"], {}))
    runners = []
    for i, (name, src, b) in enumerate(picks):
        _p(progress, "Checking %s (%d of %d)..." % (name, i + 1, len(picks)))
        lab, gta = b.get("lab") or {}, b.get("gta") or {}
        r = {"key": json.dumps(src, sort_keys=True), "name": name, "page": repo_page(src),
             "yours": (src.get("github") or "").lower() in mine, "status": b.get("status"),
             "testers": b.get("testers"), "reports": b.get("reports"), "lab": lab.get("score"),
             "reached": lab.get("reached"), "fps": gta.get("fps"), "crashes": b.get("crashesPerHour"),
             "works": b.get("worksShare"), "release": None, "error": ""}
        try:
            r["release"] = latest_release(dict(src, prerelease=True))
        except Exception as e:
            r["error"] = short_err(e)
        runners.append(r)
    runners.sort(key=lambda r: -_ts((r["release"] or {}).get("date")))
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
    return {"on": vodka_has_cars(paths), "packs": packs, "source": _vodka_source(paths),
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
</style></head><body>{body}</body></html>"""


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
        note = "<div class='meta bad'>%s</div>" % esc(r["note"]) if r["note"] else ""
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


def main():
    cmds = {"paths": cmd_paths, "updates": cmd_updates, "newmods": cmd_newmods, "runners": cmd_runners, "achievements": cmd_achievements,
            "watch": lambda a: print(watch_add(a[0] if a else "", a[1] if len(a) > 1 else "")["msg"]),
            "unwatch": lambda a: print(watch_remove(" ".join(a))["msg"]),
            "vise-fix": lambda a: print(vise_fix()["msg"])}
    if len(sys.argv) < 2 or sys.argv[1] not in cmds:
        print(__doc__)
        return
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    cmds[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    main()
