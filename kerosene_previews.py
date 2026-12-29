"""Kerosene spawner previews for Orion's car packs.

Kerosene's Vehicle Spawner draws each car's picture from the game's UI texture store,
<game>\\data\\ttdb\\ui\\ttdb_ui.ttpf, texture GRID_SML_L_VEH_<MODEL> (512 x 256, BC7), and it reads that store from the
folder named by game_folder= in mods\\Kerosene\\settings.ini (src\\vpreview.cpp). Kerosene ships and writes no pictures.

This keeps a private copy of that store, with the picture of every GTA car that a switched-on car pack (or a VCS mod)
replaces swapped for that pack's own picture (car-builds\\cars\\<port>\\renders\\<port>_card.png), and points
Kerosene's game_folder= at it. The game's own store and the game's menus are never changed: only Kerosene reads the copy.
With no modded cars on, game_folder= goes back to the game folder.

  py kerosene_previews.py status     what would be shown, nothing written
  py kerosene_previews.py refresh    rebuild the copy if the set of cars changed, and point Kerosene at it
  py kerosene_previews.py undo       point Kerosene back at the game folder (the copy stays, for a later refresh)

Orion calls refresh() after a car pack, preset or VCS switch. The game must be closed. Needs vicerpf.exe 0.5.0
(github.com/0x000NULL/vicerpf, in the tools folder of your Orion data) and Pillow.
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))):  # beside gta6tools.py
    if os.path.isfile(os.path.join(_p, "gta6tools.py")):
        sys.path.insert(0, _p)
        break
import gta6tools as T  # noqa: E402

WORK = os.path.join(T.STATE, "kerosene-previews")
STORE_REL = os.path.join("data", "ttdb", "ui", "ttdb_ui.ttpf")
COPY_DIR = os.path.join(WORK, "game")  # Kerosene's game_folder= while modded cars are on: COPY_DIR\data\ttdb\ui\ttdb_ui.ttpf
INFO = os.path.join(WORK, "kerosene-previews.json")
SIZE = (512, 256)  # the store's vehicle pictures (Kerosene's card is 2:1)

# Kerosene's picture names that aren't GRID_SML_L_VEH_<MODEL> (vpreview.cpp kNames)
NAMES = {
    "cometretro": "GRID_SML_L_VEH_COMET_RETRO", "italirsx": "GRID_SML_L_VEH_ITALI_RSX",
    "wymankitcar": "GRID_SML_L_VEH_WYMAN_KITCAR", "216cstreamer": "GRID_SML_L_VEH_216C_STREAMER",
    "comet7": "GRID_SML_L_VEH_COMET7_EXCON_MOTEL_SALTON_PRESET1",
    "gauntlet5": "GRID_SML_L_VEH_GAUNTLET5_EXCON_SHIPPINGCONTAINER_PRESET1",
    "tulip2": "GRID_SML_L_VEH_TULIP2_CMP_S4S_IMPORTGARAGE_PRESET01",
    "baller8": "GRID_SML_L_VEH_BALLER8_UNIQUE_WASHINGTONBEACH_BLACK_PRESET1",
    "coastguard": "GRID_SML_L_VEH_COASTGUARD_POLICE", "polmav": "GRID_SML_L_VEH_POLMAV_UNIQUE_POLICESPECIAL_PRESET1",
    "digger": "GRID_SML_L_VEH_DIGGER_BUCKET", "taco": "GRID_SML_L_VEH_TACO_TRUCK",
}


def texture_name(model):
    return NAMES.get(model.lower(), "GRID_SML_L_VEH_" + model.upper())


def settings_path(paths):
    return T.in_folder(paths, "runner", "mods", "Kerosene", "settings.ini")


def _card(port):
    p = os.path.join(T.CARPORT, "cars", port, "renders", "%s_card.png" % port)
    return p if os.path.isfile(p) else None


def _ports_by_vcs_name():
    """{lowercase VCS mod name / pack name / port folder: port folder} from car-builds\\cars\\*\\vcs2pack.json."""
    out = {}
    cars = os.path.join(T.CARPORT, "cars")
    for d in os.listdir(cars) if os.path.isdir(cars) else []:
        out.setdefault(d.lower(), d)
        j = T.load_json(os.path.join(cars, d, "vcs2pack.json"), None) or {}
        for k in (os.path.basename(str(j.get("source") or "").rstrip("\\/")), str(j.get("pack") or "")):
            if k:
                out.setdefault(k.lower(), d)
    return out


def active(data=None):
    """{GTA model: {"car": name shown in Orion, "port": car-builds folder, "card": png or None}} for the modded cars on now."""
    data = data or T.load_tracked()
    paths = data["paths"]
    on = T._switchable(data)
    out = {}
    for n, c in T.cars_view(data, []).items():
        if on.get(n) and c.get("host"):
            card = _card(c["dir"]) if c.get("dir") else None
            if card or c["host"] not in out:  # two packs on for one car (a download + a full-detail pack): the one with a render
                out[c["host"]] = {"car": n, "port": c.get("dir"), "card": card}
    byname = _ports_by_vcs_name()
    for host, vname in T._vcs_hosts(paths).items():  # VCS mods (only while the VCS set is switched on)
        if host not in out:
            port = byname.get(vname.lower())
            out[host] = {"car": "VCS: " + vname, "port": port, "card": _card(port) if port else None}
    return out


def _signature(cars):
    return {h: [c["card"], int(os.path.getmtime(c["card"]))] for h, c in sorted(cars.items()) if c["card"]}


def picture(card, out):
    """The card render (640 x 360) as the store's 512 x 256: the middle 2:1 band, scaled."""
    from PIL import Image
    im = Image.open(card).convert("RGB")
    w, h = im.size
    bh = min(h, round(w / 2))
    top = (h - bh) // 2
    im = im.crop((0, top, w, top + bh)).resize(SIZE, Image.LANCZOS).convert("RGBA")
    im.save(out, "PNG")


def _ini_get(text, key):
    m = re.search(r"(?im)^\s*%s\s*=(.*)$" % re.escape(key), text)
    return m.group(1).strip() if m else None


def _ini_set(path, key, value):
    raw = open(path, "rb").read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3 if bom else 0:].decode("utf-8")
    nl = "\r\n" if "\r\n" in text else "\n"
    if re.search(r"(?im)^\s*%s\s*=.*$" % re.escape(key), text):
        text = re.sub(r"(?im)^(\s*%s\s*=).*$" % re.escape(key), lambda m: m.group(1) + value, text, count=1)
    else:
        text = text.rstrip("\r\n") + nl + "%s=%s" % (key, value) + nl
    tmp = path + ".kp-tmp"
    with open(tmp, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    os.replace(tmp, path)


def _point(paths, folder, info):
    """Set Kerosene's game_folder= (one backup of settings.ini, the first time)."""
    ini = settings_path(paths)
    if not ini or not os.path.isfile(ini):
        return "Kerosene's settings.ini wasn't found (%s)." % ini
    cur = _ini_get(open(ini, encoding="utf-8-sig").read(), "game_folder")
    if "original_game_folder" not in info:
        info["original_game_folder"] = cur if cur is not None else ""
        shutil.copy2(ini, os.path.join(WORK, "settings.ini.before-kerosene-previews"))
    if (cur or "") != folder:
        _ini_set(ini, "game_folder", folder)
    return None


def _run(args, timeout=900):
    r = subprocess.run([T._vicerpf_exe()] + args, capture_output=True, timeout=timeout, creationflags=getattr(T, "NO_WINDOW", 0))
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def build(cars, paths, say=print):
    """Write the store copy into WORK\\build, check it, then swap it in as COPY_DIR. -> None or an error."""
    game = paths["game"]
    mod = os.path.join(WORK, "mod")
    pics = os.path.join(mod, STORE_REL)  # data\ttdb\ui\ttdb_ui.ttpf\<texture>.png: vicerpf's form for a store's texture
    if os.path.isdir(mod):
        shutil.rmtree(mod)  # (this script's own work folder)
    os.makedirs(pics)
    for host, c in sorted(cars.items()):
        picture(c["card"], os.path.join(pics, texture_name(host) + ".png"))
        say("  %s -> %s (%s)" % (texture_name(host), c["car"], os.path.basename(c["card"])))
    out = os.path.join(WORK, "build")
    if os.path.isdir(out):
        shutil.rmtree(out)
    say("Packing the store copy (845 MB, a few seconds)...")
    code, txt = _run(["mod", "pack", game, mod, "-o", out])
    built = os.path.join(out, STORE_REL)
    if code or not os.path.isfile(built):
        return "vicerpf mod pack failed: " + txt.strip()[-600:]
    code, txt = _run(["verify", built])
    if code:
        return "The store copy didn't verify: " + txt.strip()[-600:]
    back = os.path.join(WORK, "readback")  # each picture read back from the copy
    if os.path.isdir(back):
        shutil.rmtree(back)
    for host in cars:
        code, txt = _run(["convert", os.path.join(built, texture_name(host)), "-o", back], timeout=300)
        if code or not os.path.isfile(os.path.join(back, "ttdb_ui.ttpf", texture_name(host) + ".png")):
            return "%s didn't read back from the copy: %s" % (texture_name(host), txt.strip()[-300:])
    dest = os.path.join(COPY_DIR, STORE_REL)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    os.replace(built, dest)  # same drive: a rename; the previous copy (this script's own) is replaced
    return None


def refresh(progress=None):
    say = progress or print
    if T.game_running():
        return {"ok": False, "msg": "Kerosene previews: close the game first."}
    data = T.load_tracked()
    paths = data["paths"]
    os.makedirs(WORK, exist_ok=True)
    info = T.load_json(INFO, {}) or {}
    cars = {h: c for h, c in active(data).items() if c["card"]}
    sig = _signature(cars)
    if not cars:
        err = _point(paths, info.get("original_game_folder") or paths["game"], info)
        info["shown"] = {}
        T.save_json(INFO, info)
        return {"ok": not err, "msg": err or "Kerosene previews: no modded cars on, Kerosene shows the game's own pictures."}
    if info.get("signature") != sig or not os.path.isfile(os.path.join(COPY_DIR, STORE_REL)):
        if not T._vicerpf_exe():
            return {"ok": False, "msg": "Kerosene previews: vicerpf.exe not found (put it in %s)." % T.VICERPF_EXES[0]}
        err = build(cars, paths, say)
        if err:
            return {"ok": False, "msg": "Kerosene previews: nothing changed. " + err}
        info.update(signature=sig, built=dt.datetime.now().isoformat(timespec="seconds"))
    err = _point(paths, COPY_DIR, info)
    info["shown"] = {h: c["car"] for h, c in cars.items()}
    T.save_json(INFO, info)
    if err:
        return {"ok": False, "msg": "Kerosene previews: " + err}
    return {"ok": True, "msg": "Kerosene previews: the spawner shows the mod's picture for %d car%s (%s). Takes effect next "
                               "time the game starts." % (len(cars), "" if len(cars) == 1 else "s", ", ".join(sorted(cars)))}


def undo():
    if T.game_running():
        return {"ok": False, "msg": "Close the game first."}
    data = T.load_tracked()
    info = T.load_json(INFO, {}) or {}
    err = _point(data["paths"], info.get("original_game_folder") or data["paths"]["game"], info)
    T.save_json(INFO, info)
    return {"ok": not err, "msg": err or "Kerosene reads the game's own pictures again (game_folder= put back)."}


def status():
    data = T.load_tracked()
    ini = settings_path(data["paths"])
    cur = _ini_get(open(ini, encoding="utf-8-sig").read(), "game_folder") if ini and os.path.isfile(ini) else None
    print("Kerosene settings.ini: %s\n  game_folder=%s" % (ini, cur))
    print("Store copy: %s (%s)" % (COPY_DIR, "built" if os.path.isfile(os.path.join(COPY_DIR, STORE_REL)) else "not built"))
    cars = active(data)
    if not cars:
        print("No modded cars on: Kerosene would show the game's own pictures.")
    for h, c in sorted(cars.items()):
        print("  %-12s %-52s %s" % (h, texture_name(h), ("-> %s" % c["car"]) + ("" if c["card"] else "  (no card render: stock picture stays)")))


if __name__ == "__main__":
    cmd = (sys.argv[1:] or ["status"])[0]
    if cmd == "status":
        status()
    elif cmd in ("refresh", "undo"):
        r = refresh() if cmd == "refresh" else undo()
        print(r["msg"])
        sys.exit(0 if r["ok"] else 1)
    else:
        print(__doc__)
