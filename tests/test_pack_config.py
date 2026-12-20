"""The pack's config binding: the port records what it was built from (a config folder, or main),
a rebuild resolves that record (switchable, a deleted record errors instead of silently falling back),
and a config build compiles a staged copy - the tool tree is never touched."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from porter import config_store  # noqa: E402
from porter.phone_cli import _resolve_config  # noqa: E402
from porter.runtime_update import CONFIG_APPLIED, built_from_record  # noqa: E402

TID = '0100AAAA00000000'


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = Path(self.temp.name)
        self.configs = self.tmp / 'configs'
        self.configs.mkdir()
        self.env = mock.patch.dict(os.environ, {'NX2A_CONFIGS': str(self.configs)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.folder = config_store.new_config(self.configs, TID, title='攻关', source='local',
                                              label='20261201-153000')

    def test_no_choice_uses_the_recorded_config(self):
        man = {'built_from': {'kind': 'config', 'folder': self.folder.name}}
        self.assertEqual(_resolve_config('', man), self.folder)

    def test_no_choice_and_a_main_record_is_main(self):
        self.assertIsNone(_resolve_config('', {'built_from': {'kind': 'main'}}))
        self.assertIsNone(_resolve_config('', {}))   # a pack from before configs

    def test_main_choice_wins_over_the_record(self):
        man = {'built_from': {'kind': 'config', 'folder': self.folder.name}}
        self.assertIsNone(_resolve_config('main', man))

    def test_an_explicit_folder_wins(self):
        self.assertEqual(_resolve_config(self.folder.name, {}), self.folder)

    def test_the_global_edge_folder_resolves_by_its_plain_name(self):
        # the app offers the global config as the literal folder name 'edge': an explicit choice
        # and a pack's recorded built_from both resolve to configs/edge like any other folder
        edge = self.configs / 'edge'
        edge.mkdir()
        self.assertEqual(_resolve_config('edge', {}), edge)
        self.assertEqual(_resolve_config('', {'built_from': {'kind': 'config', 'folder': 'edge'}}), edge)

    def test_a_deleted_record_errors_instead_of_falling_back(self):
        man = {'built_from': {'kind': 'config', 'folder': f'{TID}--19990101-000000'}}
        with self.assertRaises(ValueError):
            _resolve_config('', man)

    def test_built_from_record_follows_the_env(self):
        self.assertEqual(built_from_record(), {'kind': 'main'})
        with mock.patch.dict(os.environ, {CONFIG_APPLIED: self.folder.name}, clear=False):
            rec = built_from_record()
        self.assertEqual(rec['kind'], 'config')
        self.assertEqual(rec['folder'], self.folder.name)
        self.assertEqual(rec['title'], '攻关')
        self.assertEqual(rec['digest'], config_store.config_digest(self.folder))


class DatapackRecordTest(unittest.TestCase):
    def test_the_pack_manifest_carries_built_from(self):
        from porter import datapack

        class Profile:   # the bits datapack.build reads
            id = TID
            name = 'g'
            package = 'com.example.g'
            env = []
            settings = {}
            requires = []

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dst = Path(tmp.name) / 'pack'
        record = {'kind': 'config', 'folder': f'{TID}--20261201-153000', 'title': '攻关', 'digest': 'abc'}
        datapack.build(dst, profile=Profile(), version='v1', display='g', patched=[],
                       romfs=[], shaders=[], built_from=record)
        man = json.loads((dst / 'nx2a-data.json').read_text())
        self.assertEqual(man['built_from'], record)
        # and a pack built on main carries the main record
        dst2 = Path(tmp.name) / 'pack2'
        datapack.build(dst2, profile=Profile(), version='v1', display='g', patched=[],
                       romfs=[], shaders=[], built_from={'kind': 'main'})
        self.assertEqual(json.loads((dst2 / 'nx2a-data.json').read_text())['built_from'], {'kind': 'main'})


class StagedRebuildTest(unittest.TestCase):
    """rebuild() with a config: the compile runs in a staged copy (mocked build), the tool tree is
    byte-identical afterwards, and the manifest's built_from follows the config."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = Path(self.temp.name)
        self.tool = self.tmp / 'tool'
        (self.tool / 'nxnative/dm/games').mkdir(parents=True)
        (self.tool / 'nxnative/dm/android').mkdir(parents=True)
        (self.tool / 'nxnative/dm/android/gfx.c').write_text('int gfx;\n')
        hooks = self.tool / 'tools/adrenotools'
        hooks.mkdir(parents=True)
        for name in ('libhook_impl.so', 'libmain_hook.so', 'libfile_redirect_hook.so', 'libgsl_alloc_hook.so'):
            (hooks / name).write_text('hook\n')
        self.configs = self.tmp / 'configs'
        self.configs.mkdir()
        self.env = mock.patch.dict(os.environ, {'NX2A_REPO': str(self.tool),
                                                'NX2A_CONFIGS': str(self.configs),
                                                'NX2A_WORK': str(self.tmp / 'work')}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.folder = config_store.new_config(self.configs, TID, title='攻关', source='local',
                                              label='20261201-153000')
        (self.folder / 'overlay/nxnative/dm/android').mkdir(parents=True)
        (self.folder / 'overlay/nxnative/dm/android/gfx.c').write_text('int gfx; // fixed\n')
        (self.folder / 'profile' / TID).mkdir(parents=True, exist_ok=True)
        (self.folder / 'profile' / TID / 'game.tsv').write_text('name\tt\n')
        (self.folder / 'profile' / TID / 'android.tsv').write_text('x\ty\n')
        config_store.record_files(self.folder, tool=self.tool)
        self.pack = self.tmp / 'pack'
        self.pack.mkdir()
        (self.pack / 'nx2a-data.json').write_text(json.dumps({'title_id': TID, 'name': 'g'}))

    def test_the_build_runs_in_a_staged_copy(self):
        from porter import runtime_update
        seen = {}

        def fake_args(title_id, output, jobs=None, dm=None):
            seen['dm'] = dm
            return ['true']   # no compile: the fake Popen below writes the host

        class FakePopen:
            def __init__(self, args, **kw):
                out = Path(args_output[0])
                out.parent.mkdir(parents=True, exist_ok=True)
                # a minimal ARM64 ELF header, as the real build would produce
                out.write_bytes(b'\x7fELF\x02' + b'\0' * 13 + (183).to_bytes(2, 'little') + b'\0' * 100)
                self.stdout = iter([])
                self.returncode = 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def wait(self):
                return 0

        args_output = []

        def spy_args(title_id, output, jobs=None, dm=None):
            args_output.append(str(output / 'libdmhost.so'))
            # the stage exists only while the build runs: look at it now
            seen['staged_gfx'] = (dm / 'android/gfx.c').read_text()
            seen['staged_dm'] = dm
            return fake_args(title_id, output, jobs, dm)

        before = (self.tool / 'nxnative/dm/android/gfx.c').read_bytes()
        with mock.patch.object(runtime_update, 'build_args', spy_args), \
             mock.patch.object(runtime_update.subprocess, 'Popen', FakePopen), \
             mock.patch.object(runtime_update, 'profile_fingerprint', lambda d, dm=None: 'fp'), \
             mock.patch.dict(os.environ, {CONFIG_APPLIED: self.folder.name}, clear=False):
            runtime_update.rebuild(self.pack, config_dir=self.folder, emit=lambda *a: None)
        # the compile saw the staged tree with the overlay laid over it
        self.assertNotEqual(seen['staged_dm'], runtime_update.DM)
        self.assertEqual(seen['staged_gfx'], 'int gfx; // fixed\n')
        # the tool tree is byte-identical, the staging is gone
        self.assertEqual((self.tool / 'nxnative/dm/android/gfx.c').read_bytes(), before)
        self.assertEqual([p for p in (self.tmp / 'work').rglob('nx2a-build-*')], [])
        # the manifest records the config
        man = json.loads((self.pack / 'nx2a-data.json').read_text())
        self.assertEqual(man['built_from']['kind'], 'config')
        self.assertEqual(man['built_from']['folder'], self.folder.name)


class ExportApkConfigTest(unittest.TestCase):
    """export-apk compiles the host with the pack's recorded config (the player's last pick - the
    game they play): a config pack stages and re-execs before any build, main and an already-staged
    process run as they are, an explicit --config wins over the record, and a gone record refuses
    instead of silently falling back to main."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmp = Path(self.temp.name)
        self.configs = self.tmp / 'configs'
        self.configs.mkdir()
        self.data = self.tmp / 'data'
        self.data.mkdir()
        self.env = mock.patch.dict(os.environ, {'NX2A_CONFIGS': str(self.configs)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.folder = config_store.new_config(self.configs, TID, title='攻关', source='local',
                                              label='20261206-120000')

    def write_pack(self, built_from):
        (self.data / 'nx2a-data.json').write_text(json.dumps({'title_id': TID, 'built_from': built_from}))

    def run_cmd(self, extra=(), staged=False):
        """cmd_export_apk with the staging and the export mocked out (a real re-exec never returns).
        → (exit code, the re-exec mock, the export mock)"""
        from porter import phone_cli
        argv = ['export-apk', str(self.data), '--out', str(self.tmp / 'g.apk'),
                '--key', str(self.tmp / 'k.json'), '--progress', 'lines'] + list(extra)
        if staged:
            env = {**os.environ, 'NX2A_STAGED_TREE': str(self.tmp / 'stage')}
        else:
            env = {k: v for k, v in os.environ.items() if k != 'NX2A_STAGED_TREE'}
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(phone_cli, '_staged_reexec') as reexec, \
             mock.patch('porter.export_apk.export', return_value={'apk': 'g.apk'}) as ex:
            code = phone_cli.cmd_export_apk(phone_cli._parser().parse_args(argv))
        return code, reexec, ex

    def test_a_config_pack_reexecs_into_the_stage(self):
        self.write_pack({'kind': 'config', 'folder': self.folder.name})
        code, reexec, ex = self.run_cmd()
        self.assertEqual(code, 0)
        reexec.assert_called_once_with(self.folder)   # the stage, not the bare tree
        ex.assert_called_once()

    def test_a_main_pack_builds_on_the_bare_tree(self):
        self.write_pack({'kind': 'main'})
        code, reexec, ex = self.run_cmd()
        self.assertEqual(code, 0)
        reexec.assert_not_called()
        ex.assert_called_once()

    def test_an_already_staged_process_never_reexecs_again(self):
        # the re-exec'd round: same command, the stage in the env - staging again would loop
        self.write_pack({'kind': 'config', 'folder': self.folder.name})
        code, reexec, ex = self.run_cmd(staged=True)
        self.assertEqual(code, 0)
        reexec.assert_not_called()
        ex.assert_called_once()

    def test_an_explicit_config_wins_over_the_record(self):
        self.write_pack({'kind': 'config', 'folder': self.folder.name})
        code, reexec, ex = self.run_cmd(['--config', 'main'])
        self.assertEqual(code, 0)
        reexec.assert_not_called()
        ex.assert_called_once()

    def test_a_gone_config_refuses_instead_of_falling_back(self):
        self.write_pack({'kind': 'config', 'folder': f'{TID}--19990101-000000'})
        code, reexec, ex = self.run_cmd()
        self.assertEqual(code, 1)
        reexec.assert_not_called()
        ex.assert_not_called()


if __name__ == '__main__':
    unittest.main()
