#!/usr/bin/env python3
"""The build farm's state file: one JSON document the main agent reads and every agent updates.

    python3 farm_state.py init [--force]                 create the empty state (idempotent; --force resets)
    python3 farm_state.py list [section]                 print the whole state, or one section (games/devices/builds/fixes)
    python3 farm_state.py set-game <tid> <key=value...>  record a game (status, quark_fid, gamedump, assigned, ...)
    python3 farm_state.py set-device <serial> <k=v...>   record a device (model, status idle|busy|broken, current, keys, ...)
    python3 farm_state.py set-build <tid> <serial> <k=v...>  record one build (<tid>@<serial>: rc, log, pack, shaders, ...)
    python3 farm_state.py set-fix <tid> <key=value...>   record a fix (branch, worktree, pr, status, cr, ...)

The state lives at ~/.local/state/nx2a/farm/state.json; NX2A_FARM_STATE names the file, NX2A_FARM_DIR its folder
(point it at <checkout>/.farm to keep a farm's state beside the repo - that folder is gitignored, never commit it).
Values parse as JSON when they can ("90" -> 90, "null" -> null), else they stay strings. Every write is atomic
(temp file + rename) and stamps the record's "updated". One writer at a time: the main agent serializes the farm.
Exit codes: 0 done, 2 usage, 3 the state file is unreadable or corrupt.
"""
import argparse, json, os, sys, tempfile, time
from pathlib import Path

SECTIONS = ('games', 'devices', 'builds', 'fixes')


def state_path():
    if os.environ.get('NX2A_FARM_STATE'):
        return Path(os.environ['NX2A_FARM_STATE']).expanduser()
    if os.environ.get('NX2A_FARM_DIR'):
        return Path(os.environ['NX2A_FARM_DIR']).expanduser() / 'state.json'
    return Path.home() / '.local' / 'state' / 'nx2a' / 'farm' / 'state.json'


def load(path):
    try:
        st = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        sys.exit(f'farm_state: no state at {path} - run: farm_state.py init')
    except (OSError, ValueError) as e:
        print(f'farm_state: {path} is unreadable: {e}', file=sys.stderr)
        sys.exit(3)
    for s in SECTIONS:
        st.setdefault(s, {})
    return st


def save(path, st):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.state-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(st, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write('\n')
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def parse_pairs(pairs):
    out = {}
    for p in pairs:
        if '=' not in p:
            sys.exit(f'farm_state: not a key=value pair: {p!r}')
        k, v = p.split('=', 1)
        if not k:
            sys.exit(f'farm_state: empty key in {p!r}')
        try: out[k] = json.loads(v)
        except ValueError: out[k] = v
    return out


def set_record(st, section, key, pairs):
    rec = st[section].get(key) or {}
    rec.update(parse_pairs(pairs))
    rec['updated'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    st[section][key] = rec
    return rec


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('init', help='create the empty state'); p.add_argument('--force', action='store_true')
    p = sub.add_parser('list', help='print the state'); p.add_argument('section', nargs='?', choices=SECTIONS)
    for name, h in (('set-game', 'record a game'), ('set-device', 'record a device'),
                    ('set-build', 'record a build'), ('set-fix', 'record a fix')):
        p = sub.add_parser(name, help=h)
        p.add_argument('keys', nargs=2 if name == 'set-build' else 1,
                       metavar=('tid', 'serial') if name == 'set-build' else ('key',))
        p.add_argument('pairs', nargs='+', metavar='key=value')
    a = ap.parse_args(argv)
    path = state_path()
    if a.cmd == 'init':
        if path.exists() and not a.force:
            print(f'farm_state: {path} already there (kept; --force resets it)')
            return 0
        save(path, {s: {} for s in SECTIONS} | {'version': 1})
        print(f'farm_state: initialized {path}')
        return 0
    st = load(path)
    if a.cmd == 'list':
        out = st[a.section] if a.section else st
        print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    section = {'set-game': 'games', 'set-device': 'devices', 'set-build': 'builds', 'set-fix': 'fixes'}[a.cmd]
    key = '@'.join(a.keys) if a.cmd == 'set-build' else a.keys[0]
    rec = set_record(st, section, key, a.pairs)
    save(path, st)
    print(json.dumps({section: {key: rec}}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
