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
3. **Plan.** You see every file and where it goes. Mods that need their own installer, game-archive mods and
   framework updates are refused with an explanation instead of guessed at. A mod's own install script is never
   run; if it only copies files (and maybe flips a setting in `vise.ini`), Orion does that itself.
4. **Install.** Files are copied into your backups folder first, then moved into place. Every change is logged in
   `state\toggles\history.log`, replaced files are kept, and any failure puts everything back.

The safety check lowers the risk, it does not remove it. A new, targeted piece of malware can pass every layer.
Only install mods from authors you trust.

## Other things Orion touches

- **Your settings.** Tokens and keys are stored in `state\settings.json`, encrypted with Windows DPAPI for your
  Windows account. They're never sent back to the window, never logged, and the GitHub token is only sent to
  `api.github.com`.
- **Registry**, only when you switch these on in Settings: the Startup-folder shortcut (a file, not the registry),
  and `HKEY_CURRENT_USER\Software\Classes\gta6mods` / `sixmods` for "Install with 6Mods" links. Turning the setting
  off removes them again (only if they still point at Orion).
- **Downloads** come only over HTTPS, from github.com / git.gtahub.st (release files) or, through the 6Mods link
  flow, gta6-mods.fr, and are capped at 1 GB.
- **Restore car support** runs `git` and `cargo` on your local Vodka source, builds into Orion's own folder, puts
  the source back as it was, and keeps your previous `vodka.exe`.

## Reporting a vulnerability

Please don't open a public issue for a security problem. Use GitHub's **private vulnerability reporting** on this
repository (Security tab > Report a vulnerability), with steps to reproduce. You'll get an answer as soon as
possible; a fix is released before details are made public.

If a mod got past the safety check and turned out to be malicious, please also report it to the site that hosts
it and to Microsoft (https://www.microsoft.com/wdsi/filesubmission).
