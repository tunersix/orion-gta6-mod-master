# CNF as a launcher, on made-up folders: found, loader or none, switches, copies, installs, as the main launcher.
# py -3 -I tests\cnf_test.py      (nothing of your own is read or changed, nothing is looked up or downloaded)
import _winapi, contextlib, importlib.machinery, importlib.util, os, shutil, struct, subprocess, sys, tempfile, types, zipfile
TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = tempfile.mkdtemp(prefix="orionCNF")
B = ROOT + r"\1\2\3\4\5\6"   # (deep, because Orion also looks in the folders above a launcher: your own must stay out of sight)
H, LOCAL = B + r"\home", B + r"\local"
os.makedirs(H + r"\state")
os.makedirs(LOCAL)
sys.modules["webview"] = types.ModuleType("webview")   # (no window is opened)
os.environ.update(ORION_HOME=H, LOCALAPPDATA=LOCAL)
for k in ("GITHUB_TOKEN", "VIRUSTOTAL_API_KEY", "MALWAREBAZAAR_AUTH_KEY"):
    os.environ.pop(k, None)
sys.dont_write_bytecode = True
sys.path[:0] = [TOP, os.path.join(TOP, "lib")]
import gta6tools as T
import launchers as L
import cnf_launcher as C
import modscan
assert T.DATA == H
T.http_get = lambda *a, **k: (_ for _ in ()).throw(OSError("network off in this test"))
modscan.scan = lambda *a, **k: {"verdict": "safe", "summary": "", "findings": []}
names = [set()]
T.process_names = lambda: names[0]
T.running_exe = lambda exe: None   # (a game that runs on this PC right now has no say here)
n = bad = 0


def ok(what, good, info=""):
    global n, bad
    n, bad = n + 1, bad + (not good)
    if not good:
        print("FAIL", what, "->", str(info)[:600])


def w(p, b="x"):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b if isinstance(b, bytes) else b.encode())


def rd(p):
    with open(p, "rb") as f:
        return f.read().decode("latin-1")


def tree(d):
    return sorted(os.path.relpath(os.path.join(a, f), d) + "=" + rd(os.path.join(a, f))[:30] for a, _, fs in os.walk(d) for f in fs)


def z(name, files):
    p = os.path.join(B, "dl", name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with zipfile.ZipFile(p, "w") as f:
        for k, v in files.items():
            f.writestr(k, v)
    return p


def dll(*exports, text=b""):
    """A small 64-bit DLL with these exports."""
    body = struct.pack("<10I", 0, 0, 0, 0, 1, len(exports), len(exports), 0, 0x1028, 0)
    at, tab, strs = 0x1028 + 4 * len(exports), b"", b""
    for e in exports:
        tab += struct.pack("<I", at + len(strs))
        strs += e + b"\0"
    data = (body + tab + strs + text).ljust(0x400, b"\0")
    pe = b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x2022) + b"\x0b\x02".ljust(112, b"\0") + struct.pack("<II", 0x1000, 40) + b"\0" * 120
    sec = b".rdata\0\0" + struct.pack("<4I", 0x400, 0x1000, 0x400, 0x200) + b"\0" * 16
    return (b"MZ".ljust(60, b"\0") + struct.pack("<I", 64) + pe + sec).ljust(0x200, b"\0") + data


@contextlib.contextmanager
def away(*files):
    """These files of CNF's folder aren't there for a moment."""
    for f in files:
        os.rename(X + "\\" + f, X + "\\" + f + ".away")
    try:
        yield
    finally:
        for f in files:
            os.rename(X + "\\" + f + ".away", X + "\\" + f)


LOADER, DLC, OTHER = b"MZ cnf_loader_first mods.log", b"MZ .logscnf-owned-addon.log", b"MZ something"
V, VM, G, BK = B + r"\runners\vodka", B + r"\vm\mods", B + r"\game", B + r"\backups"
real = B + r"\elsewhere\cnf"
X = real + r"\bin"
w(V + r"\vodka.exe")
w(G + r"\levels.rpf")
w(X + r"\cnf.exe", b"MZ\0ee424ca0e9\0and more\0")
mod = lambda name, rel, **k: dict({"name": name, "source": {}, "installed": {"type": "file_exists", "path": "{runner}\\" + rel, "version": "1.0"},
                                  "toggle": {"files": ["{runner}\\" + rel]}}, **k)
store = {"name": "Alpha", "source": {}, "installed": {"type": "file_exists", "path": r"{runner}\plugins\alpha.asi", "version": "1.0"},
         "toggle": {"store": r"{mod_backups}\installed\Alpha", "dest": r"{runner}\plugins"}}
garage = {"name": "Two-Car Garages", "source": {}, "installed": {"type": "file_exists", "path": r"{larp_mods}\vicerpf_mods.dll", "version": "1"},
          "toggle": {"files": [r"{larp_mods}\vicerpf_mods.dll"]}}
vise = {"name": "VISE", "source": {}, "installed": {"type": "vise", "bundle": r"{runner}\vise-bundle.json", "loader": r"{runner}\mods\vise-loader.dll"},
        "toggle": {"files": [r"{runner}\mods\vise-loader.dll"]}}
viper = {"name": "House", "source": {}, "installed": {"type": "file_exists", "path": r"{larp_mods}\house.dll", "version": "1"},
         "toggle": {"files": [r"{larp_mods}\house.dll"]}, "installer": {"kind": "vodka-dll"}}
MODS = [store, mod("Hook", r"mods\Hook.asi"), garage, mod("NativeFirstPerson", r"plugins\NativeFirstPerson.asi", installed={"type": "file_exists", "path": r"{runner}\plugins\NativeFirstPerson.asi", "version": "0.7.1"}), vise, mod("Signs", r"mods\signs.carpatch"), viper,
        mod("Vodka only", r"plugins\vo.asi", only=["vodka"]), mod("Not Darner", r"plugins\nd.asi", only=["vodka", "tequila"])]
PATHS = {"runner": V, "larp_mods": VM, "game": G, "mod_backups": BK}


def reset(paths=None, mods=None, **more):
    T.save_json(T.TRACKED, dict({"paths": dict(PATHS if paths is None else paths), "mods": MODS if mods is None else mods}, **more))
    T._WHERE.clear()


reset()
for f, t in ((BK + r"\installed\Alpha\alpha.asi", "a1"), (BK + r"\installed\Alpha\alpha.ini", "k=1"), (V + r"\mods\Hook.asi", "h1"), (VM + r"\vicerpf_mods.dll", "MZ usual"),
             (V + r"\plugins\NativeFirstPerson.asi", "nfp"), (V + r"\mods\vise-loader.dll", "vl"), (V + r"\vise-bundle.json", '{"version":"1.2.6"}'),
             (V + r"\mods\signs.carpatch", "s1"), (VM + r"\house.dll", dll(b"VIPER_LINK", b"viper_early_init")), (V + r"\plugins\vo.asi", "vo"), (V + r"\plugins\nd.asi", "nd")):
    w(f, t)
ok("main: a mod goes on", T.mod_set("Alpha", True)["ok"])
main0 = tree(V) + tree(VM)
q = lambda: L.get("cnf")
st = lambda name: q().state(next(m for m in T.load_tracked()["mods"] if m["name"] == name))

# ---- found by itself: in %LOCALAPPDATA% (here through a junction), in a runners folder, and with the folder above bin picked
ok("not there: not found", "cnf" not in L.find(T.load_tracked()["paths"]))
_winapi.CreateJunction(real, LOCAL + r"\cnf")
ok("found through the junction", L.find(T.load_tracked()["paths"]).get("cnf") == LOCAL + r"\cnf\bin", L.find(T.load_tracked()["paths"]))
ok("its name and version", (q().name, q().version()) == ("CNF", "build ee424ca0e9"), (q().name, q().version()))
os.rmdir(LOCAL + r"\cnf")
_winapi.CreateJunction(real, B + r"\runners\cnf")
ok("found beside the main one", L.find(T.load_tracked()["paths"]).get("cnf") == B + r"\runners\cnf\bin")
os.rmdir(B + r"\runners\cnf")
r = L.set_home("cnf", real)
ok("the folder above bin is fine too", r["ok"] and T.load_tracked()["paths"]["cnf"] == X and "cnf-loader" in r["msg"], r)
ok("a folder without it is refused", not L.set_home("cnf", V)["ok"])
r = L.add(X + r"\cnf.exe", "My CNF", {"mods": "somewhere"})
ok("adding it by hand only saves its folder", r["ok"] and r["id"] == "cnf" and not T.load_tracked().get("launchers") and T.load_tracked()["paths"]["cnf"] == X, r)
ok("check_path says what's missing", T.check_path("cnf", real)[0] == "warn" and C.PAGE in T.check_path("cnf", X)[1], T.check_path("cnf", X))
names[0] = {"cnf.exe"}
ok("its game counts as running", T.game_running() and L.running() == "cnf" and not T.mod_set("Alpha", False)["ok"] and q().info(0)["running"])
names[0] = set()

# ---- added by hand with an older Orion: one entry, the right places
reset(dict(PATHS, cnf=X), launchers={"cnf": {"name": "Cnf", "exe": "cnf.exe", "mods": "mods", "asi": "mods", "vise": "", "loader": r"mods\vise-loader.dll"}})
ok("an old entry of it", T.launchers()["cnf"]["name"] == "CNF" and T.launchers()["cnf"]["loader"] == "vise_core.dll" and T.launchers()["cnf"]["bare"])
reset(dict(PATHS, **{"cnf-2-0": X}), launchers={"cnf-2-0": {"name": "CNF 2.0", "exe": "cnf.exe", "mods": "mods"}})
ok("an old entry with a name of its own", "cnf" not in T.launchers() and T.launchers()["cnf-2-0"]["name"] == "CNF 2.0" and list(L.find(T.load_tracked()["paths"])) == ["cnf-2-0"])
reset(dict(PATHS, cnf=X))

# ---- no loader: nothing goes in or on, and nothing is called on
x0 = tree(X)
for what, r in (("switch on", q().set("Hook", True)), ("copy", q().copy("Hook")), ("copy all", q().copy_all())):
    ok("no loader: %s refused" % what, not r["ok"] and r["msg"].startswith("Nothing changed: CNF starts no mods") and C.PAGE in r["msg"], r)
r = L.make_main("cnf")
ok("no loader: not the main launcher", not r["ok"] and C.PAGE in r["msg"] and T.main_id() == "vodka", r)
ok("no loader: nothing was written", tree(X) == x0)
w(X + r"\mods\Hook.asi", "h1")
L.use("cnf")
v = L.view()
row = lambda name, v=None: next((x for x in (v or L.view())["rows"] if x["name"] == name), None)
i = next(x for x in v["launchers"] if x["id"] == "cnf")
ok("the view is CNF's", v["launcher"] == "cnf" and C.PAGE in i["need"] and i["page"] == C.PAGE and i["folder"] == X, i)
ok("there isn't on", row("Hook", v)["status"] == "not started by CNF", row("Hook", v))
ok("looking writes nothing", not os.path.exists(X + r"\packages"))
ok("switching off still works", q().set("Hook", False)["ok"] and not os.path.exists(X + r"\mods\Hook.asi"))
T.preset_save("P", {"Hook": True, "Signs": True}, on=q())
r = T.preset_apply("P", q())
ok("a preset says it once", not r["ok"] and r["msg"].count("CNF starts no mods") == 1, r)
for f in (DLC, OTHER):
    w(X + r"\avrt.dll", f)
    ok("another avrt.dll is no loader", "Only one file of that name" in q().needs() and ("DLC pack" in q().needs()) == (f is DLC), q().needs())
ok("Settings > Launchers says it", any("cnf-loader" in t for t in next(x for x in L.launchers_view()["launchers"] if x["id"] == "cnf")["say"]))

# ---- cnf-loader
w(X + r"\avrt.dll", LOADER)
ok("cnf-loader is seen", C.loader(X)[0] == "cnf-loader" and q().needs() == "")
r = q().set("Hook", True)
ok("on again", r["ok"] and st("Hook") == "on" and rd(X + r"\mods\Hook.asi") == "h1", r)
r = q().set("Alpha", True)
ok("a mod is copied over", r["ok"] and rd(X + r"\plugins\alpha.asi") == "a1" and st("Alpha") == "on", r)
ok("looking writes nothing with a loader", L.view() and not os.path.exists(X + r"\packages"))
r = q().set("Signs", True)
ok("pictures: empty the cache", r["ok"] and "texture cache" in r["msg"], r)
r = q().set("NativeFirstPerson", True)
ok("a known problem is said", r["ok"] and "exit code 3" in r["msg"] and "exit code 3" in row("NativeFirstPerson")["note"], r)
T.save_json(T.UPDATES_CACHE, {"checked": T.now_iso(), "rows": [{"name": "NativeFirstPerson", "remote": {"latest": "0.7.1", "title": "", "url": "", "date": None, "notes": "", "err": "", "kept": "no answer"}}]})
ok("and the row keeps its own note", "no answer" in row("NativeFirstPerson")["note"] and "exit code 3" in row("NativeFirstPerson")["note"], row("NativeFirstPerson")["note"])
ok("made for another launcher: stays out", not q().set("Vodka only", True)["ok"] and row("Vodka only")["only"])
r = q().set("Not Darner", True)
ok("made for Tequila: works here too", r["ok"] and st("Not Darner") == "on" and not row("Not Darner")["only"] and not row("Not Darner")["status"].startswith("not for"), (r, row("Not Darner")))
r = q().set("House", True)
ok("VIper mods don't count as working", r["ok"] and row("House")["status"] == "needs VIper" and "viper-community" in row("House")["note"], row("House"))
L.use("vodka")
ok("nor in the main launcher", row("House")["status"] == "needs VIper" and "VIper" not in row("Hook")["status"], row("House"))
w(VM + r"\viper_core.dll", "vc")
ok("VIper is in the mods folder: nothing to say", row("House")["status"] != "needs VIper" and "VIper" not in row("House")["note"], row("House"))
L.use("cnf")
ok("but CNF hasn't got it", row("House")["status"] == "needs VIper", row("House"))
os.remove(VM + r"\viper_core.dll")
w(LOCAL + r"\VIper\viper_core.dll", "vc")
for lid in ("vodka", "cnf"):
    L.use(lid)
    ok("VIper only in its own folder: %s's row says where that one looks" % lid, row("House")["status"] != "needs VIper" and r"VIper\mods" in row("House")["note"], row("House"))
shutil.rmtree(LOCAL + r"\VIper")

# ---- .dll files that are built another way, and how often is asked
L.use("vodka")
good, house = dll(b"VIPER_LINK"), rd(VM + r"\house.dll").encode("latin-1")
for what, b in (("a name that is in no part of it", good[:0x228] + struct.pack("<I", 0x900000) + good[0x22C:]), ("no list of exports", dll()),
                ("32-bit, as most .NET files", good.replace(b"\x0b\x02", b"\x0b\x01", 1)), ("cut off", good[:0x210]), ("hardly a file", b"MZ")):
    w(VM + r"\house.dll", b)
    T._viper_table.cache_clear()
    try:
        p = T.install_inspect(z("%s-1.0.zip" % what[:12], {"odd.dll": b}))   # (two of one name within a second would unpack into one folder)
        r = (row("House")["state"], row("House")["status"], T.is_viper(VM + r"\house.dll"), p["ok"], p.get("msg"))
    except Exception as e:
        r = repr(e)
    ok(".dll with %s: the list opens, and it can be installed" % what, r[0] == "on" and r[1] != "needs VIper" and r[2] is False and r[3], r)
w(VM + r"\house.dll", good + b"\0" * 3_000_000)
read, asked = [0], {"is_bare": 0, "disabled_files": 0}


class Counted:
    def __init__(self, f):
        self.f, self.seek = f, f.seek

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.f.close()

    def read(self, *a):
        b = self.f.read(*a)
        read[0] += len(b)
        return b


T.open = lambda *a, **k: Counted(open(*a, **k))
ok("a whole one is still known, and only its headers are read", T.is_viper(VM + r"\house.dll") and read[0] < 1000, read)
del T.open
w(VM + r"\house.dll", house)
was = {f: getattr(T, f) for f in asked}
for f in asked:
    setattr(T, f, lambda *a, f=f: asked.update({f: asked[f] + 1}) or was[f](*a))
L.view()
for f in asked:
    setattr(T, f, was[f])
ok("whether it's CNF is asked for the list and each launcher, not for every mod", 0 < asked["is_bare"] <= 3 and not asked["disabled_files"], asked)
L.use("cnf")
os.rename(X + r"\mods\Hook.asi", X + r"\mods\Hook.asi.disabled")
ok("off in cnf-loader's manager is off", st("Hook") == "off" and row("Hook")["state"] == "off")
ok("and goes on here", q().set("Hook", True)["ok"] and st("Hook") == "on" and not os.path.exists(X + r"\mods\Hook.asi.disabled"))
os.rename(X + r"\plugins\alpha.asi", X + r"\plugins\alpha.asi.disabled")
w(V + r"\plugins\alpha.asi", "a2 longer")
ok("a newer copy stays off", st("Alpha") == "off" and q().copy("Alpha")["ok"] and st("Alpha") == "off" and rd(X + r"\plugins\alpha.asi.disabled") == "a2 longer", tree(X))
ok("and goes on", q().set("Alpha", True)["ok"] and rd(X + r"\plugins\alpha.asi") == "a2 longer")
w(X + r"\vise_core.dll", "core")
w(X + r"\xinput1_4.dll", "xi")
ok("cnf-loader starts VISE by its core", st("VISE") == "on" and q().set("VISE", False)["ok"] and not os.path.exists(X + r"\vise_core.dll") and os.path.exists(X + r"\xinput1_4.dll"))
ok("VISE back on", q().set("VISE", True)["ok"] and os.path.exists(X + r"\vise_core.dll"))

# ---- a build made for CNF: no "differs", never replaced
w(X + r"\mods\vicerpf_mods.dll", b"MZ 1\0\0" + "CNF: ready: all there".encode("utf-16-le"))
m = next(m for m in T.load_tracked()["mods"] if m["name"] == "Two-Car Garages")
r = q().copy("Two-Car Garages")
ok("its own build stays", not q().differs(m) and not r["ok"] and "build of Two-Car Garages of its own" in r["msg"] and "build of its own" in row("Two-Car Garages")["note"], r)
w(X + r"\mods\vicerpf_mods.dll", "MZ old one")
ok("the usual one still differs", q().differs(m) and q().copy("Two-Car Garages")["ok"] and rd(X + r"\mods\vicerpf_mods.dll") == "MZ usual")

# ---- everything off and back
a = tree(X)
r = q().set_all(False)
ok("all off", r["ok"] and q().parked and os.path.exists(X + r"\avrt.dll") and not os.path.exists(X + r"\mods\Hook.asi") and "second garage bay" in r["msg"] and q().needs() == "", r)
ok("all back", q().set_all(True)["ok"] and tree(X) == a and not q().parked, set(a) ^ set(tree(X)))

# ---- VISE alone starts its plugins and scripts, and nothing in the mods folder
w(X + r"\avrt.dll", DLC)
w(X + r"\vise-bundle.json", '{"version":"1.2.6"}')
ok("VISE alone is a loader", C.loader(X) == ("vise", "VISE", "") and q().needs() == "" and C.about(X)["parts"][:2] == ["VISE", "DLC pack"], C.about(X))
ok("its plugins start", "not started" not in row("Alpha")["status"] and q().set("Alpha", False)["ok"] and q().set("Alpha", True)["ok"], row("Alpha"))
ok("the mods folder doesn't, and that is said", all(row(k)["status"] == "not started by CNF" and "VISE alone" in row(k)["note"] and C.PAGE in row(k)["note"] for k in ("Hook", "Two-Car Garages"))
   and C.VISE_ONLY in C.about(X)["look"], row("Hook"))
r = (q().set("Hook", False), q().set("Hook", True))[1]
ok("also when one is switched on", r["ok"] and C.VISE_ONLY in r["msg"], r)
w(real + r"\START.cmd")   # (VISE then takes it for a launcher whose mods folder it starts, too: the .asi files)
ok("unless VISE takes CNF for another launcher", "not started" not in row("Hook")["status"] and row("Two-Car Garages")["status"] == "not started by CNF", row("Hook"))
os.remove(real + r"\START.cmd")
a = tree(X)
r = q().set_all(False)
ok("all off with VISE alone: no loader is called missing", r["ok"] and q().parked and T.no_loader({}, "cnf", X) == "" and T.check_path("cnf", X)[0] == "ok", (r, T.check_path("cnf", X)))
ok("switched off: single switches wait", not q().set("Hook", False)["ok"])
ok("all back with VISE", q().set_all(True)["ok"] and tree(X) == a)
b = tree(BK)
ok("VISE off: it's named as what's missing", q().set("VISE", False)["ok"] and "Switch VISE on first" in q().needs() and not q().set("Signs", False)["msg"].startswith("Nothing") and not q().set("Signs", True)["ok"], q().needs())
w(X + r"\avrt.dll", LOADER)
ok("another loader came meanwhile: still off", st("VISE") == "off" and q().needs() == "" and not os.path.exists(X + r"\vise_core.dll"))
ok("on is all of it", q().set("VISE", True)["ok"] and st("VISE") == "on" and q().set("Signs", True)["ok"] and [f for f in tree(X) if "avrt" not in f] == [f for f in a if "avrt" not in f] and tree(BK) == b,
   (set(a) ^ set(tree(X)), set(b) ^ set(tree(BK))))
ok("off with cnf-loader", q().set("VISE", False)["ok"])
w(X + r"\avrt.dll", DLC)
ok("on again without it", st("VISE") == "off" and q().set("VISE", True)["ok"] and C.loader(X)[0] == "vise" and tree(X) == a and tree(BK) == b, (set(a) ^ set(tree(X)), set(b) ^ set(tree(BK))))
ok("the main launcher never changed", [f for f in tree(V) + tree(VM) if "alpha.asi" not in f] == [f for f in main0 if "alpha.asi" not in f])

# ---- what the parts say
w(X + r"\avrt.dll", LOADER)
w(X + r"\mods\ViceHook.dll", "vh")
ok("VISE and ViceHook at once are named", any("only one of them" in t for t in C.about(X)["look"]))
a = tree(X)
ok("looking at it never writes into CNF's folder", L.view()["launcher"] == "cnf" and L.warm() is None and tree(X) == a, set(a) ^ set(tree(X)))
C.LOADERS[__import__("hashlib").sha256(LOADER + b"5").hexdigest()] = "0.3.5"
w(X + r"\avrt.dll", LOADER + b"5")
ok("an old cnf-loader is named", C.loader(X)[2] == "0.3.5" and any("0.3.6" in t for t in C.about(X)["look"]))
ok("VISE's textures need a newer one", any("vise-textures" in t for t in C.warn(X, "T", ["plugins/vise-textures.asi"])) and not C.warn(X, "T", ["plugins/other.asi"]))
w(X + r"\plugins\vise-textures.asi", b"MZ for cnf.exe only")
ok("but not a build of them for CNF", not C.warn(X, "T", ["mods/textures/a.dgtex"]))
ok("fixed versions aren't named", C.warn(X, "JF PC Native Controls", [], "1.6.0") and not C.warn(X, "JF PC Native Controls", [], "1.7.0-rc.2"))
ok("a fixed NativeFirstPerson neither", not C.warn(X, "NativeFirstPerson", [], "0.8.0"))

# ---- installing: avrt.dll is no mod, whoever is the main launcher
for name, b, words in (("avrt-loader.zip", LOADER, "This is cnf-loader"), ("DLC.zip", DLC, "DLC pack")):
    r = T.install_inspect(z(name, {"AVRT.dll": b, "README.txt": "hi"}))
    ok("%s is refused" % name, not r["ok"] and words in r["msg"] and ("would replace it" in r["msg"]) == (b is not LOADER), r)
r = T.install_inspect(z("Keys 1.0.zip", {"avrt.dll": OTHER + b"\0" * 200}))
ok("another avrt.dll, for another launcher: as ever", r["ok"] and r["kind_label"] == "Launcher mod (.dll)", r)
r = T.install_inspect(z("Cabin 1.1.zip", {"cabin.dll": dll(b"VIPER_LINK")}))
ok("a VIper mod says so", r["ok"] and r["kind_label"].startswith("VIper") and any("viper-community" in t for t in r["notes"]), r)
VISE_ZIP = {"xinput1_4.dll": "MZ x", "vise_core.dll": "MZ c", "vise-bundle.json": "{}", "plugins/vise-luau.asi": "MZ l"}
p = T.install_inspect(z("VISE-Runner-Bundle-1.2.6.zip", VISE_ZIP))
ok("VISE's own download, for another launcher: as ever", not p["ok"] and "part of VISE" in p["msg"] and "cnf" not in p["msg"].lower(), p)
ok("the files check knows it", not T.is_viper(X + r"\cnf.exe") and not T.is_viper(X + r"\nothing.dll"))

# ---- the window: installing while CNF is shown
s = importlib.machinery.SourceFileLoader("orionapp", os.path.join(TOP, "app", "Orion.pyw"))
O = importlib.util.module_from_spec(importlib.util.spec_from_loader("orionapp", s))
s.exec_module(O)
A = O.Api()
for k in ("_badge_textures", "_car_names", "_kerosene_previews"):
    if hasattr(A, k):
        setattr(A, k, lambda *a, **k: None)
T._remote = lambda m: {"latest": None, "title": "", "url": "", "date": None, "notes": "", "err": ""}
MZ = "MZ" + "\0" * 200
p = A.install_inspect(z("Casino-1.0.zip", {"plugins/casino.asi": MZ}))
r = A.install_apply(p["id"], "Casino")
ok("installed while CNF is shown", r["ok"] and os.path.exists(X + r"\plugins\casino.asi") and not os.path.exists(V + r"\plugins\casino.asi"), r)
with away("avrt.dll", "xinput1_4.dll"):
    p = A.install_inspect(z("Later-1.0.zip", {"plugins/later.asi": MZ}))
    r = A.install_apply(p["id"], "Later")
ok("without a loader nothing is installed anywhere", not r["ok"] and "Not installed" in r["msg"] and "Vodka" in r["msg"] and not os.path.exists(V + r"\plugins\later.asi"), r)

# ---- CNF as the main launcher
shown0, x0 = {m["name"]: st(m["name"]) for m in T.load_tracked()["mods"]}, tree(X)
v0 = tree(V) + tree(VM)
r = L.make_main("cnf")
ok("the main launcher, with a loader", r["ok"] and T.main_id() == "cnf", r)
r = L.undo_main()
ok("taken back exactly", r["ok"] and T.main_id() == "vodka" and tree(X) == x0 and tree(V) + tree(VM) == v0, (r, set(x0) ^ set(tree(X))))
r = L.make_main("cnf")
ok("the main launcher again", r["ok"] and T.main_id() == "cnf", r)
was, asked = T.no_loader, []
T.no_loader = lambda *a, **k: asked.append(a) or was(*a, **k)
v = T.manager_view()
T.no_loader = was
ok("whether a loader is there is asked once for the list", len(asked) == 1, len(asked))
ok("every mod as it was", all(row(k, v)["state"] == ("on" if s == "on" else "off") for k, s in shown0.items() if k not in ("Vodka only",)), [(x["name"], x["state"], shown0.get(x["name"])) for x in v["rows"]])
ok("its files as they were", [f for f in x0 if f not in tree(X)] == [], [f for f in x0 if f not in tree(X)])
p = T.install_inspect(z("Newone-1.0.zip", {"plugins/newone.asi": MZ}))
r = T.install_apply(p["id"])
ok("installs go into bin", r["ok"] and os.path.exists(X + r"\plugins\newone.asi"), r)
p = T.install_inspect(z("winmm-1.zip", {"winmm.dll": MZ}))
ok("a file for beside cnf.exe isn't a mod", not p["ok"] and "winmm.dll isn't a mod" in p["msg"] and "beside cnf.exe" in p["msg"] and "replace" not in p["msg"], p)
p = T.install_inspect(z("keys-1.zip", {"avrt.dll": OTHER}))
ok("nor an avrt.dll, and it would replace the loader", not p["ok"] and "avrt.dll isn't a mod" in p["msg"] and "cnf-loader" in p["msg"] and "would replace it" in p["msg"], p)
p = T.install_inspect(z("VISE-Runner-Bundle-1.2.6.zip", VISE_ZIP))
ok("VISE's own download: cnf-loader's manager installs it", not p["ok"] and "part of VISE" in p["msg"] and "cnf-mods.exe" in p["msg"] and "by hand" not in p["msg"], p)
p = T.install_inspect(z("Plug-1.0.zip", {"plugins/plug.asi": MZ}))
ok("VISE is there, so nothing says it's missing", p["ok"] and not any("VISE" in t for t in p["notes"]), p["notes"])
os.remove(X + r"\plugins\vise-textures.asi")
p = T.install_inspect(z("Tex-1.0.zip", {"plugins/vise-textures.asi": MZ}))
ok("a known problem is said before installing", p["ok"] and any("vise-textures.asi" in t and "0.3.6" in t for t in p["notes"]), p)
os.rename(X + r"\plugins\newone.asi", X + r"\plugins\newone.asi.disabled")
ok("off in cnf-loader's manager, as the main one", row("Newone", T.manager_view())["state"] == "off" and not row("Newone", T.manager_view())["can_uninstall"], row("Newone", T.manager_view()))
ok("and on again", T.mod_set("Newone", True)["ok"] and os.path.exists(X + r"\plugins\newone.asi") and row("Newone", T.manager_view())["state"] == "on")
with away("avrt.dll", "xinput1_4.dll"):
    ok("main without a loader: not started", row("Newone", T.manager_view())["status"] == "not started by CNF")
    for what, r in (("install", T.install_inspect(z("More-1.0.zip", {"plugins/more.asi": MZ}))), ("download", T.download_latest("Newone"))):
        ok("main without a loader: no %s" % what, not r["ok"] and C.PAGE in r["msg"], r)
    ok("main without a loader: off works, on doesn't", T.mod_set("Newone", False)["ok"] and not T.mod_set("Newone", True)["ok"])
    ok("the loader itself can be looked at", "This is cnf-loader" in T.install_inspect(z("avrt.zip", {"avrt.dll": LOADER}))["msg"])
ok("with it again: on", T.mod_set("Newone", True)["ok"])
with away("avrt.dll"):
    v, p = T.manager_view(), T.install_inspect(z("More-1.0.zip", {"mods/more.asi": MZ}))
    ok("main with VISE alone: plugins start, the mods folder doesn't", "not started" not in row("Newone", v)["status"] and row("Hook", v)["status"] == "not started by CNF" and "VISE alone" in row("Hook", v)["note"], row("Hook", v))
    ok("and that is said before installing", p["ok"] and C.VISE_ONLY in p["notes"], p)
    r = T.mod_set("VISE", False)
    ok("VISE off there: switch it on first", r["ok"] and "Switch VISE on first" in T.mod_set("Signs", False)["msg"] + T.mod_set("Signs", True)["msg"] and T.mod_set("VISE", True)["ok"] and T.mod_set("Signs", True)["ok"], r)
r = T.mod_set("VISE", False)
T._WHERE.clear()
ok("VISE off with cnf-loader: the other mods aren't", r["ok"] and not T.closed() and not L.main().parked and T.mod_set("Hook", False)["ok"] and T.mod_set("Hook", True)["ok"], (r, T.closed()))
ok("VISE on again as the main one", row("VISE", T.manager_view())["state"] == "off" and T.mod_set("VISE", True)["ok"] and os.path.exists(X + r"\vise_core.dll"))

# ---- CNF as the main launcher, and mods that cnf-loader's own manager switched off
d = T.load_json(T.TRACKED, None)
sign, sign2 = T.SIGN_MODS
d["mods"] += [dict(mod("Two", r"mods\two.asi"), toggle={"files": [r"{runner}\mods\two.asi", r"{runner}\mods\twice.asi"]}), mod(sign, r"mods\sign1.asi"), mod(sign2, r"mods\sign2.asi")]
T.save_json(T.TRACKED, d)
M = X + "\\mods\\"
for f in ("two.asi.disabled", "twice.asi", "sign1.asi", "sign2.asi.disabled"):
    w(M + f, f)
r = row("Two", T.manager_view())
ok("one of its two files off: half on, not off", r["state"] == "mixed" and "two.asi.disabled" in r["note"] and "two.asi.disabled" in T.mod_set("Two", False)["msg"], r)
os.rename(M + "twice.asi", M + "twice.asi.disabled")
ok("both: off, and both come back", row("Two", T.manager_view())["state"] == "off" and T.mod_set("Two", True)["ok"] and os.path.exists(M + "two.asi") and os.path.exists(M + "twice.asi"))
r = T.mod_set(sign2, True)
ok("one sign mod at a time, whoever switched it off", not r["ok"] and sign in r["msg"] and os.path.exists(M + "sign2.asi.disabled"), r)
os.rename(M + "sign1.asi", M + "sign1.asi.disabled")
ok("the other one off in that manager is off", T.mod_set(sign2, True)["ok"])
ok("presets know them", T._switchable().get(sign) is False and T._switchable().get(sign2) is True, T._switchable())
os.rename(X + r"\plugins\newone.asi", X + r"\plugins\newone.asi.disabled")
r = T.install_inspect(z("Newone-1.1.zip", {"plugins/newone.asi": MZ}))
ok("no update of one while it's off that way", not r["ok"] and "Switch it on first" in r["msg"], r)
a = tree(X) + tree(BK)
r = L.make_main("vodka")
ok("another main launcher: those first, all of them named", not r["ok"] and sign in r["msg"] and "Newone" in r["msg"] and T.main_id() == "cnf" and tree(X) + tree(BK) == a, r)
ok("on again", T.mod_set("Newone", True)["ok"] and T.mod_set(sign2, False)["ok"] and T.mod_set(sign, True)["ok"])

# ---- and a build made for CNF: the other launchers keep the usual one
w(M + "vicerpf_mods.dll", b"MZ 1\0\0" + "CNF: ready: all there".encode("utf-16-le"))
o = L.get("vodka")
r = o.copy("Two-Car Garages")
ok("the build for CNF stays out of Vodka", not r["ok"] and "CNF has a build of Two-Car Garages of its own" in r["msg"], r)
L.use("vodka")
ok("and Vodka's list says whose build it is", "CNF has a build of its own" in row("Two-Car Garages")["note"] and "Vodka has" not in row("Two-Car Garages")["note"], row("Two-Car Garages"))
L.use("cnf")
r = L.get("vodka").copy_all()
ok("with Copy all, too", "Two-Car Garages" not in r["msg"] and rd(VM + r"\vicerpf_mods.dll") == "MZ usual", r)
w(M + "vicerpf_mods.dll", "MZ newer")
ok("a newer usual one goes there", L.get("vodka").copy("Two-Car Garages")["ok"] and rd(VM + r"\vicerpf_mods.dll") == "MZ newer")
r = L.undo_main()
ok("a mod was installed since: no exact way back", not r["ok"] and "Mods were switched" in r["msg"], r)
r = L.make_main("vodka")
ok("but the first one can be the main launcher again", r["ok"] and T.main_id() == "vodka", r)

# ---- only CNF on the PC, first start
reset({}, [])
T.save_setting("launcher", "")
_winapi.CreateJunction(real, LOCAL + r"\cnf")
ok("first start: found", T.detect_paths().get("runner") == LOCAL + r"\cnf\bin", T.detect_paths())
r = T.detect_apply()
p = T.load_tracked()["paths"]
ok("first start: its folders", T.main_id() == "cnf" and p["larp_mods"] == LOCAL + r"\cnf\bin\mods" and T.main_name() == "CNF", p)
ok("its list opens", L.view()["launcher"] == "cnf" and L.view()["launchers"][0]["need"] == "")
reset({}, [])
ok("the folder above bin, by hand", T.set_path("runner", real)["ok"] and T.load_tracked()["paths"]["runner"] == X)
os.rmdir(LOCAL + r"\cnf")

# ---- from the command line, also when Python doesn't know Orion's folder (py -I, or loaded by its path)
reset(dict(PATHS, cnf=X))
p = subprocess.run([sys.executable, "-I", "-B", os.path.join(TOP, "gta6tools.py"), "paths"], capture_output=True, text=True, env=os.environ)
ok("py -I gta6tools.py paths", p.returncode == 0 and "cnf " in p.stdout and X in p.stdout, p.stdout[-400:] + p.stderr[-400:])
p = subprocess.run([sys.executable, "-I", "-B", "-c", "import importlib.util as u, sys\ns = u.spec_from_file_location('gta6tools', sys.argv[1])\n"
                    "m = u.module_from_spec(s)\ns.loader.exec_module(m)\nprint(m.VERSION, m.CNF.PAGE)", os.path.join(TOP, "gta6tools.py")],
                   capture_output=True, text=True, env=os.environ)
ok("loaded by its path", p.returncode == 0 and C.PAGE in p.stdout, p.stdout + p.stderr[-400:])

# ---- cnf-loader on the list of apps
T.latest_release = lambda src: None
r = T.watch_add(C.PAGE)
e = T.load_tracked()["mods"][-1]
ok("watching cnf-loader", r["ok"] and e["app"] and e["installed"]["type"] == "cnf_loader", e)
ok("its version is read from the file", row(e["name"], T.manager_view())["installed"] == "0.3.5", row(e["name"], T.manager_view()))
w(X + r"\avrt.dll", DLC)
ok("the DLC pack isn't taken for it", row(e["name"], T.manager_view())["installed"] == "not installed")

shutil.rmtree(ROOT, ignore_errors=True)
print("%d checks, %d failed" % (n, bad))
sys.exit(bool(bad))
