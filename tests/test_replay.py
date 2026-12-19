import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
import shutil
import subprocess

import kit_common
import verify


def policy():
    return {
        'version': 2,
        'state': 'configured',
        'protected_paths': ['AGENTS.md', '.agents'],
        'requirements': [{'id': 'R1', 'source': 'SPEC#1', 'description': 'Check', 'method': 'machine'}],
        'checks': [
            {'id': 'unit', 'argv': [sys.executable, '-c', 'import time; print(time.time_ns())'],
             'cwd': '.', 'timeout_seconds': 5, 'tier': 'fast', 'evidence_kind': 'general',
             'requirements': ['R1']},
            {'id': 'integration', 'argv': [sys.executable, '-c', 'import time; print(time.time_ns())'],
             'cwd': '.', 'timeout_seconds': 5, 'tier': 'full', 'evidence_kind': 'acceptance',
             'requirements': ['R1']},
        ],
    }


class ReplayTests(unittest.TestCase):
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
        self.commit()
        self.base = verify.head(self.root)
        self.path = self.folder / 'policy.json'
        self.plan_path = self.folder / 'plan.json'
        self.plan = {'version': 1, 'base': self.base,
                     'tasks': [{'id': 'T-01', 'title': 'task', 'depends_on': [],
                                'writes': ['AGENTS.md'], 'resources': [], 'playbook': 'feature'}]}
        playbooks = Path(__file__).resolve().parents[1] / '.agents' / 'playbooks'
        shutil.copytree(playbooks, self.folder / 'playbooks')
        self.p = policy()

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.root), *args], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'test')

    def write_policy(self):
        self.path.write_text(json.dumps(self.p))

    def make_evidence(self, name='evidence'):
        self.write_policy()
        self.plan_path.write_text(json.dumps(self.plan))
        out = self.folder / name
        result = verify.run(self.root, self.path, 'full', self.base, out,
                            plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(result['status'], 'PASS')
        return out / 'evidence.json'

    def replay(self, evidence_path, name):
        self.write_policy()
        return verify.run_replay(self.root, self.path, evidence_path, self.folder / name)

    def supplied(self, name, document):
        path = self.folder / name
        path.write_text(json.dumps(document))
        return path

    def test_replay_matches_fresh_evidence(self):
        evidence = self.make_evidence()
        before = verify.digest_file(evidence)
        record_before = json.loads(evidence.read_text())
        report = self.replay(evidence, 'replay')
        self.assertEqual(report['status'], 'PASS')
        self.assertIsNone(report['reason'])
        self.assertEqual(report['findings'], [])
        self.assertEqual(report['evidence_sha256'], before)
        self.assertEqual(len(report['records']), 2)
        for item in report['records']:
            self.assertTrue(item['match'])
            self.assertEqual(item['expected'], item['actual'])
            self.assertEqual(len(item['log_sha256']), 64)
            self.assertTrue((self.folder / 'replay' / item['log']).is_file())
        self.assertTrue(all(item['match'] for item in report['records']))
        self.assertEqual(verify.digest_file(evidence), before)
        self.assertEqual(json.loads(evidence.read_text()), record_before)
        saved = json.loads((self.folder / 'replay' / 'report.json').read_text())
        self.assertEqual(saved, report)
        self.assertTrue((self.folder / 'replay' / 'replay-unit.log').is_file())
        self.assertTrue((self.folder / 'replay' / 'replay-integration.log').is_file())

    def test_replay_detects_tampered_expected_outcome(self):
        evidence = self.make_evidence()
        document = json.loads(evidence.read_text())
        record = next(item for item in document['records'] if item['check'] == 'unit')
        record['status'] = 'FAIL'
        record['exit_code'] = 1
        record['observation']['status'] = 'FAIL'
        record['observation']['exit_code'] = 1
        record['defeater']['expected_status'] = 'FAIL'
        record['defeater']['expected_exit_code'] = 1
        tampered = self.supplied('tampered.json', document)
        report = self.replay(tampered, 'replay-tampered')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'REPLAY_MISMATCH')
        self.assertIn('REPLAY_MISMATCH', {f['code'] for f in report['findings']})
        mismatch = next(item for item in report['records'] if item['check'] == 'unit')
        self.assertFalse(mismatch['match'])
        self.assertEqual(mismatch['expected'], {'status': 'FAIL', 'exit_code': 1})
        self.assertEqual(mismatch['actual'], {'status': 'PASS', 'exit_code': 0})

    def test_replay_detects_external_outcome_change(self):
        flag = self.folder / 'flag.txt'
        flag.write_text('pass')
        code = (f"from pathlib import Path; import sys; "
                f"sys.exit(0 if Path({str(flag)!r}).read_text() == 'pass' else 1)")
        for check in self.p['checks']:
            check['argv'] = [sys.executable, '-c', code]
        evidence = self.make_evidence('external-evidence')
        flag.write_text('fail')
        report = self.replay(evidence, 'replay-external')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'REPLAY_MISMATCH')
        self.assertEqual(len([f for f in report['findings'] if f['code'] == 'REPLAY_MISMATCH']), 2)

    def test_replay_rejects_stale_subject_and_malformed_evidence(self):
        evidence = self.make_evidence()
        original = json.loads(evidence.read_text())

        def stale_hash(field):
            def mutate(doc):
                doc['hashes'][field] = 'f' * 64
                for record in doc['records']:
                    record['hashes'][field] = 'f' * 64
            return mutate

        def stale_sha(doc):
            doc['sha'] = '0' * 40
            for record in doc['records']:
                record['hashes']['sha'] = '0' * 40

        def stale_playbook(doc):
            doc['playbook']['sha256'] = 'f' * 64
            for record in doc['records']:
                record['hashes']['playbook_sha256'] = 'f' * 64

        variants = {
            'sha': (stale_sha, 'STALE_EVIDENCE'),
            'policy': (stale_hash('policy_sha256'), 'STALE_EVIDENCE'),
            'runner': (stale_hash('runner_sha256'), 'STALE_EVIDENCE'),
            'playbook': (stale_playbook, 'STALE_EVIDENCE'),
            'missing_observation': (lambda d: d['records'][0].pop('observation'), 'MISSING_OBSERVATION'),
            'missing_defeater': (lambda d: d['records'][0].pop('defeater'), 'MISSING_DEFEATER'),
            'acceptance': (lambda d: d.update(acceptance='accepted'), 'SELF_ACCEPTANCE_FORBIDDEN'),
        }
        for name, (mutate, code) in variants.items():
            with self.subTest(name=name):
                document = copy.deepcopy(original)
                mutate(document)
                path = self.supplied(f'supplied-{name}.json', document)
                report = self.replay(path, f'replay-{name}')
                self.assertEqual(report['status'], 'BLOCKED')
                self.assertIn(code, {f['code'] for f in report['findings']})
                self.assertEqual(report['records'][0]['match'] if report['records'] else False, False)
        bad = self.folder / 'bad.json'
        bad.write_text('{not json')
        report = self.replay(bad, 'replay-bad-json')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
        self.assertTrue((self.folder / 'replay-bad-json' / 'report.json').is_file())

    def test_replay_ignores_log_bytes_but_preserves_original(self):
        evidence = self.make_evidence()
        before = verify.digest_file(evidence)
        document = json.loads(evidence.read_text())
        report = self.replay(evidence, 'replay-logs')
        self.assertEqual(report['status'], 'PASS')
        unit_before = next(item for item in document['records'] if item['check'] == 'unit')
        unit_after = next(item for item in report['records'] if item['check'] == 'unit')
        self.assertTrue(unit_after['match'])
        self.assertNotEqual(unit_after['log_sha256'], unit_before['observation']['log_sha256'])
        self.assertEqual(verify.digest_file(evidence), before)

    def test_replay_rejects_dirty_tree_and_unsafe_output(self):
        evidence = self.make_evidence()
        (self.root / 'untracked').write_text('x')
        report = self.replay(evidence, 'replay-dirty')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'DIRTY_WORKTREE')
        self.assertIn('DIRTY_WORKTREE', {f['code'] for f in report['findings']})
        (self.root / 'untracked').unlink()
        self.write_policy()
        with self.assertRaises(ValueError):
            verify.run_replay(self.root, self.path, evidence, self.root / 'logs')
        existing = self.folder / 'existing'
        existing.mkdir()
        with self.assertRaises(FileExistsError):
            verify.run_replay(self.root, self.path, evidence, existing)

    def test_replay_detects_modified_evidence_during_run(self):
        victim = self.folder / 'victim-evidence.json'
        self.p['checks'][0]['argv'] = [
            sys.executable, '-c',
            f"from pathlib import Path; Path({str(victim)!r}).write_text('changed'); print('ok')"]
        evidence = self.make_evidence('victim-run')
        shutil.copyfile(evidence, victim)
        report = self.replay(victim, 'replay-victim')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INTEGRITY_FAILURE')

    def test_replay_blocks_non_object_evidence_without_crash(self):
        for index, payload in enumerate(('[1,2,3]', '42', '"text"', 'null')):
            with self.subTest(payload=payload):
                path = self.folder / f'non-object-{index}.json'
                path.write_text(payload)
                report = self.replay(path, f'replay-non-object-{index}')
                self.assertEqual(report['status'], 'BLOCKED')
                self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
                self.assertIn('EVIDENCE_INVALID', {f['code'] for f in report['findings']})
                self.assertTrue((self.folder / f'replay-non-object-{index}' / 'report.json').is_file())
        evidence_path = self.make_evidence()
        document = json.loads(evidence_path.read_text())
        document['records'][0]['check'] = ['unit']
        malformed = self.supplied('unhashable-check.json', document)
        report = self.replay(malformed, 'replay-unhashable')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')

    def test_replay_rejects_contradictory_observation(self):
        evidence_path = self.make_evidence()
        document = json.loads(evidence_path.read_text())
        record = document['records'][0]
        record['observation']['status'] = 'FAIL'
        record['observation']['exit_code'] = 7
        path = self.supplied('contradictory.json', document)
        report = self.replay(path, 'replay-contradictory')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
        self.assertIn('EVIDENCE_INVALID', {f['code'] for f in report['findings']})

    def test_replay_detects_playbook_change_during_run(self):
        playbook_file = self.folder / 'playbooks' / 'feature.json'
        flag = self.folder / 'tamper-flag.txt'
        flag.write_text('0')
        self.p['checks'][0]['argv'] = [
            sys.executable, '-c',
            f"from pathlib import Path; flag=Path({str(flag)!r}); "
            f"p=Path({str(playbook_file)!r}); "
            "flag.read_text() == '1' and p.write_text(p.read_text() + ' '); print('ok')"]
        evidence_path = self.make_evidence('playbook-tamper')
        flag.write_text('1')
        report = self.replay(evidence_path, 'replay-playbook-tamper')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'VERIFICATION_INPUT_CHANGED')

    def test_replay_rejects_non_evidence_excluded_path(self):
        evidence_path = self.make_evidence()
        document = json.loads(evidence_path.read_text())
        digest = verify.git_tree_digest(self.root, self.base, ['AGENTS.md'])
        document['excluded_paths'] = ['AGENTS.md']
        document['hashes']['code_sha256'] = digest
        for record in document['records']:
            record['hashes']['code_sha256'] = digest
        path = self.supplied('excluded-source.json', document)
        report = self.replay(path, 'replay-excluded-source')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
        self.assertIn('excluded_paths', json.dumps(report['findings']))

    def test_replay_rejects_kind_only_symlink_and_overlong_excluded_paths(self):
        (self.root / 'fake.json').write_text(json.dumps({'kind': 'measurement'}))
        (self.root / 'link.json').symlink_to('{"kind":"run-evidence"}')
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        evidence_path = self.make_evidence('blob-evidence')
        for name, excluded in (('fake', 'fake.json'), ('link', 'link.json'), ('long', 'a' * 200000)):
            with self.subTest(name=name):
                document = json.loads(evidence_path.read_text())
                if name != 'long':
                    digest = verify.git_tree_digest(self.root, self.base, [excluded])
                    document['hashes']['code_sha256'] = digest
                    for record in document['records']:
                        record['hashes']['code_sha256'] = digest
                document['excluded_paths'] = [excluded]
                path = self.supplied(f'excluded-{name}.json', document)
                report = self.replay(path, f'replay-excluded-{name}')
                self.assertEqual(report['status'], 'BLOCKED')
                self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
                self.assertTrue((self.folder / f'replay-excluded-{name}' / 'report.json').is_file())

    def test_replay_rejects_tampered_base_commit(self):
        evidence_path = self.make_evidence()
        document = json.loads(evidence_path.read_text())
        document['base'] = '0' * 40
        for record in document['records']:
            record['hashes']['base'] = '0' * 40
        path = self.supplied('tampered-base.json', document)
        report = self.replay(path, 'replay-tampered-base')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
        self.assertIn('base', json.dumps(report['findings']))

    def test_replay_deep_json_writes_blocked_report(self):
        deep = self.folder / 'deep.json'
        deep.write_text('[' * 20000 + ']' * 20000)
        with self.assertRaisesRegex(ValueError, 'nesting is too deep'):
            kit_common.load(deep)
        report = self.replay(deep, 'replay-deep')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
        self.assertTrue((self.folder / 'replay-deep' / 'report.json').is_file())

    @unittest.skipIf(sys.platform == 'win32', 'POSIX /proc/self/fd')
    def test_replay_future_log_collision_writes_report(self):
        flag = self.folder / 'collision-flag.txt'
        flag.write_text('0')
        code = (
            "import os, sys\n"
            "from pathlib import Path\n"
            f"if Path({str(flag)!r}).read_text() == '1':\n"
            "    target = Path(os.path.realpath('/proc/self/fd/1'))\n"
            "    (target.parent / 'replay-integration.log').write_text('reserved')\n"
            "print('ok', os.getpid())\n")
        self.p['checks'][0]['argv'] = [sys.executable, '-c', code]
        evidence_path = self.make_evidence('collision-evidence')
        flag.write_text('1')
        report = self.replay(evidence_path, 'replay-collision')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertTrue((self.folder / 'replay-collision' / 'report.json').is_file())
        self.assertIn(report['reason'], {'EVIDENCE_INTEGRITY_FAILURE', 'REPLAY_MISMATCH'})

    def test_replay_rejects_duplicate_json_keys_and_output_symlink(self):
        evidence = self.make_evidence()
        duplicate = self.folder / 'duplicate.json'
        duplicate.write_text('{"a":1,"a":2}')
        report = self.replay(duplicate, 'replay-duplicate')
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'EVIDENCE_INVALID')
        self.write_policy()
        other = self.folder / 'other-replay'
        link = self.folder / 'link-replay'
        link.symlink_to(other)
        with self.assertRaises(ValueError):
            verify.run_replay(self.root, self.path, evidence, link)
        self.assertFalse(other.exists())

    def test_replay_cli_exit_codes(self):
        evidence = self.make_evidence()
        self.write_policy()
        non_object = self.folder / 'non-object.json'
        non_object.write_text('[1,2,3]')
        bad_run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                                  '--policy', str(self.path), 'replay', '--evidence', str(non_object),
                                  '--out', str(self.folder / 'cli-non-object')], capture_output=True)
        self.assertEqual(bad_run.returncode, 2)
        self.assertNotIn(b'Traceback', bad_run.stderr)
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'replay', '--evidence', str(evidence),
                              '--out', str(self.folder / 'cli-pass')], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'PASS replay', run.stdout)
        document = json.loads(evidence.read_text())
        document['records'][0]['status'] = 'FAIL'
        document['records'][0]['exit_code'] = 1
        document['records'][0]['observation']['status'] = 'FAIL'
        document['records'][0]['observation']['exit_code'] = 1
        document['records'][0]['defeater']['expected_status'] = 'FAIL'
        document['records'][0]['defeater']['expected_exit_code'] = 1
        tampered = self.supplied('cli-tampered.json', document)
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'replay', '--evidence', str(tampered),
                              '--out', str(self.folder / 'cli-fail')], capture_output=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn(b'REPLAY_MISMATCH', run.stdout + run.stderr)
