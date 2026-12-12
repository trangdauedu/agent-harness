#!/usr/bin/env python3
"""Check that the SPDD protocol keeps the shared shape.

Every repository that carries this core keeps `spdd/protocol.md` with the same twelve
section headings, in order, so a rule can be cited as `P04` in any of them. Phase
detail lives in `spdd/workflows/<phase>.md`, which an agent opens only for the phase it
is in. The P04 table routes to those files, so the check fails when:

- a `## Pnn` heading is missing, renamed or out of order;
- a workflow link in P04 points to a file that does not exist;
- a file in `spdd/workflows/` is not linked from P04;
- a workflow does not link back to the protocol;
- `spdd/profile.md` lacks a row of the shared item list, or has one more;
- a shared text (the interview workflow, the "Direct entry" and "Review by size"
  subsections) differs from the hash below, which is identical in every repository.

After an agreed change to a shared text, apply it in every repository and update SHARED
with `--print-hashes`.

Exit codes: 0 ok, 1 findings, 2 configuration error.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

PROTOCOL = Path('spdd/protocol.md')
WORKFLOWS = Path('spdd/workflows')
SECTIONS = (
    'P01 — Authority and task entry',
    'P02 — Source ownership and context',
    'P03 — Track and slice size',
    'P04 — Phase contracts',
    'P05 — Canvas execution contract',
    'P06 — Architecture and transport norms',
    'P07 — Operation groups and amendments',
    'P08 — Tests and gates',
    'P09 — Evidence, review and readiness',
    'P10 — Identity, history and commits',
    'P11 — Reuse, resume and collaboration',
    'P12 — Adoption',
)
PROFILE = Path('spdd/profile.md')
PROFILE_ITEMS = (
    'Stack', 'Decision record', 'Owner decides', 'Sources to read', 'Where interview answers go',
    'Canvas', 'Summary', 'Gate', 'Not Direct', 'Risk zones', 'Review by size',
)
SHARED = {
    'spdd/workflows/interview.md': '961486ca8c167f0c8a51e3a601c489bd90bf5d103cfcaaf9a8437c9aa4c9ffc9',
    'spdd/protocol.md#Direct entry': '4ad047071feda0d96c2d6720c6b26631fe7d6fd9b5bb40a64a8b5c79d9c05a1b',
    'spdd/protocol.md#Review by size': 'd2ab820d06176c5d7d106fd11c94442909a209fc8063fe152147f7010b9876e9',
}
LINK = re.compile(r'\]\((?:\./)?workflows/([^)#\s]+\.md)(?:#[^)]*)?\)')


class ConfigError(Exception):
    pass


def headings(text: str) -> list[str]:
    return [line[3:].strip() for line in text.splitlines() if re.match(r'## P\d\d\b', line)]


def section(text: str, title: str) -> str:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line == f'## {title}'), None)
    if start is None:
        return ''
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('## ')), len(lines))
    return '\n'.join(lines[start + 1:end])


def subsection(text: str, title: str) -> str | None:
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line == f'### {title}'), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if re.match(r'#{1,3} ', lines[i])), len(lines))
    return '\n'.join(lines[start:end]).strip() + '\n'


def shared_texts(root: Path) -> dict[str, str | None]:
    texts = {}
    for key in SHARED:
        path, _, title = key.partition('#')
        try:
            body = (root / path).read_text(encoding='utf-8')
        except OSError:
            texts[key] = None
            continue
        texts[key] = subsection(body, title) if title else body
    return texts


def digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def profile_items(text: str) -> list[str]:
    rows = [line for line in text.splitlines() if line.startswith('|')]
    return [row.split('|')[1].strip() for row in rows[2:]]


def findings(root: Path) -> list[str]:
    try:
        text = (root / PROTOCOL).read_text(encoding='utf-8')
    except OSError as error:
        raise ConfigError(f'cannot read {PROTOCOL}: {error}') from error
    found = []
    actual = headings(text)
    if actual != list(SECTIONS):
        missing = [title for title in SECTIONS if title not in actual]
        extra = [title for title in actual if title not in SECTIONS]
        detail = []
        if missing:
            detail.append('missing ' + '; '.join(missing))
        if extra:
            detail.append('unexpected ' + '; '.join(extra))
        if not detail:
            detail.append('out of order')
        found.append(f'{PROTOCOL}: sections differ from the shared shape ({", ".join(detail)}). '
                     'Keep the twelve `## Pnn — Title` headings listed in harness/checks/protocol_shape.py.')
    routed = set(LINK.findall(section(text, SECTIONS[3])))
    if not routed:
        found.append(f'{PROTOCOL}: P04 links no workflow. Route each phase to spdd/workflows/<phase>.md.')
    for name in sorted(routed):
        if not (root / WORKFLOWS / name).is_file():
            found.append(f'{PROTOCOL}: P04 links workflows/{name}, which does not exist. Fix the link or add the file.')
    present = sorted(path.name for path in (root / WORKFLOWS).glob('*.md')) if (root / WORKFLOWS).is_dir() else []
    for name in present:
        if name not in routed:
            found.append(f'{WORKFLOWS / name}: not linked from P04. Add a row to the P04 table or remove the file.')
        body = (root / WORKFLOWS / name).read_text(encoding='utf-8')
        if '](../protocol.md' not in body:
            found.append(f'{WORKFLOWS / name}: does not link to ../protocol.md. Say which P sections the phase reads.')
    try:
        items = profile_items((root / PROFILE).read_text(encoding='utf-8'))
    except OSError:
        found.append(f'{PROFILE}: missing. Copy the item list from harness/checks/protocol_shape.py and fill it.')
    else:
        if items != list(PROFILE_ITEMS):
            found.append(f'{PROFILE}: table items {items} differ from the shared list {list(PROFILE_ITEMS)}.')
    for key, text in shared_texts(root).items():
        if text is None:
            found.append(f'{key}: missing. It is shared word for word; copy it from another repository.')
        elif digest(text) != SHARED[key]:
            found.append(f'{key}: differs from the shared text. Change it in every repository, then update '
                         'SHARED with `python3 harness/checks/protocol_shape.py --print-hashes`.')
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--root', default='.', help='repository root (default: current directory)')
    parser.add_argument('--print-hashes', action='store_true', help='print SHARED for the current texts')
    args = parser.parse_args(argv)
    if args.print_hashes:
        for key, text in shared_texts(Path(args.root)).items():
            print(f"    '{key}': '{digest(text) if text is not None else 'MISSING'}',")
        return 0
    try:
        found = findings(Path(args.root))
    except ConfigError as error:
        print(f'protocol-shape: {error}', file=sys.stderr)
        return 2
    for line in found:
        print(line)
    if found:
        print(f'protocol-shape: {len(found)} finding(s).')
        return 1
    print(f'protocol-shape: ok, {len(SECTIONS)} sections, workflows routed from P04, '
          f'{len(PROFILE_ITEMS)} profile items, {len(SHARED)} shared texts.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
