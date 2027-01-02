"""Orion: more than one launcher (runner) side by side.

One of them is the MAIN one: mods are installed and updated there (gta6tools.py, which also lists the launchers it knows:
LAUNCHERS). make_main() makes another one the main one. Every other launcher found on this PC gets its own view: which of
the main launcher's mods it has, which are on, and which differ from the main copy. Its switches only ever touch ITS files:
  on      its copy of the mod is in its folders
  off     its copy sits in <Backups folder>\\launchers\\<id>\\off\\<mod>, listed in state\\launchers\\<id>\\off\\<mod>.json
  absent  it has no copy: switching the mod on copies the main launcher's
Settings files a launcher already has (.ini, .json...) are never overwritten by a copy, and files a copy replaces are kept
in <Backups folder>\\launchers\\<id>\\replaced.
"""
import datetime as dt
import hashlib
import os
import re
import shutil
import threading
import time

import cnf_launcher as CNF
import gta6tools as T

CODE = (".asi", ".dll", ".luau", ".lua")
SETTINGS = (".ini", ".json", ".cfg", ".toml")          # a launcher keeps its own
DOCS = re.compile(r"(?i)(^|\\)(licenses?|docs)\\|(^|\\)(readme|licen[cs]e|changelog|notice|credits)[^\\]*$|\.(md|url|pdf)$")
SKIP = (".log", ".old", ".off", ".previous", ".part", ".tmp")
DIR = os.path.join(T.STATE, "launchers")
_cmp, _new, _cmp_lock, _wait = {}, set(), threading.Lock(), threading.local()
_one = {}   # pairs of names that lead to one file: {(a, b): sizes and times as their folders list them}
WAIT = 2   # seconds the list waits for files that were never compared; warm() does the rest
SEEN_SAME = os.path.join(DIR, "compared.json")
SIGN_MODS = getattr(T, "SIGN_MODS", ())                # mods of which only one may be on
_car_kind = getattr(T, "_car_kind", lambda m: (m.get("installer") or {}).get("kind") == "car-pack")


def _is_setting(rel):
    r = rel.lower()
    return r.endswith(SETTINGS) and "\\locales\\" not in "\\" + r


def _same(a, b):
    """Same content? Remembered by size and time, so the list stays quick. Files over 50 MB: size and time only."""
    sa, sb = T.stat(a), T.stat(b)
    seen = (sa.st_size, sa.st_mtime_ns, sb.st_size, sb.st_mtime_ns)
    if _one.get((a, b)) == seen:   # (neither name was given to another file since)
        return True
    if sa.st_size == sb.st_size:
        known = _remembered(a, sa, b, sb)
        if known and not known["linked"]:   # (a folder's listing can be behind for a file with more than one name)
            return known["same"]
        if getattr(_wait, "until", None) and time.monotonic() > _wait.until:   # the list has waited long enough: see view()
            _wait.left += 1
            return True
    sa, sb = os.stat(a), os.stat(b)
    if sa.st_size != sb.st_size:
        return False
    if sa.st_ino and (sa.st_ino, sa.st_dev) == (sb.st_ino, sb.st_dev):
        _one[(a, b)] = seen
        return True   # one file with two names (see _copy_or_link)
    known = _remembered(a, sa, b, sb)
    if known:
        return known["same"]
    if getattr(_wait, "until", None) == 0:
        _wait.until = time.monotonic() + WAIT
    same = sa.st_size > 50_000_000 and sa.st_mtime_ns == sb.st_mtime_ns or _compare(a, b)
    if same is None:
        _wait.left += 1
        return True
    with _cmp_lock:
        _cmp[a + "|" + b] = {"size": sa.st_size, "times": [sa.st_mtime_ns, sb.st_mtime_ns], "same": same,
                             "linked": max(sa.st_nlink, sb.st_nlink) > 1}
        _new.add(a + "|" + b)
    return same


def _compare(a, b):
    """Read both. None when the list has waited long enough."""
    until = getattr(_wait, "until", None)
    with open(a, "rb") as x, open(b, "rb") as y:
        while True:
            p, q = x.read(1 << 20), y.read(1 << 20)
            if p != q or not p:
                return p == q
            if until and time.monotonic() > until:
                return None


def _remembered(a, sa, b, sb):
    """What comparing these two said, if neither has changed since."""
    with _cmp_lock:
        if "" not in _cmp:
            old = T.load_json(SEEN_SAME, None) or {}
            _cmp.update({k: v for k, v in old.items() if isinstance(v, dict)} if len(old) < 100_000 else {})   # (that many: mostly files that are gone)
            _cmp[""] = {}
        k = _cmp.get(a + "|" + b)
    return k if k and k["size"] == sa.st_size == sb.st_size and k["times"] == [sa.st_mtime_ns, sb.st_mtime_ns] else None


def _keep_compared():
    """What was compared stays known after a restart: reading every mod's files again took minutes on a slow PC."""
    with _cmp_lock:
        new, keep = set(_new), dict(_cmp)
    if not new:
        return
    try:   # (not while holding _cmp_lock: saving waits for FILE_LOCK, whose holder may be comparing)
        T_makedirs(DIR)
        T.save_json(SEEN_SAME, keep)
    except OSError:
        return
    with _cmp_lock:
        _new.difference_update(new)


class Launcher:
    """A launcher beside the main one (or the main one itself: main())."""

    def __init__(self, lid, home, data, lists=None):
        self.where = w = T.Where(lid, home, data["paths"])
        self.id, self.home, self.kind = lid, w.home, w.kind
        self.path, self.rel, self.back = w.path, w.rel, w.back   # where things are in it, and the way back
        self.name, self.data, self.main = self.kind["name"], data, data["paths"]
        self.main_name = main_name(self.main)
        self.dir = os.path.join(DIR, lid)
        self.presets = os.path.join(self.dir, "presets.json")
        self.store = os.path.join(T.expand("{mod_backups}", self.main), "launchers", lid)
        self.lists = {} if lists is None else lists   # each mod's file list, read once for all launchers
        self.parked = bool(w.away)
        self.bare, self.main_bare = bool(self.kind.get("bare")), T.is_bare(self.main)   # it, or the main one, starts no mods by itself (CNF): see needs()
        self.ours = set()   # mods of which it has a build of its own: see own_build()
        # the engine's own functions (version readers, cache reset) work on this launcher through these paths
        self.paths = T.launcher_paths(self.main, lid, self.home)

    def version(self):
        if self.bare:
            v = CNF.build(os.path.join(self.home, self.kind["exe"]))
            return "build " + v if v else ""
        v = (T.load_json(os.path.join(self.home, self.id + ".json"), {}) or {})
        v = v.get("Tag") or v.get("version") if isinstance(v, dict) else None
        if not v:
            try:
                v = T.file_version(os.path.join(self.home, self.kind["exe"]))
            except Exception:
                v = None
        if not v and "vodka" in (self.id, self.kind.get("like")):   # (its program doesn't say; its source does)
            v = T.installed_version({"type": "regex_file", "path": r"{runner_source}\apps\larp\Cargo.toml",
                                     "regex": r'(?m)^version\s*=\s*"([^"]+)"'}, self.main)[0]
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
                same = os.path.basename(r).lower() == os.path.basename(src).lower()
                src = src if T.exists(src) else src + T.OFF if T.exists(src + T.OFF) else None
                if src and not same:
                    src = None   # started by a file of another name here: not the same file, so never compared or copied
                out.append((r, src, True))
            return out
        if t.get("store"):
            if t.get("whole"):
                return []
            if m["name"] not in self.lists:
                store, man = T.expand(t["store"], self.main), T.load_json(T._manifest_path(m["name"]), None)
                at = T.placer(t["dest"], self.main) if man else lambda f: store + "\\" + f
                rels = man["files"] if man else T._store_files(store) if os.path.isdir(store) else []
                code = any(r.lower().endswith(CODE) for r in rels)
                rels = [r.replace("/", "\\") for r in rels]
                self.lists[m["name"]] = [(f, at(f) if not man or T.exists(at(f)) else None,
                                          f.lower().endswith(CODE) if code else not (DOCS.search(f) or _is_setting(f))) for f in rels]
            roots = {}   # where each top folder of the mod belongs here (the maps only look at the first parts of a path)
            for f, src, need in self.lists[m["name"]]:
                k = "\\".join(f.split("\\")[:self.where.depth])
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
                own.update(T._norm(p) for p in map(T.placer(t["dest"], self.main), (man or {}).get("files", [])))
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
        here = any(T.exists(self.path(r)) for r in need)
        if man:
            kept = all(T.exists(os.path.join(self._off_dir(m), r)) for r in man["files"])
            return "off" if kept and not here else "mixed"
        if not need:
            return None
        return "on" if here else "off" if self.dotted(m, need) else "absent"

    def dotted(self, m, need):
        """Switched off where it is, as the main launcher does it (its files renamed to .off): from when this was the main one.
        In CNF also by cnf-loader's own manager, which renames them to .disabled."""
        return bool((m.get("toggle") or {}).get("files") or self.bare) and all(T.exists(self.aside(r)) for r in need)

    def aside(self, r):
        """A file's name while it's switched off in its place."""
        p = self.path(r)
        return p + CNF.OFF if self.bare and not T.exists(p + T.OFF) and T.exists(p + CNF.OFF) else p + T.OFF

    def kept_at(self, m, r, state):
        """Where a file of the mod is right now, while the mod is on or off here."""
        if state != "off":
            return self.path(r)
        p = os.path.join(self._off_dir(m), r)
        return p if T.exists(p) or not T.exists(self.aside(r)) else self.aside(r)

    def differs(self, m, files=None, state=None):
        """True when this launcher's copy isn't the main launcher's (settings and read-mes don't count)."""
        files = self.files(m) if files is None else files
        state = state or self.state(m, files)
        if state not in ("on", "off"):
            return False
        for r, src, need in files:
            if not src or _is_setting(r) or DOCS.search(r):
                continue
            p = self.kept_at(m, r, state)
            try:
                if not _same(src, p):
                    return not self.own_build(m, files, state)
            except OSError:
                return True
        return False

    def own_build(self, m, files, state):
        """Is one of the two a build of the mod made for CNF, and the other one not? Then they aren't compared, and the main launcher's never
        replaces the one here."""
        if self.bare != self.main_bare:
            for r, src, _ in files:
                if src and r.lower().endswith(CODE):
                    here = self.kept_at(m, r, state)
                    in_cnf, other = (here, src) if self.bare else (src, here)
                    if CNF.made_for(in_cnf) and not CNF.made_for(other):
                        self.ours.add(m["name"])
        return m["name"] in self.ours

    def needs(self, files=()):
        """Why nothing in its folders would start, or "" (CNF needs a mod loader of its own). files: names of the ones about to be there."""
        return CNF.why_not(self.home, files) if self.bare and not self.parked else ""

    def warn(self, m, files, version=None):
        """What is known about a mod here (version: of its copy here; else the main launcher's counts)."""
        if not self.bare:
            return []
        return CNF.warn(self.home, m["name"], [r for r, _, _ in files], version or T.installed_version(m["installed"], self.main)[0] or "", self.path,
                        T.repo_page(m.get("source") or {}))

    def left_out(self, files):
        """Which of its files nothing there starts, in words."""
        return CNF.left_out(self.home, [self.path(r) for r, _, n in files if n]) if self.bare else []

    def about(self):
        """What the window says about a launcher that starts no mods by itself: what's missing, what's there, what to look out for."""
        return dict(CNF.about(self.home), need=self.needs()) if self.bare else {}

    def works(self, m):
        """Can this launcher use the mod at all? ("only": ["vodka"] on a mod in tracked.json: made for that launcher)"""
        return T.works_in(m, self.id)

    def count(self):
        """How many mods are on (for the switch, while another launcher is shown)."""
        return sum(self.state(m) == "on" for m in self.data["mods"] if self._listed(m) and not self._cars(m))

    def _listed(self, m):
        return not m.get("app") and m["installed"].get("type", "none") != "none"

    def _cars(self, m):
        return bool(_car_kind(m)) or (m.get("installer") or {}).get("kind") == "vcs-set"

    def rows(self, main_rows):
        """This launcher's list, from the main one's rows (update checks are shared: a mod's newest release is the same)."""
        by, out, cars, need = {m["name"]: m for m in self.data["mods"]}, [], 0, self.needs()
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
            r = dict(row, **row.get("own") or {})   # (what its row says when the main launcher can't use it, and this one can)
            r.pop("own", None)
            r.update(state=st, group=st if st in ("on", "off", "absent") else "on", car_pack=False, loader=False,
                     can_revert=False, can_uninstall=False, only=False, can_copy=False)
            ok = self.works(m)
            r["can_toggle"] = ok and not self.parked and bool(m.get("toggle")) and st in ("on", "off", "absent")
            diff = self.differs(m, files, st)
            ver, r["installed"], r["note"] = self._label(m, st, diff)
            r["note"] = "; ".join(x for x in (r["note"], row.get("kept")) if x)
            main = [self.kept_at(m, x, st) for x, _, n in files if n]
            main = next((p for p in main if T.exists(p)), None)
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
            elif r["status"] == T.NOT_HERE or ver and r["status"] in ("update available", "up to date"):   # the version in this
                # launcher counts, not the main one's
                r["status"], r["cls"] = T.compared(row["latest"], ver, m, self.paths)
            said = [] if r["only"] else self.warn(m, files, ver)
            if m["name"] in self.ours:
                said.append("%s has a build of its own" % (self.name if self.bare else self.main_name))
            if st == "on":
                left = self.left_out(files)
                if need or left:
                    r.update(status="not started by %s" % self.name, cls="watch", can_copy=False)
                    said = left + said
                status, say = T.viper_says(m, self.paths, main or "")
                said.append(say)
                r.update({"status": status, "cls": "watch"} if status and r["cls"] != "up" else {})
            r["note"] = "; ".join([x for x in [r["note"]] if x] + [x for x in said if x and x not in r["note"]]).replace(".; ", ". ")
            out.append(r)
        note = "%d car pack%s: managed in %s only." % (cars, "" if cars == 1 else "s", self.main_name) if cars else ""
        return out, note

    def _label(self, m, st, diff):
        """What's installed here: its version, that in words, and a note."""
        if st == "absent":
            return None, "not here", ""
        rec = (T.load_json(os.path.join(self.dir, "copies.json"), {}) or {}).get(m["name"]) or {}
        if st == "off":
            v = (T.load_json(self._man(m), {}) or {}).get("version") or rec.get("version") or m["installed"].get("version")
            return v, "%s (off)" % (v or "?"), ""
        spec = dict(m["installed"])
        for k in ("path", "bundle", "mods_json", "loader"):
            if spec.get(k):
                r = self.rel(spec[k])
                spec[k] = self.path(r) if r is not None else ""
        if spec.get("type") == "file_exists" and diff:   # its version is only known for the main copy
            return rec.get("version"), rec.get("version") or "another version", ""
        try:
            v, label, note = T.installed_version(spec, self.paths)
        except Exception as e:
            return None, "?", T.short_err(e)
        return v, label, note if v and spec.get("type") != "vise" else ""   # (the car-hook fix is the main launcher's own)

    # ---- changing things (the game must be closed; what was moved goes back if a step fails)
    def _ready(self, on=False, files=()):
        """Why nothing can be changed right now, or "". on: something (files) is switched on or put in."""
        if T.game_running():
            return "Close the game first: mods are picked up when it starts."
        if self.parked:
            return "All of %s's mods are switched off. Put them back first." % self.name
        need = self.needs([os.path.basename(r).lower() for r, _, _ in files]) if on else ""
        return "Nothing changed: " + need if need else ""

    def set(self, name, on):
        """Switch one mod on or off in this launcher only."""
        m = next((x for x in self.data["mods"] if x["name"] == name), None)
        files = self.files(m) if m else []
        no = self._ready(on, files)
        if no:
            return {"ok": False, "msg": no}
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
        dots = [(self.aside(r), self.path(r)) for r, _, n in files if n and os.path.exists(self.aside(r))]
        rels = [r for r, _, _ in files]
        said = "".join(" " + x for x in self.warn(m, files) + self.left_out(files)) if on else CNF.garage(rels) if self.bare else ""
        try:
            if on and not os.path.exists(mp):   # (switched off by renaming its files, when this was the main launcher)
                _move_all(dots)
                T._history("%s: %s on (%d files)" % (self.name, name, len(dots)))
                return {"ok": True, "msg": "%s is on in %s. %s is unchanged. It takes effect next time the game starts.%s" % (
                    name, self.name, self.main_name, self._cache(fp0, name + " on", rels) + said)}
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
            name, want, self.name, " %s is unchanged." % self.main_name, self._cache(fp0, "%s %s" % (name, want), rels) + said)}

    def copy(self, name):
        """Bring the main launcher's copy of a mod over (new here, or newer). Settings already here stay."""
        m = next((x for x in self.data["mods"] if x["name"] == name), None)
        no = self._ready(True)
        if no:
            return {"ok": False, "msg": no}
        files = self.files(m) if m else []
        st = self.state(m, files) if m else None
        if st not in ("on", "off", "absent") or not self.works(m) or not any(s for _, s, n in files if n):
            return {"ok": False, "msg": "%s can't be copied to %s." % (name, self.name)}
        if any(n and not s for _, s, n in files):
            return {"ok": False, "msg": "Nothing changed: some of %s's files are missing in %s." % (name, self.main_name)}
        if st != "absent" and self.own_build(m, files, st):
            return {"ok": False, "msg": "Nothing changed: %s has a build of %s of its own, %s." % (
                (self.name, name, "and %s's would replace it" % self.main_name) if self.bare else (self.main_name, name, "which isn't for %s" % self.name))}
        todo = [(r, s) for r, s, _ in files if s and not r.lower().endswith(SKIP)] + (self.extras(m) if st != "off" else [])
        fp0 = T.read_patch_fingerprint(self.paths)[0]
        copies = os.path.join(self.dir, "copies.json")
        rec = T.load_json(copies, {}) or {}
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        back = os.path.join(self.store, "replaced", "%s-%s" % (T._slug(name), stamp))
        need = {r for r, _, n in files if n}
        dots = st == "off" and not os.path.exists(self._man(m))   # off by the .off at the end of its own files
        place = (lambda r: self.aside(r) if r in need else self.path(r)) if dots else \
            (lambda r: os.path.join(self._off_dir(m), r)) if st == "off" else self.path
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
        if st == "off" and not dots:
            man = T.load_json(self._man(m), {})
            man.update(files=sorted(set([r for r in man["files"] if os.path.exists(place(r))] + [r for r, _ in todo])), version=v)
            T.save_json(self._man(m), man)
        T._history("%s: %s copied from %s (%d files%s)" % (self.name, name, self.main_name, put, ", old ones in " + back if kept else ""))
        return {"ok": True, "msg": "%s %s in %s%s.%s" % (
            name, "is now" if st == "absent" else "now matches %s's copy" % self.main_name, self.name,
            " (still off)" if st == "off" else "", self._cache(fp0, name + " copied", [r for r, _ in todo])
            + "".join(" " + x for x in self.warn(m, files) + self.left_out(files))), "files": put}

    def copy_all(self):
        """Every mod whose copy here differs from the main one."""
        no = self._ready(True)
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
        T._WHERE.clear()   # (where the main launcher's folders are, if this is the main one)
        if not on:
            for a, b in done:
                if os.path.isdir(b):
                    T_makedirs(a)   # the launcher finds its folder, empty
        T._history("%s: all mods %s" % (self.name, "put back" if on else "off"))
        more = CNF.empty_cache(CNF.PICTURES) if self.bare else ""
        if self.bare and not on and any(os.path.exists(os.path.join(self.home, d, "vicerpf_mods.dll")) for d in ("mods", "mods.off")):
            more = CNF.GARAGE.replace("it's", "they're") + more
        return {"ok": True, "msg": "%s's mods are %s.%s" % (self.name, "back on" if on else "all off (nothing was deleted)", more)}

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

    def _cache(self, fp0, why, rels=()):
        """Logo and sign mods change what the game's file cache may hold: a launcher with that cache starts it afresh."""
        if self.bare:
            return CNF.empty_cache(rels)
        if self.kind["cache"] is False or T.read_patch_fingerprint(self.paths)[0] == fp0:
            return ""
        return T.dstorage_sync(self.paths, why="%s: %s" % (self.name, why))

    def info(self, on, boss=False):
        return {"id": self.id, "name": self.name, "main": boss, "version": self.version(), "folder": self.home, "parked": self.parked,
                "running": running() == self.id, "on": on, "can_park": bool(self.kind["park"]), **self.about()}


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
main_id, main_name = T.main_id, T.main_name


def running():
    """The id of the launcher whose game is running, or ""."""
    names = T.process_names() or set()
    return next((k for k, v in T.launchers().items() if v["exe"].lower() in names), "")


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
    for k, v in T.launchers().items():
        if k == mine:
            continue
        cands = [paths.get(k)] if paths.get(k) or v.get("custom") else \
            [paths.get("game")] + [os.path.join(n, k) for n in near] + ([os.path.join(local, k + "-n"), os.path.join(local, k)] if local else []) + \
            [os.path.join(n, "sources", k, "target", "release") for n in near]
        if v.get("sub"):   # its program is one folder further down (CNF: bin)
            cands = [x for c in cands if c for x in (c, os.path.join(c, v["sub"]))]
        home = next((c for c in cands if c and os.path.isfile(os.path.join(c, v["exe"]))), None)
        if home:
            out[k] = home
    return out


def get(lid, data=None):
    """The launcher with this id, or None for the main one (or one that isn't there any more)."""
    data = data or T.load_tracked()
    home = find(data["paths"]).get(lid)
    return Launcher(lid, home, data) if home else None


def main(data=None):
    """The main launcher as a Launcher (its version, and switching all its mods off at once), or None while its folder isn't set."""
    data = data or T.load_tracked()
    home = T.main_home(data["paths"])
    return Launcher(main_id(data["paths"]), home, data) if home else None


def current(data=None):
    return get(T.load_settings().get("launcher") or "", data)


def use(lid):
    data = T.load_tracked()
    if lid != main_id(data["paths"]) and lid not in find(data["paths"]):
        return {"ok": False, "msg": "That launcher isn't on this PC any more."}
    T.save_setting("launcher", lid)
    return {"ok": True, "msg": ""}


def warm(after=lambda: None):
    """Compare the other launchers' files once in the background, the one being shown first, so the list and the first switch
    to them are quick. after: called when a launcher is done."""
    data, lists, shown = T.load_tracked(), {}, T.load_settings().get("launcher")
    for k, h in sorted(find(data["paths"]).items(), key=lambda x: x[0] != shown):
        o = Launcher(k, h, data, lists)
        with T.one_look():
            for m in data["mods"]:
                if o._listed(m) and not o._cars(m):
                    o.differs(m)
        _keep_compared()
        after()


ONE_LOADER = os.path.join("packages", "orion-one-loader", "vise.mod.json")
VISE_OWN = ("vise-luau.asi", "vise-menu.asi", "vise-vfs.asi", "vise-mnk.asi")   # VISE refuses a list that names these


def one_loader(home, off=""):
    """Keep every mod in a launcher's mods folder from starting twice. ViceHook starts a copy of each one, and in a native
    launcher VISE starts the file itself when it gets there first: then two copies run, which breaks mods and can crash the
    game. VISE leaves files alone that a package of its own lists, so this list names them all, and ViceHook alone starts them.
    Returns True when the list changed."""
    mods, p = os.path.join(home, "mods"), os.path.join(home, ONE_LOADER)
    need = os.path.isfile(os.path.join(home, "vise_core.dll")) and os.path.isfile(os.path.join(mods, "ViceHook.dll"))
    if not need:   # VISE alone: it starts the mods itself, and a list would keep them all off
        if not os.path.isfile(p):
            return False
        os.remove(p)
        for d in (os.path.dirname(p), os.path.dirname(os.path.dirname(p))):
            if not os.listdir(d):
                os.rmdir(d)
        return True
    names = {}
    kept = [os.path.join(off, d, "mods") for d in os.listdir(off)] if off and os.path.isdir(off) else []   # the ones that are off
    for d in [mods] + kept:
        for n in os.listdir(d) if os.path.isdir(d) else []:
            if n.lower().endswith(".asi") and len(n) > 4 and n.lower() not in VISE_OWN:
                names.setdefault(n.lower(), n)
    new = {"schema": "vise.mod.v1", "id": "orion-one-loader", "name": "Orion: ViceHook alone starts the mods in the mods folder",
           "version": "1", "plugins": ["plugins/" + names[k] for k in sorted(names)]}
    if T.load_json(p, None) == new:
        return False
    T_makedirs(os.path.dirname(p))
    T.save_json(p, new)
    return True


def view():
    """The window's list for the launcher being shown: the main one's as ever, or another launcher's own."""
    _wait.until, _wait.left = 0, 0
    try:
        with T.one_look():
            v = _view()
        if _wait.left:   # many new files: the list doesn't wait for them, and says so ("comparing") until warm() has run
            v["comparing"] = True
        return v
    finally:
        _wait.until = None


def _view():
    v = T.manager_view()
    data = T.load_tracked()
    paths, mine = data["paths"], main_id(data["paths"])
    lists = {}
    others = [Launcher(k, h, data, lists) for k, h in find(paths).items()]
    want = T.load_settings().get("launcher") or mine
    ver, boss = "", main(data)
    try:
        ver = T.file_version(os.path.join(paths.get("runner") or "", T.launchers()[mine]["exe"])) or ""
        if T.is_vodka(paths):
            ver = ver or T.installed_version({"type": "regex_file", "path": r"{runner_source}\apps\larp\Cargo.toml",
                                              "regex": r'(?m)^version\s*=\s*"([^"]+)"'}, paths)[0] or ""
        else:
            ver = boss.version() if boss else ver
    except Exception:
        pass
    infos = [{"id": mine, "name": main_name(paths), "main": True, "version": ver, "folder": T.main_home(paths),
              "running": running() == mine, "parked": bool(boss and boss.parked), "can_park": bool(boss and boss.kind["park"]),
              "on": sum(r["group"] == "on" for r in v["rows"]), **(boss.about() if boss else {})}]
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
    v.update(launchers=infos, launcher=shown, main_name=main_name(paths))
    v.setdefault("hidden_note", "")
    for o in others + ([boss] if boss else []):
        try:
            if o.id != "vodka" and not o.bare and running() != o.id:   # (in CNF VISE leaves the mods folder alone by itself)
                one_loader(o.home, os.path.join(o.store, "off"))
        except OSError:
            pass   # (the list view doesn't depend on it; the next one tries again)
    _keep_compared()
    return v


# ---------------------------------------------------------------- another main launcher
# Each launcher keeps its files, and what is on in it. What changes places is where Orion keeps the mods that are OFF and its
# lists of the ones that are on:
#   main        off = <Backups folder>\installed\<mod> (or its files renamed to .off), on = listed in state\toggles
#   the others  off = <Backups folder>\launchers\<id>\off\<mod>, listed in state\launchers\<id>\off
# A mod that is on in the old main launcher and not in the new one gets a kept copy: it is off in the new one, and can be switched
# on there even when the old one is gone. The old launcher's own folder is never changed. Every step is written down first
# (<Backups folder>\launchers\switches\<time>), so a change that stops halfway, or the last one, can be taken back exactly.
OWN_STATE = [T.KERO_PARKED, T.RCN_PENDING, T.RCN_BACKUP, T.STORETEX_OWNED, T.VODKA_CARS_SEEN]   # what Orion remembers of the main launcher's own files
RUN = "run.json"


def _sha(p):
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return ""


def _copy_or_link(a, b):
    """A copy; a big file that nothing writes to is linked instead (no extra space on the same drive)."""
    T_makedirs(os.path.dirname(b))
    if os.path.getsize(a) > 1_000_000 and not _is_setting(a) and not a.lower().endswith((".dat", ".db", ".sav", ".save", ".txt")):
        try:
            return os.link(a, b)
        except OSError:
            pass
    shutil.copy2(a, b)


class _Change:
    """File moves, copies and list changes that belong together: planned, written down, done; and taken back as a whole."""

    def __init__(self, top):
        self.top, self.steps, self.lists, self.seen = top, [], {}, set()

    def _free(self, b):
        if b.lower() in self.seen or os.path.exists(b):
            raise ValueError("%s is already there" % b)
        self.seen.add(b.lower())

    def move(self, a, b):
        self._free(b)
        self.steps.append(["move", a, b])

    def copy(self, a, b):
        self._free(b)
        self.steps.append(["copy", a, b])

    def space(self):
        """Bytes the copies need, at most (links need none)."""
        return sum(os.path.getsize(a) for what, a, _ in self.steps if what == "copy")

    def run(self, extra):
        """Do it. extra: what run.json says about it beside the steps."""
        T_makedirs(os.path.join(self.top, "lists"))
        olds = []
        for i, p in enumerate(self.lists):   # every list as it was, before anything changes
            keep = "%03d-%s" % (i, os.path.basename(p)) if os.path.exists(p) else ""
            if keep:
                shutil.copy2(p, os.path.join(self.top, "lists", keep))
            olds.append([p, keep, ""])
        rec = dict(extra, state="started", when=T.now_iso(), steps=self.steps, lists=olds)
        T.save_json(os.path.join(self.top, RUN), rec)
        try:
            for what, a, b in self.steps:
                (_move if what == "move" else _copy_or_link)(a, b)
            for d in {os.path.dirname(a) for what, a, _ in self.steps if what == "move"}:   # (all of them in the backups folder)
                _drop_empty(d)
            for p, new in self.lists.items():
                if new is None:
                    if os.path.exists(p):
                        os.remove(p)
                else:
                    T_makedirs(os.path.dirname(p))
                    T.save_json(p, new)
        except Exception:
            _take_back(self.top, rec)
            raise
        for x in olds:
            x[2] = _sha(x[0])
        rec["state"] = "done"
        T.save_json(os.path.join(self.top, RUN), rec)


def _take_back(top, rec):
    """Undo the steps of a change, whichever of them were done."""
    for p, keep, _ in rec["lists"]:
        if keep:
            T_makedirs(os.path.dirname(p))
            shutil.copy2(os.path.join(top, "lists", keep), p)
        elif os.path.exists(p):
            os.remove(p)
    emptied = set()
    for what, a, b in reversed(rec["steps"]):
        if what == "move":
            if os.path.exists(b) and not os.path.exists(a):
                _move(b, a)
        elif os.path.exists(b):
            os.remove(b)
        emptied.add(os.path.dirname(b))
    for d in emptied:
        _drop_empty(d)
    rec["state"] = "taken back"
    T.save_json(os.path.join(top, RUN), rec)


def _drop_empty(d):
    """Remove a folder that was left empty, and the ones above it that are then empty too."""
    try:
        while d and os.path.isdir(d) and not os.listdir(d) and not T._norm(d).endswith(("\\mods", "\\plugins", "\\scripts")):
            os.rmdir(d)
            d = os.path.dirname(d)
    except OSError:
        pass


def _switches(paths):
    """The changes of main launcher so far, newest first: [(folder, its run.json)]."""
    top = os.path.join(T.expand("{mod_backups}", paths), "launchers", "switches")
    out = [(os.path.join(top, n), T.load_json(os.path.join(top, n, RUN), None)) for n in sorted(os.listdir(top), reverse=True)] if os.path.isdir(top) else []
    return [(t, r) for t, r in out if r]


def recover():
    """A change of main launcher that never finished (the PC went off?) is taken back. "" when there was none."""
    paths = T.load_tracked()["paths"]
    hit = next(((t, r) for t, r in _switches(paths) if r.get("state") == "started"), None)
    if not hit or T.game_running():
        return ""
    with T.FILE_LOCK:
        _take_back(*hit)
        T.save_setting("launcher", hit[1].get("shown") or "")
    T._history("a change of main launcher that had stopped halfway was taken back (%s)" % hit[0])
    return "A change of main launcher had stopped halfway: it was taken back, everything is as before."


def _plan_main(lid, home, data, top):
    """What changes when this launcher becomes the main one: (change, folders, notes). ValueError says why it can't."""
    paths = data["paths"]
    old, ch = main_id(paths), _Change(top)
    was_home = T.main_home(paths)
    new = Launcher(lid, home, data)
    after = dict(paths)
    if was_home:
        after[old] = was_home
        after.pop(old + "_mods", None)
        if paths.get("larp_mods") and T._norm(paths["larp_mods"]) != T._norm(T.Where(old, was_home, {}).path(T.launchers()[old]["mods"])):
            after[old + "_mods"] = paths["larp_mods"]
    after = T.launcher_paths(after, lid, home)
    was = Launcher(old, was_home, dict(data, paths=after)) if was_home else None   # the main one of today, as it's seen afterwards
    if new.parked or was and was.parked:
        raise ValueError("all of %s's mods are switched off. Put them back first" % (new.name if new.parked else was.name))
    gone = [m["name"] for m in data["mods"] if T.disabled_files(m, paths, True)] if was and was.bare else []
    if gone:   # (their files have cnf-loader's names for it: no list of Orion's says where they are, so they would be stranded there)
        one = len(gone) == 1
        raise ValueError("%s %s switched off in %s by another program (cnf-loader's manager?). Switch %s on there first" % (
            _some(gone), "was" if one else "were", was.name, "it" if one else "them"))
    copies = T.load_json(os.path.join(new.dir, "copies.json"), {}) or {}
    old_copies, mods, kept, lost, foreign = {}, [], [], [], []
    third = [Launcher(i, h, data) for i, h in find(paths).items() if i != lid]
    for m in data["mods"]:
        m = dict(m)
        mods.append(m)
        t, name = m.get("toggle") or {}, m["name"]
        if not t or m.get("app"):
            continue
        if t.get("whole"):   # (the VCS set: rebuilt game archives, tens of GB; each launcher keeps its own)
            store, there = T.expand(t["store"], paths), T.expand(t["dest"], after)
            if os.path.isdir(store) and T._store_files(store) and os.path.isdir(there) and T._whole_files(there, after):
                raise ValueError("%s: %s has its own while the switched-off ones are still kept. Switch them on first" % (name, new.name))
            continue
        files, fits = new.files(m), T.works_in(m, lid)
        st = new.state(m, files)
        if st is None and t.get("store") and name in copies:   # gone from the old main one, but this one has a copy
            files = [(r, None, True) for r in copies[name].get("files", []) if new.back(t["dest"], r)]
            new.lists[name] = [(new.back(t["dest"], r), None, True) for r, _, _ in files]
            st = new.state(m, files)
        if st == "mixed":
            raise ValueError("%s is half on, half off in %s. Switch it on or off there first" % (name, new.name))
        if st == "off" and t.get("store") and not os.path.exists(new._man(m)):   # (its files only have another name there)
            raise ValueError("%s was switched off in %s by another program. Switch it on there first" % (name, new.name))
        differs = new.differs(m, files, st) if st in ("on", "off") else False
        side = T.load_json(new._man(m), None)
        v_old, v_new = (m.get("installed") or {}).get("version"), (side or copies.get(name) or {}).get("version")
        if t.get("files"):
            need = {r.lower() for r, _, n in files if n}
            if side:   # kept in the backups folder: back to its place, renamed to .off as the main launcher does it
                for r in side["files"]:
                    ch.move(os.path.join(new._off_dir(m), r), new.path(r) + (T.OFF if r.lower() in need else ""))
                ch.lists[new._man(m)] = None
            elif st == "absent" and not fits:
                foreign.append(name)
            elif st == "absent":
                if files and all(s for _, s, _ in files):
                    for r, s, _ in files:
                        ch.copy(s, new.path(r) + T.OFF)
                    for r, s in new.extras(m):
                        if not os.path.exists(new.path(r)):
                            ch.copy(s, new.path(r))
                    kept.append(name)
                else:
                    lost.append(name)
            mine = [r for r, s, _ in files if s]
        else:
            store, mp = T.expand(t["store"], paths), T._manifest_path(name)
            man, held = T.load_json(mp, None), T._store_files(store) if os.path.isdir(store) else []
            if man and held:
                raise ValueError("%s is half on, half off in %s" % (name, main_name(paths)))
            have = [(f, s) for f, s, _ in new.lists.get(name) or [] if s]   # the old main one's files that are there
            mine = [r for r in (was.rel(t["dest"] + "\\" + f) for f, _ in have) if r] if was else []
            if held and st in ("on", "off"):   # off in the old main one: it keeps them as every other launcher does
                for f in held:
                    ch.move(os.path.join(store, f), os.path.join(was._off_dir(m), was.rel(t["dest"] + "\\" + f)))
                ch.lists[was._man(m)] = {"files": mine, "version": v_old, "when": T.now_iso()}
            if st == "on":
                rels = [f for (f, _, _), (r, _, _) in zip(new.lists[name], files) if os.path.exists(new.path(r))]
                low = {f.lower() for f in rels}
                for r in (copies.get(name) or {}).get("files", []):   # what an earlier copy brought that the old one's list lacks
                    f = new.back(t["dest"], r)
                    if f and f.lower() not in low and os.path.isfile(new.path(r)):
                        rels.append(f)
                        low.add(f.lower())
                ch.lists[mp] = {"files": rels, "store": store, "dest": T.expand(t["dest"], after), "when": (man or {}).get("when") or T.now_iso()}
            elif st == "off":
                for r in side["files"]:
                    f = new.back(t["dest"], r)
                    if not f:
                        raise ValueError("%s has a file with no place in it: %s" % (name, r))
                    ch.move(os.path.join(new._off_dir(m), r), os.path.join(store, f))
                ch.lists[new._man(m)] = None
                if man:
                    ch.lists[mp] = None
            elif man:   # on in the old main one, not here: a kept copy, switched off
                there = {f for f, _ in have}
                whole = lambda: bool(there) and all(f in there for f, _, need in new.lists[name] if need)
                for o in third if not whole() else ():   # not in the old one either: a launcher beside them may have it
                    places = [(f, o.rel(t["dest"] + "\\" + f)) for f, _, _ in new.lists[name]]
                    have = [(f, o.path(r)) for f, r in places if r and os.path.isfile(o.path(r))]
                    there = {f for f, _ in have}
                    if whole():
                        break
                if whole():
                    for f, s in have:
                        ch.copy(s, os.path.join(store, f))
                    (kept if fits else foreign).append(name)
                else:
                    lost.append(name)
                ch.lists[mp] = None
        # the version of a mod whose files don't say it: each launcher's own copy has its own
        if (m.get("installed") or {}).get("type", "file_exists") == "file_exists" and m.get("installed"):
            if differs:
                v_new = None if v_new in (None, "another version", "older version") else v_new
                m["installed"] = dict(m["installed"], version=v_new or "?")
            if mine:
                old_copies[name] = {"version": None if differs and v_old == v_new else v_old, "files": mine, "when": T.now_iso()}
    ch.lists[os.path.join(new.dir, "copies.json")] = None
    if was:
        ch.lists[os.path.join(was.dir, "copies.json")] = old_copies
    # presets: the new main one's own, and the old one's it has no preset of the same name for
    a, b = T.load_json(T.PRESETS, None) or {"presets": []}, T.load_json(new.presets, None) or {"presets": []}
    names = {p["name"].lower() for p in b["presets"]}
    ch.lists[T.PRESETS] = dict(a, presets=b["presets"] + [p for p in a["presets"] if p["name"].lower() not in names])
    ch.lists[new.presets] = None
    if was and a["presets"]:
        ch.lists[was.presets] = a
    for p in OWN_STATE:   # each launcher's own
        mine, theirs = os.path.join(DIR, old, "main", os.path.basename(p)), os.path.join(DIR, lid, "main", os.path.basename(p))
        ch.lists[mine], ch.lists[p], ch.lists[theirs] = T.load_json(p, None), T.load_json(theirs, None), None
    # the achievements mod keeps its progress beside the launcher's mods folder: the new one goes on from there
    ach = paths.get("achievements_dir") or ""
    tops = [T._norm(x) + os.sep for x in (was_home, os.path.dirname(paths.get("larp_mods") or "")) if x]
    if ach and any(T._norm(ach).startswith(x) for x in tops):
        to = os.path.join(os.path.dirname(after["larp_mods"]), "data", "achievements")
        if os.path.isdir(ach) and not os.path.exists(to):
            for f in T._store_files(ach):
                ch.copy(os.path.join(ach, f), os.path.join(to, f))
        if os.path.isdir(ach) or os.path.isdir(to):
            after["achievements_dir"] = to
    raw = T.load_json(T.TRACKED, {})
    ch.lists[T.TRACKED] = dict(raw, paths=after, mods=mods)   # last: until it's written, the old main one is still the main one
    return ch, after, {"kept": kept, "lost": lost, "foreign": foreign, "old": old, "was": main_name(paths), "name": new.name}


def _some(names, n=8):
    return ", ".join(names[:n]) + (" and %d more" % (len(names) - n) if len(names) > n else "")


def make_main(lid, home=None, look=False):
    """Make another launcher the main one: mods are installed, updated and switched there from now on. Nothing is switched on or off
    in any launcher. look: only say what would happen."""
    if T.game_running():
        return {"ok": False, "msg": "Close the game first."}
    recover()
    with T.FILE_LOCK:
        data = T.load_tracked()
        paths, known = data["paths"], T.launchers()
        if lid not in known:
            return {"ok": False, "msg": "Orion doesn't know that launcher."}
        name = known[lid]["name"]
        if lid == main_id(paths) and T.main_home(paths):
            return {"ok": True, "msg": "%s is already the main launcher." % name}
        home = home or find(paths).get(lid)
        if not home or not os.path.isfile(os.path.join(home, known[lid]["exe"])):
            return {"ok": False, "msg": "%s isn't on this PC (or not where Orion looks): set its folder first." % name}
        if not T.main_home(paths):   # the first launcher there is: nothing to keep apart
            return T.set_path("runner", home)
        need = T.no_loader(paths, lid, home)
        if need:
            return {"ok": False, "msg": "%s can't be the main launcher yet, so nothing changed. %s" % (name, need)}
        if (T.load_json(T.COMBO_STATE, None) or {}).get("active"):
            return {"ok": False, "msg": "Nothing changed: the %s set is on in %s. Switch it off first." % (T.COMBO_NAME.lower(), main_name(paths))}
        top = os.path.join(T.expand("{mod_backups}", paths), "launchers", "switches", dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + lid)
        shown = T.load_settings().get("launcher") or ""
        try:
            ch, after, say = _plan_main(lid, home, data, top)
            need, free = ch.space(), shutil.disk_usage(os.path.splitdrive(os.path.abspath(top))[0] + "\\").free
            if need > free - 500_000_000:
                raise ValueError("copies of %s's mods need up to %.1f GB, and only %.1f GB is free" % (say["was"], need / 1e9, free / 1e9))
        except ValueError as e:
            return {"ok": False, "msg": "Nothing changed: %s." % e}
        tail = ""
        if say["kept"]:
            tail += " %s in %s, so %s off in %s, ready to switch on: %s." % (
                "%d mod%s only" % (len(say["kept"]), " was" if len(say["kept"]) == 1 else "s were"), "other launchers",
                "it's" if len(say["kept"]) == 1 else "they're", name, _some(say["kept"]))
        if say["foreign"]:
            tail += " Not for %s: %s." % (name, _some(say["foreign"]))
        if say["lost"]:
            tail += " Not found in %s any more: %s." % (say["was"], _some(say["lost"]))
        if look:
            return {"ok": True, "msg": "%s would be the main launcher. Every mod stays on or off as it is, in both.%s" % (name, tail),
                    "steps": ch.steps, "lists": list(ch.lists), "say": say}
        try:
            ch.run({"from": say["old"], "to": lid, "shown": shown})
            T.save_setting("launcher", lid)
        except Exception as e:
            return {"ok": False, "msg": "Nothing changed (%s)." % T.short_err(e)}
        T._VODKA_CARS.clear()
        T._WHERE.clear()
    T._history("main launcher: %s -> %s (%d files moved or copied, record in %s)" % (say["was"], name, len(ch.steps), top))
    return {"ok": True, "msg": "%s is the main launcher now: mods are installed, updated and switched there. Every mod is on or off as it was.%s" % (name, tail),
            "say": say, "record": top}


def undo_main():
    """Take the last change of main launcher back exactly, as long as no mod was switched, installed or changed since."""
    if T.game_running():
        return {"ok": False, "msg": "Close the game first."}
    with T.FILE_LOCK:
        paths = T.load_tracked()["paths"]
        hit = next(((t, r) for t, r in _switches(paths) if r.get("state") in ("done", "started")), None)
        if not hit:
            return {"ok": False, "msg": "There's no change of main launcher to take back."}
        top, rec = hit
        old = T.launchers().get(rec["from"], {}).get("name", rec["from"])
        if rec["state"] == "done" and (any(_sha(p) != after for p, _, after in rec["lists"]) or not all(os.path.exists(b) for _, _, b in rec["steps"])):
            return {"ok": False, "msg": "Mods were switched, installed or changed since then, so it can't be taken back exactly. Make %s the main "
                                        "launcher again instead: that keeps every mod as it is now." % old}
        _take_back(top, rec)
        T.save_setting("launcher", rec.get("shown") or "")
        T._VODKA_CARS.clear()
        T._WHERE.clear()
    T._history("main launcher: back to %s (undo of %s)" % (old, top))
    return {"ok": True, "msg": "%s is the main launcher again, everything exactly as before." % old}


# ---------------------------------------------------------------- the launchers of this PC (Settings > Launchers)
def _in_home(home, p):
    """A folder as it's saved: relative to the launcher's own folder when it's in there."""
    p = os.path.normpath(os.path.join(home, p)) if p else home
    if T._norm(p) == T._norm(home):
        return ""
    return os.path.relpath(p, home) if T._norm(p).startswith(T._norm(home) + os.sep) else p


def guess(exe):
    """Where a launcher Orion doesn't know probably keeps things, from what is in its folder: to look over and correct."""
    home = os.path.dirname(os.path.abspath(exe))
    has = lambda *n: os.path.exists(os.path.join(home, *n))
    sub = lambda: [d for d in ("",) + tuple(sorted(x for x in os.listdir(home) if os.path.isdir(os.path.join(home, x)))) if d.lower() not in ("mods", "plugins", "scripts")]
    vise = next((d for d in sub() if has(d, "plugins") or has(d, "vise-bundle.json")), "")
    asi = next((x for x in (T._below(vise, "mods"), "mods") if has(x)), T._below(vise, "mods"))
    mods = "mods" if has("mods") else asi
    loader = next((x for x in (T._below(asi, "vise-loader.dll"), T._below(vise, "xinput1_4.dll"), "xinput1_4.dll", T._below(vise, "dinput8.dll"), "dinput8.dll")
                   if has(x)), T._below(asi, "vise-loader.dll"))
    name = os.path.splitext(os.path.basename(exe))[0]
    return {"exe": os.path.basename(exe), "home": home, "name": name[:1].upper() + name[1:], "places": {"mods": mods, "asi": asi, "vise": vise, "loader": loader}}


def add(exe, name="", places=None):
    """Add a launcher Orion doesn't know: its program, a name, and where it keeps things (guessed when not given)."""
    exe = (exe or "").strip().strip('"')
    if not exe.lower().endswith(".exe") or not os.path.isfile(exe):
        return {"ok": False, "msg": "Pick the launcher's program (.exe): the one that runs while you play."}
    g, base = guess(exe), os.path.basename(exe).lower()
    known = T.launchers()
    same = next((i for i, k in known.items() if k["exe"].lower() == base), None)
    if same and not known[same].get("custom"):   # one Orion knows by itself: only its folder is new
        return set_home(same, g["home"])
    if same and not places:
        return set_home(same, g["home"])
    lid = same or re.sub(r"[^a-z0-9]+", "-", (name or g["name"]).lower()).strip("-") or "launcher"
    taken = set(known) | set(T.PATH_FIELDS) | {"main", "localappdata"}
    n = 2
    while not same and lid in taken:
        lid, n = "%s-%d" % (re.sub(r"-\d+$", "", lid), n), n + 1
    entry = {"name": (name or "").strip() or g["name"], "exe": os.path.basename(exe)}
    for k, v in dict(g["places"], **(places or {})).items():
        if k in T.PLACES:
            entry[k] = _in_home(g["home"], (v or "").strip().strip('"'))
    with T.FILE_LOCK:
        data = T.load_tracked()
        data.setdefault("launchers", {})[lid] = entry
        data["paths"][lid] = g["home"]
        T.save_json(T.TRACKED, data)
    return {"ok": True, "id": lid, "msg": "Added %s. Its mods show in My mods; to install new ones there, make it the main launcher." % entry["name"]}


def set_home(lid, folder):
    """Where a launcher is on this PC ("": let Orion look for it)."""
    known, folder = T.launchers(), (folder or "").strip().strip('"')
    if lid not in known:
        return {"ok": False, "msg": "Orion doesn't know that launcher."}
    folder = T.program_dir(folder) if folder else ""
    if folder and not os.path.isfile(os.path.join(folder, known[lid]["exe"])):
        return {"ok": False, "msg": "%s isn't in that folder. Nothing saved." % known[lid]["exe"]}
    if lid == main_id(T.load_tracked()["paths"]):
        return T.set_path("runner", folder) if folder else {"ok": False, "msg": "It's the main launcher: pick its folder, or make another one the main one first."}
    with T.FILE_LOCK:
        data = T.load_tracked()
        if folder:
            data["paths"][lid] = os.path.normpath(folder)
        else:
            data["paths"].pop(lid, None)
        T.save_json(T.TRACKED, data)
    need = T.no_loader({}, lid, folder) if folder else ""
    return {"ok": True, "id": lid, "msg": "%s's folder is saved.%s" % (known[lid]["name"], " " + need if need else "") if folder else "%s: Orion looks for it by itself again." % known[lid]["name"]}


def place(lid, what, folder):
    """Where a launcher keeps one kind of thing: home, mods (.dll), asi, vise (plugins, scripts) or loader (VISE's loader file)."""
    known = T.launchers()
    if what == "home":
        return set_home(lid, folder)
    if lid not in known or what not in T.PLACES:
        return {"ok": False, "msg": "Unknown launcher or place (home, mods, asi, vise, loader)."}
    data = T.load_tracked()
    home = T.main_home(data["paths"]) if lid == main_id(data["paths"]) else data["paths"].get(lid) or find(data["paths"]).get(lid)
    if not home:
        return {"ok": False, "msg": "Set %s's own folder first." % known[lid]["name"]}
    if what == "mods" and lid == main_id(data["paths"]):
        return T.set_path("larp_mods", os.path.join(home, folder) if folder else "")
    if lid == main_id(data["paths"]) and any(m.get("toggle") for m in data["mods"]):
        return {"ok": False, "msg": "%s is the main launcher, with your mods in it: make another one the main one before you move its folders." % known[lid]["name"]}
    v = _in_home(home, (folder or "").strip().strip('"'))
    if folder and what != "loader" and not os.path.isdir(os.path.join(home, v)):
        return {"ok": False, "msg": "That folder doesn't exist. Nothing saved."}
    with T.FILE_LOCK:
        data = T.load_tracked()
        if what == "mods" and not known[lid].get("custom"):   # (a launcher Orion knows: only its .dll mods folder can be elsewhere)
            data["paths"].pop(lid + "_mods", None)
            if folder:
                data["paths"][lid + "_mods"] = os.path.normpath(os.path.join(home, v))
        else:
            mine = data.setdefault("launchers", {}).setdefault(lid, {})
            mine.pop(what, None)
            if folder:
                mine[what] = v
            if not mine:
                del data["launchers"][lid]
        T.save_json(T.TRACKED, data)
    return {"ok": True, "id": lid, "msg": "%s: saved." % known[lid]["name"]}


def remove(lid):
    """Forget a launcher that was added by hand. Its folder and its mods stay as they are."""
    data = T.load_tracked()
    k = T.launchers().get(lid) or {}
    if lid == main_id(data["paths"]):
        return {"ok": False, "msg": "%s is the main launcher: make another one the main one first." % k.get("name", lid)}
    if not k.get("custom"):
        return {"ok": False, "msg": "Only a launcher you added can be removed from the list."}
    d = os.path.join(DIR, lid, "off")
    off = [n for n in os.listdir(d) if not n.startswith("_")] if os.path.isdir(d) else []
    if off:
        return {"ok": False, "msg": "%d of its mods are switched off, with their files in the backups folder. Switch them on first." % len(off)}
    with T.FILE_LOCK:
        data = T.load_tracked()
        (data.get("launchers") or {}).pop(lid, None)
        for p in (lid, lid + "_mods"):
            data["paths"].pop(p, None)
        T.save_json(T.TRACKED, data)
        if T.load_settings().get("launcher") == lid:
            T.save_setting("launcher", main_id(data["paths"]))
    return {"ok": True, "msg": "%s is off the list. Its folder is untouched." % k["name"]}


def launchers_view():
    """Settings > Launchers: every launcher Orion knows, where it is on this PC, and where it keeps things."""
    data = T.load_tracked()
    paths, mine = data["paths"], main_id(data["paths"])
    here = dict(find(paths), **({mine: T.main_home(paths)} if T.main_home(paths) else {}))
    out = []
    for lid, k in T.launchers().items():
        home = here.get(lid) or ""
        if not home and not k.get("custom") and not paths.get(lid) and k.get("like") and not k.get("bare"):
            continue   # (a build of another launcher that isn't here: nothing to say)
        x = Launcher(lid, home, data) if home else None
        say = x.about() if x else {}
        out.append({"id": lid, "name": k["name"], "exe": k["exe"], "main": lid == mine, "custom": bool(k.get("custom")), "folder": home,
                    "missing": bool(paths.get(lid)) and not home, "version": x.version() if x else "",
                    "say": [t for t in [say.get("need")] + say.get("look", []) if t],
                    "places": {"mods": x.path(x.where.mods), "asi": x.path(x.rel(r"{runner}\mods")), "vise": x.path(x.rel("{runner}")),
                               "loader": x.path(x.rel(r"{runner}\mods\vise-loader.dll"))} if x else {}})
    last = next((r for _, r in _switches(paths) if r.get("state") == "done"), None)
    return {"launchers": sorted(out, key=lambda x: (not x["main"], not x["folder"])), "main": mine, "main_name": main_name(paths),
            "undo": {"from": T.launchers().get(last["from"], {}).get("name", last["from"]), "when": last["when"]} if last and last["to"] == mine else None}
