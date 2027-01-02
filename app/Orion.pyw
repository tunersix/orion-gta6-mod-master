"""Orion: a small window over gta6tools.py (mod manager, updates, new mods, runner news, achievement guard).

Start it with the desktop shortcut (or: pyw Orion.pyw). --minimized starts it in the taskbar.
While it's open, the achievement guard undoes online mass unlocks whenever the game closes.
"""
import ctypes
import datetime as dt
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import winreg

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "lib"))
sys.path.insert(0, ROOT)

import self_update as SU  # noqa: E402
SU.at_start()   # takes back an update of Orion that was cut off, and lets no second Orion start while its files are being swapped
import gta6tools as T  # noqa: E402
import launchers as L  # noqa: E402
import cnf_setup as CS  # noqa: E402
import webview  # noqa: E402
try:  # Kerosene spawner pictures of the switched-on car packs (kerosene_previews.py beside gta6tools.py)
    import kerosene_previews as KP  # noqa: E402
except Exception:
    KP = None

LOG = os.path.join(T.STATE, "app.log")
STARTUP_LNK = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup\Orion.lnk")


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    except OSError:
        pass


def pythonw():
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    return w if os.path.exists(w) else exe


def make_shortcut(path, args):
    """A .lnk to pythonw running this app (made with Windows' own WScript.Shell)."""
    icon = os.path.join(HERE, "icon.ico")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);$s.TargetPath=$env:TGT;"
          "$s.Arguments=$env:ARGS;$s.WorkingDirectory=$env:WD;$s.IconLocation=$env:ICO;"
          "$s.Description='GTA 6 mod updates, new mods, runner news and achievement guard';$s.Save()")
    env = dict(os.environ, LNK=path, TGT=pythonw(), ARGS='"%s" %s' % (os.path.abspath(__file__), args),
               WD=HERE, ICO=icon if os.path.exists(icon) else pythonw())
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                       capture_output=True, timeout=30, creationflags=T.NO_WINDOW)
    return r.returncode == 0 and os.path.exists(path)


class _RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]


class _MONINFO(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("mon", _RECT), ("work", _RECT), ("flags", ctypes.c_ulong)]


U32 = ctypes.windll.user32
U32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
U32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
U32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
U32.MonitorFromWindow.restype = ctypes.c_void_p
U32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONINFO)]
U32.GetDpiForWindow.argtypes = [ctypes.c_void_p]
SWP = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
MIN_W, MIN_H = 860, 600


class Api:
    def __init__(self):
        self._events = []
        self._progress = {}
        self._busy = set()
        self._lock = threading.Lock()
        self._game = None
        self._loaded, self._comparing = threading.Event(), False
        self._drawn = False   # has the page drawn itself once

    # ---- plumbing
    def _event(self, kind, msg):
        log("%s: %s" % (kind, msg))
        with self._lock:
            self._events.append({"kind": kind, "msg": msg, "time": T.now_iso()})

    def _view(self):
        """The list. It doesn't wait for many new files to be compared: that goes on in the background, then the page asks again."""
        v = L.view()
        if v.get("comparing"):
            self._comparing = True
            threading.Thread(target=self._compare, daemon=True).start()
        return v

    def _compare(self):
        def after():
            if self._comparing:
                self._comparing = False
                self._event("compared", "")
        if "error" not in (self._job("compare", lambda p: L.warm(after)) or {}):
            after()

    def _kerosene_previews(self):
        """After a car switch: Kerosene's spawner pictures follow the cars that are on (in the background)."""
        if not KP:
            return

        def run():
            while True:
                self._kp_again = False
                r = self._job("kerosene previews", KP.refresh)
                if isinstance(r, dict) and r.get("error") == "Already running.":
                    self._kp_again = True  # the running one goes again when it ends
                    return
                if isinstance(r, dict) and r.get("msg"):
                    self._event("good" if r.get("ok") else "bad", r["msg"])
                elif isinstance(r, dict) and r.get("error"):
                    self._event("bad", "Kerosene previews: " + r["error"])
                if not self._kp_again:
                    return
        threading.Thread(target=run, daemon=True).start()

    def _badge_textures(self, force=False):
        """After a car pack goes on, off, in or out: rebuild the texture stores with the switched-on packs' badges (in the
        background; only when something changed, or force from the Rebuild badges button)."""
        try:
            if not force and not T.storetex_pending():
                return False
        except Exception:
            log(traceback.format_exc())
            return False

        def run():
            while True:
                self._bt_again = False
                r = self._job("badge textures", lambda p: T.storetex_sync(p, force=force))
                if isinstance(r, dict) and (r.get("error") == "Already running." or r.get("busy")):
                    self._bt_again = True  # the running one goes again when it ends
                    return
                if isinstance(r, dict) and r.get("msg"):
                    self._event("good" if r.get("ok") else "bad", r["msg"])
                elif isinstance(r, dict) and r.get("error"):
                    self._event("bad", "Badge textures: " + r["error"])
                if not self._bt_again:
                    return
        threading.Thread(target=run, daemon=True).start()
        return True

    def _car_names(self):
        """After the switched-on car packs change: Real Car Names' own-names file follows them (or waits for the game to close)."""
        try:
            r = T.carnames_sync()
        except Exception:
            log("car names:\n" + traceback.format_exc())
            return
        if r.get("changed") or not r.get("ok"):
            self._event("good" if r.get("ok") else "bad", r["msg"])
        elif r.get("pending"):
            log(r["msg"])

    def _cars_changed(self):
        self._kerosene_previews()
        self._badge_textures()
        self._car_names()

    def badges_rebuild(self):
        if T.game_running():
            return {"ok": False, "msg": "Close the game first: the loader reads the stores when it starts."}
        self._badge_textures(force=True)
        return {"ok": True, "msg": "Rebuilding the badge textures in the background (about 30 s per store)..."}

    def _wait(self):
        """Why no mod can be switched right now (an answer for the page), or None."""
        with self._lock:
            why = "Orion is updating itself." if "orion" in self._busy else "Wait for the update check to finish." if "updates" in self._busy else ""
        return {"ok": False, "msg": why} if why else None

    def _job(self, name, fn):
        """One of each kind at a time. Orion's own update ("orion") runs alone: none starts until it's done, and it doesn't start beside another one. Only
        those that look for something don't keep it waiting (the first search for new mods takes a minute): it ends them, as closing the window does."""
        with self._lock:
            others = self._busy - {"updates", "mods", "catalog", "runners", "compare"}   # (LOOKS in index.html has the same)
            if name in self._busy:
                return {"error": "Already running."}
            if "orion" in self._busy:
                return {"error": "Orion is updating itself."}
            if name == "orion" and others:
                return {"error": "Orion is still busy (%s). Try again when that's done." % ", ".join(sorted(others))}
            self._busy.add(name)
        try:
            return fn(lambda m: self._progress.__setitem__(name, m))
        except Exception as e:
            log("%s failed:\n%s" % (name, traceback.format_exc()))
            return {"error": T.short_err(e)}
        finally:
            with self._lock:
                self._busy.discard(name)
                self._progress.pop(name, None)

    def poll(self):
        if not self._drawn:   # the page asks for the first time when it has drawn everything: this version works
            self._drawn = True
            try:
                SU.opened()
            except Exception:
                log(traceback.format_exc())
        with self._lock:
            ev, self._events = self._events, []
            out = {"events": ev, "progress": dict(self._progress), "busy": sorted(self._busy),
                   "game": bool(self._game), "game_name": self._game_name(), "rate": dict(T.RATE)}
        links = [] if "orion" in out["busy"] else T.links_take()   # "Install with 6Mods" on gta6-mods.fr (during an update: for the next window)
        if links:
            out["links"] = links
            try:
                w = webview.windows[0]
                w.restore(); w.show()
            except Exception:
                pass
        return out

    def _paths(self):
        p = T.load_tracked()["paths"]
        on = L.current()
        here = on.paths if on else p   # the launcher being shown: the footer's folder buttons follow it
        return {"mods": here.get("larp_mods"), "runner": on.home if on else T.main_home(p), "game": p.get("game"),
                "tools": T.DATA, "backups": T.ACH_BACKUPS, "achievements": p.get("achievements_dir"),
                "downloads": T.downloads_dir(), "mod_backups": T.expand("{mod_backups}", p), "americas": p.get("americas_exe")}

    # ---- Orion itself: a newer version, and the way back (self_update.py does the work). The page shows every status it gets: its msg comes once
    def orion_look(self, force=False):
        return SU.look(bool(force))

    def orion_skip(self, version):
        r = SU.skip(version)
        log("orion skip %s: %s" % (version, r["msg"]))
        return dict(r, orion=SU.status())

    def _orion_change(self, what, fn):
        """When the files are ready, this window closes: a process of its own swaps them and opens Orion again."""
        def job(p):
            r = fn(lambda text, part=None: p(text if part is None else "%s %d%%" % (text, 100 * part)))
            if r["ok"] and r["restart"] and webview.windows:   # (closed by hand meanwhile: nothing is swapped)
                go = SU.restart()
                if not go["ok"]:
                    return dict(go, restart=False)
                end = threading.Timer(3, os._exit, (0,))   # the swap waits for this process, and a page call left without its answer would keep it
                end.daemon = True
                end.start()
                self.win_close()
            return r
        r = self._job("orion", job)
        r = r if "error" not in r else {"ok": False, "msg": r["error"]}
        log("%s: %s" % (what, r["msg"]))
        return dict(r, orion=SU.status())

    def orion_install(self):
        return self._orion_change("orion update", SU.install)

    def orion_back(self):
        return self._orion_change("orion back", lambda p: SU.go_back())

    # ---- data
    def load(self):
        log("window loaded")
        try:
            back = L.recover()   # a change of the main launcher that didn't finish (PC or Orion went down)
            if back:
                log("main launcher: %s" % back)
        except Exception:
            log(traceback.format_exc())
        out = {"updates": self._view(), "mods": T.mods_view(), "runners": T.runners_view(), "catalog": T.catalog_view(),
                "ach": T.ach_status(), "settings": T.public_settings(), "startup": os.path.exists(STARTUP_LNK),
                "folders": T.paths_view(), "launchers": L.launchers_view(), "links": link_handler_state(), "version": T.VERSION,
                "cars": T.vodka_cars_status(), "failed": T.failed_view(), "orion": SU.status(),
                "paths": self._paths()}
        self._loaded.set()
        return out

    def refresh_updates(self):
        def look(p):
            home = T.cnf_home(T.load_tracked()["paths"])
            if home:   # what starts the mods in CNF, and the list of those that work there. First, because the mods can use up GitHub's 60 answers an hour
                CS.state(home)
            T.check_updates(p)
            return self._view()
        return self._job("updates", look)

    def refresh_mods(self):
        r = self._job("mods", lambda p: (T.find_mods(p), T.mods_view())[1])   # the view inside the job: its errors are logged too
        return r if r else {"error": "Nothing came back."}

    def refresh_catalog(self):
        r = self._job("catalog", lambda p: (T.site_catalog(p), T.catalog_view())[1])   # the view inside the job: its errors are logged too
        return r if r else {"error": "Nothing came back."}

    def download_arrived(self, since, name=None, link=None):
        return T.download_arrived(float(since), name, link)

    def refresh_runners(self):
        r = self._job("runners", lambda p: (T.runner_news(p), T.runners_view())[1])   # the view inside the job: its errors are logged too
        return r if r else {"error": "Nothing came back."}

    def ach(self):
        return T.ach_status()

    def ach_fix(self):
        r = T.ach_fix()
        return dict(r, status=T.ach_status())

    def ach_undo(self):
        r = T.ach_undo()
        return dict(r, status=T.ach_status())

    def watch_add(self, link, name=""):
        r = T.watch_add(link, name)
        if r["ok"]:
            r["updates"] = self._job("updates", lambda p: (T.check_updates(p), self._view())[1])
        return r

    def manager(self):
        return self._view()

    def mod_set(self, name, on):
        wait = self._wait()
        if wait:
            return wait
        who = L.current()
        r = who.set(name, bool(on)) if who else T.mod_set(name, bool(on))
        log("mod %s %s%s: %s" % (name, "on" if on else "off", " in " + who.name if who else "", r["msg"]))
        if r["ok"] and not who:
            self._cars_changed()
        r["updates"] = self._view()
        return r

    # ---- launchers side by side (launchers.py): each has its own list, switches and presets
    def _game_name(self):
        k = L.running() if self._game else ""
        return T.launchers()[k]["name"] if k else ""

    def _launcher_do(self, what, fn, main=False):
        """One change in the launcher being shown; for the main one only what works there too (main)."""
        wait = self._wait()
        if wait:
            return wait
        who = L.current() or (L.main() if main else None)
        if not who:
            return {"ok": False, "msg": "This is the main launcher.", "updates": self._view()}
        r = self._job("launcher", lambda p: fn(who, p))
        r = r if "error" not in r else {"ok": False, "msg": r["error"]}
        log("%s %s: %s" % (who.name, what, r["msg"]))
        r["updates"] = self._view()
        return r

    def launcher_use(self, lid):
        r = L.use(lid)
        r["updates"] = self._view()
        r["paths"] = self._paths()
        return r

    def launcher_copy(self, name):
        return self._launcher_do("copy " + str(name), lambda w, p: w.copy(name))

    def launcher_copy_all(self):
        return self._launcher_do("copy all", lambda w, p: w.copy_all())

    def launcher_all(self, on):
        return self._launcher_do("all mods " + ("on" if on else "off"), lambda w, p: w.set_all(bool(on)), main=True)

    def cnf_setup(self, which=""):   # what starts the mods in CNF: one press puts it in or updates it, and another takes it out
        return self._launcher_do("set up", lambda w, p: CS.setup(w.home, which, p), main=True)

    def cnf_undo(self, what=""):
        return self._launcher_do("taken back", lambda w, p: CS.undo(w.home, str(what or ""), p), main=True)

    # ---- Settings > Launchers: which one is the main one, and launchers Orion doesn't know by itself
    def _launchers_job(self, what, fn):
        wait = self._wait()
        if wait:
            return wait
        r = self._job("launcher", lambda p: fn())
        r = r if "error" not in r else {"ok": False, "msg": r["error"]}
        log("%s: %s" % (what, r["msg"]))
        return dict(r, updates=self._view(), launchers=L.launchers_view(), folders=T.paths_view(), paths=self._paths(), cars=T.vodka_cars_status())

    def launcher_main(self, lid, look=False):
        """Make a launcher the main one; look = only say what that would do."""
        if look:
            return L.make_main(lid, look=True)

        def change():
            r = L.make_main(lid)
            if r["ok"]:
                T.save_setting("launcher", lid)
            return r
        return self._launchers_job("main launcher " + str(lid), change)

    def launcher_undo(self):
        def back():
            r = L.undo_main()
            if r["ok"]:
                T.save_setting("launcher", L.main_id(T.load_tracked()["paths"]))
            return r
        return self._launchers_job("main launcher, taken back", back)

    def _pick(self, start, program):
        start = start if start and os.path.isdir(start) else os.path.expanduser("~")
        kind = webview.FileDialog.OPEN if program else webview.FileDialog.FOLDER
        more = {"file_types": ("Programs (*.exe)", "All files (*.*)")} if program else {}
        got = webview.windows[0].create_file_dialog(kind, directory=start, **more)
        return (got[0] if isinstance(got, (list, tuple)) else got) if got else None

    def launcher_guess(self):
        """Pick a launcher's program, and say where it probably keeps its mods. Nothing is saved yet."""
        try:
            p = T.load_tracked()["paths"]
            exe = self._pick(os.path.dirname(T.main_home(p) or ""), True)
            return dict(L.guess(exe), ok=True, path=exe) if exe else {"ok": True, "cancelled": True}
        except Exception as e:
            return {"ok": False, "msg": T.short_err(e)}

    def launcher_add(self, exe, name, places):
        return self._launchers_job("add launcher", lambda: L.add(exe, name, places))

    def launcher_folder(self, lid):
        """Pick where a launcher is on this PC."""
        try:
            k = T.launchers()[lid]
            exe = self._pick(next((x["folder"] for x in L.launchers_view()["launchers"] if x["id"] == lid), ""), True)
        except Exception as e:
            return {"ok": False, "msg": T.short_err(e)}
        if not exe:
            return {"ok": True, "cancelled": True}
        if os.path.basename(exe).lower() != k["exe"].lower():
            return {"ok": False, "msg": "Pick %s itself." % k["exe"]}
        return self._launchers_job("folder of " + lid, lambda: L.set_home(lid, os.path.dirname(exe)))

    def launcher_remove(self, lid):
        return self._launchers_job("remove launcher " + str(lid), lambda: L.remove(lid))

    # ---- presets (named sets of which mods are on)
    def preset_apply(self, name):
        wait = self._wait()
        if wait:
            return wait
        who = L.current()
        r = T.preset_apply(name, who)
        log("preset %s: %s" % (name, r["msg"]))
        if r.get("switched") and not who:
            self._cars_changed()
        r["updates"] = self._view()
        return r

    def preset_save(self, name, overwrite=False):
        r = T.preset_save(name, overwrite=bool(overwrite), on=L.current())
        r["updates"] = self._view()
        return r

    def preset_rename(self, old, new):
        r = T.preset_rename(old, new, L.current())
        r["updates"] = self._view()
        return r

    def preset_delete(self, name):
        r = T.preset_delete(name, L.current())
        r["updates"] = self._view()
        return r

    def car_choose(self, host, name=None):
        wait = self._wait()
        if wait:
            return wait
        r = T.car_choose(host, name or None)
        log("car %s -> %s: %s" % (host, name or "stock", r["msg"]))
        if r["ok"]:
            self._cars_changed()
        r["updates"] = self._view()
        return r

    def car_files_check(self):
        """Check car files: every installed full-detail pack's models against the game's 64 KB rule (report only)."""
        try:
            r = T.car_files_check()
        except Exception as e:
            log("car files check failed:\n%s" % traceback.format_exc())
            return {"ok": False, "msg": "Couldn't check the car files (%s)." % e}
        log("car files check: " + r["msg"])
        return {"ok": r["ok"], "msg": r["msg"]}

    def car_thumb(self, name):
        try:
            return T.car_thumb(name)
        except Exception:
            log(traceback.format_exc())
            return None

    def car_renders(self, name):
        c = (self._view().get("cars") or {}).get(name) or {}
        if c.get("renders") and os.path.isdir(c["renders"]):
            os.startfile(c["renders"])
            return {"ok": True}
        return {"ok": False, "msg": "No renders folder for that car."}

    def open_folder(self, name):
        for row in self._view()["rows"]:
            if row["name"] == name and row.get("folder") and os.path.isdir(row["folder"]):
                os.startfile(row["folder"])
                return {"ok": True}
        return {"ok": False, "msg": "No folder for that one on this PC."}

    # ---- installer
    def pick_file(self):
        try:
            got = webview.windows[0].create_file_dialog(
                webview.FileDialog.OPEN, directory=T.downloads_dir(),
                file_types=("Mods (*.zip;*.7z;*.rar;*.asi;*.dll;*.luau)", "All files (*.*)"))
        except Exception as e:
            return {"ok": False, "msg": T.short_err(e)}
        return {"ok": True, "path": (got[0] if isinstance(got, (list, tuple)) else got) if got else None}

    def install_inspect(self, path, link=None):
        src = T._source_from_link(link) if link else None
        r = self._job("install", lambda p: T.install_inspect(path, src, progress=p))
        r = r if "error" not in r else {"ok": False, "msg": r["error"]}
        if not r.get("ok"):
            log("check %s: %s" % (os.path.basename(path or ""), r.get("msg")))
        return T.failed_note(r, link=link, source=src, path=path, stage="check")

    def install_link(self, url):
        """A gta6mods:// link from the site's Install with 6Mods button: fetch the file, then the usual check."""
        def job(p):
            got = T.sixmods_fetch(url, p)
            plan = T.install_inspect(got["path"], got["source"], progress=p)
            if got.get("name") and plan.get("ok") and plan.get("action") == "install":
                plan["name"] = got["name"]
            return T.failed_note(plan, got.get("name"), None, got["source"], got["path"], "check")
        r = self._job("install", job)
        log("6mods link %s: %s" % (T.redact_link(url), r.get("name") or r.get("msg") or r.get("error")))
        if "error" in r:   # the download itself (the link's one-time ticket isn't kept: the site's button makes a new one)
            r = T.failed_note({"ok": False, "msg": r["error"]}, "Install with 6Mods download", stage="download")
        return r

    def source_options(self, name=None, link=None):
        """The sites a mod can be downloaded from, with what each one has now."""
        try:
            return T.source_options(name, link)
        except Exception as e:
            log("source options %s: %s" % (name or link, e))
            return []

    def download_latest(self, name=None, link=None, site=None):
        r = self._job("install", lambda p: T.download_latest(name, link, p, site))
        if "error" in r:
            r = {"ok": False, "msg": r["error"]}
        log("download %s%s: %s" % (name or link, " from " + site if site else "", r.get("downloaded") or r.get("msg")))
        return T.failed_note(r, name, link, stage="check" if r.get("scan") else "download", site=site)

    def download_waited(self, name, link=None):
        """The page's 20 minutes of waiting for a browser download ran out: it goes on the failed list."""
        T.failed_add(name, link, error="Waited 20 minutes for it to land in Downloads, and it never did.", stage="download")
        return self.failed()

    def failed(self):
        return T.failed_view()

    def failed_dismiss(self, key):
        T.failed_dismiss(key)
        return T.failed_view()

    def install_apply(self, sid, name=None, force=False):
        wait = self._wait()
        if wait:
            return wait
        plan = T.load_json(os.path.join(T.INSTALLS, os.path.basename(sid or ""), "plan.json"), None) or {}
        who = L.current()
        if who and who.needs():   # (it would only go into the main launcher, which isn't the one on screen)
            return {"ok": False, "msg": "Not installed: %s To put it in %s, show %s at the top first." % (who.needs(), who.main_name, who.main_name),
                    "updates": self._view()}
        had = {m["name"] for m in T.load_tracked()["mods"]}
        r = self._job("install", lambda p: T.install_apply(sid, name, bool(force)))
        if "error" in r:
            r = {"ok": False, "msg": r["error"]}
        log("install %s: %s" % (sid, r["msg"]))
        if r.get("ok") and r.get("name"):
            for nm in {r["name"], plan.get("name")}:   # it's in: off the failed list
                T.failed_clear(nm, plan.get("source"), plan.get("src_path") or plan.get("file"))
            try:  # its newest release, looked up now: the row shows up to date (or not) straight away
                T.refresh_one(r["name"])
            except Exception:
                log(traceback.format_exc())
            self._badge_textures()
            self._car_names()
        elif plan:
            T.failed_note(r, plan.get("name"), None, plan.get("source"), plan.get("src_path") or plan.get("file"), "install")
        if who and r.get("ok") and r.get("name"):
            r["msg"] = self._install_here(who.id, r["name"], r["name"] not in had, r["msg"])
        r["updates"] = self._view()
        return r

    def _install_here(self, lid, name, new, msg):
        """Installed while another launcher is shown: that launcher gets its copy, and a new mod stays off in the main one."""
        who = L.get(lid)
        c = who.copy(name) if who else None
        if not c:
            return msg
        if c["ok"] and new:
            T.mod_set(name, False)
            return "Installed %s in %s. %s has it too, switched off." % (name, who.name, who.main_name)
        log("copy to %s: %s" % (who.name, c["msg"]))
        return "%s %s" % (msg, c["msg"])

    def mod_uninstall(self, name):
        r = T.mod_uninstall(name)
        log("uninstall %s: %s" % (name, r["msg"]))
        if r.get("ok"):
            self._badge_textures()
            self._car_names()
        r["updates"] = self._view()
        return r

    def loader_update(self):   # the vicerpf_mods loader (serves Two-Car Garages and the full-detail car packs)
        r = self._job("loader", lambda p: T.loader_update(p))
        if isinstance(r, dict) and "error" in r:
            r = {"ok": False, "msg": r["error"]}
        log("loader update: %s" % r.get("msg"))
        r["updates"] = self._view()
        return r

    def loader_revert(self):
        r = T.loader_revert()
        log("loader undo: %s" % r["msg"])
        r["updates"] = self._view()
        return r

    def watch_remove(self, name):
        r = T.watch_remove(name)
        r["updates"] = self._view()
        return r

    def mods_read(self, keys=None):
        T.mods_mark(keys)
        return T.mods_view()

    def mods_hide(self, key, hide=True):
        T.mods_mark([key], hidden=bool(hide))
        return T.mods_view()

    def runners_read(self, keys=None):
        T.runners_mark(keys)
        return T.runners_view()

    def vise_fix(self):
        return T.vise_fix()

    def vodka_cars_status(self):
        return T.vodka_cars_status()

    def vodka_cars_restore(self):
        r = self._job("vodka_cars", lambda p: T.vodka_cars_restore(p))
        if isinstance(r, dict) and r.get("msg"):
            self._event("good" if r.get("ok") else "bad", r["msg"])
        return r

    def set_setting(self, key, value):
        if key == "startup":
            try:
                if value:
                    ok = make_shortcut(STARTUP_LNK, "--minimized")
                    return {"ok": ok, "msg": "Starts with Windows (in the taskbar)." if ok else "Couldn't make the startup shortcut."}
                if os.path.exists(STARTUP_LNK):
                    os.remove(STARTUP_LNK)
                return {"ok": True, "msg": "Won't start with Windows."}
            except Exception as e:
                return {"ok": False, "msg": str(e)}
        if key == "links":
            return link_handler_set(bool(value))
        if key == "sources":
            s = T.load_settings()["sources"]
            s.update({k: bool(v) for k, v in (value or {}).items() if k in T.SOURCES})
            T.save_setting("sources", s)
            return {"ok": True, "settings": T.public_settings()}
        if key in ("check_hours", "runner_hours"):
            try:
                value = min(168.0, max(0.25, float(value)))
            except (TypeError, ValueError):
                return {"ok": False, "msg": "That isn't a number of hours."}
        if key in T.SECRETS:   # tokens and keys: saved encrypted, never logged, never sent back to the page
            T.save_setting(key, value or "")
            return {"ok": True, "msg": "Saved." if value else "Removed.", "settings": T.public_settings()}
        if key not in ("guard", "check_on_open", "min_testers", "check_hours", "runner_hours", "self_update"):
            return {"ok": False, "msg": "unknown setting"}
        T.save_setting(key, value)
        return {"ok": True}

    # ---- Settings > Folders (also the first-run setup)
    def folders(self):
        return T.paths_view()

    def set_folder(self, key, value):
        r = T.set_path(key, value)
        log("folder %s: %s" % (key, "saved" if r["ok"] else "not saved"))
        return dict(r, folders=T.paths_view(), paths=self._paths(), launchers=L.launchers_view(), updates=self._view())

    def detect_folders(self):
        r = T.detect_apply()
        return dict(r, folders=T.paths_view(), paths=self._paths(), launchers=L.launchers_view(), updates=self._view())

    def browse_folder(self, key):
        """Windows' own folder (or file) picker, starting at what's set now."""
        f = next((x for x in T.paths_view()["fields"] if x["key"] == key), None)
        if not f:
            return {"ok": False, "msg": "Unknown folder setting."}
        start = f["used"] if os.path.isdir(f["used"] or "") else os.path.dirname(f["used"] or "") or os.path.expanduser("~")
        try:
            if f["kind"] == "file":
                got = webview.windows[0].create_file_dialog(webview.FileDialog.OPEN, directory=start,
                                                            file_types=("Programs (*.exe)", "All files (*.*)"))
            else:
                got = webview.windows[0].create_file_dialog(webview.FileDialog.FOLDER, directory=start)
        except Exception as e:
            return {"ok": False, "msg": T.short_err(e)}
        got = (got[0] if isinstance(got, (list, tuple)) else got) if got else None
        if not got:
            return {"ok": True, "cancelled": True}
        return self.set_folder(key, got)

    def open_folder_setting(self, key):
        f = next((x for x in T.paths_view()["fields"] if x["key"] == key), None)
        p = (f or {}).get("used") or ""
        p = os.path.dirname(p) if os.path.isfile(p) else p
        if p and os.path.isdir(p):
            os.startfile(p)
            return {"ok": True}
        return {"ok": False, "msg": "That folder doesn't exist."}

    # ---- the window (no Windows title bar: the page draws its own)
    def _hwnd(self):
        return int(str(webview.windows[0].native.Handle.ToInt64()))

    def _rect(self):
        r = _RECT()
        U32.GetWindowRect(self._hwnd(), ctypes.byref(r))
        return r

    def win_min(self):
        webview.windows[0].minimize()

    def win_close(self):
        webview.windows[0].destroy()

    def win_max(self):
        """Fill the monitor's work area (the taskbar stays visible), or go back to where it was."""
        h = self._hwnd()
        if getattr(self, "_restore", None):
            l, t, w, ht = self._restore
            self._restore = None
            U32.SetWindowPos(h, None, l, t, w, ht, SWP)
            return False
        r = self._rect()
        self._restore = (r.l, r.t, r.r - r.l, r.b - r.t)
        mi = _MONINFO()
        mi.size = ctypes.sizeof(_MONINFO)
        U32.GetMonitorInfoW(U32.MonitorFromWindow(h, 2), ctypes.byref(mi))
        w = mi.work
        U32.SetWindowPos(h, None, w.l, w.t, w.r - w.l, w.b - w.t, SWP)
        return True

    def win_rect(self):
        r = self._rect()
        return {"l": r.l, "t": r.t, "r": r.r, "b": r.b, "scale": U32.GetDpiForWindow(self._hwnd()) / 96.0}

    def win_move(self, l, t):
        U32.SetWindowPos(self._hwnd(), None, int(l), int(t), 0, 0, SWP | 0x0001)  # SWP_NOSIZE

    def win_set(self, l, t, w, h):
        """Resize from one of the page's edges (physical pixels), never smaller than the minimum."""
        self._restore = None
        sc = U32.GetDpiForWindow(self._hwnd()) / 96.0
        U32.SetWindowPos(self._hwnd(), None, int(l), int(t), max(int(w), int(MIN_W * sc)), max(int(h), int(MIN_H * sc)), SWP)

    # ---- opening things
    def open_url(self, url):
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            webbrowser.open(url)

    def open_path(self, which):
        p = self._paths().get(which)
        if p and os.path.exists(p):
            os.startfile(p)
            return {"ok": True}
        return {"ok": False, "msg": "Folder not found."}

    def launch_americas(self):
        exe = T.load_tracked()["paths"].get("americas_exe")
        if exe and os.path.exists(exe):
            subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=0x00000008)  # DETACHED_PROCESS
            return {"ok": True}
        return {"ok": False, "msg": "Americas Launcher not found."}

    # ---- the achievement guard
    def _auto_fix(self, when):
        if not T.load_settings().get("guard", True):
            return
        try:
            st = T.ach_status()
            if any(not b["ignored"] for b in st["bursts"]):
                r = T.ach_fix(auto=True)
                if r.get("fixed"):
                    self._event("good" if r["ok"] else "bad", "Achievement guard (%s): %s" % (when, r["msg"]))
            self._event("ach", "")
        except Exception as e:
            log(traceback.format_exc())
            self._event("bad", "Achievement guard: " + T.short_err(e))

    def _cars_check(self):
        """Warn once when a Vodka update drops car-pack support (checked by vodka.exe's size and time: cheap)."""
        try:
            a = T.vodka_cars_alert()
        except Exception as e:
            log("car support check: " + T.short_err(e))
            return
        if a:
            self._event("warn", a["msg"])
            self._event("cars", "")
            if not self._game:   # bring the window up, but never over the game
                try:
                    w = webview.windows[0]
                    w.restore(); w.show()
                except Exception:
                    pass

    def _guard_loop(self):
        self._game = T.game_running()
        if not self._game:
            self._auto_fix("when the app started")
            if T.carnames_pending():
                self._car_names()
        self._loaded.wait(120)   # the window first
        time.sleep(3)
        threading.Thread(target=self._compare, daemon=True).start()
        self._cars_check()
        n = 0
        while True:
            time.sleep(4)
            n += 1
            if n % 8 == 0:
                self._cars_check()
            try:
                now = T.game_running()
            except Exception:
                continue
            if now and not self._game:
                self._event("info", "Game started.")
            if self._game and not now:
                self._event("info", "Game closed.")
                time.sleep(5)  # let the mods finish writing
                self._auto_fix("after the game closed")
                if T.carnames_pending():   # car packs switched while it ran
                    self._car_names()
            self._game = now


# ---- gta6-mods.fr's "Install with 6Mods" button opens gta6mods:// (or sixmods://) links: Settings can point them at Orion.
# Only HKEY_CURRENT_USER\Software\Classes\<scheme> is written, and only a handler that points at this app is removed.
def _link_command():
    return '"%s" "%s" "%%1"' % (pythonw(), os.path.abspath(__file__))


def link_handler_state():
    """"on" (both schemes open Orion), "off" (none registered), or "other" (another program has them)."""
    found = []
    for s in T.SIXMODS_SCHEMES:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\%s\shell\open\command" % s) as k:
                found.append(winreg.QueryValueEx(k, "")[0])
        except OSError:
            found.append(None)
    mine = [os.path.normcase(os.path.abspath(__file__)) in os.path.normcase(c or "") for c in found]
    if all(mine):
        return "on"
    return "off" if not any(found) else "other" if not any(mine) else "partial"


def _del_tree(root, sub):
    try:
        with winreg.OpenKey(root, sub) as k:
            names = []
            i = 0
            while True:
                try:
                    names.append(winreg.EnumKey(k, i))
                except OSError:
                    break
                i += 1
        for n in names:
            _del_tree(root, sub + "\\" + n)
        winreg.DeleteKey(root, sub)
    except FileNotFoundError:
        pass


def link_handler_set(on):
    try:
        for s in T.SIXMODS_SCHEMES:
            base = r"Software\Classes\%s" % s
            if on:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as k:
                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:Orion (gta6-mods.fr Install with 6Mods)")
                    winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as k:
                    winreg.SetValueEx(k, "", 0, winreg.REG_SZ, _link_command())
            else:
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as k:
                        cmd = winreg.QueryValueEx(k, "")[0]
                except OSError:
                    continue
                if os.path.normcase(os.path.abspath(__file__)) in os.path.normcase(cmd or ""):
                    _del_tree(winreg.HKEY_CURRENT_USER, base)
    except OSError as e:
        return {"ok": False, "msg": "Couldn't change the link setting (%s)." % T.short_err(e), "links": link_handler_state()}
    st = link_handler_state()
    log("6Mods links: %s" % st)
    return {"ok": True, "links": st, "msg": "gta6-mods.fr's Install with 6Mods button now opens Orion." if on
            else "Install with 6Mods links no longer open Orion."}


def single_instance(quiet=False):
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\GTA6ModsApp")
    if ctypes.windll.kernel32.GetLastError() == 183:  # already open
        if not quiet:
            ctypes.windll.user32.MessageBoxW(None, "Orion is already open (check the taskbar).", "Orion", 0x40)
        sys.exit(0)


def main():
    link = next((a for a in sys.argv[1:] if T.is_sixmods_link(a)), None)
    if link:  # opened by gta6-mods.fr's Install with 6Mods button: the open app (or this one) picks it up
        T.link_drop(link)
    if "--make-shortcut" in sys.argv:  # used by the setup to put a shortcut on the desktop (works while the app is open)
        desk = os.path.join(os.environ["USERPROFILE"], "Desktop", "Orion.lnk")
        print("ok" if make_shortcut(desk, "") else "failed")
        return
    if "--check" in sys.argv:   # self_update.py tries a new version this way before it goes in: everything loads, nothing opens
        L.one_loader = lambda *a: False   # (nothing is written into a launcher's folder either)
        Api().load()
        print("Orion %s starts" % T.VERSION)
        return
    single_instance(quiet=bool(link))
    api = Api()
    webview.create_window("Orion", url=os.path.join(HERE, "index.html"), js_api=api, width=1180, height=840,
                          min_size=(MIN_W, MIN_H), background_color="#121419", minimized="--minimized" in sys.argv,
                          frameless=True, easy_drag=False)
    threading.Thread(target=api._guard_loop, daemon=True).start()
    log("app started")
    # the window caches its page: after an Orion update it could keep showing the old one, so start with a fresh page cache
    for sub in ("Cache", "Code Cache"):
        shutil.rmtree(os.path.join(T.STATE, "webview", "EBWebView", "Default", sub), ignore_errors=True)
    webview.start(private_mode=False, storage_path=os.path.join(T.STATE, "webview"))
    SU.closed()   # the person closed the window (an end without this, right after an update, brings the version before back)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log(traceback.format_exc())
        raise
