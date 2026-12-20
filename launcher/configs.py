"""The build configs of this machine: where they live, how they arrive, how they leave.

A build config is one folder under the configs home (`~/.local/share/nx2a/configs/`,
the XDG data dir next to the library): the built-in **main** (no folder at all — picking
it builds the tree as the package carries it), the built-in **edge** (the package's
`configs/edge`, seeded here on the first run), and the game's own `<title ID>--<label>`
folders (imported, or written by a fix session).  porter/config_store.py owns the folder
format and is the only reader the porter needs; this module is the desktop side of the
same contract the Android app keeps in its Configs.kt: the seed, the import's validation,
the delete.  Everything here is plain files — no Qt, no porter process.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from launcher import settings
from porter import config_store

MANIFEST = 'manifest.json'
SPEC = 'spec.md'
EDGE = 'edge'                  # the global config's folder name (no <tid>-- prefix)
SEED_MARK = '.edge-seeded'     # the seed's marker: a deleted edge stays deleted
MAX_PACKAGE_BYTES = 200 << 20  # a config package is text and small tables (the phone's cap)

SAFE_LABEL = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


def configs_home() -> Path:
    """The configs folder, created on first use (the picker lists an empty one happily;
    the porter needs it only when a build names a config)."""
    home = settings.configs_dir()
    home.mkdir(parents=True, exist_ok=True)
    return home


def _sha256(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


# ---- the list the pages show ------------------------------------------------------------


def read_edge(root: Path) -> dict | None:
    """The built-in edge config's row (configs/edge with a readable manifest), or None —
    a missing folder, a broken manifest and an unknown schema all count as no edge (the
    app's Configs.edgeConfig draws the same line)."""
    folder = Path(root) / EDGE
    man = config_store.read_manifest(folder)
    if not man:
        return None
    return {'folder': folder, 'name': EDGE,
            'title': man.get('title', EDGE), 'description': man.get('description', '')}


def list_imported(root: Path) -> list[dict]:
    """Every imported config (the settings page's list): the folders named
    <title ID>--<label> with a readable manifest, newest first (the name ends in a
    timestamp).  edge is not one of these: it has its own row."""
    root = Path(root)
    out = []
    if not root.is_dir():
        return out
    for folder in sorted(root.iterdir(), reverse=True):
        if not folder.is_dir() or not config_store.parse_name(folder.name):
            continue
        man = config_store.read_manifest(folder)
        if not man:
            continue
        out.append({'folder': folder, 'name': folder.name,
                    'title': man.get('title', folder.name),
                    'description': man.get('description', ''),
                    'game': man.get('game', '')})
    return out


def choice_rows(root: Path, title_id: str = '') -> list[dict]:
    """The build-config rows a picker offers for a game (the runtime rebuild's choice
    sheet; the Build page's selector assembles the same order): main is always there,
    the built-in edge while a valid one sits in the configs folder, then the game's own
    configs (newest first).  Each row is {'value', 'title', 'description'} with value
    being what the porter accepts ('main', 'edge', a configs/ folder name) — the page
    puts its own words on main/edge and keeps the manifest titles for the folders."""
    rows = [{'value': 'main', 'title': 'main', 'description': ''}]
    edge = read_edge(root)
    if edge is not None:
        rows.append({'value': EDGE, 'title': edge['title'],
                     'description': edge['description']})
    tid = str(title_id or '').strip().upper()
    if tid:
        for entry in config_store.list_configs(root, tid):
            rows.append({'value': entry['name'], 'title': entry['title'],
                         'description': entry['description']})
    return rows


def delete_config(folder: Path) -> bool:
    """Delete one config folder — only its own tree goes (the app's Configs.delete)."""
    try:
        shutil.rmtree(Path(folder))
        return True
    except OSError:
        return False


# ---- the port command's side --------------------------------------------------------------


def port_args(choice: str, root: Path | None = None) -> list[str]:
    """The port command's config arguments: main is the default and passes nothing;
    anything else names a configs/ folder and must exist — a gone config is an error,
    never a silent fallback to main (the porter's own rule, checked before the build)."""
    choice = str(choice or 'main').strip() or 'main'
    if choice == 'main':
        return []
    root = Path(root) if root is not None else settings.configs_dir()
    if not (root / choice).is_dir():
        raise ValueError(f'the build config is gone: {choice}')
    return ['--config', choice]


# ---- the seed: the package's edge lands once ------------------------------------------------


def payload_edge() -> Path | None:
    """The edge config the package carries (configs/edge beside the program), or None in
    a checkout, which has no payload."""
    candidate = settings.PACKAGE_ROOT / 'configs' / EDGE
    return candidate if (candidate / MANIFEST).is_file() else None


def seed_edge(home: Path | None = None, payload: Path | None = None) -> bool:
    """Copy the package's edge config into the configs home.  Never overwrites: an edge
    folder that exists is the player's (changed or not), and a deleted one stays deleted
    — the seed marker remembers the payload's digest, so only a package carrying a
    *different* edge seeds again.  Silent and never fatal: a seed that cannot happen is
    no edge config, not a launcher that does not start."""
    try:
        return _seed_edge(home, payload)
    except Exception:
        return False


def _seed_edge(home: Path | None, payload: Path | None) -> bool:
    home = Path(home) if home is not None else configs_home()
    payload = Path(payload) if payload is not None else payload_edge()
    if payload is None or not (payload / MANIFEST).is_file():
        return False
    try:
        man = json.loads((payload / MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if not isinstance(man, dict) or man.get('schema') not in (config_store.SCHEMA, config_store.SCHEMA_V1):
        return False   # never seed a config nothing can read (the app's rule)
    digest = config_store.config_digest(payload)
    target = home / EDGE
    if target.exists():
        return False   # the local one is the player's: never overwritten
    try:
        seeded = (home / SEED_MARK).read_text(encoding='utf-8').strip()
    except OSError:
        seeded = ''
    if seeded == digest:
        return False   # this very edge was seeded and deleted since: the deletion stands
    home.mkdir(parents=True, exist_ok=True)
    land_config(payload, man, target)
    (home / SEED_MARK).write_text(digest + '\n', encoding='utf-8')
    return True


# ---- the import: a folder or a .zip, validated, landed under its own name -------------------


def read_validated_manifest(folder: Path) -> dict:
    """The folder's manifest, or a ValueError that says why the folder is no config:
    manifest.json present and readable, the schema a known one, every listed content file
    present with the sha256 the manifest recorded.  The path rules are the porter's own
    (a content file lives under profile/ or overlay/, an overlay carries only nxnative/
    and porter/ paths) — a config that breaks them would fail the build later anyway."""
    folder = Path(folder)
    man_path = folder / MANIFEST
    if not man_path.is_file():
        raise ValueError(f'{folder.name}: no {MANIFEST} — not a build config folder')
    try:
        man = json.loads(man_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise ValueError(f'{folder.name}: the {MANIFEST} does not read as JSON')
    if not isinstance(man, dict) or man.get('schema') not in (config_store.SCHEMA, config_store.SCHEMA_V1):
        raise ValueError(f'{folder.name}: unknown manifest schema {man.get("schema")!r}')
    files = man.get('files')
    if not isinstance(files, dict) or not files:
        raise ValueError(f'{folder.name}: the manifest lists no content files')
    for rel, want in files.items():
        if not isinstance(rel, str) or not rel.startswith(('profile/', 'overlay/')):
            raise ValueError(f'{rel}: a content file must live under profile/ or overlay/')
        if rel.startswith('overlay/') and config_store.overlay_target(rel[len('overlay/'):]) is None:
            raise ValueError(f'{rel}: an overlay carries only nxnative/ and porter/ paths')
        path = folder / rel
        if not path.is_file():
            raise ValueError(f'{rel}: listed in the manifest but not in the folder')
        if _sha256(path) != str(want).lower():
            raise ValueError(f'{rel}: the sha256 does not match the manifest '
                             '(the package was modified or corrupted)')
    return man


def landing_name(source_name: str, man: dict) -> str:
    """The name the config lands under.  A <title ID>--<label> name is kept (the manifest's
    game must agree with it); 'edge' with no game in the manifest updates the built-in edge;
    anything else files under the manifest's game, the source's name as the label when it
    is a safe one, an import timestamp otherwise."""
    game = str(man.get('game') or '').strip().upper()
    parsed = config_store.parse_name(source_name)
    if parsed:
        if game and parsed[0] != game:
            raise ValueError(f'the folder is named for {parsed[0]} but the manifest says {game}')
        return source_name
    if source_name == EDGE and not game:
        return EDGE
    if not config_store.TID.match(game):
        raise ValueError('the manifest names no game (title ID): the config cannot be filed')
    label = source_name if SAFE_LABEL.match(source_name) else time.strftime('%Y%m%d-%H%M%S')
    return config_store.folder_name(game, label)


def _extract_zip(zip_path: Path, staging: Path) -> tuple[Path, str]:
    """The config folder inside the zip and its name: the zip is the folder zipped flat
    (manifest.json at the root — the phone's package shape, the name is the zip's), or
    the folder was zipped whole (one top-level folder, its name kept)."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            total = 0
            for info in zf.infolist():
                parts = Path(info.filename).parts
                if info.filename.startswith('/') or '..' in parts:
                    raise ValueError(f'{info.filename}: the path escapes the package')
                total += info.file_size   # counted before anything lands: a bomb is refused up front
                if total > MAX_PACKAGE_BYTES:
                    raise ValueError(f'the package unpacks past {MAX_PACKAGE_BYTES // 2 ** 20} MB: refused')
            zf.extractall(staging)
    except zipfile.BadZipFile:
        raise ValueError(f'{zip_path.name} is not a zip')
    if (staging / MANIFEST).is_file():
        return staging, zip_path.stem
    tops = list(staging.iterdir())
    if len(tops) == 1 and tops[0].is_dir():
        return tops[0], tops[0].name
    return staging, zip_path.stem   # no manifest anywhere: the validation says so


def land_config(source_folder: Path, man: dict, target: Path) -> None:
    """The config lands as a whole folder or not at all: only the manifest's listed files
    (plus the manifest itself and the case file, when there is one) are copied — an extra
    file that rode along is not part of the config and does not travel.  A replaced target
    goes to a trash name first, so the rename into place never meets a half-deleted folder.
    (The community import lands through here too — launcher/community.py.)"""
    partial = target.parent / f'.land-{os.getpid()}'
    shutil.rmtree(partial, ignore_errors=True)
    trash = target.parent / f'.trash-{os.getpid()}'
    try:
        for rel in man.get('files', {}):
            dst = partial / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_folder / rel, dst)
        shutil.copy2(source_folder / MANIFEST, partial / MANIFEST)
        spec = source_folder / SPEC
        if spec.is_file():
            shutil.copy2(spec, partial / SPEC)
        if target.exists():
            shutil.rmtree(trash, ignore_errors=True)
            os.rename(target, trash)
        os.rename(partial, target)
        shutil.rmtree(trash, ignore_errors=True)
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def import_config(source: Path, root: Path | None = None, ask_replace=None) -> Path | None:
    """Validate the config folder or .zip at source and land it in the configs home under
    its own name.  Returns the landed folder; None when the name was taken and the player
    said no to the replace (ask_replace(name) answers it); a ValueError says why an invalid
    package was refused — nothing lands in that case.  The configs home is created on use."""
    source = Path(source).expanduser()
    root = Path(root) if root is not None else configs_home()
    root.mkdir(parents=True, exist_ok=True)
    staging = None
    if source.is_dir():
        folder, name = source, source.name
    elif source.is_file() and source.suffix.lower() == '.zip':
        staging = Path(tempfile.mkdtemp(prefix='nx2a-config-import-'))
        folder, name = _extract_zip(source, staging)
    else:
        raise ValueError(f'{source}: not a config folder or a .zip package')
    try:
        man = read_validated_manifest(folder)
        target = root / landing_name(name, man)
        if folder.resolve() == target.resolve():
            raise ValueError(f'{target.name} is already in the configs folder')
        if target.exists() and (ask_replace is None or not ask_replace(target.name)):
            return None
        land_config(folder, man, target)
        return target
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
