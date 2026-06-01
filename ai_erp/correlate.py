"""Link Sessions to Commits to build Tasks — the unit we attach outcome to.

This is where "input/cost" meets "actual result". Linking priority:
  1) Explicit id: a commit trailer's session_id matches a session id/task_id -> strong
  2) Time window + project: a commit falls inside a session's window, same project -> weak
Sessions with no matching commit still become Tasks (those are exactly the ones
that may later be flagged as "no recorded outcome").
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List

from .models import Commit, Dataset, Session, Task, make_task_id, within


def _project_key(s: Session) -> str:
    return s.project or s.cwd or "unknown"


def correlate(dataset: Dataset, grace_min: int = 30) -> List[Task]:
    sessions = dataset.sessions
    commits = dataset.commits

    # Session indexes: by explicit id and grouped by project.
    by_explicit: Dict[str, Session] = {}
    by_project: Dict[str, List[Session]] = defaultdict(list)
    for s in sessions:
        for key in filter(None, [s.session_id, s.task_id]):
            by_explicit[key] = s
        by_project[_project_key(s)].append(s)

    assigned_commit: Dict[str, Session] = {}  # commit.sha -> session

    # Pass 1: strong link via explicit ids.
    for c in commits:
        if c.session_id and c.session_id in by_explicit:
            assigned_commit[c.sha] = by_explicit[c.session_id]

    # Pass 2: weak link via time window + project.
    for c in commits:
        if c.sha in assigned_commit:
            continue
        candidates = by_project.get(c.project, [])
        best = None
        for s in candidates:
            if within(c.timestamp, s.start, s.end, grace_min):
                # Prefer the session whose window ends closest to the commit.
                if best is None or (s.end and best.end and s.end >= best.end):
                    best = s
        if best is not None:
            assigned_commit[c.sha] = best

    # Aggregate commits per session.
    commits_by_session: Dict[str, List[Commit]] = defaultdict(list)
    for c in commits:
        s = assigned_commit.get(c.sha)
        if s is not None:
            commits_by_session[s.session_id].append(c)

    # One session = one Task (MVP granularity); sessions sharing a task_id merge.
    grouped: Dict[str, List[Session]] = defaultdict(list)
    for s in sessions:
        key = s.task_id or s.session_id
        grouped[key].append(s)

    tasks: List[Task] = []
    for key, sess_list in grouped.items():
        project = _project_key(sess_list[0])
        title = next((s.task_title for s in sess_list if s.task_title), None)
        if not title:
            # Fall back to the first line of the first user prompt.
            for s in sess_list:
                if s.user_prompts:
                    title = s.user_prompts[0].splitlines()[0][:80]
                    break
        title = title or f"session {key[:8]}"

        task_commits: List[Commit] = []
        for s in sess_list:
            task_commits.extend(commits_by_session.get(s.session_id, []))

        tasks.append(Task(
            id=make_task_id(key, project),
            title=title,
            project=project,
            sessions=sess_list,
            commits=task_commits,
        ))

    # Don't drop "orphan" commits that matched no session: roll them up per project
    # so the outcome side stays balanced (a human commit or a logging gap).
    orphan = [c for c in commits if c.sha not in assigned_commit]
    by_proj_orphan: Dict[str, List[Commit]] = defaultdict(list)
    for c in orphan:
        by_proj_orphan[c.project].append(c)
    for proj, clist in by_proj_orphan.items():
        tasks.append(Task(
            id=make_task_id("orphan", proj),
            title=f"[commits with no linked session] {proj}",
            project=proj,
            sessions=[],
            commits=clist,
            notes=["These commits matched no AI session — likely manual work or a logging gap."],
        ))

    return tasks
