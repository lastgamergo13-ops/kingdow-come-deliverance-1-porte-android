"""The payload's dual-source build (packaging/android-apk/build_assets.py --payload-ref): the tool tree
and the game profiles are materialized from the given ref (git archive), not from the checkout, so a
build on the edge line still ships the frozen trunk's payload. The refs live in a throwaway git repo
the test builds, so the suite runs on any checkout."""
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


class PayloadRefTest(unittest.TestCase):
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
        """A trunk commit and an edge commit over it, as the branches 'trunk' and 'edge'."""
        self.write('porter/__init__.py', "__version__ = '9.9.9'\n")
        self.write('porter/pipeline.py', '# pipeline: trunk\n')
        self.write('nxnative/dm/android/tools/spv_post.py', '# spv_post: trunk\n')
        self.write('nxnative/dm/games/0100AAAAAAAAAAAA/game.tsv', 'title_id\t0100AAAAAAAAAAAA\n')
        self.write('nxnative/dm/games/0100BBBBBBBBBBBB/game.tsv', 'title_id\t0100BBBBBBBBBBBB\n')
        self.write('nxnative/dm/games/game.py', '# the profile loader\n')
        self.write('phone_tools/mem.py', '# mem: trunk\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'trunk')
        self.git('branch', 'trunk')
        self.write('porter/pipeline.py', '# pipeline: edge\n')
        self.write('nxnative/dm/games/0100CCCCCCCCCCCC/game.tsv', 'title_id\t0100CCCCCCCCCCCC\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'edge')
        self.git('branch', 'edge')

    def test_the_staging_holds_the_refs_tree_not_the_checkouts(self):
        self.a_repo()
        staging = assets.stage_ref('trunk', Path(self.temp.name) / 'staging', repo=self.repo)
        self.assertEqual((staging / 'porter/pipeline.py').read_text(), '# pipeline: trunk\n')
        self.assertEqual((staging / 'nxnative/dm/android/tools/spv_post.py').read_text(), '# spv_post: trunk\n')
        self.assertEqual((staging / 'phone_tools/mem.py').read_text(), '# mem: trunk\n')
        # the games travel too (the profiles package is cut from the staging)
        self.assertTrue((staging / 'nxnative/dm/games/0100AAAAAAAAAAAA/game.tsv').is_file())
        self.assertFalse((staging / 'nxnative/dm/games/0100CCCCCCCCCCCC').exists())

    def test_the_tool_tree_staged_from_the_ref_keeps_the_profiles_out(self):
        """The combination the build runs: stage_ref + copy_tree - the tool tree holds the ref's tools,
        never its profiles (those are the package's)."""
        self.a_repo()
        staging = assets.stage_ref('trunk', Path(self.temp.name) / 'staging', repo=self.repo)
        tool = Path(self.temp.name) / 'tool'
        for name in assets.KEEP:
            assets.copy_tree(staging / name, tool / name, skip=assets.TOOL_SKIP)
        self.assertEqual((tool / 'porter/pipeline.py').read_text(), '# pipeline: trunk\n')
        # the profiles do not travel in the tool tree (they are the package's); the tools that read them do
        games = tool / 'nxnative/dm/games'
        self.assertEqual([p.name for p in games.rglob('*') if p.is_dir()], [])
        self.assertEqual((games / 'game.py').read_text(), '# the profile loader\n')

    def test_a_ref_without_phone_tools_is_still_a_source(self):
        self.write('porter/__init__.py', "__version__ = '9.9.9'\n")
        self.write('nxnative/dm/hle.c', 'int hle;\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'trunk')
        self.git('branch', 'trunk')
        staging = assets.stage_ref('trunk', Path(self.temp.name) / 'staging', repo=self.repo)
        self.assertTrue((staging / 'porter/__init__.py').is_file())
        self.assertFalse((staging / 'phone_tools').exists())

    def test_an_unknown_ref_stops_the_build(self):
        self.a_repo()
        with self.assertRaises(SystemExit):
            assets.stage_ref('no-such-ref', Path(self.temp.name) / 'staging', repo=self.repo)

    def test_a_ref_without_the_tool_tree_stops_the_build(self):
        self.write('docs/guide.md', 'guide\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'docs only')
        self.git('branch', 'docs')
        with self.assertRaises(SystemExit):
            assets.stage_ref('docs', Path(self.temp.name) / 'staging', repo=self.repo)

    def test_the_profiles_label_is_the_source_trees_own(self):
        """cut_profiles' revision override: the package's manifest says what the source tree's
        porter/revision.py says, not what this checkout's says."""
        games = Path(self.temp.name) / 'games'
        (games / '0100AAAAAAAAAAAA').mkdir(parents=True)
        (games / '0100AAAAAAAAAAAA/game.tsv').write_text('title_id\t0100AAAAAAAAAAAA\n')
        revision = Path(self.temp.name) / 'revision.py'
        revision.write_text("PROFILES_REVISION = 7\nPROFILES_COMMIT = '0123456789abcdef0123456789abcdef01234567'\n")
        out = Path(self.temp.name) / 'out'
        manifest, path = assets.cut_profiles(games, out, revision=revision)
        self.assertEqual(manifest['revision'], 7)
        self.assertEqual(manifest['commit'], '0123456789abcdef0123456789abcdef01234567')
        self.assertEqual(manifest['count'], 1)
        self.assertIn('r7-01234567', path.name)
        with zipfile.ZipFile(path) as zf:
            inner = json.loads(zf.read('manifest.json'))
        self.assertEqual(inner['revision'], 7)
        self.assertEqual(inner['commit'], '0123456789abcdef0123456789abcdef01234567')

    def test_without_a_revision_the_checkouts_label_stays(self):
        games = Path(self.temp.name) / 'games'
        (games / '0100AAAAAAAAAAAA').mkdir(parents=True)
        (games / '0100AAAAAAAAAAAA/game.tsv').write_text('title_id\t0100AAAAAAAAAAAA\n')
        manifest, _ = assets.cut_profiles(games, Path(self.temp.name) / 'out')
        from porter.revision import PROFILES_REVISION, PROFILES_COMMIT
        self.assertEqual(manifest['revision'], PROFILES_REVISION)
        self.assertEqual(manifest['commit'], PROFILES_COMMIT)


if __name__ == '__main__':
    unittest.main()
