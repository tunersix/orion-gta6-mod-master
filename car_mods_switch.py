"""All car mods off / back on, exactly. py -3 car_mods_switch.py off | on | status   (game closed)
Covers: every car pack that is on, the combined car patches, Real Car Logos, Real Car Names, Orion's rebuilt badge stores
and light points written into levels.rpf in place (when {mod_backups}\\rpf-inplace has a record of them). Nothing is
deleted. Record: state\\car-mods-off.json"""
import hashlib, json, os, shutil, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gta6tools as T
D = T.load_tracked(); P = D["paths"]
REC = os.path.join(T.STATE, "car-mods-off.json")
KEEP = os.path.join(T.expand("{mod_backups}", P), "car-mods-off")
RPF = os.path.join(P.get("game") or "", "levels.rpf")
INPL = os.path.join(T.expand("{mod_backups}", P), "rpf-inplace")
sha = lambda b: hashlib.sha256(b).hexdigest()

def fsha(p):
    with open(p, "rb") as f: return hashlib.file_digest(f, "sha256").hexdigest()
def need(ok, msg):
    if not ok: sys.exit("STOPPED: " + msg)
def step(r):
    print("  " + ("ok  " if r["ok"] else "FAIL ") + r["msg"][:170]); need(r["ok"], r["msg"])
def mod(n): return next((m for m in D["mods"] if m["name"] == n), None)
OTHERS = ("Real Car Logos", "Real Car Names", "Real Car Names (port)")
def tree(top): return {r: os.path.join(top, r) for r in T._store_files(top)} if os.path.isdir(top) else {}
def hashes(names, side):
    jobs = [(n, r, p) for n in names for r, p in tree(T.expand(mod(n)["toggle"][side], P)).items()]
    with ThreadPoolExecutor(6) as ex: hs = list(ex.map(lambda j: fsha(j[2]), jobs))
    return {"%s|%s" % (n, r): h for (n, r, _), h in zip(jobs, hs)}

def points_record():
    """Saves the game's own bytes and today's bytes of every slot ever written in place."""
    ms = []
    if not os.path.isdir(INPL) or not os.listdir(INPL): return None   # nothing was ever written into levels.rpf
    for d in os.listdir(INPL):
        with open(os.path.join(INPL, d, "manifest.json")) as f: ms.append((json.load(f), d))
    ms.sort(key=lambda x: x[0]["made"]); first = {}; last = {}
    for m, d in ms:
        for it in m["items"]:
            o = it["offset"]
            need(o not in last or last[o] == it["sha_orig"], "light point backups don't follow on at %x" % o)
            first.setdefault(o, (os.path.join(INPL, d, it["orig"]), it["sha_orig"])); last[o] = it["sha_new"]
    out = []; os.makedirs(os.path.join(KEEP, "points"), exist_ok=True)
    with open(RPF, "rb") as f:
        for o, (p, h) in sorted(first.items()):
            stock = open(p, "rb").read(); need(sha(stock) == h, "backup damaged: " + p)
            f.seek(o); live = f.read(len(stock)); need(sha(live) == last[o], "levels.rpf isn't as last written at %x" % o)
            for tag, b in (("stock", stock), ("lit", live)):
                q = os.path.join(KEEP, "points", "%x.%s" % (o, tag))
                if not os.path.exists(q): open(q, "wb").write(b)
                need(fsha(q) == sha(b), "kept copy differs: " + q)
            out.append({"offset": o, "size": len(stock), "stock": h, "lit": last[o]})
    st = os.stat(RPF)
    return {"slots": out, "size": st.st_size, "mtime_lit": st.st_mtime_ns, "mtime_stock": ms[0][0]["mtime_ns"]}

def points_state(rec):
    if not rec: return "none"
    with open(RPF, "rb") as f:
        got = []
        for s in rec["slots"]:
            f.seek(s["offset"]); h = sha(f.read(s["size"])); got.append((h == s["stock"], h == s["lit"]))
    return "stock" if all(a for a, _ in got) else "lit" if all(b for _, b in got) else "MIXED"

def points_set(rec, tag):
    if not rec: return
    need(not T.game_running(), "close the game first")
    need(os.path.getsize(RPF) == rec["size"], "levels.rpf has another size now")
    data = {}
    for s in rec["slots"]:
        b = open(os.path.join(KEEP, "points", "%x.%s" % (s["offset"], tag)), "rb").read()
        need(sha(b) == s[tag] and len(b) == s["size"], "kept copy damaged"); data[s["offset"]] = b
    with open(RPF, "r+b") as f:
        for s in rec["slots"]:  # only over bytes this record knows
            f.seek(s["offset"]); need(sha(f.read(s["size"])) in (s["stock"], s["lit"]), "unknown bytes at %x" % s["offset"])
        for o, b in data.items(): f.seek(o); f.write(b)
        f.flush(); os.fsync(f.fileno())
    t = rec["mtime_" + tag]; os.utime(RPF, ns=(t, t))
    need(points_state(rec) == tag and os.stat(RPF).st_mtime_ns == t, "levels.rpf didn't read back right")
    print("  ok   light points in levels.rpf: " + tag)

def off():
    need(not T.game_running(), "close the game first")
    r = T.load_json(REC, None)
    if not (r and r["state"] in ("off", "partly")):
        packs = [m["name"] for m in D["mods"] if T._car_kind(m) and T.mod_state(m, P) == "on"]
        others = [n for n in OTHERS if mod(n) and T.mod_state(mod(n), P) == "on"]
        cs = T.load_json(T.COMBO_STATE, None) or {}
        r = {"state": "partly", "when": T.now_iso(), "packs": packs, "others": others, "combo": cs["staged"] if cs.get("active") else None,
             "hashes": hashes(packs, "dest"), "points": points_record(), "stores": {}, "storetex_owned": T.load_json(T.STORETEX_OWNED, None)}
        for s, p in T._storetex_mine(P).items(): r["stores"][s] = {"path": p, "sha": fsha(p)}
        T.save_json(REC, r)
    if r["combo"]: step(T.combo_revert())
    for n in r["packs"] + r["others"]: step(T.mod_set(n, False))
    for s, x in r["stores"].items():
        q = os.path.join(KEEP, "badge-stores", *s.split("/"))
        if os.path.exists(x["path"]):
            need(not os.path.exists(q), "already a kept " + q); os.makedirs(os.path.dirname(q), exist_ok=True); os.rename(x["path"], q)
            print("  ok   badge store parked: " + s)
    if r["storetex_owned"]: T.save_json(T.STORETEX_OWNED, dict(r["storetex_owned"], stores={}))
    points_set(r["points"], "stock")
    need(hashes(r["packs"], "store") == r["hashes"], "a parked pack file differs from before")
    r["state"] = "off"; T.save_json(REC, r); print("ALL CAR MODS ARE OFF. %d packs parked, %d files checked." % (len(r["packs"]), len(r["hashes"])))

def spot(s): return T.in_folder(P, "larp_mods", "rpf", *s.split("/"))   # a badge store's place in the main launcher

def on():
    need(not T.game_running(), "close the game first")
    r = T.load_json(REC, None); need(r and r["state"] in ("off", "partly"), "the car mods aren't switched off by this tool")
    r["state"] = "partly"; T.save_json(REC, r)
    points_set(r["points"], "lit")
    for s, x in r["stores"].items():
        q = os.path.join(KEEP, "badge-stores", *s.split("/"))
        if os.path.exists(q):
            x["path"] = spot(s); need(not os.path.exists(x["path"]), "something else is at " + x["path"]); os.makedirs(os.path.dirname(x["path"]), exist_ok=True); os.rename(q, x["path"])
        need(fsha(x["path"]) == x["sha"], "badge store differs: " + s)
    if r["storetex_owned"]: T.save_json(T.STORETEX_OWNED, r["storetex_owned"])
    for m in D["mods"]:  # the loader serves the full-detail packs
        if any(x.lower().endswith("\\" + T.LOADER_DLL) for x in (m.get("toggle") or {}).get("files", [])) and T.mod_state(m, P) == "off": step(T.mod_set(m["name"], True))
    for n in r["packs"] + r["others"]: step(T.mod_set(n, True))
    need(hashes(r["packs"], "dest") == r["hashes"], "a pack file differs from before")
    c = T.carnames_sync(); print("  " + (c["msg"] or "ok   car names"))
    if r["combo"] and not (T.load_json(T.COMBO_STATE, None) or {}).get("active"):
        c = T.combo_apply(r["combo"]); print("  " + c["msg"][:300])
        if not c["ok"]: print("  NOTE: everything is back except the add-on cars: their set has to be rebuilt (combined-patches\\compose_run.py). Don't load a save that has one of them.")
    r["state"] = "on"; T.save_json(REC, r); print("ALL CAR MODS ARE BACK ON, same files as before.")

def status():
    r = T.load_json(REC, None)
    if not r: return print("never switched off by this tool")
    print("record:", r["state"], "| packs on:", sum(T.mod_state(mod(n), P) == "on" for n in r["packs"] if mod(n)), "of", len(r["packs"]),
          "|", {n: T.mod_state(mod(n), P) for n in r["others"] if mod(n)}, "| add-on set on:", bool((T.load_json(T.COMBO_STATE, None) or {}).get("active")),
          "| light points:", points_state(r["points"]), "| badge stores live:", sum(os.path.exists(x["path"]) for x in r["stores"].values()))
if len(sys.argv) < 2 or sys.argv[1] not in ("off", "on", "status"): sys.exit(__doc__)
t = time.time(); {"off": off, "on": on, "status": status}[sys.argv[1]](); print("%.0f s" % (time.time() - t))
