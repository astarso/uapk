#!/usr/bin/env python3
"""Load and lint the optional trusted GRACE model beside a verification policy."""
from dataclasses import dataclass
from pathlib import Path
import re
import stat

from kit_common import (DEVICE, Finding, MAX_JSON, RUNTIME_MODULES, identifier, keys,
                        literal_path, load, nonempty, require, runner_digest, sha256_bytes,
                        sha256_json, text_path, tracked_paths)
import grace_context
import grace_logs

GRACE_CONFIG_VERSION = 1
RIGOR_PROFILES = ('light', 'standard', 'strict')
RESERVED_IDS = frozenset({'acceptance', 'accepted'})
EXTENSION = re.compile(r'\.[A-Za-z0-9][A-Za-z0-9_.-]{0,15}\Z')


def _grace_id(value):
    return identifier(value) and value.lower() not in RESERVED_IDS


@dataclass(frozen=True)
class GraceConfig:
    rigor: str
    source_roots: tuple[str, ...]
    source_extensions: tuple[str, ...]
    context_filename: str
    requirements_path: str
    contracts_path: str
    log_schema_path: str
    scenarios_path: str


@dataclass(frozen=True)
class Requirement:
    id: str
    title: str
    statement: str
    priority: str
    source_kind: str
    source_path: str
    source_anchor: str | None


@dataclass(frozen=True)
class Contract:
    id: str
    requirement: str
    description: str
    assertions: tuple[dict[str, object], ...]


@dataclass(frozen=True)
class Scenario:
    id: str
    requirement: str
    check: str
    contracts: tuple[str, ...]


@dataclass(frozen=True)
class GraceModel:
    policy_path: Path
    grace_dir: Path
    config: GraceConfig
    requirements: dict[str, Requirement]
    contracts: dict[str, Contract]
    scenarios: dict[str, Scenario]
    log_schema: grace_logs.LogSchema
    files: dict[str, str]
    trusted_sha256: str


def is_grace_enabled(policy_path):
    grace_dir = Path(policy_path).parent / 'grace'
    return grace_dir.exists() or grace_dir.is_symlink()


def _load_trusted_json(grace_dir, relative, label):
    require(literal_path(relative), f'{label}: invalid trusted path')
    path = grace_dir / text_path(relative)
    resolved_dir = grace_dir.resolve()
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f'{label}: missing trusted file {relative}') from exc
    require(resolved.is_relative_to(resolved_dir), f'{label}: trusted file escapes grace directory')
    try:
        return load(path)
    except (OSError, ValueError) as exc:
        raise ValueError(f'{label}: {exc}') from exc


def _parse_config(data):
    keys(data, 'version rigor source_roots source_extensions requirements contracts log_schema scenarios',
         'Grace config', optional='context')
    require(type(data['version']) is int and data['version'] == GRACE_CONFIG_VERSION,
            'Invalid GRACE config version')
    require(data['rigor'] in RIGOR_PROFILES, 'Invalid GRACE rigor profile')
    roots = data['source_roots']
    require(isinstance(roots, list) and 0 < len(roots) <= 128, 'source_roots must be a nonempty list')
    require(all(isinstance(value, str) and (value == '.' or literal_path(value)) for value in roots),
            'Invalid source_roots entry')
    require(len(set(roots)) == len(roots), 'Duplicate source_roots entry')
    extensions = data['source_extensions']
    require(isinstance(extensions, list) and 0 < len(extensions) <= 64,
            'source_extensions must be a nonempty list')
    require(all(isinstance(value, str) and EXTENSION.fullmatch(value) for value in extensions),
            'Invalid source_extensions entry')
    require(len(set(extensions)) == len(extensions), 'Duplicate source_extensions entry')
    context = data.get('context')
    if context is None:
        filename = 'AGENTS.md'
    else:
        keys(context, 'filename', 'Grace context')
        filename = context['filename']
        require(isinstance(filename, str) and literal_path(filename) and '/' not in filename and
                filename.lower().endswith('.md') and not DEVICE.match(filename),
                'Invalid context filename')
    refs = {}
    for field in ('requirements', 'contracts', 'log_schema', 'scenarios'):
        value = data[field]
        require(isinstance(value, str) and literal_path(value), f'Invalid {field} path')
        refs[field] = value
    return GraceConfig(data['rigor'], tuple(roots), tuple(extensions), filename,
                       refs['requirements'], refs['contracts'], refs['log_schema'], refs['scenarios'])


def _parse_requirements(data):
    keys(data, 'version requirements', 'Requirements')
    require(type(data['version']) is int and data['version'] == 1, 'Invalid requirements version')
    raw = data['requirements']
    require(isinstance(raw, list) and len(raw) <= 2048, 'requirements must be a list')
    result = {}
    for item in raw:
        keys(item, 'id title statement priority source', 'Requirement')
        rid = item['id']
        require(_grace_id(rid) and rid not in result, 'Invalid or duplicate requirement ID')
        require(nonempty(item['title']) and nonempty(item['statement']),
                f'{rid}: title and statement are required')
        require(item['priority'] in ('must', 'should', 'may'), f'{rid}: invalid priority')
        source = item['source']
        keys(source, 'kind path', f'{rid} source', optional='anchor')
        require(source['kind'] in ('prototype', 'document'), f'{rid}: invalid source kind')
        require(isinstance(source['path'], str) and literal_path(source['path']), f'{rid}: invalid source path')
        anchor = source.get('anchor')
        if anchor is not None:
            require(nonempty(anchor) and anchor.strip() != '#', f'{rid}: invalid source anchor')
        result[rid] = Requirement(rid, item['title'].strip(), item['statement'].strip(), item['priority'],
                                  source['kind'], source['path'], anchor)
    return result


def _parse_contracts(data):
    keys(data, 'version contracts', 'Contracts')
    require(type(data['version']) is int and data['version'] == 1, 'Invalid contracts version')
    raw = data['contracts']
    require(isinstance(raw, list) and len(raw) <= 2048, 'contracts must be a list')
    result = {}
    for item in raw:
        keys(item, 'id requirement description assertions', 'Contract')
        cid = item['id']
        require(_grace_id(cid) and cid not in result, 'Invalid or duplicate contract ID')
        require(_grace_id(item['requirement']), f'{cid}: invalid requirement ID')
        require(nonempty(item['description']), f'{cid}: description is required')
        assertions = item['assertions']
        require(isinstance(assertions, list) and 0 < len(assertions) <= grace_logs.MAX_ASSERTIONS,
                f'{cid}: assertions must be a nonempty list')
        checked = tuple(grace_logs.validate_assertion(assertion, f'Contract {cid}.assertions[{index}]')
                        for index, assertion in enumerate(assertions))
        result[cid] = Contract(cid, item['requirement'], item['description'].strip(), checked)
    return result


def _parse_scenarios(data):
    keys(data, 'version scenarios', 'Scenarios')
    require(type(data['version']) is int and data['version'] == 1, 'Invalid scenarios version')
    raw = data['scenarios']
    require(isinstance(raw, list) and len(raw) <= 4096, 'scenarios must be a list')
    result = {}
    for item in raw:
        keys(item, 'id requirement check contracts', 'Scenario')
        sid = item['id']
        require(_grace_id(sid) and sid not in result, 'Invalid or duplicate scenario ID')
        require(_grace_id(item['requirement']), f'{sid}: invalid requirement ID')
        require(identifier(item['check']), f'{sid}: invalid check ID')
        contracts = item['contracts']
        require(isinstance(contracts, list) and 0 < len(contracts) <= 256 and
                all(identifier(value) for value in contracts) and len(set(contracts)) == len(contracts),
                f'{sid}: invalid contracts list')
        result[sid] = Scenario(sid, item['requirement'], item['check'], tuple(contracts))
    return result


def load_trusted_model(policy_path):
    policy_path = Path(policy_path)
    grace_dir = policy_path.parent / 'grace'
    if not (grace_dir.exists() or grace_dir.is_symlink()):
        return None
    try:
        require(not grace_dir.is_symlink() and grace_dir.is_dir(),
                'grace must be a regular directory')
        raw_config, config_hash = _load_trusted_json(grace_dir, 'config.json', 'Grace config')
        config = _parse_config(raw_config)
        references = (config.requirements_path, config.contracts_path,
                      config.log_schema_path, config.scenarios_path)
        require('config.json' not in references and len(set(references)) == len(references),
                'Trusted GRACE file paths must be distinct')
        raw_requirements, requirements_hash = _load_trusted_json(
            grace_dir, config.requirements_path, 'Trusted requirements')
        raw_contracts, contracts_hash = _load_trusted_json(
            grace_dir, config.contracts_path, 'Trusted contracts')
        raw_schema, schema_hash = _load_trusted_json(
            grace_dir, config.log_schema_path, 'Trusted log schema')
        raw_scenarios, scenarios_hash = _load_trusted_json(
            grace_dir, config.scenarios_path, 'Trusted scenarios')
        requirements = _parse_requirements(raw_requirements)
        contracts = _parse_contracts(raw_contracts)
        scenarios = _parse_scenarios(raw_scenarios)
        log_schema = grace_logs.validate_log_schema(raw_schema)
        files = {
            'config.json': config_hash,
            config.requirements_path: requirements_hash,
            config.contracts_path: contracts_hash,
            config.log_schema_path: schema_hash,
            config.scenarios_path: scenarios_hash,
        }
        trusted_sha256 = sha256_json(files)
        return GraceModel(policy_path.resolve(), grace_dir.resolve(), config,
                          requirements, contracts, scenarios, log_schema,
                          files, trusted_sha256)
    except (OSError, TypeError, ValueError) as exc:
        if str(exc).startswith('GRACE_CONFIG_INVALID:'):
            raise
        raise ValueError(f'GRACE_CONFIG_INVALID: {exc}') from exc


def effective_runner_digest(tools_dir, policy_path, model=None, modules=RUNTIME_MODULES):
    base = runner_digest(tools_dir, modules)
    if model is None:
        if not is_grace_enabled(policy_path):
            return base
        model = load_trusted_model(policy_path)
    if model is None:
        return base
    return sha256_bytes(f'{base}\n{model.trusted_sha256}\n'.encode('ascii'))


def validate_trusted_links(model, policy):
    findings = []
    policy_checks = {item['id']: item for item in policy['checks']}
    policy_requirements = {item['id']: item for item in policy['requirements']}
    for cid, contract in sorted(model.contracts.items()):
        if contract.requirement not in model.requirements:
            findings.append(Finding('GRACE_GRAPH_INVALID',
                                    f'Contract {cid} references unknown requirement {contract.requirement}',
                                    {'contract': cid, 'requirement': contract.requirement}))
        for assertion in contract.assertions:
            events = ([assertion['event']] if assertion['assert'] != 'sequence'
                      else [step['event'] for step in assertion['steps']])
            for event in events:
                if event not in model.log_schema.events:
                    findings.append(Finding('GRACE_GRAPH_INVALID',
                                            f'Contract {cid} references unknown log event {event}',
                                            {'contract': cid, 'event': event}))
    for sid, scenario in sorted(model.scenarios.items()):
        if scenario.requirement not in model.requirements:
            findings.append(Finding('GRACE_GRAPH_INVALID',
                                    f'Scenario {sid} references unknown requirement {scenario.requirement}',
                                    {'scenario': sid, 'requirement': scenario.requirement}))
        for cid in scenario.contracts:
            contract = model.contracts.get(cid)
            if contract is None:
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Scenario {sid} references unknown contract {cid}',
                                        {'scenario': sid, 'contract': cid}))
            elif contract.requirement != scenario.requirement:
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Scenario {sid} contract {cid} belongs to another requirement',
                                        {'scenario': sid, 'contract': cid,
                                         'requirement': scenario.requirement}))
        check = policy_checks.get(scenario.check)
        if check is None:
            findings.append(Finding('GRACE_GRAPH_INVALID',
                                    f'Scenario {sid} references unknown check {scenario.check}',
                                    {'scenario': sid, 'check': scenario.check}))
        else:
            if scenario.requirement not in check['requirements']:
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Scenario {sid} check {scenario.check} does not link requirement '
                                        f'{scenario.requirement}',
                                        {'scenario': sid, 'check': scenario.check,
                                         'requirement': scenario.requirement}))
            if model.config.rigor in ('standard', 'strict') and check['tier'] != 'full':
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Scenario {sid} check {scenario.check} must be full tier',
                                        {'scenario': sid, 'check': scenario.check}))
    if model.config.rigor in ('standard', 'strict'):
        for pid in sorted(policy_requirements):
            if pid not in model.requirements:
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Policy requirement {pid} is missing from the GRACE registry',
                                        {'requirement': pid}))
        for rid in sorted(model.requirements):
            if rid not in policy_requirements:
                findings.append(Finding('GRACE_REQUIREMENT_UNLINKED',
                                        f'Requirement {rid} is not declared in the policy',
                                        {'requirement': rid}))
        referenced = {cid for scenario in model.scenarios.values() for cid in scenario.contracts}
        for cid in sorted(model.contracts):
            if cid not in referenced:
                findings.append(Finding('GRACE_REQUIREMENT_UNLINKED',
                                        f'Contract {cid} is not referenced by any scenario',
                                        {'contract': cid}))
    return findings


def _slugify_heading(value):
    value = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', value)
    value = value.replace('`', '').strip().lower()
    value = re.sub(r'[^\w\s-]', '', value)
    return re.sub(r'\s+', '-', value)


def _anchor_exists(text, anchor):
    if anchor.startswith('#'):
        target = anchor[1:]
        for line in text.splitlines():
            match = re.match(r'^#{1,6}\s+(.*)$', line.strip())
            if match and _slugify_heading(match.group(1)) == target:
                return True
        pattern = r'''(?:^|\s)(?:id|name)\s*=\s*["']''' + re.escape(target) + r'''["']'''
        return re.search(pattern, text, re.I) is not None
    return anchor in text


def _check_sources(root, model, tracked):
    findings = []
    tracked_set = set(tracked)
    root = Path(root).resolve()
    for rid, requirement in sorted(model.requirements.items()):
        if model.config.rigor == 'strict' and requirement.source_kind != 'prototype':
            findings.append(Finding('GRACE_PROTOTYPE_MISSING',
                                    f'Requirement {rid} requires a prototype source in strict profile',
                                    {'requirement': rid, 'source_kind': requirement.source_kind}))
            continue
        path_rel = requirement.source_path
        if path_rel not in tracked_set:
            findings.append(Finding('GRACE_PROTOTYPE_MISSING',
                                    f'Requirement {rid} source is not tracked: {path_rel}',
                                    {'requirement': rid, 'path': path_rel}))
            continue
        path = root / text_path(path_rel)
        try:
            resolved = path.resolve(strict=True)
            require(resolved.is_relative_to(root), 'source path escapes repository')
            info = path.lstat()
            require(not path.is_symlink() and stat.S_ISREG(info.st_mode),
                    'source is not a regular file')
            require(info.st_size <= MAX_JSON, 'source exceeds 4 MiB')
            text = path.read_text(encoding='utf-8')
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            findings.append(Finding('GRACE_PROTOTYPE_MISSING',
                                    f'Requirement {rid} source cannot be read: {exc}',
                                    {'requirement': rid, 'path': path_rel}))
            continue
        anchor = requirement.source_anchor
        if anchor is not None and not _anchor_exists(text, anchor):
            findings.append(Finding('GRACE_PROTOTYPE_MISSING',
                                    f'Requirement {rid} source anchor is unresolved: {anchor}',
                                    {'requirement': rid, 'path': path_rel, 'anchor': anchor}))
    return findings


def _check_coverage(model, policy, graph):
    if model.config.rigor not in ('standard', 'strict'):
        return []
    policy_requirements = {item['id']: item for item in policy['requirements']}
    findings = []
    for rid in sorted(model.requirements):
        entry = graph['requirements'].get(rid, {})
        if not entry.get('modules'):
            findings.append(Finding('GRACE_REQUIREMENT_UNLINKED',
                                    f'Requirement {rid} has no linked module',
                                    {'requirement': rid, 'link': 'module'}))
        policy_item = policy_requirements.get(rid)
        if policy_item is None or policy_item['method'] != 'machine':
            continue
        for link, label in (('checks', 'check'), ('scenarios', 'scenario'), ('contracts', 'contract')):
            if not entry.get(link):
                findings.append(Finding('GRACE_REQUIREMENT_UNLINKED',
                                        f'Requirement {rid} has no linked {label}',
                                        {'requirement': rid, 'link': label}))
    return findings


def _source_matches(path, config):
    name = path.rsplit('/', 1)[-1]
    if not any(name.endswith(extension) and len(name) > len(extension)
               for extension in config.source_extensions):
        return False
    return any(root == '.' or path == root or path.startswith(root + '/')
               for root in config.source_roots)


def scan_modules(root, model, tracked=None):
    root = Path(root).resolve()
    paths = tracked_paths(root) if tracked is None else list(tracked)
    modules = {}
    findings = []
    for relative in sorted(path for path in paths if _source_matches(path, model.config)):
        path = root / text_path(relative)
        try:
            resolved = path.resolve(strict=True)
            require(resolved.is_relative_to(root), 'source path escapes repository')
            module = grace_context.parse_module_header(path, relative)
        except (OSError, ValueError, RuntimeError) as exc:
            findings.append(Finding('GRACE_GRAPH_INVALID', str(exc), {'path': relative}))
            continue
        if module is None:
            if Path(relative).name == model.config.context_filename:
                continue
            if model.config.rigor == 'strict':
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'{relative}: missing grace-module header',
                                        {'path': relative}))
            continue
        if module.id in modules:
            findings.append(Finding('GRACE_GRAPH_INVALID',
                                    f'Duplicate module ID {module.id}',
                                    {'module': module.id, 'path': relative}))
            continue
        for requirement in module.requirements:
            if requirement not in model.requirements:
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Module {module.id} references unknown requirement {requirement}',
                                        {'module': module.id, 'path': relative,
                                         'requirement': requirement}))
        modules[module.id] = module
    return modules, findings


def build_graph(model, policy, modules):
    policy_requirements = {item['id']: item for item in policy['requirements']}
    checks = policy['checks']
    requirements = {}
    for rid, requirement in sorted(model.requirements.items()):
        linked_modules = sorted(mid for mid, module in modules.items()
                                if rid in module.requirements)
        linked_checks = sorted(check['id'] for check in checks
                               if rid in check['requirements'])
        linked_scenarios = sorted(sid for sid, scenario in model.scenarios.items()
                                  if scenario.requirement == rid)
        linked_contracts = sorted(cid for cid, contract in model.contracts.items()
                                  if contract.requirement == rid)
        policy_item = policy_requirements.get(rid)
        requirements[rid] = {
            'title': requirement.title,
            'statement': requirement.statement,
            'priority': requirement.priority,
            'method': policy_item['method'] if policy_item is not None else None,
            'source': {'kind': requirement.source_kind, 'path': requirement.source_path,
                       'anchor': requirement.source_anchor},
            'modules': linked_modules,
            'checks': linked_checks,
            'scenarios': linked_scenarios,
            'contracts': linked_contracts,
        }
    module_graph = {}
    for mid, module in sorted(modules.items()):
        module_graph[mid] = {
            'path': module.path,
            'purpose': module.purpose,
            'keywords': list(module.keywords),
            'requirements': list(module.requirements),
            'traps': list(module.traps),
        }
    scenario_graph = {sid: {'requirement': scenario.requirement, 'check': scenario.check,
                            'contracts': list(scenario.contracts)}
                      for sid, scenario in sorted(model.scenarios.items())}
    contract_graph = {cid: {'requirement': contract.requirement,
                            'description': contract.description,
                            'assertion_count': len(contract.assertions)}
                      for cid, contract in sorted(model.contracts.items())}
    return {
        'version': 1,
        'rigor': model.config.rigor,
        'requirements': requirements,
        'modules': module_graph,
        'scenarios': scenario_graph,
        'contracts': contract_graph,
    }


def check_static(root, policy, model):
    root = Path(root)
    tracked = tracked_paths(root)
    modules, findings = scan_modules(root, model, tracked)
    findings.extend(validate_trusted_links(model, policy))
    graph = build_graph(model, policy, modules)
    findings.extend(_check_sources(root, model, tracked))
    findings.extend(_check_coverage(model, policy, graph))
    findings.extend(grace_context.validate_context(root, model.config.context_filename,
                                                   model.config.rigor, modules, graph))
    return findings, modules, graph


def build_trace(model, policy, modules, graph, target, *, report=None, evidence=None,
                report_sha256=None, evidence_sha256=None):
    records = evidence.get('records', []) if isinstance(evidence, dict) else []
    if not isinstance(records, list):
        records = []
    requirements = {}
    for rid, entry in sorted(graph.get('requirements', {}).items()):
        linked = []
        for record in records:
            if not isinstance(record, dict) or record.get('requirement') != rid:
                continue
            observation = record.get('observation') if isinstance(record.get('observation'), dict) else {}
            linked.append({
                'check': record.get('check'),
                'evidence_kind': record.get('evidence_kind'),
                'status': record.get('status'),
                'exit_code': record.get('exit_code'),
                'log': observation.get('log'),
                'log_sha256': observation.get('log_sha256'),
            })
        requirements[rid] = {**entry, 'evidence': linked}
    hashes = None
    if isinstance(report, dict):
        hashes = {key: report.get(key) for key in ('code_sha256', 'policy_sha256', 'runner_sha256')}
    return {
        'version': 1,
        'rigor': model.config.rigor,
        'trusted_sha256': model.trusted_sha256,
        'sha': target,
        'base': report.get('base') if isinstance(report, dict) else None,
        'task': report.get('task') if isinstance(report, dict) else None,
        'status': report.get('status') if isinstance(report, dict) else None,
        'reason': report.get('reason') if isinstance(report, dict) else None,
        'hashes': hashes,
        'requirements': requirements,
        'modules': graph.get('modules', {}),
        'scenarios': graph.get('scenarios', {}),
        'contracts': graph.get('contracts', {}),
        'measurements': evidence.get('measurements', []) if isinstance(evidence, dict) else [],
        'findings': report.get('findings', []) if isinstance(report, dict) else [],
        'report_sha256': report_sha256,
        'evidence_sha256': evidence_sha256,
    }


def validate_scenario_result(model, check_id, output, result):
    if result.get('status') != 'PASS':
        return []
    scenarios = [scenario for scenario in sorted(model.scenarios.values(), key=lambda item: item.id)
                 if scenario.check == check_id]
    if not scenarios:
        return []
    log_name = result.get('log')
    if not isinstance(log_name, str) or not literal_path(log_name):
        return [Finding('GRACE_LOG_INVALID', f'{check_id}: invalid captured log name',
                        {'check': check_id})]
    events, findings = grace_logs.parse_log_file(Path(output) / text_path(log_name),
                                                 model.log_schema, label=log_name)
    if findings:
        return findings
    seen = set()
    for scenario in scenarios:
        for contract_id in scenario.contracts:
            if contract_id in seen:
                continue
            seen.add(contract_id)
            contract = model.contracts.get(contract_id)
            if contract is None:
                findings.append(Finding('GRACE_GRAPH_INVALID',
                                        f'Unknown contract {contract_id} on scenario {scenario.id}',
                                        {'scenario': scenario.id, 'contract': contract_id}))
                continue
            findings.extend(grace_logs.evaluate_assertions(
                contract.requirement, contract.id, contract.assertions, events, check_id))
    return findings
