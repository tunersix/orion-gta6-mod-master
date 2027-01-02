"""package_test.py <a finished build>: make_package.py takes a good build and refuses every one with something wrong in it. Nothing is built or started.

  python -I package_test.py ..\\out"""
import importlib.util, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("make_package", os.path.join(HERE, "..", "make_package.py"))
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


def good(built):
    """The files of a package, as main() puts them together"""
    src = {n: M.read(M.SRC, n).decode("utf-8") for n in os.listdir(M.SRC)}
    files = {M.DLL: M.read(built, M.DLL), M.ASI: M.read(built, *M.ASI.split("/")), M.INI: M.text(M.SRC, "cnf-starter.ini")}
    files.update({n: M.text(M.HERE, n) for n in M.TEXTS})
    return files, src


def listed(files, version="2.0.0", build="ee424ca0e9", source=None):
    import hashlib
    sums = {n: hashlib.sha256(files[n]).hexdigest() for n in (M.DLL, M.ASI, M.INI)}
    return {**files, M.LIST: json.dumps({"name": "CNF mod starter", "version": version, "cnf": [build], "source": source or M.source_sum(), "files": sums}).encode()}


def swap(name, old, new):
    """One change in one file. The length stays where the file is a program."""
    def change(files):
        assert old in files[name], (name, old)
        return {**files, name: files[name].replace(old, new)}
    return change


def add(name, more):
    return lambda files: {**files, name: files[name] + more}


W = lambda s: s.encode("utf-16-le")
BAD = {
    "a version in the file's details that isn't the package's": (swap(M.DLL, W("2.0.0"), W("2.0.1")), "FileVersion"),
    "another product name": (swap(M.DLL, W("CNF mod starter\0"), W("CNF mod startex\0")), "ProductName"),
    "a README of another version": (swap("README.txt", b"CNF mod starter 2.0.0", b"CNF mod starter 1.9.0"), "begin with the version"),
    "a README that forgets a file": (swap("README.txt", b"plugins\\zz-cnf-starter.asi", b"plugins\\something.asi"), "doesn't tell where"),
    "the path of a .pdb": (add(M.DLL, b"\0D:\\work\\starter\\wevtapi.pdb\0"), "names a folder or file"),
    "a folder in wide text": (add(M.ASI, W("\0C:\\Users\\somebody\\mods\0")), "names a folder or file"),
    "a folder in the ini": (add(M.INI, b"; see D:/games/cnf\r\n"), "names a folder or file"),
    "the user's name in the README": (add("README.txt", b"by Somebody1\r\n"), "name of this PC or its user"),
    "the PC's name in the program, in wide text": (add(M.DLL, W("\0SOMEBODY1\0")), "name of this PC or its user"),
    "a key that the program doesn't know": (swap(M.INI, b"\nguard=1", b"\nguards=1"), "doesn't know"),
    "a key that the ini doesn't explain": (swap(M.INI, b"\npaths=1", b"\n"), "doesn't explain"),
    "another standard value": (swap(M.INI, b"\nask=1", b"\nask=0"), "ask is 0 in cnf-starter.ini and 1"),
    "a function of Windows that isn't passed on": (swap(M.DLL, b"\0EvtClose\0", b"\0EvtClosf\0"), "EvtClose"),
    "a DLL that it shouldn't need": (swap(M.DLL, b"USER32.dll\0", b"WS2_32.dll\0"), "needs more than expected: ws2_32.dll"),
    "no early start for VISE": (swap(M.ASI, b"vise_plugin_start_early\0", b"vise_plugin_start_earlx\0"), "VISE wouldn't ask"),
    "a 32-bit file": (lambda f: {**f, M.ASI: f[M.ASI][:f[M.ASI].index(b"PE\0\0") + 4] + b"\x4c\x01" + f[M.ASI][f[M.ASI].index(b"PE\0\0") + 6:]}, "no 64-bit DLL"),
    "odd letters in the ini": (add(M.INI, "; caf\u00e9\r\n".encode()), "plain letters"),
}


def main():
    files, src = good(sys.argv[1])
    bad = 0

    def say(fine, what, more=""):
        nonlocal bad
        bad += not fine
        print("%s  %s%s" % ("ok  " if fine else "FAIL", what, "" if fine else "\n        " + more))
    wrong = M.check(listed(files), src, ["somebody1"])
    say(not wrong, "a good build is taken", "; ".join(wrong))
    for what, (change, want) in BAD.items():
        wrong = M.check(listed(change(files)), src, ["somebody1"])
        say(any(want in w for w in wrong), "refused: " + what, "; ".join(wrong) or "nothing was found")
    say(any("isn't made for" in w for w in M.check(listed(files, build="ab12cd34ef"), src, [])), "refused: made for another CNF build")
    say(any("made from another source" in w for w in M.check(listed(files, source="0" * 64), src, [])), "refused: made from another source")
    say(any("doesn't fit the files" in w for w in M.check({**listed(files), M.INI: files[M.INI] + b"\r\n"}, src, [])), "refused: a file that changed after the list was made")
    a, b = M.pack(listed(files)), M.pack(listed(files))
    say(a == b, "the same files give the same zip")
    print("%d FAILED" % bad)
    sys.exit(bool(bad))


main()
