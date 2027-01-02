"""Checks a finished CNF-starter zip against the source beside it. Runs on any system.

  python -I check_zip.py <zip> <version>        everything that make_package.py looks at before it packs, for a zip that is there already
  python -I check_zip.py --same <folder> <folder>   says whether the two builds of this version are the same, file by file
"""
import hashlib, importlib.util, os, re, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("make_package", os.path.join(HERE, "make_package.py"))
MP = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MP)


def inside(path):
    with zipfile.ZipFile(path) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def main(a):
    src = {n: MP.read(MP.SRC, n).decode("utf-8") for n in os.listdir(MP.SRC)}
    version = re.search(r'#define STARTER_VERSION "([\w.]+)"', src["version.h"])[1]
    if a[0] == "--same":
        x, y = (inside(os.path.join(d, "CNF-starter-%s.zip" % version)) for d in a[1:3])
        odd = [n for n in sorted(x.keys() | y.keys()) if x.get(n) != y.get(n)]
        print("The same source gives the same files here." if not odd else "Other bytes here (another update of the compiler does that): " + ", ".join(odd))
        return 0
    files = inside(a[0])
    wrong = [] if a[1] == version else ["the source is version %s, not %s" % (version, a[1])]
    want = {MP.DLL, MP.ASI, MP.INI, MP.LIST, *MP.TEXTS}
    if files.keys() != want:
        wrong.append("the zip holds something else than it should: %s" % ", ".join(sorted(files.keys() ^ want)))
    else:
        wrong += MP.check(files, src, MP.names_of_this_pc())
        wrong += ["%s isn't the one beside the source" % n for n in MP.TEXTS if files[n] != MP.text(MP.HERE, n)]
        if files[MP.INI] != MP.text(MP.SRC, "cnf-starter.ini"):
            wrong.append("%s isn't the one beside the source" % MP.INI)
    if wrong:
        sys.exit("This zip must not go out:\n  " + "\n  ".join(wrong))
    with open(a[0], "rb") as f:
        print("%s: all right, sha256 %s" % (os.path.basename(a[0]), hashlib.sha256(f.read()).hexdigest()))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
