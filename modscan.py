"""Safety check for a downloaded mod, before anything of it reaches the game.

Nothing here runs the mod. Layers, each adding findings:
  1. Microsoft Defender scans the download and what it unpacks to (it reports only; it changes nothing).
  2. Reputation by hash only: VirusTotal and MalwareBazaar. Keys come from the VIRUSTOTAL_API_KEY /
     MALWAREBAZAAR_AUTH_KEY environment variables, then Orion's Settings > Keys, then the ones Security Companion
     keeps (%LOCALAPPDATA%\\SecurityCompanion\\config.json). Only the file's SHA-256 is sent; the file itself is
     never uploaded. Without keys this layer is skipped.
  3. A look inside every program file (.asi/.dll/.exe): what Windows functions it imports, the text in it,
     whether it is packed. Game mods normally patch the game's memory and read keys; they don't need the
     internet, start other programs, write autostart entries or read browser data.
  4. Scripts in the package (.bat/.ps1/.vbs/...) and Luau scripts, for downloads, hidden commands and so on.

Verdict: "danger" (don't install), "caution" (works like a normal mod would not: read the reasons),
"safe" (nothing found by any layer). Standard library only.
"""
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import urllib.error
import urllib.parse
import urllib.request

NO_WINDOW = 0x08000000
UA = "Orion-modscan/1.0"
PE_EXT = (".asi", ".dll", ".exe", ".sys", ".scr", ".com", ".cpl", ".ocx", ".node", ".pyd")
SCRIPT_EXT = (".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".sh")
RISKY_EXT = (".lnk", ".url", ".msi", ".msix", ".appx", ".jar", ".reg", ".iso", ".img", ".vhd", ".vhdx", ".chm", ".scf")
DOC_EXT = (".txt", ".md", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ini", ".json", ".xml", ".log", ".cfg")
MAX_READ = 96 * 1024 ** 2

# ------------------------------------------------------------------ reasons a mod should not have

DANGER_TEXT = [
    (r"discord(app)?\.com/api/webhooks/", "sends data to a Discord webhook (how stealers send what they take)"),
    (r"api\.telegram\.org/bot", "sends data to a Telegram bot (how stealers send what they take)"),
    (r"\\(Google\\Chrome|Microsoft\\Edge|BraveSoftware|Opera Software|Mozilla\\Firefox)\\.*(Login Data|Cookies|Local State|logins\.json|key4\.db)",
     "reads saved browser passwords or cookies"),
    (r"(?i)\\(discord|discordcanary|discordptb)\\Local Storage\\leveldb", "reads Discord login tokens"),
    (r"(?i)(wallet\.dat|\\Exodus\\|\\Electrum\\|\\Atomic\\Local Storage|nkbihfbeogaeaoehlefnkodbefgpgknn)", "looks for crypto wallets"),
    (r"(?i)Add-MpPreference|Set-MpPreference|DisableAntiSpyware|DisableRealtimeMonitoring", "tries to switch off or blind Windows Defender"),
    (r"(?i)vssadmin(\.exe)?\s+delete|wbadmin\s+delete|bcdedit\s+/set", "deletes backups or changes boot settings (ransomware behaviour)"),
    (r"(?i)powershell[^\n]{0,80}\s-(e|en|enc|encodedcommand)\s+[A-Za-z0-9+/=]{20,}", "runs a hidden (encoded) PowerShell command"),
    (r"(?i)certutil[^\n]{0,40}-(urlcache|decode)", "uses certutil to download or decode a file (a common malware trick)"),
    (r"(?i)\b[a-z2-7]{16}(?:[a-z2-7]{40})?\.onion\b", "talks to a Tor (.onion) address"),   # a real address, not the word "onion"
    (r"(?i)(pastebin\.com/raw|transfer\.sh|anonfiles|file\.io/)", "fetches from a paste / anonymous file host"),
]
CAUTION_TEXT = [
    (r"(?i)Software\\Microsoft\\Windows\\CurrentVersion\\(Run|RunOnce)\b", "can add itself to Windows startup"),
    (r"(?i)schtasks(\.exe)?\s+/create", "can create a scheduled task"),
    (r"(?i)\bcmd(\.exe)?\s+/c\b", "runs commands through cmd.exe"),
    (r"(?i)\bpowershell(\.exe)?\b", "runs PowerShell"),
]
# imports: (dll or function, what it means)
NET_DLLS = {"ws2_32.dll": "raw internet connections", "wsock32.dll": "raw internet connections", "winhttp.dll": "internet (WinHTTP)",
            "wininet.dll": "internet (WinINet)", "urlmon.dll": "downloads from the internet", "dnsapi.dll": "DNS lookups",
            "iphlpapi.dll": "network adapter info", "mswsock.dll": "internet connections", "websocket.dll": "websockets"}
DOWNLOAD_FN = {"URLDownloadToFileA", "URLDownloadToFileW", "URLDownloadToCacheFileA", "URLDownloadToCacheFileW"}
LAUNCH_FN = {"CreateProcessA", "CreateProcessW", "CreateProcessAsUserA", "CreateProcessAsUserW", "CreateProcessWithLogonW",
             "ShellExecuteA", "ShellExecuteW", "ShellExecuteExA", "ShellExecuteExW", "WinExec", "system", "_wsystem", "_popen", "_wpopen"}
INJECT_FN = {"WriteProcessMemory", "CreateRemoteThread", "CreateRemoteThreadEx", "NtCreateThreadEx", "RtlCreateUserThread",
             "QueueUserAPC", "NtQueueApcThread", "VirtualAllocEx", "NtWriteVirtualMemory", "SetThreadContext", "NtUnmapViewOfSection"}
REG_WRITE_FN = {"RegSetValueExA", "RegSetValueExW", "RegSetKeyValueA", "RegSetKeyValueW", "RegCreateKeyExA", "RegCreateKeyExW"}
SNOOP_FN = {"GetClipboardData": "reads the clipboard", "BitBlt": "can take screenshots", "CryptUnprotectData": "decrypts saved Windows secrets (browser passwords)",
            "CredEnumerateA": "lists saved Windows credentials", "CredEnumerateW": "lists saved Windows credentials",
            "SetWindowsHookExA": "can hook keyboard / mouse input system-wide", "SetWindowsHookExW": "can hook keyboard / mouse input system-wide",
            "AdjustTokenPrivileges": "raises its own privileges", "IsDebuggerPresent": "checks for a debugger",
            "CheckRemoteDebuggerPresent": "checks for a debugger"}
PACKER_SECTIONS = {"upx0": "UPX", "upx1": "UPX", ".themida": "Themida", ".winlice": "WinLicense", ".vmp0": "VMProtect", ".vmp1": "VMProtect",
                   ".enigma1": "Enigma", ".aspack": "ASPack", ".adata": "ASPack", ".petite": "Petite", ".mpress1": "MPRESS", ".nsp0": "NsPack"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def entropy(data):
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    return -sum(c / n * math.log2(c / n) for c in counts if c)


# ------------------------------------------------------------------ PE files

def parse_pe(data):
    """Machine, sections (name, entropy, executable), imports {dll: [functions]}, signed. None if not a PE file."""
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    off = struct.unpack_from("<I", data, 0x3C)[0]
    if off + 24 > len(data) or data[off:off + 4] != b"PE\0\0":
        return None
    machine, nsec = struct.unpack_from("<HH", data, off + 4)
    optsize = struct.unpack_from("<H", data, off + 20)[0]
    opt = off + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    pe64 = magic == 0x20B
    dd = opt + (112 if pe64 else 96)
    ndd = struct.unpack_from("<I", data, dd - 4)[0]

    def ddir(i):
        if i >= ndd or dd + i * 8 + 8 > len(data):
            return 0, 0
        return struct.unpack_from("<II", data, dd + i * 8)

    secs = []
    so = opt + optsize
    for i in range(nsec):
        b = so + i * 40
        if b + 40 > len(data):
            break
        name = data[b:b + 8].rstrip(b"\0").decode("latin-1")
        vsize, va, rsize, rptr = struct.unpack_from("<IIII", data, b + 8)
        chars = struct.unpack_from("<I", data, b + 36)[0]
        raw = data[rptr:rptr + rsize]
        secs.append({"name": name, "va": va, "vsize": max(vsize, rsize), "ptr": rptr, "rsize": rsize,
                     "entropy": round(entropy(raw[:4 << 20]), 2), "exec": bool(chars & 0x20000000)})

    def off_of(rva):
        for s in secs:
            if s["va"] <= rva < s["va"] + s["vsize"]:
                o = rva - s["va"] + s["ptr"]
                return o if o < len(data) else None
        return rva if rva < len(data) else None

    def cstr(rva):
        o = off_of(rva)
        if o is None:
            return ""
        e = data.find(b"\0", o, o + 512)
        return data[o:e if e > 0 else o + 512].decode("latin-1")

    def thunks(rva):
        out, o = [], off_of(rva)
        if o is None:
            return out
        size = 8 if pe64 else 4
        for _ in range(20000):
            if o + size > len(data):
                break
            v = struct.unpack_from("<Q" if pe64 else "<I", data, o)[0]
            if not v:
                break
            if v >> (63 if pe64 else 31):
                out.append("#%d" % (v & 0xFFFF))
            else:
                out.append(cstr((v & 0x7FFFFFFF) + 2))
            o += size
        return out

    imports = {}
    rva, _ = ddir(1)
    o = off_of(rva) if rva else None
    while o is not None and o + 20 <= len(data) and len(imports) < 500:
        oft, _, _, name_rva, ft = struct.unpack_from("<IIIII", data, o)
        if not (oft or name_rva or ft):
            break
        dll = cstr(name_rva).lower()
        if dll:
            imports.setdefault(dll, []).extend(thunks(oft or ft))
        o += 20
    rva, _ = ddir(13)  # delay-loaded imports
    o = off_of(rva) if rva else None
    while o is not None and o + 32 <= len(data) and len(imports) < 500:
        attrs, name_rva, _, iat, int_rva = struct.unpack_from("<IIIII", data, o)
        if not name_rva:
            break
        dll = cstr(name_rva).lower()
        if dll:
            imports.setdefault(dll, []).extend(thunks(int_rva))
        o += 32
    sec_rva, sec_size = ddir(4)
    return {"machine": {0x8664: "x64", 0x14C: "x86", 0xAA64: "arm64"}.get(machine, hex(machine)),
            "sections": secs, "imports": imports, "signed": bool(sec_rva and sec_size), "dll": bool(struct.unpack_from("<H", data, off + 22)[0] & 0x2000)}


def strings_of(data, least=6):
    """ASCII and UTF-16 text in a binary."""
    a = [m.group().decode("latin-1") for m in re.finditer(rb"[\x20-\x7e]{%d,}" % least, data)]
    w = [m.group().decode("utf-16le", "ignore") for m in re.finditer(rb"(?:[\x20-\x7e]\x00){%d,}" % least, data)]
    return a + w


URL_RX = re.compile(r"(?i)\b(?:https?|wss?|ftp)://(?:[a-z0-9\-]+\.)+[a-z]{2,}(?::\d+)?(?:/[^\s\"'<>]*)?")
IP_RX = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?::\d{2,5})?\b")
HARMLESS_HOSTS = ("schemas.microsoft.com", "www.w3.org", "ocsp.", "crl.", "digicert.com", "verisign.com", "sectigo.com", "globalsign",
                  "microsoft.com/pki", "symantec", "usertrust.com", "comodoca.com", "thawte.com", "entrust.net", "ns.adobe", "docs.rs/", "purl.org",
                  "xmlsoap.org", "openxmlformats.org")


def _urls(text):
    out = []
    for u in URL_RX.findall(text):
        if not any(h in u.lower() for h in HARMLESS_HOSTS):
            out.append(u.rstrip(".,);"))
    return sorted(set(out))


def _ips(text):
    out = set()
    for ip in IP_RX.findall(text):
        host = ip.split(":")[0]
        parts = [int(p) for p in host.split(".")]
        if host.startswith(("0.", "127.", "255.", "10.", "192.168.", "192.0.2.", "198.51.100.", "203.0.113.", "169.254.")) \
                or re.match(r"172\.(1[6-9]|2\d|3[01])\.", host) or parts[0] in (1, 2, 3, 4) and parts[1:] == [0, 0, 0] or host.count(".0.0") \
                or all(p < 10 for p in parts):  # version numbers, not addresses
            continue
        out.add(ip)
    return sorted(out)


def check_pe(path, rel, add):
    with open(path, "rb") as f:
        data = f.read(MAX_READ)
    pe = parse_pe(data)
    if pe is None:
        add("caution", rel, "has a program file extension but isn't a Windows program")
        return
    imps = {d: set(fns) for d, fns in pe["imports"].items()}
    fns = set().union(*imps.values()) if imps else set()
    kind = "plugin" if rel.lower().endswith((".asi", ".dll")) else "program"
    text = "\n".join(strings_of(data))

    for rx, why in DANGER_TEXT:
        if re.search(rx, text):
            add("danger", rel, why)
    for rx, why in CAUTION_TEXT:
        if re.search(rx, text):
            add("caution", rel, why)

    net = sorted({why for d, why in NET_DLLS.items() if d in imps})
    down = fns & DOWNLOAD_FN
    launch = fns & LAUNCH_FN
    if down and launch:
        add("danger", rel, "can download a file and run it (%s + %s)" % (sorted(down)[0], sorted(launch)[0]))
    elif down:
        add("caution", rel, "can download files from the internet (%s)" % sorted(down)[0])
    if net:
        add("caution", rel, "uses the internet: " + ", ".join(net))
    if launch:
        add("caution", rel, "can start other programs (%s)" % ", ".join(sorted(launch)[:3]))
    inj = fns & INJECT_FN
    if {"WriteProcessMemory", "VirtualAllocEx"} & inj and inj & {"CreateRemoteThread", "CreateRemoteThreadEx", "NtCreateThreadEx",
                                                                  "RtlCreateUserThread", "QueueUserAPC", "NtQueueApcThread", "SetThreadContext"}:
        add("danger" if kind == "plugin" else "caution", rel,
            "can inject code into other programs (%s)" % ", ".join(sorted(inj)[:3])
            + ("; a game plugin is already inside the game and has no need to" if kind == "plugin" else "; normal for a mod loader / injector, not for anything else"))
    if fns & REG_WRITE_FN:
        add("note", rel, "writes to the Windows registry")
    for fn, why in SNOOP_FN.items():
        if fn in fns:
            add("caution" if fn in ("CryptUnprotectData", "CredEnumerateA", "CredEnumerateW") else "note", rel, why)

    packers = sorted({PACKER_SECTIONS[s["name"].lower()] for s in pe["sections"] if s["name"].lower() in PACKER_SECTIONS})
    if packers:
        add("caution", rel, "is packed with %s, which hides what it does from scanners" % ", ".join(packers))
    elif any(s["exec"] and s["entropy"] > 7.4 and s["rsize"] > 4096 for s in pe["sections"]):
        add("caution", rel, "its code is compressed or encrypted (packed), which hides what it does from scanners")
    if len(fns) < 12 and {"LoadLibraryA", "LoadLibraryW", "LoadLibraryExA", "LoadLibraryExW"} & fns and "GetProcAddress" in fns:
        add("caution", rel, "imports almost nothing and looks up its functions at run time (often a sign of hidden behaviour)")

    urls = _urls(text)
    ips = _ips(text)
    if urls:
        add("note" if not net else "caution", rel, "web addresses inside: " + ", ".join(urls[:6]) + (" (+%d more)" % (len(urls) - 6) if len(urls) > 6 else ""))
    if ips and net:
        add("caution", rel, "IP addresses inside: " + ", ".join(ips[:5]))
    if not pe["signed"] and kind == "program":
        add("note", rel, "not digitally signed")
    return {"file": rel, "type": "%s %s" % (pe["machine"], "plugin" if pe["dll"] else "program"),
            "imports": sum(len(v) for v in imps.values()), "dlls": sorted(imps)}


def check_script(path, rel, add):
    with open(path, "rb") as f:
        text = f.read(4 << 20).decode("utf-8", "replace")
    for rx, why in DANGER_TEXT:
        if re.search(rx, text):
            add("danger", rel, why)
    for rx, why in CAUTION_TEXT:
        if re.search(rx, text):
            add("caution", rel, why)
    if re.search(r"(?i)\b(Invoke-WebRequest|iwr|Invoke-RestMethod|irm|curl(\.exe)?|wget|bitsadmin|Start-BitsTransfer|WebClient|DownloadFile|DownloadString)\b", text):
        add("caution", rel, "downloads from the internet: " + (", ".join(_urls(text)[:4]) or "address built at run time"))
    if re.search(r"(?i)\b(Invoke-Expression|iex)\b|DownloadString\([^)]*\)\s*\|\s*iex", text):
        add("danger" if re.search(r"(?i)DownloadString|irm|Invoke-RestMethod", text) else "caution", rel, "runs code it builds or downloads at run time (Invoke-Expression)")
    if re.search(r"(?i)\breg(\.exe)?\s+(add|delete)\b", text):
        add("caution", rel, "changes the Windows registry")
    if re.search(r"(?i)\b(del|rd|rmdir|Remove-Item)\b[^\n]*(/s|-Recurse)", text):
        add("note", rel, "deletes folders (check what)")
    if re.search(r"(?i)-WindowStyle\s+Hidden|\bwscript\b.*//B|CreateObject\(\"WScript\.Shell\"\)", text):
        add("caution", rel, "runs things in a hidden window")


def check_luau(path, rel, add):
    with open(path, "rb") as f:
        text = f.read(4 << 20).decode("utf-8", "replace")
    if re.search(r"vise\.(http|net|socket)\b|\bhttp\.(get|post|request)\b", text):
        add("note", rel, "uses the internet from inside the game: " + (", ".join(_urls(text)[:4]) or "address built at run time"))
    if re.search(r"\b(os\.execute|io\.popen|loadstring)\b", text):
        add("caution", rel, "can run commands or code built at run time")
    for rx, why in DANGER_TEXT:
        if re.search(rx, text):
            add("danger", rel, why)


# ------------------------------------------------------------------ outside opinions

def _mpcmdrun():
    cands = []
    plat = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Microsoft", "Windows Defender", "Platform")
    try:
        cands = [os.path.join(plat, v, "MpCmdRun.exe") for v in sorted(os.listdir(plat), reverse=True)]
    except OSError:
        pass
    cands.append(os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Windows Defender", "MpCmdRun.exe"))
    return next((c for c in cands if os.path.isfile(c)), None)


def defender(paths):
    """Scan with Microsoft Defender (report only). Returns (status, threats, detail)."""
    exe = _mpcmdrun()
    if not exe:
        return "unavailable", [], "Microsoft Defender's scanner wasn't found"
    threats, worst = [], "clean"
    for p in paths:
        p = os.path.normpath(os.path.abspath(p))  # MpCmdRun fails (exit 2, like a threat) on forward-slash paths
        try:
            r = subprocess.run([exe, "-Scan", "-ScanType", "3", "-File", p, "-DisableRemediation"], capture_output=True,
                               text=True, errors="replace", timeout=600, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            return "error", threats, "Defender couldn't scan: %s" % e
        found = re.findall(r"^\s*Threat\s*:\s*(.+?)\s*$", r.stdout or "", re.M)
        if found:
            threats += found or ["threat"]
            worst = "threat"
        elif r.returncode != 0 and worst == "clean":
            worst = "error"
            tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
            detail = tail[-1] if tail else "exit code %s" % r.returncode
    if worst == "error":
        return "error", threats, detail
    return worst, sorted(set(threats)), ""


KEY_SOURCE = None   # the app sets this: a function returning (virustotal key, malwarebazaar key) from its settings


def _companion_keys():
    """The keys Security Companion keeps (the last place looked)."""
    p = os.path.join(os.environ.get("LOCALAPPDATA", ""), "SecurityCompanion", "config.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return (d.get("virustotal_api_key") or "").strip(), (d.get("malwarebazaar_auth_key") or "").strip()
    except (OSError, ValueError, AttributeError):
        return "", ""


def _keys():
    """Environment variables first, then Orion's Settings > Keys, then Security Companion's config."""
    vt, mb = os.environ.get("VIRUSTOTAL_API_KEY", ""), os.environ.get("MALWAREBAZAAR_AUTH_KEY", "")
    if KEY_SOURCE and not (vt and mb):
        try:
            a, b = KEY_SOURCE()
            vt, mb = vt or a or "", mb or b or ""
        except Exception:
            pass
    if not (vt and mb):
        a, b = _companion_keys()
        vt, mb = vt or a, mb or b
    return vt.strip(), mb.strip()


def virustotal(h, key):
    if not key:
        return None
    req = urllib.request.Request("https://www.virustotal.com/api/v3/files/" + h, headers={"x-apikey": key, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            a = json.load(r)["data"]["attributes"]
    except urllib.error.HTTPError as e:
        return {"status": "unknown"} if e.code == 404 else {"status": "error", "msg": "HTTP %d" % e.code}
    except Exception as e:
        return {"status": "error", "msg": str(e)[:80]}
    st = a.get("last_analysis_stats") or {}
    return {"status": "found", "malicious": st.get("malicious", 0), "suspicious": st.get("suspicious", 0),
            "total": sum(v for v in st.values() if isinstance(v, int)),
            "label": (a.get("popular_threat_classification") or {}).get("suggested_threat_label", ""),
            "link": "https://www.virustotal.com/gui/file/" + h}


def malwarebazaar(h, key):
    if not key:
        return None
    body = urllib.parse.urlencode({"query": "get_info", "hash": h}).encode()
    req = urllib.request.Request("https://mb-api.abuse.ch/api/v1/", data=body, headers={"Auth-Key": key, "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            j = json.load(r)
    except Exception as e:
        return {"status": "error", "msg": str(e)[:80]}
    if j.get("query_status") == "ok" and j.get("data"):
        return {"status": "found", "signature": j["data"][0].get("signature") or "malware"}
    return {"status": "unknown"}


# ------------------------------------------------------------------ the whole check

def microsoft_signed(path):
    """Is this file unchanged since Microsoft signed it? Windows checks the signature."""
    ps = ("$s = Get-AuthenticodeSignature -LiteralPath $env:ORION_SIGNED; "
          "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject }")
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    try:
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, timeout=30,
                           creationflags=NO_WINDOW, env=dict(env, ORION_SIGNED=path))
        return bool(re.search(r"(^|, )O=Microsoft Corporation(,|$)", r.stdout.strip()))
    except (OSError, subprocess.SubprocessError):
        return False


def scan(download, unpacked=None, online=True, progress=None, same=None):
    """download: the file as downloaded. unpacked: the folder it was unpacked to (None for a loose file).
    same(rel, path): True for a file that is byte for byte one the installed version already has. How it looks inside
    isn't reported again; Defender still checks it, and so do VirusTotal and MalwareBazaar, after the changed files."""
    findings, details, unchanged = [], [], set()

    def add(level, file, what):
        f = {"level": level, "file": file, "what": what}
        if f not in findings:
            findings.append(f)

    def say(msg):
        if progress:
            progress(msg)

    root = unpacked or os.path.dirname(download)
    files = []
    if unpacked:
        for d, _, fs in os.walk(unpacked):
            for f in fs:
                files.append(os.path.join(d, f))
    else:
        files = [download]

    say("Checking the files inside...")
    programs, known = [], []
    for p in files:
        rel = os.path.relpath(p, root).replace("\\", "/")
        low = rel.lower()
        name = os.path.basename(low)
        parts = name.split(".")
        if same and same(rel, p):
            unchanged.add(rel)
            if low.endswith(PE_EXT):
                known.append(p)
            continue
        # (.dll and .asi don't run when opened, and .NET's own libraries are called System.Text.Json.dll)
        if len(parts) >= 3 and "." + parts[-1] in PE_EXT + SCRIPT_EXT and parts[-1] not in ("dll", "asi") and "." + parts[-2] in DOC_EXT + (".zip", ".rar", ".7z", ".mp4"):
            add("danger", rel, "has a disguised double extension (a program pretending to be a %s file)" % parts[-2])
        if "\u202e" in rel:
            add("danger", rel, "hides its real extension with a right-to-left character")
        try:
            with open(p, "rb") as f:
                head = f.read(2)
        except OSError as e:
            add("caution", rel, "couldn't be read (%s): Defender may have blocked it" % e.strerror)
            continue
        if low.endswith(PE_EXT) or head == b"MZ":
            if head == b"MZ" and not low.endswith(PE_EXT):
                add("caution", rel, "is a Windows program with a non-program extension")
            try:
                info = check_pe(p, rel, add)
            except Exception as e:
                add("caution", rel, "couldn't be inspected (%s)" % e)
                info = None
            if low.endswith((".exe", ".scr", ".com", ".cpl")):
                add("caution", rel, "is a program you'd run yourself (.exe): a mod rarely needs one")
            programs.append(p)
            if info:
                details.append(info)
        elif low.endswith(SCRIPT_EXT):
            add("note", rel, "is a script (%s)" % os.path.splitext(low)[1])
            check_script(p, rel, add)
        elif low.endswith(".luau") or low.endswith(".lua"):
            check_luau(p, rel, add)
        elif low.endswith(RISKY_EXT):
            add("caution", rel, "is a %s file: those can run things when opened" % os.path.splitext(low)[1])

    # Windows' and .NET's own debugging libraries do what a code injector does: Microsoft's valid signature settles it
    for rel in sorted({f["file"] for f in findings if f["level"] == "danger" and "inject code" in f["what"]}):
        if microsoft_signed(os.path.join(root, *rel.split("/"))):
            findings[:] = [f for f in findings if not (f["file"] == rel and f["level"] == "danger" and "inject code" in f["what"])]
            add("note", rel, "is one of Microsoft's own files (valid signature)")
    programs += known
    if unchanged:
        add("note", os.path.basename(download), "%d of its %d files are the same as in the version you have" % (len(unchanged), len(files)))

    say("Asking Microsoft Defender...")
    status, threats, detail = defender([download] + ([unpacked] if unpacked else []))
    if status == "threat":
        add("danger", os.path.basename(download), "Microsoft Defender detected: " + ", ".join(threats))
    elif status != "clean":
        add("caution", os.path.basename(download), "Defender couldn't check it: " + detail)

    rep = []
    if online and programs:
        vt_key, mb_key = _keys()
        for p in programs[:12]:
            rel = os.path.relpath(p, root).replace("\\", "/")
            h = sha256(p)
            say("Looking up %s..." % os.path.basename(p))
            v = virustotal(h, vt_key)
            m = malwarebazaar(h, mb_key)
            r = {"file": rel, "sha256": h, "vt": v, "mb": m}
            rep.append(r)
            if m and m["status"] == "found":
                add("danger", rel, "is known malware on MalwareBazaar (%s)" % m["signature"])
            if v and v["status"] == "found":
                # game hooks and loaders routinely trip a handful of engines with generic labels ("trojan.", "hacktool"):
                # only a broad agreement, or a named malware family seen by several engines, counts as dangerous
                lab = (v["label"] or "").lower()
                named = bool(re.search(r"[a-z]{4,}", lab.split("/")[-1].split(".")[-1])) and not re.search(r"(generic|hacktool|riskware|gamehack|cheat|injector|^trojan\.?$)", lab)
                if v["malicious"] >= 8 or (v["malicious"] >= 4 and named):
                    add("danger", rel, "%d of %d antivirus engines on VirusTotal flag it%s" % (v["malicious"], v["total"], (" (%s)" % v["label"]) if v["label"] else ""))
                elif v["malicious"] or v["suspicious"]:
                    add("caution", rel, "%d of %d VirusTotal engines flag it%s: a few generic hits are common false alarms for game hooks, but worth knowing"
                        % (v["malicious"] + v["suspicious"], v["total"], (" (%s)" % v["label"]) if v["label"] else ""))
            if v is None:
                pass
            elif v["status"] == "unknown":
                add("note", rel, "VirusTotal has never seen this file (normal for a new mod)")

    levels = [f["level"] for f in findings]
    verdict = "danger" if "danger" in levels else "caution" if "caution" in levels else "safe"
    order = {"danger": 0, "caution": 1, "note": 2}
    findings.sort(key=lambda f: order[f["level"]])
    if verdict == "danger":
        summary = "Don't install this. " + findings[0]["what"][0].upper() + findings[0]["what"][1:] + "."
    elif verdict == "caution":
        n = levels.count("caution")
        summary = ("Nothing known-bad, but %d thing%s to know first: fine for some mods (a menu that updates itself, multiplayer), "
                   "not for a simple one. Read %s before installing.") % (n, "" if n == 1 else "s", "it" if n == 1 else "them")
    else:
        summary = "Looks safe: Defender found nothing%s, and %s." % (
            ", nor VirusTotal / MalwareBazaar" if rep and any(r["vt"] or r["mb"] for r in rep) else "",
            "the program code only does what game mods do (no internet, no starting programs, no hiding)" if programs else "there's no program code in it")
    return {"verdict": verdict, "summary": summary, "findings": findings, "defender": status, "programs": details,
            "reputation": rep, "files": len(files)}


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    res = scan(args[0], args[1] if len(args) > 1 else None, online="--offline" not in sys.argv, progress=lambda m: print("..", m))
    print(json.dumps(res, indent=1, ensure_ascii=False))
