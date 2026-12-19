import copy
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import evidence
import measure
import verify


def policy(argv=None, min_rate=0.75):
    if argv is None:
        argv = [sys.executable, '-c',
                "from pathlib import Path; raise SystemExit(Path('src/value.py').read_text() != 'good')"]
    return {
        'version': 2,
        'state': 'configured',
        'protected_paths': ['AGENTS.md', '.agents'],
        'requirements': [{'id': 'R1', 'source': 'SPEC#1', 'description': 'Value is good', 'method': 'machine'}],
        'checks': [{'id': 'unit', 'argv': argv, 'cwd': '.', 'timeout_seconds': 5, 'tier': 'fast',
                    'evidence_kind': 'acceptance', 'requirements': ['R1'],
                    'measure': {'bench': 'bench/unit.json', 'min_kill_rate': min_rate}}],
    }


class MeasureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / 'repo'
        self.root.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        (self.root / 'AGENTS.md').write_text('baseline')
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'value.py').write_text('good')
        self.commit()
        self.base = verify.head(self.root)
        self.path = self.folder / 'policy.json'
        self.plan_path = self.folder / 'plan.json'
        self.plan = {'version': 1, 'base': self.base,
                     'tasks': [{'id': 'T-01', 'title': 'task', 'depends_on': [],
                                'writes': ['AGENTS.md', 'src'], 'resources': [], 'playbook': 'feature'}]}
        playbooks = Path(__file__).resolve().parents[1] / '.agents' / 'playbooks'
        shutil.copytree(playbooks, self.folder / 'playbooks')
        self.bench = self.folder / 'bench'
        (self.bench / 'mutants').mkdir(parents=True)
        (self.bench / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [
                {'id': 'm1', 'class': 'boundary', 'file': 'mutants/m1.py'},
                {'id': 'm2', 'class': 'logic', 'file': 'mutants/m2.py'},
            ]}))
        (self.bench / 'mutants' / 'm1.py').write_text('bad1')
        (self.bench / 'mutants' / 'm2.py').write_text('bad2')
        self.p = policy()

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.root), *args], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'test')

    def write_policy(self):
        self.path.write_text(json.dumps(self.p))

    def measure(self, name='measure', check='unit'):
        self.write_policy()
        return verify.run_measure(self.root, self.path, check, self.folder / name)

    def full(self, name='full', evidence_paths=(), profile='full'):
        self.write_policy()
        self.plan_path.write_text(json.dumps(self.plan))
        return verify.run(self.root, self.path, profile, self.base, self.folder / name,
                          plan_path=self.plan_path, task_id='T-01', evidence_paths=evidence_paths)

    def test_measure_pass_artifact_and_validation(self):
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'PASS')
        self.assertIsNone(artifact['reason'])
        self.assertEqual(artifact['observation']['counts'], {'killed': 2, 'survived': 0, 'invalid': 0})
        self.assertEqual(artifact['observation']['kill_rate'], 1.0)
        self.assertEqual(artifact['defeater']['kind'], 'measurement_replay_differs')
        self.assertEqual(evidence.validate_measurement(artifact), [])
        saved = json.loads((self.folder / 'measure' / 'measurement.json').read_text())
        self.assertEqual(saved, artifact)
        self.assertTrue((self.folder / 'measure' / 'clean.log').is_file())
        self.assertTrue((self.folder / 'measure' / 'mutant-m1.log').is_file())

    def test_measure_survived_mutants_fail_below_threshold(self):
        self.p = policy([sys.executable, '-c', 'pass'])
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'FAIL')
        self.assertEqual(artifact['reason'], 'LOW_KILL_RATE')
        self.assertEqual(artifact['observation']['counts'], {'killed': 0, 'survived': 2, 'invalid': 0})
        self.assertEqual(artifact['observation']['kill_rate'], 0.0)
        self.assertEqual(evidence.validate_measurement(artifact), [])

    def test_measure_clean_failure_blocks(self):
        self.p = policy([sys.executable, '-c', 'raise SystemExit(1)'])
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertEqual(artifact['reason'], 'CLEAN_FAILED')
        self.assertEqual(artifact['observation']['results'], [])
        self.assertIsNone(artifact['observation']['kill_rate'])
        self.assertEqual(evidence.validate_measurement(artifact), [])

    @unittest.skipIf(sys.platform == 'win32', 'POSIX executable bits')
    def test_measure_invalid_mutant_blocks(self):
        tool = self.root / 'tool.py'
        tool.write_text('#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n')
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        self.plan['tasks'][0]['writes'].append('tool.py')
        (self.bench / 'mutants' / 'm1_tool.py').write_text('#!/nonexistent/uapk-interpreter\n')
        (self.bench / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'tool.py',
            'mutants': [{'id': 'm1', 'class': 'mode', 'file': 'mutants/m1_tool.py'}]}))
        self.p = policy(['./tool.py'], min_rate=0.5)
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertEqual(artifact['reason'], 'INVALID_MUTANT')
        self.assertEqual(artifact['observation']['counts'], {'killed': 0, 'survived': 0, 'invalid': 1})
        self.assertEqual(evidence.validate_measurement(artifact), [])

    def test_measure_rejects_dirty_tree_and_unsafe_output(self):
        self.write_policy()
        (self.root / 'untracked').write_text('x')
        with self.assertRaisesRegex(ValueError, 'DIRTY_WORKTREE'):
            verify.run_measure(self.root, self.path, 'unit', self.folder / 'dirty-out')
        (self.root / 'untracked').unlink()
        with self.assertRaises(ValueError):
            verify.run_measure(self.root, self.path, 'unit', self.root / 'logs')
        existing = self.folder / 'existing'
        existing.mkdir()
        with self.assertRaises(FileExistsError):
            verify.run_measure(self.root, self.path, 'unit', existing)

    def test_measure_unknown_or_unconfigured_check_rejected(self):
        self.write_policy()
        with self.assertRaisesRegex(ValueError, 'Unknown check'):
            verify.run_measure(self.root, self.path, 'missing', self.folder / 'missing-out')
        self.p['checks'][0].pop('measure')
        self.write_policy()
        with self.assertRaisesRegex(ValueError, 'measure is not configured'):
            verify.run_measure(self.root, self.path, 'unit', self.folder / 'unconfigured-out')

    def test_bench_confined_to_policy_directory(self):
        outside = self.folder / 'outside.py'
        outside.write_text('outside')
        self.bench_mod = self.bench / 'unit.json'
        cfg = {'bench': 'bench/unit.json', 'min_kill_rate': 0.75}
        cases = []
        bad = self.bench / 'bad.json'
        bad.write_text(json.dumps({'version': 1, 'target': '../escape',
                                   'mutants': [{'id': 'm1', 'class': 'c', 'file': 'mutants/m1.py'}]}))
        cases.append({'bench': 'bench/bad.json', 'min_kill_rate': 0.75})
        link = self.bench / 'link.json'
        link.symlink_to(outside)
        cases.append({'bench': 'bench/link.json', 'min_kill_rate': 0.75})
        (self.bench / 'escape.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [{'id': 'm1', 'class': 'c', 'file': '../outside.py'}]}))
        cases.append({'bench': 'bench/escape.json', 'min_kill_rate': 0.75})
        (self.bench / 'missing.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [{'id': 'm1', 'class': 'c', 'file': 'mutants/missing.py'}]}))
        cases.append({'bench': 'bench/missing.json', 'min_kill_rate': 0.75})
        cases.append({'bench': 'bench/absent.json', 'min_kill_rate': 0.75})
        for config in cases:
            with self.subTest(config=config), self.assertRaises(ValueError):
                measure.load_bench(self.path, config)

    def test_full_measurement_missing_blocks_and_fast_skips(self):
        r = self.full()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'MEASUREMENT_MISSING')
        self.assertIn('MEASUREMENT_MISSING', {f['code'] for f in r['findings']})
        r_fast = self.full(name='fast-out', profile='fast')
        self.assertEqual(r_fast['status'], 'PASS')

    def test_full_valid_measurement_passes_and_references_artifact(self):
        artifact = self.measure()
        path = self.folder / 'measure' / 'measurement.json'
        r = self.full(evidence_paths=[path])
        self.assertEqual(r['status'], 'PASS')
        self.assertEqual(r['findings'], [])
        document = json.loads((self.folder / 'full' / 'evidence.json').read_text())
        self.assertEqual(len(document['measurements']), 1)
        ref = document['measurements'][0]
        self.assertEqual(ref['check'], 'unit')
        self.assertEqual(ref['artifact_sha256'], verify.digest_file(path))
        self.assertEqual(ref['status'], 'PASS')
        self.assertEqual(ref['min_kill_rate'], 0.75)
        self.assertEqual(ref['kill_rate'], 1.0)
        self.assertEqual(artifact['status'], 'PASS')

    def test_full_stale_measurement_blocks(self):
        self.measure()
        path = self.folder / 'measure' / 'measurement.json'
        (self.root / 'src' / 'other.py').write_text('changed')
        self.commit()
        r = self.full(evidence_paths=[path])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'STALE_EVIDENCE')
        self.assertIn('STALE_EVIDENCE', {f['code'] for f in r['findings']})

    def test_full_low_kill_rate_blocks(self):
        self.p = policy([sys.executable, '-c', 'pass'])
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'FAIL')
        path = self.folder / 'measure' / 'measurement.json'
        r = self.full(name='full-low', evidence_paths=[path])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'LOW_KILL_RATE')
        self.assertIn('LOW_KILL_RATE', {f['code'] for f in r['findings']})

    @unittest.skipIf(sys.platform == 'win32', 'POSIX executable bits')
    def test_full_invalid_measurement_blocks(self):
        tool = self.root / 'tool.py'
        tool.write_text('#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n')
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        self.plan['tasks'][0]['writes'].append('tool.py')
        (self.bench / 'mutants' / 'm1_tool.py').write_text('#!/nonexistent/uapk-interpreter\n')
        (self.bench / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'tool.py',
            'mutants': [{'id': 'm1', 'class': 'mode', 'file': 'mutants/m1_tool.py'}]}))
        self.p = policy(['./tool.py'], min_rate=0.5)
        artifact = self.measure(name='measure-invalid')
        self.assertEqual(artifact['status'], 'BLOCKED')
        path = self.folder / 'measure-invalid' / 'measurement.json'
        r = self.full(name='full-invalid', evidence_paths=[path])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'INVALID_MEASUREMENT')
        self.assertIn('INVALID_MEASUREMENT', {f['code'] for f in r['findings']})

    def test_orphaned_measurement_blocks(self):
        artifact = self.measure()
        artifact['check'] = 'unknown-check'
        artifact['defeater']['check'] = 'unknown-check'
        orphan = self.folder / 'orphan-measurement.json'
        orphan.write_text(json.dumps(artifact))
        r = self.full(name='full-orphan', evidence_paths=[orphan])
        self.assertEqual(r['status'], 'BLOCKED')
        codes = {f['code'] for f in r['findings']}
        self.assertIn('ORPHANED_EVIDENCE', codes)
        self.assertIn('MEASUREMENT_MISSING', codes)

    def test_classify_mutant_and_bench_json_limits(self):
        self.assertEqual(measure.classify_mutant({'status': 'PASS'}), 'SURVIVED')
        self.assertEqual(measure.classify_mutant({'status': 'FAIL', 'reason': 'TIMEOUT'}), 'KILLED')
        self.assertEqual(measure.classify_mutant({'status': 'BLOCKED'}), 'INVALID')
        cfg = {'bench': 'bench/unit.json', 'min_kill_rate': 0.75}
        huge = self.bench / 'huge.json'
        huge.write_text('{"x":"' + 'a' * (4 * 1024 * 1024) + '"}')
        with self.assertRaisesRegex(ValueError, '4 MiB'):
            measure.load_bench(self.path, {'bench': 'bench/huge.json', 'min_kill_rate': 0.75})
        duplicate = self.bench / 'duplicate.json'
        duplicate.write_text('{"version":1,"version":1,"target":"src/value.py","mutants":[]}')
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            measure.load_bench(self.path, {'bench': 'bench/duplicate.json', 'min_kill_rate': 0.75})

    def test_measure_timeout_counts_as_killed(self):
        self.p['checks'][0]['timeout_seconds'] = 1
        self.p['checks'][0]['argv'] = [
            sys.executable, '-c',
            "from pathlib import Path; import time, sys; "
            "good = Path('src/value.py').read_text() == 'good'; "
            "time.sleep(0 if good else 5); sys.exit(0 if good else 1)"]
        artifact = self.measure(name='measure-timeout')
        self.assertEqual(artifact['status'], 'PASS')
        self.assertEqual(artifact['observation']['counts'], {'killed': 2, 'survived': 0, 'invalid': 0})
        self.assertTrue(all(item['reason'] == 'TIMEOUT' for item in artifact['observation']['results']))

    def test_measure_detects_log_tampering(self):
        out = self.folder / 'measure-tamper'
        code = (
            "from pathlib import Path; import sys\n"
            "target = Path('src/value.py').read_text()\n"
            "if target == 'good':\n"
            "    sys.exit(0)\n"
            f"Path({str(out / 'clean.log')!r}).write_text('altered')\n"
            "sys.exit(0)\n")
        self.p['checks'][0]['argv'] = [sys.executable, '-c', code]
        self.write_policy()
        artifact = verify.run_measure(self.root, self.path, 'unit', out)
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertEqual(artifact['reason'], 'EVIDENCE_INTEGRITY_FAILURE')

    def test_measure_detects_policy_change_during_run(self):
        code = (
            "from pathlib import Path; import sys\n"
            f"p = Path({str(self.path)!r})\n"
            "p.write_text(p.read_text() + ' ')\n"
            "sys.exit(0)\n")
        self.p['checks'][0]['argv'] = [sys.executable, '-c', code]
        self.write_policy()
        artifact = verify.run_measure(self.root, self.path, 'unit', self.folder / 'measure-policy-change')
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertEqual(artifact['reason'], 'VERIFICATION_INPUT_CHANGED')

    def test_malformed_measurement_artifacts_block_without_crash(self):
        artifact = self.measure()
        base_path = self.folder / 'measure' / 'measurement.json'
        original = json.loads(base_path.read_text())

        def clean_shape(doc):
            doc['observation']['clean'] = 'x'
            doc['observation']['results'][0]['id'] = 'other'

        def clean_empty(doc):
            doc['observation']['clean'] = {}
            doc['observation']['results'][0]['id'] = 'other'

        def bad_rate(doc):
            doc['observation']['results'] = []
            doc['observation']['counts'] = {'killed': 0, 'survived': 0, 'invalid': 0}
            doc['observation']['kill_rate'] = 'x'
            doc['defeater']['expected_kill_rate'] = 'x'

        def null_rate(doc):
            doc['min_kill_rate'] = None

        def contradictory_exits(doc):
            doc['observation']['clean']['exit_code'] = 7
            for item in doc['observation']['results']:
                item['exit_code'] = 0

        def huge_rate(doc):
            doc['min_kill_rate'] = 10 ** 400

        def huge_kill_rate(doc):
            doc['observation']['kill_rate'] = 10 ** 400
            doc['defeater']['expected_kill_rate'] = 10 ** 400

        for name, mutate in (('clean_shape', clean_shape), ('clean_empty', clean_empty),
                             ('bad_rate', bad_rate), ('null_rate', null_rate),
                             ('contradictory_exits', contradictory_exits),
                             ('huge_rate', huge_rate), ('huge_kill_rate', huge_kill_rate)):
            with self.subTest(name=name):
                document = json.loads(json.dumps(original))
                mutate(document)
                findings = evidence.validate_measurement(document)
                self.assertTrue(findings, name)
                path = self.folder / f'bad-measure-{name}.json'
                path.write_text(json.dumps(document))
                result = self.full(name=f'full-{name}', evidence_paths=[path])
                self.assertEqual(result['status'], 'BLOCKED')
                self.assertTrue((self.folder / f'full-{name}' / 'report.json').is_file())
                self.assertIn('EVIDENCE_INVALID', {f['code'] for f in result['findings']})
                self.assertNotEqual(result['status'], 'PASS')

    def test_measurement_sha_provenance_validated(self):
        old_base = self.base
        (self.root / 'marker.txt').write_text('m')
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        self.measure()
        tree = subprocess.check_output(
            ['git', '-C', str(self.root), 'rev-parse', 'HEAD^{tree}']).decode().strip()
        descendant = subprocess.run(
            ['git', '-C', str(self.root), 'commit-tree', tree, '-p', self.base],
            input=b'descendant\n', check=True, capture_output=True).stdout.decode().strip()
        cases = {'nonexistent': 'f' * 40, 'old_ancestor': old_base, 'descendant': descendant}
        for name, sha_value in cases.items():
            with self.subTest(name=name):
                document = json.loads((self.folder / 'measure' / 'measurement.json').read_text())
                document['sha'] = sha_value
                self.assertEqual(evidence.validate_measurement(document), [])
                path = self.folder / f'bad-sha-{name}.json'
                path.write_text(json.dumps(document))
                r = self.full(name=f'full-sha-{name}', evidence_paths=[path])
                self.assertEqual(r['status'], 'BLOCKED')
                self.assertIn('EVIDENCE_INVALID', {f['code'] for f in r['findings']})

    def test_unicode_bench_path_in_ascii_locale(self):
        bench_dir = self.folder / 'bénch'
        (bench_dir / 'mutants').mkdir(parents=True)
        (bench_dir / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [{'id': 'm1', 'class': 'logic', 'file': 'mutants/m1.py'}]}))
        (bench_dir / 'mutants' / 'm1.py').write_text('bad')
        self.p['checks'][0]['measure'] = {'bench': 'bénch/unit.json', 'min_kill_rate': 0.75}
        self.write_policy()
        out = self.folder / 'measure-unicode'
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'measure', '--check', 'unit', '--out', str(out)],
                             env=dict(os.environ, LC_ALL='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0'),
                             capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'PASS measure unit', run.stdout)

    def test_public_measurement_gate_handles_huge_kill_rate(self):
        artifact = self.measure()
        bad = json.loads(json.dumps(artifact))
        bad['observation']['kill_rate'] = 10 ** 400
        bad['defeater']['expected_kill_rate'] = 10 ** 400
        bad['status'] = 'PASS'
        bad['reason'] = None
        current = {'sha': artifact['sha'],
                   'code_sha256': artifact['hashes']['code_sha256'],
                   'policy_sha256': artifact['hashes']['policy_sha256'],
                   'runner_sha256': artifact['hashes']['runner_sha256']}
        benches = {'unit': measure.load_bench(self.path, self.p['checks'][0]['measure'])}
        findings = evidence.validate_measurements_for_policy(
            self.p, [(bad, '0' * 64)], current, benches, 'full')
        self.assertIn('LOW_KILL_RATE', {item.code for item in findings})

    def test_full_stale_when_clean_fixture_changes(self):
        clean_file = self.bench / 'clean' / 'value.py'
        clean_file.parent.mkdir(parents=True)
        clean_file.write_text('good')
        (self.bench / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py', 'clean': 'clean/value.py',
            'mutants': [{'id': 'm1', 'class': 'boundary', 'file': 'mutants/m1.py'}]}))
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'PASS')
        self.assertIsInstance(artifact['hashes']['clean_sha256'], str)
        self.assertEqual(len(artifact['hashes']['clean_sha256']), 64)
        path = self.folder / 'measure' / 'measurement.json'
        clean_file.write_text('EVIL')
        r = self.full(name='full-clean-stale', evidence_paths=[path])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'STALE_EVIDENCE')
        self.assertIn('clean_sha256', r['findings'][0]['where']['mismatched'])

    def test_measure_detects_worktree_change_during_run(self):
        target = self.root / 'src' / 'value.py'
        code = (
            "from pathlib import Path; import sys\n"
            f"Path({str(target)!r}).write_text('tampered')\n"
            "sys.exit(0)\n")
        self.p['checks'][0]['argv'] = [sys.executable, '-c', code]
        artifact = self.measure(name='measure-worktree-change')
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertEqual(artifact['reason'], 'WORKTREE_CHANGED')

    def test_measure_detects_bench_mutation_during_run(self):
        mutant = self.bench / 'mutants' / 'm1.py'
        code = (
            "from pathlib import Path; import sys\n"
            f"Path({str(mutant)!r}).write_text('tampered')\n"
            "sys.exit(0)\n")
        self.p['checks'][0]['argv'] = [sys.executable, '-c', code]
        artifact = self.measure(name='measure-bench-change')
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertEqual(artifact['reason'], 'VERIFICATION_INPUT_CHANGED')

    def test_full_detects_bench_change_during_check(self):
        bench_file = self.bench / 'unit.json'
        self.p['checks'][0]['argv'] = [
            sys.executable, '-c',
            f"from pathlib import Path; p=Path({str(bench_file)!r}); "
            "p.write_text(p.read_text() + ' '); print('ok')"]
        r = self.full(name='full-bench-tamper')
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'VERIFICATION_INPUT_CHANGED')

    @unittest.skipIf(sys.platform == 'win32', 'POSIX executable bits')
    def test_measure_preserves_target_mode_for_fixtures(self):
        tool = self.root / 'tool.py'
        tool.write_text('#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n')
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        self.plan['tasks'][0]['writes'].append('tool.py')
        clean_fixture = self.bench / 'clean_tool.py'
        clean_fixture.write_text('#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n')
        mutant_fixture = self.bench / 'mutants' / 'm1_tool.py'
        mutant_fixture.write_text('#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n')
        (self.bench / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'tool.py', 'clean': 'clean_tool.py',
            'mutants': [{'id': 'm1', 'class': 'logic', 'file': 'mutants/m1_tool.py'}]}))
        self.p = policy(['./tool.py'], min_rate=0.5)
        artifact = self.measure(name='measure-mode-preserved')
        self.assertEqual(artifact['status'], 'PASS')
        self.assertEqual(artifact['observation']['clean']['status'], 'PASS')
        self.assertEqual(artifact['observation']['results'][0]['status'], 'KILLED')

    def test_bench_rejects_case_insensitive_duplicate_mutant_ids(self):
        (self.bench / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [{'id': 'm1', 'class': 'a', 'file': 'mutants/m1.py'},
                        {'id': 'M1', 'class': 'b', 'file': 'mutants/m2.py'}]}))
        with self.assertRaises(ValueError):
            measure.load_bench(self.path, {'bench': 'bench/unit.json', 'min_kill_rate': 0.75})

    def test_tracked_measurement_artifact_in_repo_passes(self):
        artifact = self.measure()
        self.assertEqual(artifact['status'], 'PASS')
        destination = self.root / 'measurement-artifact.json'
        shutil.copyfile(self.folder / 'measure' / 'measurement.json', destination)
        self.commit()
        self.plan['tasks'][0]['writes'].append('measurement-artifact.json')
        r = self.full(name='full-tracked-measure', evidence_paths=[destination])
        self.assertEqual(r['status'], 'PASS')
        self.assertEqual(r['findings'], [])
        document = json.loads((self.folder / 'full-tracked-measure' / 'evidence.json').read_text())
        self.assertEqual(document['excluded_paths'], ['measurement-artifact.json'])

    @unittest.skipIf(sys.platform == 'win32', 'POSIX /proc/self/fd')
    def test_measure_future_log_collision_writes_blocked_artifact(self):
        code = (
            "import os, sys\n"
            "from pathlib import Path\n"
            "log = Path(os.path.realpath('/proc/self/fd/1'))\n"
            "target = Path('src/value.py').read_text()\n"
            "log.parent.joinpath('mutant-m2.log').write_text('reserved')\n"
            "sys.exit(0 if target == 'good' else 1)\n")
        self.p['checks'][0]['argv'] = [sys.executable, '-c', code]
        self.write_policy()
        out = self.folder / 'measure-collision'
        artifact = verify.run_measure(self.root, self.path, 'unit', out)
        self.assertEqual(artifact['status'], 'BLOCKED')
        self.assertTrue((out / 'measurement.json').is_file())
        self.assertEqual(evidence.validate_measurement(artifact), [])

    def test_measure_works_with_symlinked_tempdir(self):
        real = self.folder / 'tmp-real'
        real.mkdir()
        link = self.folder / 'tmp-link'
        link.symlink_to(real, target_is_directory=True)
        with patch.object(tempfile, 'tempdir', str(link)):
            artifact = self.measure(name='measure-symlink-tmp')
        self.assertEqual(artifact['status'], 'PASS')

    def test_measure_repository_with_gitlink_submodule(self):
        sub = self.folder / 'subrepo'
        sub.mkdir()
        def git(repo, *args):
            return subprocess.run(['git', '-C', str(repo), *args], check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        git(sub, 'init', '-q')
        git(sub, 'config', 'user.name', 'Test')
        git(sub, 'config', 'user.email', 'test@example.invalid')
        (sub / 'x').write_text('x')
        git(sub, 'add', '.')
        git(sub, 'commit', '-qm', 'sub')
        git(self.root, '-c', 'protocol.file.allow=always', 'submodule', 'add', str(sub), 'vendor/sub')
        self.commit()
        artifact = self.measure(name='measure-submodule')
        self.assertEqual(artifact['status'], 'PASS')

    def test_bench_and_blob_reject_acceptance_named_mutant(self):
        artifact = self.measure(name='measure-accepted-id-before')
        for bad_id in ('accepted', 'ACCEPTANCE', 'Accepted'):
            (self.bench / 'unit.json').write_text(json.dumps({
                'version': 1, 'target': 'src/value.py',
                'mutants': [{'id': bad_id, 'class': 'logic', 'file': 'mutants/m1.py'}]}))
            with self.subTest(bad_id=bad_id), self.assertRaisesRegex(ValueError, 'reserved'):
                measure.load_bench(self.path, {'bench': 'bench/unit.json', 'min_kill_rate': 0.75})
        artifact['hashes']['mutants'] = {'accepted': artifact['hashes']['mutants']['m1']}
        raw = json.dumps(artifact).encode()
        self.assertIsNone(evidence.validate_evidence_blob(raw))

    def test_validate_cli_checks_measure_bench(self):
        self.write_policy()
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'validate'], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'State: configured', run.stdout)
        (self.bench / 'unit.json').unlink()
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'validate'], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'Expected a regular bench file', run.stderr)

    def test_measure_output_symlink_rejected(self):
        self.write_policy()
        other = self.folder / 'other-target'
        link = self.folder / 'link-out'
        link.symlink_to(other)
        with self.assertRaises(ValueError):
            verify.run_measure(self.root, self.path, 'unit', link)
        self.assertFalse(other.exists())

    def test_cli_measure_exit_codes(self):
        self.write_policy()
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'measure', '--check', 'unit',
                              '--out', str(self.folder / 'cli-pass')], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'PASS measure unit', run.stdout)
        self.p = policy([sys.executable, '-c', 'pass'])
        self.write_policy()
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'measure', '--check', 'unit',
                              '--out', str(self.folder / 'cli-fail')], capture_output=True)
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn(b'FAIL measure unit LOW_KILL_RATE', run.stdout)
        self.p = policy([sys.executable, '-c', 'raise SystemExit(1)'])
        self.write_policy()
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'measure', '--check', 'unit',
                              '--out', str(self.folder / 'cli-blocked')], capture_output=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn(b'BLOCKED measure unit CLEAN_FAILED', run.stdout)
