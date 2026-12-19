#!/usr/bin/env python3
"""Run project checks. PASS covers only the automated suite."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
sys.dont_write_bytecode = True

from kit_common import (DEVICE, Finding, HEX64, ID, MAX_JSON, RUNTIME_MODULES, SHA, changed_paths,
                        check_output_dir, clean, digest_file, digest_stream, execute, git, git_blob_raw,
                        git_tree_digest, head, identifier, keys, literal_path, load, nonempty, overlaps,
                        protected_changes, read_config, relative, repo_relative, require, runner_digest,
                        safe_print, sha256_bytes, strings, utc, validate_output, validate_review_output)
import evidence
import grace_model
import measure
import playbooks
import replay
import workplan

ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = Path(__file__).resolve().parent
POLICY_VERSION = 2
REPORT_VERSION = 2


def validate(policy):
    forbidden = evidence.find_acceptance_keys(policy)
    require(forbidden is None, f'SELF_ACCEPTANCE_FORBIDDEN: {forbidden.message if forbidden else ""}')
    keys(policy, 'version state requirements checks protected_paths', 'Policy')
    version = policy['version']
    if type(version) is int and version == 1:
        raise ValueError('POLICY_VERSION_MIGRATION_REQUIRED: verification.json version 1 is no longer '
                         'supported; migrate to version 2 (see .agents/guides/verification.md)')
    return validate_v2(policy)


def validate_check_measure(policy_path, item):
    measure = item['measure']
    keys(measure, 'bench min_kill_rate', 'Check measure')
    require(literal_path(measure['bench']), f"{item['id']}: invalid bench path")
    rate = measure['min_kill_rate']
    require(type(rate) in (int, float) and 0 < rate <= 1, f"{item['id']}: invalid min_kill_rate")


def validate_v2(policy):
    forbidden = evidence.find_acceptance_keys(policy)
    require(forbidden is None, f'SELF_ACCEPTANCE_FORBIDDEN: {forbidden.message if forbidden else ""}')
    keys(policy, 'version state requirements checks protected_paths', 'Policy')
    require(type(policy['version']) is int and policy['version'] == POLICY_VERSION, 'Unsupported version')
    require(policy['state'] in ('draft', 'configured'), 'Unknown state')
    strings(policy['protected_paths'], literal_path, 'protected_paths (no glob patterns)')
    for mandatory in ('AGENTS.md', '.agents'):
        require(mandatory in policy['protected_paths'], f'Protect {mandatory}')
    require(isinstance(policy['requirements'], list) and isinstance(policy['checks'], list),
            'Expected lists of requirements and checks')
    requirements, checks = {}, {}
    for item in policy['requirements']:
        keys(item, 'id source description method', 'Requirement')
        rid = item['id']
        require(identifier(rid) and rid not in requirements, 'Invalid or duplicate requirement ID')
        require(nonempty(item['source']) and nonempty(item['description']), f'{rid}: source and description are required')
        require(item['method'] in ('machine', 'manual'), f'{rid}: invalid method')
        requirements[rid] = item
    log_names = set()
    for item in policy['checks']:
        keys(item, 'id argv cwd timeout_seconds tier requirements evidence_kind', 'Check', optional='measure')
        cid = item['id']
        require(identifier(cid) and cid not in checks, 'Invalid or duplicate check ID')
        require(not DEVICE.match(cid) and cid.lower() not in log_names, f'{cid}: invalid or duplicate log filename')
        log_names.add(cid.lower())
        require(isinstance(item['argv'], list) and item['argv'] and all(nonempty(x) for x in item['argv']),
                f'{cid}: argv is required')
        require(item['cwd'] == '.' or literal_path(item['cwd']), f'{cid}: invalid cwd')
        require(type(item['timeout_seconds']) is int and 1 <= item['timeout_seconds'] <= 86400, f'{cid}: invalid timeout')
        require(item['tier'] in ('fast', 'full'), f'{cid}: invalid tier')
        strings(item['requirements'], identifier, cid)
        require(all(r in requirements and requirements[r]['method'] == 'machine' for r in item['requirements']),
                f'{cid}: unknown or manual requirement')
        require(isinstance(item['evidence_kind'], str) and item['evidence_kind'] in playbooks.EVIDENCE_KINDS,
                f'{cid}: invalid evidence_kind')
        if 'measure' in item:
            validate_check_measure(None, item)
        checks[cid] = item
    if policy['state'] == 'configured':
        require(requirements and checks, 'Configured policy is empty')
        require(any(c['tier'] == 'fast' for c in checks.values()), 'No fast checks')
        covered = {r for c in checks.values() for r in c['requirements']}
        require(covered == {r for r, item in requirements.items() if item['method'] == 'machine'},
                'Some automated requirements lack checks')
    return requirements, checks


def _artifact_exclusions_valid(root, artifact):
    paths = artifact.get('excluded_paths', [])
    if not paths:
        return True
    commit = artifact.get('sha')
    if not isinstance(commit, str):
        return False
    try:
        resolved = git(root, 'rev-parse', '--verify', commit + '^{commit}').decode().strip()
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    if resolved != commit:
        return False
    for path in paths:
        raw = git_blob_raw(root, commit, path)
        if raw is None or evidence.validate_evidence_blob(raw) is None:
            return False
    return True


def _default_file_mode():
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def _publish_atomic(path, data):
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.chmod(tmp, _default_file_mode())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _quarantine_output(output, parent_mode=None):
    parent = output.parent

    def attempt():
        try:
            container = Path(tempfile.mkdtemp(prefix='.grace-blocked-', dir=str(parent)))
        except OSError:
            return False
        try:
            os.rename(output, container / 'blocked')
            return True
        except OSError:
            try:
                container.rmdir()
            except OSError:
                pass
            return False

    if attempt():
        return True
    try:
        current_mode = stat.S_IMODE(parent.lstat().st_mode)
    except OSError:
        return False
    restore_mode = parent_mode if parent_mode is not None else current_mode
    try:
        os.chmod(parent, restore_mode | stat.S_IRWXU)
    except OSError:
        return False
    try:
        return attempt()
    finally:
        try:
            os.chmod(parent, restore_mode)
        except OSError:
            pass


def _remove_output_entry(path, parent_mode=None):
    def attempt_unlink():
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return True
        except OSError:
            return False

    if attempt_unlink():
        return
    parent = path.parent
    try:
        current_mode = stat.S_IMODE(parent.lstat().st_mode)
    except OSError:
        current_mode = None
    restore_mode = parent_mode if parent_mode is not None else current_mode
    if current_mode is not None and restore_mode is not None:
        try:
            os.chmod(parent, restore_mode | stat.S_IRWXU)
        except OSError:
            restore_mode = None
    try:
        if attempt_unlink():
            return
        if _quarantine_output(path, parent_mode):
            return
        raise RuntimeError('Cannot clean up GRACE output path')
    finally:
        if current_mode is not None and restore_mode is not None:
            try:
                os.chmod(parent, restore_mode)
            except OSError:
                pass


def _prepare_parent_access(output, parent_mode, parent_directory):
    parent = output.parent
    try:
        info = parent.lstat()
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode):
        return None
    current_mode = stat.S_IMODE(info.st_mode)
    if parent_directory is None or os.path.samestat(parent_directory, info):
        restore_mode = parent_mode if parent_mode is not None else current_mode
    else:
        if getattr(os, 'geteuid', lambda: -1)() != info.st_uid:
            return None
        restore_mode = current_mode
    desired = restore_mode | stat.S_IRWXU
    if current_mode != desired:
        try:
            os.chmod(parent, desired)
        except OSError:
            return None
    return restore_mode, info


def _cleanup_grace_outputs_inner(output, directory, parent_mode):
    try:
        info = output.lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise RuntimeError('Cannot inspect GRACE output path') from exc
    if stat.S_ISLNK(info.st_mode) or stat.S_ISREG(info.st_mode):
        _remove_output_entry(output, parent_mode)
        return
    if not stat.S_ISDIR(info.st_mode):
        return
    try:
        fallback_mode = stat.S_IMODE(directory.st_mode)
    except (AttributeError, TypeError):
        fallback_mode = 0o700
    desired = (fallback_mode | stat.S_IRWXU) if os.path.samestat(directory, info) else (
        stat.S_IMODE(info.st_mode) | stat.S_IRWXU)
    try:
        os.chmod(output, desired)
    except OSError:
        pass
    failed = False
    for name in ('report.json', 'grace-trace.json', 'evidence.json'):
        candidate = output / name
        try:
            child = candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            failed = True
            continue
        if stat.S_ISLNK(child.st_mode) or stat.S_ISREG(child.st_mode):
            try:
                candidate.unlink()
            except OSError:
                failed = True
    if failed:
        leftovers = []
        for name in ('report.json', 'grace-trace.json', 'evidence.json'):
            candidate = output / name
            try:
                child = candidate.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                leftovers.append(candidate)
                continue
            if stat.S_ISLNK(child.st_mode) or stat.S_ISREG(child.st_mode):
                leftovers.append(candidate)
        if leftovers:
            if not _quarantine_output(output, parent_mode):
                try:
                    os.chmod(output, 0)
                except OSError:
                    pass
                raise RuntimeError('Cannot clean up GRACE output files')


def _inspect_output_parent_path(output):
    path = output.parent.absolute()
    current = Path(path.anchor)
    try:
        info = current.lstat()
    except OSError as exc:
        raise RuntimeError('Cannot inspect GRACE output parent') from exc
    for part in path.parts[1:]:
        candidate = current / part
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise RuntimeError('Cannot inspect GRACE output parent') from exc
        if candidate != path:
            if stat.S_ISLNK(info.st_mode):
                _remove_output_entry(candidate, None)
                raise RuntimeError('GRACE output parent has a symlinked ancestor')
            if not stat.S_ISDIR(info.st_mode):
                _remove_output_entry(candidate, None)
                raise RuntimeError('GRACE output parent has a non-directory ancestor')
        current = candidate
    return info


def _cleanup_grace_outputs(output, directory, parent_mode=None, parent_directory=None):
    parent = output.parent
    parent_info = _inspect_output_parent_path(output)
    if parent_info is None:
        return
    if not stat.S_ISDIR(parent_info.st_mode):
        _remove_output_entry(parent, None)
        raise RuntimeError('GRACE output parent was replaced')
    prepared = _prepare_parent_access(output, parent_mode, parent_directory)
    try:
        _cleanup_grace_outputs_inner(output, directory, parent_mode)
    finally:
        if prepared is not None:
            restore_mode, info = prepared
            parent = output.parent
            try:
                current = parent.lstat()
                if os.path.samestat(info, current):
                    os.chmod(parent, restore_mode)
            except (OSError, TypeError):
                pass


def _write_blocked_report(root, output, profile, base, policy_hash, finding, *, task_id=None,
                          playbook=None, manual=None, checks=None, reason=None, findings=None,
                          policy_path=None):
    target = head(root)
    try:
        code_sha256 = git_tree_digest(root, target, [])
    except (subprocess.SubprocessError, ValueError):
        code_sha256 = '0' * 64
    runner_sha256 = None
    if policy_path is not None and grace_model.is_grace_enabled(policy_path):
        try:
            blocked_grace = grace_model.load_trusted_model(policy_path)
            runner_sha256 = grace_model.effective_runner_digest(TOOLS_DIR, policy_path, blocked_grace)
        except (OSError, TypeError, ValueError, RuntimeError, subprocess.SubprocessError):
            runner_sha256 = None
    if runner_sha256 is None:
        runner_sha256 = runner_digest(TOOLS_DIR, RUNTIME_MODULES)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    directory = output.stat()
    not_run = [{'id': item['id'], 'status': 'NOT_RUN', 'reason': reason or finding.code,
                'exit_code': None} for item in (checks or {}).values()]
    blocked_findings = [item.as_dict() for item in findings] if findings is not None else [finding.as_dict()]
    report = {'version': REPORT_VERSION, 'scope': 'machine-checks-only', 'profile': profile,
              'sha': target, 'base': base, 'code_sha256': code_sha256, 'policy_sha256': policy_hash,
              'runner_sha256': runner_sha256,
              'playbook': {'id': playbook.id, 'sha256': playbook.sha256} if playbook is not None
              else {'id': 'none', 'sha256': '0' * 64},
              'task': task_id if identifier(task_id) else 'none', 'excluded_paths': [],
              'started_at': utc(), 'status': 'BLOCKED', 'reason': reason or finding.code,
              'findings': blocked_findings, 'checks': not_run,
              'manual_requirements': manual or [], 'protected_changes': [],
              'integration_authorized': False, 'evidence_sha256': None, 'finished_at': utc()}
    check_output_dir(output, directory)
    with (output / 'report.json').open('x', encoding='utf-8', errors='backslashreplace') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    check_output_dir(output, directory)
    return report


def run(root, policy_path, profile, base, output, *, plan_path=None, task_id=None, evidence_paths=()):
    require(profile in ('fast', 'full'), 'Unknown profile')
    root, output = validate_output(root, output)
    policy, policy_hash = load(policy_path)
    forbidden = evidence.find_acceptance_keys(policy)
    if forbidden is not None:
        return _write_blocked_report(root, output, profile, base, policy_hash,
                                     Finding(forbidden.code, forbidden.message, forbidden.where),
                                     task_id=task_id, policy_path=policy_path)
    requirements, checks = validate(policy)
    try:
        grace = grace_model.load_trusted_model(policy_path)
    except (OSError, TypeError, ValueError) as exc:
        message = str(exc)
        prefix = 'GRACE_CONFIG_INVALID:'
        if message.startswith(prefix):
            message = message[len(prefix):].strip()
        manual = [r for r, v in requirements.items() if v['method'] == 'manual']
        return _write_blocked_report(root, output, profile, base, policy_hash,
                                     Finding('GRACE_CONFIG_INVALID', message),
                                     task_id=task_id, manual=manual, checks=checks,
                                     policy_path=policy_path)
    catalog = playbooks.validate_playbook_dir(policy_path.parent / 'playbooks')
    require(base is not None, '--base is required for policy version 2')
    require(plan_path is not None, '--plan is required for policy version 2')
    require(task_id is not None, '--task is required for policy version 2')
    plan, _ = load(plan_path)
    forbidden = evidence.find_acceptance_keys(plan)
    if forbidden is not None:
        selected_playbook = None
        if isinstance(plan, dict) and isinstance(plan.get('tasks'), list):
            for entry in plan['tasks']:
                if isinstance(entry, dict) and entry.get('id') == task_id and \
                        isinstance(entry.get('playbook'), str):
                    selected_playbook = catalog.get(entry['playbook'])
        manual = [r for r, v in requirements.items() if v['method'] == 'manual']
        return _write_blocked_report(root, output, profile, base, policy_hash,
                                     Finding(forbidden.code, forbidden.message, forbidden.where),
                                     task_id=task_id, playbook=selected_playbook,
                                     manual=manual, checks=checks, policy_path=policy_path)
    workplan.validate(plan)
    task = workplan.task_by_id(plan, task_id)
    require('playbook' in task, f'{task_id}: task must declare a playbook')
    require(task['playbook'] in catalog, f'{task_id}: unknown playbook: {task["playbook"]}')
    playbook = catalog[task['playbook']]
    target = head(root)
    require(SHA.fullmatch(target), 'Invalid HEAD')
    require(isinstance(base, str) and SHA.fullmatch(base), '--base: expected a full SHA')
    require(git(root, 'rev-parse', '--verify', base + '^{commit}').decode().strip() == base, 'Invalid base')
    try:
        git(root, 'merge-base', '--is-ancestor', base, target)
    except subprocess.CalledProcessError as exc:
        raise ValueError('base must be an ancestor of the commit under test') from exc
    require(plan['base'] == base, 'Plan base does not match --base')
    benches = {cid: measure.load_bench(policy_path, item['measure'])
               for cid, item in checks.items() if 'measure' in item}
    supplied = []
    for evidence_path in evidence_paths:
        path = Path(evidence_path)
        data, raw_hash = load(path)
        supplied.append((path, data, raw_hash))
    exclude_set = set()
    for path, data, _ in supplied:
        if not (isinstance(data, dict) and data.get('kind') in ('run-evidence', 'measurement')):
            continue
        relative = repo_relative(path, root)
        if relative is not None and literal_path(relative):
            raw = git_blob_raw(root, target, relative)
            if raw is not None and evidence.validate_evidence_blob(raw) is not None:
                exclude_set.add(relative)
    excludes = sorted(exclude_set)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    directory = output.stat()
    parent_directory = output.parent.stat()
    parent_mode = stat.S_IMODE(parent_directory.st_mode)
    log_stats = {}
    runner_sha256 = grace_model.effective_runner_digest(TOOLS_DIR, policy_path, grace)
    code_sha256 = git_tree_digest(root, target, excludes)
    report = {'version': REPORT_VERSION, 'scope': 'machine-checks-only', 'profile': profile, 'sha': target,
              'base': base, 'code_sha256': code_sha256, 'policy_sha256': policy_hash,
              'runner_sha256': runner_sha256, 'playbook': {'id': playbook.id, 'sha256': playbook.sha256},
              'task': task_id, 'excluded_paths': excludes, 'started_at': utc(), 'status': 'BLOCKED',
              'reason': None, 'findings': [], 'checks': [],
              'manual_requirements': [r for r, v in requirements.items() if v['method'] == 'manual'],
              'protected_changes': [], 'integration_authorized': False, 'evidence_sha256': None}
    selected = [c for c in checks.values() if profile == 'full' or c['tier'] == 'fast']
    records = []
    record_collection = False
    gate_findings = []
    supplied_valid = []
    ancestor_records = []
    measurement_inputs = []
    measurement_refs = []
    grace_modules = {}
    grace_graph = {}
    evidence_document = None
    if grace is not None:
        try:
            grace_modules, _ = grace_model.scan_modules(root, grace)
            grace_graph = grace_model.build_graph(grace, policy, grace_modules)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            grace_modules, grace_graph = {}, {}
    current_hashes = {'sha': target, 'base': base, 'task': task_id, 'code_sha256': code_sha256,
                      'policy_sha256': policy_hash, 'runner_sha256': runner_sha256,
                      'playbook_id': playbook.id, 'playbook_sha256': playbook.sha256}

    for path, data, raw_hash in supplied:
        forbidden = evidence.find_acceptance_keys(data)
        if forbidden is not None:
            gate_findings.append(Finding(forbidden.code, forbidden.message,
                                         {**forbidden.where, 'evidence': path.name}))
            continue
        kind = data.get('kind') if isinstance(data, dict) else None
        if kind == 'measurement':
            schema = evidence.validate_measurement(data)
        else:
            schema = evidence.validate_run_evidence(data)
        if schema:
            for item in schema:
                gate_findings.append(Finding(item.code, item.message, {**item.where, 'evidence': path.name}))
            continue
        if kind != 'measurement':
            if not _artifact_exclusions_valid(root, data):
                gate_findings.append(Finding('EVIDENCE_INVALID',
                                             'Evidence excluded_paths must reference evidence artifacts',
                                             {'evidence': path.name}))
                continue
        else:
            try:
                resolved = git(root, 'rev-parse', '--verify', data['sha'] + '^{commit}').decode().strip()
                if resolved != data['sha']:
                    raise ValueError('measurement sha mismatch')
                git(root, 'merge-base', '--is-ancestor', data['sha'], target)
                if git_tree_digest(root, data['sha']) != data['hashes']['code_sha256']:
                    raise ValueError('measurement tree mismatch')
            except (OSError, subprocess.SubprocessError, ValueError):
                gate_findings.append(Finding('EVIDENCE_INVALID',
                                             'Measurement sha is not a consistent ancestor commit',
                                             {'evidence': path.name}))
                continue
        supplied_valid.append((path, data, raw_hash, 'measurement' if kind == 'measurement' else 'run'))

    playbook_file = policy_path.parent / 'playbooks' / f'{playbook.id}.json'

    def inputs_unchanged():
        try:
            if sha256_bytes(read_config(policy_path)) != policy_hash:
                return False
            if grace_model.effective_runner_digest(TOOLS_DIR, policy_path) != runner_sha256:
                return False
            if sha256_bytes(read_config(playbook_file)) != playbook.sha256:
                return False
            for path, _, raw_hash in supplied:
                if sha256_bytes(read_config(path)) != raw_hash:
                    return False
            for cid, bench in benches.items():
                current = measure.load_bench(policy_path, checks[cid]['measure'])
                if current.sha256 != bench.sha256 or current.clean_sha256 != bench.clean_sha256:
                    return False
                if {m.id: m.sha256 for m in current.mutants} != {m.id: m.sha256 for m in bench.mutants}:
                    return False
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return False
        return True

    def valid_ancestor(artifact):
        sha = artifact.get('sha')
        if not isinstance(sha, str):
            return False
        if sha == target or artifact.get('base') != base or artifact.get('task') != task_id:
            return False
        if artifact.get('playbook') != {'id': playbook.id, 'sha256': playbook.sha256}:
            return False
        hashes = artifact.get('hashes', {})
        if (hashes.get('policy_sha256') != policy_hash or hashes.get('runner_sha256') != runner_sha256):
            return False
        try:
            resolved = git(root, 'rev-parse', '--verify', sha + '^{commit}').decode().strip()
            if resolved != sha:
                return False
            git(root, 'merge-base', '--is-ancestor', sha, target)
            git(root, 'merge-base', '--is-ancestor', base, sha)
            if not _artifact_exclusions_valid(root, artifact):
                return False
            return git_tree_digest(root, sha, artifact['excluded_paths']) == hashes.get('code_sha256')
        except (subprocess.SubprocessError, ValueError):
            return False

    def not_run(item, reason):
        return {'id': item['id'], 'status': 'NOT_RUN', 'reason': reason, 'exit_code': None}

    try:
        if policy['state'] != 'configured':
            report['reason'] = 'POLICY_DRAFT'
        elif not clean(root):
            report['reason'] = 'DIRTY_WORKTREE'
        elif base and (changed := protected_changes(root, base, target, policy['protected_paths'])):
            report.update(reason='PROTECTED_CHANGE_REQUIRES_POLICY_REVIEW', protected_changes=changed)
        else:
            violations = workplan.scope_violations(root, base, target, task['writes'])
            if violations:
                finding = Finding('SCOPE_VIOLATION', 'Changed paths are outside the selected task writes',
                                  {'task': task_id, 'paths': violations})
                gate_findings.append(finding)
                report['reason'] = 'SCOPE_VIOLATION'
            else:
                if grace is not None:
                    grace_findings, grace_modules, grace_graph = grace_model.check_static(
                        root, policy, grace)
                    if grace_findings:
                        gate_findings.extend(grace_findings)
                        report['reason'] = grace_findings[0].code
                if not report['reason']:
                    record_collection = True
                    hashes = {'sha': target, 'base': base, 'code_sha256': code_sha256,
                              'policy_sha256': policy_hash, 'runner_sha256': runner_sha256,
                              'playbook_sha256': playbook.sha256}
                    for item in selected:
                        if head(root) != target or not clean(root):
                            report['reason'] = 'WORKTREE_CHANGED'
                            break
                        check_output_dir(output, directory)
                        result, log_stats[item['id']] = execute(root, item, output)
                        report['checks'].append(result)
                        for rid in item['requirements']:
                            records.append(evidence.build_record(rid, item, result, hashes))
                        if grace is not None:
                            gate_findings.extend(grace_model.validate_scenario_result(
                                grace, item['id'], output, result))
                        if not inputs_unchanged():
                            report['reason'] = 'VERIFICATION_INPUT_CHANGED'
                            break
                        if head(root) != target or not clean(root):
                            report['reason'] = 'WORKTREE_CHANGED'
                            break
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        report['reason'] = f'RUNNER_ERROR: {exc}'
    try:
        check_output_dir(output, directory)
        completed = {c['id'] for c in report['checks']}
        report['checks'].extend(not_run(c, report['reason'] or 'PROFILE_EXCLUDED') for c in checks.values()
                                if c['id'] not in completed)
        # A check may modify a previous log. Recompute the hash before trusting it.
        # The process still needs isolation.
        for check in report['checks']:
            if 'log' not in check:
                continue
            log = output / check['log']
            try:
                stat_entry = log_stats.get(check['id'])
                intact = (stat_entry is not None and not log.is_symlink() and
                          os.path.samestat(stat_entry, log.lstat()) and
                          digest_file(log) == check['log_sha256'])
            except (OSError, ValueError, TypeError):
                intact = False
            if not intact:
                report['status'] = 'BLOCKED'
                report['reason'] = 'EVIDENCE_INTEGRITY_FAILURE'
                check['evidence_integrity'] = 'FAIL'

        ancestor_rules = ([(rule.kind, rule.outcome) for rule in playbook.required_evidence
                           if rule.subject == 'ancestor'] if profile == 'full' else [])

        def acceptable_ancestor(artifact):
            if not ancestor_rules or not isinstance(artifact, dict):
                return False
            records = artifact.get('records', [])
            eligible = any(isinstance(record, dict) and
                           any(record.get('evidence_kind') == kind and record.get('status') == outcome
                               for kind, outcome in ancestor_rules)
                           for record in records)
            return eligible and valid_ancestor(artifact)

        for path, artifact, raw_hash, kind in supplied_valid:
            if kind == 'run':
                drift = evidence.drift_findings(artifact, policy, current_hashes,
                                                acceptable_ancestor if ancestor_rules else None)
                gate_findings.extend(drift)
                if ancestor_rules and not drift and acceptable_ancestor(artifact):
                    ancestor_records.extend(artifact['records'])
            else:
                drift = evidence.measurement_drift_findings(artifact, policy, current_hashes, benches)
                gate_findings.extend(drift)
                measurement_inputs.append((artifact, raw_hash))
                measurement_refs.append({
                    'check': artifact['check'], 'artifact_sha256': raw_hash,
                    'status': artifact['status'], 'min_kill_rate': artifact['min_kill_rate'],
                    'kill_rate': artifact['observation']['kill_rate'],
                })

        if record_collection and not report['reason']:
            if profile == 'full':
                gate_findings.extend(playbooks.check_required_evidence(playbook, records, ancestor_records))
            gate_findings.extend(evidence.coverage_findings(policy, records, profile))
            gate_findings.extend(evidence.validate_measurements_for_policy(
                policy, measurement_inputs, current_hashes, benches, profile))

        report['findings'].extend(item.as_dict() for item in gate_findings)
        if not report['reason']:
            statuses = {c['status'] for c in report['checks']}
            if 'FAIL' in statuses:
                report['status'] = 'FAIL'
                if gate_findings:
                    report['reason'] = gate_findings[0].code
            elif 'BLOCKED' in statuses:
                report['status'] = 'BLOCKED'
                report['reason'] = gate_findings[0].code if gate_findings else 'CHECK_BLOCKED'
            elif gate_findings:
                report['status'] = 'BLOCKED'
                report['reason'] = gate_findings[0].code
            else:
                report['status'] = 'PASS'

        if grace is None:
            if record_collection:
                check_output_dir(output, directory)
                document = evidence.build_run_evidence(task_id, playbook, base, target,
                                                       {'code_sha256': code_sha256,
                                                        'policy_sha256': policy_hash,
                                                        'runner_sha256': runner_sha256},
                                                       records, measurement_refs, excluded_paths=excludes)
                with (output / 'evidence.json').open('x', encoding='utf-8', errors='backslashreplace') as f:
                    json.dump(document, f, ensure_ascii=False, indent=2)
                    f.write('\n')
                report['evidence_sha256'] = digest_file(output / 'evidence.json')
            report['finished_at'] = utc()
            check_output_dir(output, directory)
            report_bytes = (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode(
                'utf-8', 'backslashreplace')
            with (output / 'report.json').open('xb') as stream:
                stream.write(report_bytes)
            check_output_dir(output, directory)
            return report

        try:
            evidence_document = None
            evidence_bytes = None
            if record_collection:
                check_output_dir(output, directory)
                document = evidence.build_run_evidence(task_id, playbook, base, target,
                                                       {'code_sha256': code_sha256,
                                                        'policy_sha256': policy_hash,
                                                        'runner_sha256': runner_sha256},
                                                       records, measurement_refs, excluded_paths=excludes)
                evidence_document = document
                evidence_bytes = (json.dumps(document, ensure_ascii=False, indent=2) + '\n').encode(
                    'utf-8', 'backslashreplace')
                report['evidence_sha256'] = sha256_bytes(evidence_bytes)
            report['finished_at'] = utc()
            check_output_dir(output, directory)
            report_bytes = (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode(
                'utf-8', 'backslashreplace')
            report_digest = sha256_bytes(report_bytes)
            trace = grace_model.build_trace(
                grace, policy, grace_modules, grace_graph, target,
                report=report, evidence=evidence_document,
                report_sha256=report_digest,
                evidence_sha256=report.get('evidence_sha256'))
            trace_bytes = (json.dumps(trace, ensure_ascii=False, indent=2) + '\n').encode(
                'utf-8', 'backslashreplace')
            if evidence_bytes is not None:
                _publish_atomic(output / 'evidence.json', evidence_bytes)
                check_output_dir(output, directory)
            _publish_atomic(output / 'grace-trace.json', trace_bytes)
            check_output_dir(output, directory)
            _publish_atomic(output / 'report.json', report_bytes)
            check_output_dir(output, directory)
        except BaseException:
            _cleanup_grace_outputs(output, directory, parent_mode, parent_directory)
            raise
        return report

    except BaseException:
        if grace is not None:
            _cleanup_grace_outputs(output, directory, parent_mode, parent_directory)
        raise


def run_measure(root, policy_path, check_id, output):
    root, output = validate_output(root, output)
    policy, _ = load(policy_path)
    _, checks = validate(policy)
    grace = grace_model.load_trusted_model(policy_path)
    require(identifier(check_id), 'Invalid check ID')
    require(check_id in checks, f'Unknown check: {check_id}')
    check = checks[check_id]
    require('measure' in check, f'{check_id}: measure is not configured')
    require(clean(root), 'DIRTY_WORKTREE')
    target = head(root)
    require(SHA.fullmatch(target), 'Invalid HEAD')
    runner_sha256 = grace_model.effective_runner_digest(TOOLS_DIR, policy_path, grace)
    measure.load_bench(policy_path, check['measure'])
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    directory = output.stat()
    artifact = measure.measure_check(root, policy_path, policy, check_id, output, runner_sha256)
    check_output_dir(output, directory)
    with (output / 'measurement.json').open('x', encoding='utf-8', errors='backslashreplace') as f:
        json.dump(artifact, f, ensure_ascii=False, indent=2)
        f.write('\n')
    return artifact


def run_replay(root, policy_path, evidence_path, output):
    root, output = validate_output(root, output)
    policy, policy_hash = load(policy_path)
    validate(policy)
    catalog = playbooks.validate_playbook_dir(policy_path.parent / 'playbooks')
    grace = grace_model.load_trusted_model(policy_path)
    target = head(root)
    require(SHA.fullmatch(target), 'Invalid HEAD')
    runner_sha256 = grace_model.effective_runner_digest(TOOLS_DIR, policy_path, grace)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    return replay.replay_evidence(root, policy_path, evidence_path, output, runner_sha256,
                                  policy=policy, policy_hash=policy_hash, catalog=catalog,
                                  target=target, grace=grace)


def review(report_path, decision_path, output, root=None):
    require(root is not None, '--root is required to validate the review output location')
    report, report_sha256 = load(report_path)
    decision, _ = load(decision_path)
    findings = evidence.validate_review_decision(report, report_sha256, decision)
    if findings:
        raise ValueError('REVIEW_BLOCKED: ' + '; '.join(f'{item.code}: {item.message}' for item in findings))
    record = evidence.build_review_record(report, report_sha256, decision)
    output = Path(output)
    root, output = validate_review_output(Path(root), output)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    directory = output.stat()
    check_output_dir(output, directory)
    with (output / 'review.json').open('x', encoding='utf-8', errors='backslashreplace') as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
        f.write('\n')
    check_output_dir(output, directory)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--policy', type=Path,
                        help='Trusted baseline policy (default: .agents/verification.json in the project under test)')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('validate')
    cmd = sub.add_parser('run')
    cmd.add_argument('--profile', choices=('fast', 'full'), required=True)
    cmd.add_argument('--base')
    cmd.add_argument('--plan', type=Path)
    cmd.add_argument('--task')
    cmd.add_argument('--evidence', type=Path, action='append', default=[])
    cmd.add_argument('--out', type=Path, required=True)
    cmd = sub.add_parser('measure')
    cmd.add_argument('--check', required=True)
    cmd.add_argument('--out', type=Path, required=True)
    cmd = sub.add_parser('replay')
    cmd.add_argument('--evidence', type=Path, required=True)
    cmd.add_argument('--out', type=Path, required=True)
    cmd = sub.add_parser('review')
    cmd.add_argument('--report', type=Path, required=True)
    cmd.add_argument('--decision', type=Path, required=True)
    cmd.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    policy = args.policy or args.root / '.agents/verification.json'
    try:
        if args.command == 'validate':
            data, _ = load(policy)
            validate(data)
            playbooks.validate_playbook_dir(policy.parent / 'playbooks')
            for item in data['checks']:
                if 'measure' in item:
                    measure.load_bench(policy, item['measure'])
            grace = grace_model.load_trusted_model(policy)
            if grace is not None:
                links = grace_model.validate_trusted_links(grace, data)
                if links:
                    raise ValueError(f'{links[0].code}: {links[0].message}')
            safe_print('Valid structure. State:', data['state'], '(structural validation only)')
            if data['state'] == 'draft':
                safe_print('Define requirements and commands, check coverage, and obtain approval for the configured state. '
                      'See .agents/guides/verification.md')
            return 0 if data['state'] == 'configured' else 2
        if args.command == 'measure':
            result = run_measure(args.root, policy, args.check, args.out)
            safe_print(result['status'], 'measure', args.check, result['reason'] or '',
                  args.out / 'measurement.json')
            return {'PASS': 0, 'FAIL': 1, 'BLOCKED': 2}[result['status']]
        if args.command == 'replay':
            result = run_replay(args.root, policy, args.evidence, args.out)
            for finding in result.get('findings', []):
                safe_print(finding['code'], finding['message'], file=sys.stderr)
            safe_print(result['status'], 'replay', result['reason'] or '',
                  f"records={len(result['records'])}", args.out / 'report.json')
            return 0 if result['status'] == 'PASS' else 2
        if args.command == 'review':
            record = review(args.report, args.decision, args.out, args.root)
            safe_print('REVIEW', record['decision'], record['reviewer'], args.out / 'review.json')
            return 0
        result = run(args.root, policy, args.profile, args.base, args.out,
                     plan_path=args.plan, task_id=args.task, evidence_paths=args.evidence)
        for check in result['checks']:
            if check['status'] in ('FAIL', 'BLOCKED') or check.get('evidence_integrity') == 'FAIL':
                reason = 'EVIDENCE_INTEGRITY_FAILURE' if check.get('evidence_integrity') == 'FAIL' else check['reason']
                safe_print(check['id'], reason or check['exit_code'], args.out / check['log'], file=sys.stderr)
        for finding in result.get('findings', []):
            safe_print(finding['code'], finding['message'], file=sys.stderr)
        skipped = sum(c['status'] == 'NOT_RUN' for c in result['checks'])
        safe_print(result['status'], result['profile'], result['reason'] or '',
              f"NOT_RUN={skipped} manual={len(result['manual_requirements'])}", args.out / 'report.json')
        return {'PASS': 0, 'FAIL': 1, 'BLOCKED': 2}[result['status']]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            TypeError, KeyError, RecursionError, OverflowError) as exc:
        safe_print('BLOCKED:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
