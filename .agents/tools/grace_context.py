#!/usr/bin/env python3
"""Parse GRACE module headers and manage generated per-directory context."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import tempfile
import xml.etree.ElementTree as ET

from kit_common import Finding, identifier, nonempty, require, text_path, tracked_paths

HEADER_BYTES = 16 * 1024
MAX_HEADER_ITEMS = 256
MAX_HEADER_TEXT = 2048
RESERVED_IDS = frozenset({'acceptance', 'accepted'})
CONTEXT_BEGIN = '<!-- GRACE-CONTEXT:BEGIN -->'
CONTEXT_END = '<!-- GRACE-CONTEXT:END -->'
MAX_CONTEXT_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Module:
    id: str
    path: str
    purpose: str
    keywords: tuple[str, ...]
    requirements: tuple[str, ...]
    traps: tuple[str, ...]


def parse_module_header(path, relative_path):
    path = Path(path)
    try:
        info = path.lstat()
    except OSError as exc:
        raise ValueError(f'{relative_path}: cannot inspect source file: {exc}') from exc
    require(not path.is_symlink() and stat.S_ISREG(info.st_mode),
            f'{relative_path}: expected a regular source file')
    try:
        with path.open('rb') as stream:
            raw = stream.read(HEADER_BYTES)
    except OSError as exc:
        raise ValueError(f'{relative_path}: cannot read source file: {exc}') from exc
    start = raw.find(b'<grace-module')
    if start < 0:
        return None
    if raw.count(b'<grace-module') != 1:
        raise ValueError(f'{relative_path}: multiple grace-module headers')
    end = raw.find(b'</grace-module>', start)
    if end < 0:
        raise ValueError(f'{relative_path}: incomplete grace-module header')
    segment = raw[start:end + len(b'</grace-module>')]
    try:
        text = segment.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ValueError(f'{relative_path}: header is not valid UTF-8') from exc
    upper = text.upper()
    if '<!DOCTYPE' in upper or '<!ENTITY' in upper:
        raise ValueError(f'{relative_path}: XML declarations are not allowed in module headers')
    parts = []
    for line in text.splitlines():
        stripped = line.strip().replace('<!--', '').replace('-->', '')
        first = 0
        while True:
            first = stripped.find('<', first)
            if first < 0:
                break
            if first + 1 < len(stripped) and stripped[first + 1] in '!?':
                first += 2
                continue
            break
        if first < 0:
            if stripped and stripped not in ('*', '*/', '//', '#', '--'):
                raise ValueError(f'{relative_path}: unexpected text in module header')
            continue
        last = stripped.rfind('>')
        if last < first:
            raise ValueError(f'{relative_path}: malformed module header line')
        tail = stripped[last + 1:].strip()
        if tail and tail != '*/':
            raise ValueError(f'{relative_path}: unexpected text after module header tag')
        parts.append(stripped[first:last + 1])
    try:
        root = ET.fromstring(''.join(parts))
    except ET.ParseError as exc:
        raise ValueError(f'{relative_path}: invalid module header XML: {exc}') from exc
    require(root.tag == 'grace-module' and set(root.attrib) == {'id', 'purpose'},
            f'{relative_path}: grace-module requires only id and purpose attributes')
    require(not (root.text or '').strip() and not (root.tail or '').strip(),
            f'{relative_path}: unexpected text outside module header elements')
    module_id = root.attrib['id']
    purpose = root.attrib['purpose'].strip()
    require(identifier(module_id) and module_id.lower() not in RESERVED_IDS and
            nonempty(purpose) and len(purpose) <= MAX_HEADER_TEXT,
            f'{relative_path}: invalid module id or purpose')
    keywords, requirements, traps = [], [], []
    for child in root:
        require(len(list(child)) == 0, f'{relative_path}: nested XML in module headers is not allowed')
        require(not (child.tail or '').strip(), f'{relative_path}: unexpected text after header element')
        if child.tag == 'keyword':
            require(not child.attrib, f'{relative_path}: unexpected attributes on keyword')
            value = (child.text or '').strip()
            require(nonempty(value) and len(value) <= MAX_HEADER_TEXT,
                    f'{relative_path}: invalid keyword')
            keywords.append(value)
        elif child.tag == 'requirement':
            require(set(child.attrib) == {'ref'} and not (child.text or '').strip(),
                    f'{relative_path}: requirement requires only ref')
            ref = child.attrib['ref']
            require(identifier(ref) and ref.lower() not in RESERVED_IDS,
                    f'{relative_path}: invalid requirement ref')
            requirements.append(ref)
        elif child.tag == 'trap':
            require(not child.attrib, f'{relative_path}: unexpected attributes on trap')
            value = (child.text or '').strip()
            require(nonempty(value) and len(value) <= MAX_HEADER_TEXT,
                    f'{relative_path}: invalid trap')
            traps.append(value)
        else:
            raise ValueError(f'{relative_path}: unknown module header element {child.tag}')
    require(keywords and requirements,
            f'{relative_path}: module header requires keyword and requirement elements')
    require(len(keywords) <= MAX_HEADER_ITEMS and len(requirements) <= MAX_HEADER_ITEMS and
            len(traps) <= MAX_HEADER_ITEMS,
            f'{relative_path}: too many module header elements')
    for values, label in ((keywords, 'keyword'), (requirements, 'requirement'), (traps, 'trap')):
        require(len(set(values)) == len(values), f'{relative_path}: duplicate {label}')
    return Module(module_id, relative_path, purpose, tuple(keywords), tuple(requirements), tuple(traps))


def _module_directory(path):
    return path.rsplit('/', 1)[0] if '/' in path else '.'


def group_module_directories(modules):
    groups = {}
    for module in sorted(modules.values(), key=lambda value: (value.path, value.id)):
        groups.setdefault(_module_directory(module.path), []).append(module)
    return {directory: groups[directory] for directory in sorted(groups)}


def _inline(value):
    text = ' '.join(str(value).split()).replace('\\', '\\\\')
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    for char in ('`', '*', '[', ']', '~'):
        text = text.replace(char, '\\' + char)
    return re.sub(r'(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])', r'\\_', text)


def _code(value):
    text = ' '.join(str(value).split())
    text = text.replace(CONTEXT_BEGIN, '&lt;!-- GRACE-CONTEXT:BEGIN --&gt;')
    text = text.replace(CONTEXT_END, '&lt;!-- GRACE-CONTEXT:END --&gt;')
    fence = '`'
    while fence in text:
        fence += '`'
    pad = ' ' if text.startswith('`') or text.endswith('`') else ''
    return f'{fence}{pad}{text}{pad}{fence}'


def render_context_block(directory, modules, graph):
    lines = [
        CONTEXT_BEGIN,
        f'# GRACE context: {_inline(directory)}',
        '',
        'Generated from module headers and the trusted GRACE model.',
        'Do not edit this block; update headers/resources and run grace context --write.',
        '',
    ]
    requirements = graph.get('requirements', {}) if isinstance(graph, dict) else {}
    for module in sorted(modules, key=lambda value: value.id):
        lines.extend([
            f'## Module {_code(module.id)} ({_code(module.path)})',
            f'Purpose: {_inline(module.purpose)}',
            'Keywords: ' + ', '.join(_code(keyword) for keyword in module.keywords),
            'Requirements:',
        ])
        for rid in sorted(module.requirements):
            requirement = requirements.get(rid)
            if not isinstance(requirement, dict):
                lines.append(f'- {_code(rid)} (unresolved)')
                continue
            lines.append(f"- {_code(rid)} **{_inline(requirement.get('title', ''))}** "
                         f"({_inline(requirement.get('priority', ''))}): "
                         f"{_inline(requirement.get('statement', ''))}")
            source = requirement.get('source', {})
            details = [f"Source: {_inline(source.get('path', ''))}"]
            if source.get('anchor'):
                details.append(_inline(source['anchor']))
            if requirement.get('checks'):
                details.append('Checks: ' + ', '.join(
                    _code(value) for value in requirement['checks']))
            if requirement.get('scenarios'):
                details.append('Scenarios: ' + ', '.join(
                    _code(value) for value in requirement['scenarios']))
            if requirement.get('contracts'):
                details.append('Contracts: ' + ', '.join(
                    _code(value) for value in requirement['contracts']))
            lines.append('  ' + '; '.join(details))
        if module.traps:
            lines.append('Traps:')
            lines.extend(f'- {_inline(trap)}' for trap in module.traps)
        lines.append('')
    lines.append(CONTEXT_END)
    return '\n'.join(lines)


def _marker_counts(text):
    return text.count(CONTEXT_BEGIN), text.count(CONTEXT_END)


def _extract_block(text):
    begins, ends = _marker_counts(text)
    if begins == 0 and ends == 0:
        return None
    if begins != 1 or ends != 1:
        raise ValueError('Malformed GRACE context block')
    start = text.index(CONTEXT_BEGIN)
    end = text.index(CONTEXT_END)
    if start > end:
        raise ValueError('Malformed GRACE context block')
    return text[start:end + len(CONTEXT_END)]


def merge_context(existing, block):
    require(block.startswith(CONTEXT_BEGIN) and block.endswith(CONTEXT_END) and
            _marker_counts(block) == (1, 1), 'Invalid GRACE context block')
    if existing is None or existing == '':
        return block + '\n'
    begins, ends = _marker_counts(existing)
    if begins == 0 and ends == 0:
        prefix = existing
        if not prefix.endswith('\n'):
            prefix += '\n'
        if not prefix.endswith('\n\n'):
            prefix += '\n'
        return prefix + block + '\n'
    require(begins == 1 and ends == 1, 'Malformed GRACE context block')
    start = existing.index(CONTEXT_BEGIN)
    end = existing.index(CONTEXT_END)
    require(start < end, 'Malformed GRACE context block')
    return existing[:start] + block + existing[end + len(CONTEXT_END):]


def _read_context(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if path.is_symlink() or not stat.S_ISREG(info.st_mode):
        raise ValueError(f'Expected a regular context file: {path}')
    if info.st_size > MAX_CONTEXT_BYTES:
        raise ValueError(f'Context file exceeds size limit: {path}')
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError(f'Cannot read context file {path}: {exc}') from exc
    if len(raw) > MAX_CONTEXT_BYTES:
        raise ValueError(f'Context file exceeds size limit: {path}')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ValueError(f'Cannot read context file {path}: {exc}') from exc


def _within_root(root, path, relative):
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError:
        return
    if not resolved.is_relative_to(root):
        raise ValueError(f'Context path escapes repository: {relative}')


def validate_context(root, filename, rigor, modules, graph):
    root = Path(root)
    root_resolved = root.resolve()
    tracked = set(tracked_paths(root))
    findings = []
    groups = group_module_directories(modules)
    blocks = {}
    for directory, directory_modules in groups.items():
        block = render_context_block(directory, directory_modules, graph)
        blocks[directory] = block
        relative = filename if directory == '.' else f'{directory}/{filename}'
        path = root / text_path(relative)
        if relative not in tracked:
            if rigor in ('standard', 'strict'):
                findings.append(Finding('GRACE_CONTEXT_MISSING',
                                        f'Generated context is not tracked: {relative}',
                                        {'directory': directory, 'path': relative}))
                continue
            try:
                _within_root(root_resolved, path, relative)
                existing = _read_context(path)
            except (OSError, ValueError) as exc:
                findings.append(Finding('GRACE_CONTEXT_STALE', str(exc),
                                        {'directory': directory, 'path': relative}))
                continue
            if existing is None:
                continue
            try:
                extracted = _extract_block(existing)
            except ValueError as exc:
                findings.append(Finding('GRACE_CONTEXT_STALE', str(exc),
                                        {'directory': directory, 'path': relative}))
                continue
            if extracted is not None:
                findings.append(Finding('GRACE_CONTEXT_MISSING',
                                        f'Generated context is not tracked: {relative}',
                                        {'directory': directory, 'path': relative}))
            continue
        try:
            _within_root(root_resolved, path, relative)
            existing = _read_context(path)
        except (OSError, ValueError) as exc:
            findings.append(Finding('GRACE_CONTEXT_STALE', str(exc),
                                    {'directory': directory, 'path': relative}))
            continue
        if existing is None:
            if rigor in ('standard', 'strict'):
                findings.append(Finding('GRACE_CONTEXT_MISSING',
                                        f'Generated context is missing: {relative}',
                                        {'directory': directory, 'path': relative}))
            continue
        try:
            extracted = _extract_block(existing)
        except ValueError as exc:
            findings.append(Finding('GRACE_CONTEXT_STALE', str(exc),
                                    {'directory': directory, 'path': relative}))
            continue
        if extracted is None:
            if rigor in ('standard', 'strict'):
                findings.append(Finding('GRACE_CONTEXT_MISSING',
                                        f'Generated context block is missing: {relative}',
                                        {'directory': directory, 'path': relative}))
            continue
        if extracted != block:
            findings.append(Finding('GRACE_CONTEXT_STALE',
                                    f'Generated context is stale: {relative}',
                                    {'directory': directory, 'path': relative}))
    for relative in sorted(tracked):
        if relative.rsplit('/', 1)[-1] != filename:
            continue
        directory = _module_directory(relative)
        if directory in groups:
            continue
        path = root / text_path(relative)
        try:
            _within_root(root_resolved, path, relative)
            existing = _read_context(path)
        except (OSError, ValueError) as exc:
            findings.append(Finding('GRACE_CONTEXT_STALE', str(exc),
                                    {'directory': directory, 'path': relative}))
            continue
        if existing is None:
            continue
        begins, ends = _marker_counts(existing)
        if begins or ends:
            findings.append(Finding('GRACE_CONTEXT_STALE',
                                    f'Generated context remains without modules: {relative}',
                                    {'directory': directory, 'path': relative}))
    return findings


def _default_mode():
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def _write_context_file(path, data, mode):
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix='.grace-context-', dir=str(path.parent))
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        tmp = None
    except OSError as exc:
        raise ValueError(f'Cannot write context file {path}: {exc}') from exc
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def write_context(root, filename, modules, graph):
    root = Path(root)
    changed = []
    resolved_root = root.resolve()
    module_paths = {module.path for module in modules.values()}
    for directory, directory_modules in group_module_directories(modules).items():
        relative = filename if directory == '.' else f'{directory}/{filename}'
        require(relative not in module_paths, f'Context file collides with module source: {relative}')
        parent = (root / text_path(directory)).resolve() if directory != '.' else resolved_root
        require(parent.is_dir() and parent.is_relative_to(resolved_root),
                f'Context directory escapes repository: {relative}')
        path = root / text_path(relative)
        block = render_context_block(directory, directory_modules, graph)
        existing = _read_context(path)
        merged = merge_context(existing, block)
        if existing == merged:
            continue
        data = merged.encode('utf-8')
        require(len(data) <= MAX_CONTEXT_BYTES, f'Context file exceeds size limit: {relative}')
        try:
            mode = stat.S_IMODE(path.lstat().st_mode) if path.exists() else _default_mode()
        except OSError:
            mode = _default_mode()
        _write_context_file(path, data, mode)
        changed.append(relative)
    return sorted(changed)
