# Changelog

## 1.0.0 (2026-12-20)

First public release.

- My mods: installed versions, newest releases, on/off switches (rename to `.off` or move to the backups folder),
  updates that keep old versions and carry `.ini` settings over, uninstall that keeps the files.
- Installer with a safety check (Microsoft Defender, optional VirusTotal / MalwareBazaar hash lookups, PE import and
  string analysis, script checks) and a preview of every file before anything is copied.
- Update checks and a combined new-mod list for GitHub, GTAHub, gta6-mods.fr, vicemods6.com and libertycity.net;
  runner news from PortWatch's community list.
- Achievement guard for SumoNoir Achievements.
- Car packs, and Restore car support for Vodka (patch in `patches/`, GPL-3.0-or-later), with a warning when a Vodka
  update drops it.
- VISE car-hook switch (experimental).
- Settings: folders with validation, Browse / Open and auto-detect (also the first-run setup), update-check
  interval, a switch per site, GitHub / VirusTotal / MalwareBazaar keys stored with Windows DPAPI, "Install with
  6Mods" links on/off, start with Windows.
- Polite networking: per-site request spacing, generic User-Agent, no requests to paths sites keep programs off.
- Data folder can be moved with `ORION_HOME`.
