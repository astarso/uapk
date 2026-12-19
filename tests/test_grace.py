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
import grace
import grace_context
import grace_logs
import grace_model
import replay
import verify

KIT_ROOT = Path(__file__).resolve().parents[1]


def log_event(event, classifiers, data, level='info', timestamp='2026-12-19T00:00:00+00:00'):
    return {
        'version': 1,
        'timestamp': timestamp,
        'level': level,
        'event': event,
        'classifiers': classifiers,
        'data': data,
    }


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
        (self.root / 'scripts').mkdir()
        self.write_e2e_script()
        bench_dir = self.root / '.agents' / 'bench' / 'mutants'
        bench_dir.mkdir(parents=True)
        (self.root / '.agents' / 'bench' / 'unit.json').write_text(json.dumps({
            'version': 1, 'target': 'src/value.py',
            'mutants': [{'id': 'm1', 'class': 'logic', 'file': 'mutants/m1.py'}],
        }))
        (bench_dir / 'm1.py').write_text('VALUE = "bad"\n')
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
                'writes': ['AGENTS.md', '.agents', 'src', 'scripts', 'prototypes'],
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
            }, {
                'id': 'e2e_checkout',
                'argv': [sys.executable, '-B', 'scripts/e2e_checkout.py'],
                'cwd': '.', 'timeout_seconds': 5, 'tier': 'full',
                'evidence_kind': 'acceptance', 'requirements': ['R-001'],
            }],
            'protected_paths': ['AGENTS.md', '.agents'],
        }
        self.policy_path.write_text(json.dumps(self.policy))

    def write_e2e_script(self, total=120, include_computed=True, classifiers=None):
        computed_classifiers = classifiers if classifiers is not None else {
            'domain': 'billing', 'aggregate': 'checkout',
            'action': 'computed', 'outcome': 'success',
        }
        events = [{
            'version': 1, 'timestamp': '2026-12-19T00:00:00+00:00', 'level': 'info',
            'event': 'checkout.started',
            'classifiers': {'domain': 'billing', 'aggregate': 'checkout',
                            'action': 'started', 'outcome': 'success'},
            'data': {'cart': 'c1'},
        }]
        if include_computed:
            events.append({
                'version': 1, 'timestamp': '2026-12-19T00:00:00+00:00', 'level': 'info',
                'event': 'checkout.computed',
                'classifiers': computed_classifiers,
                'data': {'total': total, 'currency': 'RUB'},
            })
        (self.root / 'scripts' / 'e2e_checkout.py').write_text(
            'import json\n'
            f'events = {events!r}\n'
            'for event in events:\n'
            '    print(json.dumps(event))\n')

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
        (grace_dir / 'contracts.json').write_text(json.dumps({
            'version': 1,
            'contracts': [{
                'id': 'C-001', 'requirement': 'R-001',
                'description': 'Checkout emits the expected total.',
                'assertions': [
                    {'assert': 'exists', 'event': 'checkout.computed',
                     'match': {'data.total': 120, 'data.currency': 'RUB'}},
                    {'assert': 'count', 'event': 'checkout.computed', 'min': 1, 'max': 1},
                    {'assert': 'absent', 'event': 'checkout.failed'},
                    {'assert': 'sequence', 'steps': [
                        {'event': 'checkout.started'},
                        {'event': 'checkout.computed'},
                    ]},
                ],
            }],
        }))
        (grace_dir / 'scenarios.json').write_text(json.dumps({
            'version': 1,
            'scenarios': [{
                'id': 'S-001', 'requirement': 'R-001',
                'check': 'e2e_checkout', 'contracts': ['C-001'],
            }],
        }))
        (grace_dir / 'log-schema.json').write_text(json.dumps({
            'version': 1, 'levels': ['debug', 'info', 'warn', 'error'],
            'events': {
                'checkout.started': {
                    'classifiers': {'domain': 'billing', 'aggregate': 'checkout',
                                    'action': 'started', 'outcome': 'success'},
                    'required_data': ['cart'],
                },
                'checkout.computed': {
                    'classifiers': {'domain': 'billing', 'aggregate': 'checkout',
                                    'action': 'computed', 'outcome': 'success'},
                    'required_data': ['total', 'currency'],
                },
                'checkout.failed': {
                    'classifiers': {'domain': 'billing', 'aggregate': 'checkout',
                                    'action': 'failed', 'outcome': 'failure'},
                    'required_data': ['reason'],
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
        finding = next(item for item in result['findings'] if item['code'] == 'GRACE_CONFIG_INVALID')
        self.assertNotIn('GRACE_CONFIG_INVALID:', finding['message'])
        self.assertEqual(result['manual_requirements'], ['R-002'])
        self.assertEqual(result['runner_sha256'],
                         verify.runner_digest(verify.TOOLS_DIR, verify.RUNTIME_MODULES))
        self.assertFalse((self.folder / 'out' / 'grace-trace.json').exists())

    def test_verify_validate_grace_structure_and_unsafe_configs(self):
        command = [sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'verify.py'),
                   '--root', str(self.root), '--policy', str(self.policy_path), 'validate']
        valid = subprocess.run(command, capture_output=True)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertIn(b'State: configured', valid.stdout)
        config = self.root / '.agents' / 'grace' / 'config.json'
        contracts = self.root / '.agents' / 'grace' / 'contracts.json'
        requirements = self.root / '.agents' / 'grace' / 'requirements.json'
        original_config = config.read_bytes()
        original_contracts = contracts.read_bytes()
        escape_link = self.root / '.agents' / 'grace' / 'escape.json'
        try:
            data = json.loads(original_config)
            data['rigor'] = 'unknown'
            config.write_text(json.dumps(data))
            bad = subprocess.run(command, capture_output=True)
            self.assertEqual(bad.returncode, 2)
            self.assertIn(b'GRACE_CONFIG_INVALID', bad.stderr)
            config.write_bytes(original_config)
            contracts.write_text('[' * 20000 + ']' * 20000)
            deep = subprocess.run(command, capture_output=True)
            self.assertEqual(deep.returncode, 2)
            self.assertIn(b'GRACE_CONFIG_INVALID', deep.stderr)
            contracts.write_bytes(original_contracts)
            for mutate in (
                lambda item: item.update(requirements='../outside.json'),
                lambda item: item.update(contracts=item['requirements']),
                lambda item: item.update(context={'filename': '../AGENTS.md'}),
            ):
                data = json.loads(original_config)
                mutate(data)
                config.write_text(json.dumps(data))
                invalid = subprocess.run(command, capture_output=True)
                self.assertEqual(invalid.returncode, 2)
                self.assertIn(b'GRACE_CONFIG_INVALID', invalid.stderr)
                config.write_bytes(original_config)
            outside_requirements = self.folder / 'outside-requirements.json'
            outside_requirements.write_bytes(requirements.read_bytes())
            escape_link.symlink_to(outside_requirements)
            data = json.loads(original_config)
            data['requirements'] = 'escape.json'
            config.write_text(json.dumps(data))
            escaped = subprocess.run(command, capture_output=True)
            self.assertEqual(escaped.returncode, 2)
            self.assertIn(b'GRACE_CONFIG_INVALID', escaped.stderr)
            escape_link.unlink()
            config.write_bytes(original_config)
            outside = self.folder / 'outside-config.json'
            outside.write_bytes(original_config)
            config.unlink()
            config.symlink_to(outside)
            linked = subprocess.run(command, capture_output=True)
            self.assertEqual(linked.returncode, 2)
            self.assertIn(b'GRACE_CONFIG_INVALID', linked.stderr)
        finally:
            if escape_link.is_symlink():
                escape_link.unlink()
            if config.is_symlink():
                config.unlink()
            config.write_bytes(original_config)
            contracts.write_bytes(original_contracts)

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

    def test_logs_parser_valid_and_classifier_errors(self):
        schema = grace_model.load_trusted_model(self.policy_path).log_schema
        computed = lambda **overrides: {
            **log_event('checkout.computed',
                        {'domain': 'billing', 'aggregate': 'checkout',
                         'action': 'computed', 'outcome': 'success'},
                        {'total': 120, 'currency': 'RUB'}),
            **overrides,
        }
        valid = json.dumps(computed()).encode()
        events, findings = grace_logs.parse_log_bytes(valid, schema)
        self.assertEqual(len(events), 1)
        self.assertEqual(findings, [])
        missing_classifier = computed()
        missing_classifier['classifiers'].pop('outcome')
        mismatch = computed()
        mismatch['classifiers']['domain'] = 'shipping'
        missing_data = computed()
        missing_data['data'].pop('currency')
        invalid_cases = {
            'missing_classifier': (missing_classifier, 'classifiers'),
            'classifier_mismatch': (mismatch, 'classifiers'),
            'missing_data': (missing_data, 'required field'),
            'unknown_event': (computed(event='checkout.unknown'), 'unknown log event'),
            'bad_level': (computed(level='critical'), 'invalid log level'),
            'bad_version': (computed(version=2), 'unsupported log envelope'),
            'bad_timestamp': (computed(timestamp='2026-12-19T00:00:00'), 'invalid log timestamp'),
            'bad_signals': (computed(signals=['ok', 'ok']), 'invalid log signals'),
        }
        for name, (document, message) in invalid_cases.items():
            with self.subTest(name=name):
                events, findings = grace_logs.parse_log_bytes(
                    json.dumps(document, ensure_ascii=False).encode(), schema)
                self.assertEqual(events, [])
                self.assertTrue(findings)
                self.assertEqual(findings[0].code, 'GRACE_LOG_INVALID')
                self.assertIn(message, findings[0].message)
        for name, raw in {
            'empty': b'',
            'not_utf8': b'\xff',
            'not_json': b'not json\n',
            'not_object': b'[]\n',
            'empty_line': valid + b'\n\n',
            'duplicate_key': b'{"version":1,"version":1}\n',
        }.items():
            with self.subTest(name=name):
                _, findings = grace_logs.parse_log_bytes(raw, schema)
                self.assertTrue(findings)
                self.assertEqual(findings[0].code, 'GRACE_LOG_INVALID')
        for constant in ('NaN', 'Infinity', '-Infinity'):
            raw = (json.dumps(computed()).replace('120', constant) + '\n').encode()
            _, findings = grace_logs.parse_log_bytes(raw, schema)
            self.assertTrue(findings, constant)
            self.assertIn('invalid JSON log line', findings[0].message)

    def test_logs_assertions_and_summary(self):
        events = [
            log_event('checkout.started',
                      {'domain': 'billing', 'aggregate': 'checkout',
                       'action': 'started', 'outcome': 'success'},
                      {'cart': 'c1'}),
            log_event('checkout.computed',
                      {'domain': 'billing', 'aggregate': 'checkout',
                       'action': 'computed', 'outcome': 'success'},
                      {'total': 120, 'currency': 'RUB'}),
        ]
        self.assertEqual(grace_logs.evaluate_assertions(
            'R-001', 'C-001', [
                {'assert': 'exists', 'event': 'checkout.computed',
                 'match': {'data.total': 120, 'data.currency': 'RUB'}},
                {'assert': 'absent', 'event': 'checkout.failed'},
                {'assert': 'count', 'event': 'checkout.started', 'min': 1, 'max': 1},
                {'assert': 'sequence', 'steps': [
                    {'event': 'checkout.started', 'match': {'data.cart': 'c1'}},
                    {'event': 'checkout.computed'},
                ]},
            ], events, 'e2e_checkout'), [])
        failed = grace_logs.evaluate_assertions(
            'R-001', 'C-001', [
                {'assert': 'exists', 'event': 'checkout.computed', 'match': {'data.total': 130}},
                {'assert': 'absent', 'event': 'checkout.started'},
                {'assert': 'count', 'event': 'checkout.computed', 'min': 2, 'max': 3},
                {'assert': 'sequence', 'steps': [
                    {'event': 'checkout.computed'}, {'event': 'checkout.started'}]},
            ], events, 'e2e_checkout')
        self.assertEqual([item.code for item in failed], ['GRACE_CONTRACT_FAILED'] * 4)
        self.assertEqual(failed[0].where['contract'], 'C-001')
        summary = grace_logs.summarize_logs(events)
        self.assertEqual(summary['total'], 2)
        self.assertEqual(summary['by_level'], {'info': 2})
        self.assertEqual(summary['by_event'], {'checkout.computed': 1, 'checkout.started': 1})
        self.assertEqual(summary['classifiers']['action'], {'computed': 1, 'started': 1})

    def test_logs_cli_validate_and_summarize(self):
        log_path = self.folder / 'events.jsonl'
        events = [
            log_event('checkout.started',
                      {'domain': 'billing', 'aggregate': 'checkout',
                       'action': 'started', 'outcome': 'success'}, {'cart': 'c1'}),
            log_event('checkout.computed',
                      {'domain': 'billing', 'aggregate': 'checkout',
                       'action': 'computed', 'outcome': 'success'},
                      {'total': 120, 'currency': 'RUB'}),
        ]
        log_path.write_text('\n'.join(json.dumps(event) for event in events) + '\n')
        command = [sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'grace.py'),
                   '--root', str(self.root), '--policy', str(self.policy_path), 'logs']
        validated = subprocess.run(command + ['validate', '--file', str(log_path)],
                                   capture_output=True)
        self.assertEqual(validated.returncode, 0, validated.stderr)
        self.assertIn(b'OK: 2 log event(s) validated', validated.stdout)
        summarized = subprocess.run(command + ['summarize', '--file', str(log_path)],
                                    capture_output=True)
        self.assertEqual(summarized.returncode, 0, summarized.stderr)
        self.assertEqual(json.loads(summarized.stdout)['total'], 2)
        bad = self.folder / 'bad.jsonl'
        document = dict(events[1])
        document['classifiers'] = dict(document['classifiers'], domain='shipping')
        bad.write_text(json.dumps(document) + '\n')
        invalid = subprocess.run(command + ['validate', '--file', str(bad)], capture_output=True)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn(b'GRACE_LOG_INVALID', invalid.stderr)
        link = self.folder / 'link.jsonl'
        link.symlink_to(bad)
        events_parsed, findings = grace_logs.parse_log_file(
            link, grace_model.load_trusted_model(self.policy_path).log_schema)
        self.assertEqual(events_parsed, [])
        self.assertIn('regular file', findings[0].message)

    def test_logs_schema_and_assertion_validation_and_limits(self):
        good_events = {'checkout.computed': {
            'classifiers': {'domain': 'billing'}, 'required_data': ['total']}}
        for bad in (
            {'version': 2, 'levels': ['info'], 'events': good_events},
            {'version': 1, 'levels': ['verbose'], 'events': good_events},
            {'version': 1, 'levels': [['info']], 'events': good_events},
            {'version': 1, 'levels': [{}], 'events': good_events},
            {'version': 1, 'levels': ['info'], 'events': {}},
            {'version': 1, 'levels': ['info'], 'events': {'x': {'classifiers': {}, 'required_data': []}}},
            {'version': 1, 'levels': ['info'], 'events': {'x': {
                'classifiers': {'domain': 'billing'}, 'required_data': ['bad path']}}},
        ):
            with self.subTest(schema=bad), self.assertRaises(ValueError):
                grace_logs.validate_log_schema(bad)
        for bad in (
            {'assert': 'exists'},
            {'assert': []},
            {'assert': {}},
            {'assert': 'exists', 'event': 'checkout.computed', 'match': {}},
            {'assert': 'count', 'event': 'checkout.computed', 'min': 3, 'max': 1},
            {'assert': 'sequence', 'steps': []},
            {'assert': 'sequence', 'steps': [{'event': 'checkout.computed', 'match': {'x': []}}]},
            {'assert': 'mystery', 'event': 'checkout.computed'},
        ):
            with self.subTest(assertion=bad), self.assertRaises(ValueError):
                grace_logs.validate_assertion(bad, 'test')
        schema = grace_model.load_trusted_model(self.policy_path).log_schema
        raw = json.dumps(log_event(
            'checkout.computed',
            {'domain': 'billing', 'aggregate': 'checkout',
             'action': 'computed', 'outcome': 'success'},
            {'total': 120, 'currency': 'RUB'})).encode()
        with patch.object(grace_logs, 'MAX_LOG_BYTES', len(raw) - 1):
            _, findings = grace_logs.parse_log_bytes(raw, schema)
            self.assertTrue(findings)
        with patch.object(grace_logs, 'MAX_LOG_LINES', 1):
            _, findings = grace_logs.parse_log_bytes(raw + b'\n' + raw, schema)
            self.assertTrue(any('line limit' in item.message for item in findings))

    def test_scenario_wrong_business_value_contract_fails(self):
        self.write_e2e_script(total=130)
        self.commit()
        result = self.run_verify('wrong-value')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTRACT_FAILED')
        self.assertEqual({item['status'] for item in result['checks']}, {'PASS'})
        finding = next(item for item in result['findings'] if item['code'] == 'GRACE_CONTRACT_FAILED')
        self.assertEqual(finding['where']['contract'], 'C-001')
        self.assertEqual(finding['where']['check'], 'e2e_checkout')

    def test_scenario_missing_required_event_contract_fails(self):
        self.write_e2e_script(include_computed=False)
        self.commit()
        result = self.run_verify('missing-event')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTRACT_FAILED')
        self.assertEqual({item['status'] for item in result['checks']}, {'PASS'})

    def test_scenario_log_missing_classifier_invalid(self):
        self.write_e2e_script(classifiers={
            'domain': 'billing', 'aggregate': 'checkout', 'action': 'computed'})
        self.commit()
        result = self.run_verify('missing-classifier')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_LOG_INVALID')
        self.assertEqual({item['status'] for item in result['checks']}, {'PASS'})

    def test_scenario_log_classifier_event_mismatch_invalid(self):
        self.write_e2e_script(classifiers={
            'domain': 'shipping', 'aggregate': 'checkout',
            'action': 'computed', 'outcome': 'success'})
        self.commit()
        result = self.run_verify('classifier-mismatch')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_LOG_INVALID')
        self.assertEqual({item['status'] for item in result['checks']}, {'PASS'})

    def test_scenario_log_skipped_when_check_fails(self):
        (self.root / 'scripts' / 'e2e_checkout.py').write_text(
            'print("not json")\nraise SystemExit(1)\n')
        self.commit()
        result = self.run_verify('failed-check')
        self.assertEqual(result['status'], 'FAIL')
        self.assertNotIn('GRACE_LOG_INVALID', {item['code'] for item in result['findings']})

    def test_broken_scenario_contract_link_blocks(self):
        scenarios = self.root / '.agents' / 'grace' / 'scenarios.json'
        data = json.loads(scenarios.read_text())
        data['scenarios'][0]['contracts'] = ['C-999']
        scenarios.write_text(json.dumps(data))
        self.refresh_base()
        self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in grace.check(self.root, self.policy_path)})
        result = self.run_verify('broken-scenario')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_GRAPH_INVALID')

    def test_measure_and_replay_use_trusted_grace_digest(self):
        self.policy['checks'][0]['argv'] = [
            sys.executable, '-B', '-c',
            "from pathlib import Path; raise SystemExit('VALUE = \"good\"' not in Path('src/value.py').read_text())",
        ]
        self.policy['checks'][0]['measure'] = {'bench': 'bench/unit.json', 'min_kill_rate': 0.75}
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        trusted = self.folder / 'trusted'
        shutil.copytree(self.root / '.agents', trusted)
        artifact = verify.run_measure(self.root, trusted / 'verification.json', 'unit',
                                      self.folder / 'measure')
        self.assertEqual(artifact['status'], 'PASS')
        measurement_path = self.folder / 'measure' / 'measurement.json'
        run = verify.run(self.root, trusted / 'verification.json', 'full', self.base,
                         self.folder / 'trusted-run', plan_path=self.plan_path, task_id='T-01',
                         evidence_paths=[measurement_path])
        self.assertEqual(run['status'], 'PASS', run)
        requirements = trusted / 'grace' / 'requirements.json'
        original_requirements = requirements.read_text()
        data = json.loads(original_requirements)
        data['requirements'][0]['statement'] = 'Changed trusted requirement.'
        requirements.write_text(json.dumps(data))
        stale_replay = verify.run_replay(self.root, trusted / 'verification.json',
                                         self.folder / 'trusted-run' / 'evidence.json',
                                         self.folder / 'trusted-replay')
        self.assertEqual(stale_replay['status'], 'BLOCKED')
        self.assertEqual(stale_replay['reason'], 'STALE_EVIDENCE')
        stale_run = verify.run(self.root, trusted / 'verification.json', 'full', self.base,
                               self.folder / 'trusted-run-stale', plan_path=self.plan_path,
                               task_id='T-01', evidence_paths=[measurement_path])
        self.assertEqual(stale_run['status'], 'BLOCKED')
        self.assertEqual(stale_run['reason'], 'STALE_EVIDENCE')
        requirements.write_text(original_requirements)
        scenarios = trusted / 'grace' / 'scenarios.json'
        data = json.loads(scenarios.read_text())
        data['scenarios'][0]['id'] = 'S-002'
        scenarios.write_text(json.dumps(data))
        stale_scenario = verify.run_replay(self.root, trusted / 'verification.json',
                                           self.folder / 'trusted-run' / 'evidence.json',
                                           self.folder / 'trusted-scenario-replay')
        self.assertEqual(stale_scenario['status'], 'BLOCKED')
        self.assertEqual(stale_scenario['reason'], 'STALE_EVIDENCE')

    def test_replay_revalidates_scenario_semantics(self):
        external = self.folder / 'external_total.txt'
        external.write_text('120')
        (self.root / 'scripts' / 'e2e_checkout.py').write_text(
            'import json\n'
            'from pathlib import Path\n'
            f'total = int(Path({str(external)!r}).read_text())\n'
            'events = [\n'
            '    {"version": 1, "timestamp": "2026-12-19T00:00:00+00:00", "level": "info",\n'
            '     "event": "checkout.started",\n'
            '     "classifiers": {"domain": "billing", "aggregate": "checkout",\n'
            '                     "action": "started", "outcome": "success"},\n'
            '     "data": {"cart": "c1"}},\n'
            '    {"version": 1, "timestamp": "2026-12-19T00:00:00+00:00", "level": "info",\n'
            '     "event": "checkout.computed",\n'
            '     "classifiers": {"domain": "billing", "aggregate": "checkout",\n'
            '                     "action": "computed", "outcome": "success"},\n'
            '     "data": {"total": total, "currency": "RUB"}},\n'
            ']\n'
            'for event in events:\n'
            '    print(json.dumps(event))\n')
        self.commit()
        run = self.run_verify('semantic-pass')
        self.assertEqual(run['status'], 'PASS', run)
        external.write_text('130')
        replay = verify.run_replay(self.root, self.policy_path,
                                   self.folder / 'semantic-pass' / 'evidence.json',
                                   self.folder / 'semantic-replay')
        self.assertEqual(replay['status'], 'BLOCKED')
        self.assertEqual(replay['reason'], 'GRACE_CONTRACT_FAILED')
        self.assertIn('GRACE_CONTRACT_FAILED', {item['code'] for item in replay['findings']})

    def test_standard_and_strict_clean_profiles_pass(self):
        for rigor in ('standard', 'strict'):
            with self.subTest(rigor=rigor):
                self.set_rigor(rigor)
                grace.context_write(self.root, self.policy_path)
                self.refresh_base()
                self.assertEqual(grace.check(self.root, self.policy_path), [], rigor)
                result = self.run_verify(f'profile-{rigor}')
                self.assertEqual(result['status'], 'PASS', result)

    def test_clean_strict_reference_end_to_end(self):
        self.set_rigor('strict')
        self.policy['checks'][0]['argv'] = [
            sys.executable, '-B', '-c',
            "from pathlib import Path; raise SystemExit('VALUE = \"good\"' not in Path('src/value.py').read_text())",
        ]
        self.policy['checks'][0]['measure'] = {'bench': 'bench/unit.json', 'min_kill_rate': 0.75}
        self.policy_path.write_text(json.dumps(self.policy))
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        self.assertEqual(grace.check(self.root, self.policy_path), [])
        measurement = verify.run_measure(self.root, self.policy_path, 'unit',
                                         self.folder / 'strict-measure')
        self.assertEqual(measurement['status'], 'PASS')
        measurement_path = self.folder / 'strict-measure' / 'measurement.json'
        run_out = self.folder / 'strict-run'
        result = verify.run(self.root, self.policy_path, 'full', self.base, run_out,
                            plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[measurement_path])
        self.assertEqual(result['status'], 'PASS', result)
        trace = json.loads((run_out / 'grace-trace.json').read_text())
        self.assertEqual(trace['rigor'], 'strict')
        self.assertEqual(trace['status'], 'PASS')
        self.assertEqual(trace['requirements']['R-001']['modules'],
                         ['shop.checkout', 'shop.value'])
        self.assertTrue(trace['requirements']['R-001']['evidence'])
        replay = verify.run_replay(self.root, self.policy_path, run_out / 'evidence.json',
                                   self.folder / 'strict-replay')
        self.assertEqual(replay['status'], 'PASS', replay)
        decision = {
            'version': 1, 'kind': 'review-decision', 'reviewer': 'reviewer-1',
            'decision': 'accepted',
            'report_sha256': verify.digest_file(run_out / 'report.json'),
            'sha': result['sha'], 'base': result['base'],
            'policy_sha256': result['policy_sha256'],
            'runner_sha256': result['runner_sha256'],
            'manual_requirements': [{'id': 'R-002', 'decision': 'accepted',
                                     'note': 'prototype reviewed'}],
        }
        decision_path = self.folder / 'strict-decision.json'
        decision_path.write_text(json.dumps(decision))
        record = verify.review(run_out / 'report.json', decision_path,
                               self.folder / 'strict-review', root=self.root)
        self.assertEqual(record['decision'], 'accepted')

    def test_measure_low_kill_rate_blocks_weak_checker(self):
        self.policy['checks'][0]['measure'] = {'bench': 'bench/unit.json', 'min_kill_rate': 0.75}
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        measurement = verify.run_measure(self.root, self.policy_path, 'unit',
                                         self.folder / 'weak-measure')
        self.assertEqual(measurement['status'], 'FAIL')
        self.assertEqual(measurement['reason'], 'LOW_KILL_RATE')
        measurement_path = self.folder / 'weak-measure' / 'measurement.json'
        result = verify.run(self.root, self.policy_path, 'full', self.base,
                            self.folder / 'weak-run', plan_path=self.plan_path, task_id='T-01',
                            evidence_paths=[measurement_path])
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'LOW_KILL_RATE')
        self.assertIn('LOW_KILL_RATE', {item['code'] for item in result['findings']})

    def test_requirement_without_module_or_check_blocks(self):
        requirement = {
            'id': 'R-003', 'title': 'Unlinked requirement',
            'statement': 'This requirement has no module.', 'priority': 'should',
            'source': {'kind': 'prototype', 'path': 'prototypes/checkout.md',
                       'anchor': '#checkout-total'},
        }
        requirements_path = self.root / '.agents' / 'grace' / 'requirements.json'
        data = json.loads(requirements_path.read_text())
        data['requirements'].append(requirement)
        requirements_path.write_text(json.dumps(data))
        self.policy['requirements'].append({
            'id': 'R-003', 'source': 'prototypes/checkout.md#checkout-total',
            'description': 'Unlinked requirement', 'method': 'manual'})
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        self.assertEqual(grace.check(self.root, self.policy_path), [])
        self.assertEqual(self.run_verify('light-unlinked')['status'], 'PASS')
        self.set_rigor('standard')
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_REQUIREMENT_UNLINKED', {item.code for item in findings})
        self.assertTrue(any(item.where.get('requirement') == 'R-003' for item in findings))
        result = self.run_verify('standard-unlinked')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_REQUIREMENT_UNLINKED')

    def test_strict_missing_prototype_source_blocks(self):
        self.set_rigor('strict')
        grace.context_write(self.root, self.policy_path)
        requirements_path = self.root / '.agents' / 'grace' / 'requirements.json'
        data = json.loads(requirements_path.read_text())
        data['requirements'][1]['source']['kind'] = 'document'
        requirements_path.write_text(json.dumps(data))
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_PROTOTYPE_MISSING', {item.code for item in findings})
        result = self.run_verify('strict-document')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_PROTOTYPE_MISSING')

    def test_prototype_path_and_anchor_missing_blocks(self):
        requirements_path = self.root / '.agents' / 'grace' / 'requirements.json'
        original = json.loads(requirements_path.read_text())
        data = json.loads(json.dumps(original))
        data['requirements'][0]['source']['path'] = 'prototypes/missing.md'
        requirements_path.write_text(json.dumps(data))
        self.refresh_base()
        self.assertIn('GRACE_PROTOTYPE_MISSING', {item.code for item in grace.check(self.root, self.policy_path)})
        data = json.loads(json.dumps(original))
        data['requirements'][0]['source']['anchor'] = '#missing-anchor'
        requirements_path.write_text(json.dumps(data))
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_PROTOTYPE_MISSING', {item.code for item in findings})
        self.assertTrue(any('anchor' in item.message for item in findings))

    def test_stale_contract_after_behavior_change_blocks(self):
        (self.root / 'scripts' / 'e2e_checkout.py').write_text(
            'import json, runpy\n'
            'total = runpy.run_path("src/shop.py")["total"]()\n'
            'events = [\n'
            '    {"version": 1, "timestamp": "2026-12-19T00:00:00+00:00", "level": "info",\n'
            '     "event": "checkout.started",\n'
            '     "classifiers": {"domain": "billing", "aggregate": "checkout",\n'
            '                     "action": "started", "outcome": "success"},\n'
            '     "data": {"cart": "c1"}},\n'
            '    {"version": 1, "timestamp": "2026-12-19T00:00:00+00:00", "level": "info",\n'
            '     "event": "checkout.computed",\n'
            '     "classifiers": {"domain": "billing", "aggregate": "checkout",\n'
            '                     "action": "computed", "outcome": "success"},\n'
            '     "data": {"total": total, "currency": "RUB"}},\n'
            ']\n'
            'for event in events:\n'
            '    print(json.dumps(event))\n')
        self.commit()
        self.assertEqual(self.run_verify('behavior-before')['status'], 'PASS')
        shop = self.root / 'src' / 'shop.py'
        shop.write_text(shop.read_text().replace('return 120', 'return 130'))
        self.commit()
        result = self.run_verify('behavior-after')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTRACT_FAILED')

    def test_unreferenced_contract_in_standard_blocks(self):
        self.set_rigor('standard')
        grace.context_write(self.root, self.policy_path)
        contracts_path = self.root / '.agents' / 'grace' / 'contracts.json'
        data = json.loads(contracts_path.read_text())
        data['contracts'].append({
            'id': 'C-999', 'requirement': 'R-001',
            'description': 'Unused contract.',
            'assertions': [{'assert': 'exists', 'event': 'checkout.computed'}],
        })
        contracts_path.write_text(json.dumps(data))
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_REQUIREMENT_UNLINKED', {item.code for item in findings})
        result = self.run_verify('unused-contract')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_REQUIREMENT_UNLINKED')

    def test_scenario_check_must_be_full_tier_in_standard(self):
        self.set_rigor('standard')
        self.policy['checks'][1]['tier'] = 'fast'
        self.policy_path.write_text(json.dumps(self.policy))
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
        self.assertTrue(any('full tier' in item.message for item in findings))
        result = self.run_verify('fast-scenario')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_GRAPH_INVALID')

    def test_graph_trace_cli_and_verify_trace_artifact(self):
        graph = grace.graph_document(self.root, self.policy_path)
        self.assertEqual(graph['rigor'], 'light')
        requirement = graph['requirements']['R-001']
        self.assertEqual(requirement['modules'], ['shop.checkout', 'shop.value'])
        self.assertEqual(requirement['checks'], ['e2e_checkout', 'unit'])
        self.assertEqual(requirement['scenarios'], ['S-001'])
        self.assertEqual(requirement['contracts'], ['C-001'])
        command = [sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'grace.py'),
                   '--root', str(self.root), '--policy', str(self.policy_path)]
        graph_json = subprocess.run(command + ['graph'], capture_output=True)
        self.assertEqual(graph_json.returncode, 0, graph_json.stderr)
        self.assertEqual(json.loads(graph_json.stdout), graph)
        graph_md = subprocess.run(command + ['graph', '--format', 'markdown'], capture_output=True)
        self.assertEqual(graph_md.returncode, 0, graph_md.stderr)
        self.assertIn(b'GRACE graph (light)', graph_md.stdout)
        self.assertIn(b'`R-001`', graph_md.stdout)
        run = self.run_verify('trace-run')
        self.assertEqual(run['status'], 'PASS', run)
        out = self.folder / 'trace-run'
        trace = json.loads((out / 'grace-trace.json').read_text())
        self.assertEqual(trace['sha'], self.base)
        self.assertEqual(trace['status'], 'PASS')
        self.assertEqual(trace['report_sha256'], verify.digest_file(out / 'report.json'))
        self.assertEqual(trace['evidence_sha256'], run['evidence_sha256'])
        self.assertIsNone(evidence.find_acceptance_keys(trace))
        req = trace['requirements']['R-001']
        self.assertEqual(req['modules'], ['shop.checkout', 'shop.value'])
        self.assertEqual(req['checks'], ['e2e_checkout', 'unit'])
        self.assertEqual(req['scenarios'], ['S-001'])
        self.assertEqual(req['contracts'], ['C-001'])
        self.assertEqual({item['check'] for item in req['evidence']}, {'unit', 'e2e_checkout'})
        self.assertTrue(all(item['status'] == 'PASS' for item in req['evidence']))
        self.assertTrue(all(len(item['log_sha256']) == 64 for item in req['evidence']))
        self.assertEqual(trace['trusted_sha256'],
                         grace_model.load_trusted_model(self.policy_path).trusted_sha256)
        traced = subprocess.run(command + ['trace', '--report', str(out / 'report.json'),
                                           '--evidence', str(out / 'evidence.json')],
                                capture_output=True)
        self.assertEqual(traced.returncode, 0, traced.stderr)
        self.assertEqual(json.loads(traced.stdout), trace)
        self.assertEqual(grace.trace_document(self.root, self.policy_path,
                                              out / 'report.json', out / 'evidence.json'), trace)

    def test_logs_unicode_separators_and_early_line_limit(self):
        schema = grace_model.load_trusted_model(self.policy_path).log_schema
        document = log_event(
            'checkout.computed',
            {'domain': 'billing', 'aggregate': 'checkout',
             'action': 'computed', 'outcome': 'success'},
            {'total': 120, 'currency': 'RUB', 'note': 'a\u2028b\u2029c\u0085d'})
        raw = (json.dumps(document, ensure_ascii=False) + '\n').encode('utf-8')
        events, findings = grace_logs.parse_log_bytes(raw, schema)
        self.assertEqual(len(events), 1)
        self.assertEqual(findings, [])
        with patch.object(grace_logs, 'MAX_LOG_LINES', 5):
            events, findings = grace_logs.parse_log_bytes(b'\n' * 6, schema)
            self.assertEqual(events, [])
            self.assertIn('line limit', findings[0].message)
        _, findings = grace_logs.parse_log_bytes(b'\n' * 1000, schema)
        self.assertEqual(len(findings), 50)

    def test_untracked_or_ignored_context_blocks(self):
        self.set_rigor('standard')
        (self.root / '.gitignore').write_text('src/AGENTS.md\n')
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        tracked = subprocess.check_output(
            ['git', '-C', str(self.root), 'ls-files', '--', 'src/AGENTS.md']).decode().strip()
        self.assertEqual(tracked, '')
        self.assertTrue(verify.clean(self.root))
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_CONTEXT_MISSING', {item.code for item in findings})
        self.assertTrue(any('not tracked' in item.message for item in findings))
        result = self.run_verify('ignored-context')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTEXT_MISSING')

    def test_context_preserves_crlf_and_size_and_collision(self):
        context_path = self.root / 'src' / 'AGENTS.md'
        original = b'Team notes\r\nSecond line\r\n'
        context_path.write_bytes(original)
        self.assertEqual(grace.context_write(self.root, self.policy_path), ['src/AGENTS.md'])
        first = context_path.read_bytes()
        self.assertTrue(first.startswith(original))
        self.assertIn(b'<!-- GRACE-CONTEXT:BEGIN -->', first)
        self.assertEqual(grace.context_write(self.root, self.policy_path), [])
        self.assertEqual(context_path.read_bytes(), first)
        context_path.write_bytes(b'A' * 100)
        with patch.object(grace_context, 'MAX_CONTEXT_BYTES', 150):
            with self.assertRaisesRegex(ValueError, 'exceeds size limit'):
                grace.context_write(self.root, self.policy_path)
        self.assertEqual(context_path.read_bytes(), b'A' * 100)
        config = self.root / '.agents' / 'grace' / 'config.json'
        original_config = config.read_text()
        data = json.loads(original_config)
        data['context'] = {'filename': 'm.py'}
        config.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'GRACE_CONFIG_INVALID'):
            grace_model.load_trusted_model(self.policy_path)
        module = grace_context.Module('m', 'src/m.md', 'purpose', ('k',), ('R-001',), ())
        with self.assertRaisesRegex(ValueError, 'collides with module source'):
            grace_context.write_context(self.root, 'm.md', {'m': module}, {'requirements': {}})
        data = json.loads(original_config)
        data['source_extensions'] = ['.md']
        config.write_text(json.dumps(data))
        self.assertIsNotNone(grace_model.load_trusted_model(self.policy_path))
        config.write_text(original_config)

    def test_strict_markdown_sources_and_context_collision(self):
        (self.root / 'src' / 'm.py').write_text('VALUE = "keep"\n')
        config = self.root / '.agents' / 'grace' / 'config.json'
        original_config = config.read_text()
        data = json.loads(original_config)
        data['context'] = {'filename': 'm.py'}
        config.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'GRACE_CONFIG_INVALID'):
            grace_model.load_trusted_model(self.policy_path)
        config.write_text(original_config)
        (self.root / 'src' / 'm.py').unlink()
        self.set_rigor('strict')
        data = json.loads(config.read_text())
        data['source_extensions'] = ['.py', '.md']
        config.write_text(json.dumps(data))
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        self.assertEqual(grace.check(self.root, self.policy_path), [])
        self.assertEqual(self.run_verify('strict-md-ok')['status'], 'PASS')
        (self.root / 'src' / 'notes.md').write_text('plain notes\n')
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
        self.assertTrue(any('notes.md: missing grace-module header' in item.message
                            for item in findings))

    def test_context_umask_and_ignored_light_context(self):
        old_mask = os.umask(0o077)
        try:
            changed = grace.context_write(self.root, self.policy_path)
        finally:
            os.umask(old_mask)
        self.assertEqual(changed, ['src/AGENTS.md'])
        mode = stat.S_IMODE((self.root / 'src' / 'AGENTS.md').stat().st_mode)
        self.assertEqual(mode, 0o600)
        os.umask(old_mask)
        # New fixture state with ignored context in light profile.
        (self.root / 'src' / 'AGENTS.md').unlink()
        self.git('reset', '--hard', 'HEAD')
        self.git('clean', '-fd')
        (self.root / '.gitignore').write_text('src/AGENTS.md\n')
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_CONTEXT_MISSING', {item.code for item in findings})
        result = self.run_verify('light-ignored-context')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_CONTEXT_MISSING')

    def test_source_extension_multidot_matches(self):
        config = self.root / '.agents' / 'grace' / 'config.json'
        data = json.loads(config.read_text())
        data['source_extensions'] = ['.d.ts']
        config.write_text(json.dumps(data))
        (self.root / 'src' / 'types.d.ts').write_text(
            '// <grace-module id="types.checkout" purpose="Typed checkout module">\n'
            '// <keyword>checkout</keyword>\n'
            '// <requirement ref="R-001"/>\n'
            '// </grace-module>\n')
        self.refresh_base()
        self.assertEqual(grace.check(self.root, self.policy_path), [])
        graph = grace.graph_document(self.root, self.policy_path)
        self.assertEqual(graph['modules']['types.checkout']['path'], 'src/types.d.ts')
        self.assertEqual(graph['requirements']['R-001']['modules'], ['types.checkout'])

    def test_contract_unknown_event_blocks(self):
        contracts_path = self.root / '.agents' / 'grace' / 'contracts.json'
        data = json.loads(contracts_path.read_text())
        data['contracts'][0]['assertions'][0]['event'] = 'checkout.unknown'
        contracts_path.write_text(json.dumps(data))
        self.refresh_base()
        findings = grace.check(self.root, self.policy_path)
        self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
        self.assertTrue(any('unknown log event' in item.message for item in findings))
        result = self.run_verify('unknown-event')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'GRACE_GRAPH_INVALID')

    def test_trace_rejects_invalid_report_and_binding(self):
        run = self.run_verify('trace-validation')
        self.assertEqual(run['status'], 'PASS', run)
        out = self.folder / 'trace-validation'
        report = json.loads((out / 'report.json').read_text())
        bad = self.folder / 'bad-report.json'
        bad.write_text(json.dumps({'accepted': True, 'findings': [
            {'code': 'X', 'message': 'm', 'where': {}}]}))
        with self.assertRaisesRegex(ValueError, 'SELF_ACCEPTANCE_FORBIDDEN'):
            grace.trace_document(self.root, self.policy_path, bad, out / 'evidence.json')
        incomplete = self.folder / 'incomplete-report.json'
        incomplete.write_text(json.dumps({'version': 2}))
        with self.assertRaisesRegex(ValueError, 'REPORT_INVALID'):
            grace.trace_document(self.root, self.policy_path, incomplete, out / 'evidence.json')
        mismatched = json.loads(json.dumps(report))
        mismatched['evidence_sha256'] = '0' * 64
        mismatch_path = self.folder / 'mismatched-report.json'
        mismatch_path.write_text(json.dumps(mismatched))
        with self.assertRaisesRegex(ValueError, 'REPORT_BINDING_MISMATCH'):
            grace.trace_document(self.root, self.policy_path, mismatch_path, out / 'evidence.json')
        bad_finding = json.loads(json.dumps(report))
        bad_finding['status'] = 'BLOCKED'
        bad_finding['reason'] = 'X'
        bad_finding['findings'] = [{'code': 'X', 'message': 'm', 'where': {'accepted': True}}]
        finding_path = self.folder / 'finding-report.json'
        finding_path.write_text(json.dumps(bad_finding))
        with self.assertRaisesRegex(ValueError, 'SELF_ACCEPTANCE_FORBIDDEN'):
            grace.trace_document(self.root, self.policy_path, finding_path, out / 'evidence.json')
        invalid_reports = {
            'empty_checks': lambda item: item.update(checks=[]),
            'missing_check_fields': lambda item: item['checks'][0].pop('argv'),
            'pass_with_failing_check': lambda item: item['checks'][0].update(status='FAIL', exit_code=1),
            'pass_with_protected_changes': lambda item: item.update(protected_changes=['src/shop.py']),
            'policy_hash_mismatch': lambda item: item.update(policy_sha256='f' * 64),
            'code_hash_mismatch': lambda item: item.update(code_sha256='f' * 64),
            'runner_hash_mismatch': lambda item: item.update(runner_sha256='f' * 64),
            'playbook_mismatch': lambda item: item.update(
                playbook={'id': 'feature', 'sha256': 'f' * 64}),
            'excluded_mismatch': lambda item: item.update(excluded_paths=['fake.json']),
        }
        for name, mutate in invalid_reports.items():
            with self.subTest(name=name):
                tampered = json.loads(json.dumps(report))
                mutate(tampered)
                path = self.folder / f'tampered-{name}.json'
                path.write_text(json.dumps(tampered))
                with self.assertRaisesRegex(ValueError, 'REPORT_INVALID|REPORT_BINDING_MISMATCH'):
                    grace.trace_document(self.root, self.policy_path, path, out / 'evidence.json')
        self.git('commit', '--allow-empty', '-qm', 'new head')
        with self.assertRaisesRegex(ValueError, 'REPORT_BINDING_MISMATCH'):
            grace.trace_document(self.root, self.policy_path, out / 'report.json',
                                 out / 'evidence.json')

    def test_replay_requires_scenario_records_and_direct_api_loads_grace(self):
        run = self.run_verify('strip-record')
        self.assertEqual(run['status'], 'PASS', run)
        evidence_path = self.folder / 'strip-record' / 'evidence.json'
        document = json.loads(evidence_path.read_text())
        document['records'] = [record for record in document['records']
                               if record.get('check') != 'e2e_checkout']
        self.assertTrue(document['records'])
        self.assertEqual(evidence.validate_run_evidence(document), [])
        stripped = self.folder / 'stripped-evidence.json'
        stripped.write_text(json.dumps(document))
        result = verify.run_replay(self.root, self.policy_path, stripped,
                                   self.folder / 'strip-replay')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'EVIDENCE_INVALID')
        self.assertIn('scenario-bound', result['findings'][0]['message'])
        external = self.folder / 'external_total.txt'
        external.write_text('120')
        (self.root / 'scripts' / 'e2e_checkout.py').write_text(
            'import json\n'
            'from pathlib import Path\n'
            f'total = int(Path({str(external)!r}).read_text())\n'
            'events = [\n'
            '    {"version": 1, "timestamp": "2026-12-19T00:00:00+00:00", "level": "info",\n'
            '     "event": "checkout.started",\n'
            '     "classifiers": {"domain": "billing", "aggregate": "checkout",\n'
            '                     "action": "started", "outcome": "success"},\n'
            '     "data": {"cart": "c1"}},\n'
            '    {"version": 1, "timestamp": "2026-12-19T00:00:00+00:00", "level": "info",\n'
            '     "event": "checkout.computed",\n'
            '     "classifiers": {"domain": "billing", "aggregate": "checkout",\n'
            '                     "action": "computed", "outcome": "success"},\n'
            '     "data": {"total": total, "currency": "RUB"}},\n'
            ']\n'
            'for event in events:\n'
            '    print(json.dumps(event))\n')
        self.commit()
        fresh = self.run_verify('direct-pass')
        self.assertEqual(fresh['status'], 'PASS', fresh)
        external.write_text('130')
        policy, policy_hash = verify.load(self.policy_path)
        catalog = verify.playbooks.validate_playbook_dir(self.policy_path.parent / 'playbooks')
        target = verify.head(self.root)
        runner_sha = grace_model.effective_runner_digest(KIT_ROOT / '.agents' / 'tools',
                                                        self.policy_path)
        direct_out = self.folder / 'direct-replay'
        direct_out.mkdir()
        direct = replay.replay_evidence(
            self.root, self.policy_path, self.folder / 'direct-pass' / 'evidence.json',
            direct_out, runner_sha, policy=policy, policy_hash=policy_hash,
            catalog=catalog, target=target)
        self.assertEqual(direct['status'], 'BLOCKED')
        self.assertEqual(direct['reason'], 'GRACE_CONTRACT_FAILED')

    def test_trace_collision_is_replaced_atomically(self):
        out = self.folder / 'trace-collision'
        self.policy['checks'][0]['argv'] = [
            sys.executable, '-B', '-c',
            f"from pathlib import Path; Path({str(out / 'grace-trace.json')!r}).write_text('reserved')",
        ]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        result = verify.run(self.root, self.policy_path, 'full', self.base, out,
                            plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(result['status'], 'PASS', result)
        trace = json.loads((out / 'grace-trace.json').read_text())
        self.assertEqual(trace['status'], 'PASS')
        self.assertEqual(trace['report_sha256'], verify.digest_file(out / 'report.json'))

    def test_precreated_fake_report_is_replaced_and_trace_directory_fails_safely(self):
        legit = self.run_verify('legit-report')
        self.assertEqual(legit['status'], 'PASS', legit)
        fake = (self.folder / 'legit-report' / 'report.json').read_bytes()
        out = self.folder / 'report-attack'
        script = (
            'from pathlib import Path\n'
            f'Path({str(out / "report.json")!r}).write_bytes({fake!r})\n'
            f'Path({str(out / "evidence.json")!r}).write_text(chr(123) + chr(125))\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        result = verify.run(self.root, self.policy_path, 'full', self.base, out,
                            plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(result['status'], 'FAIL')
        disk = json.loads((out / 'report.json').read_text())
        self.assertEqual(disk['status'], 'FAIL')
        saved_evidence = json.loads((out / 'evidence.json').read_text())
        self.assertEqual(saved_evidence['kind'], 'run-evidence')
        self.assertEqual(result['evidence_sha256'], verify.digest_file(out / 'evidence.json'))
        trace = json.loads((out / 'grace-trace.json').read_text())
        self.assertEqual(trace['report_sha256'], verify.digest_file(out / 'report.json'))
        decision = {
            'version': 1, 'kind': 'review-decision', 'reviewer': 'reviewer-1',
            'decision': 'accepted',
            'report_sha256': verify.digest_file(out / 'report.json'),
            'sha': disk['sha'], 'base': disk['base'],
            'policy_sha256': disk['policy_sha256'],
            'runner_sha256': disk['runner_sha256'],
            'manual_requirements': [{'id': 'R-002', 'decision': 'accepted'}],
        }
        decision_path = self.folder / 'attack-decision.json'
        decision_path.write_text(json.dumps(decision))
        with self.assertRaisesRegex(ValueError, 'REPORT_NOT_PASS'):
            verify.review(out / 'report.json', decision_path,
                          self.folder / 'attack-review', root=self.root)

    def test_trace_directory_collision_leaves_no_report(self):
        out = self.folder / 'trace-dir-attack'
        legit = self.run_verify('legit-for-dir')
        self.assertEqual(legit['status'], 'PASS', legit)
        fake = (self.folder / 'legit-for-dir' / 'report.json').read_bytes()
        script = (
            'from pathlib import Path\n'
            f'Path({str(out / "report.json")!r}).write_bytes({fake!r})\n'
            f'Path({str(out / "grace-trace.json")!r}).mkdir()\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        with self.assertRaises(OSError):
            verify.run(self.root, self.policy_path, 'full', self.base, out,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertFalse((out / 'report.json').exists())
        self.assertFalse((out / 'evidence.json').exists())
        self.assertTrue((out / 'grace-trace.json').is_dir())

    def test_replaced_output_directory_leaves_no_fake_report(self):
        legit = self.run_verify('legit-for-replacement')
        self.assertEqual(legit['status'], 'PASS', legit)
        fake = (self.folder / 'legit-for-replacement' / 'report.json').read_bytes()
        out = self.folder / 'replacement-attack'
        script = (
            'import shutil\n'
            'from pathlib import Path\n'
            f'p = Path({str(out)!r})\n'
            'shutil.rmtree(p)\n'
            'p.mkdir()\n'
            f'(p / "report.json").write_bytes({fake!r})\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        with self.assertRaisesRegex(ValueError, 'Evidence directory replaced'):
            verify.run(self.root, self.policy_path, 'full', self.base, out,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertFalse((out / 'report.json').exists())
        self.assertFalse((out / 'evidence.json').exists())
        self.assertFalse((out / 'grace-trace.json').exists())

    def test_symlink_replaced_output_directory_leaves_no_fake_report(self):
        legit = self.run_verify('legit-for-symlink-replacement')
        self.assertEqual(legit['status'], 'PASS', legit)
        fake = (self.folder / 'legit-for-symlink-replacement' / 'report.json').read_bytes()
        out = self.folder / 'symlink-replacement-attack'
        moved = self.folder / 'moved-output'
        script = (
            'from pathlib import Path\n'
            f'p = Path({str(out)!r})\n'
            f'q = Path({str(moved)!r})\n'
            'p.rename(q)\n'
            'p.symlink_to(q)\n'
            f'(q / "report.json").write_bytes({fake!r})\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        with self.assertRaisesRegex(ValueError, 'Evidence directory replaced'):
            verify.run(self.root, self.policy_path, 'full', self.base, out,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertFalse(out.is_symlink())
        self.assertFalse((out / 'report.json').exists())

    def test_readonly_output_cleanup_leaves_no_fake_report(self):
        legit = self.run_verify('legit-for-readonly')
        self.assertEqual(legit['status'], 'PASS', legit)
        fake = (self.folder / 'legit-for-readonly' / 'report.json').read_bytes()
        out = self.folder / 'readonly-original'
        script = (
            'from pathlib import Path\n'
            f'p = Path({str(out)!r})\n'
            f'(p / "report.json").write_bytes({fake!r})\n'
            'p.chmod(0o555)\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        with self.assertRaises(OSError):
            verify.run(self.root, self.policy_path, 'full', self.base, out,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertFalse((out / 'report.json').exists())
        self.assertFalse((out / 'evidence.json').exists())
        self.assertFalse((out / 'grace-trace.json').exists())
        replaced = self.folder / 'readonly-recreated'
        script = (
            'import shutil\n'
            'from pathlib import Path\n'
            f'p = Path({str(replaced)!r})\n'
            'shutil.rmtree(p)\n'
            'p.mkdir()\n'
            f'(p / "report.json").write_bytes({fake!r})\n'
            'p.chmod(0o500)\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        with self.assertRaisesRegex(ValueError, 'Evidence directory replaced'):
            verify.run(self.root, self.policy_path, 'full', self.base, replaced,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertFalse((replaced / 'report.json').exists())
        self.assertFalse((replaced / 'evidence.json').exists())
        self.assertFalse((replaced / 'grace-trace.json').exists())
        original_mode = stat.S_IMODE(self.folder.stat().st_mode)
        for parent_mode, label in ((0o555, 'parent-ro-symlink'), (0o000, 'parent-none-symlink')):
            out = self.folder / f'{label}-out'
            moved = self.folder / f'{label}-moved'
            script = (
                'from pathlib import Path\n'
                f'p = Path({str(out)!r})\n'
                f'q = Path({str(moved)!r})\n'
                'p.rename(q)\n'
                'p.symlink_to(q)\n'
                f'(q / "report.json").write_bytes({fake!r})\n'
                f'Path({str(self.folder)!r}).chmod({parent_mode})\n'
                'raise SystemExit(1)\n')
            self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
            self.policy_path.write_text(json.dumps(self.policy))
            self.refresh_base()
            try:
                with self.assertRaises((OSError, ValueError)):
                    verify.run(self.root, self.policy_path, 'full', self.base, out,
                               plan_path=self.plan_path, task_id='T-01')
                self.assertFalse(out.is_symlink())
                self.assertFalse((out / 'report.json').exists())
                self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), original_mode)
            finally:
                self.folder.chmod(original_mode)
        file_out = self.folder / 'readonly-parent-file-out'
        script = (
            'import shutil\n'
            'from pathlib import Path\n'
            f'p = Path({str(file_out)!r})\n'
            'shutil.rmtree(p)\n'
            f'p.write_bytes({fake!r})\n'
            f'Path({str(self.folder)!r}).chmod(0o555)\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        try:
            with self.assertRaises((OSError, ValueError)):
                verify.run(self.root, self.policy_path, 'full', self.base, file_out,
                           plan_path=self.plan_path, task_id='T-01')
            self.assertFalse(file_out.exists())
            self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), original_mode)
        finally:
            self.folder.chmod(original_mode)

    def test_cleanup_replaced_unreadable_parent_and_inspect_failure(self):
        parent = self.folder / 'cleanup-parent-replaced'
        parent.mkdir()
        out = parent / 'out'
        out.mkdir()
        directory = out.stat()
        old_parent = parent.stat()
        moved_parent = self.folder / 'cleanup-parent-moved'
        parent.rename(moved_parent)
        parent.mkdir()
        fake_dir = self.folder / 'cleanup-parent-fake'
        fake_dir.mkdir()
        (fake_dir / 'report.json').write_text('{"status": "PASS"}')
        out.symlink_to(fake_dir)
        parent.chmod(0o000)
        try:
            verify._cleanup_grace_outputs(out, directory, parent_mode=0o700,
                                          parent_directory=old_parent)
            self.assertEqual(stat.S_IMODE(parent.stat().st_mode), 0o000)
        finally:
            parent.chmod(0o700)
        self.assertFalse(out.is_symlink())
        self.assertFalse((out / 'report.json').exists())
        inspect_parent = self.folder / 'cleanup-parent-inspect'
        inspect_out = inspect_parent / 'out'
        inspect_out.mkdir(parents=True)
        (inspect_out / 'report.json').write_text('{"status": "PASS"}')
        inspect_directory = inspect_out.stat()
        inspect_info = inspect_parent.stat()
        inspect_mode = stat.S_IMODE(inspect_info.st_mode)
        inspect_parent.chmod(0o000)
        try:
            with patch.object(verify.os, 'chmod', side_effect=PermissionError('denied')):
                with self.assertRaisesRegex(RuntimeError, 'Cannot inspect GRACE output path'):
                    verify._cleanup_grace_outputs(
                        inspect_out, inspect_directory, parent_mode=inspect_mode,
                        parent_directory=inspect_info)
        finally:
            inspect_parent.chmod(inspect_mode)

    def test_cleanup_symlinked_or_file_replaced_parent_does_not_touch_target(self):
        for label, build_parent in (
            ('symlink', lambda parent, target: parent.symlink_to(target, target_is_directory=True)),
            ('file', lambda parent, target: parent.write_text('not a directory')),
        ):
            parent = self.folder / f'{label}-parent-replaced'
            parent.mkdir()
            out = parent / 'out'
            out.mkdir()
            directory = out.stat()
            old_parent = parent.stat()
            parent_mode = stat.S_IMODE(old_parent.st_mode)
            moved = self.folder / f'{label}-parent-moved'
            parent.rename(moved)
            target = self.folder / f'{label}-unrelated-target'
            (target / 'out').mkdir(parents=True)
            fake_report = target / 'out' / 'report.json'
            precious = target / 'out' / 'precious.txt'
            fake_report.write_text('{"status": "PASS"}')
            precious.write_text('keep')
            build_parent(parent, target)
            with self.assertRaisesRegex(RuntimeError, 'GRACE output parent was replaced'):
                verify._cleanup_grace_outputs(out, directory, parent_mode=parent_mode,
                                              parent_directory=old_parent)
            self.assertFalse(parent.exists() or parent.is_symlink())
            self.assertEqual(fake_report.read_text(), '{"status": "PASS"}')
            self.assertEqual(precious.read_text(), 'keep')

    def test_cleanup_symlinked_ancestor_of_parent_does_not_touch_target(self):
        ancestor = self.folder / 'ancestor-parent-replaced'
        parent = ancestor / 'parent'
        out = parent / 'out'
        out.mkdir(parents=True)
        directory = out.stat()
        old_parent = parent.stat()
        parent_mode = stat.S_IMODE(old_parent.st_mode)
        moved = self.folder / 'ancestor-parent-moved'
        ancestor.rename(moved)
        target = self.folder / 'ancestor-unrelated-target'
        (target / 'parent' / 'out').mkdir(parents=True)
        fake_report = target / 'parent' / 'out' / 'report.json'
        precious = target / 'parent' / 'out' / 'precious.txt'
        fake_report.write_text('{"status": "PASS"}')
        precious.write_text('KEEP')
        target_mode = stat.S_IMODE((target / 'parent').stat().st_mode)
        ancestor.symlink_to(target, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'symlinked ancestor'):
            verify._cleanup_grace_outputs(out, directory, parent_mode=parent_mode,
                                          parent_directory=old_parent)
        self.assertFalse(ancestor.exists() or ancestor.is_symlink())
        self.assertEqual(fake_report.read_text(), '{"status": "PASS"}')
        self.assertEqual(precious.read_text(), 'KEEP')
        self.assertEqual(stat.S_IMODE((target / 'parent').stat().st_mode), target_mode)

    def test_evidence_directory_collision_leaves_no_report(self):
        out = self.folder / 'evidence-dir-attack'
        legit = self.run_verify('legit-for-evidence-dir')
        self.assertEqual(legit['status'], 'PASS', legit)
        fake = (self.folder / 'legit-for-evidence-dir' / 'report.json').read_bytes()
        script = (
            'from pathlib import Path\n'
            f'Path({str(out / "report.json")!r}).write_bytes({fake!r})\n'
            f'Path({str(out / "evidence.json")!r}).mkdir()\n'
            'raise SystemExit(1)\n')
        self.policy['checks'][0]['argv'] = [sys.executable, '-B', '-c', script]
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        with self.assertRaises(OSError):
            verify.run(self.root, self.policy_path, 'full', self.base, out,
                       plan_path=self.plan_path, task_id='T-01')
        self.assertFalse((out / 'report.json').exists())
        self.assertFalse((out / 'grace-trace.json').exists())
        self.assertTrue((out / 'evidence.json').is_dir())

    def test_draft_run_trace_has_graph_and_effective_runner(self):
        self.set_rigor('standard')
        grace.context_write(self.root, self.policy_path)
        self.refresh_base()
        self.policy['state'] = 'draft'
        self.policy_path.write_text(json.dumps(self.policy))
        self.refresh_base()
        result = self.run_verify('draft-run')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'POLICY_DRAFT')
        trace = json.loads((self.folder / 'draft-run' / 'grace-trace.json').read_text())
        self.assertEqual(trace['status'], 'BLOCKED')
        self.assertEqual(trace['requirements']['R-001']['modules'],
                         ['shop.checkout', 'shop.value'])
        self.assertIn('shop.checkout', trace['modules'])
        self.assertEqual(result['runner_sha256'],
                         grace_model.effective_runner_digest(KIT_ROOT / '.agents' / 'tools',
                                                             self.policy_path))

    def test_plan_self_acceptance_uses_effective_runner(self):
        plan = json.loads(json.dumps(self.plan))
        plan['tasks'][0]['acceptance'] = 'accepted'
        plan_path = self.folder / 'bad-plan.json'
        plan_path.write_text(json.dumps(plan))
        out = self.folder / 'self-block'
        result = verify.run(self.root, self.policy_path, 'full', self.base, out,
                            plan_path=plan_path, task_id='T-01')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        self.assertEqual(result['runner_sha256'],
                         grace_model.effective_runner_digest(KIT_ROOT / '.agents' / 'tools',
                                                             self.policy_path))
        self.assertEqual(result['manual_requirements'], ['R-002'])
        self.assertFalse((out / 'grace-trace.json').exists())

    def test_unhashable_grace_config_values_blocked(self):
        log_schema = self.root / '.agents' / 'grace' / 'log-schema.json'
        contracts = self.root / '.agents' / 'grace' / 'contracts.json'
        original_schema = log_schema.read_text()
        original_contracts = contracts.read_text()
        try:
            data = json.loads(original_schema)
            data['levels'] = [['info']]
            log_schema.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'GRACE_CONFIG_INVALID'):
                grace_model.load_trusted_model(self.policy_path)
            result = self.run_verify('bad-levels')
            self.assertEqual(result['status'], 'BLOCKED')
            self.assertEqual(result['reason'], 'GRACE_CONFIG_INVALID')
            log_schema.write_text(original_schema)
            data = json.loads(original_contracts)
            data['contracts'][0]['assertions'][0]['assert'] = []
            contracts.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'GRACE_CONFIG_INVALID'):
                grace_model.load_trusted_model(self.policy_path)
            result = self.run_verify('bad-assert')
            self.assertEqual(result['status'], 'BLOCKED')
            self.assertEqual(result['reason'], 'GRACE_CONFIG_INVALID')
        finally:
            log_schema.write_text(original_schema)
            contracts.write_text(original_contracts)

    def test_ascii_json_outputs_are_valid_json(self):
        requirements = self.root / '.agents' / 'grace' / 'requirements.json'
        data = json.loads(requirements.read_text())
        data['requirements'][0]['title'] = 'Checkout 😀 total'
        requirements.write_text(json.dumps(data, ensure_ascii=False))
        shop = self.root / 'src' / 'shop.py'
        shop.write_text(shop.read_text().replace(
            'Compute checkout totals', 'Compute checkout totals 😀'))
        env = dict(os.environ, PYTHONIOENCODING='ascii')
        command = [sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'grace.py'),
                   '--root', str(self.root), '--policy', str(self.policy_path)]
        graph_run = subprocess.run(command + ['graph'], env=env, capture_output=True)
        self.assertEqual(graph_run.returncode, 0, graph_run.stderr)
        graph = json.loads(graph_run.stdout.decode('ascii'))
        self.assertIn('😀', graph['requirements']['R-001']['title'])
        self.assertIn('😀', graph['modules']['shop.checkout']['purpose'])
        trace_run = subprocess.run(command + ['trace'], env=env, capture_output=True)
        self.assertEqual(trace_run.returncode, 0, trace_run.stderr)
        trace = json.loads(trace_run.stdout.decode('ascii'))
        self.assertEqual(trace['requirements']['R-001']['modules'],
                         ['shop.checkout', 'shop.value'])
        schema_path = self.root / '.agents' / 'grace' / 'log-schema.json'
        original_schema = schema_path.read_text()
        try:
            schema = json.loads(original_schema)
            schema['events']['checkout.computed']['classifiers']['domain'] = '😀'
            schema_path.write_text(json.dumps(schema, ensure_ascii=False))
            log_path = self.folder / 'emoji.jsonl'
            log_path.write_text(json.dumps(log_event(
                'checkout.computed',
                {'domain': '😀', 'aggregate': 'checkout',
                 'action': 'computed', 'outcome': 'success'},
                {'total': 120, 'currency': 'RUB'}), ensure_ascii=False) + '\n')
            summary_run = subprocess.run(command + ['logs', 'summarize', '--file', str(log_path)],
                                         env=env, capture_output=True)
            self.assertEqual(summary_run.returncode, 0, summary_run.stderr)
            summary = json.loads(summary_run.stdout.decode('ascii'))
            self.assertEqual(summary['classifiers']['domain'], {'😀': 1})
        finally:
            schema_path.write_text(original_schema)

    def test_custom_context_filename_and_fast_profile(self):
        config = self.root / '.agents' / 'grace' / 'config.json'
        data = json.loads(config.read_text())
        data['rigor'] = 'standard'
        data['context'] = {'filename': 'CONTEXT.md'}
        config.write_text(json.dumps(data))
        grace.context_write(self.root, self.policy_path)
        self.assertTrue((self.root / 'src' / 'CONTEXT.md').is_file())
        self.refresh_base()
        self.assertEqual(grace.check(self.root, self.policy_path), [])
        self.assertEqual(self.run_verify('custom-full')['status'], 'PASS')
        fast = verify.run(self.root, self.policy_path, 'fast', self.base,
                          self.folder / 'custom-fast', plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(fast['status'], 'PASS', fast)
        self.assertEqual(fast['profile'], 'fast')
        self.assertTrue((self.folder / 'custom-fast' / 'grace-trace.json').is_file())

    def test_context_sanitization_and_reserved_requirement(self):
        module = grace_context.Module(
            'shop_x', 'src/evil\nINJECTED LINE.py', '<b>raw</b>',
            ('k<', 'unit_test'), ('R_001',), ('t`[x]',))
        graph = {'requirements': {'R_001': {
            'title': '<i>Title_x</i>', 'statement': 'S_total', 'priority': 'must',
            'source': {'path': 'src/shop_x.py', 'anchor': None},
            'modules': [], 'checks': ['unit_test'], 'scenarios': ['S_1'], 'contracts': ['C_1']}}}
        block = grace_context.render_context_block('src\nINJECTED DIR', [module], graph)
        self.assertNotIn('<b>', block)
        self.assertNotIn('<i>', block)
        self.assertNotIn('\nINJECTED', block)
        self.assertNotIn('```', block)
        self.assertEqual(grace_context._code('back`tick'), '``back`tick``')
        self.assertEqual(grace_context._code('k<'), '`k<`')
        self.assertIn('&lt;b&gt;', block)
        self.assertEqual(grace_context._inline(r'\[label\](https://evil.example)'),
                         r'\\\[label\\\](https://evil.example)')
        self.assertEqual(grace_context._inline(r'\*em\*'), r'\\\*em\\\*')
        self.assertEqual(grace_context._inline('~~strike~~'), r'\~\~strike\~\~')
        self.assertIn('`shop_x`', block)
        self.assertIn('`src/evil INJECTED LINE.py`', block)
        self.assertIn('`unit_test`', block)
        self.assertIn('`R_001`', block)
        self.assertIn('Title_x', block)
        self.assertIn('src/shop_x.py', block)
        self.assertNotIn('&#95;', block)
        unsafe = grace_context.Module(
            'safe_module', 'src/safe.md',
            '[label](https://example.invalid) *em* _edge_ <!-- GRACE-CONTEXT:END -->',
            ('keyword <!-- GRACE-CONTEXT:END -->',), ('R_001',), ('trap',))
        unsafe_graph = {'requirements': {'R_001': {
            'title': '[title](https://evil.example)', 'statement': 'S', 'priority': 'must',
            'source': {'path': 'src/safe.md', 'anchor': None},
            'modules': [], 'checks': [], 'scenarios': [], 'contracts': []}}}
        unsafe_block = grace_context.render_context_block('src', [unsafe], unsafe_graph)
        self.assertEqual(unsafe_block.count(grace_context.CONTEXT_BEGIN), 1)
        self.assertEqual(unsafe_block.count(grace_context.CONTEXT_END), 1)
        self.assertIn('\\[label\\](https://example.invalid)', unsafe_block)
        self.assertIn('\\*em\\*', unsafe_block)
        self.assertIn('\\_edge\\_', unsafe_block)
        self.assertIn('\\[title\\](https://evil.example)', unsafe_block)
        merged = grace_context.merge_context(None, unsafe_block)
        self.assertEqual(merged.count(grace_context.CONTEXT_BEGIN), 1)
        self.assertEqual(merged.count(grace_context.CONTEXT_END), 1)
        requirements_path = self.root / '.agents' / 'grace' / 'requirements.json'
        original = requirements_path.read_text()
        data = json.loads(original)
        data['requirements'][0]['id'] = 'accepted'
        requirements_path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'GRACE_CONFIG_INVALID'):
            grace_model.load_trusted_model(self.policy_path)
        requirements_path.write_text(original)

    def test_context_metadata_code_spans_and_link_validation_branches(self):
        self.set_rigor('standard')
        module = grace_context.Module(
            'shop_checkout', 'src/shop_checkout.py', 'Purpose_text',
            ('check_out',), ('R_EX_01',), ('trap_one',))
        graph = {'requirements': {'R_EX_01': {
            'title': 'Total_x', 'statement': 'Value_1', 'priority': 'must',
            'source': {'path': 'src/shop_checkout.py', 'anchor': None},
            'modules': ['shop_checkout'], 'checks': ['unit_test'],
            'scenarios': ['S_1'], 'contracts': ['C_1']}}}
        block = grace_context.render_context_block('src_dir', [module], graph)
        for text in ('shop_checkout', 'src/shop_checkout.py', 'check_out',
                     'R_EX_01', 'unit_test', 'Total_x', 'src_dir'):
            with self.subTest(text=text):
                self.assertIn(text, block)
        self.assertNotIn('&#95;', block)
        policy, _ = verify.load(self.policy_path)
        model = grace_model.load_trusted_model(self.policy_path)
        missing_registry = json.loads(json.dumps(policy))
        missing_registry['requirements'].append(
            {'id': 'R-EXTRA', 'source': 'x', 'description': 'x', 'method': 'manual'})
        self.assertIn('GRACE_GRAPH_INVALID',
                      {item.code for item in grace_model.validate_trusted_links(
                          model, missing_registry)})
        bad_scenario_check = json.loads(json.dumps(policy))
        bad_scenario_check['checks'][1]['requirements'] = []
        self.assertIn('GRACE_GRAPH_INVALID',
                      {item.code for item in grace_model.validate_trusted_links(
                          model, bad_scenario_check)})
        contracts_path = self.root / '.agents' / 'grace' / 'contracts.json'
        original_contracts = contracts_path.read_text()
        try:
            data = json.loads(original_contracts)
            data['contracts'][0]['requirement'] = 'R-002'
            contracts_path.write_text(json.dumps(data))
            changed = grace_model.load_trusted_model(self.policy_path)
            findings = grace_model.validate_trusted_links(changed, policy)
            self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
            data = json.loads(original_contracts)
            data['contracts'][0]['requirement'] = 'R-999'
            contracts_path.write_text(json.dumps(data))
            changed = grace_model.load_trusted_model(self.policy_path)
            findings = grace_model.validate_trusted_links(changed, policy)
            self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
        finally:
            contracts_path.write_text(original_contracts)
        scenarios_path = self.root / '.agents' / 'grace' / 'scenarios.json'
        original_scenarios = scenarios_path.read_text()
        try:
            data = json.loads(original_scenarios)
            data['scenarios'][0]['requirement'] = 'R-999'
            scenarios_path.write_text(json.dumps(data))
            changed = grace_model.load_trusted_model(self.policy_path)
            findings = grace_model.validate_trusted_links(changed, policy)
            self.assertIn('GRACE_GRAPH_INVALID', {item.code for item in findings})
        finally:
            scenarios_path.write_text(original_scenarios)

    def test_trace_accepts_fast_and_integrity_reports_rejects_nonpass_duplicates(self):
        fast = verify.run(self.root, self.policy_path, 'fast', self.base,
                          self.folder / 'fast-trace', plan_path=self.plan_path, task_id='T-01')
        self.assertEqual(fast['status'], 'PASS', fast)
        fast_out = self.folder / 'fast-trace'
        fast_trace = grace.trace_document(self.root, self.policy_path,
                                          fast_out / 'report.json', fast_out / 'evidence.json')
        self.assertEqual(fast_trace['status'], 'PASS')
        full = self.run_verify('full-for-integrity')
        self.assertEqual(full['status'], 'PASS', full)
        full_out = self.folder / 'full-for-integrity'
        report = json.loads((full_out / 'report.json').read_text())
        integrity = json.loads(json.dumps(report))
        integrity['status'] = 'BLOCKED'
        integrity['reason'] = 'EVIDENCE_INTEGRITY_FAILURE'
        integrity['checks'][0]['evidence_integrity'] = 'FAIL'
        integrity_path = self.folder / 'integrity-report.json'
        integrity_path.write_text(json.dumps(integrity))
        traced = grace.trace_document(self.root, self.policy_path,
                                      integrity_path, full_out / 'evidence.json')
        self.assertEqual(traced['status'], 'BLOCKED')
        duplicate = json.loads(json.dumps(report))
        duplicate['status'] = 'FAIL'
        duplicate['reason'] = 'X'
        duplicate['checks'].append(json.loads(json.dumps(duplicate['checks'][0])))
        duplicate_path = self.folder / 'duplicate-fail.json'
        duplicate_path.write_text(json.dumps(duplicate))
        with self.assertRaisesRegex(ValueError, 'REPORT_INVALID'):
            grace.trace_document(self.root, self.policy_path, duplicate_path)
        device = json.loads(json.dumps(report))
        device['status'] = 'FAIL'
        device['reason'] = 'X'
        device['checks'][0]['id'] = 'CON'
        device['checks'][0]['log'] = 'CON.log'
        device_path = self.folder / 'device-fail.json'
        device_path.write_text(json.dumps(device))
        with self.assertRaisesRegex(ValueError, 'REPORT_INVALID'):
            grace.trace_document(self.root, self.policy_path, device_path)

    def test_policy_self_acceptance_uses_effective_runner(self):
        self.policy['acceptance'] = 'accepted'
        self.policy_path.write_text(json.dumps(self.policy))
        result = self.run_verify('policy-self-block')
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertEqual(result['reason'], 'SELF_ACCEPTANCE_FORBIDDEN')
        self.assertEqual(result['runner_sha256'],
                         grace_model.effective_runner_digest(KIT_ROOT / '.agents' / 'tools',
                                                             self.policy_path))
        self.assertFalse((self.folder / 'policy-self-block' / 'grace-trace.json').exists())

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
        self.refresh_base()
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
        stray.unlink()
        stray.symlink_to('../src/AGENTS.md')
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
            '<!-- <grace-module id="ui.component" purpose="UI component"> -->\n'
            '<!-- <keyword>button</keyword> -->\n'
            '<!-- <requirement ref="R-001"/> -->\n'
            '<!-- </grace-module> -->\n')
        self.assertEqual(grace_context.parse_module_header(html, 'component.html').id, 'ui.component')
        jsdoc = self.folder / 'jsdoc.js'
        jsdoc.write_text(
            '/**\n'
            ' * <grace-module id="web.jsdoc" purpose="JSDoc module">\n'
            ' * <keyword>doc</keyword>\n'
            ' *\n'
            ' * <requirement ref="R-001"/>\n'
            ' * </grace-module>\n'
            ' */\n')
        self.assertEqual(grace_context.parse_module_header(jsdoc, 'jsdoc.js').id, 'web.jsdoc')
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
            ('nested-keyword.js', '// <grace-module id="x" purpose="x">\n'
                                  '// <keyword>alpha <b>BETA</b> gamma</keyword>\n'
                                  '// <requirement ref="R-001"/>\n'
                                  '// </grace-module>\n'),
            ('nested-trap.js', '// <grace-module id="x" purpose="x">\n'
                               '// <keyword>k</keyword>\n'
                               '// <requirement ref="R-001"/>\n'
                               '// <trap>before <i>inside</i> after</trap>\n'
                               '// </grace-module>\n'),
            ('reserved-id.js', '// <grace-module id="accepted" purpose="x">\n'
                               '// <keyword>k</keyword>\n'
                               '// <requirement ref="R-001"/>\n'
                               '// </grace-module>\n'),
            ('long-purpose.js', f'// <grace-module id="x" purpose="{"p" * 2049}">\n'
                                '// <keyword>k</keyword>\n'
                                '// <requirement ref="R-001"/>\n'
                                '// </grace-module>\n'),
            ('tail-text.js', '// <grace-module id="x" purpose="x">\n'
                             '// <keyword>k</keyword>TAIL\n'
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
        self.refresh_base()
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
