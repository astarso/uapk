import json
import os
from pathlib import Path
import shutil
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

    def test_verify_validate_grace_structure_and_unsafe_configs(self):
        command = [sys.executable, str(KIT_ROOT / '.agents' / 'tools' / 'verify.py'),
                   '--root', str(self.root), '--policy', str(self.policy_path), 'validate']
        valid = subprocess.run(command, capture_output=True)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertIn(b'State: configured', valid.stdout)
        config = self.root / '.agents' / 'grace' / 'config.json'
        contracts = self.root / '.agents' / 'grace' / 'contracts.json'
        original_config = config.read_bytes()
        original_contracts = contracts.read_bytes()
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
            outside = self.folder / 'outside-config.json'
            outside.write_bytes(original_config)
            config.unlink()
            config.symlink_to(outside)
            linked = subprocess.run(command, capture_output=True)
            self.assertEqual(linked.returncode, 2)
            self.assertIn(b'GRACE_CONFIG_INVALID', linked.stderr)
        finally:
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
            {'version': 1, 'levels': ['info'], 'events': {}},
            {'version': 1, 'levels': ['info'], 'events': {'x': {'classifiers': {}, 'required_data': []}}},
            {'version': 1, 'levels': ['info'], 'events': {'x': {
                'classifiers': {'domain': 'billing'}, 'required_data': ['bad path']}}},
        ):
            with self.subTest(schema=bad), self.assertRaises(ValueError):
                grace_logs.validate_log_schema(bad)
        for bad in (
            {'assert': 'exists'},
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
            '<!-- <grace-module id="ui.component" purpose="UI component"> -->\n'
            '<!-- <keyword>button</keyword> -->\n'
            '<!-- <requirement ref="R-001"/> -->\n'
            '<!-- </grace-module> -->\n')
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
