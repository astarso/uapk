import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import adr
import grace_model
import measure
import verify
import workplan

ROOT = Path(__file__).resolve().parents[1]


def link_targets(text):
    return re.findall(r'\]\(([^)\s]+)\)', text)


def headings(text):
    return re.findall(r'^#{1,6}\s+(.*)$', text, re.M)


def slugify(value):
    value = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', value)
    value = value.replace('`', '').lower()
    value = re.sub(r'[^\w\s-]', '', value)
    return re.sub(r'\s+', '-', value)


class DocsTests(unittest.TestCase):
    def test_readme_language_parity(self):
        english = (ROOT / 'README.md').read_text(encoding='utf-8')
        russian = (ROOT / 'README.ru.md').read_text(encoding='utf-8')
        self.assertEqual(link_targets(english), link_targets(russian))
        self.assertEqual(len(headings(english)), len(headings(russian)))
        self.assertEqual(len(headings(english)), 16)
        self.assertEqual(re.findall(r'^(#{1,6})\s', english, re.M),
                         re.findall(r'^(#{1,6})\s', russian, re.M))
        self.assertEqual(sorted(re.findall(r'`([^`\n]+)`', english)),
                         sorted(re.findall(r'`([^`\n]+)`', russian)))
        all_en = re.findall(r'```([a-z]*)\n(.*?)```', english, re.S)
        all_ru = re.findall(r'```([a-z]*)\n(.*?)```', russian, re.S)
        self.assertEqual([lang for lang, _ in all_en], [lang for lang, _ in all_ru])
        for (lang_en, body_en), (_lang_ru, body_ru) in zip(all_en, all_ru):
            if lang_en == 'text':
                self.assertEqual(len(body_en.splitlines()), len(body_ru.splitlines()))
            else:
                self.assertEqual(body_en, body_ru)

    def test_markdown_links_and_anchors_resolve(self):
        documents = sorted(path for path in ROOT.rglob('*.md') if '.git' not in path.parts)
        slugs = {}
        for document in documents:
            text = document.read_text(encoding='utf-8')
            values = []
            seen = {}
            for heading in headings(text):
                base = slugify(heading)
                count = seen.get(base, 0)
                values.append(base if count == 0 else f'{base}-{count}')
                seen[base] = count + 1
            slugs[document.resolve()] = set(values)
        for document in documents:
            text = document.read_text(encoding='utf-8')
            for target in link_targets(text):
                if '://' in target or target.startswith('mailto:'):
                    continue
                path_part, _, fragment = target.partition('#')
                destination = (document.parent / path_part).resolve() if path_part else document.resolve()
                with self.subTest(document=document.relative_to(ROOT).as_posix(), target=target):
                    self.assertTrue(destination.exists(), target)
                    if fragment and destination in slugs:
                        self.assertIn(fragment, slugs[destination], target)

    def test_adr_verified_metadata_and_evidence(self):
        paths = sorted(ROOT.glob('docs/adr/[0-9]*.md'))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path.name):
                text = path.read_text(encoding='utf-8')
                if '- Implementation: VERIFIED' in text:
                    self.assertNotIn('remains pending', text)
                    self.assertNotIn('does not claim verified acceptance', text)
                    match = re.search(r'^- Verified SHA:\s*([0-9a-f]{40,64})$', text, re.M)
                    self.assertIsNotNone(match)
                    subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e',
                                    match.group(1) + '^{commit}'],
                                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    evidence_path = re.search(r'docs/plans/[\w./-]+\.md', text)
                    self.assertIsNotNone(evidence_path)
                    self.assertTrue((ROOT / evidence_path.group(0)).is_file())
                    subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e',
                                    match.group(1) + ':' + evidence_path.group(0)],
                                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                else:
                    self.assertIn('- Implementation: IN_PROGRESS', text)
                    self.assertIn('- Verified SHA: -', text)
                    self.assertIn('- Evidence: -', text)
        _, errors = adr.check(ROOT / 'docs/adr')
        self.assertEqual(errors, [])

    def test_grace_strict_context_exception_documented(self):
        guide = (ROOT / '.agents/guides/grace.md').read_text(encoding='utf-8')
        architecture = (ROOT / 'docs/plans/grace7-flex/02-architecture.md').read_text(
            encoding='utf-8')
        self.assertIn('context documents', guide)
        self.assertIn('context documents', architecture)

    def test_grace_opt_in_install_documented(self):
        english = (ROOT / 'README.md').read_text(encoding='utf-8')
        russian = (ROOT / 'README.ru.md').read_text(encoding='utf-8')
        install = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
        agents = (ROOT / 'AGENTS.md').read_text(encoding='utf-8')
        guide = (ROOT / '.agents/guides/grace.md').read_text(encoding='utf-8')

        def section(text, heading, next_heading):
            start = text.index(heading)
            end = text.index(next_heading, start)
            return text[start:end]

        for text, prompt in (
            (section(english, '### Option 1: Install with your AI agent',
                     '### What to expect after agent-assisted installation'),
             'GRACE is optional and off by default'),
            (section(russian, '### Вариант 1. Установка через вашего ИИ-агента',
                     '### Что должно произойти после установки через ИИ'),
             'GRACE необязателен и по умолчанию отключён'),
        ):
            self.assertIn(prompt, text)
            self.assertIn('.agents/grace/', text)
            self.assertIn('verification.json', text)
        for text, heading, next_heading, phrase in (
            (english, '### Option 2: Manual installation',
             '## Which instructions should you use, and when?',
             'Installing the KIT does not turn GRACE on'),
            (russian, '### Вариант 2. Ручная установка',
             '## Какую инструкцию использовать и когда',
             'Установка KIT не включает GRACE'),
        ):
            option = section(text, heading, next_heading)
            self.assertIn('GRACE', option)
            for needle in ('.agents/grace/', '.agents/guides/grace.md',
                           '.agents/examples/grace/', 'light', 'standard', 'strict',
                           'grace.py check', 'context --write',
                           'verify.py run --profile full'):
                self.assertIn(needle, option)
            self.assertIn(phrase, text)
        self.assertIn('Installing the KIT does not enable GRACE', install)
        self.assertIn('No GRACE configuration found', install)
        self.assertIn('report GRACE separately', install)
        self.assertIn('GRACE is optional and works only', agents)
        self.assertIn('GRACE is optional and does not run unless', guide)

    def test_grace_examples_validate_structurally(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shutil.copytree(ROOT / '.agents/examples/grace', base / '.agents/grace')
            model = grace_model.load_trusted_model(base / '.agents/verification.json')
            self.assertIsNotNone(model)
            self.assertEqual(model.config.rigor, 'standard')
            self.assertEqual(set(model.requirements), {'R-EX-01'})
            self.assertEqual(set(model.contracts), {'C-EX-01'})
            self.assertEqual(set(model.scenarios), {'S-EX-01'})
            policy = {
                'requirements': [{'id': 'R-EX-01', 'source': 'prototype', 'description': 'x',
                                  'method': 'machine'}],
                'checks': [{'id': 'e2e_checkout', 'argv': ['true'], 'cwd': '.',
                            'timeout_seconds': 1, 'tier': 'full',
                            'requirements': ['R-EX-01'], 'evidence_kind': 'acceptance'}],
            }
            self.assertEqual(grace_model.validate_trusted_links(model, policy), [])

    def test_examples_validate_after_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            agents = base / '.agents'
            shutil.copytree(ROOT / '.agents/playbooks', agents / 'playbooks')
            shutil.copytree(ROOT / '.agents/examples', agents / 'examples')
            policy_path = agents / 'verification.json'
            shutil.copyfile(ROOT / '.agents/examples/verification.example.json', policy_path)
            policy, _ = verify.load(policy_path)
            _, checks = verify.validate(policy)
            self.assertIn('measure', checks['unit'])
            measure.load_bench(policy_path, checks['unit']['measure'])
            plan, _ = verify.load(ROOT / '.agents/examples/workplan.example.json')
            self.assertEqual(workplan.validate(plan), [])
            self.assertEqual({task['playbook'] for task in plan['tasks']}, {'feature', 'refactoring'})
