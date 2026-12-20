"""The community page's data side: the index with its cache, the download routes,
and the import's red lines.  No Qt, no network: the fetches are fakes, the clock is
a fake, and the packages are built here the way the publish site packs them.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from launcher import community, configs, settings   # noqa: E402
from porter import config_store                     # noqa: E402

TID = '01002EF01A316000'
OTHER_TID = '0100B99019412000'


def index_text(games=None):
    """The site's games.json, as published (a JSON array)."""
    games = games if games is not None else [
        {'tid': TID, 'name_en': 'Brotato', 'name_zh': '土豆兄弟',
         'description': 'a fix', 'source': {'kind': 'pr', 'label': 'nx2arm#240', 'url': 'u'},
         'version': '0.4.1@99c66f25', 'status': 'verified', 'profile': 10, 'overlay': 16,
         'download': f'https://github.com/zFitness/nx2a-config-packages/releases/download/snapshot/{TID}.zip',
         'issue': 'i'},
    ]
    return json.dumps(games)


def make_package(root, name='package', game=TID, files=None, schema='nx2a.config.v2',
                 title='the fix', tamper=None):
    """A community package (the folder zipped flat, manifest.json at the root) and the
    folder it was packed from."""
    folder = Path(root) / f'{name}-src'
    folder.mkdir(parents=True, exist_ok=True)
    files = files if files is not None else {
        f'profile/{game}/game.tsv': b'profile table\n',
        'overlay/nxnative/dm/host/hle.c': b'patched engine file\n',
    }
    digests = {}
    for rel, content in files.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        digests[rel] = hashlib.sha256(content).hexdigest()
    man = {'schema': schema, 'game': game, 'title': title, 'description': '',
           'name_en': '', 'name_zh': '', 'source': 'community', 'base_code_version': '0.4.1@test',
           'created_at': '2026-12-01T00:00:00', 'updated_at': '2026-12-01T00:00:00',
           'files': digests, 'base_refs': {}}
    (folder / 'manifest.json').write_text(json.dumps(man, indent=2) + '\n', encoding='utf-8')
    if tamper is not None:
        rel, content = tamper
        (folder / rel).write_bytes(content)
    zip_path = Path(root) / f'{name}.zip'
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for entry in sorted(folder.rglob('*')):
            if entry.is_file():
                zf.write(entry, entry.relative_to(folder).as_posix())
    return zip_path


class TheIndex(unittest.TestCase):
    def test_a_published_index_parses(self):
        games = community.parse_index(index_text())
        self.assertEqual(len(games), 1)
        game = games[0]
        self.assertEqual(game['tid'], TID)
        self.assertEqual(game['name_zh'], '土豆兄弟')
        self.assertEqual(game['source'], {'kind': 'pr', 'label': 'nx2arm#240', 'url': 'u'})
        self.assertEqual(game['status'], 'verified')
        self.assertEqual(game['profile'], 10)
        self.assertTrue(game['download'].endswith(f'{TID}.zip'))

    def test_a_record_without_a_title_id_is_no_record(self):
        games = community.parse_index(index_text([
            {'tid': 'not-a-tid', 'name_en': 'junk'},
            {'name_en': 'no tid at all'},
            {'tid': TID.lower(), 'name_en': 'Brotato'},
        ]))
        self.assertEqual([g['tid'] for g in games], [TID])   # and the case is normalized

    def test_a_missing_field_has_a_harmless_default(self):
        games = community.parse_index(index_text([{'tid': TID}]))
        game = games[0]
        self.assertEqual(game['name_en'], '')
        self.assertEqual(game['source'], {'kind': '', 'label': '', 'url': ''})
        self.assertEqual(game['status'], 'pending')
        self.assertEqual(game['version'], '')

    def test_an_unknown_status_reads_as_pending(self):
        games = community.parse_index(index_text([{'tid': TID, 'status': 'gold'}]))
        self.assertEqual(games[0]['status'], 'pending')

    def test_a_broken_answer_is_not_the_index(self):
        self.assertIsNone(community.parse_index('{not json'))
        self.assertIsNone(community.parse_index('{"games": []}'))   # an object is not the array
        self.assertIsNone(community.parse_index('42'))

    def test_the_search_filters_by_name_and_tid(self):
        games = community.parse_index(index_text())
        self.assertTrue(community.matches(games[0], 'brotato'))
        self.assertTrue(community.matches(games[0], '土豆'))
        self.assertTrue(community.matches(games[0], TID[:8].lower()))
        self.assertFalse(community.matches(games[0], 'zelda'))
        self.assertTrue(community.matches(games[0], ''))

    def test_the_name_follows_the_language_with_a_fallback(self):
        games = community.parse_index(index_text())
        self.assertEqual(community.game_name(games[0], zh=True), '土豆兄弟')
        self.assertEqual(community.game_name(games[0], zh=False), 'Brotato')
        only_en = community.parse_index(index_text([{'tid': TID, 'name_en': 'Brotato'}]))[0]
        self.assertEqual(community.game_name(only_en, zh=True), 'Brotato')


class TheCache(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.cache = Path(self.folder.name) / 'community'
        self.now = [1_000_000.0]

    def clock(self):
        return self.now[0]

    def read(self, fetch, refresh=False):
        return community.read_index(refresh=refresh, fetch=fetch, cache=self.cache, now=self.clock)

    def test_a_fresh_cache_is_read_without_the_network(self):
        fetched = []
        games, stale = self.read(lambda url: fetched.append(url) or index_text())
        self.assertFalse(stale)
        self.assertEqual(len(fetched), 1)
        # inside the TTL: no second fetch
        games, stale = self.read(lambda url: fetched.append(url) or index_text())
        self.assertEqual(len(fetched), 1)
        self.assertFalse(stale)
        self.assertEqual(games[0]['tid'], TID)

    def test_past_the_ttl_the_site_is_fetched_again(self):
        fetched = []
        self.read(lambda url: fetched.append(url) or index_text())
        self.now[0] += community.TTL_SECONDS + 1
        games, stale = self.read(lambda url: fetched.append(url) or index_text())
        self.assertEqual(len(fetched), 2)
        self.assertFalse(stale)

    def test_a_failed_fetch_falls_back_to_the_stale_cache(self):
        self.read(lambda url: index_text())
        self.now[0] += community.TTL_SECONDS + 1
        games, stale = self.read(lambda url: None)   # the network is away
        self.assertTrue(stale)
        self.assertEqual(games[0]['tid'], TID)

    def test_a_broken_answer_never_poisons_the_cache(self):
        self.read(lambda url: index_text())
        self.now[0] += community.TTL_SECONDS + 1
        games, stale = self.read(lambda url: '{not json')   # a broken answer
        self.assertTrue(stale)
        self.assertEqual(games[0]['tid'], TID)
        # the cache still holds the good list: a later fresh read serves it
        games, stale = self.read(lambda url: None)
        self.assertTrue(stale)
        self.assertEqual(games[0]['tid'], TID)

    def test_no_cache_and_no_network_is_an_error(self):
        with self.assertRaises(community.CommunityError):
            self.read(lambda url: None)

    def test_a_refresh_ignores_the_fresh_cache(self):
        fetched = []
        self.read(lambda url: fetched.append(url) or index_text())
        self.read(lambda url: fetched.append(url) or index_text(), refresh=True)
        self.assertEqual(len(fetched), 2)


class TheRoutes(unittest.TestCase):
    def test_the_auto_route_walks_direct_then_the_proxies(self):
        available = community.routes('https://x/y.zip')
        auto = available[0]
        self.assertEqual(auto['id'], community.AUTO_ROUTE)
        self.assertEqual(auto['urls'], ['https://x/y.zip'] + [p + 'https://x/y.zip'
                                                              for _n, p in community.PROXIES])
        self.assertEqual(len(available), 2 + len(community.PROXIES))

    def test_a_picked_route_carries_its_one_url(self):
        available = community.routes('https://x/y.zip')
        direct = available[1]
        self.assertEqual(direct['id'], community.DIRECT_ROUTE)
        self.assertEqual(direct['urls'], ['https://x/y.zip'])
        proxy = available[2]
        self.assertEqual(proxy['urls'], [community.PROXIES[0][1] + 'https://x/y.zip'])
        self.assertEqual(proxy['host'], 'ghproxy.com')

    def test_the_default_route_is_the_remembered_one_or_auto(self):
        available = community.routes('https://x/y.zip')
        self.assertEqual(community.default_route(available, 'LLKK')['id'], 'LLKK')
        self.assertEqual(community.default_route(available, 'gone')['id'], community.AUTO_ROUTE)
        self.assertEqual(community.default_route(available, '')['id'], community.AUTO_ROUTE)


class TheDownload(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.game = {'tid': TID, 'download': 'https://x/y.zip'}

    def fetch_that(self, failures):
        """A fake transfer: the URLs in failures raise, the rest land a file."""
        calls = []
        def fetch(url, dest, on_progress=lambda f: None, cancelled=lambda: False):
            calls.append(url)
            if url in failures:
                raise community.CommunityError(failures[url])
            Path(dest).write_bytes(b'zip')
            on_progress(1.0)
            return Path(dest)
        return calls, fetch

    def test_auto_falls_back_to_the_next_line(self):
        direct = 'https://x/y.zip'
        proxy = community.PROXIES[0][1] + direct
        calls, fetch = self.fetch_that({direct: 'the direct line is down'})
        path, route_id = community.download(self.game, community.routes(direct)[0],
                                            self.folder.name, fetch=fetch)
        self.assertEqual(calls, [direct, proxy])
        self.assertEqual(route_id, community.AUTO_ROUTE)
        self.assertEqual(path.read_bytes(), b'zip')

    def test_a_picked_route_does_not_fall_back(self):
        direct = 'https://x/y.zip'
        calls, fetch = self.fetch_that({direct: 'down'})
        with self.assertRaises(community.CommunityError):
            community.download(self.game, community.routes(direct)[1],
                               self.folder.name, fetch=fetch)
        self.assertEqual(calls, [direct])   # its one URL only: a failure is the answer

    def test_a_cancel_stops_the_chain(self):
        direct = 'https://x/y.zip'
        cancel_flag = [False]
        calls = []
        def fetch(url, dest, on_progress=lambda f: None, cancelled=lambda: False):
            calls.append(url)
            cancel_flag[0] = True   # the player cancels while the first URL is tried
            raise community.CommunityError('cut')
        with self.assertRaises(community.DownloadCancelled):
            community.download(self.game, community.routes(direct)[0], self.folder.name,
                               fetch=fetch, cancelled=lambda: cancel_flag[0])
        self.assertEqual(calls, [direct])   # the proxy after it is never tried

    def test_the_last_failure_is_the_answer(self):
        direct = 'https://x/y.zip'
        calls, fetch = self.fetch_that({url: f'no {i}' for i, url in
                                        enumerate(community.download_urls(direct))})
        with self.assertRaises(community.CommunityError) as caught:
            community.download(self.game, community.routes(direct)[0],
                               self.folder.name, fetch=fetch)
        self.assertEqual(str(caught.exception), f'no {len(community.download_urls(direct)) - 1}')

    def test_the_route_that_worked_is_remembered_by_the_page(self):
        """settings' community_route: the default is auto, and a saved route round-trips."""
        original = settings.SETTINGS_FILE
        settings.SETTINGS_FILE = Path(self.folder.name) / 'launcher.json'
        self.addCleanup(lambda: setattr(settings, 'SETTINGS_FILE', original))
        self.assertEqual(settings.load()['community_route'], 'auto')
        current = settings.load()
        current['community_route'] = 'LLKK'
        settings.save(current)
        self.assertEqual(settings.load()['community_route'], 'LLKK')


class TheFileFetch(unittest.TestCase):
    """fetch_file itself: the retry rule and the cancel checkpoints (no network —
    urlopen is faked)."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.dest = Path(self.folder.name) / 'pkg.zip'

    class FakeResponse:
        def __init__(self, body=b'zip', status=200, headers=None):
            self.status = status
            self.body = body
            self.headers = headers if headers is not None else {'Content-Length': str(len(body))}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n):
            out, self.body = self.body[:n], self.body[n:]
            return out

    def test_a_plain_download_lands_the_file(self):
        with unittest.mock.patch.object(urllib.request, 'urlopen',
                                        return_value=self.FakeResponse(b'hello')):
            path = community.fetch_file('https://x/y.zip', self.dest)
        self.assertEqual(path.read_bytes(), b'hello')
        self.assertFalse(self.dest.with_name(self.dest.name + '.part').exists())

    def test_a_cancel_after_the_connect_is_a_cancel_not_a_failure(self):
        state = {'given_up': False}
        def urlopen(request, timeout=None):
            state['given_up'] = True   # the player gives up while the connection is being made
            return self.FakeResponse(b'hello')
        with unittest.mock.patch.object(urllib.request, 'urlopen', side_effect=urlopen):
            with self.assertRaises(community.DownloadCancelled):
                community.fetch_file('https://x/y.zip', self.dest,
                                     cancelled=lambda: state['given_up'])
        self.assertFalse(self.dest.with_name(self.dest.name + '.part').exists())

    def test_a_cancel_between_the_attempts_is_a_cancel_not_a_failure(self):
        attempts = []
        def urlopen(request, timeout=None):
            attempts.append(request)
            raise urllib.error.URLError('refused')
        state = {'n': 0}
        def cancelled():
            state['n'] += 1
            return state['n'] > 1   # the player gives up before attempt two
        with unittest.mock.patch.object(urllib.request, 'urlopen', side_effect=urlopen):
            with self.assertRaises(community.DownloadCancelled):
                community.fetch_file('https://x/y.zip', self.dest, cancelled=cancelled)
        self.assertEqual(len(attempts), 1)   # the retry never ran


class TheImport(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name) / 'configs'
        self.work = Path(self.folder.name) / 'work'
        self.work.mkdir()

    def test_a_package_lands_as_the_community_config(self):
        package = make_package(self.work)
        result = community.import_package(package, self.root)
        self.assertEqual(result.result, 'parked')
        self.assertEqual(result.folder, f'{TID}--community')
        landed = self.root / f'{TID}--community'
        self.assertTrue((landed / 'manifest.json').is_file())
        self.assertTrue((landed / 'profile' / TID / 'game.tsv').is_file())
        # and the build page's selector sees it (config_store's per-game listing)
        self.assertEqual([c['name'] for c in config_store.list_configs(self.root, TID)],
                         [f'{TID}--community'])
        self.assertEqual(community.installed_tids(self.root), {TID})

    def test_the_same_content_changes_nothing(self):
        first = make_package(self.work, name='first')
        community.import_package(first, self.root)
        make_config_elsewhere = make_package(self.work, name='second')
        result = community.import_package(make_config_elsewhere, self.root)
        self.assertEqual(result.result, 'same')
        self.assertEqual(result.folder, f'{TID}--community')
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_a_taken_slot_is_a_conflict_until_the_player_says_replace(self):
        first = make_package(self.work, name='first',
                             files={f'profile/{TID}/game.tsv': b'old table\n'})
        community.import_package(first, self.root)
        second = make_package(self.work, name='second',
                              files={f'profile/{TID}/game.tsv': b'new table\n'})
        result = community.import_package(second, self.root)
        self.assertEqual(result.result, 'conflict')
        self.assertEqual((self.root / f'{TID}--community' / 'profile' / TID / 'game.tsv').read_bytes(),
                         b'old table\n')   # nothing moved
        result = community.import_package(second, self.root, replace=True)
        self.assertEqual(result.result, 'parked')
        self.assertEqual((self.root / f'{TID}--community' / 'profile' / TID / 'game.tsv').read_bytes(),
                         b'new table\n')

    def test_another_games_config_is_no_conflict(self):
        mine = make_package(self.work, name='mine', game=OTHER_TID)
        community.import_package(mine, self.root)
        result = community.import_package(make_package(self.work, name='theirs'), self.root)
        self.assertEqual(result.result, 'parked')
        self.assertEqual(community.installed_tids(self.root), {TID, OTHER_TID})

    def assert_rejected(self, package, needle):
        with self.assertRaises(ValueError) as caught:
            community.import_package(package, self.root)
        self.assertIn(needle, str(caught.exception))
        self.assertFalse(self.root.exists() and any(self.root.iterdir()))

    def test_a_key_never_rides_in_a_package(self):
        package = make_package(self.work, files={'profile/x/prod.keys': b'k',
                                                 f'profile/{TID}/game.tsv': b't\n'})
        self.assert_rejected(package, 'keys')

    def test_a_game_file_is_refused_by_suffix(self):
        package = make_package(self.work, files={f'profile/{TID}/base.nsp': b'x'})
        self.assert_rejected(package, 'game file')

    def test_a_game_file_is_refused_by_content(self):
        package = make_package(self.work,
                               files={f'profile/{TID}/innocent.tsv': b'PFS0' + b'\0' * 64})
        self.assert_rejected(package, 'game file')

    def test_a_path_that_escapes_is_refused(self):
        folder = self.work / 'evil-src'
        folder.mkdir()
        (folder / 'manifest.json').write_text(json.dumps({
            'schema': 'nx2a.config.v2', 'game': TID, 'title': 't',
            'files': {'profile/../../escape': '0' * 64}}), encoding='utf-8')
        package = self.work / 'evil.zip'
        with zipfile.ZipFile(package, 'w') as zf:
            zf.writestr('manifest.json', (folder / 'manifest.json').read_text(encoding='utf-8'))
            zf.writestr('profile/../../escape', 'x')
        self.assert_rejected(package, 'escape')

    def test_only_the_published_schema_is_accepted(self):
        package = make_package(self.work, schema='nx2a.config.v1')
        self.assert_rejected(package, 'schema')

    def test_a_digest_mismatch_is_refused(self):
        package = make_package(self.work, tamper=('overlay/nxnative/dm/host/hle.c', b'tampered\n'))
        self.assert_rejected(package, 'sha256')

    def test_a_listed_file_that_is_missing_is_refused(self):
        package = make_package(self.work)
        # rebuild the zip without one listed file
        stripped = self.work / 'stripped.zip'
        with zipfile.ZipFile(package) as zin, zipfile.ZipFile(stripped, 'w') as zout:
            for name in zin.namelist():
                if 'hle.c' not in name:
                    zout.writestr(name, zin.read(name))
        self.assert_rejected(stripped, 'not in the package')


class TheVersionHint(unittest.TestCase):
    def test_fits_app_mirrors_the_apps_rule(self):
        self.assertTrue(community.fits_app('0.4.1@99c66f25', '0.4.1'))
        self.assertTrue(community.fits_app('0.4.1@99c66f25', '0.4.1-alpha03'))
        self.assertFalse(community.fits_app('0.5.0@99c66f25', '0.4.1'))
        self.assertTrue(community.fits_app('', '0.4.1'))     # no version: no verdict
        self.assertTrue(community.fits_app('0.4.1@x', ''))   # no app version: no verdict


if __name__ == '__main__':
    unittest.main()
