#!/usr/bin/env python3
"""Parse GRACE module headers and manage generated per-directory context."""
from dataclasses import dataclass
from pathlib import Path
import stat
import xml.etree.ElementTree as ET

from kit_common import identifier, nonempty, require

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
        stripped = line.strip()
        if '<' not in stripped:
            continue
        first, last = stripped.find('<'), stripped.rfind('>')
        if first < 0 or last < first:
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
