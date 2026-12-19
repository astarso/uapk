#!/usr/bin/env python3
"""Parse GRACE module headers and manage generated per-directory context."""
from dataclasses import dataclass
from pathlib import Path
import stat
import xml.etree.ElementTree as ET

from kit_common import Finding, identifier, nonempty, require, text_path, tracked_paths

HEADER_BYTES = 16 * 1024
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
            continue
        last = stripped.rfind('>')
        if last < first:
            raise ValueError(f'{relative_path}: malformed module header line')
        parts.append(stripped[first:last + 1])
    try:
        root = ET.fromstring(''.join(parts))
    except ET.ParseError as exc:
        raise ValueError(f'{relative_path}: invalid module header XML: {exc}') from exc
    require(root.tag == 'grace-module' and set(root.attrib) == {'id', 'purpose'},
            f'{relative_path}: grace-module requires only id and purpose attributes')
    module_id = root.attrib['id']
    purpose = root.attrib['purpose'].strip()
    require(identifier(module_id) and nonempty(purpose), f'{relative_path}: invalid module id or purpose')
    keywords, requirements, traps = [], [], []
    for child in root:
        if child.tag == 'keyword':
            require(not child.attrib, f'{relative_path}: unexpected attributes on keyword')
            value = (child.text or '').strip()
            require(nonempty(value), f'{relative_path}: empty keyword')
            keywords.append(value)
        elif child.tag == 'requirement':
            require(set(child.attrib) == {'ref'} and not (child.text or '').strip(),
                    f'{relative_path}: requirement requires only ref')
            ref = child.attrib['ref']
            require(identifier(ref), f'{relative_path}: invalid requirement ref')
            requirements.append(ref)
        elif child.tag == 'trap':
            require(not child.attrib, f'{relative_path}: unexpected attributes on trap')
            value = (child.text or '').strip()
            require(nonempty(value), f'{relative_path}: empty trap')
            traps.append(value)
        else:
            raise ValueError(f'{relative_path}: unknown module header element {child.tag}')
    require(keywords and requirements,
            f'{relative_path}: module header requires keyword and requirement elements')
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
    return ' '.join(str(value).split()).replace('<!--', '&lt;!--').replace('-->', '--&gt;')


def render_context_block(directory, modules, graph):
    lines = [
        CONTEXT_BEGIN,
        f'# GRACE context: {directory}',
        '',
        'Generated from module headers and the trusted GRACE model.',
        'Do not edit this block; update headers/resources and run grace context --write.',
        '',
    ]
    requirements = graph.get('requirements', {}) if isinstance(graph, dict) else {}
    for module in sorted(modules, key=lambda value: value.id):
        lines.extend([
            f'## Module `{module.id}` (`{module.path}`)',
            f'Purpose: {_inline(module.purpose)}',
            'Keywords: ' + ', '.join(f'`{_inline(keyword)}`' for keyword in module.keywords),
            'Requirements:',
        ])
        for rid in sorted(module.requirements):
            requirement = requirements.get(rid)
            if not isinstance(requirement, dict):
                lines.append(f'- `{rid}` (unresolved)')
                continue
            lines.append(f"- `{rid}` **{_inline(requirement.get('title', ''))}** "
                         f"({_inline(requirement.get('priority', ''))}): "
                         f"{_inline(requirement.get('statement', ''))}")
            source = requirement.get('source', {})
            details = [f"Source: {_inline(source.get('path', ''))}"]
            if source.get('anchor'):
                details.append(_inline(source['anchor']))
            if requirement.get('checks'):
                details.append('Checks: ' + ', '.join(f'`{value}`' for value in requirement['checks']))
            if requirement.get('scenarios'):
                details.append('Scenarios: ' + ', '.join(f'`{value}`' for value in requirement['scenarios']))
            if requirement.get('contracts'):
                details.append('Contracts: ' + ', '.join(f'`{value}`' for value in requirement['contracts']))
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
        return path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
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
    findings = []
    groups = group_module_directories(modules)
    blocks = {}
    for directory, directory_modules in groups.items():
        block = render_context_block(directory, directory_modules, graph)
        blocks[directory] = block
        relative = filename if directory == '.' else f'{directory}/{filename}'
        path = root / text_path(relative)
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
    for relative in tracked_paths(root):
        if relative.rsplit('/', 1)[-1] != filename:
            continue
        directory = _module_directory(relative)
        if directory in groups:
            continue
        path = root / text_path(relative)
        try:
            _within_root(root_resolved, path, relative)
            existing = _read_context(path)
        except (OSError, ValueError):
            continue
        if existing is None:
            continue
        begins, ends = _marker_counts(existing)
        if begins or ends:
            findings.append(Finding('GRACE_CONTEXT_STALE',
                                    f'Generated context remains without modules: {relative}',
                                    {'directory': directory, 'path': relative}))
    return findings


def write_context(root, filename, modules, graph):
    root = Path(root)
    changed = []
    resolved_root = root.resolve()
    for directory, directory_modules in group_module_directories(modules).items():
        relative = filename if directory == '.' else f'{directory}/{filename}'
        parent = (root / text_path(directory)).resolve() if directory != '.' else resolved_root
        require(parent.is_dir() and parent.is_relative_to(resolved_root),
                f'Context directory escapes repository: {relative}')
        path = root / text_path(relative)
        block = render_context_block(directory, directory_modules, graph)
        existing = _read_context(path)
        merged = merge_context(existing, block)
        if existing == merged:
            continue
        try:
            with path.open('w', encoding='utf-8', newline='\n') as stream:
                stream.write(merged)
        except OSError as exc:
            raise ValueError(f'Cannot write context file {path}: {exc}') from exc
        changed.append(relative)
    return sorted(changed)
