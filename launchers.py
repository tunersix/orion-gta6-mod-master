"""Orion: more than one launcher (runner) side by side.

The runner set in Settings > Folders is the MAIN one: mods are installed and updated there, as always (gta6tools.py).
Every other launcher found on this PC (KINDS) gets its own view: which of the main launcher's mods it has, which are on,
and which differ from the main copy. Its switches only ever touch ITS files:
  on      its copy of the mod is in its folders
  off     its copy sits in <Backups folder>\\launchers\\<id>\\off\\<mod>, listed in state\\launchers\\<id>\\off\\<mod>.json
  absent  it has no copy: switching the mod on copies the main launcher's
Settings files a launcher already has (.ini, .json...) are never overwritten by a copy, and files a copy replaces are kept
in <Backups folder>\\launchers\\<id>\\replaced.
"""
import datetime as dt
import filecmp
import os
import re
import shutil

import gta6tools as T

# home: the launcher's own folder. maps: where a mod path of the main launcher ({runner}\..., {larp_mods}\...) belongs here
# (the longest match wins; a path with no match doesn't exist for this launcher).
# park: what is renamed to switch every mod of it off at once (off name, on name), inside home.
KINDS = {
    "vodka": {"name": "Vodka", "exe": "vodka.exe"},
    "vodka-continued": {"name": "Vodka Continued", "exe": "vodka-continued.exe"},
    "tequila": {
        "name": "Tequila", "exe": "tequila.exe", "mods": "mods", "plugins": "plugins", "vise": "",
        "maps": {r"{runner}\mods\vise-loader.dll": r"xinput1_4.dll", r"{larp_mods}": r"mods", r"{runner}": r""},
        "park": [("mods.off", "mods"), ("vise_core.dll.off", "vise_core.dll"), ("xinput1_4.dll.off", "xinput1_4.dll")],
        "cache": True},
    "darner": {
        "name": "Darner", "exe": "darner.exe", "mods": "mods", "plugins": r"native\plugins", "vise": "native",
        "maps": {r"{runner}\mods\vise-loader.dll": r"native\xinput1_4.dll", r"{larp_mods}": r"mods", r"{runner}\mods": r"mods",
                 r"{runner}\mods\stream": r"native\mods\stream", r"{runner}\mods\mtx-radio": r"native\mods\mtx-radio",
                 r"{runner}\mods\bluetooth-plus": r"native\mods\bluetooth-plus", r"{runner}": r"native"},
        "park": [("mods.off", "mods"), (r"native\xinput1_4.dll.off", r"native\xinput1_4.dll")]},
}
CODE = (".asi", ".dll", ".luau", ".lua")
SETTINGS = (".ini", ".json", ".cfg", ".toml")          # a launcher keeps its own
DOCS = re.compile(r"(?i)(^|\\)(licenses?|docs)\\|(^|\\)(readme|licen[cs]e|changelog|notice|credits)[^\\]*$|\.(md|url|pdf)$")
SKIP = (".log", ".old", ".off", ".previous", ".part", ".tmp")
DIR = os.path.join(T.STATE, "launchers")
_cmp = {}
SIGN_MODS = getattr(T, "SIGN_MODS", ())                # mods of which only one may be on
_car_kind = getattr(T, "_car_kind", lambda m: (m.get("installer") or {}).get("kind") == "car-pack")


def _is_setting(rel):
    r = rel.lower()
    return r.endswith(SETTINGS) and "\\locales\\" not in "\\" + r


def _same(a, b):
    """Same content? Remembered by size and time, so the list stays quick. Files over 50 MB: size and time only."""
    sa, sb = os.stat(a), os.stat(b)
    if sa.st_size != sb.st_size:
        return False
    k = (a, sa.st_mtime_ns, b, sb.st_mtime_ns)
    if k not in _cmp:
        _cmp[k] = filecmp.cmp(a, b, shallow=sa.st_size > 50_000_000)
    return _cmp[k]


class Launcher:
    """A launcher beside the main one."""

    def __init__(self, lid, home, data, lists=None):
        self.id, self.home, self.kind = lid, os.path.normpath(home), KINDS[lid]
        self.name, self.data, self.main = self.kind["name"], data, data["paths"]
        self.main_name = main_name(self.main)
        self.dir = os.path.join(DIR, lid)
        self.presets = os.path.join(self.dir, "presets.json")
        self.store = os.path.join(T.expand("{mod_backups}", self.main), "launchers", lid)
        self.maps = sorted(self.kind["maps"].items(), key=lambda x: -len(x[0]))
        self.lists = {} if lists is None else lists   # each mod's file list, read once for all launchers
        self.away = [(off, on) for off, on in self.kind.get("park", []) if self._parked(off, on)]
        self.parked = bool(self.away)
        # the engine's own functions (version readers, cache reset) work on this launcher through these paths
        self.paths = dict(self.main, runner=self.path(self.kind["vise"]), larp_mods=self.path(self.kind["mods"]))

    def _parked(self, off, on):
        a, b = os.path.join(self.home, off), os.path.join(self.home, on)
        if not os.path.exists(a):
            return False
        return not os.path.exists(b) or (os.path.isdir(b) and not os.listdir(b))

    def path(self, rel):
        """A path inside this launcher, wherever it is right now (its mods folder is renamed while everything is off)."""
        low = rel.lower()
        for off, on in self.away:
            if low == on.lower() or low.startswith(on.lower() + "\\"):
                rel = off + rel[len(on):]
                break
        return self.home + "\\" + rel if rel else self.home

    def rel(self, tmpl):
        """Where a main-launcher path belongs here, relative to home; None when this launcher has no such place."""
        t = os.path.normpath(tmpl.replace("/", "\\"))
        for a, b in self.maps:
            if t.lower() == a.lower():
                return b
            if t.lower().startswith(a.lower() + "\\"):
                return (b + "\\" if b else "") + t[len(a) + 1:]
        return None

    def version(self):
        v = (T.load_json(os.path.join(self.home, self.id + ".json"), {}) or {})
        v = v.get("Tag") or v.get("version") if isinstance(v, dict) else None
        if not v:
            try:
                v = T.file_version(os.path.join(self.home, self.kind["exe"]))
            except Exception:
                v = None
        return str(v or "").lstrip("v")

    # ---- which files make up a mod
    def files(self, m):
        """[(relative path here, the main launcher's file or None, is it one the mod can't do without)]"""
        t = m.get("toggle") or {}
        out = []
        if "files" in t:
            for f in t["files"]:
                r = self.rel(f)
                if r is None:
                    return []
                src = T.expand(f, self.main)
                src = src if os.path.exists(src) else src + T.OFF if os.path.exists(src + T.OFF) else None
                if src and os.path.basename(r).lower() != os.path.basename(f).lower():
                    src = None   # started by a file of another name here: not the same file, so never compared or copied
                out.append((r, src, True))
            return out
        if t.get("store"):
            if t.get("whole"):
                return []
            if m["name"] not in self.lists:
                store, dest = T.expand(t["store"], self.main), T.expand(t["dest"], self.main)
                man = T.load_json(T._manifest_path(m["name"]), None)
                top, rels = (dest, man["files"]) if man else (store, T._store_files(store) if os.path.isdir(store) else [])
                code = any(r.lower().endswith(CODE) for r in rels)
                rels = [r.replace("/", "\\") for r in rels]
                self.lists[m["name"]] = [(f, top + "\\" + f if not man or os.path.exists(top + "\\" + f) else None,
                                          f.lower().endswith(CODE) if code else not (DOCS.search(f) or _is_setting(f))) for f in rels]
            roots = {}   # where each top folder of the mod belongs here (the maps only look at the first two parts of a path)
            for f, src, need in self.lists[m["name"]]:
                k = "\\".join(f.split("\\")[:3])
                if k not in roots:
                    roots[k] = self.rel(t["dest"] + "\\" + k)
                if roots[k] is None:
                    return []
                out.append((roots[k] + f[len(k):], src, need))
            return out
        p = (m.get("installed") or {}).get("path") or ""
        if not m.get("app") and p.lower().endswith(CODE):   # no switch (a plugin loader): it can still be compared and copied
            r = self.rel(p)
            src = T.expand(p, self.main)
            if r:
                out.append((r, src if os.path.exists(src) else None, True))
        return out

    def _owned(self, but):
        """Main files that belong to other mods (their lists), so a shared folder isn't copied with them."""
        own = set()
        for x in self.data["mods"]:
            t = x.get("toggle") or {}
            if x["name"] != but and t.get("store") and not t.get("whole"):
                man = T.load_json(T._manifest_path(x["name"]), None)
                own.update(T._norm(os.path.join(T.expand(t["dest"], self.main), f)) for f in (man or {}).get("files", []))
        return own

    def extras(self, m):
        """What a renamed-to-.off mod needs beside its files: the .ini and folder of the same name, and its "with" folders."""
        t = m.get("toggle") or {}
        tops = [os.path.splitext(f)[0] for f in t.get("files", [])]
        out, own = [], None
        for top in tops + [w for w in m.get("with", [])]:
            r = self.rel(top)
            if r is None:
                continue
            src = T.expand(top, self.main)
            if os.path.isfile(src + ".ini"):
                out.append((r + ".ini", src + ".ini"))
            if os.path.isdir(src):
                own = self._owned(m["name"]) if own is None else own
                for d, _, fs in os.walk(src):
                    for f in fs:
                        p = os.path.join(d, f)
                        if not f.lower().endswith(SKIP) and T._norm(p) not in own:
                            out.append((os.path.join(r, os.path.relpath(p, src)), p))
        return out

    # ---- what state a mod is in here
    def _man(self, m):
        return os.path.join(self.dir, "off", T._slug(m["name"]) + ".json")

    def _off_dir(self, m):
        return os.path.join(self.store, "off", T._slug(m["name"]))

    def state(self, m, files=None):
        """'on', 'off', 'mixed', 'absent', or None when this launcher has no place for it."""
        files = self.files(m) if files is None else files
        man = T.load_json(self._man(m), None)
        need = [r for r, _, n in files if n]
        here = any(os.path.exists(self.path(r)) for r in need)
        if man:
            kept = all(os.path.exists(os.path.join(self._off_dir(m), r)) for r in man["files"])
            return "off" if kept and not here else "mixed"
        if not need:
            return None
        return "on" if here else "absent"

    def differs(self, m, files=None, state=None):
        """True when this launcher's copy isn't the main launcher's (settings and read-mes don't count)."""
        files = self.files(m) if files is None else files
        state = state or self.state(m, files)
        if state not in ("on", "off"):
            return False
        for r, src, need in files:
            if not src or _is_setting(r) or DOCS.search(r):
                continue
            p = os.path.join(self._off_dir(m), r) if state == "off" else self.path(r)
            try:
                if not os.path.exists(p) or not _same(src, p):
                    return True
            except OSError:
                return True
        return False

    def works(self, m):
        """Can this launcher use the mod at all? ("only": ["vodka"] on a mod in tracked.json: made for that launcher)"""
        return not m.get("only") or self.id in m["only"]

    def count(self):
        """How many mods are on (for the switch, while another launcher is shown)."""
        return sum(self.state(m) == "on" for m in self.data["mods"] if self._listed(m) and not self._cars(m))

    def _listed(self, m):
        return not m.get("app") and m["installed"].get("type", "none") != "none"

    def _cars(self, m):
        return bool(_car_kind(m)) or (m.get("installer") or {}).get("kind") == "vcs-set"

    def rows(self, main_rows):
        """This launcher's list, from the main one's rows (update checks are shared: a mod's newest release is the same)."""
        by, out, cars = {m["name"]: m for m in self.data["mods"]}, [], 0
        for row in main_rows:
            m = by.get(row["name"])
            if not m or row["watch_only"] or not self._listed(m):
                continue
            if self._cars(m):
                cars += 1
                continue
            files = self.files(m)
            st = self.state(m, files)
            if st is None:
                continue
            r = dict(row, state=st, group=st if st in ("on", "off", "absent") else "on", car_pack=False, loader=False,
                     can_revert=False, can_uninstall=False, only=False, can_copy=False)
            ok = self.works(m)
            r["can_toggle"] = ok and not self.parked and bool(m.get("toggle")) and st in ("on", "off", "absent")
            diff = self.differs(m, files, st)
            r["installed"], r["note"] = self._label(m, st, diff)
            main = [os.path.join(self._off_dir(m), x) if st == "off" else self.path(x) for x, _, n in files if n]
            main = next((p for p in main if os.path.exists(p)), None)
            r["changed"], r["folder"] = (T._mtime_iso(main), os.path.dirname(main)) if main else (None, None)
            if not ok and st == "absent":
                r.update(only=True, status="not for %s" % self.name, cls="watch", state=None, can_install=False,
                         note=m.get("only_note") or "It doesn't work in %s, so it stays out." % self.name)
            elif st == "absent":
                r.update(status="not in %s" % self.name, cls="watch",
                         can_toggle=r["can_toggle"] and any(s for _, s, n in files if n))
            elif st == "mixed":
                r.update(status="half on, half off", cls="bad")
            elif diff:
                r.update(status="differs from %s's" % self.main_name, cls="up", can_copy=not self.parked)
            out.append(r)
        note = "%d car pack%s: managed in %s only." % (cars, "" if cars == 1 else "s", self.main_name) if cars else ""
        return out, note

    def _label(self, m, st, diff):
        """What's installed here, in words, and a note."""
        if st == "absent":
            return "not here", ""
        rec = (T.load_json(os.path.join(self.dir, "copies.json"), {}) or {}).get(m["name"]) or {}
        if st == "off":
            v = (T.load_json(self._man(m), {}) or {}).get("version") or rec.get("version")
            return "%s (off)" % (v or "off"), ""
        spec = dict(m["installed"])
        for k in ("path", "bundle", "mods_json", "loader"):
            if spec.get(k):
                r = self.rel(spec[k])
                spec[k] = self.path(r) if r is not None else ""
        if spec.get("type") == "file_exists" and diff:   # its version is only known for the main copy
            return rec.get("version") or "another version", ""
        try:
            v, label, note = T.installed_version(spec, self.paths)
        except Exception as e:
            return "?", T.short_err(e)
        return label, note if v and spec.get("type") != "vise" else ""   # (the car-hook fix is the main launcher's own)

    # ---- changing things (the game must be closed; what was moved goes back if a step fails)
    def _ready(self):
        if T.game_running():
            return "Close the game first: mods are picked up when it starts."
        if self.parked:
            return "All of %s's mods are switched off. Put them back first." % self.name
        return ""

    def set(self, name, on):
        """Switch one mod on or off in this launcher only."""
        m = next((x for x in self.data["mods"] if x["name"] == name), None)
        no = self._ready()
        if no:
            return {"ok": False, "msg": no}
        files = self.files(m) if m else []
        st = self.state(m, files) if m else None
        if not m or not m.get("toggle") or st is None or not (self.works(m) or st in ("on", "off")):
            return {"ok": False, "msg": "%s can't be switched in %s." % (name, self.name)}
        want = "on" if on else "off"
        if st == want or (st == "absent" and not on):
            return {"ok": True, "msg": "%s is already %s in %s." % (name, want, self.name)}
        if st == "mixed":
            return {"ok": False, "msg": "Nothing changed: %s's files in %s are half on, half off." % (name, self.name)}
        if on and name in SIGN_MODS:   # both rewrite the same city signs: one at a time
            rival = next((x["name"] for x in self.data["mods"] if x["name"] in SIGN_MODS and x["name"] != name
                          and self.state(x) in ("on", "mixed")), None)
            if rival:
                return {"ok": False, "msg": "Nothing changed: %s changes the same signs. Switch it off in %s first." % (rival, self.name)}
        if st == "absent":
            return self.copy(name)
        fp0 = T.read_patch_fingerprint(self.paths)[0]
        off_dir, mp = self._off_dir(m), self._man(m)
        try:
            if on:
                rels = T.load_json(mp, {})["files"]
                pairs = [(os.path.join(off_dir, r), self.path(r)) for r in rels]
            else:
                rels = [r for r, _, _ in files if os.path.exists(self.path(r))]
                pairs = [(self.path(r), os.path.join(off_dir, r)) for r in rels]
            clash = next((b for _, b in pairs if os.path.exists(b)), None)
            if clash:
                return {"ok": False, "msg": "Nothing changed: %s is already there." % clash}
            if not on:
                T_makedirs(os.path.dirname(mp))
                T.save_json(mp, {"files": rels, "version": self._label(m, "on", self.differs(m, files, "on"))[0], "when": T.now_iso()})
            _move_all(pairs)
        except Exception as e:
            if not on and os.path.exists(mp) and all(os.path.exists(self.path(r)) for r in rels):
                os.remove(mp)   # everything went back
                T._prune(self.store, [os.path.join("off", T._slug(name), r) for r in rels])
            return {"ok": False, "msg": "Nothing changed (%s)." % T.short_err(e)}
        if on:
            os.remove(mp)
            T._prune(self.store, [os.path.relpath(a, self.store) for a, _ in pairs])
        T._history("%s: %s %s (%d files)" % (self.name, name, want, len(pairs)))
        return {"ok": True, "msg": "%s is %s in %s.%s It takes effect next time the game starts.%s" % (
            name, want, self.name, " %s is unchanged." % self.main_name, self._cache(fp0, "%s %s" % (name, want)))}

    def copy(self, name):
        """Bring the main launcher's copy of a mod over (new here, or newer). Settings already here stay."""
        m = next((x for x in self.data["mods"] if x["name"] == name), None)
        no = self._ready()
        if no:
            return {"ok": False, "msg": no}
        files = self.files(m) if m else []
        st = self.state(m, files) if m else None
        if st not in ("on", "off", "absent") or not self.works(m) or not any(s for _, s, n in files if n):
            return {"ok": False, "msg": "%s can't be copied to %s." % (name, self.name)}
        if any(n and not s for _, s, n in files):
            return {"ok": False, "msg": "Nothing changed: some of %s's files are missing in %s." % (name, self.main_name)}
        todo = [(r, s) for r, s, _ in files if s and not r.lower().endswith(SKIP)] + (self.extras(m) if st != "off" else [])
        fp0 = T.read_patch_fingerprint(self.paths)[0]
        copies = os.path.join(self.dir, "copies.json")
        rec = T.load_json(copies, {}) or {}
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        back = os.path.join(self.store, "replaced", "%s-%s" % (T._slug(name), stamp))
        place = (lambda r: os.path.join(self._off_dir(m), r)) if st == "off" else self.path
        made, kept, put = [], [], 0
        try:
            now = {r.lower() for r, _ in todo}
            for r in (rec.get(name) or {}).get("files", []):   # came with an earlier copy, no longer part of the mod
                p = place(r)
                if r.lower() not in now and os.path.isfile(p) and not _is_setting(r):
                    kept.append((p, os.path.join(back, r)))
                    _move(*kept[-1])
            for r, src in todo:
                dst = place(r)
                if os.path.exists(dst):
                    if _is_setting(r) or _same(src, dst):
                        continue
                    kept.append((dst, os.path.join(back, r)))
                    _move(*kept[-1])
                T_makedirs(os.path.dirname(dst))
                made.append(dst)
                shutil.copy2(src, dst + ".part")
                os.replace(dst + ".part", dst)
                put += 1
        except Exception as e:
            for p in made:
                for x in (p + ".part", p):
                    if os.path.exists(x):
                        os.remove(x)
            for p, b in reversed(kept):
                if os.path.exists(b):
                    _move(b, p)
            return {"ok": False, "msg": "Nothing changed (%s)." % T.short_err(e)}
        v = T.installed_version(m["installed"], self.main)[0] or (m["installed"] or {}).get("version")
        rec[name] = {"version": v, "files": [r for r, _ in todo], "when": T.now_iso()}
        T_makedirs(self.dir)
        T.save_json(copies, rec)
        if st == "off":
            man = T.load_json(self._man(m), {})
            man.update(files=sorted(set([r for r in man["files"] if os.path.exists(place(r))] + [r for r, _ in todo])), version=v)
            T.save_json(self._man(m), man)
        T._history("%s: %s copied from %s (%d files%s)" % (self.name, name, self.main_name, put, ", old ones in " + back if kept else ""))
        return {"ok": True, "msg": "%s %s in %s%s.%s" % (
            name, "is now" if st == "absent" else "now matches %s's copy" % self.main_name, self.name,
            " (still off)" if st == "off" else "", self._cache(fp0, name + " copied")), "files": put}

    def copy_all(self):
        """Every mod whose copy here differs from the main one."""
        no = self._ready()
        if no:
            return {"ok": False, "msg": no}
        done, bad = [], []
        for m in self.data["mods"]:
            if _car_kind(m) or m.get("app") or not self.works(m):
                continue
            files = self.files(m)
            if files and self.differs(m, files):
                r = self.copy(m["name"])
                (done if r["ok"] else bad).append(m["name"] if r["ok"] else "%s (%s)" % (m["name"], r["msg"]))
        msg = "Copied %d mod%s to %s: %s." % (len(done), "" if len(done) == 1 else "s", self.name, ", ".join(done)) if done \
            else "%s already matches %s." % (self.name, self.main_name)
        return {"ok": not bad, "msg": msg + (" Not copied: " + "; ".join(bad) if bad else "")}

    def set_all(self, on):
        """Switch every mod of this launcher off at once (its mods folder is renamed), or put them back."""
        if T.game_running():
            return {"ok": False, "msg": "Close the game first: mods are picked up when it starts."}
        done = []
        try:
            for off, there in self.kind.get("park", []):
                a, b = (off, there) if on else (there, off)
                a, b = os.path.join(self.home, a), os.path.join(self.home, b)
                if not os.path.exists(a):
                    continue
                if os.path.isdir(b) and not os.listdir(b):
                    os.rmdir(b)
                if os.path.exists(b):
                    raise OSError("%s is already there" % b)
                os.rename(a, b)
                done.append((a, b))
        except OSError as e:
            for a, b in reversed(done):
                os.rename(b, a)
            return {"ok": False, "msg": "Nothing changed (%s)." % T.short_err(e)}
        if not on:
            T_makedirs(os.path.join(self.home, self.kind["mods"]))
        T._history("%s: all mods %s" % (self.name, "put back" if on else "off"))
        return {"ok": True, "msg": "%s's mods are %s." % (self.name, "back on" if on else "all off (nothing was deleted)")}

    def switchable(self):
        """{mod: on?} for the presets."""
        out = {}
        for m in self.data["mods"]:
            if m.get("toggle") and not _car_kind(m) and not m["toggle"].get("whole") and self.works(m):
                s = self.state(m)
                if s in ("on", "off", "absent"):
                    out[m["name"]] = s == "on"
        return out

    def off_files(self):
        """Relative paths of everything switched off here (a copy script must not bring them back)."""
        out, d = set(), os.path.join(self.dir, "off")
        for n in os.listdir(d) if os.path.isdir(d) else []:
            out.update(r.lower() for r in (T.load_json(os.path.join(d, n), None) or {}).get("files", []))
        return out

    def _cache(self, fp0, why):
        """Logo and sign mods change what the game's file cache may hold: a launcher with that cache starts it afresh."""
        if not self.kind.get("cache") or T.read_patch_fingerprint(self.paths)[0] == fp0:
            return ""
        return T.dstorage_sync(self.paths, why="%s: %s" % (self.name, why)).replace("Vodka's", self.name + "'s")

    def info(self, on):
        return {"id": self.id, "name": self.name, "main": False, "version": self.version(), "folder": self.home, "parked": self.parked,
                "running": running() == self.id, "on": on, "can_park": bool(self.kind.get("park"))}


def T_makedirs(p):
    os.makedirs(p, exist_ok=True)


def _move(a, b):
    T_makedirs(os.path.dirname(b))
    shutil.move(a, b)


def _move_all(pairs):
    done = []
    try:
        for a, b in pairs:
            _move(a, b)
            done.append((a, b))
    except Exception:
        for a, b in reversed(done):
            _move(b, a)
        raise


# ---------------------------------------------------------------- which launchers there are
def main_id(paths):
    run = paths.get("runner") or ""
    return next((k for k, v in KINDS.items() if run and os.path.exists(os.path.join(run, v["exe"]))), "vodka")


def main_name(paths):
    return KINDS[main_id(paths)]["name"]


def running():
    """The id of the launcher whose game is running, or ""."""
    names = T.process_names() or set()
    return next((k for k, v in KINDS.items() if v["exe"] in names), "")


def find(paths):
    """{id: folder} of the launchers beside the main one: the folder saved in Settings, else where it's usually found."""
    out, mine = {}, main_id(paths)
    near = []
    for p in (paths.get("runner"), os.path.dirname(paths.get("americas_exe") or ""), paths.get("game"), paths.get("larp_mods")):
        for _ in range(6):   # this folder and up to five above it, and a runners folder in any of them
            if p and p not in near:
                near += [p, os.path.join(p, "runners")]
            p = os.path.dirname(p) if p and os.path.dirname(p) != p else None
    local = os.environ.get("LOCALAPPDATA") or ""
    for k, v in KINDS.items():
        if k == mine or "maps" not in v:
            continue
        cands = [paths.get(k)] if paths.get(k) else \
            [paths.get("game")] + [os.path.join(n, k) for n in near] + ([os.path.join(local, k + "-n"), os.path.join(local, k)] if local else [])
        home = next((c for c in cands if c and os.path.isfile(os.path.join(c, v["exe"]))), None)
        if home:
            out[k] = home
    return out


def get(lid, data=None):
    """The launcher with this id, or None for the main one (or one that isn't there any more)."""
    data = data or T.load_tracked()
    home = find(data["paths"]).get(lid)
    return Launcher(lid, home, data) if home else None


def current(data=None):
    return get(T.load_settings().get("launcher") or "", data)


def use(lid):
    data = T.load_tracked()
    if lid != main_id(data["paths"]) and lid not in find(data["paths"]):
        return {"ok": False, "msg": "That launcher isn't on this PC any more."}
    T.save_setting("launcher", lid)
    return {"ok": True, "msg": ""}


def warm():
    """Compare the other launchers' files once in the background, so the first switch to them is quick."""
    data, lists = T.load_tracked(), {}
    for k, h in find(data["paths"]).items():
        o = Launcher(k, h, data, lists)
        for m in data["mods"]:
            if o._listed(m) and not o._cars(m):
                o.differs(m)


def view():
    """The window's list for the launcher being shown: the main one's as ever, or another launcher's own."""
    v = T.manager_view()
    data = T.load_tracked()
    paths, mine = data["paths"], main_id(data["paths"])
    lists = {}
    others = [Launcher(k, h, data, lists) for k, h in find(paths).items()]
    want = T.load_settings().get("launcher") or mine
    ver = ""
    try:
        ver = T.file_version(os.path.join(paths.get("runner") or "", KINDS[mine]["exe"])) or ""
        ver = ver or T.installed_version({"type": "regex_file", "path": r"{runner_source}\apps\larp\Cargo.toml",
                                          "regex": r'(?m)^version\s*=\s*"([^"]+)"'}, paths)[0] or ""
    except Exception:
        pass
    infos = [{"id": mine, "name": KINDS[mine]["name"], "main": True, "version": ver, "folder": paths.get("runner") or "",
              "running": running() == mine, "parked": False, "can_park": False, "on": sum(r["group"] == "on" for r in v["rows"])}]
    shown = mine
    for o in others:
        if o.id != want:
            infos.append(o.info(o.count()))
        else:
            rows, note = o.rows(v["rows"])
            infos.append(o.info(sum(r["state"] == "on" for r in rows)))
            shown = o.id
            mode = {r["name"]: r["state"] == "on" for r in rows if r["can_toggle"]}
            mine_v = dict(v, rows=rows, cars={}, hidden_note=note, presets=T.presets_view(mode, o))
    if shown != mine:
        v = mine_v
    v.update(launchers=infos, launcher=shown, main_name=KINDS[mine]["name"])
    v.setdefault("hidden_note", "")
    return v
