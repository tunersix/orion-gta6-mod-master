# CNF as a launcher, on made-up folders: found, loader or none, switches, copies, installs, as the main launcher. (What puts a loader in:
# cnf_setup_test.py)
# py -3 -I tests\cnf_test.py      (nothing of your own is read or changed, nothing is looked up or downloaded)
import _winapi, contextlib, importlib.machinery, importlib.util, json, os, shutil, struct, subprocess, sys, tempfile, time, types, zipfile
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
import cnf_setup as CS
import modscan
assert T.DATA == H
T.http_get = CS.SU._get = lambda *a, **k: (_ for _ in ()).throw(OSError("network off in this test"))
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
says = lambda who, v: b"MZ" + b"".join(x.encode("utf-16-le") + b"\0\0" for x in ("ProductName", who, "FileVersion", v))   # a program with these details
OWN, HOOK = says("CNF mod starter", "2.0.0"), says("ViceHook", "0.40.1")   # Orion's own starter; ViceHook, and its start file, which is called like VISE's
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
ok("the folder above bin is fine too", r["ok"] and T.load_tracked()["paths"]["cnf"] == X and C.SET_UP in r["msg"], r)
ok("a folder without it is refused", not L.set_home("cnf", V)["ok"])
r = L.add(X + r"\cnf.exe", "My CNF", {"mods": "somewhere"})
ok("adding it by hand only saves its folder", r["ok"] and r["id"] == "cnf" and not T.load_tracked().get("launchers") and T.load_tracked()["paths"]["cnf"] == X, r)
ok("check_path says what's missing", T.check_path("cnf", real)[0] == "warn" and C.SET_UP in T.check_path("cnf", X)[1], T.check_path("cnf", X))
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
    ok("no loader: %s refused" % what, not r["ok"] and r["msg"].startswith("Nothing changed: CNF starts no mods") and C.SET_UP in r["msg"], r)
r = L.make_main("cnf")
ok("no loader: not the main launcher", not r["ok"] and C.SET_UP in r["msg"] and T.main_id() == "vodka", r)
ok("no loader: nothing was written", tree(X) == x0)
w(X + r"\mods\Hook.asi", "h1")
L.use("cnf")
v = L.view()
row = lambda name, v=None: next((x for x in (v or L.view())["rows"] if x["name"] == name), None)
i = next(x for x in v["launchers"] if x["id"] == "cnf")
ok("the view is CNF's", v["launcher"] == "cnf" and i["need"] and i["page"] == C.PAGE and i["folder"] == X, i)
ok("with the press that sets it up", i["setup"]["button"] == "Set up mods for CNF" and "checks them" in i["setup"]["text"] and not i["setup"]["undo"] and not i["look"], i)
ok("there isn't on", row("Hook", v)["status"] == "not started by CNF", row("Hook", v))
ok("looking writes nothing", not os.path.exists(X + r"\packages"))
ok("switching off still works", q().set("Hook", False)["ok"] and not os.path.exists(X + r"\mods\Hook.asi"))
T.preset_save("P", {"Hook": True, "Signs": True}, on=q())
r = T.preset_apply("P", q())
ok("a preset says it once", not r["ok"] and r["msg"].count("CNF starts no mods") == 1, r)
for f in (DLC, OTHER):
    w(X + r"\avrt.dll", f)
    s = C.about(X)["setup"]
    ok("another avrt.dll is no loader, and the person chooses", C.SET_UP in q().needs() and not s["button"] and [c["which"] for c in s["choices"]] == ["loader", "starter"]
       and all(("DLC pack" in c["text"]) == (f is DLC) for c in s["choices"]), (q().needs(), s))
ok("Settings > Launchers says it", any(C.SET_UP in t for t in next(x for x in L.launchers_view()["launchers"] if x["id"] == "cnf")["say"]))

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
w(X + r"\xinput1_4.dll", "xi vise_core")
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
ok("VISE alone is a loader", C.loader(X) == ("vise", "VISE", "") and q().needs() == "" and C.about(X)["setup"]["parts"][:2] == ["VISE", "CNF's DLC pack"], C.about(X))
ok("its plugins start", "not started" not in row("Alpha")["status"] and q().set("Alpha", False)["ok"] and q().set("Alpha", True)["ok"], row("Alpha"))
ok("the mods folder doesn't, and that is said", all(row(k)["status"] == "not started by CNF" and C.VISE_ONLY in row(k)["note"] for k in ("Hook", "Two-Car Garages"))
   and C.VISE_ONLY.replace(" " + C.SET_UP, "") in C.about(X)["look"], row("Hook"))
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

w(X + r"\avrt.dll", b"MZ cnf_loader_first\0mods.log\0cnf-loader 0.4.12\0")
ok("a later cnf-loader says its version itself", C.loader(X) == ("cnf-loader", "cnf-loader", "0.4.12") and not any("0.3.6" in t for t in C.about(X)["look"]), C.loader(X))

# ---- Orion's own starter: it starts the mods folder, too, and the DLC pack can stay
w(X + r"\avrt.dll", DLC)
w(X + r"\wevtapi.dll", OWN)
ok("Orion's own starter starts mods", C.loader(X) == ("starter", "Orion's own starter", "2.0.0") and q().needs() == "" and row("Hook")["status"] != "not started by CNF"
   and not C.left_out(X, [X + r"\mods\Hook.asi"]), (C.loader(X), row("Hook")))
ok("the window names it, and the DLC pack", C.about(X)["setup"]["parts"][0] == "Orion's own starter 2.0.0" and "CNF's DLC pack" in C.about(X)["setup"]["parts"], C.about(X))
os.remove(X + r"\plugins\vise-textures.asi")
ok("it starts VISE's texture plugin, too", not C.warn(X, "T", ["plugins/vise-textures.asi"]))
w(X + r"\wevtapi.dll", b"MZ another one")
ok("another wevtapi.dll is no starter", C.loader(X)[0] == "vise", C.loader(X))
os.remove(X + r"\wevtapi.dll")
w(X + r"\plugins\vise-textures.asi", b"MZ for cnf.exe only")
w(X + r"\avrt.dll", LOADER + b"5")

# ---- mods made for ViceHook: VISE starts them from CNF's plugins folder, whether the real ViceHook is there or not
HOOKED, hooked = b"MZ\0ViceHook.dll\0", [X + r"\mods\byhand.asi"]
w(hooked[0], HOOKED)
ok("the real ViceHook is there: they start from the mods folder, too", C.led_to_vise(X, hooked) and C.FOR_HOOK not in C.about(X)["look"])
with away("vise_core.dll"):
    w(X + r"\vise_core.dll.off", "core")
    ok("VISE is off: only the real ViceHook starts them, from the mods folder", not C.led_to_vise(X, hooked))
    with away(r"mods\ViceHook.dll"):
        ok("VISE is off, and there's no other: they belong to VISE", C.led_to_vise(X, hooked))
    os.remove(X + r"\vise_core.dll.off")
with away("avrt.dll"):
    was = rd(X + r"\xinput1_4.dll")
    w(X + r"\xinput1_4.dll", HOOK)   # Kerosene's own installer does that
    ok("ViceHook's start file isn't VISE, though it has its name", C.loader(X) is None and C.why_not(X).startswith("Only mods made for ViceHook start") and not C.led_to_vise(X, hooked), C.why_not(X))
    w(X + r"\xinput1_4.dll", was)
with away(r"mods\ViceHook.dll"):
    w(X + r"\ViceHook.dll", "MZ VISE's own")
    ok("only VISE's: it's said where they have to be", C.about(X)["look"].count(C.FOR_HOOK) == 1 and C.left_out(X, [X + r"\mods\byhand.asi"]) == [C.FOR_HOOK], C.about(X)["look"])
    ok("not of other mods", not C.left_out(X, [X + r"\mods\Hook.asi", X + r"\plugins\byhand.asi", X + r"\mods\gone.asi"]))
    w(X + r"\avrt.dll", DLC)
    w(X + r"\wevtapi.dll", OWN)
    ok("Orion's own starter starts them from there", C.FOR_HOOK not in C.about(X)["look"])
    os.remove(X + r"\wevtapi.dll")
    os.remove(X + r"\ViceHook.dll")
w(X + r"\avrt.dll", LOADER + b"5")
os.remove(X + r"\mods\byhand.asi")

# ---- what cnf-loader's own list says about a mod is in its line, instead of what this Orion knew when it came out
LIST = {"rows": [{"name": n, "page": p, "kind": k, "says": s, "versions": v, "note": note} for n, p, k, s, v, note in (
    ("Hook", "", "works", "Works in CNF", [["1.0", False]], "<b>Its menu</b> opens with F7"),
    ("Native First Person", "", "no", "Doesn't work in CNF", [["0.7.1", True]], "Ends the game with exit code 3"),
    ("Big Map", "github.com/someone/map", "installer", "Works in CNF, but needs its own installer", [["2.0", False]], ""))],
    "choose": [["the launcher", "Custom folder"]], "cnf": ["ee424ca0e9"], "last": time.time()}
keep = lambda **k: w(os.path.join(T.STATE, "cnf-setup", "look.json"), json.dumps(k))
keep(works=LIST)
ok("the list is in the mod's line", "Works in CNF (seen with 1.0). cnf-loader's page adds: <b>Its menu</b> opens with F7." in row("Hook")["note"], row("Hook"))
w(X + r"\avrt.dll", DLC)
ok("why it doesn't start comes before that", row("Hook")["note"].startswith(C.VISE_ONLY + " Works in CNF (seen with 1.0)."), row("Hook"))
w(X + r"\avrt.dll", LOADER + b"5")
ok("and instead of what was known before", row("NativeFirstPerson")["note"].count("exit code 3") == 1 and "by players with 0.7.1" in row("NativeFirstPerson")["note"], row("NativeFirstPerson"))
ok("not in another launcher's", L.use("vodka") and "Works in CNF" not in row("Hook")["note"] and L.use("cnf"), row("Hook"))
ok("a mod is found by its project page", "Custom folder" in " ".join(C.warn(X, "Carte", [], "", page="https://github.com/Someone/Map")) and not C.warn(X, "Carte", []))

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
PACK = '{"schema": "vise.mod.v1", "id": "%s"}'   # a VISE package with files beside it, as Parq and Superhuman come
PARQ = {"packages/parq/vise.mod.json": PACK % "parq", "packages/parq/scripts/parq.luau": "x", "packages/parq/images/a.png": "x", "plugins/parq-garage.asi": MZ, "mods/stream/addon/sign.zdr": "x"}
parq = lambda home: sorted(f for f in PARQ if os.path.isfile(os.path.join(home, *f.split("/"))))
p = A.install_inspect(z("Parq-0.4.4.zip", dict({"bin/" + f: b for f, b in PARQ.items()}, **{"README.md": "x"})))
r = A.install_apply(p["id"], "Parq")
ok("a VISE package goes in whole, with what lies beside it", r["ok"] and parq(X) == sorted(PARQ) and not parq(V), (p, r, parq(X)))
ok("off and on again", A.mod_set("Parq", False)["ok"] and not parq(X) and A.mod_set("Parq", True)["ok"] and parq(X) == sorted(PARQ), parq(X))
with away("avrt.dll", "xinput1_4.dll"):
    p = A.install_inspect(z("Later-1.0.zip", {"plugins/later.asi": MZ}))
    r = A.install_apply(p["id"], "Later")
w(X + r"\avrt.dll", LOADER + b"5")
ok("without a loader nothing is installed anywhere", not r["ok"] and "Not installed" in r["msg"] and "Vodka" in r["msg"] and not os.path.exists(V + r"\plugins\later.asi"), r)

# ---- the window: the buttons for what starts the mods
did, was = [], (CS.setup, CS.undo, CS.state)
CS.setup = lambda home, which, p: did.append((home, which)) or p("Downloading...") or did.append(A.poll()["progress"]) or {"ok": True, "msg": "Mods start in CNF now."}
CS.undo = lambda home, what, p: did.append((home, what)) or {"ok": False, "msg": "Close the game first."}
CS.state = lambda home, network=True: did.append("asked") if network else was[2](home, False)
r, u = A.cnf_setup("loader"), A.cnf_undo("last")
ok("they reach cnf_setup.py with the folder of the CNF on the screen", [x for x in did if x != {"launcher": "Downloading..."}] == [(X, "loader"), (X, "last")] and r["ok"] and not u["ok"]
   and r["updates"]["launcher"] == "cnf", (did, r, u))
ok("what it does is shown while it runs", {"launcher": "Downloading..."} in did, did)
CS.state = lambda home, network=True: did.append((home, "asked")) if network else was[2](home, False)
ok("Check for updates asks for what starts the mods, too", "rows" in A.refresh_updates() and did[3:] == [(X, "asked")], did)
CS.setup, CS.undo, CS.state = was
keep()
L.use("cnf")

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
ok("VISE's own download: Orion gets it by itself", not p["ok"] and "part of VISE" in p["msg"] and "top of My mods" in p["msg"] and "by hand" not in p["msg"], p)
keep(works={"rows": [{"name": "Kerosene", "page": "", "kind": "works", "says": "Works in CNF", "versions": [], "note": "Turn VISE off"}]})
for name, files, words in (("Kerosene-0.15.7-alpha-larp.zip", {"mods/Kerosene.asi": MZ, "mods/ViceHook.dll": MZ, "bin/xinput1_4.dll": MZ}, "This is Kerosene. "), ("ViceHook-0.40.1.zip", {"ViceHook.dll": MZ}, "It brings ViceHook along. ")):
    p = T.install_inspect(z(name, files))
    ok("%s: there's a button for that, and no word about switching VISE off" % name, not p["ok"] and p["msg"] == words + C.KEROSENE_BY, p)
with T.FILE_LOCK:
    T.save_json(T.TRACKED, dict(T.load_tracked(), mods=T.load_tracked()["mods"] + [CS.ROWS["kerosene"]]))
w(X + r"\mods\Kerosene.asi", says("Kerosene", "0.15.7-alpha"))
ok("nor in the line of the one that Orion put in", row("Kerosene", T.manager_view())["note"] == "" and "VISE off" not in T.mod_set("Kerosene", False)["msg"] + T.mod_set("Kerosene", True)["msg"], row("Kerosene", T.manager_view()))
with T.FILE_LOCK:
    T.save_json(T.TRACKED, dict(T.load_tracked(), mods=[m for m in T.load_tracked()["mods"] if not m.get("cnf_setup")]))
os.remove(X + r"\mods\Kerosene.asi")
keep()
p = T.install_inspect(z("Plug-1.0.zip", {"plugins/plug.asi": MZ}))
ok("VISE is there, so nothing says it's missing", p["ok"] and not any("VISE" in t for t in p["notes"]), p["notes"])
# mods made for ViceHook go where they start, whatever comes and goes later: into the plugins folder, unless VISE is off and the real ViceHook is there
keep(works=LIST)
HOOKED += b"\0" * 200
hooked = {"hooked.asi": HOOKED, "hooked.ini": "k=1"}
p = T.install_inspect(z("Hooked-1.0.zip", hooked))
ok("with VISE on and the real ViceHook: the plugins folder", p["ok"] and p["dest"] == X + r"\plugins" and "started by VISE" in p["kind_label"], p)
with away("vise_core.dll"):
    w(X + r"\vise_core.dll.off", "core")
    p = T.install_inspect(z("Hooked-0.9.zip", hooked))
    ok("with VISE off: the mods folder", p["ok"] and p["dest"] == X + r"\mods" and p["kind_label"] == "ViceHook plugin (.asi)" and T.install_apply(p["id"])["ok"], p)
    os.remove(X + r"\vise_core.dll.off")
for name, files in (("Hooked-1.0.1.zip", hooked), ("Hooked-1.0.2.zip", {"mods/" + f: b for f, b in hooked.items()})):
    p = T.install_inspect(z(name, files))
    r = T.install_apply(p.get("id"))
    ok("an update stays where the mod is, also when VISE is back on: " + name, p["ok"] and p["action"] == "update" and r["ok"] and os.path.exists(X + r"\mods\hooked.asi") and not os.path.exists(X + r"\plugins\hooked.asi"), (p, r))
T.mod_uninstall("Hooked")
with away(r"mods\ViceHook.dll"):
    w(X + r"\ViceHook.dll", "MZ VISE's own")
    p = T.install_inspect(z("Hooked-1.1.zip", {"mods/hooked.asi": HOOKED, "mods/hooked.ini": "k=1", "mods/hooked/a.txt": "a"}))
    ok("with VISE's: the plugins folder, also when it's packed for the mods folder", p["ok"] and p["dest"] == X + r"\plugins" and "started by VISE" in p["kind_label"]
       and p["files"] == ["hooked.asi", "hooked.ini", "hooked/a.txt"] and not any("isn't started" in t or t == C.FOR_HOOK for t in p["notes"]), p)
    r = T.install_apply(p["id"])
    ok("it's put there, with what belongs to it", r["ok"] and all(os.path.isfile(X + "\\plugins\\" + f) for f in ("hooked.asi", "hooked.ini", r"hooked\a.txt")) and
       not os.path.exists(X + r"\mods\hooked.asi") and row("Hooked", T.manager_view())["status"] != "not started by CNF", (r, tree(X + r"\plugins")))
    p = T.install_inspect(z("Hooked-1.2.zip", {"hooked.asi": HOOKED + b"2"}))
    ok("an update goes to the same place", p["ok"] and p["action"] == "update" and p["dest"] == X + r"\plugins", p)
    with away("vise_core.dll"):
        w(X + r"\vise_core.dll.off", "core")
        os.rename(X + r"\mods\ViceHook.dll.away", X + r"\mods\ViceHook.dll")
        p = T.install_inspect(z("Hooked-1.3.zip", {"mods/hooked.asi": HOOKED + b"3"}))
        ok("also when VISE is off by then, and ViceHook there", p["ok"] and p["action"] == "update" and p["dest"] == X + r"\plugins", p)
        os.rename(X + r"\mods\ViceHook.dll", X + r"\mods\ViceHook.dll.away")
        os.remove(X + r"\vise_core.dll.off")
    p = T.install_inspect(z("Painted-1.0.zip", {"mods/painted.asi": HOOKED, "mods/tables/a.json": "{}"}))
    ok("one with game files for the mods folder stays as it's packed, and that is said", p["ok"] and p["dest"] == X and C.FOR_HOOK in p["notes"], p)
    p = T.install_inspect(z("Plain-1.0.zip", {"plain.asi": MZ}))
    ok("other .asi mods: the mods folder, as ever", p["ok"] and p["dest"] == X + r"\mods" and C.FOR_HOOK not in p["notes"], p)
    os.remove(X + r"\ViceHook.dll")
was = tree(X)
p = T.install_inspect(z("Solo-1.0.zip", {"Solo/vise.mod.json": "\ufeff" + PACK % "solo_id", "Solo/main.luau": "x", "Solo/images/a.png": "x", "readme.txt": "x"}))
r = T.install_apply(p["id"])
ok("a VISE package by itself goes into packages, under the id it has", r["ok"] and "VISE package" in p["kind_label"] and p["kind_note"] == "Needs VISE on." and
   sorted(f.split("=")[0] for f in set(tree(X)) - set(was)) == [r"packages\solo_id" + x for x in (r"\images\a.png", r"\main.luau", r"\vise.mod.json")], (p, r, set(tree(X)) - set(was)))
p = T.install_inspect(z("Solo-1.1.zip", {"bin/packages/solo_id/vise.mod.json": PACK % "solo_id", "bin/packages/solo_id/main.luau": "newer"}))
r = T.install_apply(p["id"])
ok("its update, packed the other way", p["action"] == "update" and r["ok"] and rd(X + r"\packages\solo_id\main.luau") == "newer" and not os.path.exists(X + r"\packages\solo_id\images"), (p, r))
p = T.install_inspect(z("another name 1.2.zip", {"vise.mod.json": PACK % "solo_id", "main.luau": "newest"}))
r = T.install_apply(p["id"])
ok("and back, also by another file name", p["action"] == "update" and p["name"] == "Solo" and r["ok"] and rd(X + r"\packages\solo_id\main.luau") == "newest" and T.mod_uninstall(p["name"])["ok"] and tree(X) == was, (p, r, set(tree(X)) ^ set(was)))
for i, pid in enumerate(("../evil", "con.x", "a..b", "lib", "", "x" * 65, "ends.", "C:x", "a/b", "\u212aelvin")):
    p = T.install_inspect(z("Odd%d-1.0.zip" % i, {"vise.mod.json": PACK % pid, "main.luau": "x"}))
    ok("no package under a name like %r" % pid[:9], not p["ok"] and "no id that VISE takes" in p["msg"], p)
ok("nor one whose list can't be read", "no id that VISE takes" in T.install_inspect(z("Odd-2.zip", {"vise.mod.json": "{", "main.luau": "x"}))["msg"] and tree(X) == was)
with away("vise_core.dll"):
    p = T.install_inspect(z("Solo-1.3.zip", {"packages/solo_id/vise.mod.json": PACK % "solo_id"}))
    ok("without VISE it's said that it needs VISE", p["ok"] and any("until VISE is on" in t for t in p["notes"]), p)
p = T.install_inspect(z("BigMap 2.0.zip", {"Setup.exe": MZ, "map.rpf": "r"}))
ok("one that only its own installer can put in: what to choose there", not p["ok"] and "its own install" in p["msg"] and "Works in CNF, but needs its own installer (seen with 2.0)" in p["msg"]
   and "asks for the launcher: choose Custom folder" in p["msg"], p)
keep()
os.remove(X + r"\plugins\vise-textures.asi")
p = T.install_inspect(z("Tex-1.0.zip", {"plugins/vise-textures.asi": MZ}))
ok("a known problem is said before installing", p["ok"] and any("vise-textures.asi" in t and "0.3.6" in t for t in p["notes"]), p)
os.rename(X + r"\plugins\newone.asi", X + r"\plugins\newone.asi.disabled")
ok("off in cnf-loader's manager, as the main one", row("Newone", T.manager_view())["state"] == "off" and not row("Newone", T.manager_view())["can_uninstall"], row("Newone", T.manager_view()))
ok("and on again", T.mod_set("Newone", True)["ok"] and os.path.exists(X + r"\plugins\newone.asi") and row("Newone", T.manager_view())["state"] == "on")
with away("avrt.dll", "xinput1_4.dll"):
    ok("main without a loader: not started", row("Newone", T.manager_view())["status"] == "not started by CNF")
    for what, r in (("install", T.install_inspect(z("More-1.0.zip", {"plugins/more.asi": MZ}))), ("download", T.download_latest("Newone"))):
        ok("main without a loader: no %s" % what, not r["ok"] and C.SET_UP in r["msg"], r)
    ok("main without a loader: off works, on doesn't", T.mod_set("Newone", False)["ok"] and not T.mod_set("Newone", True)["ok"])
    ok("the loader itself can be looked at", "This is cnf-loader" in T.install_inspect(z("avrt.zip", {"avrt.dll": LOADER}))["msg"])
ok("with it again: on", T.mod_set("Newone", True)["ok"])
with away("avrt.dll"):
    v, p = T.manager_view(), T.install_inspect(z("More-1.0.zip", {"mods/more.asi": MZ}))
    ok("main with VISE alone: plugins start, the mods folder doesn't", "not started" not in row("Newone", v)["status"] and row("Hook", v)["status"] == "not started by CNF" and "VISE alone" in row("Hook", v)["note"], row("Hook", v))
    ok("and that is said before installing", p["ok"] and C.VISE_ONLY in p["notes"], p)
    keep(works=LIST)
    ok("there, too, why it doesn't start comes first", row("Hook", T.manager_view())["note"].startswith(C.VISE_ONLY + " Works in CNF (seen with 1.0)."), row("Hook", T.manager_view()))
    keep()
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
ok("the newest releases are on the list", max(C.LOADERS.values(), key=T.nums) == "0.3.7" and len(set(map(len, C.LOADERS))) == 1, C.LOADERS)
w(X + r"\avrt.dll", LOADER + b" of some later release")
r = row(e["name"], T.manager_view())
ok("a release that isn't on the list: said in words instead of ?", r["installed"] == "newer than 0.3.7 or unknown", r)
w(X + r"\avrt.dll", LOADER + b" cnf-loader 0.3.9 starting")
ok("when its file names the version: that one", row(e["name"], T.manager_view())["installed"] == "0.3.9", row(e["name"], T.manager_view()))
w(X + r"\avrt.dll", LOADER + b" of another one")
was = T.file_version
T.file_version = lambda p: {"avrt.dll": "0.4.1"}.get(os.path.basename(p))
ok("or when Windows finds one in it", row(e["name"], T.manager_view())["installed"] == "0.4.1", row(e["name"], T.manager_view()))
T.file_version = lambda p: "0.1"
ok("but none that can't be right", row(e["name"], T.manager_view())["installed"] == "newer than 0.3.7 or unknown", row(e["name"], T.manager_view()))
T.file_version = was
w(X + r"\avrt.dll", DLC)
ok("the DLC pack isn't taken for it", row(e["name"], T.manager_view())["installed"] == "not installed")

shutil.rmtree(ROOT, ignore_errors=True)
print("%d checks, %d failed" % (n, bad))
sys.exit(bool(bad))
