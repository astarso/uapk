import copy
from pathlib import Path
import unittest
import playbooks


def sample():
    return {
        'version': 1,
        'id': 'sample',
        'title': 'Sample',
        'applies_when': 'Testing playbook rules.',
        'steps': [
            {'id': 'fail', 'action': 'Reproduce the failure.', 'evidence': ['failed']},
            {'id': 'pass', 'action': 'Verify the fix.', 'evidence': ['passed']},
        ],
        'required_evidence': [
            {'id': 'failed', 'kind': 'regression', 'outcome': 'FAIL', 'subject': 'ancestor'},
            {'id': 'passed', 'kind': 'regression', 'outcome': 'PASS', 'subject': 'target',
             'same_check': 'failed'},
        ],
        'review_criteria': ['The change fixes the root cause.'],
    }


class PlaybookTests(unittest.TestCase):
    def test_shipped_playbooks_validate(self):
        directory = Path(__file__).resolve().parents[1] / '.agents' / 'playbooks'
        loaded = playbooks.validate_playbook_dir(directory)
        self.assertEqual(set(loaded), {'bug-fix', 'feature', 'refactoring'})
        for playbook in loaded.values():
            self.assertEqual(len(playbook.sha256), 64)

    def test_duplicate_rule_id_rejected(self):
        data = sample()
        data['required_evidence'][1]['id'] = 'failed'
        with self.assertRaises(ValueError):
            playbooks.validate_playbook(data)

    def test_unknown_kind_rejected(self):
        data = sample()
        data['required_evidence'][0]['kind'] = 'mystery'
        with self.assertRaises(ValueError):
            playbooks.validate_playbook(data)

    def test_dangling_step_evidence_rejected(self):
        data = sample()
        data['steps'][0]['evidence'] = ['missing']
        with self.assertRaises(ValueError):
            playbooks.validate_playbook(data)

    def test_bad_same_check_rejected(self):
        for target in ('self', 'missing', 'kind'):
            with self.subTest(target=target):
                data = sample()
                if target == 'self':
                    data['required_evidence'][0]['same_check'] = 'failed'
                elif target == 'missing':
                    data['required_evidence'][1]['same_check'] = 'missing'
                else:
                    data['required_evidence'][1]['kind'] = 'acceptance'
                with self.assertRaises(ValueError):
                    playbooks.validate_playbook(data)

    def test_duplicate_step_ids_and_empty_criteria_rejected(self):
        data = sample()
        data['steps'][1]['id'] = 'fail'
        with self.assertRaises(ValueError):
            playbooks.validate_playbook(data)
        data = sample()
        data['review_criteria'] = ['']
        with self.assertRaises(ValueError):
            playbooks.validate_playbook(data)

    def test_same_check_requires_matching_check_id(self):
        playbook = playbooks.validate_playbook(sample(), 'sample')
        target = [{'check': 'reg', 'evidence_kind': 'regression', 'status': 'PASS'}]
        ancestor = [{'check': 'other', 'evidence_kind': 'regression', 'status': 'FAIL'}]
        findings = playbooks.check_required_evidence(playbook, target, ancestor)
        self.assertEqual({f.code for f in findings}, {'PLAYBOOK_EVIDENCE_MISSING'})
        ancestor[0]['check'] = 'reg'
        self.assertEqual(playbooks.check_required_evidence(playbook, target, ancestor), [])

    def test_unhashable_rule_values_rejected(self):
        for field, value in (('kind', ['acceptance']), ('outcome', {'x': 1}), ('subject', ['target'])):
            with self.subTest(field=field):
                data = sample()
                data['required_evidence'][0][field] = value
                with self.assertRaises(ValueError):
                    playbooks.validate_playbook(data)

    def test_playbook_loader_rejects_bad_file(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            valid = directory / 'sample.json'
            valid.write_text(json.dumps(sample()))
            loaded = playbooks.load_playbook(directory, 'sample')
            self.assertEqual(loaded.id, 'sample')
            self.assertEqual(len(loaded.sha256), 64)
            self.assertEqual(set(playbooks.validate_playbook_dir(directory)), {'sample'})
            data = copy.deepcopy(sample())
            data['id'] = 'wrong'
            with self.assertRaisesRegex(ValueError, 'does not match file name'):
                playbooks.validate_playbook(data, 'sample')
            valid.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'does not match file name'):
                playbooks.load_playbook(directory, 'sample')
            with self.assertRaisesRegex(ValueError, 'does not match file name'):
                playbooks.validate_playbook_dir(directory)
            deep = directory / 'deep.json'
            deep.write_text('[' * 20000 + ']' * 20000)
            with self.assertRaisesRegex(ValueError, 'nesting is too deep'):
                playbooks.load_playbook(directory, 'deep')
