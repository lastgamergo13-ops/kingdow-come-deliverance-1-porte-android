#!/usr/bin/env python3
"""Hot-overlay changed source files into a phone's tool tree - the farm's fix loop, without an APK reinstall.

    python3 push_overlay.py <serial> <overlay-manifest> [--package com.nx.arm] [--json]

The manifest is JSON: {"files": [{"src": "<local file>", "dst": "<path under files/tool/>", "sha256": "<optional pin>"}]}
("src" resolves against the manifest's folder; "dst" is where the file lands in the phone's tool tree, e.g.
"nxnative/dm/android/perf_android.c"). The host is compiled on the phone from that tree, so a source fix only has
to land there - reinstalling the APK would wipe the work area and the unpack cache and is never done.

Per file: local sha256 (checked against the manifest's pin when given), adb push to /data/local/tmp/farm_overlay/,
chmod 0644, run-as cp into files/tool/<dst> (the staging detour: a Redmi's run-as cannot read /sdcard but reads
/data/local/tmp fine; a Huawei reads /sdcard directly - /data/local/tmp works on both), then sha256sum on the
landed file must equal the local one. Anything else is a failed overlay.

Exit codes: 0 every file landed and verified, 1 a file failed to land or verify, 2 the manifest is broken
(unreadable, a src missing, a pinned sha256 that does not match the local file), 4 the device is unreachable.
"""
import argparse, hashlib, json, shutil, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
STAGING = '/data/local/tmp/farm_overlay'


def find_adb():
    for c in (REPO / 'tools/platform-tools/adb', Path.home() / 'Library/Android/sdk/platform-tools/adb'):
        if c.is_file(): return str(c)
    w = shutil.which('adb')
    if w: return w
    sys.exit('push_overlay: no adb (looked in tools/platform-tools, ~/Library/Android/sdk/platform-tools, PATH)')


class Dev:
    def __init__(self, serial, package):
        self.adb = [find_adb(), '-s', serial]
        self.pkg = package

    def shell(self, cmd, timeout=60):
        r = subprocess.run(self.adb + ['shell', cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()

    def run_as(self, cmd, timeout=60):
        return self.shell(f'run-as {self.pkg} sh -c "{cmd}"', timeout)

    def push(self, src, dst):
        r = subprocess.run(self.adb + ['push', str(src), dst], capture_output=True, text=True, timeout=600)
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def land(dev, entry, base):
    src = (base / entry['src']).resolve() if not Path(entry['src']).is_absolute() else Path(entry['src'])
    dst = entry['dst']
    if dst.startswith('/') or '..' in Path(dst).parts:
        return {'dst': dst, 'ok': False, 'error': 'dst must stay inside the tool tree (relative, no ..)'}
    if not src.is_file():
        return {'dst': dst, 'ok': False, 'error': f'no local file: {src}'}
    want = sha256(src)
    if entry.get('sha256') and entry['sha256'] != want:
        return {'dst': dst, 'ok': False, 'error': f'the manifest pins sha256 {entry["sha256"][:12]} but {src.name} is {want[:12]}'}
    stage = f'{STAGING}/{want[:12]}-{src.name}'
    rc, out = dev.push(src, stage)
    if rc != 0: return {'dst': dst, 'ok': False, 'error': f'adb push: {out}'}
    dev.shell(f'chmod 0644 {stage}')
    ddir = str(Path(dst).parent)
    if ddir != '.':
        rc, out = dev.run_as(f'mkdir -p files/tool/{ddir}')
        if rc != 0: return {'dst': dst, 'ok': False, 'error': f'mkdir: {out}'}
    rc, out = dev.run_as(f'cp {stage} files/tool/{dst}')
    if rc != 0: return {'dst': dst, 'ok': False, 'error': f'run-as cp: {out}'}
    rc, out = dev.run_as(f'sha256sum files/tool/{dst} 2>/dev/null || toybox sha256sum files/tool/{dst}')
    # VERIFY: sha256sum is toybox's on the farm's phones; without it the landed file cannot be hashed here
    got = out.split()[0] if rc == 0 and out.split() else None
    dev.shell(f'rm -f {stage}')
    if got != want:
        return {'dst': dst, 'ok': False, 'error': f'sha256 after cp: {got or "unreadable"}, wanted {want}', 'sha256': want}
    return {'dst': dst, 'ok': True, 'sha256': want, 'bytes': src.stat().st_size}


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('serial')
    ap.add_argument('manifest', help='the overlay manifest JSON ({"files": [{src, dst, sha256?}]})')
    ap.add_argument('--package', default='com.nx.arm')
    ap.add_argument('--json', action='store_true', help='the summary as one JSON document')
    a = ap.parse_args(argv)
    try:
        man = json.loads(Path(a.manifest).read_text(encoding='utf-8'))
        files = man['files']
        assert isinstance(files, list) and all('src' in f and 'dst' in f for f in files)
    except (OSError, ValueError, KeyError, AssertionError) as e:
        print(f'push_overlay: bad manifest {a.manifest}: {e}', file=sys.stderr)
        return 2
    dev = Dev(a.serial, a.package)
    try:
        rc, _ = dev.shell('true')
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f'push_overlay: {a.serial} unreachable: {e}', file=sys.stderr)
        return 4
    if rc != 0:
        print(f'push_overlay: {a.serial} unreachable (adb rc {rc})', file=sys.stderr)
        return 4
    rc, _ = dev.run_as('id')
    if rc != 0:
        print(f'push_overlay: run-as {a.package} refused on {a.serial}', file=sys.stderr)
        return 4
    dev.shell(f'mkdir -p {STAGING}')
    base = Path(a.manifest).resolve().parent
    rows = [land(dev, f, base) for f in files]
    dev.shell(f'rmdir {STAGING} 2>/dev/null')
    bad = [r for r in rows if not r['ok']]
    if a.json:
        print(json.dumps({'serial': a.serial, 'files': rows, 'ok': not bad}, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f'{"ok " if r["ok"] else "RED"} {r["dst"]}' + (f'  {r["bytes"]} B  sha256 {r["sha256"][:12]}' if r['ok'] else f'  {r["error"]}'))
        print(f'{len(rows) - len(bad)}/{len(rows)} file(s) overlaid on {a.serial}' + ('' if not bad else ' - FAILED'))
    return 0 if not bad else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
