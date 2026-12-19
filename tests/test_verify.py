import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch
import evidence
import playbooks
import verify


def policy():
    return {'version': 2, 'state': 'configured', 'protected_paths': ['AGENTS.md', '.agents', 'tests'],
            'requirements': [{'id': 'R1', 'source': 'SPEC#1', 'description': 'Check', 'method': 'machine'},
                             {'id': 'R2', 'source': 'SPEC#2', 'description': 'Review', 'method': 'manual'}],
            'checks': [{'id': 'unit', 'argv': [sys.executable, '-c', 'print("test")'], 'cwd': '.',
                        'timeout_seconds': 5, 'tier': 'fast', 'evidence_kind': 'general',
                        'requirements': ['R1']},
                       {'id': 'integration', 'argv': [sys.executable, '-c', 'print("live")'], 'cwd': '.',
                        'timeout_seconds': 5, 'tier': 'full', 'evidence_kind': 'acceptance',
                        'requirements': ['R1']}]}


class VerifyTests(unittest.TestCase):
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
        self.p = policy()
        self.path = self.folder / 'policy.json'
        self.out = self.folder / 'evidence'
        self.plan_path = self.folder / 'plan.json'
        self.task = 'T-01'
        self.plan = {'version': 1, 'base': self.base,
                     'tasks': [{'id': 'T-01', 'title': 'task', 'depends_on': [],
                                'writes': ['AGENTS.md', '.agents', 'tests', 'src', 'alias', 'outside', 'résumé'],
                                'resources': [], 'playbook': 'feature'}]}
        playbooks = Path(__file__).resolve().parents[1] / '.agents' / 'playbooks'
        shutil.copytree(playbooks, self.folder / 'playbooks')

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.root), *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'test')

    def run_checks(self, profile='full', base=True, *, plan=None, task=None, use_plan=True, evidence=()):
        self.path.write_text(json.dumps(self.p))
        if use_plan:
            self.plan_path.write_text(json.dumps(plan or self.plan))
        return verify.run(self.root, self.path, profile, self.base if base else None, self.out,
                          plan_path=self.plan_path if use_plan else None,
                          task_id=self.task if task is None else task,
                          evidence_paths=evidence)

    @unittest.skipUnless(sys.platform == 'linux', 'POSIX locale')
    def test_utf8_policy_in_ascii_locale(self):
        name = 'résumé'
        self.p['protected_paths'].append(name)
        (self.root / name).touch()
        self.commit()
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--policy', str(self.path),
                              '--root', str(self.root), 'run', '--profile', 'full', '--base', self.base,
                              '--plan', str(self.plan_path), '--task', 'T-01', '--out', str(self.out)],
                             env=dict(os.environ, LC_ALL='C', PYTHONUTF8='0'), capture_output=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn(b'PROTECTED_CHANGE_REQUIRES_POLICY_REVIEW', run.stdout + run.stderr)
        self.assertEqual(json.loads((self.out / 'report.json').read_bytes())['protected_changes'], [name])

    def test_hidden_tracked_changes(self):
        for flag in ('assume-unchanged', 'skip-worktree'):
            with self.subTest(flag=flag):
                self.out = self.folder / flag
                self.git('update-index', '--' + flag, 'AGENTS.md')
                (self.root / 'AGENTS.md').write_text('dirty')
                result = self.run_checks()
                self.assertEqual(result['status'], 'BLOCKED')
                self.assertIn(flag, result['reason'])
                self.assertTrue(all(c['status'] == 'NOT_RUN' for c in result['checks']))
                self.git('update-index', '--no-' + flag, 'AGENTS.md')
                self.git('restore', 'AGENTS.md')

    def test_replaced_baseline(self):
        (self.root / 'AGENTS.md').write_text('changed')
        self.commit()
        self.git('replace', self.base, verify.head(self.root))
        self.assertEqual(self.run_checks()['status'], 'BLOCKED')

    def test_alternate_index(self):
        with patch.dict(os.environ, GIT_INDEX_FILE=str(self.folder / 'other')), self.assertRaises(ValueError):
            self.run_checks()

    def test_changed_external_policy(self):
        self.p['checks'][0]['argv'] = [sys.executable, '-c', f'open({str(self.path)!r}, "w").write("null")']
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'VERIFICATION_INPUT_CHANGED')
        self.assertEqual(r['checks'][1]['status'], 'NOT_RUN')

    @unittest.skipUnless(os.name == 'posix', 'POSIX symlinks')
    def test_output_redirected(self):
        other = self.folder / 'other'
        self.out.symlink_to(other)
        with self.assertRaises(ValueError):
            self.run_checks()
        self.assertFalse(other.exists())
        self.out.unlink()
        self.p['checks'][0]['argv'] = [sys.executable, '-c',
            f'from pathlib import Path; p=Path({str(self.out)!r}); q=p.rename({str(other)!r}); p.symlink_to(q)']
        with self.assertRaisesRegex(ValueError, 'Evidence directory replaced'):
            self.run_checks()
        self.assertFalse((other / 'report.json').exists())
        self.assertFalse((other / 'integration.log').exists())

    @unittest.skipUnless(os.name == 'posix', 'POSIX open files')
    def test_same_bytes_different_log(self):
        log = self.out / 'unit.log'
        self.p['checks'][0]['argv'] = [sys.executable, '-c',
            f'from pathlib import Path; p=Path({str(log)!r}); p.unlink(); p.touch()']
        self.assertEqual(self.run_checks()['reason'], 'EVIDENCE_INTEGRITY_FAILURE')

    @unittest.skipUnless(os.name == 'posix', 'POSIX symlinks')
    def test_cwd_git_alias(self):
        (self.root / 'alias').symlink_to('.git')
        self.commit()
        self.p['checks'][0]['cwd'] = 'alias'
        self.assertEqual(self.run_checks()['checks'][0]['status'], 'BLOCKED')

    def test_nonportable_config(self):
        for key, value in [('id', 'Unit'), ('id', 'NUL.log'), ('cwd', 'src/*'),
                           ('cwd', '.GiT/refs'), ('cwd', '.. /else'), ('argv', ['\udcfe'])]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                p = policy()
                p['checks'][1][key] = value
                verify.validate(p)

    def test_bad_json_inputs(self):
        for raw in (b'\xff{}', b'{}' + b' ' * (4 * 1024 * 1024)):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                verify.load(self.path)

    def test_report_collision_preserves_file(self):
        report = self.out / 'report.json'
        self.p['checks'][0]['argv'] = [sys.executable, '-c', f'from pathlib import Path; Path({str(report)!r}).write_text("reserved")']
        with self.assertRaises(FileExistsError):
            self.run_checks()
        self.assertEqual(report.read_text(), 'reserved')

    @unittest.skipIf(sys.platform == 'win32', 'Open log replacement on POSIX')
    def test_current_log_replaced(self):
        log = self.out / 'unit.log'
        self.p['checks'][0]['argv'] = [sys.executable, '-c', f'from pathlib import Path; p=Path({str(log)!r}); p.unlink(); p.write_text("replacement")']
        self.assertEqual(self.run_checks()['status'], 'BLOCKED')

    def test_invalid_profile(self):
        with self.assertRaises(ValueError):
            self.run_checks('typo')

    def test_glob_protection(self):
        for path in ('tests/**', 'file?.py', 'src/[ab]'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                verify.validate(dict(self.p, protected_paths=['AGENTS.md', '.agents', path]))

    def test_protected_rename_out(self):
        (self.root / 'AGENTS.md').rename(self.root / 'elsewhere')
        self.commit()
        self.assertEqual(self.run_checks()['protected_changes'], ['AGENTS.md'])

    @unittest.skipUnless(sys.platform == 'linux', 'POSIX byte names')
    def test_non_utf8_protected_path(self):
        (self.root / 'tests').mkdir()
        (self.root / 'tests' / 'bad-\udcff').touch()
        self.commit()
        self.assertEqual(self.run_checks()['status'], 'BLOCKED')
        json.loads((self.out / 'report.json').read_text())

    def test_full(self):
        r = self.run_checks()
        if os.name == 'posix':
            self.assertEqual(self.out.stat().st_mode & 0o077, 0)
        self.assertEqual(r['status'], 'PASS')
        self.assertEqual(r['manual_requirements'], ['R2'])
        self.assertFalse(r['integration_authorized'])
        self.assertEqual(r['sha'], self.base)
        self.assertEqual(r['checks'][0]['log_sha256'], verify.digest_file(self.out / 'unit.log'))
        self.assertEqual(json.loads((self.out / 'report.json').read_text()), r)

    def test_fast_excludes_full(self):
        r = self.run_checks('fast')
        self.assertEqual([x['status'] for x in r['checks']], ['PASS', 'NOT_RUN'])

    def test_cli_makes_partial_scope_visible(self):
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'run', '--profile', 'fast',
                              '--base', self.base, '--plan', str(self.plan_path), '--task', 'T-01',
                              '--out', str(self.out)],
                             check=True, stdout=subprocess.PIPE)
        self.assertIn(b'PASS fast', run.stdout)
        self.assertIn(b'NOT_RUN=1 manual=1', run.stdout)

    def test_failure(self):
        self.p['checks'][0]['argv'] = [sys.executable, '-c', 'raise SystemExit(4)']
        r = self.run_checks()
        self.assertEqual(r['status'], 'FAIL')
        self.assertEqual(r['checks'][0]['exit_code'], 4)

    def test_missing_command(self):
        self.p['checks'][0]['argv'] = ['unavailable-command-93df0']
        self.assertEqual(self.run_checks()['status'], 'BLOCKED')

    def test_timeout(self):
        self.p['checks'][0].update(argv=[sys.executable, '-c', 'import time; time.sleep(8)'], timeout_seconds=1)
        r = self.run_checks()
        self.assertEqual(r['checks'][0]['reason'], 'TIMEOUT')
        self.assertEqual(r['status'], 'FAIL')

    def test_dirty(self):
        (self.root / 'untracked').touch()
        r = self.run_checks()
        self.assertEqual(r['reason'], 'DIRTY_WORKTREE')
        self.assertTrue(all(c['status'] == 'NOT_RUN' for c in r['checks']))

    def test_modified_by_check(self):
        self.p['checks'][0]['argv'] = [sys.executable, '-c', 'open("AGENTS.md", "w").write("changed")']
        r = self.run_checks()
        self.assertEqual(r['reason'], 'WORKTREE_CHANGED')
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['checks'][1]['status'], 'NOT_RUN')

    def test_previous_log_modified(self):
        self.p['checks'][1]['argv'] = [sys.executable, '-c', f'from pathlib import Path; Path({str(self.out / "unit.log")!r}).write_text("altered")']
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'EVIDENCE_INTEGRITY_FAILURE')

    def test_previous_log_deleted(self):
        self.p['checks'][1]['argv'] = [sys.executable, '-c', f'from pathlib import Path; Path({str(self.out / "unit.log")!r}).unlink()']
        self.assertEqual(self.run_checks()['reason'], 'EVIDENCE_INTEGRITY_FAILURE')

    def test_protected(self):
        (self.root / 'AGENTS.md').write_text('changed')
        self.commit()
        r = self.run_checks()
        self.assertEqual(r['protected_changes'], ['AGENTS.md'])
        self.assertEqual(r['status'], 'BLOCKED')

    def test_unprotected_commit(self):
        (self.root / 'src').write_text('changed')
        self.commit()
        self.assertEqual(self.run_checks()['status'], 'PASS')

    def test_draft(self):
        self.p.update(state='draft', checks=[], requirements=[])
        self.assertEqual(self.run_checks()['reason'], 'POLICY_DRAFT')

    def test_full_requires_base(self):
        with self.assertRaises(ValueError):
            self.run_checks(base=False)

    def test_missing_before_parent(self):
        self.out = self.folder / 'missing/../evidence'
        with self.assertRaises(ValueError):
            self.run_checks()
        self.assertFalse((self.folder / 'evidence').exists())

    def test_inside_output(self):
        self.out = self.root / 'logs'
        with self.assertRaises(ValueError):
            self.run_checks()

    def test_existing_output(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            self.run_checks()

    def test_coverage(self):
        self.p['requirements'].append({'id': 'R3', 'source': 'SPEC', 'description': 'Missing check', 'method': 'machine'})
        with self.assertRaises(ValueError):
            verify.validate(self.p)

    def test_duplicate_check(self):
        self.p['checks'].append(copy.deepcopy(self.p['checks'][0]))
        with self.assertRaises(ValueError):
            verify.validate(self.p)

    def test_path_escape(self):
        self.p['checks'][0]['cwd'] = '../other'
        with self.assertRaises(ValueError):
            verify.validate(self.p)

    def test_no_protected_rules(self):
        self.p['protected_paths'] = ['tests']
        with self.assertRaises(ValueError):
            verify.validate(self.p)

    def test_duplicate_json_keys(self):
        self.path.write_text('{"a":1,"a":2}')
        with self.assertRaises(ValueError):
            verify.load(self.path)

    @unittest.skipIf(sys.platform == 'win32', 'Symlink permissions vary')
    def test_symlink_cwd(self):
        (self.root / 'outside').symlink_to(self.folder, target_is_directory=True)
        self.commit()
        self.p['checks'][0]['cwd'] = 'outside'
        self.assertEqual(self.run_checks()['checks'][0]['status'], 'BLOCKED')

    def test_policy_v1_migration_message(self):
        with self.assertRaisesRegex(ValueError, 'POLICY_VERSION_MIGRATION_REQUIRED'):
            verify.validate(dict(self.p, version=1))

    def test_policy_v2_requires_evidence_kind(self):
        self.p['checks'][0].pop('evidence_kind')
        with self.assertRaises(ValueError):
            verify.validate(self.p)
        p = policy()
        p['checks'][0]['evidence_kind'] = 'unknown'
        with self.assertRaises(ValueError):
            verify.validate(p)

    def test_policy_v2_measure_config_validation(self):
        self.p['checks'][0]['measure'] = {'bench': 'bench/unit.json', 'min_kill_rate': 0.8}
        verify.validate(self.p)
        for measure in [{'bench': '../bench.json', 'min_kill_rate': 0.8},
                        {'bench': 'bench/*.json', 'min_kill_rate': 0.8},
                        {'bench': 'bench/unit.json', 'min_kill_rate': 0},
                        {'bench': 'bench/unit.json', 'min_kill_rate': 1.1},
                        {'bench': 'bench/unit.json', 'min_kill_rate': True}]:
            with self.subTest(measure=measure):
                p = policy()
                p['checks'][0]['measure'] = measure
                with self.assertRaises(ValueError):
                    verify.validate(p)

    def test_validate_cli_requires_playbook_directory(self):
        self.path.write_text(json.dumps(self.p))
        shutil.rmtree(self.folder / 'playbooks')
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--policy', str(self.path), 'validate'],
                             capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'Missing playbook directory', run.stderr)

    def test_evidence_written_with_machine_fields(self):
        r = self.run_checks()
        self.assertEqual(r['status'], 'PASS')
        self.assertEqual(r['version'], 2)
        ev_path = self.out / 'evidence.json'
        self.assertTrue(ev_path.is_file())
        self.assertEqual(r['evidence_sha256'], verify.digest_file(ev_path))
        document = json.loads(ev_path.read_text())
        self.assertEqual(document['kind'], 'run-evidence')
        self.assertEqual(document['task'], 'T-01')
        self.assertEqual(document['playbook']['id'], 'feature')
        self.assertEqual(len(document['records']), 2)
        for record in document['records']:
            self.assertEqual(set(record['observation']),
                             {'argv', 'cwd', 'status', 'exit_code', 'duration_seconds', 'log', 'log_sha256'})
            self.assertEqual(record['defeater']['kind'], 'replay_differs')
            self.assertEqual(record['defeater']['check'], record['check'])
            self.assertEqual(record['hashes']['code_sha256'], r['code_sha256'])
            self.assertEqual(record['hashes']['policy_sha256'], r['policy_sha256'])
            self.assertEqual(record['hashes']['runner_sha256'], r['runner_sha256'])
            self.assertEqual(record['hashes']['playbook_sha256'], r['playbook']['sha256'])
            self.assertEqual(record['hashes']['sha'], self.base)
        self.assertFalse(r['integration_authorized'])

    def test_scope_violation_blocks(self):
        (self.root / 'src').write_text('changed')
        self.commit()
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['writes'] = ['docs']
        r = self.run_checks(plan=plan)
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SCOPE_VIOLATION')
        self.assertEqual(r['findings'][0]['code'], 'SCOPE_VIOLATION')
        self.assertEqual(r['findings'][0]['where']['paths'], ['src'])
        self.assertTrue(all(c['status'] == 'NOT_RUN' for c in r['checks']))
        self.assertFalse((self.out / 'evidence.json').exists())

    def test_scope_allows_paths_inside_task_writes(self):
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'a.py').write_text('changed')
        self.commit()
        self.assertEqual(self.run_checks()['status'], 'PASS')

    def test_scope_rename_both_sides_checked(self):
        (self.root / 'src').write_text('changed')
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        (self.root / 'src').rename(self.root / 'moved')
        self.commit()
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['writes'] = ['moved']
        r = self.run_checks(plan=plan)
        self.assertEqual(r['reason'], 'SCOPE_VIOLATION')
        self.assertEqual(r['findings'][0]['where']['paths'], ['src'])

    def test_scope_plan_base_must_match_cli_base(self):
        plan = copy.deepcopy(self.plan)
        plan['base'] = '0' * 40
        with self.assertRaisesRegex(ValueError, 'Plan base does not match'):
            self.run_checks(plan=plan)

    def test_selected_task_requires_known_playbook(self):
        plan = copy.deepcopy(self.plan)
        del plan['tasks'][0]['playbook']
        with self.assertRaisesRegex(ValueError, 'declare a playbook'):
            self.run_checks(plan=plan)
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['playbook'] = 'unknown'
        with self.assertRaisesRegex(ValueError, 'unknown playbook'):
            self.run_checks(plan=plan)

    def test_v2_requires_plan_task_base(self):
        self.path.write_text(json.dumps(self.p))
        for profile in ('fast', 'full'):
            with self.subTest(profile=profile):
                with self.assertRaisesRegex(ValueError, '--base is required'):
                    verify.run(self.root, self.path, profile, None, self.out,
                               plan_path=self.plan_path, task_id='T-01')
                with self.assertRaisesRegex(ValueError, '--plan is required'):
                    verify.run(self.root, self.path, profile, self.base, self.out, task_id='T-01')
                with self.assertRaisesRegex(ValueError, '--task is required'):
                    verify.run(self.root, self.path, profile, self.base, self.out, plan_path=self.plan_path)

    def test_policy_v1_rejected_by_run_api_and_cli(self):
        legacy = dict(self.p, version=1)
        self.path.write_text(json.dumps(legacy))
        with self.assertRaisesRegex(ValueError, 'POLICY_VERSION_MIGRATION_REQUIRED'):
            verify.run(self.root, self.path, 'full', self.base, self.out,
                       plan_path=self.plan_path, task_id='T-01')
        self.plan_path.write_text(json.dumps(self.plan))
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'run', '--profile', 'full', '--base', self.base,
                              '--plan', str(self.plan_path), '--task', 'T-01', '--out', str(self.out)],
                             capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'POLICY_VERSION_MIGRATION_REQUIRED', run.stderr)

    def _write_generated_evidence(self, mutate=None):
        r = self.run_checks()
        self.assertEqual(r['status'], 'PASS')
        source = self.out / 'evidence.json'
        document = json.loads(source.read_text())
        if mutate is not None:
            mutate(document)
        target = self.folder / 'supplied-evidence.json'
        target.write_text(json.dumps(document))
        return target

    def test_feature_requires_acceptance_pass(self):
        self.p['checks'][1]['evidence_kind'] = 'general'
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'PLAYBOOK_EVIDENCE_MISSING')
        self.assertIn('PLAYBOOK_EVIDENCE_MISSING', {f['code'] for f in r['findings']})

    def test_refactoring_requires_behavior_pin_and_equivalence(self):
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['playbook'] = 'refactoring'
        self.p['checks'][0]['evidence_kind'] = 'behavior_pin'
        self.p['checks'][1]['evidence_kind'] = 'general'
        r = self.run_checks(plan=plan)
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'PLAYBOOK_EVIDENCE_MISSING')
        self.out = self.folder / 'second'
        self.p['checks'][1]['evidence_kind'] = 'equivalence'
        r = self.run_checks(plan=plan)
        self.assertEqual(r['status'], 'PASS')

    def _bug_fix_setup(self):
        self.p['checks'].append({
            'id': 'regression',
            'argv': [sys.executable, '-c',
                     "from pathlib import Path; raise SystemExit(Path('src/value').read_text() != 'fixed')"],
            'cwd': '.', 'timeout_seconds': 5, 'tier': 'fast',
            'evidence_kind': 'regression', 'requirements': ['R1']})
        self.plan['tasks'][0]['playbook'] = 'bug-fix'
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'value').write_text('broken')
        self.commit()
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        fail_out = self.folder / 'fail-out'
        failing = verify.run(self.root, self.path, 'full', self.base, fail_out,
                             plan_path=self.plan_path, task_id='T-01')
        self.assertNotEqual(failing['status'], 'PASS')
        failing_evidence = json.loads((fail_out / 'evidence.json').read_text())
        self.assertTrue(any(rec['check'] == 'regression' and rec['status'] == 'FAIL'
                            for rec in failing_evidence['records']))
        (self.root / 'src' / 'value').write_text('fixed')
        self.commit()
        return fail_out / 'evidence.json'

    def test_bug_fix_requires_failing_ancestor_evidence(self):
        failing_evidence = self._bug_fix_setup()
        out_no_ancestor = self.folder / 'no-ancestor'
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        blocked = verify.run(self.root, self.path, 'full', self.base, out_no_ancestor,
                             plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(blocked['status'], 'BLOCKED')
        self.assertEqual(blocked['reason'], 'PLAYBOOK_EVIDENCE_MISSING')
        out_fixed = self.folder / 'fixed-out'
        passed = verify.run(self.root, self.path, 'full', self.base, out_fixed,
                            plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[failing_evidence])
        self.assertEqual(passed['status'], 'PASS')

    def test_bug_fix_rejects_invalid_ancestor_chain(self):
        failing_evidence = self._bug_fix_setup()
        original = json.loads(failing_evidence.read_text())

        def forged_exclusion(document):
            digest = verify.git_tree_digest(self.root, document['sha'], ['src/value'])
            document['excluded_paths'] = ['src/value']
            document['hashes']['code_sha256'] = digest
            for record in document['records']:
                record['hashes']['code_sha256'] = digest

        def field_hash(field, value):
            def mutate(document):
                document['hashes'][field] = value
                for record in document['records']:
                    record['hashes'][field] = value
            return mutate

        def base_change(document):
            document['base'] = '0' * 40
            for record in document['records']:
                record['hashes']['base'] = '0' * 40

        def playbook_change(document):
            document['playbook']['sha256'] = 'f' * 64
            for record in document['records']:
                record['hashes']['playbook_sha256'] = 'f' * 64

        target = verify.head(self.root)
        tree = subprocess.check_output(
            ['git', '-C', str(self.root), 'rev-parse', target + '^{tree}']).decode().strip()
        descendant = subprocess.run(
            ['git', '-C', str(self.root), 'commit-tree', tree, '-p', target],
            input=b'descendant\n', check=True, capture_output=True).stdout.decode().strip()

        target_digest = verify.git_tree_digest(self.root, target)

        def descendant_change(document):
            document['sha'] = descendant
            document['hashes']['code_sha256'] = target_digest
            for record in document['records']:
                record['hashes']['sha'] = descendant
                record['hashes']['code_sha256'] = target_digest

        variants = {
            'wrong_check_schema': (lambda d: d['records'][-1].update(check='unit'), {'EVIDENCE_INVALID'}),
            'wrong_policy_hash': (field_hash('policy_sha256', 'f' * 64),
                                  {'STALE_EVIDENCE', 'PLAYBOOK_EVIDENCE_MISSING'}),
            'wrong_runner_hash': (field_hash('runner_sha256', 'f' * 64),
                                  {'STALE_EVIDENCE', 'PLAYBOOK_EVIDENCE_MISSING'}),
            'wrong_playbook_hash': (playbook_change,
                                    {'STALE_EVIDENCE', 'PLAYBOOK_EVIDENCE_MISSING'}),
            'wrong_tree_hash': (field_hash('code_sha256', 'f' * 64),
                                {'STALE_EVIDENCE', 'PLAYBOOK_EVIDENCE_MISSING'}),
            'wrong_base': (base_change, {'STALE_EVIDENCE', 'PLAYBOOK_EVIDENCE_MISSING'}),
            'descendant_sha': (descendant_change, {'STALE_EVIDENCE', 'PLAYBOOK_EVIDENCE_MISSING'}),
            'forged_exclusion': (forged_exclusion, {'EVIDENCE_INVALID'}),
        }
        for name, (mutate, expected) in variants.items():
            with self.subTest(name=name):
                document = copy.deepcopy(original)
                mutate(document)
                path = self.folder / f'{name}.json'
                path.write_text(json.dumps(document))
                out = self.folder / f'out-{name}'
                result = verify.run(self.root, self.path, 'full', self.base, out,
                                    plan_path=self.plan_path, task_id='T-01',
                                    evidence_paths=[path])
                self.assertEqual(result['status'], 'BLOCKED')
                codes = {f['code'] for f in result['findings']}
                self.assertTrue(expected <= codes, (name, codes))

    def test_stale_evidence_blocks(self):
        supplied = self._write_generated_evidence()
        self.p['checks'][0]['argv'] = [sys.executable, '-c', 'print("changed")']
        self.out = self.folder / 'stale-out'
        r = self.run_checks(evidence=[supplied])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'STALE_EVIDENCE')
        self.assertIn('STALE_EVIDENCE', {f['code'] for f in r['findings']})

    def test_orphan_evidence_blocks(self):
        def mutate(document):
            document['records'][0]['requirement'] = 'R-ORPHAN'
        supplied = self._write_generated_evidence(mutate)
        self.out = self.folder / 'orphan-out'
        r = self.run_checks(evidence=[supplied])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'ORPHANED_EVIDENCE')

    def test_missing_observation_blocks(self):
        supplied = self._write_generated_evidence(lambda d: d['records'][0].pop('observation'))
        self.out = self.folder / 'missing-observation'
        r = self.run_checks(evidence=[supplied])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'MISSING_OBSERVATION')
        self.assertIn('MISSING_OBSERVATION', {f['code'] for f in r['findings']})

    def test_missing_defeater_blocks(self):
        supplied = self._write_generated_evidence(lambda d: d['records'][0].pop('defeater'))
        self.out = self.folder / 'missing-defeater'
        r = self.run_checks(evidence=[supplied])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'MISSING_DEFEATER')
        self.assertIn('MISSING_DEFEATER', {f['code'] for f in r['findings']})

    def test_free_text_defeater_rejected(self):
        supplied = self._write_generated_evidence(lambda d: d['records'][0].update(defeater='it would fail'))
        self.out = self.folder / 'free-text'
        r = self.run_checks(evidence=[supplied])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertIn('EVIDENCE_INVALID', {f['code'] for f in r['findings']})

    def test_self_acceptance_keys_forbidden(self):
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['acceptance'] = 'accepted'
        self.out = self.folder / 'self-acceptance-plan'
        r = self.run_checks(plan=plan)
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        self.assertEqual(r['findings'][0]['code'], 'SELF_ACCEPTANCE_FORBIDDEN')
        saved = json.loads((self.out / 'report.json').read_text())
        self.assertEqual(saved['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        p = policy()
        p['acceptance'] = 'accepted'
        with self.assertRaisesRegex(ValueError, 'SELF_ACCEPTANCE_FORBIDDEN'):
            verify.validate(p)
        self.path.write_text(json.dumps(p))
        self.plan_path.write_text(json.dumps(self.plan))
        self.out = self.folder / 'self-acceptance-policy'
        r = verify.run(self.root, self.path, 'full', self.base, self.out,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        self.assertTrue((self.out / 'report.json').is_file())
        self.out = self.folder / 'self-acceptance-base'
        supplied = self._write_generated_evidence(lambda d: d.update(acceptance='accepted'))
        self.out = self.folder / 'self-acceptance'
        r = self.run_checks(evidence=[supplied])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        self.assertNotIn('accepted', json.dumps(r))

    def test_unproved_machine_requirement_blocks(self):
        self.p['requirements'].append({'id': 'R3', 'source': 'SPEC#3', 'description': 'Other', 'method': 'machine'})
        self.p['checks'][1]['requirements'] = ['R3']
        self.p['checks'][0]['argv'] = ['unavailable-command-9f3a']
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'UNPROVED_REQUIREMENT')
        self.assertIn('UNPROVED_REQUIREMENT', {f['code'] for f in r['findings']})

    def test_code_digest_excludes_evidence_path(self):
        (self.root / 'evidence.json').write_text('one')
        self.commit()
        first = verify.head(self.root)
        digest = verify.git_tree_digest(self.root, first, ['evidence.json'])
        (self.root / 'evidence.json').write_text('two')
        self.commit()
        second = verify.head(self.root)
        self.assertEqual(digest, verify.git_tree_digest(self.root, second, ['evidence.json']))
        self.assertNotEqual(digest, verify.git_tree_digest(self.root, second))

    @unittest.skipUnless(sys.platform == 'linux', 'POSIX byte names')
    def test_scope_non_utf8_path_blocks_and_report_serializes(self):
        (self.root / 'bad-\udcff').touch()
        self.commit()
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SCOPE_VIOLATION')
        saved = json.loads((self.out / 'report.json').read_text())
        self.assertEqual(saved['reason'], 'SCOPE_VIOLATION')
        self.assertEqual(saved['findings'][0]['code'], 'SCOPE_VIOLATION')
        self.assertEqual(len(saved['findings'][0]['where']['paths']), 1)

    def test_bug_fix_evidence_file_inside_repo_is_excluded_from_code_hash(self):
        failing_evidence = self._bug_fix_setup()
        destination = self.root / 'failing-evidence.json'
        shutil.copyfile(failing_evidence, destination)
        self.commit()
        self.plan['tasks'][0]['writes'].append('failing-evidence.json')
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        out = self.folder / 'in-repo-evidence'
        result = verify.run(self.root, self.path, 'full', self.base, out,
                            plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[destination])
        self.assertEqual(result['status'], 'PASS')
        document = json.loads((out / 'evidence.json').read_text())
        self.assertEqual(document['excluded_paths'], ['failing-evidence.json'])
        replay = verify.run_replay(self.root, self.path, out / 'evidence.json', self.folder / 'replay-in-repo')
        self.assertEqual(replay['status'], 'PASS')
        self.assertTrue(all(item['match'] for item in replay['records']))

    def test_evidence_contradictions_and_check_binding_blocked(self):
        original = json.loads(self._write_generated_evidence().read_text())

        def contradictory(doc):
            record = doc['records'][0]
            record['status'] = 'FAIL'
            record['exit_code'] = 1
            record['defeater']['expected_status'] = 'FAIL'
            record['defeater']['expected_exit_code'] = 1

        def zero_exit_fail(doc):
            record = doc['records'][0]
            for target in (record, record['observation']):
                target['status'] = 'FAIL'
                target['exit_code'] = 0
            record['defeater']['expected_status'] = 'FAIL'
            record['defeater']['expected_exit_code'] = 0

        def retargeted(doc):
            record = doc['records'][0]
            record['check'] = 'integration'
            record['evidence_kind'] = 'acceptance'
            record['defeater']['check'] = 'integration'
            doc['records'] = [record]

        for name, mutate, code in (
                ('contradictory', contradictory, 'EVIDENCE_INVALID'),
                ('zero_exit_fail', zero_exit_fail, 'EVIDENCE_INVALID'),
                ('retargeted', retargeted, 'EVIDENCE_INVALID')):
            with self.subTest(name=name):
                document = copy.deepcopy(original)
                mutate(document)
                if name == 'retargeted':
                    self.assertEqual(evidence.validate_run_evidence(document), [])
                else:
                    self.assertTrue(evidence.validate_run_evidence(document))
                path = self.folder / f'{name}-evidence.json'
                path.write_text(json.dumps(document))
                self.out = self.folder / f'out-{name}'
                result = self.run_checks(evidence=[path])
                self.assertEqual(result['status'], 'BLOCKED')
                self.assertIn(code, {f['code'] for f in result['findings']})
                self.assertNotEqual(result['status'], 'PASS')

    def test_evidence_schema_strict_types(self):
        original = json.loads(self._write_generated_evidence().read_text())
        variants = {
            'bool_version': lambda d: d.update(version=True),
            'extra_record_key': lambda d: d['records'][0].update(extra=1),
            'bad_reason': lambda d: d['records'][0].update(reason={'text': 'x'}),
            'duplicate_record': lambda d: d['records'].append(copy.deepcopy(d['records'][0])),
            'bool_exit': lambda d: (d['records'][0].update(exit_code=False),
                                    d['records'][0]['observation'].update(exit_code=False),
                                    d['records'][0]['defeater'].update(expected_exit_code=False)),
            'bad_measurement_ref': lambda d: d['measurements'].append({'check': 'unit'}),
        }
        for name, mutate in variants.items():
            with self.subTest(name=name):
                document = copy.deepcopy(original)
                mutate(document)
                self.assertTrue(evidence.validate_run_evidence(document), name)

    def test_unhashable_config_values_block_cli(self):
        self.p['checks'][0]['evidence_kind'] = ['general']
        self.path.write_text(json.dumps(self.p))
        with self.assertRaises(ValueError):
            verify.validate(self.p)
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--policy', str(self.path), 'validate'],
                             capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'BLOCKED', run.stderr)
        self.assertNotIn(b'Traceback', run.stderr)
        bad = copy.deepcopy(playbooks.load_playbook(self.folder / 'playbooks', 'feature').__dict__)
        playbook_data = json.loads((self.folder / 'playbooks' / 'feature.json').read_text())
        playbook_data['required_evidence'][0]['kind'] = ['acceptance']
        (self.folder / 'playbooks' / 'feature.json').write_text(json.dumps(playbook_data))
        self.p = policy()
        self.path.write_text(json.dumps(self.p))
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--policy', str(self.path), 'validate'],
                             capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'BLOCKED', run.stderr)
        self.assertNotIn(b'Traceback', run.stderr)
        self.assertIsNotNone(bad)

    def test_non_git_project_and_empty_repository_messages(self):
        plain = self.folder / 'plain'
        plain.mkdir()
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        with self.assertRaisesRegex(ValueError, 'Git repository'):
            verify.run(plain, self.path, 'full', self.base, self.folder / 'plain-out',
                       plan_path=self.plan_path, task_id='T-01')
        empty = self.folder / 'empty-git'
        empty.mkdir()
        subprocess.run(['git', '-C', str(empty), 'init', '-q'], check=True)
        with self.assertRaisesRegex(ValueError, 'at least one commit'):
            verify.run(empty, self.path, 'full', self.base, self.folder / 'empty-out',
                       plan_path=self.plan_path, task_id='T-01')

    def test_scope_deletion_blocks(self):
        (self.root / 'src').write_text('old')
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        (self.root / 'src').unlink()
        self.commit()
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['writes'] = ['docs']
        r = self.run_checks(plan=plan)
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SCOPE_VIOLATION')
        self.assertEqual(r['findings'][0]['where']['paths'], ['src'])

    def test_code_digest_covers_file_mode(self):
        tool = self.root / 'tool.sh'
        tool.write_text('#!/bin/sh\nexit 0\n')
        self.commit()
        first = verify.head(self.root)
        first_digest = verify.git_tree_digest(self.root, first)
        tool.chmod(0o755)
        self.commit()
        second = verify.head(self.root)
        self.assertNotEqual(first_digest, verify.git_tree_digest(self.root, second))

    def test_fail_with_gate_findings_and_blocked_check_reason(self):
        self.p['checks'][1]['evidence_kind'] = 'general'
        self.p['checks'][0]['argv'] = [sys.executable, '-c', 'raise SystemExit(1)']
        r = self.run_checks()
        self.assertEqual(r['status'], 'FAIL')
        self.assertEqual(r['reason'], 'PLAYBOOK_EVIDENCE_MISSING')
        self.assertIn('PLAYBOOK_EVIDENCE_MISSING', {f['code'] for f in r['findings']})
        self.out = self.folder / 'blocked-check'
        self.p = policy()
        self.p['checks'][0]['argv'] = ['unavailable-command-blocked']
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'CHECK_BLOCKED')

    @unittest.skipIf(sys.platform == 'win32', 'Symlink permissions vary')
    def test_symlink_evidence_input_rejected(self):
        valid = self._write_generated_evidence()
        link = self.folder / 'evidence-link.json'
        link.symlink_to(valid)
        with self.assertRaisesRegex(ValueError, 'without symbolic links'):
            self.run_checks(evidence=[link])

    def test_run_detects_playbook_change_during_check(self):
        playbook_file = self.folder / 'playbooks' / 'feature.json'
        self.p['checks'][0]['argv'] = [
            sys.executable, '-c',
            f"from pathlib import Path; p=Path({str(playbook_file)!r}); "
            "p.write_text(p.read_text() + ' '); print('ok')"]
        r = self.run_checks()
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'VERIFICATION_INPUT_CHANGED')
        self.assertTrue((self.out / 'report.json').is_file())

    def test_sha256_git_repository_roundtrip(self):
        sha_root = self.folder / 'sha256-repo'
        sha_root.mkdir()
        init = subprocess.run(['git', '-C', str(sha_root), 'init', '-q', '--object-format=sha256'],
                              capture_output=True)
        if init.returncode != 0:
            self.skipTest('Git does not support SHA-256 repositories')
        for args in (('config', 'user.name', 'Test'), ('config', 'user.email', 'test@example.invalid')):
            subprocess.run(['git', '-C', str(sha_root), *args], check=True)
        (sha_root / 'AGENTS.md').write_text('baseline')
        (sha_root / 'src').mkdir()
        (sha_root / 'src' / 'value.py').write_text('good')
        subprocess.run(['git', '-C', str(sha_root), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(sha_root), 'commit', '-qm', 'base'], check=True)
        base = verify.head(sha_root)
        self.assertEqual(len(base), 64)
        bench_dir = self.folder / 'sha-bench'
        bench_dir.mkdir()
        (bench_dir / 'm1.py').write_text('bad')
        (bench_dir / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [{'id': 'm1', 'class': 'logic', 'file': 'm1.py'}]}))
        policy_path = self.folder / 'sha256-policy.json'
        policy_doc = {
            'version': 2, 'state': 'configured', 'protected_paths': ['AGENTS.md', '.agents'],
            'requirements': [{'id': 'R1', 'source': 'SPEC', 'description': 'value is good', 'method': 'machine'}],
            'checks': [{'id': 'unit', 'argv': [sys.executable, '-c',
                                               "from pathlib import Path; raise SystemExit(Path('src/value.py').read_text() != 'good')"],
                        'cwd': '.', 'timeout_seconds': 5, 'tier': 'fast', 'evidence_kind': 'acceptance',
                        'requirements': ['R1'],
                        'measure': {'bench': 'sha-bench/unit.json', 'min_kill_rate': 0.5}}]}
        policy_path.write_text(json.dumps(policy_doc))
        plan_path = self.folder / 'sha256-plan.json'
        plan_path.write_text(json.dumps({'version': 1, 'base': base, 'tasks': [
            {'id': 'T-01', 'title': 'task', 'depends_on': [], 'writes': ['src', 'AGENTS.md'],
             'resources': [], 'playbook': 'feature'}]}))
        measurement_out = self.folder / 'sha-measure'
        artifact = verify.run_measure(sha_root, policy_path, 'unit', measurement_out)
        self.assertEqual(artifact['status'], 'PASS')
        self.assertEqual(len(artifact['sha']), 64)
        self.assertEqual(evidence.validate_measurement(artifact), [])
        out = self.folder / 'sha-run'
        report = verify.run(sha_root, policy_path, 'full', base, out,
                            plan_path=plan_path, task_id='T-01',
                            evidence_paths=[measurement_out / 'measurement.json'])
        self.assertEqual(report['status'], 'PASS')
        self.assertEqual(len(report['sha']), 64)
        evidence_doc = json.loads((out / 'evidence.json').read_text())
        self.assertEqual(evidence.validate_run_evidence(evidence_doc), [])
        replay = verify.run_replay(sha_root, policy_path, out / 'evidence.json', self.folder / 'sha-replay')
        self.assertEqual(replay['status'], 'PASS')
        decision = {'version': 1, 'kind': 'review-decision', 'reviewer': 'r', 'decision': 'accepted',
                    'report_sha256': verify.digest_file(out / 'report.json'),
                    'sha': report['sha'], 'base': report['base'],
                    'policy_sha256': report['policy_sha256'], 'runner_sha256': report['runner_sha256'],
                    'manual_requirements': []}
        decision_path = self.folder / 'sha-decision.json'
        decision_path.write_text(json.dumps(decision))
        record = verify.review(out / 'report.json', decision_path, self.folder / 'sha-review', root=sha_root)
        self.assertEqual(record['decision'], 'accepted')
        self.assertEqual(len(record['sha']), 64)

    def test_huge_integer_values_block_without_overflow(self):
        original = json.loads(self._write_generated_evidence().read_text())
        document = copy.deepcopy(original)
        document['records'][0]['observation']['duration_seconds'] = 10 ** 400
        self.assertIn('EVIDENCE_INVALID',
                      {f.code for f in evidence.validate_run_evidence(document)})
        path = self.folder / 'huge-duration.json'
        path.write_text(json.dumps(document))
        self.out = self.folder / 'huge-out'
        result = self.run_checks(evidence=[path])
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertIn('EVIDENCE_INVALID', {f['code'] for f in result['findings']})
        self.assertTrue((self.out / 'report.json').is_file())

    def test_repo_relative_resolves_parent_symlink(self):
        real = self.root / 'real'
        real.mkdir()
        (real / 'evidence.json').write_text('{}')
        alias = self.root / 'alias-dir'
        alias.symlink_to('real', target_is_directory=True)
        self.assertEqual(verify.repo_relative(alias / 'evidence.json', self.root), 'real/evidence.json')

    def test_scope_parent_path_outside_writes_blocks(self):
        (self.root / 'src').write_text('file')
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        (self.root / 'src').unlink()
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'child.py').write_text('child')
        self.commit()
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['writes'] = ['AGENTS.md', 'src/child.py']
        r = self.run_checks(plan=plan)
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'SCOPE_VIOLATION')
        self.assertEqual(r['findings'][0]['where']['paths'], ['src'])

    def test_bug_fix_stray_ancestor_artifact_is_stale(self):
        failing_evidence = self._bug_fix_setup()
        document = json.loads(failing_evidence.read_text())
        document['records'] = [record for record in document['records']
                               if record.get('evidence_kind') != 'regression']
        self.assertTrue(document['records'])
        stray = self.folder / 'stray-ancestor.json'
        stray.write_text(json.dumps(document))
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        result = verify.run(self.root, self.path, 'full', self.base, self.folder / 'stray-out',
                            plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[failing_evidence, stray])
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'STALE_EVIDENCE')
        self.assertIn('STALE_EVIDENCE', {finding['code'] for finding in result['findings']})

    def test_stale_old_commit_evidence_blocks_feature_and_fast(self):
        self.run_checks()
        old_evidence = self.out / 'evidence.json'
        (self.root / 'src').write_text('changed')
        self.commit()
        self.out = self.folder / 'stale-feature'
        r = self.run_checks(evidence=[old_evidence])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'STALE_EVIDENCE')
        self.out = self.folder / 'stale-fast'
        r_fast = self.run_checks('fast', evidence=[old_evidence])
        self.assertEqual(r_fast['status'], 'BLOCKED')
        self.assertEqual(r_fast['reason'], 'STALE_EVIDENCE')

    def test_stale_old_commit_evidence_blocks_refactoring(self):
        ref_policy = policy()
        ref_policy['checks'][0]['evidence_kind'] = 'behavior_pin'
        ref_policy['checks'][1]['evidence_kind'] = 'equivalence'
        ref_plan = copy.deepcopy(self.plan)
        ref_plan['tasks'][0]['playbook'] = 'refactoring'
        self.path.write_text(json.dumps(ref_policy))
        self.plan_path.write_text(json.dumps(ref_plan))
        base_out = self.folder / 'ref-base'
        first = verify.run(self.root, self.path, 'full', self.base, base_out,
                           plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(first['status'], 'PASS')
        (self.root / 'src').write_text('changed')
        self.commit()
        second = verify.run(self.root, self.path, 'full', self.base, self.folder / 'ref-stale',
                            plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[base_out / 'evidence.json'])
        self.assertEqual(second['status'], 'BLOCKED')
        self.assertEqual(second['reason'], 'STALE_EVIDENCE')

    def test_nonliteral_in_repo_evidence_path_is_not_emitted_in_exclusions(self):
        (self.root / 'dir').mkdir()
        weird = self.root / 'dir' / 'ev*.json'
        placeholder = self.root / 'marker.txt'
        placeholder.write_text('x')
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        measurement = {
            'version': 1, 'kind': 'measurement', 'check': 'unit', 'sha': self.base,
            'hashes': {'code_sha256': verify.git_tree_digest(self.root, self.base),
                       'policy_sha256': '2' * 64,
                       'runner_sha256': '3' * 64, 'bench_sha256': '4' * 64,
                       'clean_sha256': None, 'mutants': {'m1': '5' * 64}},
            'observation': {
                'clean': {'status': 'PASS', 'exit_code': 0, 'reason': None,
                          'log': 'clean.log', 'log_sha256': '6' * 64},
                'results': [{'id': 'm1', 'class': 'logic', 'status': 'KILLED', 'exit_code': 1,
                             'reason': None, 'log': 'mutant-m1.log', 'log_sha256': '7' * 64}],
                'counts': {'killed': 1, 'survived': 0, 'invalid': 0}, 'kill_rate': 1.0},
            'defeater': {'kind': 'measurement_replay_differs', 'check': 'unit', 'expected_kill_rate': 1.0},
            'min_kill_rate': 0.5, 'status': 'PASS', 'reason': None,
        }
        self.assertEqual(evidence.validate_measurement(measurement), [])
        weird.write_text(json.dumps(measurement))
        self.commit()
        self.base = verify.head(self.root)
        self.plan['base'] = self.base
        r = self.run_checks(evidence=[weird])
        self.assertEqual(r['status'], 'BLOCKED')
        self.assertEqual(r['reason'], 'ORPHANED_EVIDENCE')
        self.assertEqual(r['excluded_paths'], [])
        document = json.loads((self.out / 'evidence.json').read_text())
        self.assertEqual(document['excluded_paths'], [])
        self.assertEqual(evidence.validate_run_evidence(document), [])

    def test_unicode_in_repo_evidence_replays_in_ascii_locale(self):
        failing_evidence = self._bug_fix_setup()
        destination = self.root / 'résumé-evidence.json'
        shutil.copyfile(failing_evidence, destination)
        self.commit()
        self.plan['tasks'][0]['writes'].append('résumé-evidence.json')
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        out = self.folder / 'unicode-inrepo'
        result = verify.run(self.root, self.path, 'full', self.base, out,
                            plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[destination])
        self.assertEqual(result['status'], 'PASS')
        document = json.loads((out / 'evidence.json').read_text())
        self.assertEqual(document['excluded_paths'], ['résumé-evidence.json'])
        replay_out = self.folder / 'unicode-replay'
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'replay', '--evidence', str(out / 'evidence.json'),
                              '--out', str(replay_out)],
                             env=dict(os.environ, LC_ALL='C', PYTHONUTF8='0'), capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'PASS replay', run.stdout)

    def test_git_object_store_env_overrides_rejected(self):
        for variable in ('GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE'):
            with self.subTest(variable=variable), \
                    patch.dict(os.environ, {variable: '/tmp/fake'}), \
                    self.assertRaisesRegex(ValueError, 'Remove Git'):
                self.run_checks()

    def test_timeout_race_with_zero_exit_is_consistent_failure(self):
        class FakeProcess:
            pid = 12345
            returncode = 0
            calls = 0
            def wait(self, timeout=None):
                self.calls += 1
                if timeout is not None:
                    raise subprocess.TimeoutExpired(cmd='x', timeout=timeout)
                return 0
        out = self.folder / 'timeout-race'
        out.mkdir()
        item = {'id': 'unit', 'argv': ['fake'], 'cwd': '.', 'timeout_seconds': 1, 'requirements': ['R1']}
        with patch('kit_common.subprocess.Popen', return_value=FakeProcess()), \
                patch('kit_common.os.killpg', return_value=None):
            result, _ = verify.execute(self.root, item, out)
        self.assertEqual(result['status'], 'FAIL')
        self.assertEqual(result['exit_code'], 1)
        self.assertEqual(result['reason'], 'TIMEOUT')

    def test_bug_fix_same_check_requires_same_check_id(self):
        custom = policy()
        custom['checks'][0]['evidence_kind'] = 'regression'
        custom['checks'][1]['evidence_kind'] = 'regression'
        custom['checks'][1]['argv'] = [sys.executable, '-c', 'raise SystemExit(1)']
        self.p = custom
        self.plan['tasks'][0]['playbook'] = 'bug-fix'
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'a').write_text('v1')
        self.commit()
        fail_out = self.folder / 'same-check-fail'
        failing = verify.run(self.root, self.path, 'full', self.base, fail_out,
                             plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(failing['status'], 'FAIL')
        (self.root / 'src' / 'a').write_text('v2')
        self.commit()
        final = verify.run(self.root, self.path, 'full', self.base, self.folder / 'same-check-final',
                           plan_path=self.plan_path, task_id='T-01',
                           evidence_paths=[fail_out / 'evidence.json'])
        self.assertEqual(final['status'], 'FAIL')
        self.assertEqual(final['reason'], 'PLAYBOOK_EVIDENCE_MISSING')
        self.assertIn('PLAYBOOK_EVIDENCE_MISSING', {f['code'] for f in final['findings']})

    def test_unicode_policy_cwd_in_ascii_locale(self):
        (self.root / 'café').mkdir()
        (self.root / 'café' / 'marker.txt').write_text('x')
        self.commit()
        self.plan['tasks'][0]['writes'].append('café')
        self.p['checks'][0]['cwd'] = 'café'
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'run', '--profile', 'full', '--base', self.base,
                              '--plan', str(self.plan_path), '--task', 'T-01', '--out', str(self.out)],
                             env=dict(os.environ, LC_ALL='C', PYTHONUTF8='0', PYTHONCOERCECLOCALE='0'),
                             capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'PASS full', run.stdout)

    def test_find_acceptance_keys_handles_deep_and_wide(self):
        nested = {'accepted': 'yes'}
        for _ in range(5000):
            nested = {'k': nested}
        finding = evidence.find_acceptance_keys(nested)
        self.assertIsNotNone(finding)
        expected = '$' + '.k' * 5000 + '.accepted'
        self.assertEqual(finding.where['path'], expected)
        self.assertIn(expected, finding.message)
        lists = {'accepted': 'yes'}
        for _ in range(10):
            lists = [lists]
        self.assertEqual(evidence.find_acceptance_keys(lists).where['path'],
                         '$' + '[0]' * 10 + '.accepted')
        self.assertIsNone(evidence.find_acceptance_keys([0] * 200000))
        deep_clear = {'leaf': 1}
        for _ in range(1500):
            deep_clear = {'k' * 100: deep_clear}
        tracemalloc.start()
        try:
            self.assertIsNone(evidence.find_acceptance_keys(deep_clear))
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 16 * 1024 * 1024)

    def test_ascii_stdout_does_not_change_exit_status(self):
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(self.plan))
        out = self.folder / 'out-проверка'
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'run', '--profile', 'full', '--base', self.base,
                              '--plan', str(self.plan_path), '--task', 'T-01', '--out', str(out)],
                             env=dict(os.environ, PYTHONIOENCODING='ascii'), capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'PASS full', run.stdout)
        self.assertNotIn(b'Traceback', run.stderr)
        self.assertEqual(json.loads((out / 'report.json').read_text())['status'], 'PASS')

    def test_cli_plan_self_acceptance_writes_report(self):
        plan = copy.deepcopy(self.plan)
        plan['tasks'][0]['acceptance'] = 'accepted'
        self.path.write_text(json.dumps(self.p))
        self.plan_path.write_text(json.dumps(plan))
        run = subprocess.run([sys.executable, '-B', verify.__file__, '--root', str(self.root),
                              '--policy', str(self.path), 'run', '--profile', 'full', '--base', self.base,
                              '--plan', str(self.plan_path), '--task', 'T-01', '--out', str(self.out)],
                             capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertNotIn(b'Traceback', run.stderr)
        report = json.loads((self.out / 'report.json').read_text())
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        self.assertEqual(report['findings'][0]['code'], 'SELF_ACCEPTANCE_FORBIDDEN')
