# combined-patches/

Real Car Logos (`carswap.dll`) and s21's CarLoader (`s21carloader.dll`) both take over the game's file reads, so only one of
them works at a time. These scripts merge the add-on cars' patches with the installed Real Car Logos patches, so both run
through `carswap.dll`. Advanced, and it needs building once.

1. Get the builder: clone [s21carloader](https://github.com/Parricidium/s21carloader) (by Parricidium; the patch was made
   against commit `2dae9ba`), run `git apply --ignore-whitespace s21build-base.patch` in it, then `cargo build --release --locked` in
   `src\builder`. Put `target\release\s21build.exe` in the `tools` folder of your Orion data.
2. Build a set (reads the game, writes only its own output folder, checks the result offline):
   `py -3 compose_run.py --cars car1,car2 --mods <folder with <car>\s21car.json> --out <new folder>`
3. Game closed: `py -3 ..\gta6tools.py combo on <that folder>`. `combo off` puts Real Car Logos' files back byte for byte,
   `combo status` says whether a game file changed since the set was built.

Sell the add-on cars and save before switching the set off: a save that has one loads to a black screen.

`s21build-base.patch` changes s21build, which its Cargo.toml licenses under MIT; the patch is under the same licence. No part
of s21carloader or of the game is included here.
