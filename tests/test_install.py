import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import install


class InstallationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'new project'

    def test_preview_then_install(self):
        count = install.install(self.root, dry_run=True)
        self.assertFalse(self.root.exists())
        self.assertEqual(install.install(self.root), count)
        self.assertEqual({p.name for p in self.root.iterdir()}, {'AGENTS.md', '.agents', 'docs'})
        self.assertEqual({p.name for p in (self.root / '.agents/tools').iterdir()},
                         {'verify.py', 'workplan.py', 'adr.py', 'kit_common.py', 'playbooks.py',
                          'evidence.py', 'measure.py', 'replay.py', 'grace.py',
                          'grace_model.py', 'grace_context.py', 'grace_logs.py'})
        for tool, args, code in [('adr', ['check'], 0), ('verify', ['validate'], 2),
                                 ('workplan', ['.agents/examples/workplan.example.json'], 0),
                                 ('grace', ['check'], 2)]:
            run = subprocess.run([sys.executable, '-B', f'.agents/tools/{tool}.py', *args],
                                 cwd=self.root, capture_output=True)
            self.assertEqual(run.returncode, code, run.stderr)
        policy = json.loads((self.root / '.agents/verification.json').read_bytes())
        self.assertEqual(policy['state'], 'draft')

    def test_installed_discipline_assets(self):
        install.install(self.root)
        expected = (
            '.agents/playbooks/bug-fix.json', '.agents/playbooks/feature.json',
            '.agents/playbooks/refactoring.json', '.agents/rules/principles.md',
            '.agents/guides/playbooks.md', '.agents/guides/grace.md',
            '.agents/examples/grace/config.json', '.agents/tools/kit_common.py',
            '.agents/tools/playbooks.py', '.agents/tools/evidence.py',
            '.agents/tools/measure.py', '.agents/tools/replay.py',
        )
        for name in expected:
            with self.subTest(name=name):
                self.assertTrue((self.root / name).is_file(), name)
        policy = json.loads((self.root / '.agents/verification.json').read_bytes())
        self.assertEqual((policy['version'], policy['state']), (2, 'draft'))
        run = subprocess.run([sys.executable, '-B', '.agents/tools/verify.py', 'validate'],
                             cwd=self.root, capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'State: draft', run.stdout)

    def test_example_policy_validates_after_copy(self):
        install.install(self.root)
        policy = self.root / '.agents/verification.json'
        example = self.root / '.agents/examples/verification.example.json'
        policy.write_bytes(example.read_bytes())
        run = subprocess.run([sys.executable, '-B', '.agents/tools/verify.py', 'validate'],
                             cwd=self.root, capture_output=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn(b'State: draft', run.stdout)
        data = json.loads(policy.read_bytes())
        data['state'] = 'configured'
        policy.write_text(json.dumps(data))
        run = subprocess.run([sys.executable, '-B', '.agents/tools/verify.py', 'validate'],
                             cwd=self.root, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'State: configured', run.stdout)

    def test_manifest_includes_license_without_installing_it(self):
        install.install(self.root)
        self.assertFalse((self.root / 'LICENSE').exists())
        self.assertIn(install.ROOT / 'LICENSE', list(install.sources()))
        run = subprocess.run([sys.executable, '-B', 'install.py', '--dry-run', str(self.root.parent / 'other')],
                             capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        payload = install.payload()
        self.assertNotIn(Path('LICENSE'), payload)

    def test_documented_cli_commands_do_not_write_bytecode(self):
        install.install(self.root)
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
        for tool, args, code in [('adr', ['check'], 0), ('verify', ['validate'], 2),
                                 ('workplan', ['.agents/examples/workplan.example.json'], 0),
                                 ('grace', ['check'], 2)]:
            with self.subTest(tool=tool):
                run = subprocess.run([sys.executable, f'.agents/tools/{tool}.py', *args],
                                     cwd=self.root, env=env, capture_output=True)
                self.assertEqual(run.returncode, code, run.stderr)
        self.assertEqual(list(self.root.rglob('__pycache__')), [])
        self.assertEqual(list(self.root.rglob('*.pyc')), [])

    def test_installed_grace_check_reports_missing_model(self):
        install.install(self.root)
        for args in (['init', '-q'], ['config', 'user.name', 'Test'],
                     ['config', 'user.email', 'test@example.invalid'], ['add', '.'],
                     ['commit', '-qm', 'installed']):
            subprocess.run(['git', '-C', str(self.root), *args], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        run = subprocess.run([sys.executable, '-B', '.agents/tools/grace.py', 'check'],
                             cwd=self.root, capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn(b'No GRACE configuration found', run.stderr)

    def test_missing_required_grace_runtime_module_rejected(self):
        source = self.copy_distribution()
        missing = Path('.agents/tools/grace.py')
        (source / missing).unlink()
        manifest = source / 'SHA256SUMS.txt'
        lines = [line for line in manifest.read_text(encoding='utf-8').splitlines()
                 if not line.endswith('./' + missing.as_posix())]
        manifest.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        with patch.object(install, 'ROOT', source), self.assertRaisesRegex(ValueError, 'grace.py'):
            install.install(self.root)
        self.assertFalse(self.root.exists())

    def test_ascii_stdout_success_keeps_exit_codes(self):
        target = self.root.parent / 'проект'
        dry = subprocess.run([sys.executable, '-B', 'install.py', '--dry-run', str(target)],
                             env=dict(os.environ, PYTHONIOENCODING='ascii'), capture_output=True)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn(b'Checked 70 files.', dry.stdout)
        real = subprocess.run([sys.executable, '-B', 'install.py', str(target)],
                              env=dict(os.environ, PYTHONIOENCODING='ascii'), capture_output=True)
        self.assertEqual(real.returncode, 0, real.stderr)
        self.assertTrue((target / 'AGENTS.md').is_file())
        self.assertNotIn(b'Traceback', dry.stderr + real.stderr)

    @unittest.skipIf(sys.platform == 'win32', 'POSIX byte arguments')
    def test_non_utf8_target_does_not_traceback(self):
        bad = os.fsdecode(os.fsencode(self.root.parent) + b'/bad-\xff-target')
        run = subprocess.run([sys.executable, '-B', 'install.py', '--dry-run', bad], capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(b'Traceback', run.stderr)
        self.assertIn(b'Checked 70 files.', run.stdout)

    def test_agent_install_protocol_is_distribution_only(self):
        self.assertIn('INSTALL.md', install.DISTRIBUTION)
        self.assertTrue((install.ROOT / 'INSTALL.md').is_file())
        count = install.install(self.root)
        self.assertEqual(count, len(install.payload()))
        self.assertFalse((self.root / 'INSTALL.md').exists())
        self.assertFalse((self.root / 'install.py').exists())
        self.assertFalse((self.root / 'docs/agent-evaluation.md').exists())
        self.assertFalse((self.root / '.agents/guides/bootstrap.md').exists())
        self.assertTrue((self.root / '.agents/guides/kit-lifecycle.md').is_file())

    def test_agent_install_protocol_integrity(self):
        source = self.copy_distribution()
        (source / 'INSTALL.md').write_text('tampered')
        with patch.object(install, 'ROOT', source), self.assertRaisesRegex(ValueError, 'INSTALL.md'):
            install.install(self.root, dry_run=True)
        self.assertFalse(self.root.exists())

    def test_installed_markdown_links_resolve(self):
        install.install(self.root)
        for document in self.root.rglob('*.md'):
            for link in re.findall(r'\]\(([^)]+)\)', document.read_text(encoding='utf-8')):
                if '://' in link or link.startswith('#'):
                    continue
                path = link.split('#', 1)[0]
                with self.subTest(document=document.name, link=link):
                    self.assertTrue((document.parent / path).exists(), link)

    def test_distribution_markdown_entry_links_resolve(self):
        for name in ('README.md', 'README.ru.md', 'INSTALL.md', 'docs/agent-evaluation.md', 'AGENTS.md', '.agents/rules/README.md'):
            document = install.ROOT / name
            for link in re.findall(r'\]\(([^)]+)\)', document.read_text(encoding='utf-8')):
                if '://' in link or link.startswith('#'):
                    continue
                with self.subTest(document=name, link=link):
                    self.assertTrue((document.parent / link.split('#', 1)[0]).exists(), link)

    def test_readme_language_switch_and_distribution_only(self):
        names = ('README.md', 'README.ru.md')
        for name in names:
            self.assertIn(name, install.DISTRIBUTION)
            document = (install.ROOT / name).read_text(encoding='utf-8')
            header = document.split('\n# ', 1)[0]
            for path, label in zip(names, ('English', 'Русский')):
                self.assertIn(f'<a href="{path}">{label}</a>', header)
                self.assertTrue((install.ROOT / path).is_file())
        self.root.mkdir()
        for name in names:
            (self.root / name).write_text('project-owned', encoding='utf-8')
        install.install(self.root)
        for name in names:
            self.assertEqual((self.root / name).read_text(encoding='utf-8'), 'project-owned')

    def test_translated_readme_integrity(self):
        source = self.copy_distribution()
        (source / 'README.ru.md').write_text('tampered')
        with patch.object(install, 'ROOT', source), self.assertRaisesRegex(ValueError, 'README.ru.md'):
            install.install(self.root, dry_run=True)
        self.assertFalse(self.root.exists())

    def test_full_from_separate_baseline(self):
        install.install(self.root)
        def git(*args):
            return subprocess.check_output(['git', *args], cwd=self.root, stderr=subprocess.PIPE).decode().strip()

        def commit():
            git('add', '.')
            git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                'commit', '-qm', 'fixture')
            return git('rev-parse', 'HEAD')

        git('init', '-q')
        policy = self.root / '.agents/verification.json'
        data = json.loads(policy.read_bytes())
        data.update(state='configured',
                    requirements=[dict(id='R1', source='fixture', description='value = 42', method='machine')],
                    checks=[dict(id='value', cwd='.', tier='fast', timeout_seconds=5, requirements=['R1'],
                                 evidence_kind='acceptance',
                                 argv=[sys.executable, '-B', 'check.py'])])
        data['protected_paths'].append('check.py')
        policy.write_text(json.dumps(data))
        (self.root / 'check.py').write_text(
            'from pathlib import Path\nraise SystemExit(Path("value").read_text() != "42")\n')
        value = self.root / 'value'
        value.write_text('42')
        base = commit()
        plan = self.root.parent / 'plan.json'
        plan.write_text(json.dumps({'version': 1, 'base': base, 'tasks': [
            {'id': 'T-01', 'title': 'fixture', 'depends_on': [],
             'writes': ['value', 'check.py', '.agents/verification.json'], 'resources': [],
             'playbook': 'feature'}]}))
        trusted = self.root.parent / 'trusted'
        shutil.copytree(self.root / '.agents', trusted)

        def verify(sha, code, status, out_name=None):
            out = self.root.parent / (out_name or status)
            run = subprocess.run([sys.executable, '-B', str(trusted / 'tools/verify.py'),
                                  '--root', str(self.root), '--policy', str(trusted / 'verification.json'),
                                  'run', '--profile', 'full', '--base', base,
                                  '--plan', str(plan), '--task', 'T-01', '--out', str(out)],
                                 capture_output=True)
            self.assertEqual(run.returncode, code, run.stderr)
            report = json.loads((out / 'report.json').read_bytes())
            self.assertEqual((report['sha'], report['status']), (sha, status))
            self.assertFalse(report['integration_authorized'])
            return report

        verify(base, 0, 'PASS', 'pass-1')
        value.write_text('41')
        verify(commit(), 1, 'FAIL', 'fail')
        policy.write_text('{}')
        self.assertEqual(verify(commit(), 2, 'BLOCKED', 'blocked')['checks'][0]['status'], 'NOT_RUN')

    def test_existing_readme_and_repeat(self):
        self.root.mkdir()
        readme = self.root / 'README.md'
        readme.write_text('project')
        install.install(self.root)
        with self.assertRaises(FileExistsError):
            install.install(self.root)
        self.assertEqual(readme.read_text(), 'project')

    def copy_distribution(self):
        source = self.root.parent / 'source'
        for path in [*install.payload(), *map(Path, install.DISTRIBUTION), Path('SHA256SUMS.txt')]:
            (source / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(install.ROOT / path, source / path)
        return source

    def test_changed_payload_before_writes(self):
        source = self.copy_distribution()
        (source / 'AGENTS.md').write_text('changed')
        with patch.object(install, 'ROOT', source), self.assertRaisesRegex(ValueError, 'AGENTS.md'):
            install.install(self.root)
        self.assertFalse(self.root.exists())

    def test_conflict_before_writes(self):
        (self.root / 'docs/adr').mkdir(parents=True)
        with self.assertRaises(FileExistsError):
            install.install(self.root)
        self.assertFalse((self.root / '.agents').exists())
        self.assertFalse((self.root / 'AGENTS.md').exists())

    @unittest.skipIf(sys.platform == 'win32', 'Symlink permissions vary')
    def test_docs_link(self):
        self.root.mkdir()
        (self.root / 'docs').symlink_to(self.root.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            install.install(self.root)
        self.assertFalse((self.root.parent / 'adr').exists())

    def test_manifest_corruption(self):
        source = self.copy_distribution()
        manifest = source / 'SHA256SUMS.txt'
        lines = manifest.read_bytes().splitlines(keepends=True)
        for invalid in [b''.join(line for line in lines if b'/adr.py' not in line),
                        b''.join(lines + lines[:1]), b''.join(lines) + b'x  ../extra\n',
                        b'\xff', b'x' * (128 * 1024 + 1)]:
            with self.subTest(length=len(invalid)), patch.object(install, 'ROOT', source):
                manifest.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    install.install(self.root)
                self.assertFalse(self.root.exists())

    def test_distribution_integrity_and_local_cache(self):
        source = self.copy_distribution()
        cache = source / '.agents/tools/__pycache__'
        cache.mkdir(exist_ok=True)
        (cache / 'ignored.pyc').write_bytes(b'local')
        with patch.object(install, 'ROOT', source):
            install.install(self.root, dry_run=True)
            (source / 'README.md').write_text('changed')
            with self.assertRaisesRegex(ValueError, 'README.md'):
                install.install(self.root)
        self.assertFalse(self.root.exists())

    def test_custom_registry_and_local_rules_survive_staging(self):
        originals = {
            'AGENTS.md': 'Keep decisions in decisions/.',
            '.agents/team.md': 'Keep local rules.',
            'decisions/001-storage.md': 'Use the existing storage format.',
            'README.md': 'Unpublished draft',
        }
        for name, content in originals.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')

        for preview in (True, False):
            with self.assertRaises(FileExistsError):
                install.install(self.root, dry_run=preview, no_adr=True)

        stage = self.root.parent / 'staging'
        count = install.install(stage, dry_run=True, no_adr=True)
        self.assertFalse(stage.exists())
        self.assertEqual(install.install(stage, no_adr=True), count)
        self.assertFalse((stage / 'docs/adr').exists())
        self.assertTrue((stage / '.agents/tools/verify.py').is_file())
        self.assertEqual({
            path.relative_to(self.root).as_posix(): path.read_text(encoding='utf-8')
            for path in self.root.rglob('*') if path.is_file()
        }, originals)

    def test_existing_registry_opt_out(self):
        adr = self.root / 'docs/adr/README.md'
        adr.parent.mkdir(parents=True)
        adr.write_text('custom')
        count = install.install(self.root, dry_run=True, no_adr=True)
        self.assertFalse((self.root / '.agents').exists())
        self.assertEqual(install.install(self.root, no_adr=True), count)
        self.assertEqual(count, len(install.payload()) - 1)
        self.assertEqual(adr.read_text(), 'custom')
        self.assertTrue((self.root / 'AGENTS.md').is_file())

    def test_portable_conflicts(self):
        for name in ('agents.md', '.AGENTS', 'DOCS', 'docs/ADR'):
            with self.subTest(name=name):
                host = self.root / name.replace('/', '-')
                existing = host / name
                existing.parent.mkdir(parents=True)
                if name == 'DOCS':
                    existing.mkdir()
                else:
                    existing.write_text('user')
                before = set(host.rglob('*'))
                with self.assertRaises(FileExistsError):
                    install.install(host)
                if name != 'DOCS':
                    self.assertEqual(existing.read_text(), 'user')
                self.assertEqual(set(host.rglob('*')), before)

    @unittest.skipIf(sys.platform == 'win32', 'Symlink permissions vary')
    def test_link_ancestor(self):
        alias = self.root.parent / 'alias'
        alias.symlink_to(self.root.parent, target_is_directory=True)
        for path in (alias, self.root.parent / 'missing/../alias'):
            with self.assertRaises(ValueError):
                install.install(path / self.root.name)
            self.assertFalse(self.root.exists())

    def test_missing_before_parent(self):
        with self.assertRaises(ValueError):
            install.install(self.root / 'missing/../installed')
        self.assertFalse(self.root.exists())

    def test_disk_failure_and_recovery(self):
        self.root.mkdir()
        (self.root / 'README.md').write_text('user')
        original = Path.open

        def fail(path, mode='r', *args, **kwargs):
            if mode == 'xb' and path.name == 'verify.py':
                raise OSError('disk full')
            return original(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', fail), self.assertRaisesRegex(OSError, 'disk full'):
            install.install(self.root)
        self.assertEqual(list(self.root.iterdir()), [self.root / 'README.md'])
        self.assertEqual(install.install(self.root), len(install.payload()))
        self.assertEqual((self.root / 'README.md').read_text(), 'user')

    def test_rollback_preserves_concurrent_changes(self):
        original = Path.open
        agents = self.root / 'AGENTS.md'

        def fail(path, mode='r', *args, **kwargs):
            if mode == 'xb' and path.name == 'verify.py':
                agents.write_text('host edits')
                raise OSError('disk full')
            return original(path, mode, *args, **kwargs)

        with patch.object(Path, 'open', fail), patch.object(sys, 'stderr'), self.assertRaises(OSError):
            install.install(self.root)
        self.assertEqual(agents.read_text(), 'host edits')
        self.assertFalse((self.root / '.agents').exists())

    def test_partial_write_is_not_success(self):
        original = Path.open

        def short_write(path, mode='r', *args, **kwargs):
            stream = original(path, mode, *args, **kwargs)
            if mode == 'xb' and path.name == 'verify.py':
                write = stream.write
                stream.write = lambda data: write(data[:5])
            return stream

        with patch.object(Path, 'open', short_write), self.assertRaisesRegex(OSError, 'verify.py'):
            install.install(self.root)
        self.assertFalse(self.root.exists())
