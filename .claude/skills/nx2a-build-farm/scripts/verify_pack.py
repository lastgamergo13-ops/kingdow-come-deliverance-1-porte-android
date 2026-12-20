#!/usr/bin/env python3
"""Verify one farm build's output on a phone: the data pack, the runtime, and the shader count from the build log.

    python3 verify_pack.py <serial> <tid> [--package com.nx.arm] [--log <device log>]

Checks (all read-only):
  pack      files/ports/<name>-data/nx2a-data.json parses and its title_id is <tid>
  runtime   files/runtimes/<tid>/libdmhost.so exists and is not empty (the hooks sit beside it)
  shaders   the last "N of M shaders" line of the build log (default files/tmp/farm/build-<tid>.log,
            run_build.py's convention) - the count the rewrite produced, as evidence the shader stage ran

Prints one JSON document. Exit codes: 0 the pack and the runtime check out, 1 something is missing or the
title does not match, 2 usage, 4 the device is unreachable.
"""
import argparse, json, re, shutil, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
TID_RX = re.compile(r'^[0-9A-Fa-f]{16}$')
SHADERS_RX = re.compile(r'([\d,]+)\s+of\s+([\d,]+)\s+shaders|progress: .+?: (\d+)/(\d+) shaders')


def find_adb():
    for c in (REPO / 'tools/platform-tools/adb', Path.home() / 'Library/Android/sdk/platform-tools/adb'):
        if c.is_file(): return str(c)
    w = shutil.which('adb')
    if w: return w
    sys.exit('verify_pack: no adb (looked in tools/platform-tools, ~/Library/Android/sdk/platform-tools, PATH)')


class Dev:
    def __init__(self, serial, package):
        self.pkg = package
        self.F = f'/data/user/0/{package}/files'
        self.adb = [find_adb(), '-s', serial]

    def shell(self, cmd, timeout=30):
        r = subprocess.run(self.adb + ['shell', cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()

    def run_as(self, cmd, timeout=30):
        return self.shell(f'run-as {self.pkg} sh -c "{cmd}"', timeout)


def find_pack(dev, tid):
    rc, out = dev.run_as(f'ls {dev.F}/ports 2>/dev/null')
    if rc != 0: return None, f'no {dev.F}/ports'
    for name in sorted(out.split()):
        if not name.endswith('-data'): continue
        rc, raw = dev.run_as(f'cat {dev.F}/ports/{name}/nx2a-data.json 2>/dev/null')
        if rc != 0 or not raw: continue
        try: man = json.loads(raw)
        except ValueError: continue
        if str(man.get('title_id', '')).upper() == tid:
            return {'dir': f'{dev.F}/ports/{name}', 'manifest': man}, None
    return None, f'no pack with title_id {tid} in {dev.F}/ports'


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('serial')
    ap.add_argument('tid', help='the game title ID (16 hex digits)')
    ap.add_argument('--package', default='com.nx.arm')
    ap.add_argument('--log', help='the build log on the device (default: files/tmp/farm/build-<tid>.log)')
    a = ap.parse_args(argv)
    if not TID_RX.match(a.tid):
        print(f'verify_pack: not a title ID: {a.tid}', file=sys.stderr)
        return 2
    tid = a.tid.upper()
    dev = Dev(a.serial, a.package)
    try:
        rc, _ = dev.shell('true')
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f'verify_pack: {a.serial} unreachable: {e}', file=sys.stderr)
        return 4
    if rc != 0:
        print(f'verify_pack: {a.serial} unreachable (adb rc {rc})', file=sys.stderr)
        return 4
    rc, _ = dev.run_as('id')
    if rc != 0:
        print(f'verify_pack: run-as {a.package} refused on {a.serial}', file=sys.stderr)
        return 4
    out = {'serial': a.serial, 'tid': tid, 'ok': False}
    pack, why = find_pack(dev, tid)
    out['pack'] = pack
    rc, ls = dev.run_as(f'ls -l {dev.F}/runtimes/{tid}/libdmhost.so 2>/dev/null')
    size = None
    if rc == 0 and ls:
        cols = ls.split()
        if len(cols) >= 5 and cols[4].isdigit(): size = int(cols[4])
    rc, hooks = dev.run_as(f'ls {dev.F}/runtimes/{tid} 2>/dev/null')
    out['runtime'] = {'libdmhost_bytes': size, 'files': sorted(hooks.split()) if rc == 0 and hooks else []}
    log = a.log or f'{dev.F}/tmp/farm/build-{tid}.log'
    rc, raw = dev.run_as(f'grep " shaders" {log} 2>/dev/null | tail -n 5')
    shaders = None
    if rc == 0 and raw:
        for line in reversed(raw.splitlines()):
            m = SHADERS_RX.search(line)
            if m:
                done, total = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
                shaders = {'done': done, 'total': total, 'line': line.strip()[:180]}
                break
    out['shaders'] = shaders
    problems = []
    if not pack: problems.append(why)
    if not size: problems.append(f'no libdmhost.so in {dev.F}/runtimes/{tid}')
    out['problems'] = problems
    out['ok'] = not problems
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
