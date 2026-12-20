"""The community config packages: the publish site's index, the download with its
route picker, and the import into the configs home.

The site (zfitness.github.io/nx2a-config-packages) serves one JSON index of the
packages the community has published; each package is a config folder zipped flat
(manifest.json at the root, the phone's package shape).  This module is the desktop
side of the phone's CommunityPackages/CommunityRepository pair, with the same rules:

- the index is cached on disk with a fetch stamp: inside the TTL the page reads the
  cache, past it the page fetches again, and when the network is away the last fetched
  list still serves (marked stale); a broken answer never poisons the cache;
- a download goes over a picked route: auto tries the direct URL first and the site's
  proxy mirrors after it, a picked route tries its one URL only (a failure there is
  the answer); the route that last succeeded is remembered by the page;
- an import checks the package against the repository gate's red lines (no keys, no
  game files — by name, suffix and content magic — no paths that escape, schema
  nx2a.config.v2, every listed file's sha256) and lands it as configs/<tid>--community;
  the same content already here changes nothing, a taken community slot asks first.

Everything here is plain files and urllib — no Qt, no porter process; the page drives
it from a worker thread and the network/clock are injectable for the tests.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from launcher import configs, settings
from porter import config_store

INDEX_URL = 'https://zfitness.github.io/nx2a-config-packages/games.json'
REPO_URL = 'https://github.com/zFitness/nx2a-config-packages'

# The URL-prefix proxies the publish site offers, named as the site names them (its
# Akams entry is a paste-the-link page, not a prefix — it is not one of these).
PROXIES = (
    ('GH-Proxy', 'https://ghproxy.com/'),
    ('GH-Proxy 2', 'https://ghproxy.net/'),
    ('LLKK', 'https://gh.llkk.cc/'),
    ('GitMirror', 'https://hub.gitmirror.com/'),
)

LABEL = 'community'             # a download lands as configs/<tid>--community (one slot per game)
TTL_SECONDS = 6 * 3600          # how long a fetched list counts as fresh (the cache still serves offline)
MAX_PACKAGE_BYTES = 200 << 20   # the gate's own cap: configs are text and small tables
SCHEMA = 'nx2a.config.v2'       # the site publishes v2 only (the gate migrates v1, the page does not)
AUTO_ROUTE = 'auto'
DIRECT_ROUTE = 'direct'

STATUS_VERIFIED = 'verified'
STATUS_COMPILE_VERIFIED = 'compile-verified'
STATUS_PENDING = 'pending'

USER_AGENT = 'nx2a-launcher'

_FORBIDDEN_NAMES = ('prod.keys', '.keys')
_FORBIDDEN_SUFFIXES = ('.nsp', '.nsz', '.xci', '.xcz', '.nca', '.nso')


class CommunityError(OSError):
    """The list or a download could not be fetched (the page says its own words)."""


class DownloadCancelled(CommunityError):
    """The player cancelled the download: not a failure, nothing to say."""


def cache_dir() -> Path:
    """Where the index cache and the downloads live: the XDG data dir, next to configs/."""
    return settings.DATA_DIR / 'community'


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


# ---- the index ---------------------------------------------------------------------


def parse_index(text: str) -> list[dict] | None:
    """The index the site serves (a JSON array).  A record without a title ID is no
    record; every other field has a harmless default; a status that is not a known word
    reads as pending.  None when the text is not the index at all."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    games = []
    for entry in data:
        if not isinstance(entry, dict):
            continue
        tid = str(entry.get('tid') or '').strip().upper()
        if not config_store.TID.match(tid):
            continue
        source = entry.get('source') if isinstance(entry.get('source'), dict) else {}
        status = str(entry.get('status') or '')
        games.append({
            'tid': tid,
            'name_en': str(entry.get('name_en') or ''),
            'name_zh': str(entry.get('name_zh') or ''),
            'description': str(entry.get('description') or ''),
            'source': {'kind': str(source.get('kind') or ''),
                       'label': str(source.get('label') or ''),
                       'url': str(source.get('url') or '')},
            'version': str(entry.get('version') or ''),
            'status': status if status in (STATUS_VERIFIED, STATUS_COMPILE_VERIFIED)
                      else STATUS_PENDING,
            'profile': int(entry.get('profile') or 0),
            'overlay': int(entry.get('overlay') or 0),
            'download': str(entry.get('download') or ''),
            'issue': str(entry.get('issue') or ''),
        })
    return games


def is_fresh(fetched_at: float, now: float) -> bool:
    """A fetched list is fresh inside the TTL (a fetched_at in the future is clock skew,
    still fresh)."""
    return fetched_at > 0 and now - fetched_at < TTL_SECONDS


def _read_cache(cache: Path) -> tuple[float, list[dict]] | None:
    try:
        text = (cache / 'games.json').read_text(encoding='utf-8')
    except OSError:
        return None
    games = parse_index(text)
    if games is None:
        return None
    try:
        fetched_at = float((cache / 'games.json.fetched').read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        fetched_at = 0.0
    return fetched_at, games


def _write_cache(cache: Path, text: str, fetched_at: float) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for name, content in (('games.json', text), ('games.json.fetched', f'{fetched_at:.0f}\n')):
        tmp = cache / f'{name}.tmp'
        tmp.write_text(content, encoding='utf-8')
        tmp.replace(cache / name)


def fetch_text(url: str, timeout: float = 30) -> str | None:
    """One GET, the text or None (no network, a bad status, a broken body)."""
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return None
            return response.read().decode('utf-8', 'replace')
    except (OSError, urllib.error.URLError, ValueError):
        return None


def read_index(*, refresh: bool = False, fetch=fetch_text, cache: Path | None = None,
               now=time.time) -> tuple[list[dict], bool]:
    """The list as the page shows it: (games, stale).  The cache while it is fresh, the
    site past it; a fetch that fails (no network, a broken answer) falls back to the
    cache however old it is — browsing the last list beats no list.  A broken answer is
    never written over the cache.  CommunityError when there is no list at all."""
    cache = Path(cache) if cache is not None else cache_dir()
    cached = _read_cache(cache)
    if not refresh and cached is not None and is_fresh(cached[0], now()):
        return cached[1], False
    text = fetch(INDEX_URL)
    games = parse_index(text) if text else None
    if games is not None:
        _write_cache(cache, text, now())
        return games, False
    if cached is not None:
        return cached[1], True
    raise CommunityError('the list could not be fetched')


def matches(game: dict, query: str) -> bool:
    """The search box's filter: the name in either language or the title ID."""
    needle = str(query or '').strip().lower()
    if not needle:
        return True
    return (needle in game['name_en'].lower() or needle in game['name_zh'].lower()
            or needle in game['tid'].lower())


def game_name(game: dict, zh: bool) -> str:
    """The name to show: the player's language first, the other one as the fallback."""
    name = (game['name_zh'] if zh else game['name_en']) or (game['name_en'] if zh else game['name_zh'])
    return name or game['tid']


def fits_app(version: str, app_version: str) -> bool:
    """The package's adapted-against version against this machine's (the app's
    Configs.fitsApp): a package without a version, or a machine without one, is not
    called a mismatch — the hint is only for a known difference."""
    want = str(version or '').split('@')[0].strip()
    have = str(app_version or '').split('-')[0].strip()
    if not want or not have:
        return True
    return have == want


# ---- the download routes -------------------------------------------------------------


def download_urls(direct: str) -> list[str]:
    """The URLs a download is tried at on the auto route: the direct one first, the
    proxy mirrors after it."""
    return [direct] + [prefix + direct for _name, prefix in PROXIES]


def routes(direct: str) -> list[dict]:
    """The picker's routes: auto first (the whole fallback chain), then the direct link,
    then every proxy line.  A picked route carries its one URL — a failure there is the
    answer, the player picks another line themselves."""
    out = [{'id': AUTO_ROUTE, 'name': AUTO_ROUTE, 'host': '', 'urls': download_urls(direct)},
           {'id': DIRECT_ROUTE, 'name': DIRECT_ROUTE, 'host': _host_of(direct), 'urls': [direct]}]
    for name, prefix in PROXIES:
        out.append({'id': name, 'name': name, 'host': _host_of(prefix), 'urls': [prefix + direct]})
    return out


def default_route(available: list[dict], saved_id: str) -> dict:
    """The route the picker pre-selects: the one that last succeeded, or auto."""
    for route in available:
        if route['id'] == saved_id:
            return route
    return next(route for route in available if route['id'] == AUTO_ROUTE)


def _host_of(url: str) -> str:
    return url.removeprefix('https://').removeprefix('http://').split('/')[0]


def fetch_file(url: str, dest: Path, on_progress=lambda frac: None,
               cancelled=lambda: False, timeout: float = 60) -> Path:
    """One file over one URL, streamed to dest (a .part until it is whole).  A transfer
    the connection cut short is retried once (the profiles downloader's own rule);
    cancelled() stops it at the next chunk, between the attempts and after the connect.
    The progress fraction is -1 while the total is unknown."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + '.part')
    last_error: Exception | None = None
    for _attempt in range(2):
        try:
            if cancelled():   # checked here too: a cancel between the attempts is one, not a failure
                raise DownloadCancelled
            request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if cancelled():   # the headers arrived after the player gave up
                    raise DownloadCancelled
                if response.status != 200:
                    raise CommunityError(f'HTTP {response.status}')
                total = int(response.headers.get('Content-Length') or 0)
                done = 0
                with part.open('wb') as out:
                    while True:
                        if cancelled():
                            raise DownloadCancelled('cancelled')
                        chunk = response.read(1 << 16)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        on_progress(done / total if total else -1.0)
                if total and done < total:
                    raise CommunityError('the transfer was cut short')
            part.replace(dest)
            return dest
        except DownloadCancelled:
            part.unlink(missing_ok=True)
            raise
        except (OSError, urllib.error.URLError, ValueError) as error:
            last_error = error
    part.unlink(missing_ok=True)
    raise CommunityError(str(last_error) if last_error else 'the download failed')


def download(game: dict, route: dict, dest_dir: Path, fetch=fetch_file,
             on_progress=lambda frac: None, cancelled=lambda: False) -> tuple[Path, str]:
    """The package over the picked route: (the file, the route id that worked).  The
    auto route walks its chain until one URL answers; a picked route tries its one URL
    only.  A cancel stops the chain at once; the last failure is the answer."""
    dest = Path(dest_dir) / f"{game['tid']}.zip"
    last_error: Exception | None = None
    for url in route['urls']:
        if cancelled():
            raise DownloadCancelled('cancelled')
        try:
            return fetch(url, dest, on_progress=on_progress, cancelled=cancelled), route['id']
        except DownloadCancelled:
            raise
        except (OSError, CommunityError) as error:
            last_error = error
    raise CommunityError(str(last_error) if last_error else 'the download failed')


# ---- the import ------------------------------------------------------------------------


class ImportResult:
    """What importing a downloaded package did: 'parked' (a new config folder), 'same'
    (the content is already here under another folder, nothing moved) or 'conflict'
    (the community slot for this game is taken; the page asks before replacing it)."""

    def __init__(self, result: str, folder: str, title: str = ''):
        self.result = result
        self.folder = folder
        self.title = title


def _game_file_content(head: bytes) -> bool:
    """The content magics of the game-file formats (a config carries text; these never
    belong in one): PFS0 (NSP), NSO0, a zstd frame (NSZ/XCZ), HEAD at 0x100 (XCI), NCA3
    at 0x200 (NCA)."""
    def at(offset: int, magic: bytes) -> bool:
        return head[offset:offset + len(magic)] == magic
    return (at(0, b'PFS0') or at(0, b'NSO0') or at(0, b'\x28\xb5\x2f\xfd')
            or at(0x100, b'HEAD') or at(0x200, b'NCA3'))


def _refuse_path(path: str) -> str | None:
    """Why a path may not ride in a package (the repository gate's refuse_reason), or
    None when it may."""
    if not path.strip() or path.startswith('/') or (len(path) > 1 and path[1] == ':'):
        return f'{path}: the path escapes the package'
    if '..' in path.split('/'):
        return f'{path}: the path escapes the package'
    name = path.rsplit('/', 1)[-1].lower()
    for bad in _FORBIDDEN_NAMES:
        if bad in name:
            return f'{path}: keys never ride in a config package'
    for bad in _FORBIDDEN_SUFFIXES:
        if name.endswith(bad):
            return f'{path}: a game file never rides in a config package'
    return None


def _inspect(zip_path: Path, staging: Path) -> dict:
    """Unpack the package into staging and check it against the red lines: the path
    rules, the forbidden content (by name, suffix and content magic), the schema, the
    per-file digests.  Returns the manifest; a ValueError says which line was hit."""
    try:
        archive = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile):
        raise ValueError(f'{Path(zip_path).name} is not a zip')
    with archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        declared = 0
        for info in entries:
            bad = _refuse_path(info.filename)
            if bad:
                raise ValueError(bad)
            declared += max(info.file_size, 0)
            if declared > MAX_PACKAGE_BYTES:
                raise ValueError(f'the package unpacks past {MAX_PACKAGE_BYTES // 2 ** 20} MB: refused')
        written = 0
        for info in entries:
            archive.extract(info, staging)
            target = staging / info.filename
            written += target.stat().st_size
            if written > MAX_PACKAGE_BYTES:
                raise ValueError(f'the package unpacks past {MAX_PACKAGE_BYTES // 2 ** 20} MB: refused')
            with target.open('rb') as stream:
                head = stream.read(0x204)
            if _game_file_content(head):
                raise ValueError(f'{info.filename}: a game file never rides in a config package')
    manifest_path = staging / configs.MANIFEST
    if not manifest_path.is_file():
        raise ValueError(f'the package holds no {configs.MANIFEST}')
    try:
        man = json.loads(manifest_path.read_text(encoding='utf-8'))
    except ValueError:
        raise ValueError(f'the {configs.MANIFEST} does not read as JSON')
    if not isinstance(man, dict) or man.get('schema') != SCHEMA:
        raise ValueError(f'unknown manifest schema {man.get("schema")!r} (the site publishes {SCHEMA})')
    game = str(man.get('game') or '').strip().upper()
    if not config_store.TID.match(game):
        raise ValueError('the manifest names no game (title ID)')
    files = man.get('files')
    if not isinstance(files, dict) or not files:
        raise ValueError('the manifest lists no content files')
    for rel, want in files.items():
        if not isinstance(rel, str) or not rel.startswith(('profile/', 'overlay/')):
            raise ValueError(f'{rel}: a content file must live under profile/ or overlay/')
        bad = _refuse_path(rel)
        if bad:
            raise ValueError(bad)
        if rel.startswith('overlay/') and config_store.overlay_target(rel[len('overlay/'):]) is None:
            raise ValueError(f'{rel}: an overlay carries only nxnative/ and porter/ paths')
        path = staging / rel
        if not path.is_file():
            raise ValueError(f'{rel}: listed in the manifest but not in the package')
        if _sha256(path) != str(want).lower():
            raise ValueError(f'{rel}: the sha256 does not match the manifest '
                             '(the package was modified or corrupted)')
    return man


def import_package(zip_path: Path, root: Path, replace: bool = False) -> ImportResult:
    """Check the downloaded package and land it as configs/<tid>--community.  With
    replace = False an existing community config for the game is a conflict (the page
    asks the player first, and lands the same package again with replace = True); the
    same content already here under any folder changes nothing.  The staging folder is
    swept either way; the package file is the caller's to sweep (a conflict keeps it
    for the replace)."""
    zip_path = Path(zip_path)
    root = Path(root)
    staging = Path(tempfile.mkdtemp(prefix='nx2a-community-'))
    try:
        man = _inspect(zip_path, staging)
        game = str(man['game']).upper()
        digest = config_store.digest_of(man['files'])
        for entry in config_store.list_configs(root, game):
            # the on-disk content digest, not the manifest's record (the phone's own rule)
            if config_store.config_digest(entry['folder']) == digest:
                return ImportResult('same', entry['name'], str(man.get('title') or ''))
        target = root / f'{game}--{LABEL}'
        if target.exists() and not replace:
            return ImportResult('conflict', target.name, str(man.get('title') or ''))
        root.mkdir(parents=True, exist_ok=True)
        configs.land_config(staging, man, target)
        return ImportResult('parked', target.name, str(man.get('title') or ''))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def installed_tids(root: Path) -> set[str]:
    """The games that already have their community config here (the cards say so)."""
    out = set()
    for entry in configs.list_imported(root):
        parsed = config_store.parse_name(entry['name'])
        if parsed and parsed[1] == LABEL:
            out.add(parsed[0])
    return out
