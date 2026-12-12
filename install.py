#!/usr/bin/env python3
"""Перенести файлы комплекта без перезаписи проекта и без изменения Git."""
import argparse
import hashlib
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parent
DISTRIBUTION = {
    '.gitattributes', '.gitignore', 'install.py', 'INSTALL.md', 'README.md', 'README.ru.md', 'CHANGELOG.md',
    'tests/__init__.py', 'tests/test_install.py', 'tests/test_adr.py',
    'tests/test_verify.py', 'tests/test_workplan.py',
}
ADR = Path('docs/adr/README.md')


def inspect_path(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f'Нужен путь без ссылок и перенаправлений: {path}')
    return info


def read_file(path, limit):
    info = inspect_path(path)
    if not info or not stat.S_ISREG(info.st_mode):
        raise ValueError(f'Нужен обычный файл {path}')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f'Превышен размер поставки при чтении {path}')
    return data


def sources():
    yield ROOT / 'AGENTS.md'
    for parent in (ROOT / 'docs', ROOT / 'docs/adr', ROOT / 'tests'):
        inspect_path(parent)
    yield ROOT / ADR
    for name in sorted(DISTRIBUTION):
        yield ROOT / name
    pending = [ROOT / '.agents']
    while pending:
        directory = pending.pop()
        inspect_path(directory)
        names = set()
        for entry in directory.iterdir():
            if entry.name == '__pycache__':
                continue
            key = entry.name.casefold()
            if key in names or key == '.git' or key.endswith(('.', ' ')) or any(
                    c in entry.name for c in '\\:\r\n'):
                raise ValueError(f'Непереносимое имя в поставке: {entry!r}')
            names.add(key)
            info = inspect_path(entry)
            if info and stat.S_ISDIR(info.st_mode):
                pending.append(entry)
            else:
                yield entry


def payload():
    # Сверяем строки с реальным деревом. Пути из манифеста не используем для доступа к ФС.
    raw = read_file(ROOT / 'SHA256SUMS.txt', 128 * 1024).decode('utf-8')
    lines = raw.replace('\r\n', '\n').removesuffix('\n').split('\n')
    expected = set(lines)
    if len(expected) != len(lines):
        raise ValueError('Повторы в SHA256SUMS.txt')
    files = {}
    remaining = 8 * 1024 * 1024
    for source in sources():
        path = source.relative_to(ROOT)
        data = read_file(source, remaining)
        remaining -= len(data)
        line = f'{hashlib.sha256(data).hexdigest()}  ./{path.as_posix()}'
        if line not in expected:
            raise ValueError(f'Нет записи или не совпадает контрольная сумма для {path}')
        expected.remove(line)
        if path.as_posix() not in DISTRIBUTION:
            files[path] = data
    if expected:
        raise ValueError('Лишняя или повреждённая запись в SHA256SUMS.txt')
    for name in ('.agents/PROJECT.md', '.agents/verification.json', '.agents/rules/README.md',
                 '.agents/tools/verify.py', '.agents/tools/adr.py', '.agents/tools/workplan.py'):
        if Path(name) not in files:
            raise ValueError(f'В поставке отсутствует {name}')
    return files


def install(target, dry_run=False, *, no_adr=False):
    files = payload()
    if no_adr:
        del files[ADR]
    requested = Path.cwd() / target
    if not requested.is_absolute():
        raise ValueError(f'Укажите полный путь {requested}')
    target = Path(requested.anchor)
    for name in requested.parts[1:]:
        if name == '..' and not target.is_dir():
            raise ValueError(f'Нет каталога перед ..: {target}')
        target = target.parent if name == '..' else target / name
        info = inspect_path(target)
        if info and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Нужен каталог проекта {target}')
    docs = target / 'docs'
    if not no_adr:
        info = inspect_path(docs)
        if info and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Проверьте каталог {docs}')
    conflicts = [target / 'AGENTS.md', target / '.agents']
    if not no_adr:
        conflicts.extend([docs, docs / 'adr'])
    for path in conflicts:
        if path.parent.exists():
            for item in path.parent.iterdir():
                if item.name.casefold() == path.name.casefold() and not (path == docs and item.name == 'docs'):
                    raise FileExistsError(f'{item} уже существует. Объедините правила вручную.')
    if dry_run:
        return len(files)

    # Удаляем при ошибке только созданные нами объекты, каталоги — только пустые.
    created = []
    pending = None
    shared = {target, docs, *target.parents}
    directories = {d for path in files for d in (target / path).parents}
    try:
        for directory in sorted(directories, key=lambda p: len(p.parts)):
            if directory in shared and inspect_path(directory):
                continue
            directory.mkdir()
            created.append((directory, directory.lstat()))
        for path, data in files.items():
            dest = target / path
            with dest.open('xb') as stream:
                created.append((dest, os.fstat(stream.fileno())))
                pending = dest
                if stream.write(data) != len(data):
                    raise OSError(f'Неполная запись {dest}')
            pending = None
    except BaseException:
        for path, original in reversed(created):
            try:
                if not os.path.samestat(original, path.lstat()):
                    raise OSError(f'Заменён объект {path}')
                if stat.S_ISDIR(original.st_mode):
                    path.rmdir()
                else:
                    data = files[path.relative_to(target)]
                    current = read_file(path, len(data))
                    if current != data and not (path == pending and data.startswith(current)):
                        raise OSError(f'Изменён файл {path}')
                    path.unlink()
            except (OSError, ValueError) as exc:
                print(f'Проверьте остатки установки: {exc}', file=sys.stderr)
        raise
    return len(files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    parser.add_argument('--dry-run', action='store_true', help='проверить поставку и конфликты без записи')
    parser.add_argument('--no-adr', action='store_true', help='не создавать docs/adr при наличии своего реестра')
    args = parser.parse_args()
    try:
        count = install(args.target, args.dry_run, no_adr=args.no_adr)
    except (OSError, ValueError, RuntimeError) as exc:
        print('BLOCKED:', exc, file=sys.stderr)
        return 2
    print('Проверено' if args.dry_run else 'Скопировано', count, 'файлов.', args.target)
    if not args.dry_run:
        print('Инструкции проекта — AGENTS.md. Профиль — .agents/PROJECT.md.')
        print('Первичная настройка и проверка — INSTALL.md в исходной поставке (не копируется).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
