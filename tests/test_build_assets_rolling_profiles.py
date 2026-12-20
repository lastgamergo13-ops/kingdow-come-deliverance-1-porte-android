"""The rolling profiles package (packaging/android-apk/build_assets.py --edge-ref): an edge build cuts a
second package beside the frozen one, from the edge ref's games tree (a superset - the edge config carries
no game profiles, so the edge line's new games reach the player only through it). Its receipt names the
edge ref's own commit and the edge tree's own profile list. A dev build or a main release skips it. The
refs live in a throwaway git repo the test builds, so the suite runs on any checkout."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location('phone_assets', ROOT / 'packaging/android-apk/build_assets.py')
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


class RollingProfilesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        self.repo.mkdir()
        self.env = dict(os.environ,
                        GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
        self.git('init', '-q')

    def git(self, *args):
        r = subprocess.run(['git', '-C', str(self.repo)] + list(args), capture_output=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr.decode(errors='replace'))
        return r.stdout.decode().strip()

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def a_repo(self):
        """A trunk commit (two games) and an edge commit over it (a third game, a porter change and the
        edge tree's own revision label), as the branches 'trunk' and 'edge'."""
        self.write('porter/__init__.py', "__version__ = '9.9.9'\n")
        self.write('porter/revision.py',
                   "PROFILES_REVISION = 7\nPROFILES_COMMIT = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'\n")
        self.write('nxnative/dm/games/0100AAAAAAAAAAAA/game.tsv', 'title_id\t0100AAAAAAAAAAAA\n')
        self.write('nxnative/dm/games/0100BBBBBBBBBBBB/game.tsv', 'title_id\t0100BBBBBBBBBBBB\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'trunk')
        self.git('branch', 'trunk')
        self.write('porter/pipeline.py', '# pipeline: edge\n')
        self.write('porter/revision.py',
                   "PROFILES_REVISION = 9\nPROFILES_COMMIT = 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'\n")
        self.write('nxnative/dm/games/0100CCCCCCCCCCCC/game.tsv', 'title_id\t0100CCCCCCCCCCCC\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'edge')
        self.git('branch', 'edge')

    def cut_frozen(self, out):
        """The frozen package, the way the build cuts it: from the payload ref's staged tree."""
        staging = assets.stage_ref('trunk', Path(self.temp.name) / 'staging', repo=self.repo)
        revision = staging / 'porter/revision.py'
        return assets.cut_profiles(staging / 'nxnative/dm/games', out,
                                   revision=revision if revision.is_file() else None)

    def test_the_rolling_package_is_cut_from_the_edge_tree(self):
        self.a_repo()
        out = Path(self.temp.name) / 'out'
        work = Path(self.temp.name) / 'work'
        frozen_manifest, frozen_path = self.cut_frozen(out)
        rolling = assets.cut_rolling_profiles('trunk', 'edge', out, work, repo=self.repo)
        self.assertIsNotNone(rolling)
        rolling_manifest, rolling_path = rolling
        edge_commit = self.git('rev-parse', 'edge')
        # the name says it is the rolling one, and carries the edge tree's own revision and commit
        self.assertEqual(rolling_path.name, f'nx2arm-profiles-rolling-r9-{edge_commit[:8]}.zip')
        self.assertNotIn('rolling', frozen_path.name)
        # the receipt names the edge ref's commit (not the upstream sync the revision file records)
        # and the edge tree's own profile list: a superset of the frozen one
        self.assertEqual(rolling_manifest['revision'], 9)
        self.assertEqual(rolling_manifest['commit'], edge_commit)
        self.assertEqual(rolling_manifest['ids'], ['0100AAAAAAAAAAAA', '0100BBBBBBBBBBBB', '0100CCCCCCCCCCCC'])
        self.assertEqual(frozen_manifest['ids'], ['0100AAAAAAAAAAAA', '0100BBBBBBBBBBBB'])
        self.assertTrue(set(frozen_manifest['ids']) < set(rolling_manifest['ids']))
        # the manifest inside the package says the same as the receipt beside it
        with zipfile.ZipFile(rolling_path) as zf:
            inner = json.loads(zf.read('manifest.json'))
        self.assertEqual(inner['commit'], edge_commit)
        self.assertEqual(inner['ids'], rolling_manifest['ids'])
        # the two receipts sit beside the two packages, each naming its own
        self.assertEqual(json.loads((out / 'profiles.json').read_text())['commit'],
                         'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')
        self.assertEqual(json.loads((out / 'profiles-rolling.json').read_text())['commit'], edge_commit)
        # the staged edge games tree is half a gigabyte of shader tables: cut, not kept
        self.assertFalse((work / 'edge-games').exists())

    def test_a_dev_build_cuts_no_rolling_package(self):
        """No --payload-ref: the payload is the checkout itself, the rolling tree would be the frozen tree."""
        self.a_repo()
        out = Path(self.temp.name) / 'out'
        self.assertIsNone(assets.cut_rolling_profiles('', 'edge', out, Path(self.temp.name) / 'work',
                                                      repo=self.repo))
        self.assertEqual(list(out.glob('*.zip')), [])

    def test_an_edge_tree_that_is_the_payload_tree_cuts_no_rolling_package(self):
        """A main release: the tag is the frozen trunk's commit, the second zip would be a copy."""
        self.a_repo()
        self.git('checkout', '-q', '-b', 'edge-no-game', 'trunk')
        self.write('porter/pipeline.py', '# pipeline: trunk, one fix that is not a game\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'no new game')
        out = Path(self.temp.name) / 'out'
        self.assertIsNone(assets.cut_rolling_profiles('trunk', 'edge-no-game', out,
                                                      Path(self.temp.name) / 'work', repo=self.repo))
        self.assertEqual(list(out.glob('*.zip')), [])

    def test_an_edge_ref_that_is_not_there_cuts_no_rolling_package(self):
        """A tag checkout has no branches: the skip is said, the build does not stop."""
        self.a_repo()
        out = Path(self.temp.name) / 'out'
        self.assertIsNone(assets.cut_rolling_profiles('trunk', 'no-such-ref', out,
                                                      Path(self.temp.name) / 'work', repo=self.repo))
        self.assertEqual(list(out.glob('*.zip')), [])

    def test_an_edge_ref_without_a_games_tree_cuts_no_rolling_package(self):
        self.write('porter/__init__.py', "__version__ = '9.9.9'\n")
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'no games yet')
        self.git('branch', 'bare')
        self.write('nxnative/dm/games/0100AAAAAAAAAAAA/game.tsv', 'title_id\t0100AAAAAAAAAAAA\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'trunk')
        self.git('branch', 'trunk')
        out = Path(self.temp.name) / 'out'
        self.assertIsNone(assets.cut_rolling_profiles('trunk', 'bare', out,
                                                      Path(self.temp.name) / 'work', repo=self.repo))
        self.assertEqual(list(out.glob('*.zip')), [])

    def test_an_annotated_tag_as_the_edge_ref_names_the_commit(self):
        """A release build may pass a tag: the receipt and the name carry the commit, not the tag object."""
        self.a_repo()
        self.git('tag', '-a', 'v9.9.9-edge', '-m', 'the edge release', 'edge')
        out = Path(self.temp.name) / 'out'
        rolling = assets.cut_rolling_profiles('trunk', 'v9.9.9-edge', out, Path(self.temp.name) / 'work',
                                              repo=self.repo)
        self.assertIsNotNone(rolling)
        manifest, path = rolling
        edge_commit = self.git('rev-parse', 'edge^{commit}')
        self.assertNotEqual(edge_commit, self.git('rev-parse', 'v9.9.9-edge'))   # the tag object is another hash
        self.assertEqual(manifest['commit'], edge_commit)
        self.assertEqual(path.name, f'nx2arm-profiles-rolling-r9-{edge_commit[:8]}.zip')

    def test_the_frozen_package_keeps_its_name_and_receipt(self):
        """The new parameters change nothing on the frozen path: same name shape, same receipt."""
        self.a_repo()
        out = Path(self.temp.name) / 'out'
        manifest, path = self.cut_frozen(out)
        self.assertEqual(path.name, 'nx2arm-profiles-r7-aaaaaaaa.zip')
        self.assertEqual(manifest['revision'], 7)
        self.assertEqual(manifest['commit'], 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')
        self.assertTrue((out / 'profiles.json').is_file())
        self.assertFalse((out / 'profiles-rolling.json').exists())


if __name__ == '__main__':
    unittest.main()
