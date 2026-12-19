import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import grace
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
