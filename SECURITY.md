# Security

Orion installs files that end up running inside a game, so it is built to be careful. This page explains what it
does and how to report a problem.

## How an install works

1. **Staging.** The download is unpacked into `state\install\<id>` (zip paths that point outside the folder, links,
   and archives over 3 GB unpacked are refused). Nothing is copied to the game or runner yet.
2. **Safety check** (`modscan.py`, standard library only). Nothing in the package is run.
   - **Microsoft Defender** scans the download and the unpacked folder (`MpCmdRun -Scan -DisableRemediation`: it
     reports only). A detection makes the verdict *danger*.
   - **Reputation by hash** (optional): if you added a VirusTotal and/or MalwareBazaar key, the SHA-256 of each
     program file is looked up. The file itself is never uploaded. Game hooks often trip a few generic engines, so
     only a broad agreement or a named malware family counts as *danger*.
   - **Program files** (`.asi`, `.dll`, `.exe`, ...) are parsed as PE files: imported Windows functions (internet,
     downloading and running files, starting programs, injecting into other processes, registry writes, keyboard
     hooks, reading saved credentials), packers and high-entropy code, web addresses and IPs inside, signatures.
   - **Text** in programs and scripts is checked for known stealer and ransomware patterns (Discord / Telegram
     webhooks, browser password stores, crypto wallets, turning Defender off, deleting backups, encoded PowerShell,
     certutil downloads, Tor addresses, paste sites).
   - **Scripts and file names**: install scripts, Luau scripts, disguised double extensions, right-to-left tricks.
   - Verdict: **safe** (nothing found), **caution** (read the reasons first), **danger** (install refused unless
     you confirm explicitly; a dangerous file Orion downloaded itself is deleted).
   - **Loader conflicts** (`hookscan.py`): the DLLs are compared, by their bytes only, with the loaders you have on. If
     one would stop another from working, Orion says which and asks again before installing.
3. **Plan.** You see every file and where it goes. Mods that only come as an installer, game-archive mods and
   framework updates are refused with an explanation instead of guessed at. A mod's own installer or script is
   never run (it's left out, and the preview says so); if it only copies files (and maybe flips a setting in `vise.ini`), Orion does that itself.
4. **Install.** Files are copied into your backups folder first, then moved into place. Every change is logged in
   `state\toggles\history.log`, replaced files are kept, and any failure puts everything back.

The safety check lowers the risk, it does not remove it. A new, targeted piece of malware can pass every layer.
Only install mods from authors you trust.

## Other things Orion touches

- **Security Companion's keys.** If that app is installed and you gave Orion no VirusTotal / MalwareBazaar key of its own, the
  safety check uses the ones in `%LOCALAPPDATA%\SecurityCompanion\config.json`, for the same hash lookups only.
- **Texture stores.** The badge rebuild runs `vicerpf.exe` that you put in the `tools` folder, and writes new stores in the
  runner's mods folder. All car mods OFF / ON is the only thing that writes to a game file: it puts light points already
  written into `levels.rpf` back to the game's own bytes, or in again, and checks them.
- **Your settings.** Tokens and keys are stored in `state\settings.json`, encrypted with Windows DPAPI for your
  Windows account. They're never sent back to the window, never logged, and the GitHub token is only sent to
  `api.github.com`.
- **Registry**, only when you switch these on in Settings: the Startup-folder shortcut (a file, not the registry),
  and `HKEY_CURRENT_USER\Software\Classes\gta6mods` / `sixmods` for "Install with 6Mods" links. Turning the setting
  off removes them again (only if they still point at Orion).
- **Downloads** come only over HTTPS, from github.com / git.gtahub.st (release files) or, through the 6Mods link
  flow, gta6-mods.fr and its own file storage (one fixed host, only as the end of a redirect), and are capped at 1 GB.
- **The vicerpf_mods loader**, only when you press Update loader: the DLL from its GitHub release has to match the
  release's SHA-256 and pass the safety check, and the old one is kept.
- **What starts the mods in CNF** (`cnf_setup.py`), only when you press a button for it: cnf-loader, VISE and Kerosene from the newest
  releases of those projects, and Orion's own CNF mod starter from this one. Each download has to have the SHA-256 that GitHub names for it
  (or, for our own starter, the one written down in Orion) and the one on the project's own list. Then the safety check above looks at it:
  *danger* stops the press, and a reason for *caution* is named in the result. They go into CNF's folder together or not at all, with CNF
  closed. What was there is copied into your backups folder first, and "Take it out again" puts it back. Kerosene's own updater scripts
  are left out. All of them run inside CNF with your rights, as every mod does. As with Orion's own update (see below), the checksum
  can't help if somebody takes over a project.
- **The list of mods that work in CNF** is read from cnf-loader's page on GitHub, at most once a day. Only its text is used.
- **Vodka's `cache\dstorage`** is renamed when read-time patch mods change; one older copy is kept, older ones are deleted.
- **Restore car support** runs `git` and `cargo` on your local Vodka source, builds into Orion's own folder, puts
  the source back as it was, and keeps your previous `vodka.exe`.

## Orion's own update

Everything above is about mods and what starts them. Orion's own update is the one download that Orion does start, so it has rules of its own
(`self_update.py`).

- **Where from**: only this project's releases on GitHub, over HTTPS, and only after you pressed Update now. Any other address is refused,
  also at the end of a redirect. Your GitHub token, if you saved one, isn't used for it.
- **What is checked**: the file's SHA-256 has to be the one GitHub names for it. Only files on the list in the zip (`orion-files.json`) are
  used, each with its own SHA-256. A zip with names that point out of Orion's folder, with links, or with a list that names your own data is
  refused.
- **What is started**: the new version, first in a folder of its own to see whether it starts at all, then in place of the old one. If it
  doesn't open there, the old files go back. If it names other Python packages than the old one, pip installs those first, from PyPI.
- **What the checksum is good for**: it catches a download that broke off or was swapped on the way. It comes from the same GitHub project as
  the file, so it can't help if somebody takes over the project: they could publish a bad version with a matching checksum, and it would run
  with the rights of your Windows account, like Orion itself. The releases aren't signed. If that is too much trust, switch off Settings >
  Orion > Look for new Orion versions, and read the changes before you update by hand.

## Reporting a vulnerability

Please don't open a public issue for a security problem. Use GitHub's **private vulnerability reporting** on this
repository (Security tab > Report a vulnerability), with steps to reproduce. You'll get an answer as soon as
possible; a fix is released before details are made public.

If a mod got past the safety check and turned out to be malicious, please also report it to the site that hosts
it and to Microsoft (https://www.microsoft.com/wdsi/filesubmission).
