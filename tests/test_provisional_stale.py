import importlib.util
import pathlib
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'nxnative'))
sys.path.insert(0, str(REPO / 'nxnative' / 'scripts'))
from dm.games import game as gamemod

spec = importlib.util.spec_from_file_location('build_ipa_from_nsp', REPO / 'nxnative' / 'scripts' / 'build_ipa_from_nsp.py')
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class ProvisionalStaleTests(unittest.TestCase):
    def _make_profile(self, root: pathlib.Path, pkg_ver='v1', shader_vers='v1'):
        gdir = root / '01000A4019FA2000'
        gdir.mkdir(parents=True, exist_ok=True)
        (gdir / 'game.tsv').write_text(
            'id\t01000A4019FA2000\n'
            'name\tTest Game\n'
            f'package\t{pkg_ver}\n'
            f'shader_versions\t{shader_vers}\n'
            'builds\tv0:0000000000000000:1.0.0\tv1:1111111111111111:1.0.1\n'
        )
        return gdir

    def test_stale_when_cached_update_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = self._make_profile(pathlib.Path(tmp), pkg_ver='v1', shader_vers='v1')
            fam = {'base': pathlib.Path(tmp) / 'base.nsp', 'updates': [], 'dlc': []}
            self.assertEqual(mod.provisional_stale(gdir, fam, gamemod), ['v1'])

    def test_stale_when_update_version_changes_v1_to_v17(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = self._make_profile(pathlib.Path(tmp), pkg_ver='v1', shader_vers='v1')
            fam = {'base': pathlib.Path(tmp) / 'base.nsp', 'updates': [(17, pathlib.Path(tmp) / 'upd[v17].nsp')], 'dlc': []}
            self.assertEqual(mod.provisional_stale(gdir, fam, gamemod), ['v1'])

    def test_fresh_when_cached_update_still_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = self._make_profile(pathlib.Path(tmp), pkg_ver='v1', shader_vers='v1')
            fam = {'base': pathlib.Path(tmp) / 'base.nsp', 'updates': [(1, pathlib.Path(tmp) / 'upd[v1].nsp')], 'dlc': []}
            self.assertEqual(mod.provisional_stale(gdir, fam, gamemod), [])

    def test_missing_profile_dir_is_not_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = pathlib.Path(tmp) / '01000A4019FA2000'
            fam = {'base': pathlib.Path(tmp) / 'base.nsp', 'updates': [], 'dlc': []}
            self.assertEqual(mod.provisional_stale(gdir, fam, gamemod), [])


if __name__ == '__main__':
    unittest.main()
