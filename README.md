# Orion: GTA 6 Mod Master

A small Windows mod manager for the GTA VI PC modding scene: it keeps track of the mods you have, tells you
when they update, installs new ones after a safety check, and switches them on and off without deleting anything.

> **Unofficial fan tool.** Orion is not affiliated with, endorsed by or connected to Rockstar Games, Take-Two
> Interactive, or any of the mod sites and projects it links to. It contains **no game files** and does not help
> anyone obtain them: you need your own legally owned copy of the game. Use mods at your own risk, and never
> online where the rules forbid them.

![My mods: every mod you track, its newest release and an on/off switch](docs/my-mods.jpg)

![Settings: folders with Browse, Open and Auto-detect](docs/settings.jpg)

<sub>Screenshots use example data.</sub>

## What it does

- **My mods**: every mod you track, what's installed on this PC, its newest release, and a switch to turn it
  on or off. Switching off renames a mod's files to `.off` (or moves them into your backups folder), so nothing
  is ever deleted and switching on puts them back exactly.
- **Presets**: save which mods are on as a named preset ("Save current as...", overwrite, rename, delete) and
  switch between presets from the top of My mods. Applying one switches only the mods whose state differs
  (off first, then on, so two car packs for the same car can swap); mods installed after a preset was saved
  stay as they are. The selector shows which preset matches what's on now, or "custom". Stored in
  `state\presets.json`.
- **Install a mod**: pick a `.zip` / `.7z` / `.rar` / loose `.asi`, `.dll` or `.luau` (or paste a GitHub /
  GTAHub link). Orion unpacks it into a staging folder, runs the **safety check**, and shows where every file
  would go. Nothing is copied until you press Install, and nothing from a download is ever run. Updates keep
  the old version in your backups folder and carry your changed `.ini` settings over. If the mod would switch off
  another loader you have on, Orion names it and asks again first. Downloads and installs that failed stay on a list
  with the reason, Retry and Open page.
- **Update checks** for mods from GitHub, GTAHub (git.gtahub.st), gta6-mods.fr, vicemods6.com,
  libertycity.net and runners' own Forgejo sites. A mod that's on several sites is checked on each of them: Download
  offers the newest version, or lets you pick the site.
- **Repos**: a combined, searchable list of new mods from all of those sites. The same mod on GitHub / GTAHub and
  gta6-mods.fr is one card.
- **Several launchers**: with Tequila, Darner or CNF next to your main runner, a switch at the top of My mods shows each one's
  own mods, on/off switches and presets. Copy a mod from the main runner with one click; the main one is never changed by
  the others' switches.
- **CNF** starts no mods by itself. **Set up mods for CNF**, at the top of My mods, changes that with one press: Orion gets
  [cnf-loader](https://github.com/scarlettdoppler/cnf-loader) and [VISE](https://github.com/letilav0/VISE) (projects of their own, not
  part of Orion) from GitHub, checks them and puts them in CNF's folder. **Add Kerosene** there does the same for
  [Kerosene](https://github.com/ACDevkit/Kerosene), the mod menu, with the ViceHook it needs. The same place updates all of it and takes
  it out again. From then on mods are installed, switched and copied as in the other launchers. Each mod shows what cnf-loader's page
  says about it in CNF, and Copy never replaces a build of a mod made for CNF with the usual one, or the other way round.
- **CNF's DLC pack** is a file called `avrt.dll`, and so is cnf-loader: only one of them can be there. With the DLC pack in, Orion asks.
  Either cnf-loader goes in and the pack goes to your Backups folder, or the pack stays: Orion's own **CNF mod starter** starts the mods
  under another file name. Kerosene comes with that one, too, because cnf-loader's page says to switch VISE off for Kerosene.
- **Your choice of main launcher** (Settings > Launchers): new mods and updates go into the main one. Changing it keeps
  every mod on or off as it is in each launcher and leaves the old one's folder alone, and it can be taken back. A
  launcher Orion doesn't know can be added there: pick its program and say where it keeps its mods.
- **Runner news**: newest releases of the launchers on your PC and of the runners/forks people actually use (PortWatch's community list).
- **Achievement guard** (for the SumoNoir Achievements mod): when an online session reports every achievement
  at once, Orion puts your real progress back when the game closes. Backups of every change are kept.
- **Car packs and Vodka car support**: car packs (`patches.txt` + replacement files) are installed like any
  other mod. They need a small patch to the Vodka runner, which Orion can re-apply and rebuild after a Vodka
  update ("Restore car support"), and Orion warns you when an update dropped it. See
  [patches/README.md](patches/README.md).
- **Custom cars**: car packs have their own section, with pictures and a picker when several replace the same car. Full-detail
  packs (loose models read by the vicerpf_mods loader), their badge textures, Vice City Studio's cars, the names in Real Car
  Names and Kerosene's spawner pictures all follow what's on. Orion checks car models for a known crash cause.
- **vicerpf_mods loader**: watch `https://github.com/0x000NULL/vicerpf-modloader` and Orion shows which version you
  have, updates it in place (checked against the release's SHA-256) and can undo the update.
- **Vodka's file cache**: when a mod that patches the game's files as they are read goes on, off or in, Orion moves
  Vodka's `cache\dstorage` aside so old reads aren't used (the next start is slower, one older copy is kept).
- **VISE car-hook switch** (experimental): edits one byte pattern in VISE's profile so SixM can register cars;
  VISE's own car spawning is off while it's applied.
- **"Install with 6Mods" links**: optionally, gta6-mods.fr's install button can hand the mod to Orion (you still
  pass the site's human check in your browser; Orion then downloads the one file the site offers and scans it).

## Requirements

- Windows 10 or 11 (Orion uses Windows APIs throughout; it does not run elsewhere).
- Python 3.10 or newer (3.12 recommended) from python.org, with the `py` launcher.
- [pywebview](https://pywebview.flowrl.com/) (installed from `requirements.txt`) and the Microsoft Edge
  WebView2 runtime (already on Windows 11 and on up-to-date Windows 10).
- Microsoft Defender (built into Windows) for the safety check.
- Optional: [7-Zip](https://www.7-zip.org/) for `.7z` / `.rar` mods.
- Optional, for badge textures and Kerosene pictures: [vicerpf](https://github.com/0x000NULL/vicerpf) 0.5.0's `vicerpf.exe` in the
  `tools` folder next to `tracked.json`.
- Optional, only for **Restore car support**: Git, Rust (rustup / cargo) and Vodka's source folder.

## Install and run

Download the newest `Orion-<version>.zip` from [Releases](https://github.com/tunersix/orion-gta6-mod-master/releases), unzip
it and run the last two lines below in its folder. Or with git:

```bat
git clone https://github.com/<you>/orion-gta6-mod-master.git
cd orion-gta6-mod-master
py -3 -m pip install -r requirements.txt
"Start Orion.cmd"
```

On the first start Orion opens **Settings > Folders**. Press **Auto-detect** (it finds a running `vodka.exe`, the
usual Americas Launcher layout, the game folder next to it, the achievements folder and your Downloads folder),
then set anything it missed with **Browse**. Each folder shows a plain check ("levels.rpf isn't in this folder",
"vodka.exe found (0.8.1)", ...). Nothing goes online until the game or runner folder is set.

To get a desktop shortcut: `pyw -3 app\Orion.pyw --make-shortcut`. Settings can also make Orion start with Windows
(minimized to the taskbar) and register the "Install with 6Mods" links.

### Updates

When a new version of Orion is out, a line under the tabs says so, with **What's new**, **Update now**, **Later** and **Skip this version**.
Nothing is downloaded before you press Update now. Then Orion downloads `Orion-<version>.zip` from this project's Releases, checks it, tries
whether it starts, closes, swaps its program files and opens again. A small window says so meanwhile. If the new version's window doesn't open,
or the new version crashes within a minute, the old files come back and Orion says so. Your mods, your mod list, your settings and your backups
aren't touched. Program files you changed yourself are replaced too: your version is kept in `state\self-update\before-<new version>`, and Orion
says which ones. Of these backups the newest two stay, and every one with something of yours in it.

- **What it asks**: GitHub, for the newest release of this project, when Orion opens and while it stays open, at most every 6 hours (10
  minutes after a try that failed). GitHub sees your IP address, as any website does, and gets the name `Orion`. Nothing about you, your PC,
  your folders or your mods is sent, not even the version you have. If a new version needs other Python packages, pip fetches them, as it did
  when you installed Orion.
- **Switch it off**: Settings > Orion > **Look for new Orion versions**. **Check now** beside it still works.
- **Go back**: Settings > Orion > **Go back to** the version before puts that one in again, from the backup. The version you left isn't
  offered again, the next one is. The same goes for a version that Orion itself took back.
- **With git**: a clone doesn't look for new versions and doesn't update itself. Use `git pull`.
- **Version 1.3.0 and older can't do this**: download the newest version once by hand.

### Command line

Everything also works without the window:

```bat
py -3 gta6tools.py                 & rem list of commands
py -3 gta6tools.py paths           & rem show the folders and whether they look right
py -3 gta6tools.py paths detect    & rem fill in what can be found automatically
py -3 gta6tools.py paths set runner "C:\Games\...\target\release"
py -3 gta6tools.py updates         & rem check your mods (writes reports\updates.html)
py -3 gta6tools.py newmods         & rem look for new gameplay mods
py -3 gta6tools.py watch https://github.com/owner/mod
py -3 gta6tools.py achievements fix
py -3 gta6tools.py cars-check      & rem check car models for the known crash cause (--fix pads them)
py -3 gta6tools.py badges          & rem the car packs' badge textures (badges rebuild)
py -3 gta6tools.py combo           & rem Real Car Logos + s21 cars together, see combined-patches
py -3 car_mods_switch.py off       & rem every car mod off, "on" puts them back
py -3 gta6tools.py launchers       & rem your launchers ("launchers main tequila" makes another one the main one)
py -3 gta6tools.py dstorage        & rem does Vodka's file cache match the patch mods that are on
```

## Configuration

All of it is in the app (Settings). Under the hood:

| File | What's in it |
| --- | --- |
| `tracked.json` | Your folders (`paths`) and your mod list (`mods`). Made on first run. See `tracked.example.json` for the format. |
| `state\settings.json` | App settings. Tokens and keys are stored encrypted with Windows DPAPI (readable only by your Windows account). |
| `state\`, `reports\`, `backups\`, `mod-backups\` | Caches, logs, install staging, backups of everything Orion changes. |

They live next to `gta6tools.py`, or in the folder named by the `ORION_HOME` environment variable. All of them are
in `.gitignore`: never commit them (your mod list and paths are personal).

A mod in `tracked.json` has one `source` and, if it's on other sites too, a list of `extra_sources` in the same form
(`{"github": "owner/repo"}`, `{"gta6modsfr": "mod-slug"}`, ...).

Folder settings (`paths`): `game`, `runner` (the folder with `vodka.exe`), `larp_mods` (the runner's own `.dll`
mod folder), `achievements_dir`, `downloads`, `mod_backups`, `tequila`, `darner` and `cnf` (optional, other launchers; CNF's is its `bin` folder), `runner_source` (optional, for car support),
`americas_exe` (optional), `main` (the main launcher's id: `runner` and `larp_mods` are then its folders). Launchers you
added are in `launchers` (`{"<id>": {"name", "exe", "mods", "asi", "vise", "loader"}}`). Environment variables like `%LOCALAPPDATA%` work in them.

Optional keys (Settings > Keys, or environment variables of the same name):

- `GITHUB_TOKEN`: raises GitHub's limit from 60 to 5,000 requests an hour. A fine-grained token with **no**
  permissions is enough.
- `VIRUSTOTAL_API_KEY`, `MALWAREBAZAAR_AUTH_KEY`: hash lookups during the safety check.

Settings also has the update-check interval, a switch per site, and the minimum PortWatch testers for runner news.

## CNF mod starter

CNF 2.0 starts no mods by itself. The **CNF mod starter** does that, with or without Orion, and next to CNF's DLC pack:
[download CNF-starter-2.0.0.zip](https://github.com/tunersix/orion-gta6-mod-master/releases/tag/cnf-starter-2.0.0). Its source is in [`starter`](starter).

## Safety model

See [SECURITY.md](SECURITY.md). In short: Orion never runs anything from a mod's download; every install is shown to you
first; Microsoft Defender scans every download and what it unpacks to; program files are inspected for things a
game mod has no reason to do (internet access, starting programs, autostart entries, reading browser data,
injecting into other programs, packing); and every change is reversible from backups.

## Being a good citizen of the mod sites

- Requests to each site are spaced out (1 to 2 seconds between pages on the mod sites; GitHub searches 6.5 s apart,
  and repeat GitHub checks use ETags so they don't count against the limit).
- It identifies itself with a generic User-Agent (`Orion/<version>`), with no personal details.
- **vicemods6.com**: only the sitemap and public mod pages are read. `/api/` and `/files/` are never requested
  (the site's robots rules); downloads open in your browser.
- **libertycity.net**: only the public listing and file pages; its `/go/` download redirects are never followed by
  Orion; downloads open in your browser.
- **gta6-mods.fr**: its public WordPress REST list and mod pages. Downloads sit behind a Cloudflare human check:
  Orion never tries to get past it. It opens the download page in your browser (and picks the file up from your
  Downloads folder), or receives the one-time link the site's own "Install with 6Mods" button creates after you pass
  the check. That link may end at the site's own file storage; no other host is accepted.
- GitHub release files are downloaded only from github.com / git.gtahub.st over HTTPS, 1 GB at most.
- Each site can be switched off in Settings.

## Uninstalling

Turn off "Start with Windows" and "Install with 6Mods" links in Settings, then delete the folder. Your mods stay
as they are; their kept copies are in your backups folder.

## License

MIT, see [LICENSE](LICENSE). The Vodka patch in `patches/` is GPL-3.0-or-later, like Vodka itself
(see [patches/README.md](patches/README.md)).
