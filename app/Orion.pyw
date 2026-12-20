"""Orion: a small window over gta6tools.py (mod manager, updates, new mods, runner news, achievement guard).

Start it with the desktop shortcut (or: pyw Orion.pyw). --minimized starts it in the taskbar.
While it's open, the achievement guard undoes online mass unlocks whenever the game closes.
"""
import ctypes
import datetime as dt
import os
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

import gta6tools as T  # noqa: E402
import webview  # noqa: E402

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

    # ---- plumbing
    def _event(self, kind, msg):
        log("%s: %s" % (kind, msg))
        with self._lock:
            self._events.append({"kind": kind, "msg": msg, "time": T.now_iso()})

    def _job(self, name, fn):
        with self._lock:
            if name in self._busy:
                return {"error": "Already running."}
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
        with self._lock:
            ev, self._events = self._events, []
            out = {"events": ev, "progress": dict(self._progress), "busy": sorted(self._busy),
                   "game": bool(self._game), "rate": dict(T.RATE)}
        links = T.links_take()   # "Install with 6Mods" on gta6-mods.fr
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
        return {"mods": p.get("larp_mods"), "runner": p.get("runner"), "game": p.get("game"),
                "tools": T.DATA, "backups": T.ACH_BACKUPS, "achievements": p.get("achievements_dir"),
                "downloads": T.downloads_dir(), "mod_backups": T.expand("{mod_backups}", p), "americas": p.get("americas_exe")}

    # ---- data
    def load(self):
        log("window loaded")
        return {"updates": T.manager_view(), "mods": T.mods_view(), "runners": T.runners_view(), "catalog": T.catalog_view(),
                "ach": T.ach_status(), "settings": T.public_settings(), "startup": os.path.exists(STARTUP_LNK),
                "folders": T.paths_view(), "links": link_handler_state(), "version": T.VERSION,
                "cars": T.vodka_cars_status(),
                "paths": self._paths()}

    def refresh_updates(self):
        return self._job("updates", T.check_updates)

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
            r["updates"] = self._job("updates", T.check_updates)
        return r

    def manager(self):
        return T.manager_view()

    def mod_set(self, name, on):
        with self._lock:
            if "updates" in self._busy:
                return {"ok": False, "msg": "Wait for the update check to finish."}
        r = T.mod_set(name, bool(on))
        log("mod %s %s: %s" % (name, "on" if on else "off", r["msg"]))
        r["updates"] = T.manager_view()
        return r

    def open_folder(self, name):
        for row in T.manager_view()["rows"]:
            if row["name"] == name and row.get("folder") and os.path.isdir(row["folder"]):
                os.startfile(row["folder"])
                return {"ok": True}
        return {"ok": False, "msg": "No folder for that one on this PC."}

    # ---- installer
    def downloads(self):
        return T.downloads_list()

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
        return r if "error" not in r else {"ok": False, "msg": r["error"]}

    def install_link(self, url):
        """A gta6mods:// link from the site's Install with 6Mods button: fetch the file, then the usual check."""
        def job(p):
            got = T.sixmods_fetch(url, p)
            plan = T.install_inspect(got["path"], got["source"], progress=p)
            if got.get("name") and plan.get("ok") and plan.get("action") == "install":
                plan["name"] = got["name"]
            return plan
        r = self._job("install", job)
        log("6mods link %s: %s" % (T.redact_link(url), r.get("name") or r.get("msg") or r.get("error")))
        return r if "error" not in r else {"ok": False, "msg": r["error"]}

    def download_latest(self, name=None, link=None):
        r = self._job("install", lambda p: T.download_latest(name, link, p))
        if "error" in r:
            return {"ok": False, "msg": r["error"]}
        log("download %s: %s" % (name or link, r.get("downloaded") or r.get("msg")))
        return r

    def install_apply(self, sid, name=None, force=False):
        with self._lock:
            if "updates" in self._busy:
                return {"ok": False, "msg": "Wait for the update check to finish."}
        r = self._job("install", lambda p: T.install_apply(sid, name, bool(force)))
        if "error" in r:
            r = {"ok": False, "msg": r["error"]}
        log("install %s: %s" % (sid, r["msg"]))
        if r.get("ok") and r.get("name"):
            try:  # its newest release, looked up now: the row shows up to date (or not) straight away
                T.refresh_one(r["name"])
            except Exception:
                log(traceback.format_exc())
        r["updates"] = T.manager_view()
        return r

    def mod_uninstall(self, name):
        r = T.mod_uninstall(name)
        log("uninstall %s: %s" % (name, r["msg"]))
        r["updates"] = T.manager_view()
        return r

    def watch_remove(self, name):
        r = T.watch_remove(name)
        r["updates"] = T.manager_view()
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
        if key not in ("guard", "check_on_open", "min_testers", "check_hours", "runner_hours"):
            return {"ok": False, "msg": "unknown setting"}
        T.save_setting(key, value)
        return {"ok": True}

    # ---- Settings > Folders (also the first-run setup)
    def folders(self):
        return T.paths_view()

    def set_folder(self, key, value):
        r = T.set_path(key, value)
        log("folder %s: %s" % (key, "saved" if r["ok"] else "not saved"))
        return dict(r, folders=T.paths_view(), paths=self._paths())

    def detect_folders(self):
        r = T.detect_apply()
        return dict(r, folders=T.paths_view(), paths=self._paths())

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
        time.sleep(3)   # the window first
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
    single_instance(quiet=bool(link))
    api = Api()
    webview.create_window("Orion", url=os.path.join(HERE, "index.html"), js_api=api, width=1180, height=840,
                          min_size=(MIN_W, MIN_H), background_color="#121419", minimized="--minimized" in sys.argv,
                          frameless=True, easy_drag=False)
    threading.Thread(target=api._guard_loop, daemon=True).start()
    log("app started")
    webview.start(private_mode=False, storage_path=os.path.join(T.STATE, "webview"))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log(traceback.format_exc())
        raise
