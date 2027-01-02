CNF mod starter 2.0.0

CNF 2.0 runs GTA 6 on a PC, but it has no mod loader of its own: nothing in a mods folder starts.
This starter changes that. Every mod in bin\mods starts by itself when you start CNF. There is no
list to fill in, and the mods can be exactly the files that their authors released.

It is made for CNF 2.0, build ee424ca0e9. With another build it leaves alone whatever it doesn't
find as expected and says so in its log. The game starts all the same.

It works on its own, and this text says how to put it in by hand. It was made for Orion, a free mod
manager. Orion 1.4.0 and newer can also put it in and take it out for you.

The newest version of both is on the Releases page of github.com/tunersix/orion-gta6-mod-master
(CNF-starter-...zip is this starter, Orion-...zip the mod manager). Take it from there only.


PUT IT IN

1. Close CNF. Open CNF's folder, and in it the folder bin, where cnf.exe is.
2. Is there an avrt.dll from cnf-loader? Take it out: cnf-loader starts mods as well, and only one
   of the two can do it. (If both are there, this starter stays out.) The avrt.dll of CNF's DLC
   pack is another file. That one stays. An earlier version of this starter ran together with it.
3. Copy these three files from the zip into bin. Make the folders plugins and mods if they are
   missing:
      wevtapi.dll                   next to cnf.exe
      plugins\zz-cnf-starter.asi    only VISE uses it, without VISE it does nothing
      mods\cnf-starter.ini          your settings. When you update, keep the one you have
4. Start CNF as always.


TAKE IT OUT

Close CNF and delete wevtapi.dll in CNF's bin folder. That's all: CNF is as it was before. The
other files do nothing without it. If you want to remove them too, delete
plugins\zz-cnf-starter.asi and everything in bin\mods that begins with cnf-starter.
Leave the wevtapi.dll in the Windows folder alone. It belongs to Windows.


WHERE THE MODS GO

   .dll and .asi mods    into bin\mods itself, not into a folder in there. What comes with the mod
                         goes where its author says
   VISE                  unpack its Windows bundle into bin, so that vise_core.dll, xinput1_4.dll
                         and ViceHook.dll are next to cnf.exe. Its plugins go into bin\plugins, its
                         scripts into bin\scripts
   ViceHook              its ViceHook.dll into bin\mods. The ViceHook.dll that comes with VISE is
                         another one: that one stays next to cnf.exe

You need VISE or ViceHook only for mods that ask for them. Both at once is fine, too.
To switch a mod off, add .off to the end of its file name (SomeMod.dll.off).
For exceptions, such as the order of two mods, or a mod that you never want to play without, open
bin\mods\cnf-starter.ini. It explains itself.


WHEN SOMETHING DOESN'T WORK

Look at the last line of bin\mods\cnf-starter.log. This is a good one:

   RESULT ok | 2 of 2 DLLs | VISE active, 6 plugins | ViceHook ready, plugins: 5 loaded, ...

"RESULT PROBLEM" means: something is there, but it didn't start. The line goes on with what and
why. The starter also asks you before the game starts, because without a mod that your save needs,
things in that save can get lost.

   There is no new log     wevtapi.dll isn't next to cnf.exe, or your virus protection took it away,
                           or Windows doesn't let CNF write into its folder (Program Files)
   "left out: SomeMod.dll" the file has the name of a start file or looks like a library of another
                           mod. If it is a mod: write SomeMod.dll=on under [mods] in the ini
   The game ends or        switch all mods off, then on again one by one. ViceHook.log in bin\mods
   crashes                 and vise.log next to cnf.exe say more about their own plugins
   A mod runs, but does    if it was made for CNF, it may be confused by the starter's help: write
   nothing                 SomeMod.dll=off under [find_game], or find_game=0 to help no mod
   New textures or models  empty the texture cache in CNF's settings (System). If vise.log says
   don't show              "game folder not found", name that folder in the ini, as VISE_GAME_DIR
                           under [env]


WHAT IS KNOWN NOT TO WORK

   NativeFirstPerson 0.7.1    players say that it ends the game in CNF
   Valoria Weather 0.4.4      starts in CNF, but stays off
   ViceGarage, ViceGarageBoats and JF PC Native Controls
                              check places in the game that CNF has changed. cnf-loader has a
                              special way for them and this starter hasn't, so use cnf-loader
   truekeys                   comes as avrt.dll, the name of a start file. Rename it to truekeys.dll
                              before you put it into bin\mods. Nobody has tried it with this starter
   Mods for VISE that keep something in your save, such as a camp or a house
                              VISE 1.3.0 may look for CNF's save too early. Then vise.log says
                              "save blob not installed", and the mod forgets its things
   Mods that read keys through a keyboard hook of Windows
                              get none while CNF's window is in front
   Mods that ask Windows about the game's memory very often
                              can make the game stutter, because CNF keeps it in very big blocks
   Wheels, flight sticks and very old controllers in mods
                              Windows' old function for them can crash the game when a controller
                              is switched off. So most mods are told that there is none. If you
                              need one in a mod, write joystick=0 in cnf-starter.ini
   32-bit and .NET files, and changes to another launcher (LARP, VODKA, Tequila)
                              can't run in CNF


WHAT IT DOES

It works in the memory of cnf.exe only. It changes no file of CNF, of the game or of Windows, and
nothing in the registry. It starts no other program and never goes online. The only files that it
writes are cnf-starter.log and cnf-starter.previous.log in bin\mods.
CNF loads it because it has the name of a file of Windows that CNF needs. Everything that CNF asks
of that file is passed on to the real one.

Free software under the MIT license, see LICENSE. The source is in the folder starter of Orion's
repository, github.com/tunersix/orion-gta6-mod-master.
