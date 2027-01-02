# Contributing

Thanks for helping. Issues and pull requests are welcome.

- **Bugs**: open an issue with what you did, what happened, your Windows version, and the relevant lines from
  `state\app.log`. Remove anything personal (paths with your user name, tokens) before posting.
- **Pull requests**: keep them focused. Orion has no dependencies besides pywebview: please keep it that way, and
  keep the backend (`gta6tools.py`, `modscan.py`) standard-library only.
- **Style**: plain, short user-facing messages that say what happened and what to do; every change to a user's
  files must be reversible (move, rename, back up: never delete).
- **Mod sites**: respect their rules. No scraping of paths a site's robots rules exclude, no automating past human
  checks, keep the per-site request spacing in `HOST_GAP`, keep the generic User-Agent.
- **Never commit** `tracked.json`, `state\`, `config.json`, logs, backups, game files or third-party binaries.
- **Check before sending**:

  ```bat
  py -3 -I -m py_compile gta6tools.py self_update.py launchers.py cnf_launcher.py modscan.py app\Orion.pyw
  py -3 gta6tools.py paths
  py -3 -I tests\cnf_test.py
  py -3 -I tests\self_update_test.py
  ```

- The Vodka patch in `patches/` is GPL-3.0-or-later; contributions to it are under that license, everything else
  under MIT.
