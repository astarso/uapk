#!/usr/bin/env python3
"""Inspect and generate the optional GRACE requirement, context, and log model."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
sys.dont_write_bytecode = True

from kit_common import SHA, head, load, require, safe_print, validate_repo_root
import evidence
import grace_context
import grace_logs
import grace_model

ROOT = Path(__file__).resolve().parents[2]


def _load_policy(policy_path):
    policy, _ = load(policy_path)
    import verify
    verify.validate(policy)
    return policy


def _load_model(policy_path):
    model = grace_model.load_trusted_model(policy_path)
    require(model is not None, 'No GRACE configuration found next to the policy')
    return model


def check(root, policy_path):
    root = validate_repo_root(root)
    policy_path = Path(policy_path)
    policy = _load_policy(policy_path)
    model = _load_model(policy_path)
    findings, _, _ = grace_model.check_static(root, policy, model)
    return findings


def context_findings(root, policy_path):
    root = validate_repo_root(root)
    policy_path = Path(policy_path)
    policy = _load_policy(policy_path)
    model = _load_model(policy_path)
    modules, findings = grace_model.scan_modules(root, model)
    graph = grace_model.build_graph(model, policy, modules)
    findings.extend(grace_context.validate_context(root, model.config.context_filename,
                                                   model.config.rigor, modules, graph))
    return findings


def context_write(root, policy_path):
    root = validate_repo_root(root)
    policy_path = Path(policy_path)
    policy = _load_policy(policy_path)
    model = _load_model(policy_path)
    modules, findings = grace_model.scan_modules(root, model)
    if findings:
        raise ValueError(f'{findings[0].code}: {findings[0].message}')
    graph = grace_model.build_graph(model, policy, modules)
    return grace_context.write_context(root, model.config.context_filename, modules, graph)


def logs_validate(root, policy_path, log_path):
    root = validate_repo_root(root)
    policy_path = Path(policy_path)
    _load_policy(policy_path)
    model = _load_model(policy_path)
    return grace_logs.parse_log_file(Path(log_path), model.log_schema)


def _inspect(root, policy_path):
    root = validate_repo_root(root)
    policy_path = Path(policy_path)
    policy = _load_policy(policy_path)
    model = _load_model(policy_path)
    findings, modules, graph = grace_model.check_static(root, policy, model)
    if findings:
        raise ValueError(f'{findings[0].code}: {findings[0].message}')
    return root, policy, model, modules, graph


def graph_document(root, policy_path):
    _, _, _, _, graph = _inspect(root, policy_path)
    return graph


def trace_document(root, policy_path, report_path=None, evidence_path=None):
    root, policy, model, modules, graph = _inspect(root, policy_path)
    target = head(root)
    require(SHA.fullmatch(target), 'Invalid HEAD')
    report = evidence_doc = report_hash = evidence_hash = None
    if report_path is not None:
        report, report_hash = load(Path(report_path))
        problems = evidence.validate_report_structure(report)
        if problems:
            raise ValueError(f'{problems[0].code}: {problems[0].message}')
    if evidence_path is not None:
        evidence_doc, evidence_hash = load(Path(evidence_path))
        forbidden = evidence.find_acceptance_keys(evidence_doc)
        if forbidden is not None:
            raise ValueError(f'{forbidden.code}: {forbidden.message}')
        problems = evidence.validate_run_evidence(evidence_doc)
        if problems:
            raise ValueError(f'EVIDENCE_INVALID: {problems[0].message}')
    if report is not None and report['sha'] != target:
        raise ValueError('REPORT_BINDING_MISMATCH: report commit does not match current HEAD')
    if evidence_doc is not None and evidence_doc['sha'] != target:
        raise ValueError('REPORT_BINDING_MISMATCH: evidence commit does not match current HEAD')
    if report is not None and evidence_doc is not None:
        mismatch = report['evidence_sha256'] != evidence_hash
        mismatch = mismatch or report['sha'] != evidence_doc['sha']
        mismatch = mismatch or report['base'] != evidence_doc['base']
        mismatch = mismatch or report['task'] != evidence_doc['task']
        mismatch = mismatch or report['playbook'] != evidence_doc['playbook']
        mismatch = mismatch or report['excluded_paths'] != evidence_doc['excluded_paths']
        for field in ('code_sha256', 'policy_sha256', 'runner_sha256'):
            if report[field] != evidence_doc['hashes'].get(field):
                mismatch = True
        if mismatch:
            raise ValueError('REPORT_BINDING_MISMATCH: report and evidence do not match')
    return grace_model.build_trace(model, policy, modules, graph, target,
                                   report=report, evidence=evidence_doc,
                                   report_sha256=report_hash, evidence_sha256=evidence_hash)


def _graph_markdown(doc):
    lines = [f"# GRACE graph ({doc['rigor']})", '', '## Requirements']
    for rid, requirement in doc['requirements'].items():
        lines.append(
            f"- `{rid}` {requirement['title']} -> modules: "
            f"{', '.join(requirement['modules']) or '-'}; checks: "
            f"{', '.join(requirement['checks']) or '-'}; scenarios: "
            f"{', '.join(requirement['scenarios']) or '-'}; contracts: "
            f"{', '.join(requirement['contracts']) or '-'}")
    lines.extend(['', '## Modules'])
    for mid, module in doc['modules'].items():
        lines.append(f"- `{mid}` (`{module['path']}`): {module['purpose']}")
    lines.extend(['', '## Scenarios'])
    for sid, scenario in doc['scenarios'].items():
        lines.append(f"- `{sid}` -> `{scenario['requirement']}` via `{scenario['check']}`")
    lines.extend(['', '## Contracts'])
    for cid, contract in doc['contracts'].items():
        lines.append(f"- `{cid}` -> `{contract['requirement']}`: {contract['description']}")
    return '\n'.join(lines)


def _print_findings(findings):
    for finding in findings:
        safe_print(finding.code, finding.message, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--policy', type=Path,
                        help='Trusted baseline policy (default: .agents/verification.json in the project under test)')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('check')
    context_cmd = sub.add_parser('context')
    context_cmd.add_argument('--write', action='store_true', help='update generated context blocks')
    logs_cmd = sub.add_parser('logs')
    logs_cmd.add_argument('action', choices=('validate', 'summarize'))
    logs_cmd.add_argument('--file', type=Path, required=True)
    graph_cmd = sub.add_parser('graph')
    graph_cmd.add_argument('--format', choices=('json', 'markdown'), default='json')
    trace_cmd = sub.add_parser('trace')
    trace_cmd.add_argument('--report', type=Path)
    trace_cmd.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    policy_path = args.policy or args.root / '.agents/verification.json'
    try:
        if args.command == 'check':
            findings = check(args.root, policy_path)
            if findings:
                _print_findings(findings)
                return 2
            safe_print('OK: GRACE checks passed')
            return 0
        if args.command == 'context':
            if args.write:
                changed = context_write(args.root, policy_path)
                safe_print('Updated', len(changed), 'context file(s).')
                for path in changed:
                    safe_print(path)
                return 0
            findings = context_findings(args.root, policy_path)
            if findings:
                _print_findings(findings)
                return 2
            safe_print('OK: GRACE context is current')
            return 0
        if args.command == 'logs':
            events, findings = logs_validate(args.root, policy_path, args.file)
            if findings:
                _print_findings(findings)
                return 2
            if args.action == 'validate':
                safe_print('OK:', len(events), 'log event(s) validated')
                return 0
            safe_print(json.dumps(grace_logs.summarize_logs(events),
                                  ensure_ascii=True, indent=2, sort_keys=True))
            return 0
        if args.command == 'graph':
            document = graph_document(args.root, policy_path)
            if args.format == 'json':
                safe_print(json.dumps(document, ensure_ascii=True, indent=2, sort_keys=True))
            else:
                safe_print(_graph_markdown(document))
            return 0
        if args.command == 'trace':
            document = trace_document(args.root, policy_path, args.report, args.evidence)
            safe_print(json.dumps(document, ensure_ascii=True, indent=2, sort_keys=True))
            return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            TypeError, KeyError, RecursionError, OverflowError) as exc:
        safe_print('BLOCKED:', exc, file=sys.stderr)
        return 2
    return 2


if __name__ == '__main__':
    sys.exit(main())
