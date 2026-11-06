"""No-device regression checks for command routing and install auditing."""
import importlib.util
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT/path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


WIN = load('win_entry', 'windows/run.py')
WSL = load('wsl_entry', 'wsl/run.py')
AUDIT = load('asset_audit', 'simulation/shared/sg100/check_install.py')


class EntryPoints(unittest.TestCase):
    def test_hardware_release_inventory_is_complete(self):
        root=ROOT/'practical_operation'
        manifest=json.loads((root/'checksums.json').read_text())
        self.assertNotIn('math_validation.json', manifest['files'])
        for name, digest in manifest['files'].items():
            with self.subTest(path=name):
                self.assertEqual(hashlib.sha256((root/name).read_bytes()).hexdigest(), digest)

    def plan(self, module, args):
        return module.plans(module.parser().parse_args(args))

    def test_sim_hand_routing(self):
        for side in ['left', 'right', 'both']:
            wcwd, wcmd = self.plan(WIN, ['sim', '--sdk-root', 'sdk with spaces', '--hands', side])[0]
            lcwd, lcmd = self.plan(WSL, ['sim', '--hand', side])[0]
            self.assertEqual(wcwd, ROOT/'simulation/shared/manus')
            self.assertEqual(lcwd, ROOT/'simulation/shared/sg100')
            self.assertEqual(wcmd[wcmd.index('--hands')+1], side)
            self.assertEqual(lcmd[lcmd.index('--hand')+1], side)
            self.assertNotIn('--execute', wcmd)

    def test_hardware_tests_cover_current_ik_policy(self):
        commands = self.plan(WIN, ['hardware', 'test'])
        self.assertEqual([Path(cmd[-1]).name for _, cmd in commands],
                         ['test_constrained.py', 'test_j2_bound.py', 'test_no_pinch.py', 'test_report.py'])

    def test_paired_ports(self):
        _, w = self.plan(WIN, ['sim', '--sdk-root', 'sdk', '--angle-port', '6105', '--skeleton-port', '6106'])[0]
        _, l = self.plan(WSL, ['sim', '--angle-port', '6105', '--skeleton-port', '6106'])[0]
        self.assertEqual(w[w.index('--port')+1], l[l.index('--skeleton-port')+1])
        self.assertEqual(w[w.index('--angle-port')+1], l[l.index('--angle-port')+1])

    def test_visual_selection_for_each_hand(self):
        for hand in ['left', 'right', 'both']:
            for visual in ['original', 'lite']:
                _, cmd = self.plan(WSL, ['sim', '--hand', hand, '--visual', visual])[0]
                self.assertEqual(cmd[cmd.index('--visual')+1], visual)
        _, cmd = self.plan(WSL, ['sim'])[0]
        self.assertEqual(cmd[cmd.index('--visual')+1], 'original')

    def test_hardware_preview_and_continuous(self):
        _, cmd = self.plan(WIN, ['hardware', 'control', '--sdk-root', 'sdk'])[0]
        self.assertNotIn('--execute', cmd)
        self.assertEqual(cmd[cmd.index('--seconds')+1], '0')
        self.assertEqual(cmd[cmd.index('--config')+1], str(ROOT/'practical_operation/right_hand_constrained.json'))
        for seconds in ['-1', 'nan', 'inf', '0.5', '601']:
            with self.assertRaises(ValueError):
                self.plan(WIN, ['hardware', 'control', '--sdk-root', 'sdk', '--seconds', seconds])

    def test_hardware_explicit_execution(self):
        with self.assertRaises(ValueError):
            self.plan(WIN, ['hardware', 'control', '--sdk-root', 'sdk', '--execute'])
        _, cmd = self.plan(WIN, ['hardware', 'control', '--sdk-root', 'sdk', '--near-neutral', '--execute'])[0]
        self.assertIn('--execute', cmd)
        self.assertIn('--near-neutral', cmd)

    def test_hardware_pairing(self):
        plans = [self.plan(WIN, ['hardware', action, '--sdk-root', 'sdk', '--config', 'my config.json', '--udp-port', '6109'])[0][1]
                 for action in ['sender', 'control']]
        self.assertEqual(plans[0][plans[0].index('--config')+1], plans[1][plans[1].index('--config')+1])
        self.assertEqual(plans[0][plans[0].index('--port')+1], plans[1][plans[1].index('--udp-port')+1])

    def test_paths_resolved_before_child_cwd(self):
        _, cmd = self.plan(WSL, ['replay', 'recordings/my session', '--output', 'videos/my clip.mp4'])[0]
        self.assertIn(str(Path('recordings/my session').resolve()), cmd)
        self.assertIn(str(Path('videos/my clip.mp4').resolve()), cmd)
        self.assertNotIn('--distance', cmd)  # Keep dual-hand recorded camera distance.

    def test_dry_run_from_unrelated_directory(self):
        with tempfile.TemporaryDirectory(prefix='sg100 cli ') as cwd:
            for entry, args in [('windows/run.py', ['hardware', 'control', '--sdk-root', 'sdk with spaces']),
                                ('wsl/run.py', ['sim', '--hand', 'both', '--record', 'my session'])]:
                result = subprocess.run([sys.executable, str(ROOT/entry), *args, '--dry-run'],
                                        cwd=cwd, capture_output=True, text=True, check=True)
                plan = json.loads(result.stdout)[0]
                self.assertTrue(Path(plan['argv'][0]).is_absolute())
                self.assertTrue(Path(plan['cwd']).is_dir())
            self.assertFalse((Path(cwd)/'my session').exists())

    def test_child_failure_propagates(self):
        with patch.object(WIN.subprocess, 'run', return_value=subprocess.CompletedProcess([], 7)) as mocked:
            self.assertEqual(WIN.main(['hardware', 'test']), 7)
            self.assertEqual(mocked.call_count, 1)
        with patch.object(WSL.subprocess, 'run', return_value=subprocess.CompletedProcess([], 9)):
            self.assertEqual(WSL.main(['check']), 9)

    def test_no_child_for_dry_run(self):
        with patch.object(WIN.subprocess, 'run') as child, patch('builtins.print'):
            self.assertEqual(WIN.main(['hardware', 'control', '--sdk-root', 'sdk', '--dry-run']), 0)
            child.assert_not_called()

    def test_fixed_mujoco_modes_from_unrelated_directory(self):
        with tempfile.TemporaryDirectory(prefix='sg100 mode ') as cwd:
            for side in ['left', 'right', 'both']:
                script = ROOT/f'simulation/mujoco/{side}/run.py'
                result = subprocess.run([sys.executable, str(script), '--dry-run'],
                                        cwd=cwd, capture_output=True, text=True, check=True)
                plan = json.loads(result.stdout)[0]
                self.assertEqual(plan['cwd'], str(ROOT/'simulation/shared/sg100'))
                self.assertEqual(plan['argv'][plan['argv'].index('--hand')+1], side)
                self.assertEqual(Path(plan['argv'][2]).name, 'live_manus_sg100_hands.py')
                override = subprocess.run([sys.executable, str(script), '--hand=right', '--dry-run'],
                                          cwd=cwd, capture_output=True, text=True)
                self.assertNotEqual(override.returncode, 0)

    def test_canonical_windows_entries_match_compatibility_routes(self):
        with tempfile.TemporaryDirectory(prefix='sg100 canonical ') as cwd:
            for canonical, legacy, args in [
                ('simulation/shared/manus/run.py', 'sim', ['--sdk-root', 'SDK path', '--hands', 'right']),
                ('practical_operation/run.py', 'hardware', ['control', '--sdk-root', 'SDK path'])]:
                def plan(entry, extra):
                    result = subprocess.run([sys.executable, str(ROOT/entry), *extra, '--dry-run'],
                                            cwd=cwd, capture_output=True, text=True, check=True)
                    return json.loads(result.stdout)
                self.assertEqual(plan(canonical, args), plan('windows/run.py', [legacy, *args]))

    def test_unaccepted_isaac_mode_directories_have_no_workflows(self):
        for side in ['left', 'both']:
            self.assertEqual({p.name for p in (ROOT/f'simulation/isaac/{side}').iterdir()}, {'.gitkeep'})
        self.assertTrue((ROOT/'simulation/isaac/right/README.md').is_file())
        self.assertTrue((ROOT/'simulation/isaac/right/run.sh').is_file())

    def test_missing_or_modified_asset_is_not_a_pass(self):
        manifest = json.loads((AUDIT.ROOT/'assets_manifest.json').read_text())
        inventory = {f['path']: (f['size'], f['git_blob_sha1']) for f in manifest['files']}
        self.assertEqual(AUDIT.inspect_assets(inventory=inventory)[0], [])
        del inventory[manifest['files'][0]['path']]
        self.assertEqual(len(AUDIT.inspect_assets(inventory=inventory)[0]), 1)
        inventory[manifest['files'][0]['path']] = (0, 'wrong')
        self.assertEqual(len(AUDIT.inspect_assets(inventory=inventory)[0]), 1)


if __name__ == '__main__':
    unittest.main()
