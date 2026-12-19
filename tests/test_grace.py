import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import grace
import grace_context
import grace_model
import verify

KIT_ROOT = Path(__file__).resolve().parents[1]


class GraceTests(unittest.TestCase):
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
        (self.root / 'prototypes').mkdir()
        (self.root / 'prototypes' / 'checkout.md').write_text(
            '# Checkout prototype\n\n## Checkout total\n\nTotal includes tax.\n')
        (self.root / 'src').mkdir()
        (self.root / 'src' / 'shop.py').write_text(
            '# <grace-module id="shop.checkout" purpose="Compute checkout totals">\n'
            '# <keyword>checkout</keyword>\n'
            '# <keyword>total</keyword>\n'
            '# <requirement ref="R-001"/>\n'
            '# <requirement ref="R-002"/>\n'
            '# <trap>Tax applies after discount.</trap>\n'
            '# </grace-module>\n'
            'def total():\n'
            '    return 120\n')
        (self.root / 'src' / 'value.py').write_text(
            '# <grace-module id="shop.value" purpose="Provide the reference value">\n'
            '# <keyword>value</keyword>\n'
            '# <requirement ref="R-001"/>\n'
            '# </grace-module>\n'
            'VALUE = "good"\n')
        (self.root / '.agents' / 'grace').mkdir(parents=True)
        shutil.copytree(KIT_ROOT / '.agents' / 'playbooks', self.root / '.agents' / 'playbooks')
        self.write_grace_files()
        self.write_policy()
        self.commit()
        self.base = verify.head(self.root)
        self.plan_path = self.folder / 'plan.json'
        self.plan = {
            'version': 1, 'base': self.base,
            'tasks': [{
                'id': 'T-01', 'title': 'checkout', 'depends_on': [],
                'writes': ['AGENTS.md', '.agents', 'src', 'prototypes'],
                'resources': [], 'playbook': 'feature',
            }],
        }
        self.plan_path.write_text(json.dumps(self.plan))

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-qm', 'test')
        return verify.head(self.root)

    def write_policy(self):
        self.policy_path = self.root / '.agents' / 'verification.json'
        self.policy = {
            'version': 2, 'state': 'configured',
            'requirements': [
                {'id': 'R-001', 'source': 'prototypes/checkout.md#checkout-total',
                 'description': 'Checkout total includes tax', 'method': 'machine'},
                {'id': 'R-002', 'source': 'prototypes/checkout.md#ux',
                 'description': 'Checkout UX is acceptable', 'method': 'manual'},
            ],
            'checks': [{
                'id': 'unit', 'argv': [sys.executable, '-B', '-c', 'raise SystemExit(0)'],
                'cwd': '.', 'timeout_seconds': 5, 'tier': 'fast',
                'evidence_kind': 'acceptance', 'requirements': ['R-001'],
            }],
            'protected_paths': ['AGENTS.md', '.agents'],
        }
        self.policy_path.write_text(json.dumps(self.policy))

    def write_grace_files(self):
        grace_dir = self.root / '.agents' / 'grace'
        (grace_dir / 'config.json').write_text(json.dumps({
            'version': 1, 'rigor': 'light',
            'source_roots': ['src'], 'source_extensions': ['.py'],
            'requirements': 'requirements.json', 'contracts': 'contracts.json',
            'log_schema': 'log-schema.json', 'scenarios': 'scenarios.json',
        }))
        (grace_dir / 'requirements.json').write_text(json.dumps({
            'version': 1,
            'requirements': [
                {'id': 'R-001', 'title': 'Checkout total',
                 'statement': 'The checkout total includes tax.', 'priority': 'must',
                 'source': {'kind': 'prototype', 'path': 'prototypes/checkout.md',
                            'anchor': '#checkout-total'}},
                {'id': 'R-002', 'title': 'Checkout UX',
                 'statement': 'The checkout review is acceptable.', 'priority': 'should',
                 'source': {'kind': 'prototype', 'path': 'prototypes/checkout.md',
                            'anchor': '#checkout-total'}},
            ],
        }))
        (grace_dir / 'contracts.json').write_text(json.dumps({'version': 1, 'contracts': []}))
        (grace_dir / 'scenarios.json').write_text(json.dumps({'version': 1, 'scenarios': []}))
        (grace_dir / 'log-schema.json').write_text(json.dumps({
            'version': 1, 'levels': ['debug', 'info', 'warn', 'error'],
            'events': {
                'checkout.computed': {
                    'classifiers': {'domain': 'billing', 'aggregate': 'checkout',
                                    'action': 'computed', 'outcome': 'success'},
                    'required_data': ['total', 'currency'],
                },
            },
        }))

    def refresh_base(self):
        self.base = self.commit()
        self.plan['base'] = self.base
        self.plan_path.write_text(json.dumps(self.plan))
        return self.base

    def set_rigor(self, rigor):
        config_path = self.root / '.agents' / 'grace' / 'config.json'
        data = json.loads(config_path.read_text())
        data['rigor'] = rigor
        config_path.write_text(json.dumps(data))

    def run_verify(self, out_name='out'):
        return verify.run(self.root, self.policy_path, 'full', self.base, self.folder / out_name,
                          plan_path=self.plan_path, task_id='T-01')

    def test_light_clean_check_and_run(self):
        self.assertEqual(grace.check(self.root, self.policy_path), [])
        result = self.run_verify()
        self.assertEqual(result['status'], 'PASS', result)
        self.assertEqual(result['findings'], [])

    def test_broken_header_requirement_link_blocks(self):
        (self.root / 'src' / 'shop.py').write_text(
            '# <grace-module id="shop.checkout" purpose="Compute checkout totals">\n'
            '# <keyword>checkout</keyword>\n'
            '# <requirement ref="R-999"/>\n'
            '# </grace-module>\n'
            'def total():\n'
            '    return 120\n')
        self.commit()
        result = self.run_verify()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_GRAPH_INVALID')
        self.assertIn('GRACE_GRAPH_INVALID', {item['code'] for item in result['findings']})

    def test_bad_grace_config_blocks_verify_run(self):
        config = self.root / '.agents' / 'grace' / 'config.json'
        data = json.loads(config.read_text())
        data['rigor'] = 'unknown'
        config.write_text(json.dumps(data))
        result = self.run_verify()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONFIG_INVALID')
        self.assertIn('GRACE_CONFIG_INVALID', {item['code'] for item in result['findings']})

    def test_grace_check_cli_and_no_bytecode(self):
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
        run = subprocess.run([sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'grace.py'),
                              '--root', str(self.root), '--policy', str(self.policy_path), 'check'],
                             env=env, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(b'GRACE checks passed', run.stdout)
        self.assertEqual(list(self.root.rglob('__pycache__')), [])
        self.assertEqual(list(self.root.rglob('*.pyc')), [])

    def test_trusted_model_hash_and_runner_digest(self):
        model = grace_model.load_trusted_model(self.policy_path)
        self.assertIsNotNone(model)
        self.assertEqual(len(model.trusted_sha256), 64)
        base = grace_model.effective_runner_digest(KIT_ROOT / '.agents' / 'tools', self.policy_path)
        requirements = self.root / '.agents' / 'grace' / 'requirements.json'
        data = json.loads(requirements.read_text())
        data['requirements'][0]['statement'] = 'Changed statement.'
        requirements.write_text(json.dumps(data))
        changed = grace_model.effective_runner_digest(KIT_ROOT / '.agents' / 'tools', self.policy_path)
        self.assertNotEqual(base, changed)

    def test_context_write_preserves_user_content_and_is_idempotent(self):
        context_path = self.root / 'src' / 'AGENTS.md'
        context_path.write_text('Team notes\n')
        changed = grace.context_write(self.root, self.policy_path)
        self.assertEqual(changed, ['src/AGENTS.md'])
        text = context_path.read_text()
        self.assertTrue(text.startswith('Team notes\n\n<!-- GRACE-CONTEXT:BEGIN -->'))
        self.assertIn('shop.checkout', text)
        self.assertIn('Checkout total', text)
        self.assertIn('Tax applies after discount.', text)
        self.assertEqual(grace.context_write(self.root, self.policy_path), [])
        self.assertEqual(context_path.read_text(), text)
        self.assertEqual(grace.context_findings(self.root, self.policy_path), [])

    def test_tampered_context_block_blocks(self):
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        context_path = self.root / 'src' / 'AGENTS.md'
        context_path.write_text(context_path.read_text().replace(
            'Compute checkout totals', 'Wrong context claim'))
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_CONTEXT_STALE', {item.code for item in findings})
        result = self.run_verify()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTEXT_STALE')

    def test_header_change_without_context_refresh_blocks(self):
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        shop = self.root / 'src' / 'shop.py'
        shop.write_text(shop.read_text().replace(
            'Compute checkout totals', 'Compute checkout totals safely'))
        self.refresh_base()
        self.assertIn('GRACE_CONTEXT_STALE', {item.code for item in grace.check(self.root, self.policy_path)})
        blocked = self.run_verify('stale')
        self.assertEqual(blocked['status'], 'BLOCKED')
        self.assertEqual(blocked['reason'], 'GRACE_CONTEXT_STALE')
        self.assertEqual(grace.context_write(self.root, self.policy_path), ['src/AGENTS.md'])
        self.refresh_base()
        passed = self.run_verify('fresh')
        self.assertEqual(passed['status'], 'PASS', passed)

    def test_context_missing_in_standard_blocks(self):
        self.set_rigor('standard')
        self.refresh_base()
        self.assertIn('GRACE_CONTEXT_MISSING', {item.code for item in grace.check(self.root, self.policy_path)})
        result = self.run_verify()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTEXT_MISSING')

    def test_strict_source_header_coverage_requires_header(self):
        self.set_rigor('strict')
        grace.context_write(self.root, self.policy_path)
        (self.root / 'src' / 'extra.py').write_text('VALUE = 1\n')
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
        self.assertTrue(any('missing grace-module header' in item.message for item in findings))
        result = self.run_verify()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_GRAPH_INVALID')
        with self.assertRaisesRegex(ValueError, 'missing grace-module header'):
            grace.context_write(self.root, self.policy_path)

    def test_orphan_context_block_blocks(self):
        grace.context_write(self.root, self.policy_path)
        context_text = (self.root / 'src' / 'AGENTS.md').read_text()
        stray = self.root / 'other' / 'AGENTS.md'
        stray.parent.mkdir()
        stray.write_text(context_text)
        self.refresh_base()
        self.assertIn('GRACE_CONTEXT_STALE', {item.code for item in grace.check(self.root, self.policy_path)})

    def test_header_parser_handles_comment_prefixes_and_rejects_malformed_xml(self):
        file_path = self.folder / 'module.js'
        file_path.write_text(
            '// <grace-module id="web.module" purpose="Browser module">\n'
            '// <keyword>alpha</keyword>\n'
            '// <keyword>beta</keyword>\n'
            '// <requirement ref="R-001"/>\n'
            '// <trap>Counterintuitive branch.</trap>\n'
            '// </grace-module>\n')
        module = grace_context.parse_module_header(file_path, 'module.js')
        self.assertEqual(module.id, 'web.module')
        self.assertEqual(module.path, 'module.js')
        self.assertEqual(module.keywords, ('alpha', 'beta'))
        self.assertEqual(module.requirements, ('R-001',))
        self.assertEqual(module.traps, ('Counterintuitive branch.',))
        html = self.folder / 'component.html'
        html.write_text(
            '<!-- <grace-module id="ui.component" purpose="UI component">\n'
            '<!-- <keyword>button</keyword>\n'
            '<!-- <requirement ref="R-001"/>\n'
            '<!-- </grace-module>\n')
        self.assertEqual(grace_context.parse_module_header(html, 'component.html').id, 'ui.component')
        for name, content in (
            ('no-close.js', '// <grace-module id="x" purpose="x">\n'),
            ('unknown.js', '// <grace-module id="x" purpose="x">\n'
                           '// <bogus>nope</bogus>\n'
                           '// </grace-module>\n'),
            ('duplicate.js', '// <grace-module id="x" purpose="x"></grace-module>\n'
                             '// <grace-module id="y" purpose="y"></grace-module>\n'),
            ('attr.js', '// <grace-module id="x" purpose="x" extra="no">\n'
                        '// <keyword>k</keyword>\n'
                        '// <requirement ref="R-001"/>\n'
                        '// </grace-module>\n'),
            ('no-keyword.js', '// <grace-module id="x" purpose="x">\n'
                              '// <requirement ref="R-001"/>\n'
                              '// </grace-module>\n'),
        ):
            path = self.folder / name
            path.write_text(content)
            with self.subTest(name=name), self.assertRaises(ValueError):
                grace_context.parse_module_header(path, name)
        beyond = self.folder / 'beyond.py'
        beyond.write_text('x = 1\n' * 3000 + '# <grace-module id="late" purpose="late">\n'
                          '# <keyword>k</keyword>\n# <requirement ref="R-001"/>\n# </grace-module>\n')
        self.assertIsNone(grace_context.parse_module_header(beyond, 'beyond.py'))

    def test_context_cli_write_and_check_without_bytecode(self):
        env = {key: value for key, value in os.environ.items()
               if key not in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX')}
        command = [sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'grace.py'),
                   '--root', str(self.root), '--policy', str(self.policy_path), 'context']
        written = subprocess.run(command + ['--write'], env=env, capture_output=True)
        self.assertEqual(written.returncode, 0, written.stderr)
        self.assertIn(b'Updated 1 context file(s).', written.stdout)
        checked = subprocess.run(command, env=env, capture_output=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertIn(b'GRACE context is current', checked.stdout)
        context_path = self.root / 'src' / 'AGENTS.md'
        context_path.write_text(context_path.read_text().replace(
            'Compute checkout totals', 'Wrong context claim'))
        stale = subprocess.run(command, env=env, capture_output=True)
        self.assertEqual(stale.returncode, 2)
        self.assertIn(b'GRACE_CONTEXT_STALE', stale.stderr)
        self.assertEqual(list(self.root.rglob('__pycache__')), [])
        self.assertEqual(list(self.root.rglob('*.pyc')), [])
