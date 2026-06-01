"""Read commits from a Git repo as the "actual result" signal.

`git log --numstat` gives per-commit insertions/deletions, file count, author,
time and message. We also parse two linking hints:
  - revert relationships in the message (did the work get reverted?)
  - a session/task id in a commit trailer (e.g. `Session-Id:` / `Claude-Session:`)
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import List, Optional

from ..models import Commit, _parse_dt

# Use control chars as field separators so a message can't break parsing.
_SEP = "\x1f"
_REC = "\x1e"
_FORMAT = _SEP.join(["%H", "%an", "%aI", "%B"]) + _REC

_TRAILER_RE = re.compile(
    r"(?:session[-_ ]?id|claude[-_ ]?session|task[-_ ]?id)\s*[:=]\s*([\w\-/]+)",
    re.IGNORECASE,
)
_REVERTS_RE = re.compile(r"this reverts commit ([0-9a-f]{7,40})", re.IGNORECASE)


def _run_git(repo: Path, args: List[str]) -> Optional[str]:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    return res.stdout


def load_commits_from_git(repo: Path, since: Optional[str] = None,
                          author: Optional[str] = None,
                          max_count: Optional[int] = None) -> List[Commit]:
    """Read a repo's commit history.

    since: git-style time, e.g. "30 days ago" / "2026-01-01".
    author: author filter.
    """
    repo = Path(repo)
    project = repo.name
    args = ["log", f"--pretty=format:{_FORMAT}", "--numstat"]
    if since:
        args.append(f"--since={since}")
    if author:
        args.append(f"--author={author}")
    if max_count:
        args.append(f"-n{max_count}")

    out = _run_git(repo, args)
    if out is None:
        return []

    commits: List[Commit] = []
    reverted_targets: set = set()

    records = [r for r in out.split(_REC) if r.strip()]
    for rec in records:
        rec = rec.lstrip("\n")
        head, _, numstat = rec.partition("\n")
        fields = head.split(_SEP)
        if len(fields) < 4:
            continue
        sha, author_name, date_s, message = fields[0], fields[1], fields[2], fields[3]

        insertions = deletions = files = 0
        for nline in numstat.splitlines():
            nline = nline.strip()
            if not nline:
                continue
            cols = nline.split("\t")
            if len(cols) < 3:
                continue
            add, dele = cols[0], cols[1]
            files += 1
            if add.isdigit():
                insertions += int(add)
            if dele.isdigit():
                deletions += int(dele)

        sid_match = _TRAILER_RE.search(message)
        session_id = sid_match.group(1) if sid_match else None

        for m in _REVERTS_RE.finditer(message):
            reverted_targets.add(m.group(1))

        commits.append(Commit(
            sha=sha,
            author=author_name,
            timestamp=_parse_dt(date_s),
            message=message.strip(),
            insertions=insertions,
            deletions=deletions,
            files_changed=files,
            project=project,
            session_id=session_id,
        ))

    # Backfill the reverted flag: any commit named by a revert is marked reverted.
    for c in commits:
        if any(c.sha.startswith(t) or t.startswith(c.sha[:7]) for t in reverted_targets):
            c.reverted = True

    return commits


def load_commits_from_json(path: Path) -> List[Commit]:
    """Read commits from a pre-exported JSON (handy for offline/tests)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    items = data.get("commits", data) if isinstance(data, dict) else data
    return [Commit.from_dict(c) for c in items]
