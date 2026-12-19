#!/usr/bin/env python3
"""Inspect and generate the optional GRACE requirement, context, and log model."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
sys.dont_write_bytecode = True

from kit_common import load, require, safe_print, validate_repo_root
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
                                  ensure_ascii=False, indent=2, sort_keys=True))
            return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            TypeError, KeyError, RecursionError, OverflowError) as exc:
        safe_print('BLOCKED:', exc, file=sys.stderr)
        return 2
    return 2


if __name__ == '__main__':
    sys.exit(main())
