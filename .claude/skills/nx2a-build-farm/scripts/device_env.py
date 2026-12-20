#!/usr/bin/env python3
"""Probe one phone of the build farm and print its capabilities as one JSON document.

    python3 device_env.py <serial> [--package com.nx.arm] [--manifest overlay.json]

Probes (all read-only, nothing on the device changes):
  model / android / sdk / abi     getprop
  build_class                     derived from sdk: "full" (API >= 29, builds every game) or "nvn_only"
                                  (API <= 28: builds only games with no host-run stage - the TLS_SLOT_APP
                                  contract, references/device-ops.md); null when the sdk is unknown
  installed                       pm path <package>
  run_as                          run-as <package> id works
  keys                            /sdcard/Download/prod.keys readable by shell and by run-as, and the app's
                                  private copy files/import/prod.keys (a Redmi's run-as cannot read /sdcard,
                                  so the farm keys it from the private copy) - existence only, never the content
  disk                            df /data free bytes (the porter's extract check stops a build that cannot fit)
  tool_tree                       files/tool (porter, nxnative build.py), the rootfs python and its loader
  farm_dir                        files/tmp/farm: a build's pid/rc files when one is running
  overlay                         with --manifest: every file of the overlay already in the tool tree, by sha256
                                  ("the fix is in place"), so a rerun never pushes what the phone already has

adb resolves as the farm does: <checkout>/tools/platform-tools/adb, then
~/Library/Android/sdk/platform-tools/adb, then PATH. Exit codes: 0 the probe ran (read the JSON for the
answers), 2 usage, 4 the device is unreachable or adb failed.
"""
import argparse, hashlib, json, shutil, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]   # .claude/skills/nx2a-build-farm/scripts/ -> the checkout
F = 'files'                                   # paths below are relative to /data/user/0/<package>/files


def find_adb():
    for c in (REPO / 'tools/platform-tools/adb', Path.home() / 'Library/Android/sdk/platform-tools/adb'):
        if c.is_file(): return str(c)
    w = shutil.which('adb')
    if w: return w
    sys.exit('device_env: no adb (looked in tools/platform-tools, ~/Library/Android/sdk/platform-tools, PATH)')


class Dev:
    def __init__(self, serial, package):
        self.adb = [find_adb(), '-s', serial]
        self.pkg = package

    def shell(self, cmd, timeout=20):
        """One device shell command -> (rc, stdout+stderr)."""
        r = subprocess.run(self.adb + ['shell', cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()

    def run_as(self, cmd, timeout=20):
        """One command as the app's uid. The whole run-as call is one shell word so its quotes survive adb."""
        return self.shell(f'run-as {self.pkg} sh -c "{cmd}"', timeout)


def probe(dev, serial):
    out = {'serial': serial, 'package': dev.pkg}
    for key, prop in (('model', 'ro.product.model'), ('android', 'ro.build.version.release'),
                      ('sdk', 'ro.build.version.sdk'), ('abi', 'ro.product.cpu.abi')):
        _, out[key] = dev.shell(f'getprop {prop}')
        if key == 'sdk':
            try: out[key] = int(out[key])
            except ValueError: pass
    # the farm's dispatch classes (references/device-ops.md): full builds every game; nvn_only (API <= 28)
    # builds only games with no host-run stage, because running a dmhost tool host dies on the TLS_SLOT_APP
    # errno slot of bionic P and earlier
    sdk = out['sdk']
    out['build_class'] = ('full' if sdk >= 29 else 'nvn_only') if isinstance(sdk, int) else None
    rc, pm = dev.shell(f'pm path {dev.pkg}')
    out['installed'] = rc == 0 and pm.startswith('package:')
    rc, _ = dev.run_as('id')
    out['run_as'] = rc == 0
    keys = {'sdcard_shell': False, 'sdcard_run_as': False, 'private_copy': False, 'chosen': None}
    if out['installed'] and out['run_as']:
        rc, _ = dev.shell('ls /sdcard/Download/prod.keys')
        keys['sdcard_shell'] = rc == 0
        rc, _ = dev.run_as('test -r /sdcard/Download/prod.keys')
        keys['sdcard_run_as'] = rc == 0
        rc, _ = dev.run_as(f'test -r {F}/import/prod.keys')
        keys['private_copy'] = rc == 0
        keys['chosen'] = 'sdcard' if keys['sdcard_run_as'] else 'private' if keys['private_copy'] else None
    out['keys'] = keys
    rc, df = dev.shell('df -k /data')
    free = None
    for line in df.splitlines():
        cols = line.split()
        if len(cols) >= 6 and cols[-1] == '/data':
            try: free = int(cols[-3]) * 1024
            except ValueError: pass
    out['disk'] = {'data_free_bytes': free, 'data_free_gb': round(free / 2**30, 1) if free is not None else None}
    tree = {}
    if out['run_as']:
        for name, rel in (('porter', 'tool/porter/phone_cli.py'), ('build_py', 'tool/nxnative/dm/android/build.py'),
                          ('python', 'rootfs/usr/bin/python3.13'),
                          ('loader', 'rootfs/usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1')):
            rc, _ = dev.run_as(f'test -f {F}/{rel}')
            tree[name] = rc == 0
        rc, farm = dev.run_as(f'ls {F}/tmp/farm 2>/dev/null')
        tree['farm_dir'] = sorted(farm.split()) if rc == 0 and farm else []
    tree['ok'] = all(tree.get(k) for k in ('porter', 'build_py', 'python', 'loader'))
    out['tool_tree'] = tree
    return out


def check_overlay(dev, manifest_path):
    man = json.loads(Path(manifest_path).read_text(encoding='utf-8'))
    rows = []
    for f in man.get('files', []):
        dst = f'{F}/tool/{f["dst"]}'
        want = f.get('sha256')
        if not want and f.get('src'):
            src = Path(manifest_path).parent / f['src']
            want = hashlib.sha256(src.read_bytes()).hexdigest() if src.is_file() else None
        rc, out = dev.run_as(f'sha256sum {dst} 2>/dev/null || toybox sha256sum {dst}')
        # VERIFY: sha256sum is toybox's on the farm's phones; a phone without it reports match=None
        got = out.split()[0] if rc == 0 and out.split() else None
        rows.append({'dst': f['dst'], 'present': got is not None,
                     'match': (got == want) if (got and want) else None})
    return rows


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('serial')
    ap.add_argument('--package', default='com.nx.arm')
    ap.add_argument('--manifest', help='an overlay manifest: also report whether each fix file is already in the tool tree')
    a = ap.parse_args(argv)
    dev = Dev(a.serial, a.package)
    try:
        rc, _ = dev.shell('true')
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f'device_env: {a.serial} unreachable: {e}', file=sys.stderr)
        return 4
    if rc != 0:
        print(f'device_env: {a.serial} unreachable (adb rc {rc})', file=sys.stderr)
        return 4
    out = probe(dev, a.serial)
    if a.manifest:
        out['overlay'] = check_overlay(dev, a.manifest)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
