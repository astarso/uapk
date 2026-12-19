#!/usr/bin/env python3
"""Inspect and generate the optional GRACE requirement, context, and log model."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
sys.dont_write_bytecode = True

from kit_common import load, require, safe_print, validate_repo_root
import grace_model

ROOT = Path(__file__).resolve().parents[2]


def _load_policy(policy_path):
    policy, _ = load(policy_path)
    import verify
    verify.validate(policy)
    return policy


def check(root, policy_path):
    root = validate_repo_root(root)
    policy_path = Path(policy_path)
    policy = _load_policy(policy_path)
    model = grace_model.load_trusted_model(policy_path)
    require(model is not None, 'No GRACE configuration found next to the policy')
    findings, _, _ = grace_model.check_static(root, policy, model)
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--policy', type=Path,
                        help='Trusted baseline policy (default: .agents/verification.json in the project under test)')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('check')
    args = parser.parse_args()
    policy_path = args.policy or args.root / '.agents/verification.json'
    try:
        if args.command == 'check':
            findings = check(args.root, policy_path)
            if findings:
                for finding in findings:
                    safe_print(finding.code, finding.message, file=sys.stderr)
                return 2
            safe_print('OK: GRACE checks passed')
            return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            TypeError, KeyError, RecursionError, OverflowError) as exc:
        safe_print('BLOCKED:', exc, file=sys.stderr)
        return 2
    return 2


if __name__ == '__main__':
    sys.exit(main())
