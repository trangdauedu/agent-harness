#!/usr/bin/env python3
"""Check a harness receipt (contract v1, harness/receipts.md) for consistency.

Usage: receipts.py <evidence|reference|freshness|gates> <file.json>

Prints {"consistent": bool, "errors": [...]} and exits 0 when consistent, 1 on a
semantic inconsistency, 2 on invalid shape, usage or input. It never runs a
command or URL from the data, writes files, contacts a service or grants
permission.
"""
import json
import math
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
MODES = ('evidence', 'reference', 'freshness', 'gates')
RESULTS = ('PASS', 'FAIL', 'BLOCKED', 'NOT_RUN', 'WAIVED', 'NOT_APPLICABLE')
ACTIONS = ('read', 'edit', 'push', 'create_pr', 'merge', 'publish', 'deploy', 'live_write')
DIMENSIONS = ('design', 'contract', 'source', 'runtime', 'policy')
SAFE_INTEGER = 2 ** 53 - 1
TIMESTAMP = re.compile(r'^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])T([01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?'
                       r'(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$', re.ASCII)
DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def string(nonempty=False, values=None, timestamp=False):
    return dict(type='string', nonempty=nonempty, values=values, timestamp=timestamp)


def array(item, nonempty=False, unique=False):
    return dict(type='array', item=item, nonempty=nonempty, unique=unique)


def obj(fields, optional=()):
    return dict(type='object', fields=fields, optional=tuple(optional))


TEXT = string(nonempty=True)
INTEGER = dict(type='integer', literal=None)
BOOLEAN = dict(type='boolean')
RESULT = string(values=RESULTS)
ACTION = string(values=ACTIONS)
WAIVER = obj({key: TEXT for key in ('authority_ref', 'gate', 'scope_revision', 'profile', 'reason', 'risk',
                                    'follow_up')})
VERSION = dict(type='integer', literal=1)
COMMON = dict(schema_version=VERSION, id=TEXT, revision=TEXT, runtime=TEXT, timestamp=string(timestamp=True),
              kind=string(values=('automated', 'manual')), command_or_procedure=TEXT, result=RESULT,
              ready=BOOLEAN, limitation=string(), evidence_ref=TEXT, waiver=WAIVER)
OPTIONAL_EVIDENCE = ('evidence_ref', 'waiver')
AUTOMATED = obj(dict(COMMON, collector=TEXT, counts=obj(dict(executed=INTEGER, skipped=INTEGER)),
                     selection=obj(dict(required=array(TEXT, True, True), executed=array(TEXT, False, True),
                                        skipped=array(TEXT, False, True)))), OPTIONAL_EVIDENCE)
MANUAL = obj(dict(COMMON, observation=string()), OPTIONAL_EVIDENCE)
REFERENCE = obj(dict(schema_version=VERSION, stage=string(values=('plan', 'evidence')), entries=array(obj(
    dict(path=TEXT, disposition=string(values=('REUSE', 'EXTEND', 'NEW', 'NOT_NEEDED')), owner=TEXT,
         test_ref=TEXT, collector=TEXT, reason=TEXT), ('test_ref', 'collector', 'reason')), True)))
FINGERPRINTS = obj({key: TEXT for key in DIMENSIONS})
FRESHNESS = obj(dict(schema_version=VERSION, recorded=FINGERPRINTS, current=FINGERPRINTS))
GATE_FIELDS = dict(result=RESULT, evidence_ref=TEXT, waiver=WAIVER)
GATE_OPTIONAL = ('evidence_ref', 'waiver')
GATES = obj(dict(
    schema_version=VERSION, action=ACTION, revision=TEXT,
    authority=obj(dict(status=string(values=('GRANTED', 'MISSING')), action=ACTION, revision=TEXT, reference=TEXT)),
    gates=array(obj(dict(id=TEXT, required_for=array(ACTION, False, True), **GATE_FIELDS), GATE_OPTIONAL)),
    independent_review=obj(dict(required=BOOLEAN, **GATE_FIELDS), GATE_OPTIONAL)), ('authority',))


def is_timestamp(value):
    if not TIMESTAMP.fullmatch(value):
        return False
    year, month, day = int(value[:4]), int(value[5:7]), int(value[8:10])
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return day <= (28 if month == 2 and not leap else DAYS[month - 1])


def is_integer(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return math.isfinite(value) and value.is_integer() and abs(value) <= SAFE_INTEGER
    return isinstance(value, int) and abs(value) <= SAFE_INTEGER


def expected(schema):
    if schema['values']:
        return '|'.join(schema['values'])
    if schema['timestamp']:
        return 'ISO date-time with timezone'
    return 'nonempty string' if schema['nonempty'] else 'string'


def validate(schema, value, path, errors):
    kind = schema['type']
    if kind == 'string':
        if (not isinstance(value, str) or (schema['nonempty'] and not value.strip())
                or (schema['values'] and value not in schema['values'])
                or (schema['timestamp'] and not is_timestamp(value))):
            errors.append(f'{path}: expected {expected(schema)}')
    elif kind == 'boolean':
        if not isinstance(value, bool):
            errors.append(f'{path}: expected boolean')
    elif kind == 'integer':
        literal = schema['literal']
        if not is_integer(value) or value < 0 or (literal is not None and value != literal):
            errors.append(f'{path}: expected {literal if literal is not None else "nonnegative safe integer"}')
    elif kind == 'array':
        if not isinstance(value, list):
            errors.append(f'{path}: expected array')
            return
        if schema['nonempty'] and not value:
            errors.append(f'{path}: must not be empty')
        if schema['unique'] and len({json.dumps(item, sort_keys=True) for item in value}) != len(value):
            errors.append(f'{path}: duplicate IDs')
        for index, item in enumerate(value):
            validate(schema['item'], item, f'{path}[{index}]', errors)
    elif kind == 'object':
        if not isinstance(value, dict):
            errors.append(f'{path}: expected object')
            return
        errors.extend(f'{path}.{key}: unknown field' for key in value if key not in schema['fields'])
        for key, field in schema['fields'].items():
            if key in value:
                validate(field, value[key], f'{path}.{key}', errors)
            elif key not in schema['optional']:
                errors.append(f'{path}.{key}: required field')


def inside(root, path):
    return path == root or root in path.parents


def check_path(root, path, allow_missing, label, errors):
    if (os.path.isabs(path) or re.search(r'[\\:#?]', path) or '\0' in path or '..' in path.split('/')):
        errors.append(f'{label}: unsafe repository-relative file path')
        return
    try:
        real_root = Path(os.path.realpath(root))
        target = real_root / path
        ancestor = real_root
        for component in [part for part in Path(path).parts if part not in ('', '.')]:
            if not os.path.isdir(ancestor):
                errors.append(f'{label}: path continues below a file')
                return
            ancestor = ancestor / component
            if not os.path.lexists(ancestor):
                if allow_missing:
                    return
                raise FileNotFoundError(ancestor)
            if not inside(real_root, Path(os.path.realpath(ancestor))):
                errors.append(f'{label}: symlink escapes repository')
                return
        if not target.is_file():
            errors.append(f'{label}: reference must be a file')
    except OSError:
        errors.append(f'{label}: missing or unreadable file reference')


def check_result(result, revision, gate, profile, root, label, errors):
    waiver = result.get('waiver')
    if result['result'] == 'WAIVED':
        if not waiver:
            errors.append(f'{label}.waiver: WAIVED requires complete waiver')
        else:
            if waiver['scope_revision'] != revision:
                errors.append(f'{label}.waiver: scope_revision must match revision')
            if waiver['gate'] != gate:
                errors.append(f'{label}.waiver.gate: must match {gate}')
            if profile is not None and waiver['profile'] != profile:
                errors.append(f'{label}.waiver.profile: must match runtime')
    elif waiver:
        errors.append(f'{label}.waiver: only WAIVED may contain a waiver')
    if result['result'] in ('PASS', 'FAIL') and not result.get('evidence_ref'):
        errors.append(f'{label}.evidence_ref: PASS/FAIL requires evidence file')
    if result.get('evidence_ref'):
        check_path(root, result['evidence_ref'], False, f'{label}.evidence_ref', errors)


def check_evidence(data, root, errors):
    check_result(data, data['revision'], data['id'], data['runtime'], root, 'evidence', errors)
    if data['ready'] and data['result'] != 'PASS':
        errors.append('evidence.ready: true requires PASS')
    if data['result'] != 'PASS' and not data['limitation'].strip():
        errors.append('evidence.limitation: non-PASS needs explanation')
    if data['kind'] == 'manual':
        if data['result'] in ('PASS', 'FAIL') and not data['observation'].strip():
            errors.append('evidence.observation: PASS/FAIL needs observation')
        return
    selection, counts = data['selection'], data['counts']
    if set(selection['executed']) & set(selection['skipped']):
        errors.append('evidence.selection: executed and skipped IDs overlap')
    if counts['executed'] < len(selection['executed']) or counts['skipped'] < len(selection['skipped']):
        errors.append('evidence.counts: counts cannot be less than listed IDs')
    if data['result'] == 'PASS':
        if counts['executed'] == 0 or any(item not in selection['executed'] or item in selection['skipped']
                                          for item in selection['required']):
            errors.append('evidence.selection: PASS requires nonzero execution and all required IDs executed')
        if counts['skipped'] > 0 and not data['limitation'].strip():
            errors.append('evidence.limitation: skipped tests need explanation')


def check_references(data, root, errors):
    for index, entry in enumerate(data['entries']):
        label = f'entries[{index}]'
        allow_missing = entry['disposition'] == 'NEW' and data['stage'] == 'plan'
        check_path(root, entry['path'], allow_missing, f'{label}.path', errors)
        if entry.get('test_ref'):
            check_path(root, entry['test_ref'], allow_missing, f'{label}.test_ref', errors)
        if entry['disposition'] != 'NOT_NEEDED' and (not entry.get('test_ref') or not entry.get('collector')):
            errors.append(f'{label}: {entry["disposition"]} needs test_ref and collector')
        if entry['disposition'] in ('NEW', 'NOT_NEEDED') and not entry.get('reason'):
            errors.append(f'{label}.reason: {entry["disposition"]} needs reason')


def check_gates(data, root, errors):
    action, revision, authority = data['action'], data['revision'], data.get('authority')
    if action != 'read' and (not authority or authority['status'] != 'GRANTED' or authority['action'] != action
                             or authority['revision'] != revision):
        errors.append('authority: action needs matching GRANTED action and revision')
    seen = set()
    for index, gate in enumerate(data['gates']):
        label = f'gates[{index}]'
        if gate['id'] in seen:
            errors.append(f'{label}.id: duplicate gate ID')
        seen.add(gate['id'])
        check_result(gate, revision, gate['id'], None, root, label, errors)
        if action in gate['required_for'] and gate['result'] not in ('PASS', 'WAIVED'):
            errors.append(f'{label}: required gate must PASS or be WAIVED')
    review = data['independent_review']
    check_result(review, revision, 'independent_review', None, root, 'independent_review', errors)
    if review['required'] and review['result'] not in ('PASS', 'WAIVED'):
        errors.append('independent_review: required review must PASS or be WAIVED')


def check_receipt(mode, value, root=ROOT):
    """Return (consistent, errors, exit_code); checks declared consistency only."""
    errors = []
    schemas = dict(evidence=MANUAL if isinstance(value, dict) and value.get('kind') == 'manual' else AUTOMATED,
                   reference=REFERENCE, freshness=FRESHNESS, gates=GATES)
    validate(schemas[mode], value, mode, errors)
    if errors:
        return False, errors, 2
    if mode == 'evidence':
        check_evidence(value, root, errors)
    elif mode == 'reference':
        check_references(value, root, errors)
    elif mode == 'freshness':
        errors.extend(f'freshness.{key}: fingerprint changed; review/refresh affected evidence'
                      for key in DIMENSIONS if value['recorded'][key] != value['current'][key])
    else:
        check_gates(value, root, errors)
    return not errors, errors, 1 if errors else 0


def main(argv=None, root=ROOT):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2 or args[0] not in MODES:
        print(json.dumps(dict(consistent=False, errors=[f'Usage: receipts.py <{"|".join(MODES)}> <file.json>'])))
        return 2
    try:
        value = json.loads(Path(args[1]).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        print(json.dumps(dict(consistent=False, errors=['Input must be an existing readable JSON file with valid JSON'])))
        return 2
    consistent, errors, code = check_receipt(args[0], value, root)
    print(json.dumps(dict(consistent=consistent, errors=errors)))
    return code


if __name__ == '__main__':
    sys.exit(main())
