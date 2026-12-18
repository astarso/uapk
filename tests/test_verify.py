import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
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

    def run_checks(self, profile='full', base=True, *, plan=None, task=None, use_plan=True):
        self.path.write_text(json.dumps(self.p))
        if use_plan:
            self.plan_path.write_text(json.dumps(plan or self.plan))
        return verify.run(self.root, self.path, profile, self.base if base else None, self.out,
                          plan_path=self.plan_path if use_plan else None,
                          task_id=self.task if task is None else task)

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
        with self.assertRaisesRegex(ValueError, '--base is required'):
            verify.run(self.root, self.path, 'full', None, self.out, plan_path=self.plan_path, task_id='T-01')
        with self.assertRaisesRegex(ValueError, '--plan is required'):
            verify.run(self.root, self.path, 'full', self.base, self.out, task_id='T-01')
        with self.assertRaisesRegex(ValueError, '--task is required'):
            verify.run(self.root, self.path, 'full', self.base, self.out, plan_path=self.plan_path)
