"""What Orion knows about CNF (cnf.exe), a launcher that starts no mods by itself.

Mods only start there with a loader beside cnf.exe. The public one is cnf-loader, a project of its own (GPL-3.0; nothing of it is in
Orion): a file called avrt.dll that starts every .dll and .asi in bin\\mods, and VISE. CNF's DLC pack is a file of the same name in the
same folder, so only one of the two can be there. Orion tells them apart and leaves them alone: it never puts an avrt.dll there, and
never moves or replaces one. VISE starts in CNF without it too, by its own xinput1_4.dll, but then nothing in bin\\mods does.
Nothing in this file changes anything on the PC.
"""
import hashlib
import os
import re

PAGE = "https://github.com/scarlettdoppler/cnf-loader"
REPO = "scarlettdoppler/cnf-loader"
CORE = "vise_core.dll"   # VISE itself: cnf-loader starts it, or VISE's own xinput1_4.dll
OFF = ".disabled"   # what cnf-loader's own manager (cnf-mods.exe) puts behind a file's name to switch it off
PICTURES_OK = (0, 3, 6)   # the first cnf-loader with which VISE's texture plugin works (before it the game ends, exit code 3)
LOADERS = {  # SHA-256 of avrt.dll in each release of cnf-loader, as its release notes give it
    "b59ef6e5ad4816c9036a1188945492a0145035f356f0e540a64e16d2a0c13bc6": "0.3.6",
    "280fd0cffc93995d80139f0895ea34dcf67c835308a77417c90e1accf70ce9f1": "0.3.5",
    "819352045414d2b88b02b8ca5de5964c5d09160ba24bee761ccbba5f1aa28ce4": "0.3.4",
    "2cf76ca24b20fef7ebb0170a0594cf7bf23bb279270dd3a80455ec75d893f1d7": "0.3.3",
    "f7b034f810d92d9a759d0032f28c9f4dd9e49f6b323afc0d457e4966b1f4956c": "0.3.2",
    "45711133785a2da064cca790be15d43bfd00ade3b5fc836b47baafc803834372": "0.3.1",
    "d10ec61ab3df6c7638780361ee629d110de08a2175e05c523b02613341d18b20": "0.3.0",
    "1e25ef281efb0e8a0f46bcd0addb6198f06fc37f2d985bc0817ceef5a35901c0": "0.1.0",
}
DLC = {"ead5a195386c632174239b5aa4c0d55b811b4cb611f870ad614b7e8e60a2d7bc": ("0.0.3", "ee424ca0e9")}   # (version, the CNF build it's for)
BESIDE = ("avrt.dll", "winmm.dll", "xinput1_4.dll", "wevtapi.dll", "version.dll", "dinput8.dll", "dxgi.dll", "winhttp.dll")   # names of
# Windows' own files: a .dll called that belongs beside cnf.exe, which starts it in Windows' place, and not in the mods folder
PICTURES = (".dgtex", ".carpatch", ".zft")
KNOWN = (  # letters and digits of a mod's name or file, the last version this was seen with, what happens
    ("nativefirstperson", "0.7.1", "NativeFirstPerson ends the game in CNF (exit code 3, seen with 0.7.1 and cnf-loader)."),
    ("valoriaweather", "0.4.4", "Valoria Weather loads in CNF but stays off (seen with 0.4.4 and cnf-loader)."),
    ("jfpcnativecontrols", "1.6.0", "JF PC Native Controls up to 1.6.0 can crash CNF at the start: take 1.7.0-rc.2 or newer."),
    ("vicegaragepics", "0.4.1", "ViceGaragePics shows no pictures in CNF (seen with 0.4.1)."),
)
VISE_ONLY = "VISE alone starts its plugins and scripts, but not the .dll and .asi mods in CNF's mods folder: those need cnf-loader (%s)." % PAGE
VISE_BY = " In CNF, cnf-loader's own manager (cnf-mods.exe) installs it: " + PAGE
GARAGE = " If you use Two-Car Garages, don't load your save until it's back on: cars in a second garage bay could be lost."


def _once(read):
    """Remember what was read from a file for as long as it stays the same file."""
    seen = {}

    def get(p):
        try:
            st = os.stat(p)
            key = (os.path.normcase(p), st.st_size, st.st_mtime_ns)
            if key not in seen:
                with open(p, "rb") as f:
                    seen[key] = read(f.read())
            return seen[key]
        except OSError:
            return None
    return get


@_once
def avrt(b):
    """Which avrt.dll is it? (kind, version, the CNF build it's made for); kind is cnf-loader, dlc or other. None: no such file."""
    sha, text = hashlib.sha256(b).hexdigest(), b.replace(b"\0", b"")   # (without the zeros, wide text reads like plain text)
    if sha in LOADERS or b"cnf_loader_first" in text:
        return "cnf-loader", LOADERS.get(sha, ""), ""
    if sha in DLC or b"cnf-owned-addon" in text:
        return ("dlc",) + DLC.get(sha, ("", ""))
    return "other", "", ""


@_once
def build(b):
    """The build number in cnf.exe (it has no version of its own), or ""."""
    found = set(re.findall(rb"\0([0-9a-f]{10})\0", b))
    return found.pop().decode() if len(found) == 1 else ""


@_once
def _names_cnf(b):
    said = rb"(?i:cnf\.exe)|(?<![A-Za-z0-9_])CNF(?![A-Za-z0-9_])"
    return any(re.search(said, run.replace(b"\0", b"")) for run in re.findall(rb"[ -~]{6,}|(?:[ -~]\0){6,}", b))   # (in text, not by chance)


def made_for(path):
    """Does this file say anywhere that it knows CNF? (A build of a mod made for CNF does, the usual one mostly doesn't.)"""
    return bool(_names_cnf(path))


def _there(home, *name):
    return os.path.isfile(os.path.join(home, *name))


def _nums(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))


def loader(home, files=()):
    """What starts the mods in this CNF: (kind, name, version), or None. files: names of files that are about to be there, too."""
    a = avrt(os.path.join(home, "avrt.dll"))
    if a and a[0] == "cnf-loader":
        return a[0], "cnf-loader", a[1]
    return ("vise", "VISE", "") if _there(home, "xinput1_4.dll") and (CORE in files or _there(home, CORE)) else None


def left_out(home, files):
    """What nothing there starts, in words: VISE alone leaves CNF's mods folder be. files: a mod's, with their full paths."""
    if (loader(home) or ("",))[0] != "vise":
        return []
    top = os.path.dirname(home)
    types = (".dll",) if any(_there(top, x + ".cmd") for x in ("PLAY", "START", "MAKE")) else (".dll", ".asi")   # (one of these above bin,
    # and VISE takes CNF for another launcher: then it starts the .asi files in the mods folder as well)
    mods = os.path.normcase(os.path.join(home, "mods"))
    return [VISE_ONLY] if any(os.path.normcase(os.path.dirname(f)) == mods and f.lower().endswith(types) for f in files) else []


def garage(files):
    """What to say when the loader that serves Two-Car Garages is switched off."""
    return GARAGE if any(os.path.basename(f).lower() == "vicerpf_mods.dll" for f in files) else ""


def why_not(home, files=()):
    """Why a mod put into this CNF wouldn't start, and what to do about it. "" when a loader is there. files: see loader()"""
    if loader(home, files):
        return ""
    if _there(home, "xinput1_4.dll") and _there(home, "vise-bundle.json"):
        return "VISE, which starts the mods in this CNF, is off (its %s isn't beside cnf.exe). Switch VISE on first." % CORE
    a = avrt(os.path.join(home, "avrt.dll"))
    return "CNF starts no mods by itself, and no mod loader is in its folder yet. Get cnf-loader first: %s (its avrt.dll goes beside cnf.exe)." % PAGE + (
        " The avrt.dll there now is %s. Only one file of that name can be there, so you have to choose." % (
            "CNF's DLC pack" if a[0] == "dlc" else "from something else") if a else "")


def _old(home):
    """Is it a cnf-loader from before VISE's texture plugin works with it?"""
    k = loader(home)
    return bool(k and k[0] == "cnf-loader" and k[2] and _nums(k[2]) < PICTURES_OK)


def about(home):
    """For the window: what's missing before mods start, the parts that are there, and what to look out for."""
    k, a, mine = loader(home), avrt(os.path.join(home, "avrt.dll")), build(os.path.join(home, "cnf.exe"))
    parts, look = [], []
    if k:
        parts.append(("%s %s" % k[1:]).strip())
    if a and a[0] == "dlc":
        parts.append(("DLC pack " + a[1]).strip())
        if a[2] and mine and a[2] != mine:
            look.append("The DLC pack there is made for another CNF build (%s), so it does nothing in this one." % a[2])
    parts += [n for n, f in (("VISE", (CORE,)), ("ViceHook", ("mods", "ViceHook.dll"))) if n not in parts and _there(home, *f)]
    if _old(home):
        look.append("cnf-loader %s is there: before 0.3.6 the game ends when VISE shows the pictures of a texture mod. Update it." % k[2])
    if k and k[0] == "cnf-loader" and "VISE" in parts and "ViceHook" in parts:
        look.append("VISE and ViceHook are both there. cnf-loader's page says to use only one of them.")
    mods = os.path.join(home, "mods")
    look += left_out(home, [os.path.join(mods, f) for f in os.listdir(mods)] if os.path.isdir(mods) else [])
    return {"need": why_not(home), "page": PAGE, "parts": parts, "look": look}


def warn(home, name, files, version="", here=lambda f: None):
    """What is known to go wrong with this mod in CNF: a list of sentences. here(file): that file's full path, to look inside."""
    last, kind = lambda x: x.replace("\\", "/").rsplit("/", 1)[-1].lower(), (loader(home) or ("",))[0]
    said = [re.sub(r"[^a-z0-9]", "", last(x)) for x in [name] + list(files)]
    out = [what for key, seen, what in KNOWN if any(s.startswith(key) for s in said)
           and (not _nums(version) or _nums(version)[:3] <= _nums(seen))]
    tex = next((f for f in files if last(f) == "vise-textures.asi"), None)
    if (tex or any(f.lower().endswith(".dgtex") for f in files)) and (_old(home) or kind != "cnf-loader"):
        p = (here(tex) if tex else None) or os.path.join(home, "plugins", "vise-textures.asi")
        if not made_for(p):   # (a build of it made for CNF is fine without cnf-loader)
            out.append("VISE's texture plugin (vise-textures.asi) ends the game in CNF (exit code 3 or 4) without cnf-loader 0.3.6 or newer.")
    return out


def empty_cache(files):
    """What to do after a mod with pictures or models came, went or changed."""
    return " Empty CNF's texture cache too (CNF's settings, System tab), or the old pictures stay." if any(f.lower().endswith(PICTURES) for f in files) else ""


def package(files, at, bare, home=""):
    """Why a download can't go in as a mod: it is, or brings, a file that belongs beside cnf.exe. files: its paths; at(f): a file's full
    path; bare: CNF is the main launcher; home: CNF's folder, if it's on this PC."""
    what = {"cnf-loader": "cnf-loader, which starts the mods in CNF", "dlc": "CNF's DLC pack"}
    for f in files:
        b = f.rsplit("/", 1)[-1].lower()
        new = (avrt(at(f)) or ("",))[0] if b == "avrt.dll" else ""
        if new not in what and not (bare and b in BESIDE and "/" not in f):
            continue
        now = (avrt(os.path.join(home, b)) or ("",))[0] if new and home else ""
        return "%s It goes beside cnf.exe, by hand and with CNF closed.%s Nothing was changed." % (
            "This is %s: a part of the launcher, not a mod." % what[new] if new in what else "%s isn't a mod for the mods folder." % f,
            " The avrt.dll there now is %s, and the new file would replace it: only one of them can be there." % what.get(now, "a different one")
            if now and now != new else "")
    return ""
