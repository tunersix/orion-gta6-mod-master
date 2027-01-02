# One press for CNF: cnf-loader or Orion's own starter, VISE, and Kerosene: in, updated, out again, and everything that can go wrong on the way.
# py -3 -I tests\cnf_setup_test.py      (made-up folders and a pretend GitHub: nothing of your own is read or changed, nothing reaches the internet)
import base64, hashlib, io, json, os, re, shutil, ssl, struct, subprocess, sys, tempfile, time, types, urllib.parse, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
ORION = next(p for p in (TOP, os.path.join(os.path.dirname(TOP), "orion-cnf")) if os.path.exists(os.path.join(p, "gta6tools.py")))
ROOT = tempfile.mkdtemp(prefix="orionSetup")
B = ROOT + "\\1\\2\\3\\4\\5\\6\\it's é & co (x86)"   # (deep, because Orion also looks in the folders above a launcher: your own must stay out of sight)
H, LOCAL, X, BK, G = B + r"\home", B + r"\local", B + r"\cnf\bin", B + r"\my backups", B + r"\the game"
for d in (H + r"\state", LOCAL + r"\cnf", X, G + r"\data\ttdb"):
    os.makedirs(d)
sys.modules["webview"] = types.ModuleType("webview")   # (no window is opened)
os.environ.update(ORION_HOME=H, LOCALAPPDATA=LOCAL)
for k in ("GITHUB_TOKEN", "VIRUSTOTAL_API_KEY", "MALWAREBAZAAR_AUTH_KEY"):
    os.environ.pop(k, None)
sys.dont_write_bytecode = True
sys.path[:0] = [TOP, ORION, os.path.join(ORION, "lib"), os.path.join(ORION, "tests")]
import cnf_launcher as C
import cnf_setup as S
import fake_github as FG
import gta6tools as T
import launchers as L
assert T.DATA == H
known, S.KNOWN = S.KNOWN, ("", 0, "")   # (the pretend GitHub has a starter of its own)
names = [set()]
T.process_names = lambda: names[0]   # (a game that runs on this PC right now has no say here)
S.SU.time = types.SimpleNamespace(time=time.time, sleep=lambda s: None, strftime=time.strftime, localtime=time.localtime)   # (nobody waits for a busy file)
real = {f: getattr(os, f) for f in ("replace", "remove")}
synced = []
os.fsync = synced.append   # (hundreds of files go in and out here: a hard disk would need minutes to be sure of each)
ssl.SSLContext.load_default_certs = lambda *a: None   # (the pretend GitHub needs no certificate, and reading Windows' list takes its time)
n = bad = 0
scans, FOUND, scan = [], {}, S.modscan.scan   # scans: what Orion's safety check was asked about; FOUND: {words in a download's name: what it finds there}


def scanned(download, unpacked=None):
    """The safety check, without Microsoft Defender and the long look into each file."""
    here, name = os.path.dirname(download), os.path.basename(download)
    scans.append((name, rd(download), tree(unpacked) if unpacked else None, sorted(os.listdir(here))))
    hit = next((x for k, x in FOUND.items() if k in name), [])
    if isinstance(hit, Exception):
        raise hit
    return {"verdict": hit[0][0] if hit else "safe", "summary": "", "findings": [dict(zip(("level", "file", "what"), f)) for f in hit]}


S.modscan.scan = scanned


def ok(what, good, info=""):
    global n, bad
    n, bad = n + 1, bad + (not good)
    if not good:
        print("FAIL", what, "->", str(info)[:900])


def w(p, b=b"x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b if isinstance(b, bytes) else b.encode())


def rd(*p):
    with open(os.path.join(*p), "rb") as f:
        return f.read()


def tree(d=X):
    return {os.path.relpath(os.path.join(a, f), d): rd(a, f) for a, _, fs in os.walk(d) for f in fs}


def zipped(files, how=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            i = zipfile.ZipInfo(k)
            i.external_attr = how or 0
            z.writestr(i, v)
            i.orig_filename = k
    return b.getvalue()


# ---------------------------------------------------------------- the files: made-up ones, with the marks the real ones have
sha = lambda b: hashlib.sha256(b).hexdigest()
loader = lambda v: b"MZ cnf_loader_first mods.log\0cnf-loader %s\n\0" % v.encode() + b"l" * 30000
DLC, TRUEKEYS, OTHER, HOOK = b"MZ logs\\cnf-owned-addon.log", b"MZ truekeys_dll_main\0", b"MZ something", b"MZ the real ViceHook"


def own_dll(v, name="CNF mod starter"):
    """The starter's file (or another program) with version details laid out as Windows has them."""
    def said(k, x):
        b = b"\0" * 6 + k.encode("utf-16-le") + b"\0\0"
        b = b.ljust(len(b) + 3 & ~3, b"\0") + x.encode("utf-16-le") + b"\0\0"
        return struct.pack("<HHH", len(b), len(x) + 1, 1) + b[6:].ljust(len(b) - 6 + 3 & ~3, b"\0")
    return b"MZ" + b"\0" * 62 + said("FileDescription", "Mod starter") + said("FileVersion", v) + said("ProductName", name)


def vise(v, **more):
    f = {"vise_core.dll": "MZ vise_core " + v, "xinput1_4.dll": "MZ starts vise_core.dll " + v, "ViceHook.dll": "MZ " + "\0".join("VISE Project\0") + v, "vise.ini": "[vise]\ntick_hz = 60\n; " + v,
         "vise-bundle.json": json.dumps({"version": v, "platform": "windows-x64", "entry_proxy": "xinput1_4.dll", "core_library": "vise_core.dll", "compat_libraries": ["ViceHook.dll"],
                                         "preserved_user_files": ["vise.ini", "plugins/vise-menu-settings.json", "plugins/vise-mnk.ini", "plugins/locales/"]}),
         "plugins/vise-luau.asi": "MZ luau " + v, "plugins/vise-menu.asi": "MZ menu " + v, "plugins/.disabled/vise-console.asi": "MZ console " + v, "plugins/locales/de.json": "{} " + v,
         "scripts/examples/heartbeat.luau": "-- " + v, "profiles/1.0.2.1.json": "{} " + v, "licenses/VISE.txt": "MIT", "mods/README.txt": "Drop files here", "mods/stream/README.txt": "And here",
         "README.md": "no", "Install-VISE.cmd": "no", "docs/a.md": "no", "tools/vise-manage.py": "no", "sdk/vise.h": "no", "optional/kerosene.zip": "no", "SHA256SUMS.txt": "no"}
    f.update({k.replace("__", "/"): x for k, x in more.items()})
    return {"VISE-Runner-Bundle-%s-windows-x64/%s" % (v, k): x for k, x in f.items() if x is not None}


def own(v, cnf=("ee424ca0e9",), **change):
    f = {"wevtapi.dll": own_dll(v), "plugins/zz-cnf-starter.asi": b"MZ starter for VISE " + v.encode(), "mods/cnf-starter.ini": b"[starter]\nstorage=1\n; " + v.encode()}
    about = {"name": "CNF mod starter", "version": v, "cnf": list(cnf), "files": {k: sha(x) for k, x in f.items()}}
    return dict(f, **{"cnf-starter.json": json.dumps(dict(about, **change)), "LICENSE": "MIT", "README.txt": "Hello"})


def kerosene(v, hook="0.40.1", **more):
    """What its larp.zip has in it (0.15.7-alpha)."""
    f = {"mods/Kerosene.asi": own_dll(v, "Kerosene"), "mods/ViceHook.dll": own_dll(hook, "ViceHook"), "mods/Kerosene/vehicles.txt": "cars " + v, "mods/Kerosene/items.txt": "items " + v,
         "mods/Kerosene/locales/de.ini": "[de] " + v, "mods/Kerosene/themes/ocean.ini": "[theme] " + v, "mods/Kerosene/banner/a.png": "PNG", "mods/Kerosene/version.txt": v,
         "mods/Kerosene/update.bat": "no", "mods/Kerosene/update.sh": "no", "mods/Kerosene/updater/update.ps1": "no", "bin/xinput1_4.dll": START, "sdl3/SDL3.dll": "MZ no",
         "install.bat": "no", "README.txt": "no", "LICENSE": "no"}
    f.update({k.replace("__", "/"): x for k, x in more.items()})
    return {k: x for k, x in f.items() if x is not None}


START = own_dll("0.40.1", "ViceHook") + b"start file"   # ViceHook's own start file, which Kerosene's installer puts beside cnf.exe
menu = lambda v, hook="0.40.1": {k.replace("/", "\\"): x if isinstance(x, bytes) else x.encode() for k, x in kerosene(v, hook).items()
                                 if k.startswith("mods/") and "/update" not in k}   # what of it goes in
README = (rd(HERE, "cnf-loader-readme.md").decode() if os.path.exists(os.path.join(HERE, "cnf-loader-readme.md")) else "") or r"""
# cnf-loader

Tested in cnf `ee424ca0e9`. Other mods made for larp, VODKA, ViceHook or VISE most likely work as well.

### Drop the download

| Mod | Version | |
| --- | --- | --- |
| [cnf-weather](https://github.com/scarlettdoppler/cnf-weather/releases) | 0.9.6-cnf.1 | Weather. Needs VISE or ViceHook. F12 opens the menu |
| FairRaces | 0.4.1 \* | |
| [JF PC Native Controls](https://git.gtahub.st/jfmmm/jf-pc-native-controls/releases) | 1.7.0-rc.2, 1.7.0-rc.3 \* | 1.6.0 can crash at the start |
| [Kerosene](https://github.com/ACDevkit/Kerosene/releases) | 0.15.6-alpha | Drop the `larp.zip`, which has ViceHook in it, and turn VISE off |
| [ViceHook](https://github.com/0x000NULL/vicehook) with ViceMenu | 0.39.0 | Turn VISE off |

### Install VISE, then drop the download

Press Install next to VISE in the mod manager.

| Mod | Version | |
| --- | --- | --- |
| [VISE](https://github.com/letilav0/VISE) | 1.2.6 | |
| [Parq](https://github.com/bagelshootingvertigo/vise-parq) | 0.4.4-alpha | With ViceGarage its phone messages are off |

### Use the mod's own installer

| Mod | Version | |
| --- | --- | --- |
| [Leonida Outfitters](https://github.com/SirReborn/leonida-outfitters) | 2.4.1 | Install VISE first. Choose `bin\cnf.exe` |
| [Welcome to Miami](https://github.com/robin00795/gta6-welcome-to-miami) | 1.3 \* | |

What an installer asks for is one of these:

| Asks for | Choose |
| --- | --- |
| the launcher, or the program that runs the game | `bin\cnf.exe` |
| the mods folder | `bin\mods`, not a `mods` folder next to `bin` |

### Not fully tested

| Mod | Version | |
| --- | --- | --- |
| [ViceGarage](https://github.com/vicegarage/vicegarage) | 0.6.1 | Needs VISE |
| [ViceGaragePics](https://github.com/vicegarage/ViceGaragePics) | 0.4.1 | Needs VISE |
| gta6_wheel | 0.3.0 | |

### Not working

| Mod | Version | |
| --- | --- | --- |
| [NativeFirstPerson](https://github.com/0xAuro/NativeFirstPerson) | 0.7.1 \* | Ends the game with exit code 3 |

\* Reported by players.
"""


# ---------------------------------------------------------------- the pretend GitHub, for four projects at once

class Hub(FG.GitHub):
    def __init__(self):
        self.repos, self.readme = {}, README   # {project: (tag, {file: bytes}, what the API says differently: {file: {...}})}
        super().__init__("")

    def normal(self):
        super().normal()
        self.cut = {}   # {file: it ends after so many bytes}

    def answer(self, h):
        host, path = h.headers.get("Host", "").split(":")[0], urllib.parse.unquote(urllib.parse.urlsplit(h.path).path)
        self.asked.append((host, path, h.headers.get("User-Agent")))

        def send(code, b=b"", length=None, **more):
            h.send_response(code)
            for k, v in dict({"Content-Length": len(b) if length is None else length}, **more).items():
                h.send_header(k.replace("_", "-"), str(v))
            h.end_headers()
            h.wfile.write(b)
            h.close_connection = True
        part = path.strip("/").split("/")
        if host == FG.API:
            if self.limit:
                return send(403, b'{"message": "API rate limit exceeded"}', x_ratelimit_remaining=0, x_ratelimit_reset=int(time.time()) + 1800)
            if self.html is not None:
                return send(200, self.html.encode())
            tag, files, change = self.repos.get("/".join(part[1:3]), (None, {}, {}))
            if part[3:] == ["readme"] and self.readme:
                return send(200, json.dumps({"name": "README.md", "encoding": "base64", "content": base64.encodebytes(self.readme.encode()).decode()}).encode())
            files = [dict({"name": k, "size": len(b), "digest": "sha256:" + sha(b), "state": "uploaded"}, **change.get(k, {})) for k, b in files.items()]
            this = {"tag_name": tag, "draft": False, "prerelease": False, "assets": files, "body": "Notes"}
            if tag and part[3:] == ["releases", "latest"] and "starter" not in tag:   # (Orion's own newest release is always an Orion)
                return send(200, json.dumps(this).encode())
            if tag and part[3:] == ["releases"]:
                return send(200, json.dumps(OTHERS + [this]).encode())
            return send(404, b'{"message": "Not Found"}')
        if host == FG.WEB and part[2:4] == ["releases", "download"]:
            return send(302, Location=self.store + "/f/" + urllib.parse.quote("/".join(part)))
        if host == FG.STORE and part[0] == "f":
            tag, files, _ = self.repos["/".join(part[1:3])]
            b = files.get(part[-1]) if part[5] == tag else None
            return send(404) if b is None else send(200, b[:self.cut.get(part[-1], len(b))], len(b))
        send(404)


OFF, LEAKS = [], []
# what else lies among Orion's releases: an Orion, a starter somebody only tries out, and names that aren't a starter's
OTHERS = [{"tag_name": x, "draft": False, "prerelease": pre, "assets": [{"name": "CNF-starter-9.0.0.zip", "size": 9, "digest": "sha256:" + "9" * 64}]}
          for x, pre in (("v9.9.9", False), ("cnf-starter-9.0.0", True), ("cnf-starter-9.1", False), ("my-cnf-starter-9.0.0", False))]
hub = Hub()
FG.only_here(hub.port, LEAKS, OFF)


def out(part, v, change=None, files=None):
    """This is the newest release of a part now."""
    repo = {"loader": C.REPO, "vise": "letilav0/VISE", "starter": S.SU.REPO, "kerosene": "ACDevkit/Kerosene"}[part]
    if files is None:
        if part == "loader":
            files = {"avrt.dll": loader(v), "cnf-mods.exe": b"MZ manager"}
            files["SHA256SUMS"] = "".join("%s *%s\n" % (sha(b), k) for k, b in files.items()).encode()
        elif part == "vise":
            files = {"VISE-Runner-Bundle-%s-windows-x64.zip" % v: zipped(vise(v)), "VISE-Developer-SDK-%s.zip" % v: b"PK no"}
            files["SHA256SUMS.txt"] = "".join("%s  %s\n" % (sha(b), k) for k, b in files.items()).encode()
        elif part == "kerosene":
            files = {"Kerosene-%s-victory-darner.zip" % v: b"PK no", "Kerosene-%s-larp.zip" % v: zipped(kerosene(v))}
            files["Kerosene-%s-SHA256SUMS.txt" % v] = "".join("%s  %s\r\n" % (sha(b), k) for k, b in files.items()).encode()
        else:
            files = {"CNF-starter-%s.zip" % v: zipped(own(v))}
    hub.repos[repo] = (("cnf-starter-" if part == "starter" else "v") + v, files, change or {})
    return files


def asked_anew():
    """GitHub's answers of before are forgotten, as they are after a few hours."""
    if os.path.exists(S._file("look.json")):
        os.remove(S._file("look.json"))


PATHS = {"runner": X, "main": "cnf", "cnf": X, "mod_backups": BK}


def fresh(files=None, **paths):
    """A new CNF folder with these files in it, and an Orion that has never done anything."""
    for d in (B + r"\cnf", BK, H + r"\state\cnf-setup"):
        shutil.rmtree(d, ignore_errors=True)
    for k, b in dict({"cnf.exe": b"MZ\0ee424ca0e9\0and more\0", "settings.md": "CNF's own", r"licenses\sdl\LICENSE.txt": "zlib", r"D3D12\D3D12Core.dll": "MZ"}, **(files or {})).items():
        w(X + "\\" + k, b)
    T.save_json(T.TRACKED, {"paths": dict(PATHS, **paths), "mods": []})
    T._WHERE.clear()
    names[0] = set()
    hub.normal()
    FOUND.clear()
    out("loader", "0.3.7"), out("vise", "1.3.0"), out("starter", "2.0.0"), out("kerosene", "0.15.7-alpha")
    return tree()


# at no moment both starters may be there: looked at after every single change of a file in CNF's folder
seen_both, moves = [], []


def watched(f):
    def g(*a):
        r = real[f](*a)
        if str(a[-1]).lower().startswith(X.lower()):
            moves.append((f, os.path.relpath(a[-1], X)))
            a, b = (X + "\\" + k for k in S.STARTS)
            if os.path.exists(a) and os.path.exists(b) and S._starts("avrt.dll", rd(a)) and S._starts("wevtapi.dll", rd(b)):
                seen_both.append(moves[-1])
            if STOP.get((f, moves[-1][1].lower())):
                raise STOP[f, moves[-1][1].lower()]
        return r
    return g


STOP = {}   # {(what, file): the error that comes right after that change}
os.replace, os.remove = watched("replace"), watched("remove")


def spare():
    """Copies in the Backups folder that no way back needs, but for what the person had there or has changed."""
    need, came = {f["copy"] for k in S._steps(X) for f in k["files"].values()}, {loader(v) for v in ("0.3.7", "0.3.8")} | {own_dll(v) for v in ("2.0.0", "2.1.0")}
    came |= {x for v in ("0.15.7-alpha", "0.16.0-alpha") for x in menu(v).values()}
    came |= {x if isinstance(x, bytes) else x.encode() for v in ("1.3.0", "1.3.1") for x in vise(v).values()}
    return [k for k, b in (tree(BK) if os.path.isdir(BK) else {}).items() if os.path.join(BK, k) not in need and b in came]


def refused(what, needle, which=""):
    """This press must not change anything, and say why."""
    had, back = tree(), tree(BK) if os.path.isdir(BK) else {}
    r = S.setup(X, which)
    now = tree(BK) if os.path.isdir(BK) else {}
    ok(what, not r["ok"] and re.search(needle, r["msg"]) and "Nothing was changed" in r["msg"] and tree() == had and now == back and not S._steps(X), (r["msg"], sorted(set(tree()) ^ set(had)), sorted(now)))
    return r["msg"]


# ---------------------------------------------------------------- the first time, with nothing there
empty = fresh()
s = S.state(X, network=False)
ok("without network nobody is asked", not hub.asked and s["button"] == "Set up mods for CNF" and s["which"] == "" and not s["undo"] and not s["choices"], (hub.asked, s))
ok("and the words fit when nothing is known yet", "the newest cnf-loader and the newest VISE" in s["text"] and s["bytes"] == 0, s["text"])
s = S.state(X)
ok("the window says what one press does, and how much it downloads", all(x in s["text"] for x in ("cnf-loader 0.3.7", "VISE 1.3.0", "MB", "Backups folder")) and
   s["bytes"] == len(loader("0.3.7")) + len(hub.repos["letilav0/VISE"][1]["VISE-Runner-Bundle-1.3.0-windows-x64.zip"]) and not s["error"], s)
ok("the other starter is only mentioned", s["other"]["which"] == "starter" and s["other"]["button"] == "Use Orion's own starter" and "DLC pack" in s["other"]["text"], s["other"])
many = len(hub.asked)
S.state(X)
ok("a second look doesn't ask GitHub again", len(hub.asked) == many, hub.asked[many:])
said, synced[:] = [], []
r = S.setup(X, progress=said.append)
want = {k.split("/", 1)[1].replace("/", "\\"): (v if isinstance(v, bytes) else v.encode()) for k, v in vise("1.3.0").items()
        if k.split("/")[1] not in ("README.md", "Install-VISE.cmd", "docs", "tools", "sdk", "optional", "SHA256SUMS.txt")}
ok("one press: cnf-loader and VISE are in, and nothing else changed", r["ok"] and tree() == dict(empty, **want, **{"avrt.dll": loader("0.3.7")}), (r["msg"], sorted(set(tree()) ^ set(dict(empty, **want)))))
ok("and it says so", all(x in r["msg"] for x in ("Mods start in CNF now", "cnf-loader 0.3.7 and VISE 1.3.0 are in", "next time CNF starts")), r["msg"])
ok("programs and settings are on the drive for sure, not only on their way", len(synced) >= sum(k.endswith((".dll", ".asi", ".ini")) for k in want) + 1, len(synced))
ok("it tells how far it is", any("Downloading VISE 1.3.0" in x and "MB" in x for x in said) and said[-1].startswith("Putting"), said[-3:])
ok("only GitHub was asked, by the name Orion", {x[2] for x in hub.asked} == {"Orion"} and {x[0] for x in hub.asked} <= {FG.API, FG.WEB, FG.STORE}, {x[0] for x in hub.asked})
many = len(hub.asked)
ok("the window knows how large Kerosene is, without another question", "Kerosene 0.15.7-alpha from GitHub (" in S.state(X, network=False)["kerosene"]["text"] and len(hub.asked) == many, S.state(X, network=False)["kerosene"])
ok("Orion knows now that mods start", C.why_not(X) == "" and C.loader(X)[0] == "cnf-loader", C.loader(X))
s = S.state(X)
ok("the window: nothing to do but Kerosene, and one way back", s["kerosene"]["button"] == "Add Kerosene" and s["which"] == "loader" and s["parts"] == ["cnf-loader 0.3.7", "VISE 1.3.0"] and s["button"] == "" and [u["button"] for u in s["undo"]] == ["Take it out again"] and
   "cnf-loader 0.3.7 and VISE 1.3.0 go out" in s["undo"][0]["text"] and "No mod starts in CNF then" in s["undo"][0]["text"], s)
r = S.setup(X)
ok("a second press has nothing to do", r["ok"] and "Nothing to do: cnf-loader 0.3.7 and VISE 1.3.0 are the newest there are" in r["msg"] and len(S._steps(X)) == 1, r["msg"])
vrow = [m for m in T.load_tracked()["mods"] if m["name"] == "VISE"]
ok("VISE has a line with a switch in My mods", len(vrow) == 1 and next(x for x in T.manager_view()["rows"] if x["name"] == "VISE")["state"] == "on", vrow)
r = T.mod_set("VISE", False)
s = S.state(X, False)
ok("which switches VISE off", r["ok"] and os.path.exists(X + r"\vise_core.dll.off") and s["parts"][1] == "VISE 1.3.0" and any("switched off" in x for x in s["look"]), (r["msg"], s["look"]))
T.mod_set("VISE", True)
w(X + r"\mods\My mod.dll", "MZ mine")
said = []
r = S.undo(X, "", said.append)
ok("taking out says what goes on, too", said == ["Putting back what was there before..."], said)
ok("taken out again: CNF's folder is as it was, and the person's mod stays", r["ok"] and tree() == dict(empty, **{r"mods\My mod.dll": b"MZ mine"}) and not os.path.exists(X + r"\plugins") and
   "No mod starts in CNF now. Your mods stay where they are." in r["msg"] and "cnf-loader 0.3.7 and VISE 1.3.0 are out" in r["msg"], (r["msg"], sorted(tree())))
ok("its line in My mods went with it, and nothing is left in the Backups folder", not T.load_tracked()["mods"] and not (os.path.isdir(BK) and tree(BK)), T.load_tracked()["mods"])
ok("a second undo says there's nothing", not S.undo(X)["ok"] and "put nothing into" in S.undo(X)["msg"], S.undo(X)["msg"])

# ---------------------------------------------------------------- updates: cnf-loader, then VISE, with settings and switched-off files
fresh()
S.setup(X)
w(X + r"\vise.ini", "[vise]\ntick_hz = 30")   # the person's own now
w(X + r"\plugins\vise-menu-settings.json", "{\"key\": \"F4\"}")
real["replace"](X + r"\vise_core.dll", X + r"\vise_core.dll.off")   # switched off by Orion, a script by cnf-loader's manager, and the console switched on by hand
real["replace"](X + r"\scripts\examples\heartbeat.luau", X + r"\scripts\examples\heartbeat.luau.disabled")
real["replace"](X + r"\plugins\.disabled\vise-console.asi", X + r"\plugins\vise-console.asi")
between = tree()
out("loader", "0.3.8")
asked_anew()
s = S.state(X)
ok("a newer cnf-loader is out: one button, and VISE isn't named", s["button"] == "Update" and "cnf-loader 0.3.8" in s["text"] and "VISE" not in s["text"] and s["bytes"] == len(loader("0.3.8")), s)
r = S.setup(X)
ok("an update of cnf-loader changes that one file", r["ok"] and "cnf-loader is 0.3.8 now (it was 0.3.7)" in r["msg"] and tree() == dict(between, **{"avrt.dll": loader("0.3.8")}), r["msg"])
new = vise("1.3.1", scripts__examples__heartbeat_luau=None)
new = {k: v for k, v in new.items() if "heartbeat" not in k}
new.update({"VISE-Runner-Bundle-1.3.1-windows-x64/scripts/examples/new.luau": "-- new", "VISE-Runner-Bundle-1.3.1-windows-x64/helper.dll": "MZ helper"})
k = "VISE-Runner-Bundle-1.3.1-windows-x64/vise-bundle.json"
new[k] = json.dumps(dict(json.loads(new[k]), compat_libraries=["ViceHook.dll", "helper.dll"]))
b = zipped(new)
out("vise", "1.3.1", files={"VISE-Runner-Bundle-1.3.1-windows-x64.zip": b, "SHA256SUMS.txt": ("%s  VISE-Runner-Bundle-1.3.1-windows-x64.zip" % sha(b)).encode()})
asked_anew()
r = S.setup(X)
t = tree()
ok("an update of VISE", r["ok"] and "VISE is 1.3.1 now (it was 1.3.0)" in r["msg"] and "VISE stays switched off" in r["msg"] and t["xinput1_4.dll"].endswith(b"1.3.1") and t["helper.dll"] == b"MZ helper", r["msg"])
ok("the person's settings stay, and what's switched off stays off", t["vise.ini"] == b"[vise]\ntick_hz = 30" and t[r"plugins\vise-menu-settings.json"] == between[r"plugins\vise-menu-settings.json"] and
   "vise_core.dll" not in t and t["vise_core.dll.off"].endswith(b"1.3.1") and t[r"plugins\vise-console.asi"].endswith(b"1.3.1") and r"plugins\.disabled\vise-console.asi" not in t, sorted(t))
ok("settings nobody changed are the new ones", t[r"plugins\locales\de.json"].endswith(b"1.3.1"))
ok("what VISE doesn't bring any more is gone, what is new is there", not any("heartbeat" in x for x in t) and t[r"scripts\examples\new.luau"] == b"-- new", sorted(t))
s = S.state(X, False)
ok("two ways back now", [u["what"] for u in s["undo"]] == ["", "last"] and "VISE 1.3.0 comes back" in s["undo"][1]["text"] and len(S._steps(X)) == 2, s["undo"])
ok("the Backups folder keeps only what these two need", not spare() and len(tree(BK)) == sum(bool(f["copy"]) for k in S._steps(X) for f in k["files"].values()), (spare(), len(tree(BK))))
r = S.undo(X, "last")
ok("the last press is taken back exactly", r["ok"] and tree() == dict(between, **{"avrt.dll": loader("0.3.8")}) and "VISE is 1.3.0 now" in r["msg"], (r["msg"], {k for k in set(tree()) | set(between) if tree().get(k) != between.get(k)}))
r = S.undo(X)
ok("then everything: what the person changed stays and is named", r["ok"] and tree() == dict(empty, **{"vise.ini": between["vise.ini"], r"plugins\vise-menu-settings.json": between[r"plugins\vise-menu-settings.json"]}) and
   "You changed vise.ini since" in r["msg"] and not tree(BK), (r["msg"], sorted(set(tree()) - set(empty)), sorted(tree(BK))))

# ---------------------------------------------------------------- a cnf-loader and a VISE the person put there by hand
by_hand = {k.split("/", 1)[1].replace("/", "\\"): v for k, v in vise("1.2.6").items() if k.split("/")[1] not in ("README.md", "docs", "tools", "sdk", "optional")}
had = fresh(dict(by_hand, **{"avrt.dll": loader("0.3.5"), "vise.ini": "[vise]\n; mine", r"mods\vise_core.dll": "MZ vise_core twice", r"mods\xinput1_4.dll": "MZ vise_core twice",
                          r"mods\ViceHook.dll": "MZ " + "\0".join("VISE Project\0")}))
r = S.setup(X)
t = tree()
ok("an older set-up made by hand is brought up to date, its settings stay", r["ok"] and t["avrt.dll"] == loader("0.3.7") and t["vise_core.dll"].endswith(b"1.3.0") and t["vise.ini"] == b"[vise]\n; mine", r["msg"])
ok("and a VISE in the mods folder, which would start a second time, goes", not any(x.startswith("mods\\") and x.endswith(".dll") for x in t), sorted(t))
s = S.state(X)
ok("the way back names what comes back", s["undo"][0]["button"] == "Back to what was there before" and "cnf-loader 0.3.5 and VISE 1.2.6 come back" in s["undo"][0]["text"] and "No mod" not in s["undo"][0]["text"], s["undo"])
r = S.undo(X)
ok("and brings back every byte of it", r["ok"] and tree() == had, {k for k in set(tree()) | set(had) if tree().get(k) != had.get(k)})
fresh({"avrt.dll": loader("0.4.0"), "vise_core.dll": "MZ vise_core", "xinput1_4.dll": "MZ vise_core"})
s = S.state(X)
ok("a newer cnf-loader than the newest release stays, a VISE that isn't whole is replaced", s["button"] == "Update" and "VISE 1.3.0" in s["text"] and "cnf-loader" not in s["text"] and S.setup(X)["ok"] and
   rd(X, "avrt.dll") == loader("0.4.0") and rd(X, "ViceHook.dll"), s["text"])
fresh({"xinput1_4.dll": "MZ of a gamepad tool"})
ok("a start file that isn't VISE's: said first, and kept", any("belongs to something else" in x for x in S.state(X)["look"]) and "Another xinput1_4.dll is out. What was there before is kept in" in S.setup(X)["msg"] and
   any(b == b"MZ of a gamepad tool" for b in tree(BK).values()) and S.undo(X)["ok"] and rd(X, "xinput1_4.dll") == b"MZ of a gamepad tool")

# ---------------------------------------------------------------- CNF's DLC pack has the same file name: the person decides
dlc = fresh({"AVRT.dll": DLC})
s = S.state(X)
ok("with the DLC pack there are two choices, each in two short sentences", [c["which"] for c in s["choices"]] == ["loader", "starter"] and s["button"] == "" and all(c["text"].count(". ") == 1 for c in s["choices"]) and
   "has to go out" in s["choices"][0]["text"] and "stays in" in s["choices"][1]["text"] and not any(c["no"] for c in s["choices"]) and all(c["bytes"] for c in s["choices"])
   and " MB with VISE) and checks it" in s["text"], (s["text"], s["choices"]))
r = S.setup(X)
ok("without a choice nothing changes", not r["ok"] and r["ask"] and "DLC pack" in r["msg"] and tree() == dlc, r["msg"])
r = S.setup(X, "loader")
ok("cnf-loader: the DLC pack is out, and kept", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and "CNF's DLC pack is out. What was there before is kept in" in r["msg"] and DLC in tree(BK).values(), r["msg"])
r = S.undo(X)
ok("and comes back, by the name it had", r["ok"] and tree() == dlc and "AVRT.dll" in os.listdir(X) and "CNF's DLC pack is in" in r["msg"], (r["msg"], os.listdir(X)))
r = S.setup(X, "starter")
t = tree()
ok("our own starter: both stay in", r["ok"] and t["AVRT.dll"] == DLC and t["wevtapi.dll"] == own_dll("2.0.0") and r"plugins\zz-cnf-starter.asi" in t and r"mods\cnf-starter.ini" in t and t["vise_core.dll"] and
   not any(x in t for x in ("LICENSE", "README.txt", "cnf-starter.json")), (r["msg"], sorted(t)))
s = S.state(X)
ok("the window then", s["which"] == "starter" and s["parts"] == ["Orion's own starter 2.0.0", "VISE 1.3.0", "CNF's DLC pack"] and s["button"] == "" and s["other"]["which"] == "loader" and "DLC pack would have to go" in s["other"]["text"], s)
w(X + r"\mods\cnf-starter.ini", "[starter]\nstorage=0")
out("starter", "2.1.0")
out("vise", "1.3.1")
asked_anew()
s, r = S.state(X), S.setup(X)
ok("its update keeps the person's settings, and brings the newer VISE along", s["button"] == "Update" and r["ok"] and rd(X, "wevtapi.dll") == own_dll("2.1.0") and rd(X, "mods", "cnf-starter.ini").endswith(b"storage=0") and
   rd(X, "vise_core.dll").endswith(b"1.3.1") and "Orion's own starter is 2.1.0 now (it was 2.0.0)" in r["msg"], (s["text"], r["msg"]))

# ---------------------------------------------------------------- from one starter to the other, and back: never both
r = S.setup(X, "loader")
t = tree()
ok("from ours to cnf-loader", r["ok"] and t["avrt.dll" if "avrt.dll" in t else "AVRT.dll"] == loader("0.3.7") and "wevtapi.dll" not in t and r"plugins\zz-cnf-starter.asi" not in t and DLC in tree(BK).values(), (r["msg"], sorted(t)))
ok("the person's settings for ours stay", t[r"mods\cnf-starter.ini"].endswith(b"storage=0"))
r = S.setup(X, "starter")
ok("and back to ours: the DLC pack comes back", r["ok"] and S._avrt_at(X + r"\avrt.dll")[0] == "dlc" and rd(X, "wevtapi.dll") == own_dll("2.1.0") and "CNF's DLC pack" in r["msg"] and "cnf-loader 0.3.7 is out" in r["msg"], r["msg"])
r = S.undo(X, "last")
ok("the change is taken back", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and not os.path.exists(X + r"\wevtapi.dll"), r["msg"])
r = S.undo(X)
ok("and then everything", r["ok"] and {k: v for k, v in tree().items() if k != r"mods\cnf-starter.ini"} == dlc and not spare(), (r["msg"], sorted(tree()), spare()))
fresh({"avrt.dll": loader("0.3.5")})   # cnf-loader by hand, then ours, with nothing to put in its place
r = S.setup(X, "starter")
ok("from a cnf-loader put there by hand to ours", r["ok"] and "avrt.dll" not in tree() and "cnf-loader 0.3.5 is out" in r["msg"] and S.undo(X)["ok"] and tree()["avrt.dll"] == loader("0.3.5"), r["msg"])
fresh({"avrt.dll": loader("0.3.7"), "wevtapi.dll": own_dll("1.1"), r"plugins\zz-cnf-starter.asi": "MZ old"})
s = S.state(X)
r = S.setup(X)
ok("both put there by hand: said, and ours goes", s["button"] == "Put it right" and "both there" in s["text"] and r["ok"] and "wevtapi.dll" not in tree() and r"plugins\zz-cnf-starter.asi" not in tree(), (s["text"], r["msg"]))
r = S.undo(X)
ok("they don't come back both", r["ok"] and "avrt.dll" in tree() and "wevtapi.dll" not in tree() and "second starter" in r["msg"] and own_dll("1.1") in tree(BK).values(), (r["msg"], sorted(tree())))

# ---------------------------------------------------------------- truekeys, somebody else's files, the real ViceHook
tk = fresh({"avrt.dll": TRUEKEYS})
r = S.setup(X)
ok("truekeys' avrt.dll moves to the mods folder, where cnf-loader starts it", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and rd(X, "mods", "truekeys.dll") == TRUEKEYS and "truekeys" not in r["msg"], r["msg"])
r = S.setup(X, "starter")
ok("with ours it goes back to its place", r["ok"] and rd(X, "avrt.dll") == TRUEKEYS and not os.path.exists(X + r"\mods\truekeys.dll"), (r["msg"], sorted(tree())))
ok("and undo brings back the start", S.undo(X)["ok"] and tree() == tk, sorted(tree()))
had = fresh({"avrt.dll": OTHER, "wevtapi.dll": OTHER})
s = S.state(X)
ok("an avrt.dll nobody knows: the person decides", [c["which"] for c in s["choices"]] == ["loader", "starter"] and "The avrt.dll there now" in s["choices"][0]["text"] and S.setup(X).get("ask") and tree() == had, s["choices"])
r = S.setup(X, "starter")
ok("ours takes the place of another wevtapi.dll, which is kept", r["ok"] and "Another wevtapi.dll is out. What was there before is kept in" in r["msg"] and rd(X, "wevtapi.dll") == own_dll("2.0.0") and S.undo(X)["ok"] and tree() == had, r["msg"])
fresh({r"mods\ViceHook.dll": HOOK})
s, r = S.state(X), S.setup(X)
ok("with the real ViceHook VISE stays out, and the window says why", "VISE" not in s["text"] and any("ViceHook" in x for x in s["look"]) and r["ok"] and "vise_core.dll" not in tree() and rd(X, "mods", "ViceHook.dll") == HOOK, (s["text"], s["look"], r["msg"]))
r = S.setup(X, "starter")
s = S.state(X)
ok("ours takes VISE along, and then cnf-loader can't take over as long as both are on", r["ok"] and "vise_core.dll" in tree() and rd(X, "mods", "ViceHook.dll") == HOOK and "take ViceHook out first" in s["other"]["no"]
   and "switch VISE off" in S.setup(X, "loader")["msg"] and os.path.exists(X + r"\wevtapi.dll"), (r["msg"], s["other"]))
r = S.undo(X), w(X + r"\avrt.dll", loader("0.3.7")), [w(X + "\\" + k, b) for k, b in by_hand.items()]
ok("cnf-loader with both is said, and where to go from there", any("side by side" in x for x in S.state(X)["look"]) and "can both be on with it" in S.state(X)["other"]["text"], S.state(X)["look"])
fresh({r"mods\ViceHook.dll": HOOK, "avrt.dll": DLC})
ok("our own starter takes both", S.setup(X, "starter")["ok"] and "vise_core.dll" in tree() and rd(X, "mods", "ViceHook.dll") == HOOK)

# ---------------------------------------------------------------- Kerosene, with the real ViceHook
ASI = b"MZ\0ViceHook.dll\0"   # a mod made for ViceHook
LD, VZ, SZ = "avrt.dll", "VISE-Runner-Bundle-1.3.0-windows-x64.zip", "CNF-starter-2.0.0.zip"
fresh()
s = S.state(X)
ok("nothing is said about Kerosene before mods start at all", s["kerosene"] is None and s["head"] == "No mod starts in CNF yet.", s)
S.setup(X)
w(X + r"\plugins\hook mod.asi", ASI)
w(X + r"\mods\My mod.dll", "MZ mine")
w(X + r"\mods\ViceHook.ini", "[vicehook]\nmine=1")
without = tree()
s = S.state(X)
k = s["kerosene"]
ok("one press adds it: how much that is, and that cnf-loader makes place for our own starter", k["which"] == "kerosene" and not k["no"] and all(x in k["text"] for x in (
   "Orion gets its own starter 2.0.0 and Kerosene 0.15.7-alpha", " MB)", "cnf-loader goes out", "VISE can stay on", r"mods\Kerosene\quarantine", "F7")) and "VISE 1.3.0" not in k["text"] and s["button"] == "" and
   k["bytes"] == sum(len(hub.repos[p][1][f]) for p, f in ((S.SU.REPO, "CNF-starter-2.0.0.zip"), ("ACDevkit/Kerosene", "Kerosene-0.15.7-alpha-larp.zip"))), k)
r = S.setup(X, "kerosene")
t = tree()
swap = {"wevtapi.dll": own_dll("2.0.0"), r"plugins\zz-cnf-starter.asi": b"MZ starter for VISE 2.0.0", r"mods\cnf-starter.ini": b"[starter]\nstorage=1\n; 2.0.0"}
ok("Kerosene is in, with the real ViceHook and our own starter; VISE, its start file and the mods stay where they are", r["ok"] and
   t == dict({x: b for x, b in without.items() if x != "avrt.dll"}, **swap, **menu("0.15.7-alpha")), (r["msg"], sorted(x for x in set(t) | set(without) if t.get(x) != without.get(x))))
ok("and it says so", all(x in r["msg"] for x in ("Orion's own starter 2.0.0, Kerosene 0.15.7-alpha and ViceHook 0.40.1 are in", "cnf-loader 0.3.7 is out", "F7 opens Kerosene's menu")), r["msg"])
s = S.state(X)
ok("the window then: three ways back, and why cnf-loader can't take over", s["kerosene"] is None and s["button"] == "" and s["parts"] == ["Orion's own starter 2.0.0", "VISE 1.3.0", "Kerosene 0.15.7-alpha", "ViceHook 0.40.1"] and
   [(u["what"], u["button"]) for u in s["undo"]] == [("", "Take it out again"), ("kerosene", "Take Kerosene out"), ("last", "Undo the last change")] and "take Kerosene out first" in s["other"]["no"] and not s["look"], s)
ok("nor by its press", "switch VISE off for Kerosene" in S.setup(X, "loader")["msg"] and tree() == t)
rows = {x["name"]: x for x in T.manager_view()["rows"]}
ok("it has a line with a switch in My mods, which says what it does with bad mods", rows["Kerosene"]["state"] == rows["VISE"]["state"] == "on" and not rows["Kerosene"]["note"] and
   any("quarantine" in m["how_to_update"] for m in T.load_tracked()["mods"]), rows.get("Kerosene"))
T.mod_set("Kerosene", False)
ok("which works", os.path.exists(X + r"\mods\Kerosene.asi.off") and S.state(X, False)["parts"][2] == "Kerosene 0.15.7-alpha" and not S.state(X, False)["button"])
T.mod_set("Kerosene", True)
for x, b in ((r"mods\Kerosene\settings.ini", "[settings]\nopen=f8"), (r"mods\Kerosene\vehicles.txt", "my cars"), (r"mods\ViceHook.ini", "[vicehook]\nmine=2")):
    w(X + "\\" + x, b)
between = tree()
out("kerosene", "0.16.0-alpha")
asked_anew()
s, r = S.state(X), S.setup(X)
new = menu("0.16.0-alpha")
new.pop(r"mods\Kerosene\vehicles.txt")
ok("its update: one file changed by the person, the settings and ViceHook.ini stay", s["button"] == "Update" and "Orion gets Kerosene 0.16.0-alpha from" in s["text"] and r["ok"] and tree() == dict(between, **new) and
   "Kerosene is 0.16.0-alpha now (it was 0.15.7-alpha)." in r["msg"] and r"You changed mods\Kerosene\vehicles.txt since, so Orion left it there." in r["msg"], (s["text"], r["msg"]))
ok("and it can be taken back", S.undo(X, "last")["ok"] and tree() == between)
w(X + r"\mods\ViceHook.dll", own_dll("0.41.0", "ViceHook"))
r = S.setup(X)
ok("a newer ViceHook than the one in Kerosene's zip stays", r["ok"] and rd(X, "mods", "ViceHook.dll") == own_dll("0.41.0", "ViceHook") and rd(X, "mods", "Kerosene.asi") == own_dll("0.16.0-alpha", "Kerosene"), r["msg"])
real["replace"](X + r"\vise_core.dll", X + r"\vise_core.dll.off")
w(X + r"\mods\for the hook.asi", ASI)
s = S.state(X)
u = next(u for u in s["undo"] if u["what"] == "kerosene")
ok("taking Kerosene out with VISE off: mods for ViceHook would stop, and that is said", "start only when VISE is on then, and it's switched off" in u["text"] and not s["other"]["no"], (u, s["other"]))
real["replace"](X + r"\vise_core.dll.off", X + r"\vise_core.dll")
had = tree()
r = S.undo(X, "kerosene")
gone = {x for x in menu("0.16.0-alpha")} - {r"mods\Kerosene\vehicles.txt"}
ok("Kerosene and its ViceHook are out, all else stays", r["ok"] and tree() == {x: b for x, b in had.items() if x not in gone} and "Your Kerosene settings stay in" in r["msg"] and "start only when" not in r["msg"] and
   "Kerosene 0.16.0-alpha and ViceHook 0.41.0 are out" in r["msg"], (r["msg"], sorted(set(had) ^ set(tree()))))
s = S.state(X)
ok("and it can come back", s["which"] == "starter" and s["kerosene"]["button"] == "Add Kerosene" and "cnf-loader" not in s["kerosene"]["text"] and "kerosene" not in [u["what"] for u in s["undo"]] and
   [x["name"] for x in T.load_tracked()["mods"]] == ["VISE"] and S.setup(X, "kerosene")["ok"], s)
s = S.state(X)
ok("when that was the last press, it's one way back and not two", [u["what"] for u in s["undo"]] == ["", "kerosene"], s["undo"])
r = S.undo(X)
ok("everything out: what the person made stays", r["ok"] and {x for x in tree() if x not in empty} == {r"mods\My mod.dll", r"plugins\hook mod.asi", r"mods\for the hook.asi", r"mods\ViceHook.ini", r"mods\Kerosene\settings.ini",
   r"mods\Kerosene\vehicles.txt"}, (r["msg"], sorted(set(tree()) - set(empty))))

had = fresh({"AVRT.dll": DLC, "wevtapi.dll": own_dll("1.1"), r"mods\ViceHook.dll": own_dll("0.38.0", "ViceHook"), r"mods\Kerosene\vehicles.txt": "older cars"})
r = S.setup(X, "kerosene")
t = tree()
ok("beside the DLC pack, and where an older ViceHook is", r["ok"] and t["AVRT.dll"] == DLC and t[r"mods\ViceHook.dll"] == own_dll("0.40.1", "ViceHook") and t[r"mods\Kerosene\vehicles.txt"] == b"cars 0.15.7-alpha" and
   b"older cars" in tree(BK).values() and "ViceHook is 0.40.1 now (it was 0.38.0)" in r["msg"], r["msg"])
ok("all of it goes back", S.undo(X)["ok"] and tree() == had, sorted(set(tree()) ^ set(had)))
by_menu = {k: v for k, v in menu("0.15.6-alpha", "0.39.0").items()}
had = fresh(dict(by_menu, **{"avrt.dll": loader("0.3.7")}))
s, r = S.state(X), S.setup(X)
ok("cnf-loader with a Kerosene put there by hand, without VISE, as its page says: that stays so, and is updated", s["button"] == "Update" and "VISE" not in s["text"] and r["ok"] and "vise_core.dll" not in tree() and
   rd(X, "avrt.dll") == loader("0.3.7") and rd(X, "mods", "Kerosene.asi") == own_dll("0.15.7-alpha", "Kerosene") and not any(u["what"] == "kerosene" for u in S.state(X)["undo"]), (s["text"], r["msg"]))
ok("its way back brings the older one", S.undo(X)["ok"] and tree() == had)
fresh(dict(by_menu, **{"avrt.dll": DLC}))
s, r = S.state(X), S.setup(X)
ok("a Kerosene by hand and nothing that starts mods: our own starter, without a question", s["button"] == "Set up mods for CNF" and not s["choices"] and "side by side" in s["text"] and r["ok"] and "wevtapi.dll" in tree() and
   rd(X, "avrt.dll") == DLC and "vise_core.dll" in tree(), (s, r["msg"]))
fresh({r"mods\ViceHook.dll": "MZ " + "\0".join("VISE Project\0"), "avrt.dll": loader("0.3.7")})
ok("VISE's own ViceHook.dll in the mods folder makes place for the real one", S.setup(X, "kerosene")["ok"] and rd(X, "mods", "ViceHook.dll") == own_dll("0.40.1", "ViceHook"))
S.undo(X)
w(X + r"\plugins\Kerosene.asi", "MZ from VISE's installer")
ok("a Kerosene that VISE's installer has put into the plugins folder: no second one", S.state(X)["kerosene"] is None and "plugins folder already" in S.setup(X, "kerosene")["msg"])

# ---------------------------------------------------------------- Kerosene was there first, from its own installer: ViceHook's start file, and a mods folder above bin
UP = B + r"\cnf"
had = fresh({"xinput1_4.dll": START, r"mods\below.dll": "MZ below", r"mods\ViceHook.dll": own_dll("0.30.0", "ViceHook"), r"mods\Kerosene\settings.ini": "nobody reads this one"})
for x, b in dict(by_menu, **{r"mods\Kerosene\settings.ini": b"[settings]\nmine=1", r"mods\Kerosene\update.bat": b"old", r"mods\Kerosene\quarantine\bad.asi": b"MZ bad", r"mods\ViceHook.log": b"log",
                             r"mods\a mod.asi": ASI, r"mods\Kerosene\vehicles.txt": b"my cars", r"mods\below.dll": b"MZ another"}).items():
    w(UP + "\\" + x, b)
all_of_it = tree(UP)
s = S.state(X)
out("kerosene", "0.15.6-alpha")   # the one above is the newest one
asked_anew()
r = S.setup(X)
ok("of two Kerosenes the one that runs, above, is the one that comes along", r["ok"] and rd(X, "mods", "ViceHook.dll") == own_dll("0.39.0", "ViceHook") and rd(X, "mods", "Kerosene.asi") == own_dll("0.15.6-alpha", "Kerosene") and
   rd(X, r"mods\Kerosene\settings.ini") == b"[settings]\nmine=1" and S.undo(X)["ok"] and tree(UP) == all_of_it, r["msg"])
out("kerosene", "0.15.7-alpha")
asked_anew()
s = S.state(X)
ok("Kerosene starts there already: the window says what is so, and what the press does", s["head"] == "Only Kerosene and mods made for ViceHook start in CNF so far." and s["button"] == "Set up mods for CNF" and s["parts"] == ["Kerosene 0.15.6-alpha", "ViceHook 0.39.0"]
   and any("its own installer" in x and UP + r"\mods" in x for x in s["look"]) and "its own starter 2.0.0, VISE 1.3.0 and Kerosene 0.15.7-alpha" in s["text"], s)
r = S.setup(X)
t = tree()
ok("the press brings everything to CNF's own mods folder, settings and mods too, and updates it", r["ok"] and t["xinput1_4.dll"].startswith(b"MZ starts vise_core") and t[r"mods\Kerosene.asi"] == own_dll("0.15.7-alpha", "Kerosene") and
   t[r"mods\ViceHook.dll"] == own_dll("0.40.1", "ViceHook") and t[r"mods\Kerosene\settings.ini"] == b"[settings]\nmine=1" and t[r"mods\a mod.asi"] == ASI and t[r"mods\below.dll"] == b"MZ below" and
   not any(x.endswith((".bat", ".log")) or "quarantine" in x for x in t) and "came along, with their settings" in r["msg"], (r["msg"], sorted(t)))
ok("the folder above has another name then, with all that was in it", not os.path.exists(UP + r"\mods") and len(tree(UP + "\\" + S.BEFORE)) == len([x for x in all_of_it if x.startswith("mods\\")]), os.listdir(UP))
s = S.state(X)
ok("nothing to do after that", s["which"] == "starter" and s["button"] == "" and not s["look"] and [u["what"] for u in s["undo"]] == ["", "kerosene"], s)
r = S.undo(X, "kerosene")
ok("without Kerosene the mods from above stay, and so do its settings", r["ok"] and {r"mods\a mod.asi", r"mods\Kerosene\settings.ini"} <= set(tree()) and r"mods\Kerosene.asi" not in tree() and rd(X, "mods", "ViceHook.dll") == own_dll("0.30.0", "ViceHook"), (r["msg"], sorted(tree())))
r = S.undo(X)
ok("and undo brings back every byte, also above", r["ok"] and tree(UP) == all_of_it, (r["msg"], sorted(set(tree(UP)) ^ set(all_of_it))))
had = fresh({"xinput1_4.dll": START, "avrt.dll": loader("0.3.7")})
for x, b in by_menu.items():
    w(UP + "\\" + x, b)
had = tree(UP)
s, r = S.state(X), S.setup(X)
ok("beside a cnf-loader that is there already it stays as it is: never two of them", s["button"] == "" and any("Update it with its own installer" in x for x in s["look"]) and "Nothing to do" in r["msg"] and tree(UP) == had, (s, r["msg"]))
r = S.setup(X, "starter")
ok("with our own starter it comes along there, too", r["ok"] and rd(X, "mods", "Kerosene.asi") == own_dll("0.15.7-alpha", "Kerosene") and not os.path.exists(UP + r"\mods") and S.undo(X)["ok"] and tree(UP) == had, r["msg"])
flat = B + r"\flat\cnf"   # CNF's files in a folder with another name: the mods folder beside that one may belong to something else
w(flat + r"\cnf.exe", b"MZ\0ee424ca0e9\0"), w(flat + r"\xinput1_4.dll", START)
for x, b in by_menu.items():
    w(B + "\\flat\\" + x, b)
r = S.setup(flat)
ok("a mods folder that may not be CNF's keeps its name", r["ok"] and os.path.exists(flat + r"\mods\Kerosene.asi") and os.path.exists(B + r"\flat\mods\Kerosene.asi") and S.undo(flat)["ok"], r["msg"])
fresh(dict(by_hand, **{"vise-bundle.json": json.dumps({"version": "1.3.0"}), "wevtapi.dll": own_dll("2.0.0"), r"plugins\zz-cnf-starter.asi": "MZ", r"mods\cnf-starter.ini": "x", "xinput1_4.dll": START}, **menu("0.15.7-alpha")))
s, r = S.state(X), S.setup(X)
ok("Kerosene's updater took the place of VISE's start file: said, and one press puts VISE back", s["button"] == "Put VISE back" and any("ViceHook's now" in x for x in s["look"]) and "VISE" not in " ".join(s["parts"]) and r["ok"] and
   rd(X, "xinput1_4.dll").startswith(b"MZ starts vise_core") and not S.state(X)["look"], (s, r["msg"]))
fresh({"avrt.dll": loader("0.3.7"), "xinput1_4.dll": START, r"mods\ViceHook.dll": HOOK})
ok("ViceHook with its own start file beside cnf-loader is fine as it is", S.state(X)["button"] == "" and len(S.state(X)["look"]) == 1, S.state(X))

KZ, KS = "Kerosene-0.15.7-alpha-larp.zip", "Kerosene-0.15.7-alpha-SHA256SUMS.txt"
fresh({"avrt.dll": loader("0.3.7")})
for what, files, needle in (
        ("a Kerosene without ViceHook", kerosene("0.15.7-alpha", mods__ViceHook__dll="x"), None), ("a Kerosene with another version in it", kerosene("0.15.8-alpha"), "isn't packed the way"),
        ("a name that leads out", dict(kerosene("0.15.7-alpha"), **{"mods/../../evil.dll": "MZ"}), "doesn't accept"), ("something else by that name", {"mods/Kerosene.asi": "MZ", "mods/ViceHook.dll": "MZ"}, "isn't packed the way")):
    if not needle:
        files, needle = {x: b for x, b in files.items() if x != "mods/ViceHook.dll"}, "can't be read"
    b = zipped(files)
    asked_anew()
    out("kerosene", "0.15.7-alpha", files={KZ: b, KS: ("%s  %s\r\n" % (sha(b), KZ)).encode()})
    refused(what, needle, "kerosene")
for what, change, files, needle in (("Kerosene's own list says something else", None, {KZ: zipped(kerosene("0.15.7-alpha")), KS: ("%s  %s" % ("1" * 64, KZ)).encode()}, "own list of checksums doesn't fit"),
                                    ("Kerosene without a list", None, {KZ: zipped(kerosene("0.15.7-alpha"))}, "has no list of checksums"), ("a wrong checksum for Kerosene", {KZ: {"digest": "sha256:" + "0" * 64}}, None, "the checksum it should have")):
    asked_anew()
    out("kerosene", "0.15.7-alpha", change, files)
    refused(what, needle, "kerosene")
for cut in (("remove", "avrt.dll"), ("replace", r"mods\kerosene.asi"), ("replace", r"mods\vicehook.dll"), ("replace", "wevtapi.dll")):
    had = fresh(dict(by_hand, **{"avrt.dll": loader("0.3.7"), r"mods\Kerosene\items.txt": "mine"}))
    STOP[cut] = KeyboardInterrupt()
    try:
        r = S.setup(X, "kerosene")["msg"]
    except KeyboardInterrupt:
        r = ""
    STOP.clear()
    ok("the power goes at %s %s while Kerosene comes in: it goes back" % cut, not r and tree() != had and S.undo(X)["ok"] and tree() == had, (r, sorted(set(tree()) ^ set(had))))

# ---------------------------------------------------------------- Orion's safety check, on everything that is downloaded
fresh({"avrt.dll": loader("0.3.5")})
scans.clear()
r = S.setup(X)
ok("cnf-loader and VISE go through it: the download, and what goes in of it", r["ok"] and [x[0] for x in scans] == [LD, VZ] and scans[0][1] == loader("0.3.7") and scans[0][2] is None and
   scans[1][2] == want and [x[3] for x in scans] == [[LD], [VZ, "files"]] and "safety check" not in r["msg"], ([x[0] for x in scans], [x[3] for x in scans], {k for k in set(scans[1][2]) | set(want) if scans[1][2].get(k) != want.get(k)}, r["msg"]))
scans.clear()
r = S.setup(X, "kerosene")
ok("and so do our own starter and Kerosene", r["ok"] and [x[0] for x in scans] == [SZ, KZ] and set(scans[0][2]) == set(S.STARTER) and scans[1][2] == menu("0.15.7-alpha"), [x[0] for x in scans])
ok("nothing of that is left behind", not os.path.exists(S._file("check")))
for name, which in ((LD, ""), (VZ, ""), (SZ, "starter"), (KZ, "kerosene")):
    fresh({"avrt.dll": DLC} if which == "starter" else {"avrt.dll": loader("0.3.5")} if which else {})
    FOUND[name] = [("danger", "a.dll", "Microsoft Defender detected: Trojan:Win32/Made.Up"), ("caution", "b.dll", "can start other programs (WinExec)")]
    refused("what would stop a mod stops the press: " + name, "safety check says no to .*wasn't used. a.dll: Microsoft Defender detected: Trojan", which)
    ok("and nothing of it is left", not os.path.exists(S._file("check")))
fresh()
FOUND.update({LD: [("caution", LD, "Defender couldn't check it: exit code 2"), ("note", LD, "writes to the Windows registry")],
              VZ: [("caution", "vise_core.dll", "uses the internet: raw internet connections"), ("caution", "a.asi", "uses the internet: internet (WinHTTP)"), ("caution", "a.asi", "web addresses inside: http://a"),
                   ("caution", "a.asi", "can start other programs (WinExec)")]})
r = S.setup(X)
ok("what is only good to know stops nothing, and is one short line", r["ok"] and "known to be bad. Good to know: cnf-loader couldn't be checked by Microsoft Defender; VISE uses the internet and can start other programs. " in r["msg"], r["msg"])
fresh()
FOUND[VZ] = ValueError("odd file")
r = S.setup(X)
ok("a check that fails stops nothing either, and is said", r["ok"] and "VISE couldn't be checked (odd file)." in r["msg"] and not os.path.exists(S._file("check")), r["msg"])
fresh()
FOUND[VZ] = OSError(22, "virus", "x.dll", 225)
refused("the virus protection takes it during the check", "virus protection took it")
fresh()
S.modscan.scan, S.modscan.defender, S.modscan._keys = scan, lambda paths: ("clean", [], "") if all(map(os.path.exists, paths)) else ("error", [], "not there"), lambda: ("", "")
b = zipped(vise("1.3.0", scripts__examples__heartbeat_luau=None, **{"scripts/examples/thief.luau": "x = 'https://discord.com/api/webhooks/1'"}))
out("vise", "1.3.0", files={VZ: b, "SHA256SUMS.txt": ("%s  %s" % (sha(b), VZ)).encode()})
refused("the real check, with a script that sends things away", "says no to VISE 1.3.0, so it wasn't used. scripts/examples/thief.luau: sends data to a Discord webhook")
asked_anew()
out("vise", "1.3.0")
r = S.setup(X)
ok("and without one", r["ok"] and "Good to know: cnf-loader has a program file extension" in r["msg"], r["msg"])
S.modscan.scan = scanned

# ---------------------------------------------------------------- downloads that aren't as they should be: nothing changes
fresh()
for what, part, change, needle in (
        ("a wrong checksum", "loader", {LD: {"digest": "sha256:" + "0" * 64}}, "doesn't have the checksum it should have"),
        ("no checksum at GitHub", "loader", {LD: {"digest": None}}, "gives no checksum for avrt.dll"),
        ("no checksum for VISE", "vise", {VZ: {"digest": None}}, "gives no checksum for VISE"),
        ("no checksum for the list", "loader", {"SHA256SUMS": {"digest": ""}}, "gives no checksum for SHA256SUMS"),
        ("a file that is too big", "loader", {LD: {"size": 30 << 20}}, "bigger than it can be"),
        ("a size that isn't a number", "loader", {LD: {"size": "12"}}, "bigger than it can be"),
        ("a size that doesn't fit", "loader", {LD: {"size": 31000}}, "cut off")):
    asked_anew()
    out("loader", "0.3.7"), out("vise", "1.3.0")
    out(part, {"loader": "0.3.7", "vise": "1.3.0"}[part], change)
    refused(what, needle)
for what, part, files, needle in (
        ("the project's own list says something else", "loader", dict(out("loader", "0.3.7"), SHA256SUMS=("%s  avrt.dll" % ("1" * 64)).encode()), "own list of checksums doesn't fit"),
        ("its list doesn't name the file", "loader", dict(out("loader", "0.3.7"), SHA256SUMS=("%s  other.dll" % sha(loader("0.3.7"))).encode()), "own list of checksums doesn't fit"),
        ("there is no list", "loader", {LD: loader("0.3.7")}, "has no list of checksums"),
        ("there is no file", "loader", {"cnf-mods.exe": b"MZ"}, "no file of cnf-loader"),
        ("the file is no program", "loader", {LD: b"PK", "SHA256SUMS": ("%s  avrt.dll" % sha(b"PK")).encode()}, "isn't a program")):
    asked_anew()
    out("vise", "1.3.0")
    out(part, "0.3.7", files=files)
    refused(what, needle)
had, quiet = tree(), b"MZ no word about what it is"
asked_anew()
out("loader", "0.3.9", files={LD: quiet, "SHA256SUMS": ("%s  avrt.dll" % sha(quiet)).encode()})
r, s = S.setup(X), S.state(X)
ok("GitHub's checksum says which cnf-loader a file is, when the file itself doesn't", r["ok"] and rd(X, LD) == quiet and s["which"] == "loader" and s["parts"][0] == "cnf-loader 0.3.9"
   and not s["button"] and C.loader(X) == ("cnf-loader", "cnf-loader", "0.3.9"), (r, s, C.loader(X)))
p = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys; sys.path[:0] = sys.argv[2:]; import cnf_setup as S; print(S._avrt_at(sys.argv[1]), S.CNF.avrt(sys.argv[1]))", X + "\\" + LD, TOP, ORION],
                   capture_output=True, text=True)
ok("also after Orion was closed", p.stdout.strip() == "('loader', '0.3.9') ('cnf-loader', '0.3.9', '')", p.stdout + p.stderr)
out("loader", "0.3.10")
S._keep("loader", dict(S._kept("loader"), asked=0))
s, r = S.state(X), S.setup(X)
ok("and when the next one is out", s["button"] == "Update" and "cnf-loader is 0.3.10 now (it was 0.3.9)." in r["msg"] and S.undo(X)["ok"] and tree() == had, (s, r))
out("loader", "0.3.7")
V = "VISE-Runner-Bundle-1.3.0-windows-x64/"
for what, b, needle in (
        ("a VISE that isn't a zip", b"PK nothing", "can't be read"), ("a name that leads out of the folder", zipped(dict(vise("1.3.0"), **{V + "../../evil.dll": "MZ"})), "doesn't accept"),
        ("a name with a drive", zipped(dict(vise("1.3.0"), **{"C:/evil.dll": "MZ"})), "doesn't accept"), ("the same file twice", zipped(dict(vise("1.3.0"), **{V + "VISE.ini": "x"})), "doesn't accept"),
        ("a link in it", zipped(vise("1.3.0"), 0o120777 << 16), "doesn't accept"), ("no VISE in it", zipped({V + "vise-bundle.json": "{\"version\": \"1.3.0\"}"}), "has no vise_core.dll"),
        ("another version in it", zipped({k.replace("1.2.9", "1.3.0"): x for k, x in vise("1.2.9").items()}), "says it's version 1.2.9"), ("no list of parts", zipped({V + "vise_core.dll": "MZ"}), "can't be read")):
    asked_anew()
    out("vise", "1.3.0", files={VZ: b, "SHA256SUMS.txt": ("%s *%s\r\n" % (sha(b), VZ)).encode()})
    refused(what, needle)
fresh({"avrt.dll": DLC})
for what, b, needle in (
        ("a starter for another CNF", zipped(own("2.0.0", cnf=["1234567890"])), "made for CNF build 1234567890, and yours is ee424ca0e9"), ("a starter whose list is wrong", zipped(own("2.0.0", files={"wevtapi.dll": sha(b"")})), "own list"),
        ("a starter with another version", zipped(own("2.0.1")), "own list"), ("a starter without its parts", zipped({"wevtapi.dll": own_dll("2.0.0")}), "can't be read")):
    asked_anew()
    out("starter", "2.0.0", files={"Orion-1.zip": b"PK", SZ: b})
    refused(what, needle, "starter")
asked_anew()
out("starter", "2.0.0", files={"Orion-1.zip": b"PK"})
s = S.state(X)
ok("no starter on Orion's page: the choice says so", "no file of Orion's own starter" in s["choices"][1]["no"] and not s["choices"][0]["no"] and not s["error"], s["choices"])
refused("and its press too", "no file of Orion's own starter", "starter")
b = zipped(own("2.0.0"))
ok("the starter that this Orion knows is written down whole", re.fullmatch(r"\d+\.\d+\.\d+", known[0]) and 100000 < known[1] < S.PARTS["starter"][5] and re.fullmatch("[0-9a-f]{64}", known[2]), known)
S.KNOWN = ("2.0.0", len(b), sha(b))   # as it is filled in before a release of Orion
S._keep("starter", {"version": "1.9.0", "tag": "cnf-starter-1.9.0", "asked": time.time(), "file": ["CNF-starter-1.9.0.zip", 9, "sha256:" + "0" * 64]})
ok("what the Orion before this one kept about an older starter doesn't count", S._kept("starter")["version"] == "2.0.0" and S._kept("starter")["file"][1] == len(b), S._kept("starter"))
for what, prepare in (("its page has no newer starter", lambda: out("starter", "2.0.0", {SZ: {"digest": "sha256:" + "8" * 64}})), ("its page has no starter yet", lambda: out("starter", "2.0.0", files={"CNF-starter-2.0.0.zip": b})
                      and hub.repos.update({S.SU.REPO: ("cnf-starter-2.0.0", hub.repos[S.SU.REPO][1], {SZ: {"name": "other.zip"}})}))):
    asked_anew()
    prepare()
    s, r = S.state(X), S.setup(X, "starter")
    ok("the starter that Orion knows itself: " + what, not s["choices"][1]["no"] and r["ok"] and rd(X, "wevtapi.dll") == own_dll("2.0.0") and "GitHub couldn't" not in r["msg"] and S.undo(X)["ok"], (s["choices"], r["msg"]))
asked_anew()
S._release("vise", 0)
hub.limit, many = True, len(hub.asked)
r = S.setup(X, "starter")
ok("it comes at GitHub's hourly limit, too", r["ok"] and rd(X, "wevtapi.dll") == own_dll("2.0.0") and "only so many questions" in r["msg"] and S.undo(X)["ok"], r["msg"])
hub.limit = False
asked_anew()
out("starter", "2.1.0")
r = S.setup(X, "starter")
ok("a newer one on its page comes instead", r["ok"] and rd(X, "wevtapi.dll") == own_dll("2.1.0") and S.undo(X)["ok"], r["msg"])
asked_anew()
out("starter", "2.0.0", files={SZ: b + b"!"})
refused("another file under the number that Orion knows", "bigger than it can be", "starter")
asked_anew()
out("starter", "2.0.0", files={SZ: b[:-1] + b"!"})
refused("also one of the same size", "doesn't have the checksum it should have", "starter")
S.KNOWN = ("", 0, "")

# ---------------------------------------------------------------- the network
fresh()
hub.store = "https://evil.example"
refused("sent on to a foreign host", "doesn't accept")
ok("which was never asked", not any("evil" in x[0] for x in hub.asked), hub.asked[-2:])
hub.normal()
hub.cut = {VZ: 2000}
refused("the network goes in the middle of VISE", "cut off")
hub.cut = {LD: 20000}
refused("or in the middle of cnf-loader", "cut off")
hub.normal()
OFF.append(1)
asked_anew()
refused("no network at all", "GitHub can't be reached")
s = S.state(X)
ok("the window says so, and still has its button", "can't be reached" in s["error"] and s["button"], s)
OFF.clear()
asked_anew()
hub.limit = True
many = len(hub.asked)
ok("GitHub's hourly limit, and nothing known yet: when it works again", re.search(r"only so many questions an hour.*at \d\d:\d\d", refused("the hourly limit", "only so many questions")))
hub.limit = False
asked_anew()
S.state(X)
k = S.T.load_json(S._file("look.json"), {})
for p in ("loader", "vise"):
    k[p]["asked"] -= 5000
T.save_json(S._file("look.json"), k)
hub.limit = True
r = S.setup(X)
ok("with an answer from before the limit doesn't matter: files aren't counted", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and "only so many questions" in r["msg"], r["msg"])
k = S.T.load_json(S._file("look.json"), {})
r = S.setup(X)
ok("but then Orion doesn't claim that there's nothing newer", not r["ok"] and "only so many questions" in r["msg"], r["msg"])
hub.normal()
for html in ("<html>Unicorn!</html>", "[]", "{}", '{"tag_name": 5, "assets": []}', '{"tag_name": "nightly", "assets": []}', '{"tag_name": "v1.0.0", "assets": [5]}'):
    fresh()
    hub.html = html
    refused("an answer that makes no sense: " + html, "isn't what Orion expects")
fresh()
OFF.append(ssl.SSLCertVerificationError(1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: certificate has expired (_ssl.c:1000)"))
S.SU._curl, curl = lambda: [sys.executable, "-I", "-B", os.path.join(ORION, "tests", "fake_github.py"), str(hub.port)], S.SU._curl
r = S.setup(X)
ok("Python refuses GitHub's certificate: Windows' curl.exe gets everything", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and "vise_core.dll" in tree(), r["msg"])
S.SU._curl = curl
OFF.clear()
fresh({"avrt.dll": loader("0.3.7")})
hub.repos.pop("letilav0/VISE")
r = S.setup(X)
ok("no VISE on its page: nothing changes", not r["ok"] and "no file of VISE" in r["msg"], r["msg"])
fresh(dict(by_hand, **{"avrt.dll": loader("0.3.5")}))
hub.repos.pop("letilav0/VISE")
r = S.setup(X)
ok("but what is there already may stay: cnf-loader is updated all the same", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and "GitHub couldn't say whether there's a newer VISE: There's no file of VISE" in r["msg"], r["msg"])

# ---------------------------------------------------------------- CNF runs, a file is in use, no right to write, a virus scanner, a full drive
fresh(dict(by_hand, **{"avrt.dll": loader("0.3.5")}))
for run, needle in (("cnf.exe", "Close the game first"), ("cnf-mods.exe", "own manager"), ("tequila.exe", "Close the game first")):
    names[0] = {run}
    refused(run + " is running", needle)
names[0] = set()


def starts_now(text):
    if "Downloading VISE" in text:
        names[0] = {"cnf.exe"}


had = tree()
r = S.setup(X, progress=starts_now)
ok("CNF is started during the download", not r["ok"] and "Close the game first" in r["msg"] and tree() == had, r["msg"])
names[0] = set()
for f in ("vise_core.dll", "avrt.dll", r"plugins\vise-menu.asi"):
    with open(X + "\\" + f, "rb"):
        refused(f + " is in use", re.escape(f) + ".* another program uses it")
subprocess.run(["icacls", X, "/deny", "*S-1-1-0:(OI)(CI)(WD,AD,DC,DE)"], capture_output=True)   # (a made-up folder of this test: as in Program Files)
try:
    refused("a folder Orion may not write in", "may not write in")
finally:
    subprocess.run(["icacls", X, "/remove:d", "*S-1-1-0"], capture_output=True)
write = S._write


def taken(path, b):
    write(path, b)
    if path.endswith("avrt.dll" + S.SU.BESIDE):
        real["remove"](path)


S._write, first = taken, len(moves)
refused("the virus protection takes the file before it is in", "virus protection took it.*Protection history")
ok("nothing had been replaced by then", not [m for m in moves[first:] if not m[1].endswith(S.SU.BESIDE)], moves[first:])


def full(path, b):
    if path.endswith(where):
        raise OSError(28, "No space left on device", path)
    write(path, b)


S._write = full
for where in ("xinput1_4.dll" + S.SU.BESIDE, "xinput1_4.dll"):   # (the second one is the copy in the Backups folder)
    refused("a full drive", "drive is full")
S._write = write
patient = S.SU._patient


def later(fn, *a):   # taken right after the swap
    if fn is S.SU._sha_of and str(a[0]).endswith(r"\avrt.dll") and os.path.exists(a[0]) and rd(a[0]) == loader("0.3.7"):
        real["remove"](a[0])
    return patient(fn, *a)


S.SU._patient = later
refused("the virus protection takes it after that: everything goes back", "virus protection took it")
S.SU._patient = patient
S.setup(X)
real["remove"](X + r"\avrt.dll")
s = S.state(X)
ok("or later: the window says what may have happened", any("avrt.dll" in x and "Protection history" in x for x in s["look"]) and s["button"], s["look"])
ok("and one press puts it back", S.setup(X)["ok"] and rd(X, "avrt.dll") == loader("0.3.7"))

# ---------------------------------------------------------------- cut off in the middle, and going back fails
for cut in (("remove", "wevtapi.dll"), ("replace", r"plugins\vise-luau.asi"), ("replace", "vise_core.dll"), ("replace", "avrt.dll")):
    had = fresh({"wevtapi.dll": own_dll("1.1"), r"plugins\zz-cnf-starter.asi": "MZ old", "AVRT.dll": DLC})
    STOP[cut] = KeyboardInterrupt()
    try:
        S.setup(X, "loader")
        r = "came to its end"
    except KeyboardInterrupt:
        r = ""
    STOP.clear()
    s = S.state(X, False)
    ok("the power goes at %s %s: the window knows" % cut, not r and s["button"] == "Put it right" and "cut off" in s["text"] and not s["undo"] and tree() != had
       and not any("virus" in x for x in s["look"]), (r, s))
    u = S.undo(X)
    ok("and it goes back", u["ok"] and "cut off" in u["msg"] and tree() == had, (u["msg"], sorted(set(tree()) ^ set(had))))
STOP[("replace", "vise_core.dll")] = KeyboardInterrupt()
try:
    S.setup(X, "loader")
except KeyboardInterrupt:
    STOP.clear()
r = S.setup(X, "loader")
ok("or the next press goes back first, then does all of it", r["ok"] and rd(X, "avrt.dll") == loader("0.3.7") and "wevtapi.dll" not in tree() and len(S._steps(X)) == 1, r["msg"])
ok("with the way back to the very first state", S.undo(X)["ok"] and tree() == had, sorted(set(tree()) ^ set(had)))
STOP[("replace", "avrt.dll")] = PermissionError(13, "in use")
lock = []


def holds(fn, *a):   # a file that can't be put back
    if fn is os.remove and a[0].endswith("vise_core.dll"):
        raise PermissionError(13, "in use", a[0])
    return patient(fn, *a)


S.SU._patient = holds
r = S.setup(X, "loader")
STOP.clear()
ok("not everything can be put back: said plainly, without claiming that nothing changed", not r["ok"] and "couldn't put everything back" in r["msg"] and "Nothing was changed" not in r["msg"] and S.state(X, False)["button"] == "Put it right", r["msg"])
S.SU._patient = patient
ok("and the next press puts back the rest", S.undo(X)["ok"] and tree() == had, sorted(set(tree()) ^ set(had)))

# ---------------------------------------------------------------- changed by somebody else since
fresh()
S.setup(X)
w(X + r"\avrt.dll", loader("0.3.9"))   # cnf-loader's own manager updated it
w(X + r"\plugins\vise-menu.asi", "MZ my own build")
r = S.undo(X)
ok("a part somebody else updated goes too, and is kept", r["ok"] and tree() == empty and "changed since, so a copy is in" in r["msg"] and sorted(tree(BK).values()) == sorted([loader("0.3.9"), b"MZ my own build"]), (r["msg"], sorted(tree(BK))))
fresh()
S.setup(X)
w(X + r"\avrt.dll", DLC)   # the DLC pack was put there by hand
r = S.undo(X)
ok("a file of something else in its place stays", r["ok"] and tree() == dict(empty, **{"avrt.dll": DLC}) and "You changed avrt.dll since" in r["msg"], (r["msg"], sorted(tree())))
fresh(dict(by_hand, **{"avrt.dll": loader("0.3.5")}))
S.setup(X)
shutil.rmtree(BK)
had = tree()
r = S.undo(X)
ok("the copies are gone: nothing changes, and it's said", not r["ok"] and "gone or changed" in r["msg"] and "Nothing was changed" in r["msg"] and tree() == had, r["msg"])
fresh({r"mods\vicerpf_mods.dll": "MZ"})
S.setup(X)
s, r = S.state(X), S.undo(X)
ok("with Two-Car Garages there's a warning, before and after", "don't load your save" in s["undo"][0]["text"] and "don't load your save" in r["msg"] and "them" not in r["msg"], (s["undo"], r["msg"]))
had = fresh({r"mods.off\a.dll": "MZ"})
refused("all mods are switched off", "switched off. Put them back first")
fresh()
os.remove(X + r"\cnf.exe")
refused("CNF is gone", "no cnf.exe in")
S._JOB.acquire()
ok("one press at a time", "being set up" in S.setup(X)["msg"] and not S.state(X, False)["look"])
S._JOB.release()

# ---------------------------------------------------------------- where the game is, for VISE's picture plugins
fresh()
w(LOCAL + r"\cnf\game.txt", (G + "\\game_scarlett_master.exe\r\n").encode("oem"))   # as configure.cmd writes it
S.setup(X)
ok("game-dir.txt is there for a PC with only CNF, in UTF-8", rd(X, "game-dir.txt") == G.encode("utf-8"), sorted(tree()))
ok("and goes with the rest", S.undo(X)["ok"] and tree() == empty)
fresh({"game-dir.txt": "D:\\mine"})
S.setup(X)
ok("one that is there stays, also when all goes", rd(X, "game-dir.txt") == b"D:\\mine" and S.undo(X)["ok"] and rd(X, "game-dir.txt") == b"D:\\mine")
fresh()
w(B + r"\cnf\game-dir.txt", "D:\\mine")
S.setup(X)
ok("one in the folder above counts as well", not os.path.exists(X + r"\game-dir.txt"))
w(LOCAL + r"\cnf\game.txt", (B + r"\nowhere\game.exe").encode("oem"))
fresh()
S.setup(X)
ok("a folder that isn't the game's isn't written down", not os.path.exists(X + r"\game-dir.txt"))

# ---------------------------------------------------------------- which mods work: cnf-loader's own list
asked_anew()
ok("nothing is known without a list", S.works("Kerosene") is None)
S.state(X)
W = S.works
ok("a mod that works", W("cnf-weather")["kind"] == "works" and W("cnf-weather")["text"].startswith("Works in CNF (seen with 0.9.6-cnf.1). cnf-loader's page adds: Weather. Needs VISE or ViceHook."), W("cnf-weather"))
ok("reported by players", W("Fair Races")["text"] == "Works in CNF (seen by players with 0.4.1)." and
   W("x", page="https://git.gtahub.st/jfmmm/jf-pc-native-controls")["text"].startswith("Works in CNF (seen with 1.7.0-rc.2 and by players with 1.7.0-rc.3). "), (W("Fair Races"), W("x", page="https://git.gtahub.st/jfmmm/jf-pc-native-controls")))
ok("one that needs VISE, found by its page, or by its project's name", W("Parq")["kind"] == "vise" and W("whatever", page="https://github.com/bagelshootingvertigo/vise-parq")["kind"] == "vise" and W("vise-parq")["kind"] == "vise")
k = W("Welcome to Miami")
ok("one with its own installer, and what to choose there", k["kind"] == "installer" and r"If its installer asks for the mods folder: choose bin\mods, not a mods folder next to bin." in k["text"] and "own installer" in k["text"], k)
ok("not fully tested, found by its file", W("Wheel support", [r"mods\gta6_wheel.dll", "readme.txt"])["kind"] == "untested" and "isn't fully tested" in W("ViceGarage")["text"] and "asks for" not in W("ViceGarage")["text"])
ok("VISE itself doesn't need VISE", W("VISE")["text"] == "Works in CNF (seen with 1.2.6).", W("VISE"))
ok("one that doesn't work", W("NativeFirstPerson")["kind"] == "no" and W("NativeFirstPerson")["text"] == "Doesn't work in CNF (seen by players with 0.7.1). cnf-loader's page adds: Ends the game with exit code 3.", W("NativeFirstPerson"))
ok("names that only begin alike are different mods", "0.4.1" in W("ViceGarage Pics")["text"] and W("ViceGaragePics")["text"] != W("ViceGarage")["text"] and W("ViceGarageBoats") is None and W("Parquet floors") is None and W("VISE Textures") is None)
ok("a name with a version or a launcher in it is the same mod", W("Kerosene 0.15.6 larp")["kind"] == "works" and "`" not in W("Kerosene")["text"])
ok("a mod nobody listed", W("Some Mod", ["a.dll"]) is None)
ok("with our own starter it says whose list it is", "Works in CNF with cnf-loader (seen with" in W("Kerosene", which="starter")["text"] and W("Parq", which="starter")["text"].startswith("Works in CNF with cnf-loader when VISE is on"))
ok("and doesn't say to switch VISE off, which only cnf-loader needs", W("Kerosene", which="starter")["text"].endswith("adds: Drop the larp.zip, which has ViceHook in it.") and "turn VISE off" in W("Kerosene")["text"]
   and "adds" not in W("ViceHook with ViceMenu", which="starter")["text"], (W("Kerosene", which="starter"), W("ViceHook with ViceMenu", which="starter")))
many = len(hub.asked)
S.state(X), W("Kerosene")
ok("the list is asked for once a day", len(hub.asked) == many)


def readme(text):
    """Tomorrow cnf-loader's page says this."""
    k = T.load_json(S._file("look.json"), {})
    k["works"].update(last=0, failed=0)
    T.save_json(S._file("look.json"), k)
    hub.readme = text
    S.state(X)
    return S._kept("works")


k = readme("""## Mods\n\n### Works fine\n|Version|Notes|Mod|Tested by|\n|:--|:-:|--:|---|\n|**2.0**|<script>alert(1)</script>Use [this](javascript:alert(1)) \\| now|![x](http://a/b.png)[Alpha](https://github.com/a/alpha)|me\u202e\x07|
|3|a|[Beta \\| two](https://github.com/b/beta.git)||\nend\n### Broken since the update\n| Mod |\n|---|\n| Gamma |\n\n### Ask in the forum\n| The mod | Version |\n|---|---|\n| Delta | 1 |\n| | 2 |\n""")
ok("tables with other columns, in another order, and other headings", [r["name"] for r in k["rows"]] == ["Alpha", "Beta | two", "Gamma", "Delta"] and W("Alpha")["text"].startswith("Works in CNF (seen with 2.0). ") and
   W("Gamma")["kind"] == "no" and W("Delta")["text"] == 'It is on cnf-loader\'s page under "Ask in the forum" (seen with 1).', (k["rows"], W("Delta")))
ok("only plain text comes through", W("Alpha")["text"].endswith("adds: alert(1)Use this | now me.") and all(x not in json.dumps(k, ensure_ascii=False) for x in ("<", "javascript", "\u202e", "\x07")), k["rows"][0])
for text in ("# cnf-loader\n\nThe list moved to a wiki: https://example.com", "- Alpha works\n- Beta doesn't", "", "| a | b |\n| - | - |\n| 1 | 2 |", "|" * 9000, "![" * 200000, "| Mod |\n" * 3):
    k = readme(text)
    if "| Mod |" not in text:
        ok("a page that can't be read as a list doesn't replace the last one: " + text[:20], [r["name"] for r in k["rows"]][0] == "Alpha" and k.get("error"), k.get("error"))
OFF.append(1)
k = readme("x")
ok("without network the last list counts", W("Alpha") or W("Mod"), k)
OFF.clear()
hub.readme = README

# ---------------------------------------------------------------- CNF beside another main launcher, and the whole round on a drive that is slow or strange
TQ = B + r"\tequila"
w(TQ + r"\tequila.exe")
fresh(main="tequila", tequila=TQ, runner=TQ)
r = S.setup(X)
ok("CNF as the second launcher: the same press, and the main launcher's list stays", r["ok"] and "avrt.dll" in tree() and not T.load_tracked()["mods"] and L.find(T.load_tracked()["paths"]).get("cnf") == X, r["msg"])
ok("undo too", S.undo(X)["ok"] and tree() == empty)
ok("every change of a file was watched, and never were both starters in", not seen_both and len(moves) > 500, (seen_both[:3], len(moves)))
ok("nothing wanted to leave this PC", not LEAKS, LEAKS[:3])
ok("nothing is left lying beside the files", not any(x.endswith(S.SU.BESIDE) for x in tree(B)), [x for x in tree(B) if x.endswith(S.SU.BESIDE)])
hub.close()
os.replace, os.remove = real["replace"], real["remove"]
shutil.rmtree(ROOT, ignore_errors=True)
print("%d checks, %d failed" % (n, bad))
sys.exit(1 if bad else 0)
