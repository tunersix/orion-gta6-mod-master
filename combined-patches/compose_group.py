"""Combined car patches, step 2: put the base mod's patches (Real Car Logos, as installed) and the add-on cars' patches
(built ON the base by the composer's s21build --base) into one set carswap.dll can serve.

carswap.dll leaves out a whole patch file when one of its parts' old bytes overlaps a part of an earlier file of the
same archive. So every group of files that overlap (through any chain of parts) becomes ONE file, the base's parts
first (in the loader's order) and the cars' after them, so the cars' parts win where both apply (they were built on
the base's bytes). A base part that a car part at the same offset covers whole (a nested archive's header the cars'
header replaces) is left out. Files that overlap nothing are copied as they are.

Limits of carswap.dll 1.9 (from its code): 8192 parts, 128 files, under 2 GB a file.

Usage: python -I compose_group.py <base dir> <cars dir> <out dir>
Writes <out>\\*.carpatch and <out>\\compose.json (what replaces what, with sha256 of every file). Read-only on both
inputs; the out dir must not exist yet."""
import hashlib, json, os, shutil, struct, sys, time

MAX_PARTS, MAX_FILES, MAX_SIZE = 8192, 128, 0x7FFFFFDF


def parts(path):
    out = []
    with open(path, 'rb') as f:
        h = f.read(32)
        assert h[:8] == b'CARPATCH', path
        ver, flags, count = struct.unpack_from('<III', h, 8)
        arch = struct.unpack_from('<Q', h, 24)[0]
        at = 32
        for _ in range(count):
            f.seek(at)
            off, old, new, n = struct.unpack('<QQQI', f.read(28))
            hdr_at = at
            at += 32 + 8 * n + old + new
            out.append({'off': off, 'old': old, 'new': new, 'n': n, 'at': hdr_at, 'len': at - hdr_at})
        assert at == os.path.getsize(path), path
    return {'path': path, 'name': os.path.basename(path), 'arch': arch, 'flags': flags, 'parts': out}


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(16 << 20), b''):
            h.update(b)
    return h.hexdigest()


def load(d):
    names = sorted((n for n in os.listdir(d) if n.lower().endswith('.carpatch')), key=str.upper)
    return [parts(os.path.join(d, n)) for n in names]


def overlap(a, b):
    if a['arch'] != b['arch']:
        return False
    return any(p['off'] < q['off'] + q['old'] and q['off'] < p['off'] + p['old'] for p in a['parts'] for q in b['parts'])


def main():
    base_dir, cars_dir, out = sys.argv[1:4]
    if os.path.exists(out):
        sys.exit('out dir exists: ' + out)
    base, cars = load(base_dir), load(cars_dir)
    # base patches the loader leaves unused (their old bytes aren't the game's; the composer checked): they still
    # count for the loader's overlap check, so one that overlaps the cars would get the composed file refused.
    # It does nothing in the game today, so it is taken out (kept in the store) instead of merged.
    note = os.path.join(cars_dir, 'base-usable.json')
    unusable = {u['file']: u['why'] for u in json.load(open(note, encoding='utf-8'))['unusable']} if os.path.isfile(note) else {}
    dead = []
    for f in [f for f in base if f['name'] in unusable]:
        base.remove(f)
        if any(overlap(f, c) for c in cars):
            dead.append({'file': f['name'], 'sha256': sha(f['path']), 'why': 'unused by the loader already: ' + unusable[f['name']]})
    nodes = [('base', f) for f in base] + [('cars', f) for f in cars]
    parent = list(range(len(nodes)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            if overlap(nodes[i][1], nodes[j][1]):
                parent[root(i)] = root(j)
    groups = {}
    for i in range(len(nodes)):
        groups.setdefault(root(i), []).append(i)
    os.makedirs(out)
    plan = {'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'base_dir': base_dir, 'cars_dir': cars_dir,
            'replaces': list(dead), 'adds': [], 'groups': [], 'dropped_base_parts': [], 'unusable_base': unusable}
    total_parts = 0
    for g in sorted(groups.values(), key=lambda v: min(v)):
        members = [nodes[i] for i in g]
        has_base = any(k == 'base' for k, _ in members)
        has_cars = any(k == 'cars' for k, _ in members)
        if not has_cars:
            total_parts += sum(len(f['parts']) for _, f in members)
            continue                       # the base's own file, untouched: it stays where it is
        if len(members) == 1:
            k, f = members[0]
            dst = os.path.join(out, f['name'])
            shutil.copyfile(f['path'], dst)
            plan['adds'].append({'file': f['name'], 'sha256': sha(dst), 'from': f['path']})
            total_parts += len(f['parts'])
            continue
        arch = members[0][1]['arch']
        bfiles = [f for k, f in members if k == 'base']
        cfiles = [f for k, f in members if k == 'cars']
        cparts = [p for f in cfiles for p in f['parts']]
        keep = []
        for f in bfiles:
            for p in f['parts']:
                if any(q['off'] == p['off'] and q['new'] >= p['new'] for q in cparts):
                    plan['dropped_base_parts'].append({'file': f['name'], 'off': p['off'], 'old': p['old'], 'new': p['new']})
                    continue
                keep.append((f, p))
        keep += [(f, p) for f in cfiles for p in f['parts']]
        name = 'compose_%d_%s.carpatch' % (len(plan['groups']), '+'.join(os.path.splitext(f['name'])[0] for f in cfiles))
        dst = os.path.join(out, name)
        flags = 0
        for _, f in members:
            flags |= f['flags']
        with open(dst, 'wb') as w:
            w.write(b'CARPATCH' + struct.pack('<IIII', 2, flags, len(keep), 0) + struct.pack('<Q', arch))
            for f, p in keep:
                with open(f['path'], 'rb') as r:
                    r.seek(p['at'])
                    left = p['len']
                    while left:
                        b = r.read(min(left, 16 << 20))
                        w.write(b)
                        left -= len(b)
        size = os.path.getsize(dst)
        if size > MAX_SIZE:
            sys.exit('%s: %d bytes, over the loader\'s 2 GB' % (name, size))
        total_parts += len(keep)
        plan['replaces'] += [{'file': f['name'], 'sha256': sha(f['path'])} for f in bfiles]
        plan['groups'].append({'file': name, 'archive_size': arch, 'base': [f['name'] for f in bfiles],
                               'cars': [f['name'] for f in cfiles], 'parts': len(keep)})
        plan['adds'].append({'file': name, 'sha256': sha(dst), 'from': 'composed'})
    nfiles = len(base) + len(unusable) - len(plan['replaces']) + len(plan['adds'])
    plan['loader'] = {'files': nfiles, 'parts': total_parts, 'max_files': MAX_FILES, 'max_parts': MAX_PARTS}
    if nfiles > MAX_FILES or total_parts > MAX_PARTS:
        sys.exit('over the loader\'s limits: %s' % plan['loader'])
    json.dump(plan, open(os.path.join(out, 'compose.json'), 'w', encoding='utf-8'), indent=1)
    print(json.dumps({k: plan[k] for k in ('groups', 'dropped_base_parts', 'loader')}, indent=1))
    print('replaces', [r['file'] for r in plan['replaces']])
    print('adds', [a['file'] for a in plan['adds']])


main()
