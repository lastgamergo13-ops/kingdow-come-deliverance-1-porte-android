#!/usr/bin/env python3
"""Run one farm build on one phone: nohup the porter in the app's guest environment, poll the rc file, cap the time.

    python3 run_build.py <serial> <tid> <dump...> [--timeout 90] [--package com.nx.arm] [--poll 30] [--json]

<dump...> are DEVICE-side paths the quark flow already staged (a game folder, or dump files of one folder - the
porter scans the folder of the file it is given, so the base NSP's path is enough). The build is the app-mode
porter, the same line the app itself runs (PortRunner.kt): python -m porter.phone_cli port <dump> -k <keys>
--progress lines --app --language system.

The launch is devtools/device_cli.py's pattern: the command is written as a script into the app's own temp folder
(adb shell's nested quoting breaks easily) and run with run-as. The guest environment below is the app's guestEnv()
(Env.kt) as device_cli.py carries it. Three traps the script's shape answers:
  - the rootfs's own nohup/sh binaries carry a stale INTERP (the fexdroid loader), so the guest program is invoked
    through the rootfs's loader explicitly and nohup is the system's /system/bin/nohup;
  - adb shell waits for the pipes, so the background subshell's fds all point at the log and /dev/null;
  - the end of the build is a file (build-<tid>.rc), not the process: the poller reads it and the pid's liveness.

Conventions (verify_pack.py and device-ops.md share them): log files/tmp/farm/build-<tid>.log, rc .rc, pid .pid.
The keys resolve as the farm does: /sdcard/Download/prod.keys when the app's uid can read it, else the app's
private copy files/import/prod.keys (a Redmi's run-as cannot read /sdcard). The content is never printed.

Exit codes: 0 the build ended rc 0, 1 the build failed (the log tail is printed), 2 usage, 3 the 90-minute cap
killed it, 4 the device/adb/run-as failed, 5 another build is already running on this phone.
"""
import argparse, json, re, shlex, shutil, subprocess, sys, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
TID_RX = re.compile(r'^[0-9A-Fa-f]{16}$')
SHADERS_RX = re.compile(r'([\d,]+)\s+of\s+([\d,]+)\s+shaders|progress: .+?: (\d+)/(\d+) shaders')


def find_adb():
    for c in (REPO / 'tools/platform-tools/adb', Path.home() / 'Library/Android/sdk/platform-tools/adb'):
        if c.is_file(): return str(c)
    w = shutil.which('adb')
    if w: return w
    sys.exit('run_build: no adb (looked in tools/platform-tools, ~/Library/Android/sdk/platform-tools, PATH)')


class Dev:
    def __init__(self, serial, package):
        self.pkg = package
        self.F = f'/data/user/0/{package}/files'
        self.T = f'{self.F}/tool'
        self.R = f'{self.F}/rootfs'
        self.LOADER = f'{self.R}/usr/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1'
        self.PYTHON = f'{self.R}/usr/bin/python3.13'
        self.adb = [find_adb(), '-s', serial]

    def shell(self, cmd, timeout=30):
        r = subprocess.run(self.adb + ['shell', cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()

    def run_as(self, cmd, timeout=30):
        return self.shell(f'run-as {self.pkg} sh -c "{cmd}"', timeout)

    def write_script(self, path, text):
        """device_cli.py's pattern: the script goes in over stdin, so no quoting ever nests."""
        r = subprocess.run(self.adb + ['shell', f'run-as {self.pkg} sh -c "cat > {path}"'],
                           input=text, capture_output=True, text=True, timeout=30)
        return r.returncode, ((r.stdout or '') + (r.stderr or '')).strip()


def guest_env(dev):
    """The app's guestEnv() (Env.kt) as devtools/device_cli.py carries it - the verified headless form.
    NX2A_PLAYER_API_REVISION is deliberately not set: the app sets it, and setting it by hand makes the porter refuse to work."""
    T, R, F = dev.T, dev.R, dev.F
    return {
        'PATH': f'{T}/toolchain/clang/bin:{T}/toolchain/bin:{R}/usr/bin',
        'HOME': f'{F}/home',
        'TMPDIR': f'{F}/tmp',
        'PYTHONHOME': f'{R}/usr',
        'PYTHONPATH': f'{T}/pylibs',
        # the toolchain's own libraries first (the pipeline needs the toolchain's libshaderc, which glslc needs)
        'LD_LIBRARY_PATH': f'{T}/toolchain/lib:{R}/usr/lib/aarch64-linux-gnu:{R}/usr/lib',
        'SSL_CERT_FILE': f'{R}/etc/ssl/certs/ca-certificates.crt',
        'NX2A_HOME': f'{F}/nx2a',
        'NX2A_NDK': f'{T}/toolchain/ndk',
        'NX2A_REPO': T,
        'NX2A_CONFIGS': f'{F}/configs',
        'NX2A_TOOLCHAIN': f'{T}/toolchain',
        'DOTNET_ROOT': f'{T}/toolchain/dotnet',
        'NX2A_NX_EXTRACT': f'{T}/tools/nx_extract',
        'NX2A_WORK': f'{F}/work',
        'NX2A_RUNTIMES': f'{F}/runtimes',
        'PYTHONUNBUFFERED': '1',
        'PYTHONIOENCODING': 'utf-8',
        'DOTNET_SYSTEM_GLOBALIZATION_INVARIANT': '1',
        'DOTNET_EnableWriteXorExecute': '0',
        'DOTNET_CLI_TELEMETRY_OPTOUT': '1',
        'DOTNET_SKIP_FIRST_TIME_EXPERIENCE': '1',
        'NUGET_PACKAGES': f'{F}/nx2a/nuget',
    }


def pick_keys(dev):
    """The keys the app's uid can read: the shared /sdcard copy, else the app's private one. Never the content."""
    rc, _ = dev.run_as('test -r /sdcard/Download/prod.keys')
    if rc == 0: return '/sdcard/Download/prod.keys'
    rc, _ = dev.run_as(f'test -r {dev.F}/import/prod.keys')
    if rc == 0: return f'{dev.F}/import/prod.keys'
    return None


def build_script(dev, tid, dump, keys):
    log = f'{dev.F}/tmp/farm/build-{tid}.log'
    rc = f'{dev.F}/tmp/farm/build-{tid}.rc'
    pid = f'{dev.F}/tmp/farm/build-{tid}.pid'
    lines = ['#!/bin/sh', f'mkdir -p {dev.F}/tmp/farm', f'cd {dev.T}']
    for k, v in guest_env(dev).items():
        lines.append(f'export {k}={shlex.quote(v)}')
    lines.append(f'rm -f {rc} {pid}')
    lines.append(f': > {log}')
    cmd = (f'/system/bin/nohup {dev.LOADER} {dev.PYTHON} -m porter.phone_cli port {shlex.quote(dump)} '
           f'-k {shlex.quote(keys)} --progress lines --app --language system')
    # the subshell's fds all point away from adb's pipes, or the shell call would hang for the whole build
    lines.append(f'( {cmd}; echo $? > {rc} ) </dev/null >>{log} 2>&1 &')
    lines.append(f'echo $! > {pid}')
    lines.append('echo farm-build-started')
    return '\n'.join(lines) + '\n', log, rc, pid


def tail(dev, log, n):
    rc, out = dev.run_as(f'tail -n {n} {log} 2>/dev/null')
    return out.splitlines() if rc == 0 and out else []


def shaders_line(dev, log):
    rc, out = dev.run_as(f'grep " shaders" {log} 2>/dev/null | tail -n 5')
    if rc != 0 or not out: return None
    for line in reversed(out.splitlines()):
        m = SHADERS_RX.search(line)
        if m:
            done, total = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            return f'{done} of {total} shaders'
    return None


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('serial')
    ap.add_argument('tid', help='the game title ID (16 hex digits)')
    ap.add_argument('dump', nargs='+', help='device-side path(s): the staged game folder, or dump file(s) of one folder')
    ap.add_argument('--timeout', type=int, default=90, help='minutes before the build is killed (default 90: the rewrite alone took 37 min on a Kirin)')
    ap.add_argument('--package', default='com.nx.arm')
    ap.add_argument('--poll', type=int, default=30, help='seconds between rc checks (default 30)')
    ap.add_argument('--json', action='store_true', help='the summary as one JSON document')
    a = ap.parse_args(argv)
    if not TID_RX.match(a.tid):
        print(f'run_build: not a title ID: {a.tid}', file=sys.stderr)
        return 2
    tid = a.tid.upper()
    dumps = [d.rstrip('/') for d in a.dump]
    if len(dumps) > 1:
        parents = {str(Path(d).parent) for d in dumps}
        if len(parents) != 1:
            print('run_build: several dumps must share one folder (the porter scans the folder)', file=sys.stderr)
            return 2
        dump = str(Path(dumps[0]).parent)
    else:
        dump = dumps[0]
    dev = Dev(a.serial, a.package)
    try:
        rc, _ = dev.shell('true')
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f'run_build: {a.serial} unreachable: {e}', file=sys.stderr)
        return 4
    if rc != 0:
        print(f'run_build: {a.serial} unreachable (adb rc {rc})', file=sys.stderr)
        return 4
    rc, _ = dev.run_as('id')
    if rc != 0:
        print(f'run_build: run-as {a.package} refused on {a.serial}', file=sys.stderr)
        return 4
    # one build per phone: a live pid without an rc is a build in flight
    rc, old = dev.run_as(f'cat {dev.F}/tmp/farm/build-*.pid 2>/dev/null')
    if rc == 0 and old.strip():
        for p in old.split():
            rc2, _ = dev.run_as(f'kill -0 {p} 2>/dev/null')
            if rc2 == 0:
                print(f'run_build: {a.serial} already runs a build (pid {p})', file=sys.stderr)
                return 5
    keys = pick_keys(dev)
    if not keys:
        print(f'run_build: no keys {a.serial} can read (neither /sdcard/Download/prod.keys nor files/import/prod.keys)', file=sys.stderr)
        return 4
    rc, probe = dev.run_as(f'test -e {dump} && echo there')
    if 'there' not in probe:
        print(f'run_build: {dump} is not on {a.serial} (stage it first: references/quark-flow.md)', file=sys.stderr)
        return 4
    script, log, rcf, pidf = build_script(dev, tid, dump, keys)
    script_path = f'{dev.F}/tmp/nx2a_farm_{tid}.sh'
    rc, out = dev.write_script(script_path, script)
    if rc != 0:
        print(f'run_build: could not write {script_path}: {out}', file=sys.stderr)
        return 4
    rc, out = dev.shell(f'run-as {a.package} sh {script_path}')
    if rc != 0 or 'farm-build-started' not in out:
        print(f'run_build: the launch failed: {out}', file=sys.stderr)
        return 4
    t0 = time.time()
    deadline = t0 + a.timeout * 60
    last_line, last_beat = None, 0
    code = None
    while time.time() < deadline:
        time.sleep(a.poll)
        try:
            rc, out = dev.run_as(f'cat {rcf} 2>/dev/null')
            if rc == 0 and out.strip().isdigit():
                code = int(out.strip())
                break
            rc, pid = dev.run_as(f'cat {pidf} 2>/dev/null')
            if rc == 0 and pid.strip():
                alive, _ = dev.run_as(f'kill -0 {pid.strip()} 2>/dev/null')
                if alive != 0:
                    rc, out = dev.run_as(f'cat {rcf} 2>/dev/null')   # the rc lands just before the wrapper exits: re-read once
                    if rc == 0 and out.strip().isdigit():
                        code = int(out.strip())
                        break
                    print(f'run_build: the wrapper died without an rc on {a.serial}', file=sys.stderr)
                    code = -1
                    break
            lines = tail(dev, log, 5)
            note = next((x for x in reversed(lines) if x.strip()), None)
            if note and note != last_line:
                print(f'[{int(time.time() - t0) // 60:>3}m] {note[:150]}')
                last_line = note
            elif time.time() - last_beat > 300:
                print(f'[{int(time.time() - t0) // 60:>3}m] building...')
                last_beat = time.time()
        except (subprocess.TimeoutExpired, OSError) as e:
            print(f'run_build: poll failed ({e}); retrying', file=sys.stderr)
    if code is None:   # the cap: kill the porter and its wrapper
        dev.run_as('pkill -f porter.phone_cli')   # VERIFY: toybox pkill; one build per phone, so the pattern is safe
        rc, pid = dev.run_as(f'cat {pidf} 2>/dev/null')
        if rc == 0 and pid.strip():
            dev.run_as(f'kill {pid.strip()} 2>/dev/null')
        code = 'timeout'
    elapsed = int(time.time() - t0)
    ok = code == 0
    n = 10 if ok else 40
    lines = tail(dev, log, n)
    summary = {'serial': a.serial, 'tid': tid, 'rc': code, 'elapsed_s': elapsed, 'log': log,
               'shaders': shaders_line(dev, log), 'tail': lines}
    if a.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f'{"done" if ok else "FAILED"} {tid} on {a.serial}: rc {code}, {elapsed // 60} min'
              + (f', {summary["shaders"]}' if summary['shaders'] else ''))
        for x in lines:
            print(f'  {x[:180]}')
    if code == 'timeout': return 3
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
