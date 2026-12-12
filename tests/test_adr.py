import os
import shutil
import subprocess
import re
import tempfile
import unittest
from pathlib import Path
import adr


class AdrTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def examples(self):
        for file in (adr.ROOT / '.agents/examples').glob('0*.md'):
            shutil.copy(file, self.folder)

    def test_empty(self):
        self.assertEqual(adr.check(self.folder), ({}, []))

    def test_create_and_number(self):
        a = adr.create(self.folder, 'storage', 'Выбор хранилища')
        b = adr.create(self.folder, 'api', 'Границы API', True)
        self.assertEqual(a.name, '0001-storage.md')
        self.assertEqual(b.name, '0002-api.md')
        self.assertEqual(adr.check(self.folder)[1], [])

    def test_lite_default_and_full(self):
        a = adr.create(self.folder, 'storage', 'Выбор')
        b = adr.create(self.folder, 'api', 'Границы', lite=False)
        self.assertNotIn('## Критерии выбора', a.read_text())
        self.assertIn('## Критерии выбора', b.read_text())

    def test_examples(self):
        self.examples()
        self.assertEqual(adr.check(self.folder)[1], [])

    def test_duplicate(self):
        self.examples()
        shutil.copy(self.folder / '0001-single-snapshot.md', self.folder / '0001-duplicate.md')
        self.assertTrue(any('повтор номера' in e for e in adr.check(self.folder)[1]))

    def test_accepted_placeholder(self):
        file = adr.create(self.folder, 'storage', 'Хранилище')
        file.write_text(file.read_text().replace('proposed', 'accepted'), encoding='utf-8')
        self.assertTrue(adr.check(self.folder)[1])

    def test_missing_reciprocal(self):
        self.examples()
        file = self.folder / '0002-versioned-publication.md'
        file.write_text(file.read_text().replace('Заменяет: ADR-0001', 'Заменяет: —'), encoding='utf-8')
        self.assertTrue(any('взаимная' in e for e in adr.check(self.folder)[1]))

    def test_path_traversal(self):
        with self.assertRaises(ValueError):
            adr.create(self.folder, '../outside', 'Решение')

    def test_proposed_verified(self):
        file = adr.create(self.folder, 'storage', 'Хранилище')
        file.write_text(file.read_text().replace('NOT_STARTED', 'VERIFIED'), encoding='utf-8')
        self.assertTrue(any('VERIFIED' in e for e in adr.check(self.folder)[1]))

    def test_closed_placeholder_sections(self):
        file = adr.create(self.folder, 'storage', 'Хранилище')
        text = file.read_text().replace('proposed', 'accepted').replace('Ответственный: TBD', 'Ответственный: X').replace('Согласование: TBD', 'Согласование: X')
        file.write_text(re.sub(r'^TBD:.*$', '—', text, flags=re.M), encoding='utf-8')
        self.assertTrue(any('раздел' in e for e in adr.check(self.folder)[1]))

    def test_verified_requires_evidence(self):
        self.examples()
        file = self.folder / '0002-versioned-publication.md'
        text = file.read_text().replace('NOT_STARTED', 'VERIFIED', 1)
        file.write_text(text, encoding='utf-8')
        self.assertTrue(any('VERIFIED требует' in e for e in adr.check(self.folder)[1]))
        text = text.replace('- Реализация: VERIFIED', '- Реализация: VERIFIED\n- Проверенный SHA: ' + 'a'*40 + '\n- Доказательство: CI run 123')
        file.write_text(text, encoding='utf-8')
        self.assertEqual(adr.check(self.folder)[1], [])

    def history_base(self, root=None):
        self.examples()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(root or self.folder), *args], stderr=subprocess.PIPE).decode().strip()
        git('init', '-q'); git('config', 'user.name', 'Test'); git('config', 'user.email', 'test@example.invalid')
        git('add', '.'); git('commit', '-qm', 'base')
        return git('rev-parse', 'HEAD')

    def test_history_nested_registry(self):
        for directory in ('docs/adr', 'decisions with spaces'):
            with self.subTest(directory=directory), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self.folder = root / directory
                self.folder.mkdir(parents=True)
                base = self.history_base(root)
                result, errors = adr.check(self.folder)
                self.assertEqual(errors + adr.check_history(self.folder, base, result), [])
                file = self.folder / '0002-versioned-publication.md'
                file.write_text(file.read_text().replace('Статус: accepted', 'Статус: proposed'))
                result, _ = adr.check(self.folder)
                self.assertTrue(any('переход' in e for e in adr.check_history(self.folder, base, result)))
                file.unlink()
                result, _ = adr.check(self.folder)
                self.assertTrue(any('удалён' in e for e in adr.check_history(self.folder, base, result)))

    def test_empty_duplicate_metadata(self):
        file = adr.create(self.folder, 'cache', 'Кэш')
        file.write_text(file.read_text().replace('- Статус:', '- Статус:\n- Статус:'))
        self.assertTrue(adr.check(self.folder)[1])

    @unittest.skipIf(os.name == 'nt', 'Symlink permissions vary')
    def test_linked_record(self):
        file = adr.create(self.folder, 'cache', 'Кэш')
        original = file.rename(self.folder / 'original')
        file.symlink_to(original)
        self.assertTrue(adr.check(self.folder)[1])

    def test_registry_rejects_directory_entry(self):
        (self.folder / '0001-test.md').mkdir()
        self.assertTrue(adr.check(self.folder)[1])

    def test_history_deletion(self):
        base = self.history_base()
        (self.folder / '0003-external-api-timeouts.md').unlink()
        result, _ = adr.check(self.folder)
        self.assertTrue(any('удалён' in e for e in adr.check_history(self.folder, base, result)))

    def test_history_accepted_deletion(self):
        self.history_base()
        file = self.folder / '0003-external-api-timeouts.md'
        file.write_text(file.read_text().replace('Статус: proposed', 'Статус: accepted').replace('TBD', 'уточнено'), encoding='utf-8')
        def git(*args):
            return subprocess.check_output(['git', '-C', str(self.folder), *args], stderr=subprocess.PIPE).decode().strip()
        git('add', '.'); git('commit', '-qm', 'accept')
        base = git('rev-parse', 'HEAD')
        file.unlink()
        result, errors = adr.check(self.folder)
        self.assertEqual(errors, [])
        self.assertTrue(any('удалён' in e for e in adr.check_history(self.folder, base, result)))

    def test_history_transition(self):
        base = self.history_base()
        file = self.folder / '0002-versioned-publication.md'
        file.write_text(file.read_text().replace('Статус: accepted', 'Статус: proposed'), encoding='utf-8')
        result, _ = adr.check(self.folder)
        self.assertTrue(any('переход' in e for e in adr.check_history(self.folder, base, result)))

    def test_history_unchanged(self):
        base = self.history_base()
        result, _ = adr.check(self.folder)
        self.assertEqual(adr.check_history(self.folder, base, result), [])

    @unittest.skipIf(os.name == 'nt', 'Directory symlink permissions vary')
    def test_parent_link_cannot_redirect_registry(self):
        real = self.folder / 'real/adr'
        real.mkdir(parents=True)
        (self.folder / 'docs').symlink_to(real.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            adr.create(self.folder / 'docs/adr', 'escape', 'Wrong directory')
        self.assertEqual(list(real.iterdir()), [])

    def test_null_sha_cannot_be_evidence(self):
        self.examples()
        f = self.folder / '0002-versioned-publication.md'
        for width in (40, 64):
            text = (adr.ROOT / '.agents/examples' / f.name).read_text(encoding='utf-8')
            f.write_text(text.replace('NOT_STARTED', 'VERIFIED\n- Проверенный SHA: ' +
                                      '0'*width + '\n- Доказательство: run 1'), encoding='utf-8')
            self.assertTrue(adr.check(self.folder)[1])

    def test_closed_title_placeholder(self):
        self.examples()
        f = self.folder / '0002-versioned-publication.md'
        f.write_text(re.sub(r'^# .*', '# ADR-0002. TODO', f.read_text(encoding='utf-8')), encoding='utf-8')
        self.assertTrue(adr.check(self.folder)[1])

    def test_history_replacement_cannot_hide_deletion(self):
        base = self.history_base()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(self.folder), *args]).decode().strip()
        git('rm', '-q', '0003-external-api-timeouts.md')
        git('commit', '-qm', 'delete')
        git('replace', base, git('rev-parse', 'HEAD'))
        self.assertTrue(adr.check_history(self.folder, base, adr.check(self.folder)[0]))

    def test_new_refuses_broken_registry(self):
        (self.folder / 'bad.md').write_text('bad')
        with self.assertRaises(ValueError):
            adr.create(self.folder, 'storage', 'Хранилище')


if __name__ == '__main__':
    unittest.main()
