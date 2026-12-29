"""Combined car patches, all steps: build the add-on cars' patches alone and on top of the installed base patches
(Real Car Logos' carswap folder), group them into one carswap set, and run the offline gate. Writes only under
<work> and <out>; reads the game, the cars' folder and the carswap folder.

Every heavy step runs through memcap.py (6 GB RAM cap, below normal priority).
Needs s21build.exe built from s21's CarLoader source with s21build-base.patch: see README.md here.

usage: py -3 compose_run.py --cars 205evo2,deltas4,golfgti --mods <folder with <car>\\s21car.json> --out <new dir>
       [--carswap <vodka\\mods\\carswap>] [--game <game folder>] [--work <dir>]
Exit 0 = PASS (the set in <out> may be installed); 2 = the gate failed; 1 = a step failed."""
import argparse, hashlib, json, os, shutil, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import gta6tools as T  # noqa: E402
PATHS = T.load_tracked()['paths']
MEMCAP = os.path.join(HERE, 'memcap.py')
COMPOSER = os.path.join(T.DATA, 'tools', 's21build.exe')


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(16 << 20), b''):
            h.update(b)
    return h.hexdigest()


def capped(args, log):
    cmd = [sys.executable, '-I', MEMCAP, '--cap-gb', '6', '--'] + args
    log.write('$ %s\n' % ' '.join(cmd)); log.flush()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=os.path.dirname(COMPOSER))
    log.write(p.stdout); log.flush()
    return p.returncode, p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cars', required=True)
    ap.add_argument('--mods', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--carswap', default=T.in_folder(PATHS, 'larp_mods', 'carswap'))
    ap.add_argument('--game', default=PATHS.get('game') or '')
    ap.add_argument('--work', default=os.path.join(T.DATA, 'state', 'combined-patches', 'run-' + time.strftime('%Y%m%d-%H%M%S')))
    a = ap.parse_args()
    if not os.path.isfile(COMPOSER):
        sys.exit('s21build.exe is missing: build it (README.md here) and put it in ' + os.path.dirname(COMPOSER))
    if os.path.exists(a.out):
        sys.exit('out exists: ' + a.out)
    os.makedirs(a.work, exist_ok=True)
    log = open(os.path.join(a.work, 'compose_run.log'), 'a', encoding='utf-8')
    alone, onbase = os.path.join(a.work, 's21-alone'), os.path.join(a.work, 's21-on-base')
    for d in (alone, onbase):
        if os.path.exists(d):
            shutil.rmtree(d)
    rc, _ = capped([COMPOSER, '--force', '--cars', a.cars, '--out', alone, a.mods, a.game], log)
    if rc:
        print('the cars alone did not build (see %s)' % log.name); return 1
    rc, _ = capped([COMPOSER, '--force', '--base', a.carswap, '--cars', a.cars, '--out', onbase, a.mods, a.game], log)
    if rc:
        print('the cars on the base did not build (see %s)' % log.name); return 1
    rc, out = capped([sys.executable, '-I', os.path.join(HERE, 'compose_group.py'), a.carswap, onbase, a.out], log)
    if rc:
        print('grouping failed:\n' + out); return 1
    plan = json.load(open(os.path.join(a.out, 'compose.json'), encoding='utf-8'))
    live = sorted(os.path.join(a.carswap, n) for n in os.listdir(a.carswap) if n.lower().endswith('.carpatch'))
    rep = {r['file'] for r in plan['replaces']}
    sets = {'L': live,
            'C': [p for p in live if os.path.basename(p) not in rep] + [os.path.join(a.out, x['file']) for x in plan['adds']],
            'S': sorted(os.path.join(alone, n) for n in os.listdir(alone) if n.endswith('.carpatch'))}
    for k, v in sets.items():
        open(os.path.join(a.work, 'set-%s.txt' % k), 'w', encoding='utf-8').write('\n'.join(v) + '\n')
    report = os.path.join(a.out, 'verify.json')
    rc, out = capped([COMPOSER, '--verify', a.game] + [os.path.join(a.work, 'set-%s.txt' % k) for k in 'LCS'] + [report], log)
    print(out.strip())
    # what the set was built on: Orion refuses to put it in when any of these changed since (a Logos reinstall, an
    # in-place game file edit), since the loader would then leave the composed files unused or serve stale bytes
    plan['base_snapshot'] = {os.path.basename(p): sha(p) for p in live}
    sizes = set()
    for x in plan['adds'] + [{'file': r['file'], 'dir': a.carswap} for r in plan['replaces']]:
        with open(os.path.join(x.get('dir', a.out), x['file']), 'rb') as f:
            sizes.add(struct.unpack_from('<Q', f.read(32), 24)[0])
    plan['game_files'] = {}
    for d, _, names in os.walk(a.game):
        for n in names:
            q = os.path.join(d, n)
            st = os.stat(q)
            if st.st_size in sizes:
                plan['game_files'][os.path.relpath(q, a.game)] = [st.st_size, st.st_mtime_ns]
    plan['verify'] = {'pass': rc == 0, 'report': 'verify.json', 'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'cars': a.cars.split(','),
                      'carswap': a.carswap, 'work': a.work}
    json.dump(plan, open(os.path.join(a.out, 'compose.json'), 'w', encoding='utf-8'), indent=1)
    return 0 if rc == 0 else 2


sys.exit(main())
