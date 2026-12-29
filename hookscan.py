"""Which of the known loader conflicts a mod's DLL brings. Read-only: it looks at the file's bytes, never loads it.

  stream-hook    hooks the game's RegisterStreamingFile function (game build 1.0.2.1). The vicerpf_mods loader finds that
                 function by its untouched first bytes, so with both in, one of the two stops working.
  stream-loader  the vicerpf_mods loader itself, or one that finds the function the same way.
  read-hook      takes over the runner's file reads to serve .carpatch patches (carswap.dll, s21carloader.dll). Of two such
                 DLLs only the one loaded last works. The patched bytes also end up in Vodka's dstorage cache.

Usage: python -I hookscan.py <dll or folder> [...]   (prints JSON)
"""
import json
import os
import re
import struct
import sys

RVA_REGISTER = struct.pack("<I", 0x258E220)   # RegisterStreamingFile in game build 1.0.2.1


def scan(path):
    """{"file", "size", "findings": [{"kind", "evidence"}]}, or None when it isn't a Windows program file."""
    with open(path, "rb") as f:
        b = f.read()
    if b[:2] != b"MZ":
        return None
    out = []
    n = b.count(RVA_REGISTER)
    if n:
        out.append({"kind": "stream-hook", "evidence": "RegisterStreamingFile's address, %d time%s" % (n, "" if n == 1 else "s")})
    if b"vicerpf_mods" in b or b"RegisterStreamingFile %zu found" in b or "RegisterStreamingFile".encode("utf-16-le") in b:
        out.append({"kind": "stream-loader", "evidence": "finds RegisterStreamingFile the way vicerpf_mods does"})
    if b"ready (streamed reads: %s, table reads: %s)" in b or (b"NtReadFile" in b and b".carpatch" in b):
        out.append({"kind": "read-hook", "evidence": "NtReadFile hook serving .carpatch files"})
    return {"file": os.path.basename(path), "size": len(b), "findings": out}


def main():
    out = []
    for a in sys.argv[1:]:
        files = [os.path.join(a, n) for n in sorted(os.listdir(a))] if os.path.isdir(a) else [a]
        for f in files:
            if os.path.isfile(f) and re.search(r"(?i)\.(dll|asi)(\.off|\.disabled)?$", f):
                r = scan(f)
                if r:
                    out.append(r)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
