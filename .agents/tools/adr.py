#!/usr/bin/env python3
"""Локальная формальная проверка ADR. Не подтверждает согласование или факты."""
import argparse
import os
import stat
from datetime import date
from pathlib import Path
import re
import sys
import subprocess

ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r'([0-9]{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md\Z')
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')
FIELDS = ('Статус', 'Дата', 'Реализация', 'Ответственный', 'Согласование', 'Заменяет', 'Заменён')
STATUSES = {'proposed', 'accepted', 'rejected', 'superseded', 'deprecated'}
IMPLEMENTATION = {'NOT_STARTED', 'IN_PROGRESS', 'IMPLEMENTED', 'VERIFIED', 'BLOCKED'}
SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
PLACEHOLDER = re.compile(r'(?:TBD|TODO|N/A|[-—–]+|\.{3}|…)', re.I)

def valid_sha(value):
    return bool(SHA.fullmatch(value) and value.strip('0'))


def meaningful(value):
    return bool(value.strip()) and not PLACEHOLDER.fullmatch(value.strip())

HEADINGS = ('Контекст', 'Альтернативы', 'Решение', 'Последствия', 'Проверка и реализация', 'Источники и связи')


def records(folder):
    errors, result = [], {}
    for part in (folder, *folder.absolute().parents):
        if part.is_symlink() or getattr(part.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'Путь ADR содержит ссылку или перенаправление: {part}')
    if not folder.is_dir():
        raise ValueError(f'Требуется каталог ADR без симлинка: {folder}')
    for file in sorted(folder.iterdir()):
        if not file.name.endswith('.md'):
            continue
        if file.name == 'README.md':
            continue
        if file.is_symlink() or not file.is_file():
            errors.append(f'{file.name}: требуется обычный файл ADR')
            continue
        m = NAME.fullmatch(file.name)
        if not m or m[1] == '0000':
            errors.append(f'{file.name}: неверное имя ADR')
            continue
        key = m[1]
        if key in result:
            errors.append(f'{file.name}: повтор номера {key}')
            continue
        text = file.read_text(encoding='utf-8')
        if not re.match(rf'^# ADR-{key}\. \S[^\n]*', text):
            errors.append(f'{file.name}: заголовок не соответствует номеру')
        data = {}
        # Только блок метаданных до первого раздела.
        prefix = text.split('\n## ', 1)[0]
        for field in FIELDS:
            values = re.findall(rf'^- {field}:[ \t]*(.*)$', prefix, re.M)
            if len(values) != 1 or not values[0].strip():
                errors.append(f'{file.name}: требуется одно поле {field}')
            data[field] = values[0].strip() if values else ''
        result[key] = (file, data, text)
        status = data['Статус']
        if status not in STATUSES:
            errors.append(f'{file.name}: неизвестный статус')
        if data['Реализация'] not in IMPLEMENTATION:
            errors.append(f'{file.name}: неизвестное состояние реализации')
        try:
            if date.fromisoformat(data['Дата']).isoformat() != data['Дата']:
                raise ValueError
        except ValueError:
            errors.append(f'{file.name}: дата должна иметь вид YYYY-MM-DD')
        closed = status in {'accepted', 'superseded', 'deprecated', 'rejected'}
        for heading in HEADINGS:
            sections = re.findall(rf'^## {heading}[ \t]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
            if len(sections) != 1 or not sections[0].strip() or (closed and not meaningful(sections[0])):
                errors.append(f'{file.name}: нужен непустой раздел {heading}')
        if closed:
            if not meaningful(text.partition('\n')[0].removeprefix(f'# ADR-{key}. ')):
                errors.append(f'{file.name}: заполните заголовок')
            if re.search(r'\bTBD\b|\{\{(?:ID|TITLE|DATE)\}\}', text):
                errors.append(f'{file.name}: незаполненные поля в закрытом/принятом решении')
            for field in ('Ответственный', 'Согласование'):
                if not meaningful(data[field]):
                    errors.append(f'{file.name}: заполните {field} фактическими сведениями')
        if data['Реализация'] == 'VERIFIED':
            for field in ('Проверенный SHA', 'Доказательство'):
                values = re.findall(rf'^- {field}:[ \t]*(.*)$', prefix, re.M)
                if len(values) != 1 or not meaningful(values[0]) or (field == 'Проверенный SHA' and not valid_sha(values[0].strip())):
                    errors.append(f'{file.name}: VERIFIED требует корректное поле {field}')
        if status in {'proposed', 'rejected'} and data['Реализация'] == 'VERIFIED':
            errors.append(f'{file.name}: VERIFIED несовместим с {status}')
    return result, errors


def check(folder):
    result, errors = records(folder)
    for key, (file, data, _) in result.items():
        for field, inverse in (('Заменяет', 'Заменён'), ('Заменён', 'Заменяет')):
            value = data[field]
            if value == '—':
                if field == 'Заменён' and data['Статус'] == 'superseded':
                    errors.append(f'{file.name}: superseded требует ссылки на замену')
                continue
            # Один предшественник/преемник в этом формате; сложные связи — в тексте.
            m = re.fullmatch(r'ADR-([0-9]{4})', value)
            if not m or m[1] == key or m[1] not in result:
                errors.append(f'{file.name}: некорректная ссылка {field}: {value}')
                continue
            other = result[m[1]][1]
            if field == 'Заменяет' and data['Статус'] in {'proposed', 'rejected'}:
                continue  # Предложение ещё не меняет предыдущий ADR.
            if field == 'Заменяет' and other['Статус'] != 'superseded':
                errors.append(f'{file.name}: предшественник должен иметь статус superseded')
            if field == 'Заменён' and (data['Статус'] != 'superseded' or other['Статус'] not in {'accepted', 'superseded', 'deprecated'}):
                errors.append(f'{file.name}: некорректные статусы цепочки замены')
            if other[inverse] != f'ADR-{key}':
                errors.append(f'{file.name}: отсутствует взаимная ссылка {value}')
        seen, current = set(), key
        while current in result:
            if current in seen:
                errors.append(f'{file.name}: цикл замены')
                break
            seen.add(current)
            link = result[current][1]['Заменён']
            m = re.fullmatch(r'ADR-([0-9]{4})', link)
            if not m:
                break
            current = m[1]
    return result, errors


def check_history(folder, base, result):
    """Проверка сохранности опубликованных ID и переходов статуса; не проверяет смысл diff."""
    if not valid_sha(base):
        raise ValueError('base: нужен полный SHA')
    if any(k in os.environ for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR')):
        raise ValueError('Уберите переопределение каталога или индекса Git в окружении')
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', '-C', str(folder), *args], stderr=subprocess.PIPE, timeout=30)
    root = Path(os.fsdecode(git('rev-parse', '--show-toplevel')).removesuffix('\n')).resolve()
    rel = folder.resolve().relative_to(root)
    if git('rev-parse', '--verify', base + '^{commit}').decode().strip() != base:
        raise ValueError('base не является полным SHA коммита')
    git('merge-base', '--is-ancestor', base, 'HEAD')
    # git запускается из каталога ADR, а git show требует путь от корня.
    raw = git('ls-tree', '--full-name', '-z', '--name-only', base, '--', '.')
    allowed = {'proposed': {'proposed', 'accepted', 'rejected'},
               'accepted': {'accepted', 'superseded', 'deprecated'},
               'rejected': {'rejected'}, 'superseded': {'superseded'}, 'deprecated': {'deprecated'}}
    errors = []
    for name in os.fsdecode(raw).split('\x00'):
        path = Path(name)
        match = NAME.fullmatch(path.name)
        if path.parent != rel or not match:
            continue
        old = git('show', f'{base}:{name}').decode('utf-8')
        vals = re.findall(r'^- Статус:[ \t]*(.*)$', old.split('\n## ', 1)[0], re.M)
        key = match[1]
        if len(vals) != 1 or vals[0].strip() not in allowed:
            errors.append(f'{path.name}: некорректный статус в доверенной базе')
        elif key not in result or result[key][0].name != path.name:
            errors.append(f'{path.name}: опубликованный ADR удалён или переименован')
        elif result[key][1]['Статус'] not in allowed[vals[0].strip()]:
            errors.append(f'{path.name}: недопустимый переход статуса относительно base')
    return errors


def create(folder, slug, title, lite=True):
    if not SLUG.fullmatch(slug) or not title.strip() or '\n' in title or '\r' in title:
        raise ValueError('Нужны ASCII kebab-case slug и однострочный заголовок')
    result, errors = check(folder)
    if errors:
        raise ValueError('Сначала исправьте реестр: ' + '; '.join(errors))
    number = max((int(key) for key in result), default=0) + 1
    if number > 9999:
        raise ValueError('Исчерпана четырёхзначная нумерация')
    key = f'{number:04d}'
    template = ROOT / '.agents/templates' / ('ADR-LITE.md' if lite else 'ADR.md')
    body = template.read_text(encoding='utf-8').replace('{{ID}}', key).replace('{{DATE}}', date.today().isoformat()).replace('{{TITLE}}', title.strip())
    file = folder / f'{key}-{slug}.md'
    with file.open('x', encoding='utf-8') as out:
        out.write(body)
    return file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, default=ROOT / 'docs/adr', help='каталог ADR')
    sub = parser.add_subparsers(dest='command', required=True)
    check_cmd = sub.add_parser('check')
    check_cmd.add_argument('--base', help='Полный SHA доверенной базы для проверки истории')
    sub.add_parser('list')
    new = sub.add_parser('new')
    new.add_argument('--slug', required=True)
    new.add_argument('--title', required=True)
    size = new.add_mutually_exclusive_group()
    size.add_argument('--lite', dest='lite', action='store_true', help='Краткий ADR (по умолчанию)')
    size.add_argument('--full', dest='lite', action='store_false', help='Полный ADR')
    new.set_defaults(lite=True)
    args = parser.parse_args()
    try:
        if not args.dir.is_dir():
            raise ValueError(f'Каталог не существует: {args.dir}')
        if args.command == 'new':
            print(create(args.dir, args.slug, args.title, args.lite))
            return 0
        result, errors = check(args.dir)
        if args.command == 'check' and args.base is not None:
            errors.extend(check_history(args.dir, args.base, result))
        if args.command == 'list':
            for _, (file, data, _) in result.items():
                print(f'{file.name}\t{data["Статус"]}\t{data["Реализация"]}')
        if errors:
            for error in errors:
                print(error, file=sys.stderr)
            return 1
        print(f'Формальная проверка: OK, решений: {len(result)}; факты и реализация не проверены.')
        return 0
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
