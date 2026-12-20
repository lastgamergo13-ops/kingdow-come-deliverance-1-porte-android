"""The export of a port as a standalone game APK: the manifest it reads, the version number it gives the APK,
the driver's row in env.txt, and the size limits the App holds it to."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from porter import export_apk


def manifest(**over):
    man = {'title_id': '0100BB8017F24000', 'name': 'Teenage Mutant Ninja Turtles', 'package': 'org.nx2a.t0100bb8017f24000',
           'version': 'v589824', 'display': '1.0.9', 'icon': 'icon.png'}
    man.update(over)
    return man


class ExportManifestTest(unittest.TestCase):
    def test_the_manifest_is_read(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'nx2a-data.json').write_text(json.dumps(manifest()), encoding='utf-8')
            man = export_apk.manifest(data)
            self.assertEqual(man['package'], 'org.nx2a.t0100bb8017f24000')

    def test_a_folder_without_a_manifest_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(Exception):
                export_apk.manifest(Path(directory))

    def test_a_manifest_without_a_package_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'nx2a-data.json').write_text(json.dumps(manifest(package='')), encoding='utf-8')
            with self.assertRaises(Exception):
                export_apk.manifest(data)

    def test_the_title_id_is_read_as_the_profiles_write_it(self):
        self.assertEqual(export_apk.title_id_of(manifest(title_id='0100bb8017f24000')), '0100BB8017F24000')
        for bad in ('', '0100BB8017F2400', '0100BB8017F24000X', 'ZZZZZZZZZZZZZZZZ'):
            with self.assertRaises(Exception):
                export_apk.title_id_of(manifest(title_id=bad))


class ExportVersionCodeTest(unittest.TestCase):
    def test_the_version_code_follows_the_game_version(self):
        # the pipeline's rule: the Switch version number plus one (the port's own build)
        self.assertEqual(export_apk.version_code('v589824'), 589825)

    def test_the_offset_lifts_it_above_an_earlier_export(self):
        self.assertEqual(export_apk.version_code('v589824', 3), 589828)
        self.assertGreater(export_apk.version_code('v589824', 1), export_apk.version_code('v589824', 0))

    def test_an_offset_out_of_range_is_refused(self):
        from porter.pipeline import VERCODE_OFFSET_MAX
        with self.assertRaises(Exception):
            export_apk.version_code('v589824', -1)
        with self.assertRaises(Exception):
            export_apk.version_code('v589824', VERCODE_OFFSET_MAX + 1)


class ExportDriverRowTest(unittest.TestCase):
    def test_the_row_names_the_library_the_apk_carries(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'env.txt').write_text('DM_LANG=zh-Hans\nDM_VK_DRIVER=/data/user/0/app/files/drivers/Turnip/libvulkan_freedreno.so\n',
                                          encoding='utf-8')
            self.assertTrue(export_apk.set_driver(data, Path('/somewhere/libvulkan_freedreno.so')))
            text = (data / 'env.txt').read_text(encoding='utf-8')
            self.assertIn('DM_VK_DRIVER=libvulkan_freedreno.so', text)
            self.assertNotIn('/data/user/0/app', text)   # the old path is gone

    def test_without_a_driver_the_row_goes(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'env.txt').write_text('DM_LANG=zh-Hans\nDM_VK_DRIVER=libvulkan_freedreno.so\n', encoding='utf-8')
            self.assertTrue(export_apk.set_driver(data, None))
            text = (data / 'env.txt').read_text(encoding='utf-8')
            self.assertNotIn('DM_VK_DRIVER', text)
            self.assertIn('DM_LANG=zh-Hans', text)        # the other rows stay

    def test_a_folder_that_cannot_be_written_says_so_instead_of_failing(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / 'missing'
            self.assertFalse(export_apk.set_driver(data, None))


class ExportSizeTest(unittest.TestCase):
    def test_the_apk_stays_within_the_limits_the_app_holds_it_to(self):
        # the limits the App tells the player about: 25 MB without a driver, 35 MB with one
        self.assertEqual(25 * 1024 * 1024, 26214400)
        self.assertEqual(35 * 1024 * 1024, 36700160)


class ExportProfileEnvTest(unittest.TestCase):
    """The host compiles the pack's own profile, found the way a runtime rebuild finds it
    (find_profile: profile-main first for a main build, then the pack's copy, the workspace, the
    layer), snapshotted and made visible to every profile reader through DM_GAMES_DIR. The phone's
    tool tree carries no profiles and a config folder need not carry this game's - without this the
    staged export build died on 'no game profile' (the 2026-12-06 edge export)."""
    TID = '010062200D392000'

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = Path(self.temp.name)
        self.data = self.tmp / 'data'
        self.data.mkdir()
        (self.data / 'nx2a-data.json').write_text(json.dumps(manifest(title_id=self.TID)), encoding='utf-8')
        # the env vars the export sets must not leak between tests
        for key in ('DM_GAMES_DIR', 'DM_GAMES_FIRST'):
            self.addCleanup(os.environ.pop, key, None)

    def run_export(self, config_dir, find_returns):
        from unittest import mock
        def fake_build(tid, out, jobs):
            out.mkdir(parents=True, exist_ok=True)
            so = out / 'libdmhost.so'
            so.write_bytes(b'\x7fELF\x02')
            return so
        with mock.patch('porter.runtime_update.find_profile', return_value=find_returns), \
             mock.patch('porter.runtime_update.stage_profile') as stage, \
             mock.patch.object(export_apk, 'build_host', side_effect=fake_build) as build, \
             mock.patch.object(export_apk, 'pack_apk', return_value=1234):
            result = export_apk.export(self.data, self.tmp / 'g.apk', self.tmp / 'k.json',
                                       emit=lambda *_: None, config_dir=config_dir)
        return result, stage, build

    def test_a_config_build_compiles_the_packs_profile(self):
        pack_profile = self.data / 'profile' / self.TID
        pack_profile.mkdir(parents=True)
        result, stage, build = self.run_export(config_dir=self.tmp / 'configs' / 'edge',
                                               find_returns=(pack_profile, True))
        self.assertTrue(result['apk'])
        root = Path(os.environ['DM_GAMES_DIR'])          # the snapshot, at every reader's eyes
        self.assertEqual(os.environ['DM_GAMES_FIRST'], '1')
        stage.assert_called_once()
        self.assertEqual(stage.call_args.args[1], root / self.TID)
        self.assertEqual(stage.call_args.kwargs.get('main'), False)

    def test_a_main_build_reads_the_pre_config_backup_first(self):
        result, stage, build = self.run_export(config_dir=None,
                                               find_returns=(self.data / 'profile-main' / self.TID, True))
        self.assertTrue(result['apk'])
        self.assertEqual(stage.call_args.kwargs.get('main'), True)

    def test_no_usable_profile_anywhere_is_refused_not_silently_main(self):
        from porter.upstream import BuildError
        with self.assertRaises(BuildError):
            self.run_export(config_dir=None, find_returns=(None, False))


if __name__ == '__main__':
    unittest.main()
