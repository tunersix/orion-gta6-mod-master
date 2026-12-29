"""Turns Vodka's LARP_DS_SDL on or off in Americas Launcher's launch options (runners.vodka.env).
on  = Vodka reads the DualSense through SDL, so VISE, the skate mod and the web shooters see it.
off = back to Vodka's own HID reader (its adaptive triggers, light bar and pad-speaker haptics)."""
import json, os, shutil, sys, time
p = os.path.expandvars(r"%LOCALAPPDATA%\AmericasLauncher\launch-options.json")
on = len(sys.argv) > 1 and sys.argv[1] == "on"
d = json.load(open(p, encoding="utf-8"))
state = os.path.join(os.path.abspath(os.environ.get("ORION_HOME") or os.path.dirname(os.path.abspath(__file__))), "state")
os.makedirs(state, exist_ok=True)
shutil.copy2(p, os.path.join(state, "launch-options-before-ds-sdl-%s.json" % time.strftime("%Y%m%d-%H%M%S")))
env = d.setdefault("runners", {}).setdefault("vodka", {}).setdefault("env", {})
if on:
    env["LARP_DS_SDL"] = "1"
else:
    env.pop("LARP_DS_SDL", None)
tmp = p + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(d, f, indent=2)
os.replace(tmp, p)
print("LARP_DS_SDL is now", "ON" if on else "OFF", "in", p)
print("Vodka env:", json.dumps(env))
