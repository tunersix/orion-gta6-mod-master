Starts your mods in CNF 2.0. CNF has no mod loader of its own: with this starter, every `.dll` and `.asi` mod in `bin\mods` starts by itself, and the
files can be exactly the ones that their authors released.

## Put it in

1. Close CNF and open the folder `bin` in CNF's folder, where `cnf.exe` is.
2. An `avrt.dll` from [cnf-loader](https://github.com/scarlettdoppler/cnf-loader) has to go out first: only one of the two can start the mods. The
   `avrt.dll` of CNF's DLC pack is another file and stays.
3. Unpack `wevtapi.dll`, `plugins` and `mods` from the zip into `bin`. When you update, keep your own `mods\cnf-starter.ini`.
4. Start CNF as always. The last line of `bin\mods\cnf-starter.log` says whether everything started: `RESULT ok`.

To take it out, delete `wevtapi.dll` in CNF's `bin` folder. `README.txt` in the zip says where each kind of mod goes, and what is known not to work.

## Good to know

- Made for CNF 2.0, build `ee424ca0e9`.
- It runs together with CNF's DLC pack, [VISE](https://github.com/letilav0/VISE), ViceHook and Kerosene.
- It changes no file of CNF, the game or Windows, writes only its own log, and never goes online. The source is in the folder `starter` of this project.
- Your virus protection may not like a file that starts mods in a game. Don't switch your protection off for it.
- This is a part of [Orion](https://github.com/tunersix/orion-gta6-mod-master/releases/latest), but you don't need Orion to use it.
