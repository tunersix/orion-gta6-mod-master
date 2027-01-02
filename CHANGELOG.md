# Changelog

## 1.4.0 (2027-01-02)

- Mods for CNF at one press. CNF starts no mods by itself, so the top of My mods has a button for it now: Orion gets cnf-loader and VISE from
  their own GitHub releases, checks both (GitHub's checksum, each project's own list, and Orion's safety check) and puts them beside
  `cnf.exe`. All of it goes in or nothing, with CNF closed, and what was there is copied into your Backups folder first.
- **Add Kerosene** in the same place gets the mod menu with the ViceHook it needs, and Orion's own CNF mod starter. With that one VISE can
  stay on beside Kerosene. Kerosene settings that you changed are never replaced.
- The same place says when there's a newer cnf-loader, VISE, starter or Kerosene, which counts as an update. It takes everything out again,
  or only Kerosene, or undoes the last change.
- CNF's DLC pack and cnf-loader are files of the same name, so only one of them can be there. With the DLC pack in, Orion asks: cnf-loader,
  and the pack goes to your Backups folder, or the CNF mod starter, and the pack stays. The starter has releases of its own in this project.
- Each mod in CNF says what cnf-loader's page knows about it: works, seen by players, needs its own installer and what to choose there, or
  doesn't work. Orion reads that list at most once a day. A mod that isn't started says why first.
- Mods made for ViceHook go into CNF's plugins folder when VISE is there without the real ViceHook, because VISE starts them only from there.
- Mods that are a VISE package (a folder with `vise.mod.json`, like Parq and Superhuman) can be installed in every launcher with VISE. They go
  to `packages\<id>`.
- cnf-loader 0.3.7 is known, and the version of a newer one is read from its file where it has one.
- Orion's own update: a small window says what goes on. If a new version crashes within a minute after its window has opened, the one before
  comes back and says why. Both count from the update after this one, because 1.3.1 still puts this one in.
- Update now no longer waits for the first search for new mods, and Install with 6Mods pressed during an update isn't lost: the next window
  gets it.
- A full drive or a locked file no longer keeps Orion from opening when a message waits, and a good update isn't taken back because of one.
  If a file of the backup is missing, Orion keeps the new version or says what to do. A folder path that is too long is said in plain words.
- Of the backups of Orion itself the newest two stay. One with something of yours in it is never removed.
- `tests/cnf_setup_test.py`: checks for the CNF part on made-up folders, with a pretend GitHub on your own PC.

## 1.3.1 (2027-01-01)

- Orion updates itself from this project's releases. It looks when it opens and while it stays open, at most every 6 hours, shows what's new,
  and downloads nothing until you press Update now. Switch it off in Settings > Orion > Look for new Orion versions. From 1.3.0 and older, this
  version has to be downloaded once by hand.
- Before anything is replaced, the download has to match the checksum GitHub names for it and the release's own list of files
  (`orion-files.json` in the zip), and the new version has to start in a folder of its own.
- The program files are swapped while Orion is closed. If the new version doesn't open, the old files come back and Orion says so. Your own
  data isn't part of it. Program files you changed yourself are kept in the backup.
- Settings > Orion > Go back to the version before puts that one in again, from the backup. A new version can be skipped.
- The update also works on PCs where Windows still has an old certificate: Windows' own `curl.exe` takes over there, and it checks
  certificates too.
- A git clone is left alone: it's updated with `git pull`.
- `release/make_release.py` packs a release: the same commit gives the same bytes on every PC. The release job runs the new test first and
  publishes nothing when it fails.
- `tests/self_update_test.py`: checks for all of this on made-up folders, with a pretend GitHub on your own PC.

## 1.3.0 (2027-01-01)

- CNF is a launcher Orion knows. It's found in `%LOCALAPPDATA%\cnf\bin` or in Americas Launcher's `runners` folder (an unpacked
  download anywhere else: Settings > Launchers > CNF > Find it), shows its build number, and can be the main launcher. An entry for
  `cnf.exe` that was added by hand gets the right folders. While `cnf.exe` runs, nothing is changed, as with the other launchers.
- CNF starts no mods by itself. Without a mod loader beside `cnf.exe`, Orion refuses to install, copy or switch on mods there and
  says what is missing; mods that are already there are shown as not started. It knows cnf-loader by its file (the releases up to
  0.3.6 by version) and reads and undoes the `.disabled` of cnf-loader's own manager.
- VISE alone is enough for its plugins and scripts in CNF, not for the .dll and .asi mods in CNF's mods folder. Those say that they
  need cnf-loader.
- cnf-loader and CNF's DLC pack are both called `avrt.dll`. Orion tells them apart, never puts one there itself, and refuses a
  download with either as a mod, with a word about the one it would replace.
- Notes on mods that fail in CNF: NativeFirstPerson 0.7.1, Valoria Weather 0.4.4, JF PC Native Controls up to 1.6.0, ViceGaragePics
  0.4.1, and VISE's texture plugin without cnf-loader 0.3.6.
- A copy of a mod that was built for CNF doesn't count as different, and neither Copy nor Update loader replaces it. With CNF as
  the main launcher, Copy doesn't bring such a build into another launcher either.
- `https://github.com/scarlettdoppler/cnf-loader` can be watched like a mod: Orion shows the version you have and the newest one.
- Mods for VIper are recognised (a .dll with VIper's own table). Only VIper's loader starts them, so their status says "needs VIper"
  until VIper is there.
- libertycity.net: a mod's version comes from the page's own list, the brackets in its title or the name of the file, and its date is
  the day of the upload, not of the last edit of the page. gta6-mods.fr: "Version V3.9" is read too.
- Lists are quicker when two launchers share the files of a mod.
- `tests\cnf_test.py`: checks for all of this on made-up folders.

## 1.2.1 (2026-12-31)

- Runner news reads PortWatch's own site: the copy of its list on GitHub stopped on 2026-12-11. The launchers on this PC
  come first, also when PortWatch no longer rates them. A build without a release page Orion can read opens PortWatch, a
  page that is gone says so, and when PortWatch can't be reached the last list and the last known releases stay.
- Mods no longer start twice in a launcher where VISE and ViceHook both load the `mods` folder (Tequila, for example).
  Orion keeps a small VISE package there, `packages\orion-one-loader`, that names the mods ViceHook starts, so VISE leaves
  them alone. Deleting that folder undoes it until Orion looks at that launcher again.
- In a launcher that isn't the main one, a mod's update status goes by the version in that launcher. It went by the main
  launcher's copy, so a mod updated only there kept saying "update available".
- Orion opens faster: files that need comparing are compared in the background, and the list fills in when that is done.

## 1.2.0 (2026-12-30)

- Choose the main launcher in Settings > Launchers (or `gta6tools.py launchers main <id>`): new mods and updates go into
  it. Every mod stays on or off as it is in each launcher, the old launcher's folder isn't changed and may be deleted
  afterwards, and a change that stops halfway is taken back at the next start.
- Add a launcher Orion doesn't know, with its own folders for .dll mods, .asi mods and VISE.
- Mods made for one launcher only are kept, and shown as not for the main one.
- A mod that is only in the launcher being shown is compared with its newest release, instead of "installed version unknown".
- A failed update check keeps the last known release. At GitHub's hourly limit, the project's releases/latest page tells
  whether the kept release list is still current.
- Packages with VISE's own `mods.json` install, with the name and version from that file; licence and docs folders are left out.
- The number libertycity.net puts at the end of file names is no longer part of a mod's name.

## 1.1.1 (2026-12-29)

- A program in a subfolder of a mod's own `mods\` or `plugins\` folder, beside its .asi plugin (SUBWOOFER++'s
  MixSub++.exe), counts as one of the mod's files, and the preview names it. Orion never runs it. Installers and scripts
  are treated as before.
- In `tracked.json`, a mod's `edits` (a list of `what`, `file`, `find`, `put`) are text changes of your own that go into
  every new version. `find` must be in the new file exactly once; otherwise the update says that edit isn't in it.
- Safety check: files identical to the installed ones are no longer reported for how they look inside (Defender and the
  hash lookups still cover them, changed files first), a .dll or .asi is no longer a "disguised double extension", and code injection functions in a file
  with Microsoft's valid signature are a note instead of a danger.
- A `Linux` folder beside the Windows files of a mod is left out.
- The version is read from gta6-mods.fr names that end in -6Mods, and a package's main file is its .asi when it has one.

## 1.1.0 (2026-12-29)

- Custom cars: a section in My mods for car packs, sorted by the GTA car each one replaces, with the real car, its picture
  (hover to enlarge) and its version. When several packs replace one car, pick which one is on, or the game's own.
- Full-detail car packs (`carstream.json` + `stream\`), served by the vicerpf_mods loader. One pack per car, and no two mods
  with the same streamed file. The installer pads models that break the game's 64 KB rule (they can crash the game), and
  Check car files looks at every installed pack.
- Badge textures of car packs: Orion rebuilds the game's texture stores with the badges of the packs that are on, in the
  loader's own folder. Needs vicerpf.exe; the game's files aren't changed.
- Real Car Names shows the names of the car packs that are on. Your own names stay as you set them.
- Vice City Studio: its cars show in Custom cars, one switch for all its mods, and warnings about its loader and folders.
- Kerosene's spawner shows the pictures of the car packs that are on (Refresh / Undo Kerosene previews.cmd).
- Combined car patches: Real Car Logos and s21 add-on cars through one engine (`combined-patches/`, advanced).
- All car mods OFF / ON: everything car-related out and back, checked file by file. A preset can include it.
- Real Miami Signage and Welcome to Miami change the same signs, so only one can be on.
- The safety check can also use the VirusTotal / MalwareBazaar keys of the Security Companion app, when it's installed.
- DualSense for mods ON / OFF, and shortcuts for the most used commands.
- Several launchers side by side: a switch at the top of My mods shows Vodka, Tequila or Darner, each with its own list,
  on/off switches and presets. The runner in Settings > Folders stays the main one: mods are installed and updated there.
  The others are found by themselves (or set in Settings > Folders). Switching a mod on in one that doesn't have it copies
  it from the main one; mods whose copy differs are marked, with Copy / Copy all; Switch all off parks everything. Each
  launcher keeps its own settings files. A mod installed while another launcher is shown goes into that one and stays off
  in the main one. In `tracked.json`, `with` names extra folders a mod needs and `only` the launchers it works in.
- The installer no longer refuses a mod just because an installer or helper program is in its zip: when the plain mod
  files are there too, they go in and the program is left out, never run. Installer-only mods, game-archive mods and
  unclear layouts are still refused.
- Update checks: an unchanged GitHub answer read through curl no longer shows as "couldn't check", and messages say
  when a page is gone or taken down. A download that breaks off is no longer kept as if it were whole.
- The game counts as running when any of the launchers is.
- Presets: named sets of which mods are on, with a selector at the top of My mods (apply, save current as new or
  over an existing one, rename, delete; shows the matching preset or "custom"). Applying switches only the mods
  that differ, off before on; mods a preset doesn't list are left alone. The game must be closed to apply.
- Turning a car pack on is refused while another installed pack replaces the same car (switch that one off first).
- One mod on several sites: a mod can have `extra_sources` besides its main page. Update checks read every one,
  Download uses the site with the newest version (a direct download wins a tie), and the button opens a menu to pick
  the site yourself. A mod page that links the mod's own GitHub / GTAHub repo adds it as a second source.
- Repos: the same mod on GitHub / GTAHub and gta6-mods.fr is one card with links to each site; gta6-mods.fr mods show
  their author; a "By category" view.
- Failed downloads and installs: a list under Install a mod (instead of "In your Downloads") with the reason and
  Retry, Open page and Dismiss. A row goes away when the mod installs.
- "Install with 6Mods" links: fixed every download being refused ("no 200"), and gta6-mods.fr's own file storage is
  accepted as the end of a redirect.
- Downloads fall back to Windows' curl when Python's certificate list is out of date (certificates are still checked).
- Version comparison understands `v1.3` = `1.3.0` = `name-v1.3`, dates, and alpha / beta / rc numbers.
- The installer warns before a mod that would switch off another loader (streamed-file and `.carpatch` hooks), and asks
  again before installing it. It also explains add-on cars for s21's CarLoader, refuses a VISE texture override that
  changes the same texture as an installed one, and accepts releases laid out as `bin\mods`, `bin\plugins`.
- When read-time patch mods (carswap.dll, s21carloader.dll, carloader.dll) change, Vodka's `cache\dstorage` is moved
  aside, so the game doesn't use reads from the old set. One older copy is kept. `gta6tools.py dstorage` shows it.
- vicerpf_mods loader: watch its GitHub page and Orion shows the installed version (by SHA-256) and can update it in
  place, with Undo.
- Restore car support also copies the shaders that belong to the new build (the old ones are kept).
- Long notes fold under "Show details". A failed update no longer risks the installed files, and two updates in the same
  second keep separate backups. The GitHub token is never on a command line, also when curl is used.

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
