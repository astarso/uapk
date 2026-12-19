import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
import shutil
import subprocess

import verify


def policy():
    return {
        'version': 2,
        'state': 'configured',
        'protected_paths': ['AGENTS.md', '.agents'],
        'requirements': [
            {'id': 'R1', 'source': 'SPEC#1', 'description': 'Machine check', 'method': 'machine'},
            {'id': 'R2', 'source': 'SPEC#2', 'description': 'Manual review', 'method': 'manual'},
        ],
        'checks': [
            {'id': 'unit', 'argv': [sys.executable, '-c', 'print("ok")'], 'cwd': '.',
             'timeout_seconds': 5, 'tier': 'fast', 'evidence_kind': 'acceptance',
             'requirements': ['R1']},
        ],
    }


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / 'repo'
        self.root.mkdir()
        subprocess.run(['git', '-C', str(self.root), 'init', '-q'], check=True)
        subprocess.run(['git', '-C', str(self.root), 'config', 'user.name', 'Test'], check=True)
        subprocess.run(['git', '-C', str(self.root), 'config', 'user.email', 'test@example.invalid'], check=True)
        (self.root / 'AGENTS.md').write_text('baseline')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.root), 'commit', '-qm', 'base'], check=True)
        self.base = verify.head(self.root)
        self.path = self.folder / 'policy.json'
        self.plan_path = self.folder / 'plan.json'
        self.p = policy()
        self.plan = {'version': 1, 'base': self.base,
                     'tasks': [{'id': 'T-01', 'title': 'task', 'depends_on': [],
                                'writes': ['AGENTS.md'], 'resources': [], 'playbook': 'feature'}]}
        playbooks = Path(__file__).resolve().parents[1] / '.agents' / 'playbooks'
        shutil.copytree(playbooks, self.folder / 'playbooks')

    def make_report(self, name='run'):
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        out = self.folder / name
        report = verify.run(self.root, self.path, 'full', self.base, out,
                            plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(report['status'], 'PASS')
        return out / 'report.json', report

    def decision_for(self, report_path, report, decision='accepted', manual=None, **overrides):
        if manual is None:
            manual = ([{'id': 'R2', 'decision': 'accepted', 'note': 'reviewed'}]
                      if decision == 'accepted' else [])
        data = {
            'version': 1,
            'kind': 'review-decision',
            'reviewer': 'reviewer-1',
            'decision': decision,
            'report_sha256': verify.digest_file(report_path),
            'sha': report['sha'],
            'base': report['base'],
            'policy_sha256': report['policy_sha256'],
            'runner_sha256': report['runner_sha256'],
            'manual_requirements': manual,
        }
        data.update(overrides)
        return data

    def supply(self, name, data):
        path = self.folder / name
        path.write_text(json.dumps(data))
        return path

    def test_review_accepts_pass_report_with_manual_decisions(self):
        report_path, report = self.make_report()
        before = verify.digest_file(report_path)
        decision = self.decision_for(report_path, report)
        decision_path = self.supply('decision.json', decision)
        record = verify.review(report_path, decision_path, self.folder / 'review', root=self.root)
        self.assertEqual(record['decision'], 'accepted')
        self.assertEqual(record['reviewer'], 'reviewer-1')
        self.assertEqual(record['report_sha256'], before)
        self.assertEqual(record['sha'], report['sha'])
        self.assertEqual(record['base'], report['base'])
        self.assertEqual(record['policy_sha256'], report['policy_sha256'])
        self.assertEqual(record['runner_sha256'], report['runner_sha256'])
        self.assertEqual(record['manual_requirements'],
                         [{'id': 'R2', 'decision': 'accepted', 'note': 'reviewed'}])
        self.assertFalse(record['integration_authorized'])
        saved = json.loads((self.folder / 'review' / 'review.json').read_text())
        self.assertEqual(saved, record)
        self.assertEqual(verify.digest_file(report_path), before)
        self.assertFalse(json.loads(report_path.read_text())['integration_authorized'])

    def test_review_rejects_non_pass_and_missing_manual_decisions(self):
        report_path, report = self.make_report()
        for status in ('FAIL', 'BLOCKED'):
            with self.subTest(status=status):
                tampered = copy.deepcopy(report)
                tampered['status'] = status
                tampered_path = self.supply(f'report-{status}.json', tampered)
                decision = self.decision_for(tampered_path, tampered)
                path = self.supply(f'decision-{status}.json', decision)
                with self.assertRaisesRegex(ValueError, 'REPORT_NOT_PASS'):
                    verify.review(tampered_path, path, self.folder / f'review-{status}', root=self.root)
        decision = self.decision_for(report_path, report, manual=[])
        path = self.supply('decision-missing.json', decision)
        with self.assertRaisesRegex(ValueError, 'MANUAL_DECISION_MISSING'):
            verify.review(report_path, path, self.folder / 'review-missing', root=self.root)
        decision = self.decision_for(report_path, report,
                                     manual=[{'id': 'R2', 'decision': 'rejected', 'note': 'no'}])
        path = self.supply('decision-rejected-manual.json', decision)
        with self.assertRaisesRegex(ValueError, 'MANUAL_REQUIREMENT_NOT_ACCEPTED'):
            verify.review(report_path, path, self.folder / 'review-rejected-manual', root=self.root)

    def test_review_binds_report_hash_sha_base(self):
        report_path, report = self.make_report()
        base_decision = self.decision_for(report_path, report)
        for field, value in [('report_sha256', '0' * 64), ('sha', '0' * 40),
                             ('base', '0' * 40), ('policy_sha256', 'f' * 64),
                             ('runner_sha256', 'f' * 64)]:
            with self.subTest(field=field):
                decision = copy.deepcopy(base_decision)
                decision[field] = value
                path = self.supply(f'decision-{field}.json', decision)
                with self.assertRaisesRegex(ValueError, 'REPORT_BINDING_MISMATCH'):
                    verify.review(report_path, path, self.folder / f'review-{field}', root=self.root)
        modified = self.folder / 'modified-report.json'
        modified.write_text(report_path.read_text() + ' ')
        path = self.supply('decision-modified.json', base_decision)
        with self.assertRaisesRegex(ValueError, 'REPORT_BINDING_MISMATCH'):
            verify.review(modified, path, self.folder / 'review-modified', root=self.root)

    def test_review_rejected_decision_is_valid_artifact(self):
        report_path, report = self.make_report()
        decision = self.decision_for(report_path, report, decision='rejected',
                                     manual=[{'id': 'R2', 'decision': 'rejected', 'note': 'missing scenario'}])
        path = self.supply('decision-rejected.json', decision)
        record = verify.review(report_path, path, self.folder / 'review-rejected', root=self.root)
        self.assertEqual(record['decision'], 'rejected')
        self.assertEqual(record['manual_requirements'],
                         [{'id': 'R2', 'decision': 'rejected', 'note': 'missing scenario'}])
        self.assertTrue((self.folder / 'review-rejected' / 'review.json').is_file())

    def test_review_rejects_invalid_and_self_acceptance_payloads(self):
        report_path, report = self.make_report()
        base_decision = self.decision_for(report_path, report)
        variants = {
            'self_acceptance': (lambda d: d.update(acceptance='accepted'), 'SELF_ACCEPTANCE_FORBIDDEN'),
            'version': (lambda d: d.update(version=2), 'REVIEW_INVALID'),
            'kind': (lambda d: d.update(kind='other'), 'REVIEW_INVALID'),
            'reviewer': (lambda d: d.update(reviewer=''), 'REVIEW_INVALID'),
            'decision': (lambda d: d.update(decision='maybe'), 'REVIEW_INVALID'),
            'unknown_manual': (lambda d: d['manual_requirements'].append({'id': 'R9', 'decision': 'accepted'}),
                               'REVIEW_INVALID'),
            'duplicate_manual': (lambda d: d['manual_requirements'].append({'id': 'R2', 'decision': 'accepted'}),
                                 'REVIEW_INVALID'),
            'bad_manual_list': (lambda d: d.update(manual_requirements={}), 'REVIEW_INVALID'),
            'bad_note': (lambda d: d['manual_requirements'][0].update(note=7), 'REVIEW_INVALID'),
        }
        for name, (mutate, code) in variants.items():
            with self.subTest(name=name):
                decision = copy.deepcopy(base_decision)
                mutate(decision)
                path = self.supply(f'bad-{name}.json', decision)
                with self.assertRaisesRegex(ValueError, code):
                    verify.review(report_path, path, self.folder / f'bad-review-{name}', root=self.root)
        tampered_report = copy.deepcopy(report)
        tampered_report['acceptance'] = 'accepted'
        report2 = self.supply('report-self-acceptance.json', tampered_report)
        decision = self.decision_for(report2, tampered_report)
        path = self.supply('decision-self-report.json', decision)
        with self.assertRaisesRegex(ValueError, 'SELF_ACCEPTANCE_FORBIDDEN'):
            verify.review(report2, path, self.folder / 'review-self-report', root=self.root)

    def test_review_rejects_fast_and_minimal_reports(self):
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        fast_out = self.folder / 'fast-run'
        fast_report = verify.run(self.root, self.path, 'fast', self.base, fast_out,
                                 plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(fast_report['status'], 'PASS')
        fast_path = fast_out / 'report.json'
        decision = self.decision_for(fast_path, fast_report)
        decision_path = self.supply('fast-decision.json', decision)
        with self.assertRaisesRegex(ValueError, 'REPORT_NOT_PASS'):
            verify.review(fast_path, decision_path, self.folder / 'review-fast', root=self.root)
        minimal = {'status': 'PASS', 'integration_authorized': False, 'manual_requirements': [],
                   'sha': 'a' * 40, 'base': 'b' * 40, 'policy_sha256': 'c' * 64,
                   'runner_sha256': 'd' * 64}
        minimal_path = self.supply('minimal-report.json', minimal)
        minimal_decision = {
            'version': 1, 'kind': 'review-decision', 'reviewer': 'x', 'decision': 'accepted',
            'report_sha256': verify.digest_file(minimal_path), 'sha': minimal['sha'],
            'base': minimal['base'], 'policy_sha256': minimal['policy_sha256'],
            'runner_sha256': minimal['runner_sha256'], 'manual_requirements': []}
        decision_path = self.supply('minimal-decision.json', minimal_decision)
        with self.assertRaisesRegex(ValueError, 'REVIEW_INVALID'):
            verify.review(minimal_path, decision_path, self.folder / 'review-minimal', root=self.root)

    def test_review_rejects_invalid_roots_and_impossible_check_fields(self):
        report_path, report = self.make_report()
        decision = self.decision_for(report_path, report)
        decision_path = self.supply('root-invalid-decision.json', decision)
        missing = self.folder / 'missing-root'
        with self.assertRaisesRegex(ValueError, 'Git repository root|existing directory'):
            verify.review(report_path, decision_path, self.folder / 'r-missing', root=missing)
        plain = self.folder / 'plain-root'
        plain.mkdir()
        with self.assertRaisesRegex(ValueError, 'Git repository root'):
            verify.review(report_path, decision_path, self.folder / 'r-plain', root=plain)
        file_root = self.folder / 'file-root'
        file_root.write_text('x')
        with self.assertRaisesRegex(ValueError, 'existing directory'):
            verify.review(report_path, decision_path, self.folder / 'r-file', root=file_root)
        variants = {
            'evidence_integrity': lambda c: c.update(evidence_integrity='PASS'),
            'bad_cwd': lambda c: c.update(cwd='../outside'),
            'dup_requirements': lambda c: c['requirements'].append(c['requirements'][0]),
            'device_id': lambda c: (c.update(id='con'), c.update(log='con.log')),
            'case_duplicate': None,
        }
        for name, mutate in variants.items():
            with self.subTest(name=name):
                tampered = copy.deepcopy(report)
                if name == 'case_duplicate':
                    second = copy.deepcopy(tampered['checks'][0])
                    second['id'] = tampered['checks'][0]['id'].upper()
                    second['log'] = second['id'] + '.log'
                    tampered['checks'].append(second)
                else:
                    mutate(tampered['checks'][0])
                tampered_path = self.supply(f'checks-{name}.json', tampered)
                decision = self.decision_for(tampered_path, tampered)
                decision_path = self.supply(f'checks-{name}-decision.json', decision)
                with self.assertRaisesRegex(ValueError, 'REVIEW_INVALID'):
                    verify.review(tampered_path, decision_path, self.folder / f'r-{name}', root=self.root)

    def test_review_output_inside_repo_or_symlink_parent_rejected(self):
        report_path, report = self.make_report()
        decision_path = self.supply('decision.json', self.decision_for(report_path, report))
        inside = self.root / 'review-inside'
        with self.assertRaises(ValueError):
            verify.review(report_path, decision_path, inside, root=self.root)
        self.assertFalse(inside.exists())
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              'review', '--report', str(report_path), '--decision', str(decision_path),
                              '--out', str(inside)], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertFalse(inside.exists())
        parent = self.folder / 'parent-real'
        parent.mkdir()
        alias = self.folder / 'parent-link'
        alias.symlink_to(parent, target_is_directory=True)
        outside_alias = self.folder / 'outside-alias'
        outside_alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            verify.review(report_path, decision_path, outside_alias / 'through-link', root=self.root)
        self.assertFalse((self.root / 'through-link').exists())

    def test_review_rejects_incomplete_check_schema(self):
        report_path, report = self.make_report()
        tampered = copy.deepcopy(report)
        tampered['checks'] = [{'id': 'unit', 'status': 'PASS', 'exit_code': 0,
                               'log_sha256': report['checks'][0]['log_sha256']}]
        tampered_path = self.supply('incomplete-check-report.json', tampered)
        decision = self.decision_for(tampered_path, tampered)
        decision_path = self.supply('incomplete-check-decision.json', decision)
        with self.assertRaisesRegex(ValueError, 'REVIEW_INVALID'):
            verify.review(tampered_path, decision_path, self.folder / 'review-incomplete', root=self.root)

    def test_review_rejects_bool_exit_code_and_requires_root(self):
        report_path, report = self.make_report()
        tampered = copy.deepcopy(report)
        tampered['checks'][0]['exit_code'] = False
        tampered_path = self.supply('bool-exit-report.json', tampered)
        decision = self.decision_for(tampered_path, tampered)
        decision_path = self.supply('bool-exit-decision.json', decision)
        with self.assertRaisesRegex(ValueError, 'REVIEW_INVALID'):
            verify.review(tampered_path, decision_path, self.folder / 'review-bool', root=self.root)
        decision = self.decision_for(report_path, report)
        decision_path = self.supply('root-decision.json', decision)
        with self.assertRaisesRegex(ValueError, '--root is required'):
            verify.review(report_path, decision_path, self.root / 'review-no-root')

    def test_review_existing_output_preserved(self):
        report_path, report = self.make_report()
        decision_path = self.supply('decision.json', self.decision_for(report_path, report))
        existing = self.folder / 'existing'
        existing.mkdir()
        (existing / 'review.json').write_text('keep')
        with self.assertRaises(FileExistsError):
            verify.review(report_path, decision_path, existing, root=self.root)
        self.assertEqual((existing / 'review.json').read_text(), 'keep')

    def test_review_rejects_bad_inputs_and_symlink_output(self):
        report_path, report = self.make_report()
        decision = self.decision_for(report_path, report)
        bad_json = self.folder / 'bad-decision.json'
        bad_json.write_text('{not json')
        with self.assertRaises(ValueError):
            verify.review(report_path, bad_json, self.folder / 'r1', root=self.root)
        duplicate = self.folder / 'duplicate-decision.json'
        duplicate.write_text('{"a":1,"a":1}')
        with self.assertRaises(ValueError):
            verify.review(report_path, duplicate, self.folder / 'r2', root=self.root)
        with self.assertRaises(ValueError):
            verify.review(self.folder / 'missing-report.json', self.supply('d.json', decision),
                          self.folder / 'r3', root=self.root)
        other = self.folder / 'other-review'
        link = self.folder / 'link-review'
        link.symlink_to(other)
        decision_path = self.supply('decision-link.json', decision)
        with self.assertRaisesRegex(ValueError, 'symbolic link'):
            verify.review(report_path, decision_path, link, root=self.root)
        self.assertFalse(other.exists())

    def test_review_cli_exit_codes(self):
        report_path, report = self.make_report()
        decision = self.decision_for(report_path, report)
        path = self.supply('cli-decision.json', decision)
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root), 'review',
                              '--report', str(report_path), '--decision', str(path),
                              '--out', str(self.folder / 'cli-review')], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'REVIEW accepted reviewer-1', run.stdout)
        self.assertTrue((self.folder / 'cli-review' / 'review.json').is_file())
        bad = copy.deepcopy(decision)
        bad['sha'] = '0' * 40
        bad_path = self.supply('cli-bad.json', bad)
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root), 'review',
                              '--report', str(report_path), '--decision', str(bad_path),
                              '--out', str(self.folder / 'cli-bad')], capture_output=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn(b'REPORT_BINDING_MISMATCH', run.stderr)
