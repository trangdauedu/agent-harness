#!/usr/bin/env python3
"""Git pre-push hook: refuse to delete or rewrite a protected branch.

Git passes `<remote> <url>` as arguments and one line per ref on stdin:
`<local ref> <local sha> <remote ref> <remote sha>`. A push to a protected branch
(`protected_branches` in harness/policy/commands.json) is refused when it deletes the
branch or is not a fast-forward of what the remote has. Ordinary pushes, including a
lease push to a feature branch, pass. This layer works the same for every agent tool
and for people; branch protection on the hosting service backs it up, since
`--no-verify` skips hooks.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ZERO = '0' * 40
SOURCE = Path('harness/policy/commands.json')


def protected(root: Path) -> set[str]:
    try:
        names = json.loads((root / SOURCE).read_text(encoding='utf-8'))['protected_branches']
        if not isinstance(names, list) or not names or not all(isinstance(n, str) and n.strip() for n in names):
            names = ['main']
    except (OSError, TypeError, ValueError, KeyError):
        names = ['main']
    return {f'refs/heads/{name}' for name in names}


def is_ancestor(old: str, new: str, root: Path) -> bool | None:
    exists = subprocess.run(['git', 'cat-file', '-e', f'{old}^{{commit}}'], cwd=root, capture_output=True)
    if exists.returncode != 0:
        return None
    result = subprocess.run(['git', 'merge-base', '--is-ancestor', old, new], cwd=root, capture_output=True)
    return result.returncode == 0


def refusals(lines, root: Path) -> list[str]:
    guarded = protected(root)
    found = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4:
            continue
        _local_ref, local_sha, remote_ref, remote_sha = parts
        if remote_ref not in guarded:
            continue
        name = remote_ref.removeprefix('refs/heads/')
        if set(local_sha) == {'0'}:
            found.append(f'deletes the protected branch {name}')
        elif set(remote_sha) != {'0'}:
            ancestor = is_ancestor(remote_sha, local_sha, root)
            if ancestor is None:
                found.append(f'cannot check {name}: the remote commit {remote_sha[:12]} is not here; fetch first')
            elif not ancestor:
                found.append(f'rewrites the protected branch {name} (not a fast-forward)')
    return found


def main() -> int:
    root = Path(subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True).stdout.strip() or '.')
    found = refusals(sys.stdin.read().splitlines(), root)
    if found:
        print('pre-push: refused, this push ' + '; '.join(found) + '.', file=sys.stderr)
        print('  Protected branches change only through a merged pull request.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
