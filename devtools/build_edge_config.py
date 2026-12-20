#!/usr/bin/env python3
"""Build the global edge config (configs/edge) out of the diff of two refs.

    python3 devtools/build_edge_config.py [--base arm] [--edge arm-quick] [--out DIR]

The edge config is the "upstream merge channel" of the build cores: the app ships it in its assets and
seeds it into files/configs/edge, so a player can rebuild a runtime with the shared core as the edge ref
has it, on top of the base the APK's payload was staged from. It is a config folder like any other
(schema nx2a.config.v2, porter/config_store.py): manifest.json + overlay/, no profile/.

What the overlay may carry is bounded by two facts of the device side:

- The payload's staging (packaging/android-apk/build_assets.py) decides which paths the phone's tool
  tree holds at all: porter/ + nxnative/ + phone_tools/ (KEEP), minus the skip tables below, the game
  profile folders (those travel with the profiles package, not the app). The filter mirrors that
  staging: an overlay path the phone does not have would read as a drift that is not one.
- The overlay mechanism itself (porter/config_store.py's OVERLAY_ROOTS) carries only nxnative/ and
  porter/ paths. phone_tools/ lands in the tree as tools/ and is symlinked into a build's stage, so a
  change there cannot be overlaid: it is reported, not carried (it needs an APK rebuild to reach the
  phone).

A file the base has and the edge deleted cannot be staged either (stage_for_build lays the overlay over
a copy of the tree; nothing deletes). Such a file stays out of the overlay and is recorded in base_refs
as exact with the base digest: the drift check then watches it, and the report names it.

The run is repeatable: the timestamps come from the edge commit, so two runs over the same refs write
the same folder. After writing, the folder is checked against the refs (base + overlay == edge, file by
file over the carried paths); a mismatch exits non-zero.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCHEMA = 'nx2a.config.v2'
MANIFEST = 'manifest.json'

# The staging's filter (build_assets.py's KEEP / SKIP_DIRS / TOOL_SKIP / SKIP_FILES / SKIP_SOURCES /
# suffixes / in_profile_dir), mirrored: a path the payload does not stage is a path the phone's tool
# tree does not hold, so the config neither carries it nor records a base ref for it.
TOPS = ('nxnative', 'porter', 'phone_tools')
SKIP_DIRS = {'__pycache__', '.git', '.github', '.githooks', '.claude', '.idea', '.vscode', 'probe',
             'probes', 'tests', 'devtools', 'packaging', 'docs', 'gui', 'ios', 'out', 'build',
             '.pytest_cache', 'bin', 'obj', 'dmsh_xlate_bin'}
SKIP_FILES = {'.DS_Store', 'DroidSansFallbackFull.ttf', 'OpenSans-Regular.ttf'}
SKIP_SUFFIXES = ('.pyc', '.apk', '.dmsv', '.spv', '.pdb')
PROFILE_DIR = re.compile(r'^[0-9A-F]{16}$')

# The overlay mechanism's own bound (porter/config_store.py's OVERLAY_ROOTS): only these roots may be
# carried. A changed path outside them (phone_tools/, staged as tools/) is reported, not carried.
OVERLAY_ROOTS = ('nxnative/', 'porter/')

VERSION = re.compile(r"__version__ = '([^']+)'")


def git(repo: Path, *args: str) -> bytes:
    """git's stdout, or the build stops (a ref that does not resolve is a usage error, not a config)"""
    r = subprocess.run(['git', '-C', str(repo)] + list(args), capture_output=True)
    if r.returncode:
        raise SystemExit(f'git {" ".join(args)} failed: {r.stderr.decode(errors="replace").strip()}')
    return r.stdout


def carried(path: str) -> bool:
    """The path is one the phone's tool tree holds (the staging's filter, see the module docstring)"""
    parts = path.split('/')
    if parts[0] not in TOPS:
        return False
    if any(part in SKIP_DIRS for part in parts):
        return False
    name = parts[-1]
    if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES):
        return False
    if 'games' in parts:   # a game profile folder: the profiles package carries those, not the app
        i = parts.index('games')
        if i + 1 < len(parts) and PROFILE_DIR.match(parts[i + 1]):
            return False
    return True


def tree(repo: Path, ref: str) -> dict:
    """{path: (mode, blob id)} of the carried paths at the ref"""
    out = {}
    for entry in git(repo, 'ls-tree', '-r', '-z', ref, '--', *TOPS).split(b'\0'):
        if not entry:
            continue
        meta, path = entry.split(b'\t', 1)
        mode, kind, sha = meta.decode().split(' ')
        if kind != 'blob':
            continue
        path = path.decode('utf-8', 'surrogateescape')
        if carried(path):
            out[path] = (mode, sha)
    return out


def blob(repo: Path, sha: str) -> bytes:
    return git(repo, 'cat-file', 'blob', sha)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def display_ref(repo: Path, ref: str) -> str:
    """The ref's name for the manifest's texts: HEAD reads as the branch it points at (or the short hash)"""
    if ref != 'HEAD':
        return ref
    r = subprocess.run(['git', '-C', str(repo), 'symbolic-ref', '--quiet', '--short', 'HEAD'],
                       capture_output=True)
    name = r.stdout.decode().strip()
    if r.returncode == 0 and name:
        return name
    return git(repo, 'rev-parse', '--short=8', 'HEAD').decode().strip()


def edge_version(repo: Path, edge: str) -> str:
    """<porter's version at the edge ref>@<edge short hash>: what Configs.fitsApp compares the app with"""
    text = blob(repo, git(repo, 'rev-parse', f'{edge}:porter/__init__.py').decode().strip()).decode()
    m = VERSION.search(text)
    if not m:
        raise SystemExit(f'porter/__init__.py at {edge} carries no __version__')
    short = git(repo, 'rev-parse', '--short=8', edge).decode().strip()
    return f'{m.group(1)}@{short}'


def commit_stamp(repo: Path, edge: str) -> str:
    """The edge commit's time, UTC: the manifest's timestamps are the commit's, so a rerun writes the same folder"""
    epoch = int(git(repo, 'show', '-s', '--format=%ct', edge).decode().strip())
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(epoch))


def prepare_out(out: Path):
    """An empty folder to generate into: a previous generation is wiped, anything else is refused"""
    if out.exists():
        others = [p.name for p in out.iterdir() if p.name not in (MANIFEST, 'overlay')]
        if others:
            raise SystemExit(f'{out} is not a generated edge config folder (it holds {others[:3]}): '
                             'refusing to wipe it')
        shutil.rmtree(out)
    (out / 'overlay').mkdir(parents=True)


def digest_of(files: dict) -> str:
    """The config's fingerprint, the same algorithm as porter.config_store.digest_of"""
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(path.encode()); h.update(b'\0'); h.update(files[path].encode()); h.update(b'\0')
    return h.hexdigest()


def generate(repo: Path, base: str, edge: str, out: Path, skip_empty: bool = False):
    """Write configs/edge for base..edge into [out] and return its manifest (the self-check runs last).
    skip_empty: with nothing the overlay could carry (the base IS the edge), write nothing and return None -
    an empty config would only be noise in the app's picker."""
    base_tree, edge_tree = tree(repo, base), tree(repo, edge)
    changed = [p for p in sorted(set(base_tree) | set(edge_tree)) if base_tree.get(p) != edge_tree.get(p)]
    if skip_empty and not any(p in edge_tree and p.startswith(OVERLAY_ROOTS) for p in changed):
        # nothing the overlay could carry: a config with an empty overlay changes no build. A stale
        # generation of ours goes; a folder that is not ours stays untouched (prepare_out's rule).
        if out.exists() and not [p for p in out.iterdir() if p.name not in (MANIFEST, 'overlay')]:
            shutil.rmtree(out)
        print(f'>> no edge config: {display_ref(repo, base)} is {display_ref(repo, edge)} '
              '(nothing the overlay could carry)')
        return None

    prepare_out(out)
    files, refs = {}, {}
    added, modified, deleted, refused = [], [], [], []
    for path in changed:
        mode, edge_sha = edge_tree.get(path, (None, None))
        if edge_sha is None:
            # the edge deleted it: the overlay cannot delete (stage_for_build only lays files over the
            # tree), so the file stays out of the overlay and the base ref watches the base file
            deleted.append(path)
            refs[path] = {'state': 'exact', 'digest': sha256(blob(repo, base_tree[path][1]))}
            continue
        if not path.startswith(OVERLAY_ROOTS):
            refused.append(path)   # phone_tools/: the stage symlinks tools/, an overlay may not carry it
            continue
        if mode not in ('100644', '100755'):
            raise SystemExit(f'{path}: mode {mode} cannot be carried (only regular files)')
        data = blob(repo, edge_sha)
        target = out / 'overlay' / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if mode == '100755':
            target.chmod(0o755)
        files[f'overlay/{path}'] = sha256(data)
        (added if path not in base_tree else modified).append(path)
        if path in base_tree:
            refs[path] = {'state': 'exact', 'digest': sha256(blob(repo, base_tree[path][1]))}
        else:
            refs[path] = {'state': 'absent', 'digest': ''}

    stamp = commit_stamp(repo, edge)
    man = {'schema': SCHEMA, 'game': '', 'title': 'edge',
           'description': f'The aggressive line: new games and features land here, not fully tested '
                          f'(the shared core of {display_ref(repo, edge)} '
                          f'over {display_ref(repo, base)}. Generated by devtools/build_edge_config.py; '
                          'regenerate to refresh.',
           'name_en': '', 'name_zh': '',
           'source': f'generated:{display_ref(repo, base)}..{display_ref(repo, edge)}',
           'base_code_version': edge_version(repo, edge),
           'created_at': stamp, 'updated_at': stamp,
           'files': files, 'base_refs': refs}
    (out / MANIFEST).write_text(json.dumps(man, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    check(repo, base_tree, edge_tree, out)
    print(f'>> the edge config at {out}')
    print(f'   {display_ref(repo, base)}..{display_ref(repo, edge)}: {len(modified)} changed, '
          f'{len(added)} added, {len(deleted)} deleted (recorded, not staged), '
          f'{len(refused)} not carryable (outside nxnative/ and porter/)')
    print(f'   base {man["base_code_version"]}, digest {digest_of(files)[:16]}')
    for path in deleted:
        print(f'   deleted at the edge (the stage keeps the base file): {path}')
    for path in refused:
        print(f'   [RED] not carryable by an overlay (needs an APK rebuild): {path}')
    return man


def check(repo: Path, base_tree: dict, edge_tree: dict, out: Path):
    """base + overlay == edge, file by file over the carried paths (the deleted ones stay at the base)"""
    man = json.loads((out / MANIFEST).read_text(encoding='utf-8'))
    files, refs = man.get('files', {}), man.get('base_refs', {})
    problems = []
    for path, (_, edge_sha) in edge_tree.items():
        target = out / 'overlay' / path
        if f'overlay/{path}' in files:
            # a carried change: the overlay holds the edge content, byte for byte
            if not target.is_file() or target.read_bytes() != blob(repo, edge_sha):
                problems.append(f'{path}: the overlay does not hold the edge content')
            if path not in base_tree and refs.get(path) != {'state': 'absent', 'digest': ''}:
                problems.append(f'{path}: added at the edge, its base ref is not absent')
            if path in base_tree and refs.get(path, {}).get('digest') != sha256(blob(repo, base_tree[path][1])):
                problems.append(f'{path}: changed at the edge, its base ref is not the base digest')
        elif base_tree.get(path, (None, None))[1] != edge_sha:
            # changed at the edge but out of the overlay: legal only for a path the overlay may not
            # carry (phone_tools/ & co - reported, needs an APK rebuild)
            if path.startswith(OVERLAY_ROOTS):
                problems.append(f'{path}: changed at the edge but not carried')
    for rel in files:
        if not rel.startswith('overlay/') or not rel[len('overlay/'):].startswith(OVERLAY_ROOTS):
            problems.append(f'{rel}: a path the overlay may not carry')
    for path in base_tree:
        if path not in edge_tree:   # deleted at the edge: out of the overlay, watched by an exact ref
            if (out / 'overlay' / path).exists():
                problems.append(f'{path}: deleted at the edge but carried')
            if refs.get(path, {}).get('digest') != sha256(blob(repo, base_tree[path][1])):
                problems.append(f'{path}: deleted at the edge, its base ref is not the base digest')
    for rel, digest in files.items():
        target = out / rel
        if not target.is_file() or sha256(target.read_bytes()) != digest:
            problems.append(f'{rel}: the manifest digest does not match the file')
    if problems:
        raise SystemExit('the edge config does not add up (base + overlay != edge):\n  ' + '\n  '.join(problems))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', default='arm', help="the ref the APK's payload is staged from (default: arm)")
    ap.add_argument('--edge', default='arm-quick', help='the ref the config carries (default: arm-quick)')
    ap.add_argument('--out', default=str(REPO / 'packaging/android-apk/.cache/edge-config'),
                    help='where the config folder goes (default: %(default)s)')
    ap.add_argument('--repo', default=str(REPO), help='the git checkout the refs live in (default: %(default)s)')
    ap.add_argument('--skip-empty', action='store_true',
                    help='write nothing when the diff carries no overlay file (the base is the edge)')
    a = ap.parse_args()
    generate(Path(a.repo), a.base, a.edge, Path(a.out), skip_empty=a.skip_empty)
    return 0


if __name__ == '__main__':
    sys.exit(main())
