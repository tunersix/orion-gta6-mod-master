"""Packs a release: Orion-<version>.zip with every file of the commit and orion-files.json, the list Orion's own update checks them against.

  py -3 -I release/make_release.py [tag or commit] [--to folder]      (without a folder: build)

It packs what is checked out and committed, nothing else: it stops when something in the folder isn't committed, or when the tag or commit
named isn't the one that is checked out. The version is VERSION in gta6tools.py. docs/releases/v<version>.md has to be there, and the first
entry in CHANGELOG.md has to be this version's. The finished zip has to pass the same check that every Orion makes before it updates itself.

The same commit gives the same bytes on every PC. Line endings come from .gitattributes alone (LF, and CRLF in the .cmd files), not from
this PC's git settings. Every file has the commit's time, in UTC. Nothing is compressed: how that turns out depends on Python's zlib.
"""
import argparse, hashlib, io, json, os, re, subprocess, sys, tarfile, time, zipfile

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOP)
sys.dont_write_bytecode = True
import self_update as U  # noqa: E402


def stop(why):
    sys.exit("No release was made: " + why)


def git(*args):
    r = subprocess.run(["git", "-C", TOP, *args], capture_output=True)
    if r.returncode:
        stop("git %s said: %s" % (args[-1], r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout


def committed(name):
    """-> the commit that is checked out, when it's the one named and nothing else is in the folder"""
    if git("rev-parse", "--show-prefix").strip():
        stop("%s isn't the top folder of a git clone." % TOP)
    head = git("rev-parse", "HEAD").decode().strip()
    if name and git("rev-parse", "--verify", name + "^{commit}").decode().strip() != head:
        stop("%s isn't what is checked out here. First: git checkout %s" % (name, name))
    dirty = git("status", "--porcelain").decode("utf-8", "replace").splitlines()
    if dirty:
        stop("these files aren't committed:\n" + "\n".join(dirty[:20]))
    return head


def contents():
    """{name: bytes} of the commit, as git archive gives them on a PC without line-ending settings of its own"""
    tar = git("-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", "--format=tar", "HEAD")
    out = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t:
            if m.isfile():
                out[m.name] = t.extractfile(m).read()
            elif not m.isdir():
                stop("%s is a link." % m.name)
    return out


def version_of(files, name):
    """The version, when all the places that name one agree."""
    text = lambda f: files.get(f, b"").decode("utf-8")
    got = re.findall(r'(?m)^VERSION = "(\d+\.\d+\.\d+)"$', text("gta6tools.py"))
    if len(got) != 1:
        stop("gta6tools.py has to say VERSION = \"1.2.3\" once.")
    v = got[0]
    if name and name != "v" + v and not re.fullmatch("[0-9a-f]{7,40}", name):
        stop("VERSION in gta6tools.py is %s, so the tag has to be v%s, not %s." % (v, v, name))
    if not files.get("docs/releases/v%s.md" % v, b"").strip():
        stop("docs/releases/v%s.md isn't there." % v)
    top = re.search(r"(?m)^## +(\S+)", text("CHANGELOG.md"))
    if not top or top.group(1) != v:
        stop("the first entry in CHANGELOG.md is %s, but VERSION in gta6tools.py is %s." % (top.group(1) if top else "missing", v))
    if not U.ENABLED:
        stop("ENABLED is False in self_update.py: who installs this would never get another update.")
    return v


def pack(files, version, commit, when):
    """-> the zip's bytes"""
    sums = {n: hashlib.sha256(files[n]).hexdigest() for n in sorted(files)}
    listed = json.dumps({"version": version, "files": sums}, indent=1) + "\n"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.comment = commit.encode()   # (as git archive does)
        for n, b in sorted(dict(files, **{U.FILES: listed.encode()}).items()):
            i = zipfile.ZipInfo("Orion-%s/%s" % (version, n), time.gmtime(when)[:6])
            i.create_system, i.external_attr = 3, 0o100644 << 16   # (Python puts this PC's own system there)
            z.writestr(i, b)
    return out.getvalue()


def main():
    a = argparse.ArgumentParser(description="Packs Orion-<version>.zip from the commit that is checked out.")
    a.add_argument("name", nargs="?", help="tag or commit: has to be the one that is checked out")
    a.add_argument("--to", default=os.path.join(TOP, "build"), help="folder for the zip (build)")
    a = a.parse_args()
    commit = committed(a.name)
    files = contents()
    version = version_of(files, a.name)
    b = pack(files, version, commit, int(git("log", "-1", "--format=%ct")))
    try:
        U.read_package(b, version)
    except U.Refused as e:
        stop("Orion's own update would refuse it. " + str(e))
    os.makedirs(a.to, exist_ok=True)
    path = os.path.join(os.path.abspath(a.to), "Orion-%s.zip" % version)
    with open(path + ".part", "wb") as f:
        f.write(b)
    os.replace(path + ".part", path)
    print("%s\ncommit  %s\nfiles   %d and %s\nsize    %d\nsha256  %s" % (path, commit, len(files), U.FILES, len(b), hashlib.sha256(b).hexdigest()))


if __name__ == "__main__":
    main()
