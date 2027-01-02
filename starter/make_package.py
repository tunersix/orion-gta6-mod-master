"""Packs the CNF mod starter: CNF-starter-<version>.zip, with what a person needs and nothing else.

  python -I make_package.py [--to folder]          (without a folder: dist)
  python -I make_package.py --built folder         packs a build that is there already, instead of building it here

It builds the starter twice, in two folders with different names, and stops when the two differ. Then it looks at what it is about to pack and stops
when something doesn't fit: a version that isn't the same everywhere, a setting that the program and the ini don't agree on, a function of Windows'
wevtapi.dll that ours doesn't pass on, a file that needs more of Windows than it should, a name or a folder of this PC in any file. Last it opens the
finished zip again and compares it with what went in.

The same source and the same compiler give the same zip, on any PC: every file has one fixed date, line endings are made here, and nothing is
compressed (how that turns out depends on Python's zlib).
"""
import argparse, hashlib, io, json, os, re, struct, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "src")
DLL, ASI, INI = "wevtapi.dll", "plugins/zz-cnf-starter.asi", "mods/cnf-starter.ini"   # what goes beside cnf.exe
LIST, TEXTS = "cnf-starter.json", ("LICENSE", "README.txt")                             # what stays in the zip
DATE = (2027, 1, 1, 12, 0, 0)                                                            # of every file in the zip
NEEDS = {DLL: {"kernel32.dll", "user32.dll", "ole32.dll"}, ASI: {"kernel32.dll"}}        # more of Windows isn't used
OWN = {"cnf_starter_vise_hold": 100, "cnf_starter_version": 101}                         # exported on top of Windows' 45
COMMON = {"user", "admin", "administrator", "owner", "public", "default", "runneradmin"}  # names of accounts that say nothing about anybody


def read(*path):
    with open(os.path.join(*path), "rb") as f:
        return f.read()


def text(*path):
    """A text file with Windows' line endings, whatever git made of them"""
    return read(*path).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


class Dll:
    """What a finished file says about itself: 64-bit DLL or not, which functions it has, what it needs, its debug data"""

    def __init__(self, b):
        self.b, pe = b, struct.unpack_from("<I", b, 60)[0]
        machine, count, _, _, _, size, kind = struct.unpack_from("<HHIIIHH", b, pe + 4)
        opt = pe + 24
        self.good = b[:2] == b"MZ" and b[pe:pe + 4] == b"PE\0\0" and machine == 0x8664 and bool(kind & 0x2000)
        self.dirs = [struct.unpack_from("<II", b, opt + 112 + 8 * i) for i in range(16)]
        self.parts = [struct.unpack_from("<IIII", b, opt + size + 40 * i + 8) for i in range(count)]

    def at(self, rva):
        return next(raw + rva - start for room, start, size, raw in self.parts if start <= rva < start + max(room, size))

    def name(self, rva):
        o = self.at(rva)
        return self.b[o:self.b.index(b"\0", o)].decode("ascii")

    def exports(self):
        """{name: number}"""
        if not self.dirs[0][0]:
            return {}
        base, _, n, _, names, numbers = struct.unpack_from("<6I", self.b, self.at(self.dirs[0][0]) + 16)
        return {self.name(struct.unpack_from("<I", self.b, self.at(names) + 4 * i)[0]): base + struct.unpack_from("<H", self.b, self.at(numbers) + 2 * i)[0]
                for i in range(n)}

    def imports(self):
        out, o = set(), self.at(self.dirs[1][0])
        while struct.unpack_from("<I", self.b, o + 12)[0]:
            out.add(self.name(struct.unpack_from("<I", self.b, o + 12)[0]).lower())
            o += 20
        return out

    def debug(self):
        """The kinds of debug data. 2 would name the .pdb file with its whole path; 13 and 16 hold sizes and a checksum"""
        rva, size = self.dirs[6]
        return {struct.unpack_from("<I", self.b, self.at(rva) + 28 * i + 12)[0] for i in range(size // 28)} if rva else set()

    def details(self, key):
        """A text of the details that Windows shows about the file, read the way Orion reads it"""
        m = re.search(key.encode("utf-16-le") + rb"(?:\0\0){1,2}((?:[ -~]\0)+)\0\0", self.b)
        return m[1].decode("utf-16-le") if m else ""


def source_sum():
    """One checksum over src: of every file its name and its text, whatever line endings git gave it. So a zip that was made from an older source shows"""
    h = hashlib.sha256()
    for n in sorted(os.listdir(SRC)):
        h.update(n.encode() + b"\n" + read(SRC, n).replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def names_of_this_pc():
    e = os.environ
    all_ = {e.get("USERNAME", ""), e.get("COMPUTERNAME", ""), e.get("USERDOMAIN", ""), os.path.basename(e.get("USERPROFILE", ""))}
    return sorted({n.lower() for n in all_ if len(n) > 3} - COMMON)


def personal(name, b, names):
    """Folders and names of a PC in a file, as plain text or as Windows' wide text"""
    out = []
    for t in (b.decode("latin-1"), b[::2].decode("latin-1"), b[1::2].decode("latin-1")):
        for m in re.finditer(r"(?i)(?<![a-z])[a-z]:[\\/][^\s\0\"'<>|]{2,}|[\\/]users[\\/][^\s\0]+|[^\s\0\\/]+\.pdb", t):
            out.append("%s names a folder or file of a PC: %s" % (name, m[0][:80]))
        for n in names:
            if re.search(r"(?i)(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(n), t):
                out.append("%s holds the name of this PC or its user" % name)
    return sorted(set(out))


def settings(code, ini):
    """The program and its ini have to agree: the same keys, the same standard values. -> what doesn't fit"""
    knows = {(s, k): v for s, k, v in re.findall(r'setting\(L"(\w+)", L"(\w+)", (-?\w+)\)', code)}
    says, section = {}, ""
    for line in ini.splitlines():
        line = line.strip()
        head = re.fullmatch(r"\[(\w+)\]", line)
        section = head[1] if head else section
        m = re.fullmatch(r"(?:; )?(\w+)=(-?\d+)", line)
        if m and section in ("starter", "wait"):
            says[section, m[1]] = m[2]
    out = ["cnf-starter.ini doesn't explain [%s] %s" % k for k in sorted(knows.keys() - says.keys())]
    out += ["cnf-starter.ini explains [%s] %s, which the program doesn't know" % k for k in sorted(says.keys() - knows.keys())]
    return out + ["[%s] %s is %s in cnf-starter.ini and %s in the program" % (k + (says[k], knows[k])) for k in sorted(knows.keys() & says.keys()) if says[k] != knows[k]]


def check(files, src, names):
    """Everything that is wrong with the files of a package ({name in the zip: bytes}). SRC: the source they were made from ({name: text})"""
    about, out = json.loads(files[LIST]), []
    version, build = about["version"], about["cnf"][0]
    dll, asi = Dll(files[DLL]), Dll(files[ASI])
    for name, d in ((DLL, dll), (ASI, asi)):
        if not d.good:
            out.append("%s is no 64-bit DLL" % name)
            continue
        if d.imports() - NEEDS[name]:
            out.append("%s needs more than expected: %s" % (name, ", ".join(sorted(d.imports() - NEEDS[name]))))
        if d.debug() - {13, 16}:
            out.append("%s has debug data in it" % name)
    for key, want in (("ProductName", "CNF mod starter"), ("FileVersion", version), ("ProductVersion", version)):
        if dll.details(key) != want:
            out.append("%s: Windows shows %s as %r, not %r" % (DLL, key, dll.details(key), want))
    if build.encode() not in files[DLL]:
        out.append("%s isn't made for CNF build %s" % (DLL, build))
    want = {n: i + 1 for i, n in enumerate(re.findall(r'"(\w+)"', src["names.inc"]))}
    if len(want) != 45 or dll.exports() != {**want, **OWN}:
        odd = {n for n, i in {**want, **OWN}.items() if dll.exports().get(n) != i} | dll.exports().keys() - want.keys() - OWN.keys()
        out.append("%s doesn't have the functions it should have: %s" % (DLL, ", ".join(sorted(odd)[:5]) or "the list has not 45 names"))
    if "vise_plugin_start_early" not in asi.exports():
        out.append("%s has no vise_plugin_start_early: VISE wouldn't ask it" % ASI)
    out += settings("".join(t for n, t in src.items() if n.endswith(".cpp")), files[INI].decode("ascii", "replace"))
    readme = files["README.txt"].decode("ascii", "replace")
    if version not in readme.split("\n")[0]:
        out.append("README.txt doesn't begin with the version")
    out += ["README.txt doesn't tell where %s goes" % n for n in (DLL, ASI, INI) if n.replace("/", "\\") not in readme]
    if build not in readme:
        out.append("README.txt doesn't name CNF's build %s" % build)
    for name in TEXTS + (INI,):
        if any(c > 126 or c < 32 and c not in (10, 13) for c in files[name]):
            out.append("%s has something else than plain letters in it" % name)
        out += ["%s: line %d is too long" % (name, i) for i, l in enumerate(files[name].split(b"\r\n"), 1) if len(l) > 140]
    for name, b in files.items():
        out += personal(name, b, names)
    if about["files"] != {n: hashlib.sha256(files[n]).hexdigest() for n in (DLL, ASI, INI)}:
        out.append("%s doesn't fit the files" % LIST)
    if about.get("source") != source_sum():
        out.append("it was made from another source than the one in src")
    return out


def build(to):
    r = subprocess.run([os.path.join(SRC, "build.cmd"), to], capture_output=True, text=True, errors="replace")
    if r.returncode:
        stop("the build failed:\n" + (r.stdout + r.stderr).strip()[-3000:])
    return {DLL: read(to, DLL), ASI: read(to, *ASI.split("/")), INI: text(SRC, "cnf-starter.ini")}


def pack(files):
    """-> the bytes of the zip"""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for name, b in files.items():
            i = zipfile.ZipInfo(name, DATE)
            i.create_system, i.external_attr = 0, 0x20   # as if Windows had packed it, on any PC
            z.writestr(i, b)
    return out.getvalue()


def stop(why):
    sys.exit("No package was made: " + why)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--to", default=os.path.join(HERE, "dist"))
    a.add_argument("--built")
    a = a.parse_args()
    src = {n: read(SRC, n).decode("utf-8") for n in os.listdir(SRC)}
    version, build_of_cnf = (re.search(r'#define STARTER_%s "([\w.]+)"' % k, src["version.h"])[1] for k in ("VERSION", "CNF"))
    if a.built:
        files = {DLL: read(a.built, DLL), ASI: read(a.built, *ASI.split("/")), INI: text(SRC, "cnf-starter.ini")}
    else:
        with tempfile.TemporaryDirectory() as t:
            files, again = build(os.path.join(t, "a")), build(os.path.join(t, "another folder"))
        if files != again:
            stop("two builds of the same source aren't the same: " + ", ".join(n for n in files if files[n] != again[n]))
    about = {"name": "CNF mod starter", "version": version, "cnf": [build_of_cnf], "source": source_sum(),
             "files": {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}}
    files[LIST] = json.dumps(about, indent=1).encode("ascii").replace(b"\n", b"\r\n") + b"\r\n"
    files.update({n: text(HERE, n) for n in TEXTS})
    wrong = check(files, src, names_of_this_pc())
    if wrong:
        stop("\n  ".join(["these things don't fit:"] + wrong))
    data = pack(files)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if z.testzip() or {i.filename: z.read(i) for i in z.infolist()} != files:
            stop("the zip doesn't hold what went in")
    os.makedirs(a.to, exist_ok=True)
    path = os.path.join(a.to, "CNF-starter-%s.zip" % version)
    with open(path, "wb") as f:
        f.write(data)
    print("%s\n%d bytes, sha256 %s" % (path, len(data), hashlib.sha256(data).hexdigest()))
    for n, b in files.items():
        print("  %-28s %7d  %s" % (n, len(b), hashlib.sha256(b).hexdigest()))


if __name__ == "__main__":
    main()
