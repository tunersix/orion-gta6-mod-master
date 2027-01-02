"""One press, and mods start in CNF (cnf.exe), which starts none by itself.

Two things can start them there, and never more than one of the two is in CNF's folder:
  loader    cnf-loader, a project of its own (GPL-3.0): a file avrt.dll beside cnf.exe. The usual one. Nothing of it is in Orion, the person's own Orion
            fetches its released file
  starter   Orion's own CNF mod starter, wevtapi.dll beside cnf.exe: for people who also want CNF's DLC pack, which is a file called avrt.dll itself
VISE goes in with either one, because many mods need it, and Kerosene, the mod menu, with a press of its own. That brings the real ViceHook, which
runs beside VISE with our own starter; cnf-loader's page wants VISE off then. Every download is checked against GitHub's checksum and the project's
own list, and goes through the same safety check as a mod (modscan.py).

Only _put changes files in CNF's folder, all of them or none. What was there is copied to <Backups folder>\\cnf-setup\\<time> before that, and
state\\cnf-setup\\steps.json says what each press changed, so undo() takes out exactly that. look.json beside it keeps what GitHub said last.
"""
import base64
import functools
import http.client
import io
import json
import os
import re
import shutil
import threading
import time
import traceback
import urllib.error
import zipfile

import cnf_launcher as CNF
import gta6tools as T
import modscan
import self_update as SU

Refused = SU.Refused
_V = r"\d{1,4}\.\d{1,4}\.\d{1,4}(?:-[a-z]{1,9}(?:\.\d{1,3})?)?"   # (0.15.7-alpha)
PARTS = {  # its name, its project, what comes before the number in its releases' names, its file there, the project's own list of checksums, how many
    # bytes the file has at most
    "loader": ("cnf-loader", CNF.REPO, "v", r"avrt\.dll", "SHA256SUMS", 20 << 20),
    "starter": ("Orion's own starter", SU.REPO, "cnf-starter-", r"CNF-starter-(%s)\.zip" % _V, "", 20 << 20),   # (its list is in the zip)
    "vise": ("VISE", "letilav0/VISE", "v", r"VISE-Runner-Bundle-(%s)-windows-x64\.zip" % _V, "SHA256SUMS.txt", 200 << 20),
    "kerosene": ("Kerosene", "ACDevkit/Kerosene", "v", r"Kerosene-(%s)-larp\.zip" % _V, "Kerosene-%s-SHA256SUMS.txt", 100 << 20)}
KNOWN = ("2.0.0", 496402, "abae9bfd72b2cf2b63c4caee77ca284b29f3527bc25b7f8ae0e28f9002e21425")
# the newest starter of our own when this Orion was made: its version, how many bytes its zip has, the zip's SHA-256. So getting it
# needs no question to GitHub. Filled in before a release of Orion
STARTER = ("wevtapi.dll", r"plugins\zz-cnf-starter.asi", r"mods\cnf-starter.ini")
STARTS = ("avrt.dll", "wevtapi.dll")   # the two files that can start the mods: never both
ENTRY = "xinput1_4.dll"   # VISE's own start file. It is needed with cnf-loader too, which only waits for VISE
VISE = (CNF.CORE, ENTRY, "vicehook.dll", "vise.ini", "vise-bundle.json", "plugins", "profiles", "scripts", "licenses", "mods")   # what of VISE's zip
# belongs beside cnf.exe (its read-mes, tools and installers don't)
KEROSENE, HOOK = r"mods\Kerosene.asi", r"mods\ViceHook.dll"
NOT_KEROSENES = re.compile(r"(?i)kerosene[\\/](.*\.(bat|cmd|sh|ps1)|(updater|quarantine)[\\/].*)")   # its own updater would put ViceHook's start file
# in the place of VISE's, and in quarantine is what it has found to be bad
BEFORE = "mods (before Orion)"   # the new name of the mods folder above bin, which Kerosene's own installer makes, once Orion has moved what is in it
DLC, GAME, TRUEKEYS = "CNF's DLC pack", "game-dir.txt", r"mods\truekeys.dll"
LOOK, SOON, DAY = 3 * 3600, 600, 24 * 3600   # seconds an answer of GitHub counts: for the window, for a press, for the list of mods
TAKEN = ("%s is gone again right after it was written. Most likely your virus protection took it: Windows Security > Virus & threat protection > "
         "Protection history says so.")
BLOCKS = r"It moves mods that are on its own list of known bad ones to mods\Kerosene\quarantine (Settings > Advanced in its menu switches that off)."
ROWS = {  # their lines in My mods
    "vise": {"name": "VISE", "source": {}, "toggle": {"files": [r"{runner}\mods\vise-loader.dll"]}, "cnf_setup": True,
             "installed": {"type": "vise", "bundle": r"{runner}\vise-bundle.json", "loader": r"{runner}\mods\vise-loader.dll"},
             "how_to_update": "Updates for it show at the top of My mods."},
    "kerosene": {"name": "Kerosene", "source": {}, "toggle": {"files": ["{runner}\\" + KEROSENE]}, "cnf_setup": True,
                 "installed": {"type": "file_version", "path": "{runner}\\" + KEROSENE},
                 "how_to_update": "F7 opens its menu. Updates for it show at the top of My mods. " + BLOCKS}}
_JOB = threading.Lock()   # one setup() or undo() at a time


# ---------------------------------------------------------------- small helpers

def _file(name):
    return os.path.join(T.STATE, "cnf-setup", name)


def _save(name, d):
    os.makedirs(os.path.dirname(_file(name)), exist_ok=True)
    with open(_file(name) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    SU._patient(os.replace, _file(name) + ".tmp", _file(name))


@CNF._once
def _json(b):
    try:
        d = json.loads(b)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _kept(what):
    """What look.json keeps about a part, or about the list of mods ("works"). The starter that this Orion knows itself counts like an answer of GitHub."""
    k, (v, size, sha) = (_json(_file("look.json")) or {}).get(what) or {}, KNOWN
    if what == "starter" and v and CNF._nums(k.get("version")) <= CNF._nums(v):
        return dict(k, version=v, tag=PARTS[what][2] + v, file=["CNF-starter-%s.zip" % v, size, "sha256:" + sha], sums=None)
    return k


def _keep(what, d):
    with T.FILE_LOCK:
        _save("look.json", dict(_json(_file("look.json")) or {}, **{what: d}))
    return d


def _quietly(fn, *args):
    """For looks at GitHub: what went wrong is kept with the last answer, and shown from there."""
    try:
        fn(*args)
    except Exception:
        pass


def _bytes(path):
    """A file's content, or None when it isn't there."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _and(names):
    return " and ".join([x for x in [", ".join(names[:-1])] if x] + names[-1:])


def _are(names, one="is", more="are"):
    """The beginning of a sentence: "a, b and c are"."""
    return re.sub("^another", "Another", "%s %s" % (_and(names), more if len(names) > 1 else one))


def _named(name, version):
    return "%s %s" % (name, version) if version and version != "?" else name


def _mb(size):
    return "%.1f MB" % max(size / 1e6, 0.1)


def _sum(b):
    return None if b is None else SU._sha(b)


def _why(e):
    """An error in words."""
    if isinstance(e, http.client.HTTPException) and not isinstance(e, OSError):
        return "The download was cut off. Try again."
    if isinstance(e, Refused) or not isinstance(e, OSError) or isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return SU._plain(e)
    if getattr(e, "winerror", 0) in (225, 226):   # Windows' own words for "the virus protection doesn't allow it"
        return TAKEN % (e.filename or "A file")
    if e.errno == 28:
        return "The drive is full."
    return "Orion may not write here: %s." % e.filename if isinstance(e, PermissionError) and e.filename else T.short_err(e)


def _guarded(fn):
    """One press at a time, and every way it can fail becomes a sentence."""
    if not _JOB.acquire(blocking=False):
        return {"ok": False, "msg": "CNF is being set up already."}
    try:
        return fn()
    except Exception as e:
        if not isinstance(e, (Refused, OSError)):
            SU._log("CNF's setup: " + traceback.format_exc())
        msg = _why(e)
        return {"ok": False, "msg": msg if "Nothing was changed" in msg or getattr(e, "half", False) else "Nothing was changed. " + msg}
    finally:
        _JOB.release()


# ---------------------------------------------------------------- what is in CNF's folder

def _avrt(b):
    """Which avrt.dll is it? (loader, dlc, truekeys or other; its version)"""
    sha, text = SU._sha(b), b.replace(b"\0", b"")
    if sha in CNF.LOADERS or b"cnf_loader_first" in text:
        v = re.search(rb"cnf-loader (\d+\.\d+\.\d+)", b)
        return "loader", CNF.LOADERS.get(sha) or (v[1].decode() if v else "?")
    if sha in CNF.DLC or b"cnf-owned-addon" in text:
        return "dlc", CNF.DLC.get(sha, ("?",))[0]
    return "truekeys" if b"truekeys_dll_main\0" in b else "other", ""


def _details(b):
    """(name, version) of the product a program belongs to, as Windows shows them, "" for what it doesn't say"""
    said = [re.search(k.encode("utf-16-le") + rb"(?:\0\0){1,2}((?:[ -~]\0)+)\0\0", b) for k in ("ProductName", "FileVersion")]
    return tuple(m[1].decode("utf-16-le") if m else "" for m in said)


def _wevtapi(b):
    """The version of Orion's own starter, or "" when it's another wevtapi.dll."""
    name, v = _details(b)
    return v if name == "CNF mod starter" else ""


_avrt_at, starter_at, _entry_at = CNF._once(_avrt), CNF._once(_wevtapi), CNF._once(lambda b: b"vise_core" in b.replace(b"\0", b""))
_details_at = CNF._once(_details)
_vises_hook = CNF._once(lambda b: "VISE Project".encode("utf-16-le") in b)   # VISE has a ViceHook.dll of its own, for beside cnf.exe


def _starts(name, b):
    """Would this file start the mods?"""
    return b is not None and (name.lower() == "avrt.dll" and _avrt(b)[0] == "loader" or name.lower() == "wevtapi.dll" and bool(_wevtapi(b)))


def _place(home, rel):
    """Where a file is right now: one that is switched off has another name, and stays switched off."""
    d, n = os.path.split(rel)
    off = [rel + T.OFF, rel + CNF.OFF] + {"plugins": [r"plugins\.disabled\%s" % n], r"plugins\.disabled": [r"plugins\%s" % n]}.get(d.lower(), [])
    return next((r for r in [rel] + off if os.path.isfile(os.path.join(home, r))), rel)


def hooks_start(home):
    """Is the xinput1_4.dll beside cnf.exe ViceHook's own start file? Kerosene's installer and its update.bat put it there, also in the place of VISE's."""
    return (_details_at(os.path.join(home, ENTRY)) or ("",))[0] == "ViceHook"


def look(home):
    """What is there: {which: loader, starter or "", both, avrt: which avrt.dll, loader, starter, vise, kerosene: their versions ("" = not there, "?" = it
    doesn't say, or a piece of it is missing), other: names of files there that belong to something else, hook: the real ViceHook's version, "" when it isn't
    there, off: VISE is there but switched off, above: the mods folder above bin, when ViceHook's start file uses that one, by_vise: VISE's own installer has
    put a Kerosene into the plugins folder}"""
    at, there = functools.partial(os.path.join, home), lambda p: os.path.isfile(os.path.join(home, _place(home, p)))
    a, w = _avrt_at(at("avrt.dll")) or ("", ""), starter_at(at("wevtapi.dll"))
    core, entry, up, hook = _place(home, CNF.CORE), _place(home, ENTRY), os.path.join(os.path.dirname(home), "mods"), at(_place(home, HOOK))
    above = up if hooks_start(home) and os.path.isfile(os.path.join(up, "ViceHook.dll")) else ""   # (it looks there first)
    hook = os.path.join(above, "ViceHook.dll") if above else hook if _vises_hook(hook) is False else ""
    hook = hook and ((_details_at(hook) or ("", ""))[1] or "?")
    vise, whole = os.path.isfile(at(core)) and bool(_entry_at(at(entry))), hook or there("ViceHook.dll")
    v = (_json(at("vise-bundle.json")) or {}).get("version") if whole else ""   # (one that isn't whole gets replaced)
    k = _details_at(at(_place(home, KEROSENE))) or above and _details_at(os.path.join(above, "Kerosene.asi"))
    return {"which": "loader" if a[0] == "loader" else "starter" if w else "", "both": a[0] == "loader" and bool(w), "avrt": a[0],
            "loader": a[1] if a[0] == "loader" else "", "starter": w or "", "vise": str(v or "?")[:20] if vise else "",
            "kerosene": (hook and k[1] or "?")[:20] if k else "", "by_vise": not k and there(r"plugins\Kerosene.asi"), "hook": hook, "above": above,
            "off": vise and (core, entry) != (CNF.CORE, ENTRY), "dlc": a[1] if a[0] == "dlc" else "",
            "other": ["avrt.dll"] * (a[0] == "other") + ["wevtapi.dll"] * (w == "") + [ENTRY] * (_entry_at(at(ENTRY)) is False)}


def _there(home):
    """The same as names and versions, for sentences."""
    s = look(home)
    out = {PARTS[p][0]: s[p] for p in PARTS if s[p]}
    out.update({"ViceHook": s["hook"]} if s["hook"] else {})
    out.update({DLC: s["dlc"]} if s["avrt"] == "dlc" else {})
    out.update({"another " + n: "" for n in s["other"] if n != ENTRY or not hooks_start(home)})
    if s["avrt"] == "truekeys" or os.path.isfile(os.path.join(home, "mods", "truekeys.dll")):
        out["truekeys"] = ""
    return out


def _ready(home):
    if _not_now(home):
        raise Refused(_not_now(home))


def _not_now(home):
    """Why nothing in CNF's folder can be changed right now, or ""."""
    if not os.path.isfile(os.path.join(home, "cnf.exe")):
        return "There's no cnf.exe in %s any more. Choose CNF's folder in Settings > Folders." % home
    if T.game_running():
        return "Close the game first: mods are picked up when it starts."
    if "cnf-mods.exe" in (T.process_names() or ()):
        return "Close cnf-loader's own manager (cnf-mods.exe) first."
    lid = next((i for i, k in T.launchers().items() if k.get("bare")), "cnf")
    return "All of CNF's mods are switched off. Put them back first." if T.Where(lid, home, {}).away else ""


# ---------------------------------------------------------------- GitHub: the newest releases, and their files

def _ask(part):
    """GitHub's answer about the newest release of a part -> what look.json keeps of it. The addresses are put together here, never taken from an answer.
    Our own starter lies among Orion's releases, and the newest one of all of those is always an Orion: so their list is read."""
    name, repo, tag, file, sums, most = PARTS[part]
    one, found, files = tag == "v", [], {}
    try:
        d = json.loads(SU._get("https://api.github.com/repos/%s/releases%s" % (repo, "/latest" if one else "?per_page=100"), 16 << 20)[0])
        found = [(r, m[1]) for r in ([d] if one else d) for m in [re.fullmatch("%s(%s)" % (tag, _V), r["tag_name"])] if m and (one or not r["prerelease"])]
        if one and not found:
            raise ValueError
        r, v = max(found, key=lambda x: CNF._nums(x[1]), default=({"assets": []}, ""))
        files = {a["name"]: a for a in r["assets"]}
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        found = None
    if found is None:
        raise Refused("GitHub's answer about %s isn't what Orion expects. Try again later, or get the newest Orion." % name)
    hits = [(n, m[1] if m.lastindex else v) for n in files for m in [re.fullmatch(file, n)] if m]
    if len(hits) != 1:
        if part == "starter" and KNOWN[0]:   # (no newer one than the one this Orion knows)
            return {"asked": time.time()}
        raise Refused("There's no file of %s on its page right now. Try again later." % name)
    file, v = hits[0]
    sums = sums.replace("%s", v)
    return {"version": v, "tag": r["tag_name"], "file": [file, files[file].get("size"), files[file].get("digest")], "asked": time.time(),
            "sums": [sums, files[sums].get("size"), files[sums].get("digest")] if sums in files else None}


def _release(part, age):
    """The newest release of a part: GitHub's last answer as long as it's younger than `age` seconds, else a new one. When GitHub can't be asked, an older
    answer still counts (with "error" in it): the files themselves don't fall under its hourly limit."""
    k = _kept(part)
    if 0 <= time.time() - (k.get("asked") or 0) < (SOON if k.get("error") else age):
        return k
    try:
        _keep(part, _ask(part))
        k = _kept(part)
        if part == "loader":   # (from now on its file is known by GitHub's checksum, whatever it says about itself)
            CNF.LOADERS.update(_keep("seen", dict([*_kept("seen").items()][-200:] + [(str(k["file"][2])[7:], k["version"])])))
        return k
    except Exception as e:
        k = _keep(part, dict(k, error=_why(e), failed=time.time()))
        if not k.get("version"):
            raise
        return k


def _fetch(part, k, say):
    """A release's file, checked: its size, GitHub's checksum, the project's own list."""
    name, repo, _, _, sums, most = PARTS[part]
    what, sums = "%s %s" % (name, k["version"]), sums.replace("%s", k["version"])

    def get(file, most, got=None):
        n, size, digest = file
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", str(digest)):
            raise Refused("GitHub gives no checksum for %s of %s, so the download can't be checked." % (n, what))
        if not isinstance(size, int) or not 0 < size <= most:
            raise Refused("%s of %s is bigger than it can be." % (n, what))
        b = SU._get("https://github.com/%s/releases/download/%s/%s" % (repo, k["tag"], n), size, got)[0]
        if len(b) != size:
            raise Refused("The download of %s was cut off. Try again." % what)
        if "sha256:" + SU._sha(b) != digest:
            raise Refused("The download of %s doesn't have the checksum it should have, so it wasn't used. Try again in a few minutes." % what)
        return b
    T._p(say, "Downloading %s..." % what)
    b = get(k["file"], most, lambda n: T._p(say, "Downloading %s: %s of %s" % (what, _mb(n), _mb(k["file"][1]))))
    if sums:
        if not k.get("sums"):
            raise Refused("%s has no list of checksums (%s) on its page, so the download can't be checked." % (what, sums))
        listed = {n.strip().lstrip("*"): h for h, n in re.findall(r"(?m)^([0-9a-f]{64})[ \t]+(.+?)\r?$", get(k["sums"], 1 << 20).decode("utf-8", "replace"))}
        if listed.get(k["file"][0]) != SU._sha(b):
            raise Refused("%s's own list of checksums doesn't fit the download, so it wasn't used. Try again in a few minutes." % what)
    return b


def _safe(part, k, data, files, say, told):
    """Orion's own safety check, as for a mod: of the download, and of what goes in from it (files; None when that is the download itself). What stops a mod
    stops the press as well. Whatever else it finds goes into told, in a few words."""
    name, top, found = PARTS[part][0], _file("check"), []
    T._p(say, "Checking whether %s is safe..." % _named(name, k["version"]))
    try:
        shutil.rmtree(top, ignore_errors=True)
        _write(os.path.join(top, k["file"][0]), data)
        for r, b in (files or {}).items():
            _write(os.path.join(top, "files", r), b)
        modscan.KEY_SOURCE = lambda: (T.secret("virustotal_api_key"), T.secret("malwarebazaar_auth_key"))
        found = modscan.scan(os.path.join(top, k["file"][0]), os.path.join(top, "files") if files else None)["findings"]
    except Exception as e:
        if getattr(e, "winerror", 0) in (225, 226):   # (the virus protection took it while it was written)
            raise
        told.append("%s couldn't be checked (%s)" % (name, _why(e).rstrip(".")))
    finally:
        shutil.rmtree(top, ignore_errors=True)
    for f in found:
        if f["level"] == "danger":
            raise Refused("Orion's safety check says no to %s, so it wasn't used. %s: %s." % (_named(name, k["version"]), f["file"], f["what"]))
    words = [re.split(r": | \(", f["what"])[0] for f in found if f["level"] == "caution" and "addresses inside" not in f["what"]]
    words = list(dict.fromkeys("couldn't be checked by Microsoft Defender" if x.startswith("Defender") else x for x in words))
    told += ["%s %s" % (name, _and(words[:3]))] * bool(words)


def _unzip(data, what):
    """A zip's files: {name: what reads it}. A zip with a name that could lead out of CNF's folder isn't used at all."""
    def odd(p):
        return not p or p[-1] in ". " or SU._DEVICE.fullmatch(p) or re.search(r'[<>:"|?*\x00-\x1f]', p)
    z, out, seen = zipfile.ZipFile(io.BytesIO(data)), {}, set()
    if len(z.infolist()) > 5000 or sum(i.file_size for i in z.infolist()) > 600 << 20:
        raise Refused("%s's zip is bigger than it can be." % what)
    for i in z.infolist():
        n = i.orig_filename.replace("\\", "/")
        kind = i.external_attr >> 16 & 0o170000   # (0, or a plain file, or a folder: no links)
        if any(map(odd, n.removesuffix("/").split("/"))) or kind not in (0, 0o100000, 0o040000) or i.flag_bits & 1 or n.lower() in seen:
            raise Refused("%s's zip has something in it that Orion doesn't accept (%s)." % (what, n[:100]))
        seen.add(n.lower())
        if not n.endswith("/"):
            out[n] = functools.partial(z.read, i)
    return out


def _vise(data, version, own):
    """VISE's zip -> what of it goes beside cnf.exe, {path: bytes}. own: gets which of that are the person's settings"""
    try:
        get = _unzip(data, "VISE")
        top, = [n[:-len("vise-bundle.json")] for n in get if n.rsplit("/", 1)[-1] == "vise-bundle.json"]
        about = json.loads(get[top + "vise-bundle.json"]())
        if about["version"] != version:
            raise Refused("VISE's zip says it's version %s, not %s." % (str(about["version"])[:20], version))
        libs = [about.get("entry_proxy"), about.get("core_library")] + (about.get("compat_libraries") or [])
        takes = set(VISE) | {str(x).lower() for x in libs if x} - {"avrt.dll", "wevtapi.dll", "cnf.exe"}   # (a later VISE may bring another .dll)
        files = {n[len(top):].replace("/", "\\"): read() for n, read in get.items() if n.startswith(top) and n[len(top):].split("/")[0].lower() in takes}
        if not all(files.get(x, b"").startswith(b"MZ") for x in (CNF.CORE, ENTRY)):
            raise Refused("VISE's zip has no %s and %s, so this Orion can't put it in." % (CNF.CORE, ENTRY))
        keep = tuple(str(x).lower().replace("/", "\\") for x in about.get("preserved_user_files") or [])
        own.update({n: True for n in files if n.lower().endswith(".ini") or n.lower().startswith(keep)})
        return files
    except Refused:
        raise
    except Exception as e:   # (a damaged zip shows itself in a dozen ways)
        raise Refused("VISE's zip can't be read (%s)." % (str(e) or type(e).__name__)[:150])


def _starter(data, version, home):
    """Our own starter's zip -> {path: bytes}, its three files"""
    try:
        get = _unzip(data, "The starter")
        about = json.loads(get["cnf-starter.json"]())
        files = {n: get[n.replace("\\", "/")]() for n in STARTER}
        sums = {n.replace("/", "\\"): h for n, h in about["files"].items()}
        good = about["version"] == version == _wevtapi(files["wevtapi.dll"]) and {n: SU._sha(b) for n, b in files.items()} == sums
        made_for = about["cnf"]
    except Refused:
        raise
    except Exception as e:
        raise Refused("The starter's zip can't be read (%s)." % (str(e) or type(e).__name__)[:150])
    mine = CNF.build(os.path.join(home, "cnf.exe"))
    if not good:
        raise Refused("The starter's zip isn't as its own list says, so it wasn't used.")
    if mine and mine not in made_for:
        raise Refused("Orion's own starter is made for CNF build %s, and yours is %s. Use cnf-loader instead." % (_and(made_for), mine))
    return files


def _menu(data, version):
    """Kerosene's zip -> {path: bytes}: the menu, its folder, and the ViceHook it needs. Kerosene's updater and ViceHook's start file stay out"""
    try:
        files = {n.replace("/", "\\"): read() for n, read in _unzip(data, "Kerosene").items() if n.startswith("mods/") and not NOT_KEROSENES.fullmatch(n[5:])}
        (menu, v), hook = _details(files[KEROSENE]), _details(files[HOOK])[0]
    except Refused:
        raise
    except Exception as e:
        raise Refused("Kerosene's zip can't be read (%s)." % (str(e) or type(e).__name__)[:150])
    if (menu, hook) != ("Kerosene", "ViceHook") or _three(v) != _three(version):
        raise Refused("Kerosene's zip isn't packed the way Orion knows it, so it wasn't used. Get the newest Orion.")
    return files


def _moved(home, above):
    """What is in the mods folder above bin (from Kerosene's own installer, and from the person) -> {its path in our mods folder: bytes}"""
    out, size = {}, 0
    for d, _, names in os.walk(above):
        for n in names:
            p = os.path.join(d, n)
            r, size = os.path.join("mods", os.path.relpath(p, above)), size + os.path.getsize(p)
            if size > 400 << 20 or len(out) > 5000:
                raise Refused("There's more in %s than Orion can move by itself. Move what is in it to %s, then try again." % (
                    above, os.path.join(home, "mods")))
            there = os.path.exists(os.path.join(home, _place(home, r))) and not _menus(r.lower())   # (of two Kerosenes the one above is the one that runs)
            if not there and not n.lower().endswith(".log") and not NOT_KEROSENES.fullmatch(r[5:]):
                out[r] = _bytes(p)
    return out


# ---------------------------------------------------------------- changing files

def _turn(name, b):
    """What starts the mods goes before anything else when it goes, and comes after everything else when it comes: so never two of them at a time."""
    if name.lower() in STARTS:
        return 3 if _starts(name, b) else 0
    return 2 if name.lower() in (CNF.CORE, ENTRY) else 1


def _write(path, b):
    """A new file. Programs and settings are on the drive for sure when this is done (a hard disk would need half a minute for VISE's 170 little texts, too)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b)
        f.flush()
        if path.lower().removesuffix(SU.BESIDE).endswith((".dll", ".asi", ".ini")):
            os.fsync(f.fileno())


def _put(home, files):
    """The one place where files in CNF's folder change: {path: its new bytes, or None when it goes}. All new ones are written beside the old ones first,
    so a full drive, a missing right or a virus scanner shows before anything is replaced."""
    at, r = functools.partial(os.path.join, home), ""
    try:
        for r, b in files.items():
            if b is not None:
                _write(at(r) + SU.BESIDE, b)
        for r, b in files.items():
            if b is not None and SU._patient(SU._sha_of, at(r) + SU.BESIDE) != SU._sha(b):
                raise Refused(TAKEN % r)
        for r in sorted(files, key=lambda r: _turn(r, files[r])):
            if files[r] is not None:
                SU._patient(os.replace, at(r) + SU.BESIDE, at(r))
            elif os.path.exists(at(r)):
                SU._patient(os.remove, at(r))
        for r, b in files.items():
            if SU._patient(SU._sha_of, at(r)) != _sum(b):
                raise Refused(TAKEN % r)
    except PermissionError:
        raise Refused("%s can't be changed: another program uses it, or Orion may not write in %s." % (r, home))
    except FileNotFoundError:
        raise Refused("%s has too long a path for Windows. Move CNF to a folder nearer to the top of the drive." % at(r) if len(at(r)) > 240 else TAKEN % r)
    finally:
        for r in files:
            if os.path.exists(at(r) + SU.BESIDE):
                SU._anyway(SU._patient, os.remove, at(r) + SU.BESIDE)
        T._prune(home, files)


def _steps(home):
    """What the presses so far have changed in this CNF: at most the sum of the older ones, and the last one."""
    return (T.load_json(_file("steps.json"), None) or {}).get(os.path.normcase(os.path.normpath(home))) or []


def _set_steps(home, steps):
    _save("steps.json", dict(T.load_json(_file("steps.json"), None) or {}, **{os.path.normcase(os.path.normpath(home)): steps}))


def _join(a, b):
    """Two presses as one: what was there before the first one, and what is there after the second."""
    files, what = dict(a["files"]), dict(a["what"])
    for r, f in b["files"].items():
        files[r] = dict(f, **{x: files[r][x] for x in ("old", "copy", "name")}) if r in files else f
    for n, (x, y) in b["what"].items():
        what[n] = [what[n][0] if n in what else x, y]
    return dict(b, files={r: f for r, f in files.items() if f["old"] != f["new"]}, what={n: v for n, v in what.items() if v[0] != v[1]})


def _ours(home):
    """What Orion has put into this CNF, over all presses: {path in small letters: {"old", "new": checksums, "copy": where the old one is, ...}}"""
    return functools.reduce(_join, _steps(home))["files"] if _steps(home) else {}


def _old(f):
    """What was in a file's place before Orion, from its copy in the Backups folder."""
    if not f or not f["old"]:
        return None
    try:
        with open(f["copy"], "rb") as x:
            b = x.read()
    except OSError:
        b = b""
    if SU._sha(b) != f["old"]:
        raise Refused("The copy of what was there before is gone or changed: %s. So it can't be put back." % f["copy"])
    return b


def _change(home, files, own={}, left=None):
    """Put these files in ({path: bytes, or None when it goes}): what is there is copied first, and it's all of them or none. own: {path: True} for settings,
    "moved" for what the person had in the mods folder above. left: when this takes presses back, the ones that stay. -> what it did, None when everything
    was like that already"""
    at = {r: _place(home, r) for r in files}
    old = {r: SU._sha_of(os.path.join(home, at[r])) for r in files}
    files = {r: b for r, b in files.items() if old[r] != _sum(b)}
    if not files:
        return None
    before, steps = _there(home), _steps(home)
    top = back = os.path.join(T.expand("{mod_backups}", T.load_tracked()["paths"]), "cnf-setup", time.strftime("%Y-%m-%d %H-%M-%S"))
    while os.path.exists(back):
        back = "%s (%d)" % (top, int(back[len(top):].strip(" ()") or 1) + 1)
    step = {"when": time.time(), "back": back, "done": False, "what": {}, "files": {}}
    try:
        for r, b in files.items():
            name = _real(home, at[r])
            f = step["files"][r.lower()] = {"name": name, "old": old[r], "new": _sum(b), "copy": os.path.join(back, name) if old[r] else None,
                                           "own": own.get(r, False)}
            if old[r]:
                _write(f["copy"], SU._patient(_bytes, os.path.join(home, name)) or b"")
                if SU._sha_of(f["copy"]) != old[r]:
                    raise Refused("%s can't be copied to your Backups folder right now. Try again." % name)
        _set_steps(home, steps + [step])
        _put(home, {step["files"][r.lower()]["name"]: b for r, b in files.items()})
        now = _there(home)
        step.update(done=True, what={n: [before.get(n), now.get(n)] for n in dict(before, **now) if before.get(n) != now.get(n)})
        _set_steps(home, left if left is not None else steps + [step] if len(steps) < 2 else [_join(*steps), step])
    except Exception:
        if len(_steps(home)) > len(steps):
            _take_back(home)
        else:
            _tidy(home, [step])
        raise
    _tidy(home, steps + [step])
    return step


def _tidy(home, was):
    """Copies nobody needs any more leave the Backups folder: of files that are in their place again, and of what an earlier press brought (GitHub has it).
    was: the presses they are from"""
    need, came = {f["copy"] for k in _steps(home) for f in k["files"].values()}, {f["new"] for k in was for f in k["files"].values()}
    for f in [f for k in was for f in k["files"].values() if f["copy"] and f["copy"] not in need]:
        if f["old"] in came or SU._sha_of(os.path.join(home, f["name"])) == f["old"]:
            SU._anyway(os.remove, f["copy"])
            top, last = os.path.split(f["copy"][:-len(f["name"]) - 1])
            T._prune(top, [os.path.join(last, f["name"])])


def _real(home, rel):
    """A file's name as the drive has it: to Windows AVRT.dll and avrt.dll are the same."""
    d, n = os.path.split(rel)
    top = os.path.join(home, d)
    return os.path.join(d, next((x for x in (os.listdir(top) if os.path.isdir(top) else []) if x.lower() == n.lower()), n))


def _take_back(home):
    """A press that failed, or was cut off (the power, a crash), is taken back: every file it changed gets what was there before."""
    steps = _steps(home)
    try:
        files = {}
        for f in steps[-1]["files"].values():
            now = SU._patient(SU._sha_of, os.path.join(home, f["name"]))
            if now != f["old"] and now in (None, f["new"]):   # (anything else came there later, from somebody else)
                files[f["name"]] = _old(f)
        _put(home, files)
    except Exception as e:
        e = Refused("Orion couldn't put everything back (%s) Close what uses CNF's folder, or restart the PC, then try again: Orion puts back the rest first."
                    % _why(e))
        e.half = True
        raise e
    _set_steps(home, steps[:-1])
    _tidy(home, steps[-1:])


def _finish(home):
    """A press that was cut off goes back before anything else happens. -> was there one?"""
    half = bool(_steps(home)) and not _steps(home)[-1]["done"]
    if half:
        _take_back(home)
    return half


# ---------------------------------------------------------------- the press, and the way back

def _way(s, which=""):
    """What starts the mods after a press: "loader" or "starter", "" when the person has to choose. Kerosene runs beside VISE with our own."""
    if which == "kerosene" or not which and not s["which"] and s["kerosene"]:
        return "starter"
    return which or s["which"] or ("" if s["dlc"] or "avrt.dll" in s["other"] else "loader")


def _wants(s, way, which=""):
    """The parts one press looks after: what starts the mods, VISE, and Kerosene when it's there. With cnf-loader VISE stays out when the real ViceHook is
    there: cnf-loader's page says to use only one of the two. Then a Kerosene in the mods folder above stays as it is, too: ViceHook's start file runs it."""
    vise = bool(s["vise"] or way == "starter" or not s["hook"])
    return [way] + ["vise"] * vise + ["kerosene"] * bool(which == "kerosene" or s["kerosene"] and (vise or not s["above"]))


def _not_loader(s):
    """Why cnf-loader can't take over from our own starter now, or ""."""
    return "cnf-loader's page says to switch VISE off for %s. So switch VISE off or take %s out first." % (
        ("Kerosene", "Kerosene") if s["kerosene"] else ("ViceHook", "ViceHook")) if s["hook"] and s["vise"] and not s["off"] else ""


def _three(v):
    """The three numbers of a version, without what follows them (-alpha)."""
    return CNF._nums(v)[:3]


def _older(s, part, new):
    """Isn't this part there, or is it older than that version? (One that doesn't say its version counts as older.)"""
    return not s[part] or bool(new) and (s[part] == "?" or _three(s[part]) < _three(new))


def _whose(home, rel, ours):
    """Who made this file what it is now: "orion", "person" (it was there before Orion, or was changed since), or "" when it isn't there"""
    now = SU._sha_of(os.path.join(home, _place(home, rel)))
    return "" if now is None else "orion" if now == (ours.get(rel.lower()) or {}).get("new") else "person"


def _game_dir():
    """VISE's picture plugins find the game's files by game-dir.txt beside cnf.exe, on a PC with no launcher but CNF. -> its text, or None"""
    tries, b = [], b""
    try:
        with open(os.path.join(os.environ.get("LOCALAPPDATA") or "", "cnf", "game.txt"), "rb") as f:   # CNF's own note: the game's .exe
            b = f.read(4000)
    except OSError:
        pass
    for code in ("utf-8", "oem", "mbcs"):   # (a .cmd wrote it, with the letters of a black window)
        try:
            tries.append(os.path.dirname(b.decode(code).strip()))
        except (UnicodeError, LookupError):
            pass
    tries.append(T.load_tracked()["paths"].get("game"))
    return next((p.encode() for p in tries if p and os.path.isabs(p) and os.path.isdir(os.path.join(p, "data", "ttdb"))), None)


def _menus(r):
    """Does this file (in small letters) come with Kerosene?"""
    return r in (KEROSENE.lower(), HOOK.lower()) or r.startswith("mods\\kerosene\\")


def _plan(home, s, way, new, say, told):
    """What the press changes: {path: its new bytes, or None when it goes}, which of these are settings (see _change), and what the person has changed in
    Kerosene's lists and therefore stays. Gets what it needs from GitHub. told: gets what the safety check says"""
    ours, files, own, kept, at = _ours(home), {}, {}, [], functools.partial(os.path.join, home)

    def get(part, unpack):
        b = _fetch(part, new[part], say)
        mine = unpack(b, new[part]["version"])
        _safe(part, new[part], b, mine, say, told)
        return mine or b
    # one of the two starters goes before the other comes. What was in its place before Orion comes back, unless that started mods, too
    if way == "loader" and s["starter"]:
        files = {n: _old(ours.get(n.lower())) for n in STARTER if os.path.isfile(at(n)) and not (n == STARTER[2] and _whose(home, n, ours) == "person")}
    if way == "starter" and s["loader"]:
        files = {n: _old(ours.get(n)) for n in ("avrt.dll", TRUEKEYS) if n == "avrt.dll" or _whose(home, n, ours) == "orion"}
    files = {n: None if _starts(n, b) else b for n, b in files.items()}
    v = (new.get(way) or {}).get("version")
    if way == "loader" and v and (_older(s, way, v) or v == s[way] and new[way]["file"][2] not in (None, "sha256:%s" % SU._sha_of(at("avrt.dll")))):
        def program(b, v):
            if not b.startswith(b"MZ"):
                raise Refused("The avrt.dll of cnf-loader %s isn't a program, so it wasn't used. Try again later." % v)
        b = get(way, program)
        if s["avrt"] == "truekeys" and not os.path.exists(at(TRUEKEYS)):   # cnf-loader starts it from the mods folder, under this name
            files[TRUEKEYS] = _bytes(at("avrt.dll"))
        files["avrt.dll"] = b
    if way == "starter" and v and (_older(s, way, v) or not all(os.path.isfile(at(n)) for n in STARTER)):
        files.update(get(way, lambda b, v: _starter(b, v, home)))
        own[STARTER[2]] = True
    v = (new.get("vise") or {}).get("version")
    if v and _older(s, "vise", v):
        bundle = get("vise", lambda b, v: _vise(b, v, own))
        stays = {_place(home, n).lower() for n in bundle} | {n.lower() for n in STARTER} | {"avrt.dll", TRUEKEYS, GAME}
        for r, f in ours.items():   # came with the VISE before and isn't part of it any more: goes, if it is as Orion put it
            if not f["own"] and not _menus(r) and _place(home, r).lower() not in stays and _whose(home, r, ours) == "orion":
                files[f["name"]] = None
        files.update(bundle)
    if "vise" in new and (os.path.isfile(at("mods", CNF.CORE)) or _vises_hook(at("mods", "ViceHook.dll"))):   # put there by hand: it would start twice
        files.update({os.path.join("mods", x): None for x in (CNF.CORE, ENTRY) + (() if s["hook"] else ("ViceHook.dll",))})
    if "vise" in new and not os.path.exists(os.path.join(os.path.dirname(home), GAME)):
        own[GAME] = True
        files.update({GAME: b for b in [_game_dir()] if b})
    files = {r: b for r, b in files.items() if not (r in own and _whose(home, r, ours) == "person")}
    if s["above"] and "vise" in new:   # VISE's start file takes the place of ViceHook's, and nothing else looks into that mods folder
        hers = _moved(home, s["above"])
        files = dict({r: b for r, b in files.items() if r.lower() not in {x.lower() for x in hers}}, **hers)
        own.update({r: "moved" for r in hers if r.lower() not in (KEROSENE.lower(), HOOK.lower())})
    v = (new.get("kerosene") or {}).get("version")
    if v and _older(s, "kerosene", v):
        menu = {r.lower(): (r, b) for r, b in get("kerosene", _menu).items()}
        if s["hook"] not in ("", "?") and CNF._nums(s["hook"]) >= CNF._nums(_details(menu[HOOK.lower()][1])[1]):   # (a newer ViceHook stays)
            del menu[HOOK.lower()]
        for r in [r for r in menu if r.startswith("mods\\kerosene\\") and (ours.get(r) or {}).get("new") and _whose(home, r, ours) == "person"]:
            kept.append(menu.pop(r)[0])   # (the ones there from before Orion are copied to the Backups folder and replaced)
        files = dict({r: b for r, b in files.items() if r.lower() not in menu}, **dict(menu.values()))
        own.update({r: True for r, b in menu.values() if r.lower().endswith((".txt", ".ini"))})
    return files, own, kept


def setup(home, which="", progress=None):
    """Mods start in CNF: gets what starts them (which: "loader" or "starter"; "": the one that is there, else cnf-loader) and VISE, checks both, and puts
    them in. which "kerosene": adds Kerosene, with our own starter. The same press updates all that is there. progress(text)"""
    def run():
        _ready(home)
        _finish(home)
        s = look(home)
        way = _way(s, which)
        if way not in ("loader", "starter"):
            return {"ok": False, "ask": True, "msg": "Nothing was changed. %s is in cnf-loader's place, and only one of them can be there. Choose first." % (
                DLC if s["dlc"] else "Another avrt.dll")}
        if which == "loader" and _not_loader(s):
            raise Refused(_not_loader(s))
        if which == "kerosene" and s["by_vise"]:
            raise Refused("There's a Kerosene in the plugins folder already, from VISE's own installer.")
        T._p(progress, "Asking GitHub for the newest versions...")
        new, missed, told = {}, {}, []
        for p in _wants(s, way, which):
            try:
                new[p] = _release(p, SOON)
                missed.update({p: Refused(new[p]["error"])} if new[p].get("error") else {})
            except Exception as e:
                missed[p] = e
        if any(p not in new and not s[p] for p in missed):   # (what is there already may stay as it is)
            raise next(e for p, e in missed.items() if p not in new and not s[p])
        files, own, kept = _plan(home, s, way, new, progress, told)
        T._p(progress, "Putting it in...")
        _ready(home)   # (the downloads took a while)
        step = _change(home, files, own)
        if not step:
            if missed:
                raise next(iter(missed.values()))
            newest = [_named(PARTS[p][0], s[p]) for p in new]
            return {"ok": True, "msg": "Nothing to do: %s the newest there %s." % (_are(newest), "are" if len(newest) > 1 else "is")}
        now = look(home)
        moved = s["above"] and not now["above"]
        if moved and os.path.basename(home).lower() == "bin":   # (so Kerosene's own installer finds the right one; elsewhere that folder may not be CNF's)
            SU._anyway(os.rename, s["above"], os.path.join(os.path.dirname(home), BEFORE))
        _row(home)
        if not now["kerosene"]:   # (so "Add Kerosene" can say how large it is)
            _quietly(_release, "kerosene", LOOK)
        T._history("CNF: %s What was there before is in %s" % (_news(step["what"]), step["back"]))
        gone = [n for n, (x, y) in step["what"].items() if y is None and (n == DLC or n.startswith("another"))]
        return {"ok": True, "msg": " ".join(x for x in [
            "" if s["which"] else "Mods start in CNF now.", _news(step["what"]) or "Everything is as it should be again.",
            "F7 opens Kerosene's menu." if now["kerosene"] and not s["kerosene"] else "",
            "The mods from the mods folder above came along, with their settings." if moved else "", _left(kept),
            "What was there before is kept in %s." % step["back"] if gone else "", "VISE stays switched off." if s["off"] else "",
            "The safety check found nothing that is known to be bad. Good to know: %s." % "; ".join(told) if told else "",
            *["GitHub couldn't say whether there's a newer %s: %s" % (PARTS[p][0], _why(e)) for p, e in missed.items()],
            "It takes effect the next time CNF starts."] if x)}
    return _guarded(run)


def _without_menu(steps):
    """The presses so far, without what they did with Kerosene."""
    less = [dict(k, files={r: f for r, f in k["files"].items() if not _menus(r) or f["own"] == "moved"},
                 what={n: v for n, v in k["what"].items() if n not in ("Kerosene", "ViceHook")}) for k in steps]
    return [k for k in less if k["files"]]


def undo(home, what="", progress=None):
    """Takes out exactly what setup put in, and puts back what was there before. what: "last" for only what the last press did, an update for example, and
    "kerosene" for only Kerosene. progress(text)"""
    def run():
        _ready(home)
        T._p(progress, "Putting back what was there before...")
        if _finish(home):
            return {"ok": True, "msg": "The press that was cut off is taken back. CNF's folder is as it was before it."}
        steps = _steps(home)
        if not steps:
            raise Refused("Orion has put nothing into CNF's folder, so there's nothing to take out.")
        step, left = (steps[-1], steps[:-1]) if what == "last" else (functools.reduce(_join, steps), _without_menu(steps) if what else [])
        files, stay, other = {}, [], []
        for r, f in step["files"].items():
            if what == "kerosene" and (not _menus(r) or f["own"] == "moved"):   # (the settings it had before Orion stay)
                continue
            p = _place(home, r)
            p = f["name"] if f["name"].lower() == p.lower() or not os.path.exists(os.path.join(home, p)) else p
            now = SU._sha_of(os.path.join(home, p))
            if now in (None, f["old"], f["new"]):
                files.update({} if now == f["old"] else {p: _old(f)})
            elif f["own"] or r in STARTS and not _starts(r, _bytes(os.path.join(home, p))):   # settings changed since, and somebody else's file
                stay.append(p)
            else:
                other.append(p)
                files[p] = _old(f)
        both = all(_starts(r, next((b for n, b in files.items() if n.lower() == r), _bytes(os.path.join(home, r)))) for r in STARTS)
        if both:   # (they were both there before Orion came: one of them starts the mods, the other one stays in the Backups folder)
            files = dict({n: b for n, b in files.items() if n.lower() != "wevtapi.dll"}, **{"wevtapi.dll": None})
        done = _change(home, files, left=left)
        if not done:
            _set_steps(home, left)
            return {"ok": True, "msg": "There was nothing left to take out."}
        up, kept = (os.path.join(os.path.dirname(home), x) for x in ("mods", BEFORE))
        if hooks_start(home) and os.path.isdir(kept) and not os.path.exists(up):   # ViceHook's start file is back, and its mods folder with it
            SU._anyway(os.rename, kept, up)
        _row(home)
        T._history("CNF, taken back: %s" % (_news(done["what"]) or "%d files" % len(done["files"])))
        _tidy(home, steps + [done])
        msg = [_news(done["what"]) or "What was there before is back."] + [_stop(home, "now")] * (not look(home)["which"])
        if both:
            msg.append("There was a second starter before, too. Only one may be in, so that one stays in the Backups folder.")
        msg += _after_menu(home) if what == "kerosene" else [_left(stay)] * bool(stay)
        if other:
            other[3:] = ["%d more files" % (len(other) - 3)] * (len(other) > 3)
            msg.append("%s changed since, so a copy is in %s." % (_are(other, "was", "were"), done["back"]))
        return {"ok": True, "msg": " ".join(msg)}
    return _guarded(run)


def _left(files):
    """What to say about files that the person has changed."""
    some = files[:3] + ["%d more files" % (len(files) - 3)] * (len(files) > 3)
    return "You changed %s since, so Orion left %s there." % (_and(some), "them" if len(files) > 1 else "it") if files else ""


def _after_menu(home):
    """What to know when Kerosene and its ViceHook go: VISE starts the mods made for ViceHook, if VISE is on."""
    s, d = look(home), os.path.join(home, "mods")
    hers = [f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.lower().endswith(".asi") and f.lower() != "kerosene.asi"]
    hers = any(CNF._for_hook(os.path.join(d, f)) for f in hers)
    return ["Mods made for ViceHook start only when VISE is on then, and it's %s." % ("switched off" if s["vise"] else "not there")] * bool(
        hers and (s["off"] or not s["vise"])) + [r"Your Kerosene settings stay in mods\Kerosene."]


def _news(what):
    """What a press changed, in sentences."""
    come, gone = [_named(n, y) for n, (x, y) in what.items() if x is None], [_named(n, x) for n, (x, y) in what.items() if y is None]
    return " ".join(["%s in." % _are(come)] * bool(come) + ["%s out." % _are(gone)] * bool(gone)
                    + ["%s is %s now%s." % (n, y, " (it was %s)" % x if x != "?" else "") for n, (x, y) in what.items() if x and y])


def _stop(home, when):
    """What to know when nothing starts the mods any more."""
    f = os.path.join(home, "mods", "vicerpf_mods.dll")
    return "No mod starts in CNF %s. Your mods stay where they are.%s" % (when, CNF.garage([f]).replace("it's", "they're") if os.path.isfile(f) else "")


def _row(home):
    """When CNF is the main launcher, VISE and Kerosene get a line with a switch in My mods: some mods only work without one of them."""
    with T.FILE_LOCK:
        data = T.load_tracked()
        if not T.is_bare(data["paths"]) or T._norm(T.main_home(data["paths"])) != T._norm(home):
            return
        s, mods = look(home), data["mods"]
        mine, others = [m for m in mods if m.get("cnf_setup")], [m for m in mods if not m.get("cnf_setup")]
        by_hand = {"vise": any((m.get("installed") or {}).get("type") == "vise" for m in others),
                   "kerosene": any(m["name"].lower().startswith("kerosene") for m in others)}
        rows = [next((m for m in mine if m["name"] == r["name"]), r) for p, r in ROWS.items() if s[p] and _steps(home) and not by_hand[p]]
        if mine != rows:
            T.save_json(T.TRACKED, dict(data, mods=others + rows))


# ---------------------------------------------------------------- what the window shows

def state(home, network=True):
    """What the window says about the mods in this CNF, and what one press would do. Without network from what GitHub said last.
      which           what starts the mods now: "loader", "starter", or "" when nothing does; parts: what is there, with versions
      head            while nothing starts them: what to say first
      button, text    the press and what it does ("" when there's nothing to do); bytes: how much it downloads
      choices         when the person has to decide first: [{which, button, text, bytes, no: why this one can't be had right now, or ""}]
      kerosene        {which, button, text, bytes, no}: the press that adds Kerosene, None when it's there or there's something else to do first
      other           {which, button, text, no}: a quiet word about the other starter
      undo            [{what, button, text}]: the ways back (what: see undo)
      look            what to look out for; asked, error: of the last look at GitHub"""
    s, steps = look(home), _steps(home)
    half = bool(steps) and not steps[-1]["done"] and not _JOB.locked()
    place = "" if half or _way(s) else DLC if s["dlc"] else "The avrt.dll there now"   # what is in cnf-loader's place
    way, menu = _way(s) or "loader", bool(s["which"]) and not (half or s["both"] or s["kerosene"] or s["by_vise"])
    parts = _wants(s, way)
    for p in (parts + ["starter"] * (bool(place) or menu and way == "loader") + ["kerosene"] * menu) * network:
        if not 0 <= time.time() - (_kept(p).get("failed") or 0) < SOON:
            _quietly(_release, p, LOOK)
    if network:
        _quietly(_list)

    def press(way, which=""):
        """What one press would get: (the parts; in words; bytes)"""
        todo = [p for p in _wants(s, way, which) if _older(s, p, _kept(p).get("version"))]
        size = sum((_kept(p).get("file") or [0, 0])[1] or 0 for p in todo)
        name = {p: "its own starter" if p == "starter" else PARTS[p][0] for p in todo}
        names = [_named(name[p], _kept(p)["version"]) if _kept(p).get("version") else "the newest " * (p != "starter") + name[p] for p in todo]
        it = "them" if len(todo) > 1 else "it"
        return todo, "Orion gets %s from GitHub%s, checks %s and puts %s in CNF's folder." % (_and(names), " (%s)" % _mb(size) if size else "", it, it), size

    def missing(*parts):
        """Why one of these can't be had right now, or ""."""
        return next((_kept(p)["error"] for p in parts if not s[p] and not _kept(p).get("version") and _kept(p).get("error")), "")
    todo, words, size = press(way)
    use = {"loader": "Use cnf-loader", "starter": "Use Orion's own starter"}
    hooks = hooks_start(home) and s["hook"]   # (ViceHook is started without a starter, and it starts what is made for it)
    out = {"which": s["which"], "parts": [_named(n, v) for n, v in _there(home).items()], "button": "", "text": "", "bytes": size, "choices": [],
           "head": "Only %smods made for ViceHook start in CNF so far." % ("Kerosene and " * bool(s["kerosene"])) if hooks else "No mod starts in CNF yet.",
           "kerosene": None, "other": None, "undo": [], "look": _watch_out(home, s),
           "asked": min(_kept(p).get("asked") or 0 for p in parts) or None, "error": next((_kept(p)["error"] for p in parts if _kept(p).get("error")), None)}
    if half or s["both"]:
        out.update(button="Put it right", text="The last press was cut off halfway. This one puts back what was there, then starts anew." if half else
                   "cnf-loader and Orion's own starter are both there, and only one may be. Orion takes its own one out.")
    elif place:
        out["text"] = "Two things can start mods there, and only one of the two can be in. Orion gets either one from GitHub%s and checks it." % (
            " (%s%s)" % (_mb(size), " with VISE" if "vise" in todo else "") if size else "")
        out["choices"] = [
            {"which": "loader", "button": use["loader"], "bytes": size, "no": "", "text": "%s has to go out, because cnf-loader is a file of the same name. "
             "It goes into your Backups folder, and \"Take it out again\" brings it back." % place},
            {"which": "starter", "button": use["starter"], "bytes": press("starter")[2], "no": missing("starter"),
             "text": "%s stays in, and your mods start beside it. This starter is newer, and fewer mods have been tried with it." % place}]
    else:
        if not s["which"]:
            out.update(button="Set up mods for CNF", text="%s%s Files that are replaced go into your Backups folder first." % (
                words, " With that starter, Kerosene and VISE run side by side." if s["kerosene"] else ""))
        elif todo:
            out.update(button="Update" if any(s[p] for p in todo) else "Put VISE back" if hooks_start(home) else "Add VISE",
                       text="%s Your settings stay." % words)
        other = "starter" if way == "loader" else "loader"
        out["other"] = {"which": other, "button": use[other], "no": _not_loader(s) if other == "loader" else missing("starter"), "text":
                        ("VISE and ViceHook can both be on with it, and cnf-loader's page says to use only one of them." if s["vise"] and s["hook"] else
                         "%s and cnf-loader can't both be in. If you want the DLC pack, use Orion's own starter instead." % DLC) if way == "loader" else
                        "cnf-loader is the usual choice, and more mods have been tried with it.%s" % (" %s would have to go out." % DLC if s["dlc"] else "")}
    if menu:
        _, words, size = press("starter", "kerosene")
        out["kerosene"] = {"which": "kerosene", "button": "Add Kerosene", "bytes": size, "no": missing("starter", "vise", "kerosene"), "text":
                           "The mod menu that F7 opens, with the ViceHook it needs. %s%s %s" % (
                               words, " cnf-loader's page says to switch VISE off for Kerosene. So cnf-loader goes out and Orion's own starter comes in: "
                               "with that one VISE can stay on, and your mods stay, too." if way == "loader" else "", BLOCKS)}
    ways = [] if half or not steps else [("", functools.reduce(_join, steps))]
    if ways and s["kerosene"] and KEROSENE.lower() in _ours(home) and not _ours(home)[KEROSENE.lower()]["old"]:
        ways.append(("kerosene", {"what": {n: v for n, v in ways[0][1]["what"].items() if n in ("Kerosene", "ViceHook")}}))
    if ways and len(steps) > 1 and not (len(ways) > 1 and all(map(_menus, steps[-1]["files"])) and not (steps[-1]["what"].get("Kerosene") or [1])[0]):
        ways.append(("last", steps[-1]))   # (not when it would be the same press as the one before)
    for what, k in ways:
        back, gone = [_named(n, x) for n, (x, y) in k["what"].items() if x is not None], [_named(n, y) for n, (x, y) in k["what"].items() if x is None]
        starters = [k["what"][PARTS[p][0]][0] for p in ("loader", "starter") if PARTS[p][0] in k["what"]]
        ends = bool(starters) and not any(starters)
        says = ["%s out." % _are(gone, "goes", "go")] * bool(gone) + ["%s back." % _are(back, "comes", "come")] * bool(back) + [_stop(home, "then")] * ends
        out["undo"].append({"what": what, "text": " ".join(says + (_after_menu(home) if what == "kerosene" else [])) or "The files from before come back.",
                            "button": {"last": "Undo the last change", "kerosene": "Take Kerosene out"}.get(
                                what, "Take it out again" if ends else "Back to what was there before")})
    return out


def _watch_out(home, s):
    """What the person should know about this CNF, in sentences."""
    out, mine, seen = [], CNF.build(os.path.join(home, "cnf.exe")), _kept("works").get("cnf") or []
    lost = [f["name"] for r, f in _ours(home).items() if f["new"] and r in STARTS + (CNF.CORE, ENTRY, KEROSENE.lower(), HOOK.lower())]
    lost = [n for n in lost if not os.path.isfile(os.path.join(home, _place(home, n)))]
    if lost and not _JOB.locked() and _steps(home)[-1]["done"]:   # (not while a press goes on, or after one that was cut off)
        out.append("Orion put %s there, and now %s gone. If neither you nor an update of CNF took %s out, your virus protection may have: Windows Security > "
                   "Virus & threat protection > Protection history says so." % (_and(lost), *(("it's", "it") if len(lost) == 1 else ("they're", "them"))))
    if s["above"]:
        out.append("%s was put in by its own installer, which uses the mods folder %s. CNF's other mods belong in %s%s" % (
            "Kerosene" if s["kerosene"] else "ViceHook", s["above"], os.path.join(home, "mods"),
            ", so the press copies what is in the first one there, with its settings." if "vise" in _wants(s, _way(s) or "loader") else
            ". Update it with its own installer, or use Orion's own starter, which brings it there."))
    elif hooks_start(home):
        if os.path.isfile(os.path.join(home, _place(home, CNF.CORE))) and "vise" in _wants(s, _way(s) or "loader"):
            out.append("The %s beside cnf.exe is ViceHook's now: Kerosene's own installer puts it there. VISE needs that name, so VISE and its mods don't "
                       "start until a press puts VISE's file there again. Update Kerosene here, not with its own installer." % ENTRY)
    elif ENTRY in s["other"]:
        out.append("The %s beside cnf.exe belongs to something else. VISE needs that name, so a press puts VISE's own file there." % ENTRY)
    if s["off"]:
        out.append("VISE is switched off, so mods that need it don't start.")
    if s["which"] == "loader" and s["hook"] and s["vise"] and not s["off"]:
        out.append("VISE and ViceHook are both on, and cnf-loader's page says to use only one of them. With Orion's own starter they run side by side.")
    if _way(s) != "starter" and s["hook"] and not s["vise"]:
        out.append("The real ViceHook is in the mods folder, so Orion leaves VISE out: cnf-loader's page says to use only one of the two.")
    if s["which"] == "loader" and mine and seen and mine not in seen:
        out.append("cnf-loader's page names CNF build %s as tested, and yours is %s. If mods don't start, cnf-loader needs an update first."
                   % (_and(seen), mine))
    return out


# ---------------------------------------------------------------- which mods work: cnf-loader's own list

KINDS = (  # words in a heading of cnf-loader's page, what that means for the mods below it
    (r"not work|doesn.t work|broken", "no", "Doesn't work in CNF"),
    (r"not fully|not tested|untested", "untested", "Starts in CNF, but isn't fully tested there"),
    (r"installer", "installer", "Works in CNF, but needs its own installer"), (r"vise", "vise", "Works in CNF when VISE is on"),
    (r"drop|work", "works", "Works in CNF"))
MORE = re.compile(r"(larp|vodka|tequila|cnf|vise|vicehook|mod|asi|dll|for|x64|win|windows|gta|vi|rc|alpha|beta|v|\d)*")   # may follow a mod's name in a file's


def _text(s, most=300):
    """A piece of somebody's page as plain text: a link keeps its words, and everything else that isn't text goes."""
    to = r"\((?:[^()]|\([^()]*\))*\)"   # (an address may have brackets in it)
    s = re.sub(r"!\[[^\]]*\]" + to + "|<[^>]*>", "", s)
    s = re.sub(r"\\([^\w\s])", r"\1", re.sub(r"\[([^\]]*)\]" + to, r"\1", s).replace("`", "").replace("**", ""))
    return " ".join("".join(c if c.isprintable() else " " for c in s).split())[:most]


def _repo(url):
    """A project's address without what differs from link to link."""
    m = re.match(r"https?://(?:www\.)?([^/\s]+/[^/\s]+/[^/\s#?]+)", str(url or "").lower())
    return m[1].removesuffix(".git") if m else ""


def _read_list(text):
    """The tables of cnf-loader's README -> [{name, page, versions: [[version, only reported by players?]], note, kind, says}], what a mod's own installer
    asks for and what to choose, and the CNF builds it was tried with"""
    rows, choose, kind, says, head = [], [], "other", "", None
    for line in text.splitlines()[:5000]:
        line = line[:2000].strip()
        h = re.match(r"#+\s+(.+)", line)
        if h:
            says = _text(h[1], 80)
            kind, says = next(((k, s) for words, k, s in KINDS if re.search(words, says.lower())), ("other", says))
        if not line.startswith("|"):
            head = None
            continue
        cells = re.split(r"(?<!\\)\|", line[1:].removesuffix("|"))
        if head is None:   # a table starts with what its columns are
            head = [_text(c).lower() for c in cells]
            continue
        if re.fullmatch(r"[\s|:-]*", line):
            continue
        mod, ver = (next((i for i, c in enumerate(head) if w in c), None) for w in ("mod", "version"))
        if mod is not None and mod < len(cells) and _text(cells[mod]):
            name, link = _text(cells[mod], 80), re.search(r"\]\((https://[^)\s]+)", cells[mod])
            v = [_text(x, 40) for x in cells[ver].split(",")] if ver is not None and ver < len(cells) else []
            rows.append({"name": name, "page": _repo(link and link[1]), "kind": kind, "says": "Works in CNF" if name == "VISE" and kind == "vise" else says,
                         "versions": [[x.rstrip("* "), x.endswith("*")] for x in v if x.rstrip("* ")],
                         "note": " ".join(x for x in (_text(c) for i, c in enumerate(cells) if i not in (mod, ver)) if x)})
        elif mod is None and kind == "installer" and len(cells) == 2:
            choose.append([_text(c) for c in cells])
    return rows[:2000], choose[:20], re.findall(r"`([0-9a-f]{10})`", next((x for x in text.splitlines() if re.match(r"(?i)tested in cnf", x)), ""))


def _list():
    """Reads cnf-loader's own list of mods, at most once a day, and after a failed try an hour later. Something that can't be read never replaces it."""
    k, now = _kept("works"), time.time()
    if 0 <= now - (k.get("last") or 0) < DAY or 0 <= now - (k.get("failed") or 0) < 3600:
        return
    try:
        d = json.loads(SU._get("https://api.github.com/repos/%s/readme" % CNF.REPO, 4 << 20)[0])
        rows, choose, builds = _read_list(base64.b64decode(d["content"]).decode("utf-8", "replace"))
        if not rows:
            raise Refused("cnf-loader's page has no list of mods that Orion can read.")
        _keep("works", {"rows": rows, "choose": choose, "cnf": builds, "last": now})
    except Exception as e:
        _keep("works", dict(k, error=_why(e), failed=now))


def works(name, files=(), page="", which=""):
    """What cnf-loader's page says about a mod, from the list kept here (never asks the network) -> None when it isn't on it, or {kind: works, vise, installer,
    untested, no or other; text: first how it does in CNF, with the versions, then what the page adds, and what to choose in the mod's own installer}. It is
    plain text from the internet: the window has to escape it. files: the mod's files; page: its project's address; which: what starts the mods there"""
    k, hit = _kept("works"), (0, 0, None)
    said, stems = T._alnum(name), {T._alnum(os.path.splitext(re.split(r"[\\/]", f)[-1])[0]) for f in files}
    for r in k.get("rows") or []:
        for key in {T._alnum(r["name"]), T._alnum(r["page"].rsplit("/", 1)[-1])} - {""}:
            sure = 4 if page and r["page"] == _repo(page) else 3 if key == said else 2 if key in stems else \
                1 if len(key) > 3 and said.startswith(key) and MORE.fullmatch(said[len(key):]) else 0
            hit = max(hit, (sure, len(key), r), key=lambda x: x[:2]) if sure else hit
    r = hit[2]
    if not r:
        return None
    tried, told = ([v for v, star in r["versions"] if bool(star) == x] for x in (False, True))
    how = _and(["seen with " + ", ".join(tried)] * bool(tried) + [("" if tried else "seen ") + "by players with " + ", ".join(told)] * bool(told))
    says = 'It is on cnf-loader\'s page under "%s"' % r["says"] if r["kind"] == "other" else r["says"]
    says = says.replace("in CNF", "in CNF with cnf-loader", 1) if which == "starter" else says   # (nobody made that list with our own starter)
    note = re.sub("(?i)[,;]?( and)? *(turn|switch) VISE off", "", r["note"]) if which == "starter" else r["note"]   # (that's for cnf-loader only)
    more = ["cnf-loader's page adds: %s." % note.strip(" .")] * bool(note.strip(" ."))
    more += ["If its installer asks for %s: choose %s." % tuple(x) for x in k.get("choose") or [] if r["kind"] == "installer"]
    return {"kind": r["kind"], "text": " ".join(["%s%s." % (says, " (%s)" % how if how else "")] + more)}


_quietly(lambda: CNF.LOADERS.update(_kept("seen")))   # (the releases that GitHub named before)
